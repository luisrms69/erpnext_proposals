import frappe
from frappe import _
from frappe.utils import flt

from erpnext_proposals.erpnext_proposals.utils.cost_matrix import (
	get_category_cost,
	get_matrix_last_updated,
	is_matrix_populated,
)
from erpnext_proposals.erpnext_proposals.utils.economic_calendar import get_economic_evaluation
from erpnext_proposals.erpnext_proposals.utils.phase import phase_label, phase_sequence

TOLERANCE = 0.01  # tolerance for Q/C numeric checks


def execute(filters=None):
	filters = filters or {}
	quotation_name = filters.get("quotation")

	if not quotation_name:
		frappe.throw(_("Selecciona una Cotizacion para generar el reporte."))

	d = get_profitability_data(quotation_name)
	return _get_columns(), _build_report_rows(d)


def get_profitability_data(quotation_name: str) -> dict:
	"""
	Central calculation function.
	Used by: Script Report execute() and Print Format Rentabilidad Estimada.
	Single source of truth for profitability calculation.
	"""
	quotation = frappe.get_doc("Quotation", quotation_name)
	quotation.check_permission("read")

	currency = quotation.currency or "MXN"
	company_currency = (
		frappe.db.get_value("Company", quotation.company, "default_currency") if quotation.company else None
	)
	# ADR-0024: el análisis económico opera en moneda BASE de la Company (costos externos normalizados a
	# base; costo laboral desde salarios ya en base). La PRESENTACIÓN es en ``Quotation.currency`` usando el
	# ``conversion_rate`` NATIVO (quotation→base): base→presentación = 1/conversion_rate. Misma moneda →
	# factor 1 (caso MXN/MXN idéntico). Monedas distintas SIN conversion_rate → fail-closed (nunca 1.0).
	if not company_currency or currency == company_currency:
		presentation_factor = 1.0
	else:
		conv = flt(quotation.conversion_rate)
		if not conv:
			frappe.throw(
				_(
					"La Cotización {0} se presenta en {1} pero no tiene conversion_rate para convertir desde la "
					"moneda base {2}. Sin tipo de cambio no se puede presentar la rentabilidad (fail-closed)."
				).format(quotation.name, currency, company_currency)
			)
		presentation_factor = 1.0 / conv

	elaborated_by_name = frappe.db.get_value("User", quotation.owner, "full_name") if quotation.owner else ""

	# Costeo: filas vendibles O internas de costo (include_in_proposal OR is_internal_cost_task).
	# La visibilidad al cliente (PDF) sigue dependiendo solo de include_in_proposal.
	def _is_costable(row):
		return row.include_in_proposal or row.is_internal_cost_task

	# ── Labor cost ───────────────────────────────────────────────────────
	scope_rows_raw = sorted(
		[r for r in quotation.quotation_scope_items if _is_costable(r)],
		key=lambda r: (phase_sequence(r.phase), r.sequence or 0, r.idx),
	)

	labor_rows = []
	total_labor_hours = 0.0
	total_labor_cost = 0.0
	missing_rate = 0
	missing_grade = 0
	# "Formalizado" = propuesta FORMAL congelada (docstatus=1 CON proposal_template). Una Quotation
	# submitted SIN template no es una propuesta formal (nunca materializa economía; el gate
	# assert_economic_snapshot_complete también la exime) → se resuelve en vivo, sin fail-closed.
	is_submitted = quotation.docstatus == 1 and bool(quotation.get("proposal_template"))

	for row in scope_rows_raw:
		# Flujo nuevo: usa el valor MATERIALIZADO en la fila si existe (marcador rate_source; costing_rate=0
		# es un 0 legítimo). Solo recalcula en vivo cuando la fila NO está materializada. Compat legacy:
		# submitted con rate_locked también cuenta como materializado.
		use_frozen = bool(row.rate_source) or (is_submitted and row.rate_locked)

		if use_frozen:
			costing_rate = flt(row.costing_rate)
			rate_source = row.rate_source or "frozen"
			notes = rate_source
		else:
			if is_submitted:
				# Formalizado sin tarifa materializada → fail-closed (nunca fallback silencioso a masters).
				frappe.throw(
					_(
						"Propuesta formalizada con tarifa laboral sin materializar en la actividad '{0}'. "
						"Una propuesta formal no puede resolver costos desde datos vivos."
					).format(row.code or row.scope_item or row.title)
				)
			costing_rate, rate_source = get_category_cost(quotation.company, row.grade)
			notes = rate_source

			# ADR-0039: resolución por categoría (Employee Grade). get_category_cost devuelve "matrix" si es
			# usable (ok/warning); si no, el estado de la matriz ("incompleta"/"sin_datos") o "sin_datos" si no
			# hay categoría. Cualquier estado no usable cuenta como tarifa faltante para el QC.
			if rate_source != "matrix":
				missing_rate += 1
				if not row.grade:
					missing_grade += 1
					notes = "sin_grade"
				else:
					notes = rate_source  # incompleta / sin_datos de la categoría

		hours = flt(row.estimated_hours or 0)
		cost = flt(hours * costing_rate)
		total_labor_hours += hours
		total_labor_cost += cost

		labor_rows.append(
			{
				"phase": row.phase or "",
				"item_code": row.item_code or "",
				"title": row.title or row.code,
				"grade": row.grade or "",
				"hours": hours,
				"costing_rate": costing_rate,
				"cost": cost,
				"notes": notes,
				# Flag existente (sin cambiar cálculos): separa mano de obra de especialistas (facturable)
				# de actividades internas de soporte (PMO) en el resumen económico (ADR-0036).
				"is_internal_cost_task": 1 if row.is_internal_cost_task else 0,
			}
		)

	# ── Costo externo de items (ADITIVO; ADR-0017) ───────────────────────
	# El costo externo de compra es INDEPENDIENTE del costo laboral (ya NO se anula por tener Scope
	# Items). Aplica a Items vendidos comprables y a Required Items comprables; el gate `is_purchase_item`
	# vive en `resolve_external_cost`. En documentos submitted se lee el snapshot congelado; en Borrador
	# se resuelve en vivo con el pricing nativo.
	from erpnext_proposals.erpnext_proposals.utils.item_cost import resolve_external_cost

	txn = quotation.get("transaction_date")

	# ── Fuente común de cálculo (ADR-0018/0028) ──────────────────────────
	# El costo externo CONTRACTUAL por línea lo aporta el MOTOR de Evaluación Económica: para lo recurrente
	# replica el costo por periodo en cada ocurrencia del compromiso (costo_periodo x ocurrencias), igual que
	# el ingreso es el valor contractual. Así la Rentabilidad y la Evaluación Económica reconcilian ingresos,
	# costos y márgenes (sin dos cálculos divergentes). El motor opera en moneda BASE (ADR-0024); aquí se
	# consume en base y la presentación en Quotation.currency se aplica igual que al resto de los costos.
	_ev = get_economic_evaluation(quotation_name)
	_ext_contractual = {
		(ln["origin"], ln["item_code"]): flt(ln["external"])
		for g in _ev["groups"].values()
		for ln in g["lines"]
	}

	def _contractual_external(origin, item_code, qty, per_period_rate):
		"""Costo externo CONTRACTUAL de la línea desde el motor (único cálculo). Devuelve (unit, total) en base,
		consistentes (unit x qty == total). Fallback a costo por periodo x qty si el motor no generó la línea."""
		total = _ext_contractual.get((origin, item_code))
		if total is None:
			total = flt(flt(qty) * flt(per_period_rate))
		unit = (total / qty) if qty else flt(per_period_rate)
		return flt(unit), flt(total)

	def _external(item_code, uom, locked, frozen_rate, frozen_source):
		# Materializado en la fila (marcador frozen_source) → usar; compat legacy: submitted con locked.
		if frozen_source or (is_submitted and locked):
			return flt(frozen_rate), (frozen_source or "frozen")
		if is_submitted:
			# Formalizado sin costo externo materializado → fail-closed (nunca fallback silencioso).
			frappe.throw(
				_(
					"Propuesta formalizada con costo externo sin materializar en el Item '{0}'. "
					"Una propuesta formal no puede resolver costos desde datos vivos."
				).format(item_code)
			)
		ec = resolve_external_cost(item_code, uom, txn, quotation.get("company"))
		return flt(ec.amount or 0), ec.source

	item_cost_rows = []
	total_item_cost = 0.0

	for item in quotation.items:
		rate, source = _external(
			item.item_code,
			item.get("uom"),
			item.get("proposal_cost_locked"),
			item.get("proposal_frozen_cost_rate"),
			item.get("proposal_frozen_cost_source"),
		)
		qty = flt(item.qty)
		cost_per_unit, total = _contractual_external("sold", item.item_code, qty, rate)
		total_item_cost += total
		item_cost_rows.append(
			{
				"kind": "sold",
				"item_name": item.item_name,
				"item_code": item.item_code,
				"qty": qty,
				"cost_per_unit": cost_per_unit,
				"total_cost": total,
				"source": source,
			}
		)

	for ri in quotation.get("required_items") or []:
		# Espejo de abastecimiento (sold_mirror): su costo YA está en la línea vendida de origen; aquí NO se
		# suma (evita doble conteo en la evaluación de rentabilidad). Es solo registro/trazabilidad de compra.
		if ri.get("requirement_kind") == "sold_mirror":
			continue
		rate, source = _external(
			ri.item,
			ri.get("uom"),
			ri.get("cost_locked"),
			ri.get("frozen_cost_rate"),
			ri.get("frozen_cost_source"),
		)
		qty = flt(ri.qty)
		cost_per_unit, total = _contractual_external("required", ri.item, qty, rate)
		total_item_cost += total
		item_cost_rows.append(
			{
				"kind": "required",
				"item_name": frappe.db.get_value("Item", ri.item, "item_name") or ri.item,
				"item_code": ri.item,
				"qty": qty,
				"cost_per_unit": cost_per_unit,
				"total_cost": total,
				"source": source,
			}
		)

	# Items comprables (is_purchase_item) SIN ninguna fuente de costo → warning. Los `no_purchase`
	# (servicios propios) no son un problema: su costo, si existe, es laboral.
	items_sin_costo = [r["item_name"] for r in item_cost_rows if r["source"] == "sin_costo"]

	# ── Sales rows ───────────────────────────────────────────────────────
	sales_rows = [
		{
			"item_name": item.item_name,
			"qty": flt(item.qty),
			"rate": flt(item.rate),
			"net_amount": flt(item.net_amount),
		}
		for item in quotation.items
	]

	# ── Presentación en Quotation.currency (ADR-0024) ─────────────────────
	# Costos calculados en base → se convierten a la moneda de presentación con el factor nativo. Los
	# ingresos (net_total/rate/net_amount) ya están en Quotation.currency (nativos), no se tocan.
	if presentation_factor != 1.0:
		for r in labor_rows:
			r["costing_rate"] = flt(r["costing_rate"] * presentation_factor)
			r["cost"] = flt(r["cost"] * presentation_factor)
		for r in item_cost_rows:
			r["cost_per_unit"] = flt(r["cost_per_unit"] * presentation_factor)
			r["total_cost"] = flt(r["total_cost"] * presentation_factor)
	total_labor_cost = flt(total_labor_cost * presentation_factor)
	total_item_cost = flt(total_item_cost * presentation_factor)

	# ── Totals ───────────────────────────────────────────────────────────
	net_total = flt(quotation.net_total)
	taxes = flt(quotation.total_taxes_and_charges)
	grand_total = flt(quotation.grand_total)
	total_cost = total_labor_cost + total_item_cost
	margin = net_total - total_cost
	margin_pct = (margin / net_total * 100) if net_total else 0.0

	# ── Warnings ─────────────────────────────────────────────────────────
	warnings = []

	# Matrix health warnings
	if not is_matrix_populated():
		warnings.append(
			_(
				"Tabla Proposal Cost Matrix vacía — ejecutar 'Recalcular Costos' desde el reporte en el workspace."
			)
		)
	else:
		oldest = get_matrix_last_updated()
		if oldest:
			from frappe.utils import now_datetime

			days_old = (now_datetime() - oldest).days
			if days_old > 30:
				warnings.append(
					_("Costos por Categoría desactualizados — última actualización hace {0} días.").format(
						days_old
					)
				)

	if company_currency and currency != company_currency:
		warnings.append(
			_(
				"Rentabilidad presentada en {0}; los costos (moneda base {1}) se convirtieron con el tipo de "
				"cambio de la Cotización (conversion_rate)."
			).format(currency, company_currency)
		)
	if missing_grade:
		warnings.append(
			_("{0} tarea(s) sin Categoría (Employee Grade) — costo por perfil no disponible.").format(
				missing_grade
			)
		)
	if missing_rate:
		warnings.append(
			_("{0} tarea(s) sin costing_rate — costo laboral calculado parcialmente.").format(missing_rate)
		)
	for name in items_sin_costo:
		warnings.append(
			_("{0} — comprable sin Buying Item Price, last_purchase_rate ni valuation_rate.").format(name)
		)

	# ── Q/C checks ───────────────────────────────────────────────────────
	sum_net_amounts = sum(flt(i.net_amount) for i in quotation.items)

	qc_checks = [
		{
			"label": _("Venta neta cuadra con Quotation.net_total"),
			"status": "ok" if abs(sum_net_amounts - net_total) <= TOLERANCE else "warning",
			"detail": "{:,.2f} vs {:,.2f}".format(sum_net_amounts, net_total),
		},
		{
			"label": _("Tareas sin Categoría (Employee Grade)"),
			"status": "ok" if missing_grade == 0 else "warning",
			"detail": str(missing_grade),
		},
		{
			"label": _("Tareas sin costing_rate"),
			"status": "ok" if missing_rate == 0 else "warning",
			"detail": str(missing_rate),
		},
		{
			"label": _("Items comprables sin costo estimable"),
			"status": "ok" if not items_sin_costo else "warning",
			"detail": str(len(items_sin_costo)),
		},
		{
			"label": _("Presentación / moneda base"),
			"status": "ok",
			"detail": "{} / {}".format(currency, company_currency or "—"),
		},
	]

	return {
		"quotation_meta": {
			"name": quotation.name,
			"proposal_title": quotation.proposal_title or quotation.name,
			"customer_name": quotation.customer_name or quotation.party_name or "—",
			"transaction_date": quotation.transaction_date,
			"valid_till": quotation.valid_till,
			"currency": currency,
			"company": quotation.company,
			"company_currency": company_currency or currency,
			"payment_terms_template": quotation.payment_terms_template or "",
			"elaborated_by": elaborated_by_name,
		},
		"labor_rows": labor_rows,
		"item_cost_rows": item_cost_rows,
		"sales_rows": sales_rows,
		"totals": {
			"labor_hours": total_labor_hours,
			"labor_cost": total_labor_cost,
			"item_cost": total_item_cost,
			"total_cost": total_cost,
			"net_total": net_total,
			"taxes": taxes,
			"grand_total": grand_total,
			"margin": margin,
			"margin_pct": margin_pct,
		},
		"warnings": warnings,
		"qc_checks": qc_checks,
	}


def _build_report_rows(d: dict) -> list:
	"""Formats get_profitability_data() output as Script Report rows."""
	data = []
	currency = d["quotation_meta"]["currency"]

	# Labor section
	data.append(_section(_("COSTO LABORAL (Horas estimadas)")))
	# Agrupación: por fase cuando exista AL MENOS una fila con fase (las filas sin fase caen en "Sin
	# fase"); se agrupa por Item SOLO cuando NINGUNA fila tiene fase. Conserva la presentación por fases
	# en propuestas mixtas (no la oculta por una sola fila sin fase).
	labor = d["labor_rows"]
	group_by_item = bool(labor) and not any(r.get("phase") for r in labor)
	if group_by_item:
		_order: dict = {}
		for r in labor:
			_order.setdefault(r.get("item_code") or "", len(_order))
		labor = sorted(labor, key=lambda r: (_order[r.get("item_code") or ""],))
	current_group = None
	for row in labor:
		group_key = (row.get("item_code") or "") if group_by_item else row["phase"]
		if group_key != current_group:
			current_group = group_key
			if current_group:
				data.append(_phase_header(current_group if group_by_item else phase_label(current_group)))
		notes_map = {
			"sin_grade": _("sin Categoría"),
			"sin_datos": _("categoría sin costo"),
			"incompleta": _("categoría con costo incompleto"),
			"sin_costing_rate": _("sin costing_rate"),
		}
		data.append(
			{
				"label": row["title"],
				"grade": row["grade"],
				"estimated_hours": row["hours"] or None,
				"costing_rate": row["costing_rate"] or None,
				"estimated_cost": row["cost"] or None,
				"notes": notes_map.get(row["notes"], row["notes"]),
				"currency": currency,
				"indent": 2,
			}
		)
	data.append(
		{
			"label": _("Total costo laboral"),
			"estimated_hours": d["totals"]["labor_hours"],
			"estimated_cost": d["totals"]["labor_cost"],
			"currency": currency,
			"bold": 1,
			"indent": 1,
		}
	)

	# Costo de compra — Items vendidos comprables + Required Items (aditivo al costo laboral; ADR-0017).
	# Se omiten los no comprables (`no_purchase`): su costo externo es 0 y solo aportan esfuerzo (arriba).
	data.append(_spacer())
	data.append(_section(_("COSTO DE COMPRA (Items vendidos + requeridos)")))
	for row in d["item_cost_rows"]:
		if row["source"] == "no_purchase":
			continue  # no comprable → sin costo externo (su costo, si aplica, es laboral)
		tag = _("requerido") if row["kind"] == "required" else _("vendido")
		if row["source"] == "sin_costo":
			data.append(
				{
					"label": row["item_name"],
					"notes": _("{0} — sin costo estimable").format(tag),
					"currency": currency,
					"indent": 1,
				}
			)
		else:
			data.append(
				{
					"label": row["item_name"],
					"costing_rate": row["cost_per_unit"],
					"estimated_cost": row["total_cost"],
					"notes": _("{0} | Fuente: {1} | Cant: {2}").format(
						tag, row["source"], flt(row["qty"], 2)
					),
					"currency": currency,
					"indent": 1,
				}
			)
	data.append(
		{
			"label": _("Total costo de compra"),
			"estimated_cost": d["totals"]["item_cost"],
			"currency": currency,
			"bold": 1,
			"indent": 1,
		}
	)

	# Sales section
	data.append(_spacer())
	data.append(_section(_("VENTA (Quotation Items)")))
	for row in d["sales_rows"]:
		data.append(
			{
				"label": row["item_name"],
				"notes": _("Cant: {0} x {1}").format(
					flt(row["qty"], 2), frappe.format_value(row["rate"], {"fieldtype": "Currency"})
				),
				"estimated_cost": row["net_amount"],
				"currency": currency,
				"indent": 1,
			}
		)
	t = d["totals"]
	data.append(
		{
			"label": _("Venta neta"),
			"estimated_cost": t["net_total"],
			"currency": currency,
			"bold": 1,
			"indent": 1,
		}
	)
	data.append(
		{
			"label": _("Impuestos (informativo)"),
			"estimated_cost": t["taxes"],
			"notes": _("Solo informativo"),
			"currency": currency,
			"indent": 1,
		}
	)
	data.append(
		{
			"label": _("Total con impuestos (informativo)"),
			"estimated_cost": t["grand_total"],
			"notes": _("Solo informativo"),
			"currency": currency,
			"indent": 1,
		}
	)

	# Profitability summary
	data.append(_spacer())
	data.append(_section(_("RENTABILIDAD ESTIMADA")))
	data.append(
		{"label": _("Venta neta"), "estimated_cost": t["net_total"], "currency": currency, "indent": 1}
	)
	data.append(
		{
			"label": _("Costo laboral (horas)"),
			"estimated_cost": t["labor_cost"],
			"currency": currency,
			"indent": 1,
		}
	)
	data.append(
		{
			"label": _("Costo de compra (items + requeridos)"),
			"estimated_cost": t["item_cost"],
			"currency": currency,
			"indent": 1,
		}
	)
	data.append({"label": _("─" * 40), "indent": 1})
	data.append(
		{
			"label": _("Costo total estimado"),
			"estimated_cost": t["total_cost"],
			"currency": currency,
			"bold": 1,
			"indent": 1,
		}
	)
	data.append(
		{
			"label": _("Margen estimado"),
			"estimated_cost": t["margin"],
			"notes": "{:.1f}%".format(t["margin_pct"]),
			"currency": currency,
			"bold": 1,
			"indent": 1,
		}
	)

	# Warnings
	all_warn = d["warnings"]
	if all_warn:
		data.append(_spacer())
		data.append(_section(_("ADVERTENCIAS")))
		for w in all_warn:
			data.append({"label": w, "indent": 1})
		data.append(
			{
				"label": _("El margen estimado puede estar artificialmente alto si hay costos faltantes."),
				"bold": 1,
				"indent": 1,
			}
		)

	return data


def _get_columns():
	return [
		{"label": _("Fase / Concepto"), "fieldname": "label", "fieldtype": "Data", "width": 260},
		{
			"label": _("Categoría"),
			"fieldname": "grade",
			"fieldtype": "Link",
			"options": "Employee Grade",
			"width": 110,
		},
		{
			"label": _("Horas Est."),
			"fieldname": "estimated_hours",
			"fieldtype": "Float",
			"width": 85,
			"precision": 1,
		},
		{
			"label": _("$/hora / unit"),
			"fieldname": "costing_rate",
			"fieldtype": "Currency",
			"options": "currency",
			"width": 100,
		},
		{
			"label": _("Costo Est. / Monto"),
			"fieldname": "estimated_cost",
			"fieldtype": "Currency",
			"options": "currency",
			"width": 120,
		},
		{"label": _("Notas / Fuente"), "fieldname": "notes", "fieldtype": "Data", "width": 240},
	]


def _section(label: str) -> dict:
	return {"label": label, "bold": 1, "indent": 0}


def _phase_header(phase: str) -> dict:
	return {"label": phase, "bold": 1, "indent": 1}


def _spacer() -> dict:
	return {"label": None}

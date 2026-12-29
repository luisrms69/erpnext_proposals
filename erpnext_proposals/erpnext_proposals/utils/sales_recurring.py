"""Recurrencia de VENTAS por **Auto Repeat NATIVO** (ADR-0040, Alternativa B).

El único mecanismo de facturación recurrente es el **Auto Repeat nativo de ERPNext** sobre la Sales Invoice.
Proposals se limita a tres extensiones mínimas, sin generador propio ni catch-up:

- **Preparar la(s) factura(s) inicial(es)** (periodo 0) por el **mapeo nativo OV→SI** (`make_sales_invoice`
  con `skip_item_mapping`): `prepare_initial_recurring_invoices`. Una inicial por **frecuencia** (cadencia),
  idempotente. El **importe por periodo** es el **importe contractual AUTORIZADO del renglón de la OV en su
  MONEDA** (`amount` del documento) repartido sobre las **ocurrencias del motor** — NO el `revenue` del motor
  (moneda BASE → aplicaría un tipo de cambio ajeno) ni se convierte por fluctuaciones cambiarias.
- **Conservar `sales_order`/`so_detail`** en cada periodo regenerado por el Auto Repeat, vía el hook
  `on_recurring` (`restore_proposal_so_links_on_recurring`), que ERPNext vacía por `no_copy=1`. Gated a
  facturas recurrentes contractuales de Proposals.
- **Ajustar el remanente de redondeo en el último periodo** (`_absorb_rounding_remainder`) para reconciliar
  exactamente el subtotal contractual (el Auto Repeat copia importes idénticos, sin reparto).

El motor económico se reutiliza solo para el **calendario (paso y ocurrencias)**; el importe y la moneda son
los del documento autorizado. No toca Subscription (ADR-0029).
"""

import frappe
from frappe import _
from frappe.utils import add_months, cint, flt, getdate


def _recurring_conditions(quotation_item_name: str):
	"""Condiciones recurrentes AUTORIZADAS de un Quotation Item (custom fields proposal_*). Devuelve el dict
	o ``None`` si el renglón no es recurrente."""
	qi = frappe.db.get_value(
		"Quotation Item",
		quotation_item_name,
		[
			"parent",
			"proposal_economic_behavior",
			"proposal_billing_interval",
			"proposal_billing_interval_count",
			"proposal_commitment_months",
		],
		as_dict=True,
	)
	if not qi or (qi.get("proposal_economic_behavior") or "one_time") != "recurring":
		return None
	return qi


def _is_contractual_recurring_so_item(so_item_name: str | None) -> bool:
	"""¿El renglón de OV proviene de un Quotation Item con comportamiento **recurrente** (contrato de
	Proposals)? Gate del hook `on_recurring`: solo en ese caso se repone el enlace a la OV."""
	if not so_item_name:
		return False
	qi = frappe.db.get_value("Sales Order Item", so_item_name, "quotation_item")
	return bool(qi and _recurring_conditions(qi))


def restore_proposal_so_links_on_recurring(doc, method=None, reference_doc=None, auto_repeat_doc=None):
	"""**`on_recurring` de Sales Invoice** (ADR-0040, Alternativa B). En una SI regenerada por el **Auto Repeat
	NATIVO**, repone `sales_order`/`so_detail` —que ERPNext vacía por ser `no_copy=1`— copiándolos del documento
	de referencia (la factura base), **alineados por fila**. Actúa **exclusivamente** en facturas recurrentes
	**contractuales originadas en Proposals** (el renglón de OV proviene de un Quotation Item `recurring`): fuera
	de ese caso NO toca nada, preservando el comportamiento genérico de ERPNext (evita sobre-facturar
	suscripciones). No modifica código nativo ni validaciones; solo añade el enlace que `per_billed` y
	`validate_with_previous_doc` requieren. Idempotente (no sobrescribe un enlace presente)."""
	if not reference_doc:
		return
	ref_items = reference_doc.get("items") or []
	new_items = doc.get("items") or []
	if not ref_items or len(ref_items) != len(new_items):
		return  # alineación por fila no garantizada → fail-safe: no actuar
	for new_it, ref_it in zip(new_items, ref_items, strict=False):  # longitudes ya validadas arriba
		if new_it.get("so_detail") or not ref_it.get("so_detail") or not ref_it.get("sales_order"):
			continue
		if new_it.item_code != ref_it.item_code:
			return  # orden alterado → fail-safe
		if not _is_contractual_recurring_so_item(ref_it.get("so_detail")):
			continue  # gate: solo recurrente contractual de Proposals
		new_it.sales_order = ref_it.get("sales_order")
		new_it.so_detail = ref_it.get("so_detail")
		_absorb_rounding_remainder(new_it)


def _absorb_rounding_remainder(new_it):
	"""ADR-0040 (Alternativa B, punto 3): el **último periodo** del contrato absorbe el remanente de redondeo
	para reconciliar EXACTAMENTE el subtotal contractual (el Auto Repeat nativo copia importes idénticos, sin
	reparto). El importe de este renglón se ajusta SOLO cuando es el último periodo (``N-1`` periodos ya
	facturados de ``N`` del motor): ``importe = total_contractual - suma(importes ya facturados)``. En los
	demás periodos no se toca (conserva el importe copiado de la base). El **total contractual** es el importe
	AUTORIZADO del renglón de la OV **en la moneda del documento** (sin tipo de cambio ajeno); las **ocurrencias**
	vienen del motor. No recalcula impuestos (los recalcula el nativo al insertar)."""
	so_detail = new_it.get("so_detail")
	so_item = (
		frappe.db.get_value("Sales Order Item", so_detail, ["amount", "quotation_item"], as_dict=True)
		if so_detail
		else None
	)
	if not so_item:
		return
	line = _engine_sold_line(so_item.quotation_item, {}) if so_item.quotation_item else None
	if not line:
		return
	# Total contractual en MONEDA DEL DOCUMENTO = importe autorizado del renglón de la OV (no el `revenue` del
	# motor, que está en moneda BASE). Las ocurrencias (N) sí las aporta el motor.
	total = flt(so_item.amount)
	n = len(line.get("impact_periods") or []) or cint(line.get("occurrences")) or 0
	if n <= 1:
		return  # un solo periodo → sin remanente que repartir
	prior = [
		r
		for r in frappe.get_all(
			"Sales Invoice Item", filters={"so_detail": so_detail}, fields=["parent", "amount"]
		)
		if frappe.db.get_value("Sales Invoice", r.parent, "docstatus") != 2  # excluye canceladas
	]
	if len(prior) != n - 1:
		return  # solo el ÚLTIMO periodo ajusta (ya hay N-1 facturados, este es el N-ésimo)
	qty = flt(new_it.qty) or 1.0
	new_it.rate = flt(total - sum(flt(r.amount) for r in prior), 2) / qty


def _period_dates(cond, anchor, doc_term: int) -> list:
	"""Fechas de posting de los periodos contractuales (ancla + k·paso), reutilizando el motor
	(`_occurrence_periods`/`_step_months`). El compromiso por-línea OVERRIDE al plazo del documento."""
	from erpnext_proposals.erpnext_proposals.utils.economic_calendar import (
		_occurrence_periods,
		_step_months,
	)

	interval = cond.get("proposal_billing_interval") or "Month"
	count = cint(cond.get("proposal_billing_interval_count") or 1)
	term = cint(cond.get("proposal_commitment_months") or 0) or cint(doc_term or 0)
	step = _step_months(interval, count)
	return [getdate(add_months(anchor, k)) for k in _occurrence_periods("recurring", step, term)]


def _doc_term_for_so(so) -> int:
	"""Plazo contractual (meses) de la propuesta de origen de la OV (vía el Quotation Item del primer
	renglón recurrente). 0 si no se resuelve (se usa el compromiso por-línea)."""
	for it in so.items:
		if it.get("quotation_item"):
			qn = frappe.db.get_value("Quotation Item", it.quotation_item, "parent")
			if qn:
				return cint(frappe.db.get_value("Quotation", qn, "proposal_contract_term_months"))
	return 0


def _engine_sold_line(quotation_item_name: str, cache: dict):
	"""Línea VENDIDA del motor económico para un Quotation Item (``origin='sold'`` con ``source_row`` = ese
	Quotation Item, Punto 161). Aporta el **importe contractual** (``revenue`` total) por el que se reparte la
	facturación recurrente. Se CONSUME del motor (`get_economic_evaluation`), sin recalcular. Cacheado por
	propuesta dentro de la corrida."""
	qn = frappe.db.get_value("Quotation Item", quotation_item_name, "parent")
	if not qn:
		return None
	if qn not in cache:
		from erpnext_proposals.erpnext_proposals.utils.economic_calendar import get_economic_evaluation

		m: dict = {}
		ev = get_economic_evaluation(qn)
		for g in (ev.get("groups") or {}).values():
			for ln in g.get("lines") or []:
				if ln.get("origin") == "sold" and ln.get("source_row"):
					m[ln["source_row"]] = ln
		cache[qn] = m
	return cache[qn].get(quotation_item_name)


def _period_amounts(total: float, n: int) -> list:
	"""``n`` importes (redondeados a 2 decimales) que SUMAN EXACTAMENTE ``total``: el **último periodo absorbe
	el remanente de redondeo**, de modo que la facturación recurrente reconcilie con el valor contractual
	autorizado sin dejar centavos sueltos."""
	if n <= 0:
		return []
	base = flt(total / n, 2)
	amounts = [base] * (n - 1)
	amounts.append(flt(flt(total, 2) - base * (n - 1), 2))
	return amounts


def _build_invoice(so, entries, posting):
	"""Sales Invoice NATIVA (borrador) para un periodo, **reutilizando el mapeo nativo OV → SI**
	(`make_sales_invoice` con `skip_item_mapping`): el encabezado hereda del nativo los **impuestos**
	(plantilla + filas), las **condiciones fiscales** y las **dimensiones contables** (project, cost_center,
	`debit_to`), SIN plantillas, configuración fiscal ni cálculo de impuestos propios. Proposals **solo define
	los renglones** del periodo: artículo, **importe AUTORIZADO del motor** (``revenue`` repartido; NO la
	tarifa de la OV) y enlace `so_detail`. Conceptos del mismo periodo se **consolidan** en una factura. El
	IVA lo recalcula `calculate_taxes_and_totals` nativo sobre esos importes al insertar. No se envía (la
	revisa Contabilidad). ``entries`` = ``[(renglón OV, importe), …]``."""
	from erpnext.selling.doctype.sales_order.sales_order import make_sales_invoice

	# Encabezado por el mapeo NATIVO (impuestos/fiscal/dimensiones); sin renglones (los define el periodo).
	si = make_sales_invoice(so.name, args={"skip_item_mapping": True}, ignore_permissions=True)
	si.set_posting_time = 1
	si.posting_date = posting
	si.due_date = posting
	si.set("items", [])
	for it, amount in entries:
		qty = flt(it.qty) or 1.0
		si.append(
			"items",
			{
				"item_code": it.item_code,
				"qty": qty,
				# Importe contractual AUTORIZADO por periodo (motor), repartido sobre qty; NO la tarifa de la OV.
				"rate": flt(amount) / qty,
				"uom": it.uom,
				"sales_order": so.name,
				"so_detail": it.name,
				# Dimensiones de la OV en el renglón (el encabezado ya las hereda del mapeo nativo).
				"cost_center": it.get("cost_center") or so.get("cost_center"),
				"project": it.get("project") or so.get("project"),
			},
		)
	si.flags.ignore_permissions = True
	return si


def _initial_already_prepared(so_item_name: str) -> bool:
	"""¿Ya existe una Sales Invoice (no cancelada) para este renglón de OV? Base de la **idempotencia** de la
	preparación inicial: no se vuelve a preparar la inicial de una cadencia ya facturada."""
	parents = frappe.get_all("Sales Invoice Item", filters={"so_detail": so_item_name}, pluck="parent")
	if not parents:
		return False
	return bool(
		frappe.get_all(
			"Sales Invoice", filters={"name": ["in", list(set(parents))], "docstatus": ["<", 2]}, limit=1
		)
	)


@frappe.whitelist()
def prepare_initial_recurring_invoices(sales_order: str) -> list:
	"""ADR-0040 (Alternativa B, punto 1): prepara **sin guardar** la(s) **factura(s) inicial(es)** (periodo 0)
	de una OV recurrente, **UNA POR FRECUENCIA (cadencia)** —el Auto Repeat nativo tiene una sola frecuencia—,
	con el **importe por periodo del motor económico** y por el **mapeo nativo OV→SI** (impuestos, condiciones
	fiscales y dimensiones contables). **Idempotente:** omite las cadencias cuya inicial ya existe (SI no
	cancelada ligada a sus renglones). El operador formaliza cada inicial y le crea su **Auto Repeat nativo**;
	el hook `on_recurring` conserva `sales_order`/`so_detail` y el último periodo absorbe el redondeo. Proposals
	**no** genera los periodos siguientes (los produce el Auto Repeat nativo). Devuelve la lista de SI (sin
	guardar); vacía si ya están todas preparadas."""
	so = frappe.get_doc("Sales Order", sales_order)
	so.check_permission("read")
	if so.docstatus != 1:
		frappe.throw(_("La Orden de Venta debe estar formalizada."))
	anchor = getdate(so.transaction_date)
	doc_term = _doc_term_for_so(so)
	ev_cache: dict = {}
	groups: dict = {}  # (intervalo, cuenta) → [(renglón, importe periodo 0)] — una cadencia por grupo
	has_recurring = False
	for it in so.items:
		if not it.get("quotation_item"):
			continue
		cond = _recurring_conditions(it.quotation_item)
		if not cond:
			continue
		has_recurring = True
		if _initial_already_prepared(it.name):
			continue  # idempotencia: esa cadencia ya tiene su inicial
		line = _engine_sold_line(it.quotation_item, ev_cache)
		if not line:
			continue
		# Importe por periodo en MONEDA DEL DOCUMENTO: importe autorizado del renglón de la OV (`it.amount`)
		# repartido sobre las ocurrencias del motor; sin tipo de cambio ajeno.
		amounts = _period_amounts(flt(it.amount), len(_period_dates(cond, anchor, doc_term)))
		if not amounts:
			continue
		key = (
			cond.get("proposal_billing_interval") or "Month",
			cint(cond.get("proposal_billing_interval_count") or 1),
		)
		groups.setdefault(key, []).append((it, amounts[0]))
	if not has_recurring:
		frappe.throw(_("La Orden de Venta no tiene renglones recurrentes contractuales."))
	return [_build_invoice(so, entries, anchor) for entries in groups.values() if entries]

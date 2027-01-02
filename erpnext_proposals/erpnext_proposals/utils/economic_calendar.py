# Copyright (c) 2026, Consultoria en Negocios y Aplicaciones and contributors
# For license information, please see license.txt

"""Motor de la Evaluación Económica por periodos relativos (ADR-0018, Fase 2A).

Construye un calendario **relativo** `Mes 0…N` a partir de capturas que ya existen en la Quotation —Items
vendidos (ingreso), Required Items (costo), costo externo de Fase 1, Scope Items (costo laboral)— más el
**comportamiento económico** configurado por Company (`Proposal Settings`) y el **plazo contractual**. NO se
captura nada financiero por línea. Es de **solo cálculo**: no persiste ningún calendario.

Diseño extensible: el importe por periodo se resuelve vía ``_line_amount_for_period`` (hoy constante) para
no cerrar la puerta a escalamiento / FX / tasas por periodo (Fase 2C) sin agregarlos ahora.

Freeze: en Borrador se resuelve el comportamiento/cadencia en vivo desde el Proposal Settings vigente; en
documentos **submitted** (En Revisión en adelante) se usa **exclusivamente** el snapshot congelado por línea,
de modo que cambios posteriores de configuración no alteran la propuesta histórica.
"""

import frappe
from frappe import _
from frappe.utils import cint, flt

from erpnext_proposals.erpnext_proposals.utils.cost_matrix import get_category_cost
from erpnext_proposals.erpnext_proposals.utils.item_cost import resolve_external_cost
from erpnext_proposals.erpnext_proposals.utils.quotation import (
	ONE_TIME,
	_economic_behavior_for_item,
)

DAYS_PER_MONTH = 30
# Tolerancia de reconciliación (moneda). Absorbe residuos de float en el reparto proporcional del esfuerzo;
# muy por debajo de un centavo de relevancia. Las invariantes fallan si el descuadre supera esto.
_RECON_TOL = 0.05


class EconomicEvaluationError(frappe.ValidationError):
	"""La evaluación económica no reconcilia — nunca se presentan números inconsistentes en silencio."""


# Meses por unidad de intervalo. Sub-mensual (Week/Day) se redondea a mensual (mínimo 1) porque el
# calendario es mensual; documentado en ADR-0018.
_MONTHS_PER_INTERVAL = {"Month": 1.0, "Year": 12.0, "Week": 7.0 / DAYS_PER_MONTH, "Day": 1.0 / DAYS_PER_MONTH}
_SUPPORTED_INTERVALS = ("Month", "Year", "Week", "Day")


def _assert_recurring_valid(interval, count, term, label, company) -> None:
	"""Una cadencia recurrente **inválida** o **sin plazo** es un ERROR de configuración (ADR-0018 hardening):
	nunca fallback silencioso a mensual ni plazo inferido. Identifica el componente afectado. Se llama solo
	para líneas con comportamiento efectivo ``recurring`` (MRC)."""
	comp = " " + _("(compañía {0})").format(company) if company else ""
	if interval not in _SUPPORTED_INTERVALS:
		frappe.throw(
			_("Componente recurrente '{0}'{1}: intervalo '{2}' inválido. Debe ser uno de: {3}.").format(
				label, comp, interval or _("vacío"), ", ".join(_SUPPORTED_INTERVALS)
			),
			EconomicEvaluationError,
			title=_("Cadencia inválida"),
		)
	if not count or cint(count) <= 0:
		frappe.throw(
			_(
				"Componente recurrente '{0}'{1}: 'cada N intervalos' debe ser mayor que 0 (recibido: {2})."
			).format(label, comp, count),
			EconomicEvaluationError,
			title=_("Cadencia inválida"),
		)
	if cint(term) <= 0:
		frappe.throw(
			_(
				"Componente recurrente (MRC) '{0}'{1} requiere un plazo contractual válido (> 0 meses). "
				"Captura 'Plazo contractual (meses)' en la Quotation."
			).format(label, comp),
			EconomicEvaluationError,
			title=_("Falta plazo contractual"),
		)


def _step_months(interval: str | None, count: int | None) -> int:
	"""Paso en meses de una cadencia **ya validada** (``_assert_recurring_valid``). Month/1→1 (mensual);
	Year/1→12; Month/3→3. Los `max`/fallbacks son defensa en profundidad; la cadencia inválida ya se rechazó
	antes en la evaluación."""
	factor = _MONTHS_PER_INTERVAL.get(interval or "Month", 1.0)
	return max(1, round((count or 1) * factor))


def _occurrence_periods(behavior: str, step: int, term: int) -> list:
	"""Periodos (relativos) en los que ocurre el cargo. one_time/infrastructure → solo Mes 0. recurring →
	Mes 0, step, 2·step, … dentro del plazo. Sin plazo (term≤0) un recurrente degenera a un único Mes 0."""
	if behavior == "recurring":
		horizon = term if term and term > 0 else 1
		return list(range(0, horizon, max(1, step)))
	return [0]


def _parse_offset_days(value) -> int:
	"""`planned_start_offset_days` es Data/string (ADR-0017): parseo defensivo a entero ≥ 0."""
	try:
		# str(value) siempre produce una cadena → float() solo puede lanzar ValueError (nunca TypeError);
		# un único tipo evita la sintaxis de tupla (portabilidad entre versiones de Python/CI).
		return max(0, int(float(str(value).strip())))
	except ValueError:
		return 0


def _round_days(x: float) -> int:
	"""Redondeo determinista a días enteros para el reescalado temporal de la sensibilidad de duración. Usa
	``int(x + 0.5)`` (medio hacia arriba) en lugar de ``round`` (banker's rounding) para que escenarios
	simétricos reconcilien de forma estable y reproducible entre plataformas (ADR-0018 Fase 2C)."""
	return int(flt(x) + 0.5)


def _line_amount_for_period(amount: float, period: int, occurrences: set) -> float:
	"""Semilla de extensibilidad: importe de una línea en un periodo. Hoy constante (mismo importe en cada
	ocurrencia); Fase 2C podrá inyectar escalamiento/FX como función de ``period`` sin rediseñar el motor."""
	return flt(amount) if period in occurrences else 0.0


def _split_even(total: float, n: int) -> list:
	"""Reparte ``total`` en ``n`` partes de 2 decimales cuya SUMA es EXACTAMENTE ``total`` (overhaul NCE:
	distribución de un importe contractual fijo sobre el plazo sin deriva de redondeo). Las primeras n-1
	partes son ``round(total/n, 2)`` y la última absorbe el remanente."""
	if n <= 0:
		return []
	total = flt(total)
	base = flt(total / n, 2)
	parts = [base] * (n - 1)
	parts.append(flt(total - base * (n - 1), 2))
	return parts


def _distribute_over_months(offset_days: int, duration_days: int, is_milestone, cost: float) -> dict:
	"""**Regla ÚNICA** de distribución temporal del costo de esfuerzo (ADR-0018). Devuelve ``{mes: importe}``:

	- ``cost == 0`` → vacío;
	- milestone o ``duration ≤ 0`` → costo puntual en ``floor(offset/30)``;
	- si no, reparto **proporcional** por solapamiento de días en ventanas de 30 días. Conserva el total.

	Nunca descarta costo: si la ejecución rebasa el plazo contractual, los meses resultantes siguen presentes
	(el horizonte del calendario se expande para incluirlos; la evaluación además emite una advertencia)."""
	if not cost:
		return {}
	if is_milestone or duration_days <= 0:
		return {offset_days // DAYS_PER_MONTH: cost}
	first = offset_days // DAYS_PER_MONTH
	last = (offset_days + duration_days - 1) // DAYS_PER_MONTH
	out: dict = {}
	for m in range(first, last + 1):
		mstart, mend = m * DAYS_PER_MONTH, (m + 1) * DAYS_PER_MONTH
		overlap = max(0, min(offset_days + duration_days, mend) - max(offset_days, mstart))
		if overlap:
			out[m] = cost * (overlap / duration_days)
	return out


def _labor_rate_source(row, is_frozen: bool, company=None) -> tuple:
	"""Tarifa laboral por hora + **fuente**: usa el valor MATERIALIZADO en la fila si existe; si no, vivo.

	Flujo nuevo: la tarifa se materializa en Draft (marcador ``rate_source`` presente — ``costing_rate=0``
	es un 0 legítimo, por eso el marcador es la fuente, no la tarifa) y queda inmutable por docstatus. Solo
	se resuelve en vivo cuando la fila NO está materializada, por **categoría** (``Employee Grade``) vía
	Proposal Cost Matrix de la ``Company`` (ADR-0039; Designation ya no interviene). Compat legacy: una fila
	submitted con ``rate_locked`` también cuenta como materializada."""
	if row.get("rate_source") or (is_frozen and row.get("rate_locked")):
		return flt(row.get("costing_rate")), (row.get("rate_source") or "frozen")
	if is_frozen:
		# Formalizado sin tarifa materializada → fail-closed (nunca fallback silencioso a la Cost Matrix).
		frappe.throw(
			_(
				"Propuesta formalizada con tarifa laboral sin materializar en la actividad '{0}'. "
				"Una propuesta formal no puede resolver costos desde datos vivos."
			).format(row.get("code") or row.get("scope_item") or row.get("title"))
		)
	rate, source = get_category_cost(company, row.get("grade"))
	return flt(rate), source


def _external_rate_source(
	item_code, uom, txn, is_frozen: bool, locked, frozen_rate, frozen_source, company=None
) -> tuple:
	"""Costo externo por unidad (en moneda BASE) + **fuente**: usa el valor MATERIALIZADO en la fila si
	existe; si no, vivo.

	Marcador de materializado: ``frozen_source`` presente. Compat legacy: submitted con ``locked`` también
	cuenta. En Borrador resuelve pricing nativo en vivo (ya normalizado a base); en formalizado sin
	materializar, fail-closed."""
	if frozen_source or (is_frozen and locked):
		return flt(frozen_rate), (frozen_source or "frozen")
	if is_frozen:
		frappe.throw(
			_(
				"Propuesta formalizada con costo externo sin materializar en el Item '{0}'. "
				"Una propuesta formal no puede resolver costos desde datos vivos."
			).format(item_code)
		)
	ec = resolve_external_cost(item_code, uom, txn, company)
	return flt(ec.amount or 0), ec.source


def _labor_by_month(doc, is_frozen: bool) -> dict:
	"""Costo laboral por mes relativo (agregado). Proyección de ``_scope_effort`` — **misma fuente única** de
	reparto (``_distribute_over_months``); no reimplementa la distribución."""
	return _scope_effort(doc, is_frozen)[2]


def _effective_behavior(row, item_code, is_frozen: bool, company, frozen_fields) -> tuple:
	"""Comportamiento efectivo de una línea: usa el MATERIALIZADO en la fila si existe; si no, vivo.

	Marcador: el campo de behavior presente (siempre no vacío tras materializar en Draft)."""
	b_field, i_field, c_field = frozen_fields
	if row.get(b_field):
		return (row.get(b_field), row.get(i_field) or None, cint(row.get(c_field)) or None)
	if is_frozen:
		frappe.throw(
			_(
				"Propuesta formalizada con comportamiento económico sin materializar en el Item '{0}'. "
				"Una propuesta formal no puede resolver desde datos vivos."
			).format(item_code)
		)
	return _economic_behavior_for_item(item_code, company)


def _effective_commitment(row, item_code, is_frozen: bool, company, field, doc_term: int = 0) -> int:
	"""Compromiso contractual (meses) efectivo de una línea, con **precedencia**: 1) MATERIALIZADO en la fila;
	2) (Draft) vivo por Item/regla (``_commitment_for_item``); 3) **PLAZO POR-DOCUMENTO**
	(``proposal_contract_term_months``). El compromiso por-línea solo **OVERRIDE** al plazo del documento
	cuando está definido; si no, se conserva el comportamiento histórico (plazo del documento). Un recurrente
	sin NINGUNO de los tres → 0 → el gate de recurrencia lo convierte en error claro (nunca NRC silencioso)."""
	if row.get(field):
		return cint(row.get(field))
	if not is_frozen:
		from erpnext_proposals.erpnext_proposals.utils.quotation import _commitment_for_item

		live = cint(_commitment_for_item(item_code, company) or 0)
		if live:
			return live
	return cint(doc_term or 0)


def _effective_distribute(row, item_code, is_frozen: bool, company, behavior_field, dist_field) -> bool:
	"""Indicador de distribución efectivo de una línea (overhaul NCE): usa el MATERIALIZADO en la fila si la
	economía ya está materializada (marcador: ``behavior_field`` presente) o si está congelada; en Draft sin
	materializar resuelve en vivo por la misma precedencia (``_distribute_for_item``)."""
	if row.get(behavior_field) or is_frozen:
		return bool(row.get(dist_field))
	from erpnext_proposals.erpnext_proposals.utils.quotation import _distribute_for_item

	return _distribute_for_item(item_code, company)


# Presentación: terminología del cliente (el motor sigue usando one_time/recurring/infrastructure).
GROUP_LABELS = {"one_time": "NRC", "recurring": "MRC", "infrastructure": "CAPEX"}
_ITEMS_FROZEN_FIELDS = (
	"proposal_economic_behavior",
	"proposal_billing_interval",
	"proposal_billing_interval_count",
)
_REQUIRED_FROZEN_FIELDS = ("economic_behavior", "billing_interval", "billing_interval_count")
_ITEMS_COMMITMENT_FIELD = "proposal_commitment_months"
_REQUIRED_COMMITMENT_FIELD = "commitment_months"


def group_label(behavior: str) -> str:
	"""Mapea el comportamiento interno a la agrupación visible del cliente (NRC/MRC/CAPEX)."""
	return GROUP_LABELS.get(behavior, "NRC")


def _cadence_label(interval: str | None, count: int | None) -> str:
	c = count or 1
	unit = {
		"Month": ("Mensual", "meses"),
		"Year": ("Anual", "años"),
		"Week": ("Semanal", "semanas"),
		"Day": ("Diario", "días"),
	}
	name, plural = unit.get(interval or "Month", ("Mensual", "meses"))
	return name if c == 1 else f"Cada {c} {plural}"


def _scope_effort(doc, is_frozen: bool, scope_scale: float = 1.0, default_duration_days: int = 0):
	"""Detalle de esfuerzo por Quotation Scope Item + labor total atribuible por item_code.

	Devuelve ``(effort_rows, labor_by_item, labor_by_month, hours_by_month)``. Reusa la misma regla de
	distribución que el calendario (``_labor_by_month``) para consistencia.

	``scope_scale`` (capa de sensibilidad de duración, ADR-0018 Fase 2C): factor temporal aplicado a
	offset/duración de cada actividad SIN alterar horas, tarifa ni costo. El reparto (`_distribute_over_months`)
	conserva el total, por lo que ``hours`` y ``cost`` totales son invariantes al factor; solo cambia CUÁNDO se
	reconocen. Guardas: los milestones solo se reposicionan (no escalan duración); las duraciones positivas
	escaladas tienen piso de 1 día (no se evaporan). Con ``scope_scale == 1.0`` el resultado es idéntico al
	base (sin regresión)."""
	effort_rows = []
	labor_by_item: dict = {}
	labor_by_month: dict = {}
	hours_by_month: dict = {}
	# Inc-13: duración INDIVIDUAL por componente (días) = `proposal_commitment_months` de la línea vendida x 30.
	# Una actividad SIN cronograma propio distribuye su esfuerzo sobre la duración de SU componente (por
	# `item_code`); si el componente no declara duración individual, cae al plazo general (`default_duration_days`).
	# NO cambia horas/tarifas/costos totales (el reparto conserva el total), ni recurrencia, ni conciliación;
	# tampoco toca los cronogramas explícitos (offset/duración/hito), que se respetan tal cual.
	_component_duration_days = {
		it.item_code: cint(it.get("proposal_commitment_months")) * DAYS_PER_MONTH
		for it in (doc.get("items") or [])
		if it.get("item_code") and cint(it.get("proposal_commitment_months")) > 0
	}
	for row in doc.get("quotation_scope_items") or []:
		if not (row.get("include_in_proposal") or row.get("is_internal_cost_task")):
			continue
		rate, rate_source = _labor_rate_source(row, is_frozen, doc.get("company"))
		hours = flt(row.get("estimated_hours"))
		cost = hours * rate
		offset = _parse_offset_days(row.get("planned_start_offset_days"))
		dur = cint(row.get("planned_duration_days"))
		milestone = 1 if row.get("is_milestone") else 0
		# Opción A (punto 14): si la actividad NO tiene cronograma definido (sin offset, sin duración, no
		# hito), se distribuye UNIFORMEMENTE sobre la duración de la propuesta reusando la MISMA regla única
		# (`_distribute_over_months`). No usa ni exige los campos legacy de cronograma (si hay cronograma
		# definido, se respeta sin cambios). Conserva horas y costo totales: el reparto preserva el total.
		if not milestone and dur <= 0 and offset == 0:
			# ADR-0041 (independencia temporal entre componentes): la actividad sin cronograma propio se
			# distribuye sobre la duración de SU componente (compromiso de la línea). Un componente COMERCIAL
			# sin duración propia NO hereda el plazo general ni la duración de otro componente: su esfuerzo
			# queda en Mes 0 (entrega única). SOLO la coordinación TRANSVERSAL interna (`is_internal_cost_task`,
			# p. ej. PMO) abarca el plazo del proyecto (duración general derivada), por su naturaleza.
			_comp_dur = _component_duration_days.get(row.get("item_code"))
			if not _comp_dur and row.get("is_internal_cost_task"):
				_comp_dur = default_duration_days
			if _comp_dur and _comp_dur > 0:
				dur = _comp_dur
		# Sensibilidad de duración: reescalado temporal in-memory. El offset SIEMPRE escala; la duración solo
		# escala si es positiva y la actividad no es un hito (piso 1 día). Horas y costo NO se tocan → las
		# invariantes de total quedan garantizadas por `_distribute_over_months` (conserva el total).
		offset_s = _round_days(offset * scope_scale)
		dur_s = dur if (milestone or dur <= 0) else max(1, _round_days(dur * scope_scale))
		alloc = _distribute_over_months(offset_s, dur_s, milestone, cost)  # reparto de COSTO (fuente única)
		alloc_hours = _distribute_over_months(
			offset_s, dur_s, milestone, hours
		)  # mismas ponderaciones (HORAS)
		for m, c in alloc.items():
			labor_by_month[m] = labor_by_month.get(m, 0.0) + c
		for m, h in alloc_hours.items():
			hours_by_month[m] = hours_by_month.get(m, 0.0) + h
		item_code = row.get("item_code")
		labor_by_item[item_code] = labor_by_item.get(item_code, 0.0) + cost
		effort_rows.append(
			{
				# Datos HUMANOS (auditoría de mano de obra): actividad + categoría que ejecuta.
				"activity": row.get("title") or row.get("code"),
				"grade": row.get("grade"),  # categoría (perfil de costeo — ADR-0039)
				"hours": hours,
				"rate": rate,
				"rate_source": rate_source,
				"cost": cost,
				"offset_days": offset,
				"duration_days": dur,
				"is_milestone": milestone,
				"periods": sorted(alloc.keys()),
				"alloc": {
					int(m): c for m, c in alloc.items()
				},  # importe por periodo (fuente para trazabilidad)
				# Detalle técnico secundario (trazabilidad de sistema).
				"scope_item": row.get("scope_item"),
				"item_code": item_code,
				"phase": row.get("phase"),
			}
		)
	# Esfuerzo OPERATIVO: las actividades que Proposals materializa como Tasks «Entregar» (ocurrencia vendida
	# sin alcance) entran en la evaluación con la MISMA lógica que las genera en el Project
	# (`operative_occurrences`) — una sola definición para ambos. Hoy con horas y costo 0 (el esfuerzo operativo
	# aún no se parametriza): aparecen en el listado de Mano de obra SIN alterar labor/calendario ni la
	# reconciliación. `rate_source="operativa"` marca un 0 legítimo (no un costo DESCONOCIDO → el QC §4.7 no lo
	# señala). `scope_scale` no aplica (0 h). Atribuidas a su línea por `item_code` (APU).
	from erpnext_proposals.erpnext_proposals.utils.project import operative_occurrences

	for act in operative_occurrences(doc):
		effort_rows.append(
			{
				"activity": act["subject"],
				"grade": None,
				"hours": flt(act["hours"]),
				"rate": 0.0,
				"rate_source": "operativa",
				"cost": 0.0,
				"offset_days": 0,
				"duration_days": 0,
				"is_milestone": 0,
				"periods": [],
				"alloc": {},
				"scope_item": None,
				"item_code": act["item_code"],
				"phase": None,
			}
		)
	return effort_rows, labor_by_item, labor_by_month, hours_by_month


def get_economic_evaluation_presented(quotation_name: str) -> dict:
	"""Igual que ``get_economic_evaluation`` pero expresado en la MONEDA DE LA COTIZACIÓN (presentación).
	SOLO para display (Print Format / reporte de rentabilidad): el núcleo y el contrato económico del
	Project siguen consumiendo ``get_economic_evaluation`` en moneda base (ADR-0024). Idempotente/no-op si
	la cotización ya está en moneda base."""
	return present_in_quote_currency(get_economic_evaluation(quotation_name))


def get_economic_calendar(quotation_name: str) -> dict:
	"""Calendario económico por periodos — **proyección** del modelo único ``get_economic_evaluation``.

	Fuente ÚNICA de cálculo: no recalcula por su cuenta (evita drift entre Script Report, Quotation JS y
	Print Format). Devuelve ``{currency, term_months, horizon, is_frozen, periods:[{period,revenue,external,
	labor,total_cost,margin}], totals}`` — el calendario financiero puro, sin desglose de componentes.
	"""
	# Capa de DISPLAY: presentar en moneda de la cotización (opt-in; el núcleo y el contrato del Project
	# siguen en base). Idempotente y no-op si la cotización ya está en moneda base.
	ev = present_in_quote_currency(get_economic_evaluation(quotation_name))
	periods = [
		{
			"period": p["period"],
			"revenue": p["revenue"],
			"external": p["external"],
			"labor": p["labor"],
			"total_cost": p["total_cost"],
			"margin": p["margin"],
			"financial_cost": p.get("financial_cost", 0.0),
			"total_cost_with_financing": p.get("total_cost_with_financing", p["total_cost"]),
			"margin_after_financing": p.get("margin_after_financing", p["margin"]),
		}
		for p in ev["periods"]
	]
	return {
		"currency": ev["currency"],
		"term_months": ev["term_months"],
		"horizon": ev["horizon"],
		"economic_horizon_months": ev["economic_horizon_months"],
		"is_frozen": ev["is_frozen"],
		"periods": periods,
		"totals": ev["totals"],
		"financing": ev["financing"],
	}


# Etiqueta de la UNIDAD del periodo recurrente (meses por cargo → nombre legible). Solo presentación.
_PERIOD_UNIT = {
	1: "mes",
	2: "bimestre",
	3: "trimestre",
	4: "cuatrimestre",
	6: "semestre",
	12: "año",
	24: "bienio",
	36: "trienio",
}


def _temporal_rows(groups: dict, effort_rows: list, financing: dict | None) -> list:
	"""Proyección DESCRIPTIVA de la trazabilidad temporal: **una fila por patrón/componente** (no por mes).
	Colapsa la repetición mensual de MRC/recurrentes en un rango ``Desde…Hasta``; el esfuerzo distribuido lleva
	su rango real; el financiamiento resume los intereses (el detalle mes a mes vive en la amortización). No
	recalcula nada: solo re-expresa la temporalidad de datos ya calculados."""
	rows = []
	for gk in ("NRC", "MRC", "CAPEX"):
		for line in groups[gk]["lines"]:
			occ = line.get("impact_periods") or [0]
			is_rec = line["behavior"] == "recurring"
			# Periodicidad REAL del recurrente: meses por cargo = compromiso / nº de cargos. Presentación de la
			# frecuencia y la UNIDAD correctas (p. ej. una línea anual → "Anual" / "año", no siempre "/mes").
			# Solo re-expresa datos ya calculados; NO altera importes ni totales.
			period_months = (
				(cint(line.get("commitment")) // line["occurrences"])
				if (is_rec and line.get("occurrences"))
				else 0
			)
			unit = (
				(_PERIOD_UNIT.get(period_months) or (f"{period_months} meses" if period_months else None))
				if is_rec
				else None
			)
			freq = (line.get("cadence") or "Recurrente") if is_rec else "Único"
			if line["revenue"]:
				rows.append(
					{
						"type": "Ingreso",
						"component": f"{line['group']} · {line['label']}",
						"from": occ[0],
						"to": occ[-1],
						"frequency": freq,
						"amount": line["revenue_per_period"] if is_rec else line["revenue"],
						"monthly": bool(is_rec and period_months == 1),
						"unit": unit,
					}
				)
			if line["external"]:
				rows.append(
					{
						"type": "Costo requerido" if line["origin"] == "required" else "Costo externo",
						"component": line["label"],
						"from": occ[0],
						"to": occ[-1],
						"frequency": freq,
						"amount": line["external_per_period"] if is_rec else line["external"],
						"monthly": bool(is_rec and period_months == 1),
						"unit": unit,
					}
				)
	for er in effort_rows:
		ps = er.get("periods") or [0]
		rows.append(
			{
				"type": "Esfuerzo",
				"component": er["activity"],
				"item_code": er.get("item_code"),
				"from": ps[0],
				"to": ps[-1],
				"frequency": "Único" if len(ps) == 1 else "Distribuido",
				"amount": er["cost"],
				"monthly": False,
			}
		)
	if financing:
		if flt(financing["fees"]):
			rows.append(
				{
					"type": "Financiamiento",
					"component": "Comisión de apertura",
					"from": 0,
					"to": 0,
					"frequency": "Único",
					"amount": financing["fees"],
					"monthly": False,
				}
			)
		int_periods = [s["period"] for s in financing["schedule"] if flt(s["interest"]) > 0]
		if int_periods:
			rows.append(
				{
					"type": "Financiamiento",
					"component": "Intereses",
					"from": min(int_periods),
					"to": max(int_periods),
					"frequency": "Según amortización",
					"amount": financing["total_interest"],
					"monthly": False,
				}
			)
	return rows


@frappe.whitelist()
def get_economic_evaluation(quotation_name: str) -> dict:
	"""Modelo RICO de la Evaluación Económica para presentación (ADR-0018 Fase 2A): resumen, composición por
	agrupación del cliente **NRC/MRC/CAPEX**, tabla de esfuerzo (Scope Items), calendario `Mes 0…N` con
	**trazabilidad** por componente. Misma matemática que ``get_economic_calendar`` (comparten helpers);
	añade agrupación y desglose para la vista integrada en la Quotation y el Print Format. Solo lectura.

	La agrupación es **presentación**: la naturaleza se infiere del comportamiento efectivo por línea
	(`one_time`→NRC, `recurring`→MRC, `infrastructure`→CAPEX). El importe sale de la propuesta; sin re-captura.

	Este wrapper carga la Quotation y delega en ``_evaluate_doc`` con el plazo contractual persistido y sin
	reescalado (``scope_scale=1.0``): el comportamiento base es idéntico (sin regresión).
	"""
	doc = frappe.get_doc("Quotation", quotation_name)
	doc.check_permission("read")
	return _evaluate_doc(doc, term=cint(doc.get("proposal_contract_term_months")), scope_scale=1.0)


def _evaluate_doc(doc, *, term: int, scope_scale: float = 1.0, base_term: int | None = None) -> dict:
	"""Núcleo de cálculo de la Evaluación Económica sobre un doc **ya cargado**. Parametrizado por:

	- ``term``: plazo (meses) que controla las ocurrencias MRC, el horizonte base y el plazo de amortización
	  del financiamiento de CAPEX.
	- ``scope_scale``: factor de reescalado temporal del esfuerzo para la sensibilidad de duración
	  (``D / base_D``). ``1.0`` = evaluación base.
	- ``base_term``: plazo contractual **base** de la propuesta; señala que estamos en un escenario de
	  sensibilidad cuando ``term != base_term``. El **compromiso comercial** de los recurrentes es contractual
	  y **fijo**: conserva su número de cargos e importe por periodo en todos los escenarios (no se
	  venden/compran meses). Lo que varía con la duración de EJECUCIÓN es el esfuerzo (reescalado temporal,
	  horas/costo totales intactos) y las líneas distribuidas SIN compromiso explícito. Así TCV, ingreso total
	  y costo externo total **no cambian** entre escenarios. Si es ``None`` se toma ``base_term = term`` →
	  evaluación normal (base sin regresión).

	No persiste nada y no muta ``doc`` (offsets/duraciones se escalan al vuelo dentro de ``_scope_effort``).
	Solo lectura."""
	if base_term is None:
		base_term = term
	# "Congelado" = propuesta FORMAL (docstatus=1 CON proposal_template). Una Quotation submitted SIN
	# template no es propuesta formal (nunca materializa economía) → se resuelve en vivo, sin fail-closed.
	is_frozen = doc.docstatus == 1 and bool(doc.get("proposal_template"))
	company = doc.get("company")
	# ADR-0024: la Evaluación Económica opera y se expresa en la moneda BASE de la Company (moneda canónica).
	# Los costos externos ya vienen normalizados a base; el INGRESO (net_amount) está en Quotation.currency y
	# se convierte a base con el ``conversion_rate`` NATIVO (quotation→base). Misma moneda → factor 1
	# (caso MXN/MXN idéntico). Monedas distintas SIN conversion_rate → fail-closed (nunca 1.0 implícito).
	doc_currency = doc.get("currency")
	base_currency = (
		(frappe.db.get_value("Company", company, "default_currency") if company else None)
		or doc_currency
		or "MXN"
	)
	if not doc_currency or doc_currency == base_currency:
		to_base = 1.0
	else:
		to_base = flt(doc.get("conversion_rate"))
		if not to_base:
			frappe.throw(
				_(
					"La Cotización {0} usa {1} pero no tiene conversion_rate para normalizar a la moneda base {2}. "
					"Sin tipo de cambio no se puede evaluar la economía (fail-closed)."
				).format(doc.name, doc_currency, base_currency)
			)
	# La evaluación se expresa en moneda base (todas las magnitudes ya normalizadas).
	currency = base_currency
	txn = doc.get("transaction_date")

	effort_rows, labor_by_item, labor_by_month, hours_by_month = _scope_effort(
		doc, is_frozen, scope_scale, default_duration_days=max(0, cint(term)) * DAYS_PER_MONTH
	)
	max_labor_month = max(labor_by_month) if labor_by_month else 0

	# Guard de captura (reconciliación APU): el esfuerzo/mano de obra se agrega por `item_code` (labor_by_item).
	# Si un MISMO Item con labor aparece en más de un renglón VENDIDO, ese labor no puede atribuirse sin
	# ambigüedad por renglón y el puente APU no reconcilia. En vez de repartir el costo (lo que distorsionaría
	# los márgenes por renglón), se exige capturar esos componentes en UN SOLO renglón. Aviso claro y accionable;
	# NO se tocan totales, tolerancias ni `_assert_reconciled`. Solo se dispara en esa condición exacta.
	_sold_counts: dict = {}
	for _it in doc.get("items") or []:
		if _it.get("item_code"):
			_sold_counts[_it.item_code] = _sold_counts.get(_it.item_code, 0) + 1
	_dup_with_labor = sorted(
		code for code, nrows in _sold_counts.items() if nrows > 1 and flt(labor_by_item.get(code, 0.0)) > 0
	)
	if _dup_with_labor:
		frappe.throw(
			_(
				"Un mismo producto con esfuerzo/mano de obra aparece en varios renglones vendidos y debe "
				"capturarse en UN SOLO renglón: consolida la cantidad y la duración en un único renglón. "
				"Producto(s) afectado(s): {0}."
			).format(", ".join(_dup_with_labor)),
			title=_("Componente repetido con mano de obra"),
		)

	def _scenario_commitment(commitment: int) -> int:
		"""Compromiso COMERCIAL de la línea: es **contractual y fijo**, independiente de la duración de
		EJECUCIÓN del proyecto. En sensibilidad de duración **NO se reescala** con ``term/base_term``.

		Antes se devolvía ``round(commitment * term / base_term)``: al extender la ejecución (p. ej. base 12 →
		escenario 18) un compromiso de 12 cargos recurrentes se mostraba como 18 cargos diluidos. Eso desvirtúa
		el compromiso comercial (el cliente contrató 12 cargos al precio mensual real, no 18 más baratos) y
		confunde *duración de ejecución* con *compromiso contractual*. Ahora el compromiso se mantiene fijo: los
		recurrentes conservan su número de cargos y su importe por periodo en todos los escenarios (TCV y horas
		totales invariantes; solo varían el esfuerzo reescalado y las líneas SIN compromiso explícito que siguen
		el horizonte del proyecto)."""
		if not commitment:
			return 0
		return cint(commitment)

	# Pre-pass: compromiso por LÍNEA de los recurrentes → el horizonte cubre el compromiso más largo
	# (contratos mixtos 12/24/36+). NRC/CAPEX no aportan horizonte (ocurren solo en Mes 0).
	_scenario_commitments = []
	for _r in doc.get("items") or []:
		_b = _effective_behavior(_r, _r.item_code, is_frozen, company, _ITEMS_FROZEN_FIELDS)[0]
		if _b == "recurring":
			_scenario_commitments.append(
				_scenario_commitment(
					_effective_commitment(
						_r, _r.item_code, is_frozen, company, _ITEMS_COMMITMENT_FIELD, base_term
					)
				)
			)
	for _r in doc.get("required_items") or []:
		_b = _effective_behavior(_r, _r.item, is_frozen, company, _REQUIRED_FROZEN_FIELDS)[0]
		if _b == "recurring":
			_scenario_commitments.append(
				_scenario_commitment(
					_effective_commitment(
						_r, _r.item, is_frozen, company, _REQUIRED_COMMITMENT_FIELD, base_term
					)
				)
			)
	max_commitment = max(_scenario_commitments) if _scenario_commitments else 0
	horizon = max(term, max_labor_month + 1, max_commitment, 1)

	periods = [
		{
			"period": m,
			"revenue": 0.0,
			"external": 0.0,
			"labor": 0.0,
			"revenue_components": [],
			"external_components": [],
			"labor_components": [],
		}
		for m in range(horizon)
	]
	groups = {
		g: {"lines": [], "revenue": 0.0, "external": 0.0, "labor": 0.0, "margin": 0.0}
		for g in ("NRC", "MRC", "CAPEX")
	}

	def _add_line(
		item_code,
		label,
		qty,
		origin,
		behavior,
		interval,
		count,
		commitment,
		revenue_amt,
		ext_rate,
		ext_source,
		economic_state="",
		distribute=False,
		source_row=None,
		source_item_row=None,
	):
		grp = group_label(behavior)
		step = _step_months(interval, count)
		sc = _scenario_commitment(commitment)
		# Overhaul NCE: one_time DISTRIBUIDO → el importe TOTAL se reparte en partes iguales sobre el
		# compromiso de la línea (o el plazo del documento si la línea no lo tiene), en vez de concentrarse
		# en Mes 0. TCV intacto (Σ periodos == total). Es proyección de rentabilidad, no facturación.
		is_distributed = behavior == "one_time" and bool(distribute)
		if is_distributed:
			span = sc if sc > 0 else (term if term and term > 0 else 0)
			occ = list(range(0, max(0, min(span, horizon)))) or [0]
		else:
			occ = [p for p in _occurrence_periods(behavior, step, sc) if p < horizon]
		ext_amt = flt(ext_rate) * flt(qty or 0)
		n = len(occ)
		if is_distributed and n >= 1:
			# one_time distribuido: reparto redondeo-seguro del total contractual en las n ocurrencias.
			rev_parts = _split_even(flt(revenue_amt), n)
			ext_parts = _split_even(ext_amt, n)
			eff_rev = rev_parts[0]
			eff_ext = ext_parts[0]
		elif behavior == "recurring":
			# Overhaul contractual (ADR-0028): el INGRESO `revenue_amt` es el importe CONTRACTUAL (total) de la
			# línea. El motor lo DISTRIBUYE (no multiplica): por-periodo FIJO = total ÷ ocurrencias del
			# compromiso base (p. ej. 9,600 / 12 = 800); la sensibilidad de duración varía solo el nº de
			# ocurrencias (n), no el por-periodo; en el escenario base (n == base_occ) Σ periodos == total.
			# El COSTO externo `ext_rate` sigue siendo POR PERIODO (costo del proveedor por ocurrencia): se
			# REPLICA por ocurrencia (x n = costo contractual), respetando que la periodicidad de compra la
			# fija su propio `step`/ocurrencias (puede diferir de la de venta).
			base_occ = len(_occurrence_periods(behavior, step, cint(commitment))) or 1
			eff_rev = flt(revenue_amt) / base_occ
			eff_ext = ext_amt
			rev_parts = [eff_rev] * n
			ext_parts = [eff_ext] * n
		else:
			# one_time único / infrastructure → Mes 0, importe completo.
			eff_rev = flt(revenue_amt)
			eff_ext = ext_amt
			rev_parts = [eff_rev] * n
			ext_parts = [eff_ext] * n
		for idx_p, p in enumerate(occ):
			rev_p = rev_parts[idx_p] if idx_p < len(rev_parts) else 0.0
			ext_p = ext_parts[idx_p] if idx_p < len(ext_parts) else 0.0
			if rev_p:
				periods[p]["revenue"] += rev_p
				periods[p]["revenue_components"].append(
					{"item_code": item_code, "label": label, "group": grp, "amount": rev_p}
				)
			if ext_p:
				periods[p]["external"] += ext_p
				periods[p]["external_components"].append(
					{
						"item_code": item_code,
						"label": label,
						"group": grp,
						"source": ext_source,
						"amount": ext_p,
					}
				)
		line_labor = flt(labor_by_item.get(item_code, 0.0))
		# Totales contractuales: distribuido → total exacto (Σ partes); recurrente/único → eff_* x n.
		if is_distributed:
			contractual_rev = flt(revenue_amt)
			contractual_ext = ext_amt
		else:
			contractual_rev = eff_rev * n
			contractual_ext = eff_ext * n
		qty_f = flt(qty) or 0.0
		# Campos DESCRIPTIVOS para las hojas NRC/MRC/CAPEX (no alteran totales ni el cálculo):
		# precio unitario de venta, periodos donde impacta y etiqueta legible, y si participa en la base
		# financiable (solo CAPEX con costo de adquisición > 0).
		unit_price = (eff_rev / qty_f) if qty_f else 0.0
		impact_label = "—" if not occ else (f"Mes {occ[0]}" if len(occ) == 1 else f"Mes {occ[0]}…{occ[-1]}")
		# Detalle de esfuerzo ATRIBUIBLE a esta línea (APU): las actividades de Scope cuyo `item_code` es el de
		# esta línea — vínculo demostrable (la Quotation Scope Item guarda su item_code). Σ de estos costos ==
		# `line_labor` (labor_by_item[item_code]); NO se recalcula ningún total, solo se re-agrupa lo que existe.
		line_effort = [
			{
				"activity": er["activity"],
				"grade": er["grade"],
				"hours": er["hours"],
				"rate": er["rate"],
				"cost": er["cost"],
				"periods": er["periods"],
			}
			for er in effort_rows
			if er.get("item_code") == item_code
		]
		# Resumen del esfuerzo por CATEGORÍA/grade dentro del componente (APU): "qué categorías y cuánto de
		# cada una". Agregación descriptiva del mismo `line_effort`; Σ == line_labor (no recalcula totales).
		_by_prof: dict = {}
		for er in line_effort:
			agg = _by_prof.setdefault(er["grade"] or "—", {"grade": er["grade"], "hours": 0.0, "cost": 0.0})
			agg["hours"] += flt(er["hours"])
			agg["cost"] += flt(er["cost"])
		effort_by_profile = list(_by_prof.values())
		# Distinción de PRESENTACIÓN (Inc-03): la línea tiene una DURACIÓN contractual (`commitment`, p. ej. 24m)
		# que puede diferir del COMPROMISO NATIVO del SKU (término propio de la licencia, p. ej. P1Y = 12m). La
		# duración contractual se cubre con ciclos del SKU: el 1º + sus RENOVACIONES. `sku_term`/`renewal_offsets`
		# son DESCRIPTIVOS (no alteran totales ni distribución); reutilizan `_commitment_for_item` y la MISMA
		# fórmula de offsets que el aprovisionamiento (`project._nce_renewal_offsets`: range(0, duración, término)).
		from erpnext_proposals.erpnext_proposals.utils.quotation import _commitment_for_item

		_sku_term = cint(_commitment_for_item(item_code, company) or 0) if behavior == "recurring" else 0
		_renewal_offsets = (
			list(range(0, cint(commitment), _sku_term))
			if (_sku_term and cint(commitment) > _sku_term)
			else []
		)
		line = {
			"item_code": item_code,
			"label": label,
			"origin": origin,  # "sold" (Quotation Item) | "required" (Proposal Required Item)
			"source_row": source_row,  # fila de origen (Proposal Required Item) para trazabilidad de compra
			# ADR-0039/0040 · atribución APU: en una línea `required` external_input VINCULADA, el Quotation Item
			# padre (`source_item_row`). El post-paso integra su costo externo al margen de ESE componente vendido.
			"source_item_row": source_item_row,
			"attributed_to": None,  # (sold) se rellena al recibir un insumo vinculado; (required) su componente padre
			"attributed_external": 0.0,  # (sold) Σ costo externo de insumos vinculados integrados a este componente
			"attributed_inputs": [],  # (sold) sub-ítems de trazabilidad de los insumos vinculados integrados
			"qty": flt(qty),
			"unit_price": unit_price,
			"behavior": behavior,
			"group": grp,
			"cadence": _cadence_label(interval, count) if behavior == "recurring" else "—",
			"commitment": cint(commitment),
			# Compromiso NATIVO del SKU (término de la licencia) y ciclos/renovaciones que cubren la duración.
			"sku_term": _sku_term,
			"renewal_offsets": _renewal_offsets,  # meses de inicio de cada ciclo [0, término, 2·término…]
			"renewal_cycles": len(_renewal_offsets),  # nº de ciclos = 1er contrato + renovaciones
			# Overhaul NCE: línea one_time cuyo importe TOTAL se PROYECTA distribuido en el plazo (no Mes 0 ni
			# recurrente que multiplica). El PF la muestra distinto (no como "pagos obligatorios").
			"distributed": bool(is_distributed),
			# Overhaul NCE: indicador OPERATIVO de EXCEPCIÓN comercial (la línea tuvo condiciones económicas
			# cambiadas a mano en Borrador). La trazabilidad de ORIGEN se retiró por no tener función operativa.
			"economic_exception": (economic_state or "") == "exception",
			"occurrences": n,
			"impact_periods": list(occ),
			"impact_label": impact_label,
			"revenue_per_period": eff_rev,
			"external_per_period": eff_ext,
			"external_unit_cost": flt(ext_rate),
			"external_source": ext_source,
			"financeable": grp == "CAPEX" and contractual_ext > 0,
			"effort": line_effort,
			"effort_by_profile": effort_by_profile,
			"revenue": contractual_rev,
			"external": contractual_ext,
			"labor": line_labor,
			# Costo integrado del componente (APU) = costo externo + esfuerzo atribuible. NO incluye
			# financiamiento (se trata aparte). margin = ingreso - costo integrado (idéntico a external+labor).
			"integrated_cost": contractual_ext + line_labor,
			"margin": contractual_rev - contractual_ext - line_labor,
			"margin_pct": (
				(contractual_rev - contractual_ext - line_labor) / contractual_rev * 100.0
				if contractual_rev
				else 0.0
			),
		}
		groups[grp]["lines"].append(line)
		groups[grp]["revenue"] += contractual_rev
		groups[grp]["external"] += contractual_ext
		groups[grp]["labor"] += line_labor
		groups[grp]["margin"] += line["margin"]

	for row in doc.get("items") or []:
		behavior, interval, count = _effective_behavior(
			row, row.item_code, is_frozen, company, _ITEMS_FROZEN_FIELDS
		)
		commitment = _effective_commitment(
			row, row.item_code, is_frozen, company, _ITEMS_COMMITMENT_FIELD, base_term
		)
		label = row.get("item_name") or row.item_code
		if behavior == "recurring":
			_assert_recurring_valid(interval, count, commitment, label, company)
		revenue = (
			flt(row.get("net_amount") or row.get("amount") or (flt(row.get("rate")) * flt(row.get("qty"))))
			* to_base
		)
		ext_rate, ext_source = _external_rate_source(
			row.item_code,
			row.get("uom"),
			txn,
			is_frozen,
			row.get("proposal_cost_locked"),
			row.get("proposal_frozen_cost_rate"),
			row.get("proposal_frozen_cost_source"),
			company,
		)
		_add_line(
			row.item_code,
			label,
			row.get("qty"),
			"sold",
			behavior,
			interval,
			count,
			commitment,
			revenue,
			ext_rate,
			ext_source,
			row.get("proposal_economic_state"),
			_effective_distribute(
				row,
				row.item_code,
				is_frozen,
				company,
				"proposal_economic_behavior",
				"proposal_distribute_over_term",
			),
			# Trazabilidad de compra (ADR-0040): el `source_row` de la línea VENDIDA es su Quotation Item, para
			# que el Plan de compras resuelva el costo comprometido de un espejo `sold_mirror` (cuyo
			# `source_item_row` apunta aquí), ya que su costo vive en esta línea vendida, no en una línea required.
			source_row=row.name,
		)

	for row in doc.get("required_items") or []:
		# Espejo de abastecimiento (sold_mirror): su costo YA está contabilizado en la línea vendida de
		# origen. NO aporta costo económico aquí (evita doble conteo). Es solo registro/trazabilidad de compra.
		if row.get("requirement_kind") == "sold_mirror":
			continue
		behavior, interval, count = _effective_behavior(
			row, row.item, is_frozen, company, _REQUIRED_FROZEN_FIELDS
		)
		commitment = _effective_commitment(
			row, row.item, is_frozen, company, _REQUIRED_COMMITMENT_FIELD, base_term
		)
		label = (row.get("item") or "") + " (requerido)"
		if behavior == "recurring":
			_assert_recurring_valid(interval, count, commitment, label, company)
		ext_rate, ext_source = _external_rate_source(
			row.item,
			row.get("uom"),
			txn,
			is_frozen,
			row.get("cost_locked"),
			row.get("frozen_cost_rate"),
			row.get("frozen_cost_source"),
			company,
		)
		# Vínculo de atribución APU: SOLO un insumo external_input NO-PMO (coordinación interna va aparte) con
		# `source_item_row` hacia una línea vendida se integra a ESE componente. PMO (auto_generated), insumos
		# independientes (sin `source_item_row`) y sold_mirror (ya omitido) conservan su tratamiento actual.
		_attr_link = (
			row.get("source_item_row")
			if (row.get("requirement_kind") == "external_input" and not row.get("auto_generated"))
			else None
		)
		_add_line(
			row.item,
			label,
			row.get("qty") or 1,
			"required",
			behavior,
			interval,
			count,
			commitment,
			0.0,
			ext_rate,
			ext_source,
			("exception" if row.get("economic_override") else ""),
			_effective_distribute(
				row, row.item, is_frozen, company, "economic_behavior", "distribute_over_term"
			),
			source_row=row.name,
			source_item_row=_attr_link,
		)

	# Costo laboral por periodo + trazabilidad: usa el reparto YA calculado por _scope_effort (fuente única).
	for er in effort_rows:
		for m, amt in er["alloc"].items():
			if m < horizon:
				periods[m]["labor"] += amt
				periods[m]["labor_components"].append(
					{
						"activity": er["activity"],
						"grade": er["grade"],
						"scope_item": er["scope_item"],
						"item_code": er["item_code"],
						"amount": amt,
					}
				)

	# Resultado OPERATIVO por periodo (Fase 2A): total_cost = externo + esfuerzo; margen = ingreso - costo.
	for p in periods:
		p["total_cost"] = p["external"] + p["labor"]
		p["margin"] = p["revenue"] - p["total_cost"]

	totals = {
		"revenue": sum(p["revenue"] for p in periods),
		"external": sum(p["external"] for p in periods),
		"labor": sum(p["labor"] for p in periods),
	}
	totals["total_cost"] = totals["external"] + totals["labor"]
	totals["margin"] = totals["revenue"] - totals["total_cost"]
	totals["margin_pct"] = (totals["margin"] / totals["revenue"] * 100.0) if totals["revenue"] else 0.0

	for g in groups.values():
		g["count"] = len(g["lines"])

	# ── Atribución APU (ADR-0039/0040): insumos externos VINCULADOS → rentabilidad integrada del componente ──
	# Un insumo external_input NO-PMO cuyo `source_item_row` apunta a una línea VENDIDA integra su costo externo
	# al COSTO INTEGRADO y MARGEN de ESE componente (rentabilidad integrada por componente), y se EXCLUYE del
	# pool de "no asignados". Es DESCRIPTIVO: NO se tocan `periods`/`totals` (margen global intacto), ni las sumas
	# por grupo, ni `line.external`/proyección temporal/aprovisionamiento — solo se re-expresa el margen del
	# componente vendido (el costo ya está contabilizado UNA vez en la línea requerida). Independientes (sin match)
	# y PMO quedan como "no asignados"; sold_mirror ni entra. Reutiliza `source_item_row`; sin campos nuevos.
	_all_lines = [line for g in groups.values() for line in g["lines"]]
	_sold_by_row = {
		line["source_row"]: line for line in _all_lines if line["origin"] == "sold" and line.get("source_row")
	}
	for line in _all_lines:
		if line["origin"] != "required" or not line.get("source_item_row"):
			continue
		parent = _sold_by_row.get(line["source_item_row"])
		if not parent:
			continue  # insumo independiente / sin componente vendido padre → permanece NO asignado
		moved = flt(line["external"])
		line["attributed_to"] = parent["source_row"]
		line["attributed_to_label"] = parent["label"]
		parent["attributed_external"] = flt(parent.get("attributed_external")) + moved
		parent["attributed_inputs"].append(
			{
				"item_code": line["item_code"],
				"label": line["label"],
				"qty": line["qty"],
				"external": moved,
				"external_unit_cost": line.get("external_unit_cost"),
				"external_source": line.get("external_source"),
			}
		)
		parent["integrated_cost"] = flt(parent["integrated_cost"]) + moved
		parent["margin"] = flt(parent["revenue"]) - flt(parent["integrated_cost"])
		parent["margin_pct"] = (parent["margin"] / parent["revenue"] * 100.0) if parent["revenue"] else 0.0

	# Puente APU (descriptivo): margen INTEGRADO de los componentes vendidos (Σ de sus márgenes, ya con sus
	# insumos vinculados) y el bloque de costos requeridos NO asignados (solo independientes + PMO). Identidad:
	# sold_margin - unassigned_cost = margen operativo (invariante: el costo vinculado se mueve de "no asignado"
	# al componente, sin alterar el total; los external_input no aportan esfuerzo, por lo que el puente cuadra).
	_req_lines = [
		line for line in _all_lines if line["origin"] == "required" and not line.get("attributed_to")
	]
	apu = {
		"sold_margin": sum(line["margin"] for line in _all_lines if line["origin"] == "sold"),
		"unassigned_external": sum(line["external"] for line in _req_lines),
		"unassigned_labor": sum(line["labor"] for line in _req_lines),
		"unassigned_cost": sum(line["integrated_cost"] for line in _req_lines),
	}

	# ── Fase 2B: costo de financiamiento CAPEX (capa ADITIVA; NO toca external/labor/total_cost/margin) ──
	# Base financiable = costo de adquisición del CAPEX (nunca el precio de venta). El PRINCIPAL no es costo
	# económico (ya está en `external`); solo entran interés + comisiones como `financial_cost`.
	capex_external = groups["CAPEX"]["external"]
	# ADR-0041: la AMORTIZACIÓN del financiamiento usa la DURACIÓN PROPIA del CAPEX (el compromiso de sus
	# líneas), NO el plazo general derivado. Así, agregar o quitar un servicio AJENO (que sí cambia el plazo
	# general = max de compromisos) NO altera el número de cuotas del financiamiento. Reutiliza el campo
	# existente `proposal_commitment_months` de la(s) línea(s) CAPEX; si ninguna lo declara, cae al plazo
	# general (compatibilidad). No hay plazo financiero independiente ni campo nuevo.
	_capex_term = max((cint(ln["commitment"]) for ln in groups["CAPEX"]["lines"]), default=0)
	# Evaluación BASE (term == base_term): amortiza sobre la duración PROPIA del CAPEX (inmune a servicios
	# ajenos). Escenario de SENSIBILIDAD de duración (term != base_term): usa el plazo del escenario, que es
	# justamente la variable del análisis (el financiamiento es el único costo legítimamente dependiente del
	# tiempo). No hay plazo financiero independiente; ambos salen de campos existentes.
	_fin_term = term if term != base_term else (_capex_term or term)
	financing = _effective_financing(doc, capex_external, company, _fin_term)

	# Horizonte económico: el plazo contractual controla la RECURRENCIA (MRC) y el horizonte base; este se
	# EXTIENDE solo por la ejecución (esfuerzo), NUNCA por el financiamiento. El financiamiento se ancla al
	# plazo contractual y sus cuotas 1..T se mapean a los buckets Mes 0..T-1 (ver `_effective_financing`),
	# siempre contenidos en 0..horizonte-1 porque `horizonte >= plazo`. No amplía `economic_horizon_months`.
	economic_horizon_months = len(periods)

	fin_by_month = financing["by_month"] if financing else {}
	for p in periods:
		fc = flt(fin_by_month.get(p["period"], 0.0))
		p["financial_cost"] = fc
		p["total_cost_with_financing"] = p["total_cost"] + fc
		p["margin_after_financing"] = p["margin"] - fc

	totals["financial_cost"] = flt(financing["financial_cost_total"]) if financing else 0.0
	totals["total_cost_with_financing"] = totals["total_cost"] + totals["financial_cost"]
	totals["margin_after_financing"] = totals["margin"] - totals["financial_cost"]
	totals["margin_after_financing_pct"] = (
		(totals["margin_after_financing"] / totals["revenue"] * 100.0) if totals["revenue"] else 0.0
	)

	# Advertencias explícitas (no descartar costo en silencio; solo por excepción).
	warnings = []
	max_labor_month = max(labor_by_month) if labor_by_month else 0
	if term > 0 and max_labor_month >= term:
		warnings.append(
			{
				"code": "labor_beyond_term",
				"message": _(
					"Existen costos de esfuerzo posteriores al plazo contractual: plazo {0} meses, "
					"horizonte económico {1} meses (esfuerzo hasta el Mes {2}). El costo NO se descarta y "
					"los ingresos recurrentes (MRC) NO se extienden más allá del plazo."
				).format(term, economic_horizon_months, max_labor_month),
			}
		)
	unattributed = totals["labor"] - sum(g["labor"] for g in groups.values())
	if abs(unattributed) > _RECON_TOL:
		warnings.append(
			{
				"code": "unattributed_labor",
				"message": _(
					"Hay costo de esfuerzo no atribuible a una línea vendida/requerida ({0}); "
					"revisar Scope Items con item_code sin línea."
				).format(f"{unattributed:.2f}"),
			}
		)
	# QC informativo: actividades con horas estimadas pero SIN perfil/tarifa determinada (marcador de costo
	# DESCONOCIDO ``sin_datos``), que NO es lo mismo que un costo 0 legítimo (perfil con tarifa 0 → ``rate_source``
	# real, p. ej. matrix/activity). Visibiliza el esfuerzo sin costear (las actividades SÍ aparecen en el
	# listado de Mano de obra; esta advertencia explica por qué su costo es 0). Informativo: NO bloquea el workflow.
	_undetermined = [
		er for er in effort_rows if flt(er.get("hours")) > 0 and er.get("rate_source") == "sin_datos"
	]
	if _undetermined:
		_codes = ", ".join(
			sorted({(er.get("scope_item") or er.get("item_code") or "?") for er in _undetermined})
		)
		_hrs = sum(flt(er.get("hours")) for er in _undetermined)
		warnings.append(
			{
				"code": "effort_without_rate",
				"message": _(
					"Actividades con horas estimadas pero SIN perfil o tarifa determinada "
					"(costo DESCONOCIDO, no un 0 legítimo): {0} h en {1}. Asigna perfil/tarifa para reflejar su costo."
				).format(f"{_hrs:.1f}", _codes),
			}
		)

	# Alt 4: el plazo contractual es una DECISIÓN COMERCIAL (no se auto-ajusta al compromiso). Aviso NO
	# bloqueante si algún compromiso de línea SUPERA el plazo contractual: el motor igual factura el
	# compromiso completo (horizonte = max(term, max_commitment, …)); solo se informa la incoherencia para
	# que la preventa la revise/ajuste si procede. `base_term` es el plazo contractual del documento.
	_max_line_commitment = 0
	for _r in doc.get("items") or []:
		_max_line_commitment = max(_max_line_commitment, cint(_r.get("proposal_commitment_months")))
	for _r in doc.get("required_items") or []:
		_max_line_commitment = max(_max_line_commitment, cint(_r.get("commitment_months")))
	if 0 < cint(base_term) < _max_line_commitment:
		warnings.append(
			{
				"code": "contract_term_below_commitment",
				"message": _(
					"El plazo contractual ({0} meses) es inferior al mayor compromiso de línea ({1} meses). "
					"No se ajusta automáticamente (el plazo es una decisión comercial); el cálculo factura el "
					"compromiso completo. Revisa si el plazo debe actualizarse."
				).format(cint(base_term), _max_line_commitment),
			}
		)

	model = {
		"quotation": doc.name,
		"proposal_title": doc.get("proposal_title") or doc.get("title"),
		"customer": doc.get("customer_name") or doc.get("party_name"),
		"company": company,
		"currency": currency,
		"term_months": term,
		# Horizonte real necesario para mostrar TODOS los flujos económicos (derivado). `horizon` se conserva
		# como alias por compatibilidad de consumidores (Script Report / JS / Print Format).
		"economic_horizon_months": economic_horizon_months,
		"horizon": horizon,
		"is_frozen": is_frozen,
		"totals": totals,
		"groups": groups,
		"effort": effort_rows,
		# Subtotal del esfuerzo para la hoja de Costo de esfuerzo (horas + costo; costo == totals.labor).
		"effort_totals": {
			"hours": sum(flt(er["hours"]) for er in effort_rows),
			"cost": totals["labor"],
		},
		# Distribución de HORAS por mes (mismas ponderaciones que el costo laboral) e intensidad pico. Aditivos:
		# no alteran totales económicos. Base de la sensibilidad de duración (pico h/mes por escenario).
		"hours_by_month": {int(m): flt(h) for m, h in hours_by_month.items()},
		"peak_hours_per_month": (max(hours_by_month.values()) if hours_by_month else 0.0),
		"apu": apu,  # puente margen directo de vendidos vs pool no asignado vs margen operativo
		"financing": financing,  # None si no aplica (sin CAPEX o toggle apagado)
		"periods": periods,
		"temporal": _temporal_rows(groups, effort_rows, financing),  # trazabilidad temporal compacta (anexo)
		"calendar_segments": _collapse_periods(periods),
		"warnings": warnings,
	}
	_assert_reconciled(model)
	# Metadata de moneda ADITIVA (no convierte): el núcleo SIEMPRE devuelve importes en moneda BASE
	# (ADR-0024), porque `project_economics` lo consume como contrato económico del Project. La presentación
	# en moneda de la cotización es OPT-IN vía `present_in_quote_currency()` en la capa de display.
	model["base_currency"] = base_currency
	model["rate_to_base"] = to_base
	model["quote_currency"] = doc_currency
	return model


# Importes a expresar en la moneda de la cotización (presentación). Los ratios (``*_pct``), horas y
# conteos NO se convierten.
_PRESENT_MONEY_KEYS = (
	"revenue",
	"external",
	"labor",
	"total_cost",
	"margin",
	"financial_cost",
	"total_cost_with_financing",
	"margin_after_financing",
	"integrated_cost",
	"revenue_per_period",
	"external_per_period",
	"external_unit_cost",
	"unit_price",
	"sold_margin",
	"unassigned_external",
	"unassigned_labor",
	"unassigned_cost",
	"cost",
)


def present_in_quote_currency(model: dict) -> dict:
	"""OPT-IN de DISPLAY: devuelve el modelo con los importes expresados en la MONEDA DE LA COTIZACIÓN,
	conservando intacto el cálculo interno en moneda base (ADR-0024). Úsese SOLO en la capa de presentación
	(reporte/Print Format de rentabilidad); NUNCA en el contrato económico del Project (`project_economics`
	consume el núcleo en base). Idempotente: si ya está presentado no re-convierte. NO recalcula: divide los
	importes ya conciliados por el tipo de cambio nativo. Porcentajes, horas y conteos no se tocan."""
	base_currency = model.get("base_currency")
	quote_currency = model.get("quote_currency")
	to_base = model.get("rate_to_base")
	# Sin conversión: no hay moneda de cotización, es igual a la base, o no hay tipo de cambio (≠1).
	if not quote_currency or quote_currency == base_currency or not to_base or flt(to_base) == 1.0:
		return model
	# Idempotente: ya presentado en moneda de cotización.
	if model.get("currency") == quote_currency:
		return model
	f = 1.0 / flt(to_base)

	def conv(d, keys):
		for k in keys:
			if isinstance(d.get(k), (int, float)):
				d[k] = flt(d[k]) * f

	conv(model["totals"], _PRESENT_MONEY_KEYS)
	conv(model.get("effort_totals") or {}, ("cost",))
	# Esfuerzo de nivel superior (sección "Mano de obra" del PF): convertir TARIFA y COSTO a la moneda de la
	# cotización, igual que el esfuerzo por línea. Antes quedaban en base → mezcla MXN/USD en el reporte.
	for e in model.get("effort") or []:
		conv(e, ("rate", "cost"))
	conv(model.get("apu") or {}, _PRESENT_MONEY_KEYS)
	for p in model["periods"]:
		conv(p, _PRESENT_MONEY_KEYS)
		for c in (
			(p.get("revenue_components") or [])
			+ (p.get("external_components") or [])
			+ (p.get("labor_components") or [])
		):
			conv(c, ("amount",))
	for g in model["groups"].values():
		conv(g, _PRESENT_MONEY_KEYS)
		for line in g.get("lines") or []:
			conv(line, _PRESENT_MONEY_KEYS)
			for e in line.get("effort") or []:
				conv(e, ("rate", "cost"))
			for e in line.get("effort_by_profile") or []:
				conv(e, ("cost",))
	if model.get("financing"):
		conv(
			model["financing"], ("financial_cost_total", "interest_total", "fees_total", "principal", "base")
		)
	# Trazabilidad temporal y segmentos del calendario: también en moneda de cotización (antes quedaban en
	# base → mezcla MXN/USD). Son re-expresiones de importes ya calculados; no recalculan nada.
	for r in model.get("temporal") or []:
		conv(r, ("amount",))
	for seg in model.get("calendar_segments") or []:
		conv(seg, _PRESENT_MONEY_KEYS)
		for c in (
			(seg.get("revenue_components") or [])
			+ (seg.get("external_components") or [])
			+ (seg.get("labor_components") or [])
		):
			conv(c, ("amount",))
	model["currency"] = quote_currency
	return model


_SENSITIVITY_DEFAULT_PCT = 33.33  # ventana por defecto (± % del plazo base) si Proposal Settings no la define


def _sensitivity_percents(company) -> tuple:
	"""Porcentajes (inferior, superior) de la ventana de sensibilidad, leídos de la Proposal Settings de la
	compañía (por defecto 33.33 % / 33.33 %). Solo lectura; sin fallback silencioso a otra compañía. El guard
	`has_field` mantiene el default si el sitio aún no aplicó los campos (`bench migrate`) — sin errores de
	columna inexistente."""
	down = up = None
	if company and frappe.get_meta("Proposal Settings").has_field("duration_sensitivity_down_percent"):
		row = frappe.db.get_value(
			"Proposal Settings",
			{"company": company},
			["duration_sensitivity_down_percent", "duration_sensitivity_up_percent"],
		)
		if row:
			down, up = row
	return (flt(down) or _SENSITIVITY_DEFAULT_PCT, flt(up) or _SENSITIVITY_DEFAULT_PCT)


def _default_sensitivity_window(base_d: int, down_pct: float, up_pct: float) -> tuple:
	"""Convierte los porcentajes de sensibilidad en meses enteros (± del plazo base), con redondeo determinista
	(`_round_days`, medio hacia arriba). Nunca produce un plazo inferior ``<= 0`` (la reducción se topa en
	``base_d - 1``)."""
	base_d = cint(base_d)
	down = _round_days(base_d * flt(down_pct) / 100.0)
	up = _round_days(base_d * flt(up_pct) / 100.0)
	if base_d > 1:
		down = min(base_d - 1, down)
	else:
		down = 0
	return (max(0, down), max(0, up))


@frappe.whitelist()
def get_duration_sensitivity(
	quotation_name: str, down_months: int | None = None, up_months: int | None = None
) -> dict:
	"""Sensibilidad de la **duración del proyecto** (ADR-0018 Fase 2C). Evalúa la MISMA propuesta a plazos
	alternativos ``base - X`` / ``base`` / ``base + Y`` **en memoria**, sin mutar ni persistir la Quotation ni
	los Scope Items, sin crear una segunda Quotation.

	El plazo base es ``proposal_contract_term_months`` (duración económica que el cliente reconoce). En cada
	escenario ``D`` lo que varía es la **duración de EJECUCIÓN**, no el **compromiso contractual**: los
	recurrentes **conservan su compromiso comercial fijo** (mismo número de cargos y mismo importe por periodo
	que en base — un compromiso de 12 cargos NO se vuelve 18 al extender la ejecución), el esfuerzo se
	**reescala temporalmente** (``scope_scale = D / base_D``, conservando horas y costo totales — solo cambia
	cuándo se reconocen), las líneas distribuidas SIN compromiso explícito siguen el horizonte del proyecto, y
	el financiamiento **re-amortiza** sobre ``D``. **TCV, ingreso total, NRC, CAPEX, costo externo total, horas
	totales, costo total de labor y margen operativo son invariantes**; solo cambian la distribución temporal
	del esfuerzo, el pico h/mes y el costo financiero.

	``down_months`` / ``up_months``: si se omiten (``None``), la ventana se toma de la Proposal Settings de la
	compañía (``duration_sensitivity_down_percent`` / ``_up_percent``; por defecto 33.33 % / 33.33 % del plazo
	base). Se pueden pasar explícitos para forzar una ventana concreta. Solo lectura."""
	doc = frappe.get_doc("Quotation", quotation_name)
	doc.check_permission("read")
	company = doc.get("company")
	currency = (
		doc.get("currency")
		or (frappe.db.get_value("Company", company, "default_currency") if company else None)
		or "MXN"
	)
	base_d = cint(doc.get("proposal_contract_term_months"))
	if base_d <= 0:
		# Sin plazo base no hay eje de sensibilidad (mismo criterio que MRC/financiamiento: exigen plazo > 0).
		return {
			"applicable": False,
			"reason": "sin_plazo_base",
			"base_d": base_d,
			"currency": currency,
			"constants": {},
			"scenarios": [],
			"skipped": [],
		}
	# Ventana: explícita si se pasa; si no, derivada de los porcentajes de Proposal Settings (default 33.33 %).
	down = cint(down_months) if down_months is not None else None
	up = cint(up_months) if up_months is not None else None
	if down is None or up is None:
		down_pct, up_pct = _sensitivity_percents(company)
		dwin, uwin = _default_sensitivity_window(base_d, down_pct, up_pct)
		if down is None:
			down = dwin
		if up is None:
			up = uwin
	if down < 0 or up < 0:
		frappe.throw(
			_("Los meses de sensibilidad (inferior y superior) deben ser mayores o iguales a 0."),
			title=_("Sensibilidad inválida"),
		)

	# Plazos objetivo: ascendentes, sin duplicados; los no positivos se descartan con nota (no se evalúan).
	seen: set = set()
	targets = []
	skipped = []
	for d in sorted([base_d - down, base_d, base_d + up]):
		if d in seen:
			continue
		seen.add(d)
		if d <= 0:
			skipped.append({"duration_months": d, "reason": "plazo_no_positivo"})
		else:
			targets.append(d)

	scenarios = []
	constants: dict = {}
	_base_model = None
	for d in targets:
		# term = D (financiamiento + horizonte) · base_term = base_d (ancla el total contractual recurrente →
		# TCV/ingreso/costo externo constantes) · scope_scale = D/base_d (redistribuye el esfuerzo).
		model = _evaluate_doc(
			doc, term=d, scope_scale=(d / base_d), base_term=base_d
		)  # `_assert_reconciled` corre por escenario
		scenarios.append(_sensitivity_row(model, d, is_base=(d == base_d)))
		if d == base_d:
			_base_model = model
			g = model["groups"]
			constants = {
				"hours_total": flt(model["effort_totals"]["hours"], 2),
				"labor_total_cost": flt(model["totals"]["labor"], 2),
				"nrc_revenue": flt(g["NRC"]["revenue"], 2),
				"capex_revenue": flt(g["CAPEX"]["revenue"], 2),
				"capex_acquisition_cost": flt(g["CAPEX"]["external"], 2),
				"financed_amount": (
					flt(model["financing"]["financed_amount"], 2) if model.get("financing") else 0.0
				),
			}

	# Variación % del pico vs BASE — informativa (ajuste de producto: SIN umbral, sin bloqueo; no es capacity).
	base_peak = next((s["peak_hours_per_month"] for s in scenarios if s["is_base"]), 0.0)
	for s in scenarios:
		s["peak_delta_pct"] = (
			flt((s["peak_hours_per_month"] - base_peak) / base_peak * 100.0, 2) if base_peak else 0.0
		)

	# Presentación en MONEDA DE LA COTIZACIÓN (mismo opt-in que el resto del reporte, ADR-0024): el núcleo
	# evalúa en moneda base; aquí se CONVIERTEN los importes al `currency` de la cotización dividiendo por el
	# tipo de cambio nativo (horas/porcentajes/duraciones NO se tocan). Evita la inconsistencia de mostrar la
	# sensibilidad en base (MXN) mientras el documento está en la moneda de la cotización (p. ej. USD).
	_present_sensitivity_in_quote_currency(scenarios, constants, _base_model)

	return {
		"applicable": True,
		"base_d": base_d,
		"currency": currency,
		"constants": constants,
		"scenarios": scenarios,
		"skipped": skipped,
	}


# Campos monetarios de la sensibilidad (presentación): filas de escenario y constantes. Porcentajes, horas,
# duraciones y conteos NO se convierten.
_SENS_ROW_MONEY = (
	"tcv",
	"mrc_total",
	"mrc_equiv_per_month",
	"total_cost",
	"financial_cost",
	"margin_after_financing",
)
_SENS_CONST_MONEY = (
	"labor_total_cost",
	"nrc_revenue",
	"capex_revenue",
	"capex_acquisition_cost",
	"financed_amount",
)


def _present_sensitivity_in_quote_currency(scenarios: list, constants: dict, base_model: dict | None) -> None:
	"""Convierte **in place** los importes de la sensibilidad a la MONEDA DE LA COTIZACIÓN, con el mismo
	criterio y factor que ``present_in_quote_currency`` (``f = 1/tipo_de_cambio_nativo``). No-op si no hay
	moneda de cotización, es igual a la base, o no hay tipo de cambio (≠1). Solo toca campos monetarios;
	porcentajes, horas, duraciones y conteos quedan intactos. No recalcula nada: re-expresa importes ya
	conciliados en base (ADR-0024)."""
	if not base_model:
		return
	to_base = flt(base_model.get("rate_to_base") or 0)
	quote_currency = base_model.get("quote_currency")
	base_currency = base_model.get("base_currency")
	if not quote_currency or quote_currency == base_currency or not to_base or to_base == 1.0:
		return
	f = 1.0 / to_base
	for s in scenarios:
		for k in _SENS_ROW_MONEY:
			if isinstance(s.get(k), (int, float)):
				s[k] = flt(s[k] * f, 2)
	for k in _SENS_CONST_MONEY:
		if isinstance(constants.get(k), (int, float)):
			constants[k] = flt(constants[k] * f, 2)


def _sensitivity_row(model: dict, duration_months: int, is_base: bool) -> dict:
	"""Extrae los KPIs de sensibilidad de un modelo económico ya evaluado. Todos los valores provienen del
	motor (sin recálculo paralelo)."""
	t = model["totals"]
	g = model["groups"]
	return {
		"duration_months": duration_months,
		"is_base": is_base,
		"tcv": flt(t["revenue"], 2),
		"mrc_total": flt(g["MRC"]["revenue"], 2),
		# MRC equivalente por mes: mismo total contractual MRC repartido en la duración del escenario (métrica de
		# presentación; NO es un nuevo precio ni multiplica MRC por meses). `mrc_total` es el total contractual
		# base (constante entre escenarios por el anclaje de `_add_line`).
		"mrc_equiv_per_month": (flt(g["MRC"]["revenue"] / duration_months, 2) if duration_months else 0.0),
		"total_cost": flt(t["total_cost"], 2),
		"financial_cost": flt(t["financial_cost"], 2),
		"margin_after_financing": flt(t["margin_after_financing"], 2),
		"margin_after_financing_pct": flt(t["margin_after_financing_pct"], 2),
		"peak_hours_per_month": flt(model["peak_hours_per_month"], 2),
		"warnings": model.get("warnings", []),
	}


def _amortize(principal: float, annual_rate_pct: float, term_months: int, fees: float) -> dict:
	"""Amortización mensual **vencida** (arrears), estándar (ADR-0018 Fase 2B). Pagos a 2 decimales; la
	última cuota absorbe el residuo de redondeo para cerrar el saldo en 0. `r=0` → cuota lineal `P/n`.
	El **principal NO** es costo económico (ya está en el costo externo); solo interés + comisiones lo son."""
	n = cint(term_months)
	p0 = flt(principal)
	r = flt(annual_rate_pct) / 100.0 / 12.0
	payment = flt(p0 * r / (1 - (1 + r) ** (-n)), 2) if r > 0 else flt(p0 / n, 2)
	schedule = []
	opening = p0
	total_interest = 0.0
	for k in range(1, n + 1):
		interest = flt(opening * r, 2)
		if k == n:
			principal_k = flt(opening, 2)  # cierra el saldo exactamente
			pay_k = flt(principal_k + interest, 2)
		else:
			principal_k = flt(payment - interest, 2)
			pay_k = payment
		closing = flt(opening - principal_k, 2)
		schedule.append(
			{
				"period": k,
				"opening": opening,
				"interest": interest,
				"principal": principal_k,
				"payment": pay_k,
				"closing": closing,
			}
		)
		total_interest += interest
		opening = closing
	return {"payment": payment, "total_interest": flt(total_interest, 2), "schedule": schedule}


def _effective_financing(doc, capex_external: float, company, term: int) -> dict | None:
	"""Resuelve los inputs financieros EFECTIVOS (fail-closed) y la amortización. Devuelve ``None`` si el
	financiamiento no está activado. El **plazo** (``term``) lo provee el llamador: en la evaluación base es
	`proposal_contract_term_months` (plazo único de la propuesta; no existe un plazo financiero independiente);
	en la sensibilidad de duración es el plazo del escenario ``D``. Monto por defecto = costo de adquisición
	CAPEX; tasa = default de la Company (Proposal Settings), solo precarga. Representa NUESTRO costo de fondeo,
	nunca una tasa al cliente."""
	if not doc.get("proposal_financing_enabled"):
		return None
	if flt(capex_external) <= 0:
		frappe.throw(
			_(
				"Financiamiento activado pero la propuesta no contiene CAPEX financiable "
				"(costo de adquisición CAPEX = 0)."
			),
			EconomicEvaluationError,
			title=_("Financiamiento sin CAPEX"),
		)
	# Los defaults de Company (Proposal Settings) son ÚNICAMENTE de precarga (`_default_financing`, al activar).
	# A partir de ahí la Quotation es autoritativa: aquí NO se reinterpretan sus valores contra la Company. En
	# particular una tasa **0% explícita es válida** y NO se sustituye por la tasa de la Company (sin fallback
	# silencioso). Plazo/tasa/monto salen exclusivamente del documento.
	financed = flt(doc.get("proposal_financed_amount")) or flt(capex_external)  # default = adquisición CAPEX
	# El plazo lo provee el llamador (`term`): base = plazo contractual; sensibilidad = plazo del escenario.
	term = cint(term)
	rate = flt(doc.get("proposal_financing_annual_cost_rate"))
	fees = flt(doc.get("proposal_financing_fees_amount"))

	if financed <= 0:
		frappe.throw(
			_("El monto financiado debe ser mayor que 0."),
			EconomicEvaluationError,
			title=_("Financiamiento inválido"),
		)
	if financed > flt(capex_external) + _RECON_TOL:
		frappe.throw(
			_("El monto financiado ({0}) no puede exceder el costo de adquisición del CAPEX ({1}).").format(
				f"{financed:.2f}", f"{flt(capex_external):.2f}"
			),
			EconomicEvaluationError,
			title=_("Financiamiento inválido"),
		)
	if term <= 0:
		frappe.throw(
			_(
				"El financiamiento requiere un plazo contractual mayor que 0 meses "
				"(campo «Plazo contractual (meses)» de la propuesta)."
			),
			EconomicEvaluationError,
			title=_("Financiamiento inválido"),
		)
	if rate < 0:
		frappe.throw(
			_("El costo anual del financiamiento no puede ser negativo."),
			EconomicEvaluationError,
			title=_("Financiamiento inválido"),
		)
	if fees < 0:
		frappe.throw(
			_("Las comisiones no pueden ser negativas."),
			EconomicEvaluationError,
			title=_("Financiamiento inválido"),
		)

	amort = _amortize(financed, rate, term, fees)
	fees = flt(fees, 2)
	# Correspondencia número de cuota (1-based, pago vencido) → bucket del calendario económico (0-based):
	# cuota k → Mes k-1. La cuota 1 cae en el Mes 0 (junto con las comisiones de originación); la cuota T en el
	# Mes T-1. NO convierte el préstamo en annuity-due: el PMT sigue calculándose como pago vencido; esto es
	# solo el mapeo de índice al bucket accrual (no es el flujo de caja real de Fase 2C).
	by_month = {0: fees} if fees else {}
	for row in amort["schedule"]:
		bucket = row["period"] - 1
		by_month[bucket] = by_month.get(bucket, 0.0) + row["interest"]
	return {
		"enabled": True,
		"financed_amount": flt(financed, 2),
		"capex_external": flt(capex_external, 2),
		"financed_pct": (financed / capex_external * 100.0) if capex_external else 0.0,
		"term_months": term,
		"annual_cost_rate": rate,
		"fees": fees,
		"payment": amort["payment"],
		"total_interest": amort["total_interest"],
		"financial_cost_total": flt(amort["total_interest"] + fees, 2),
		"schedule": amort["schedule"],
		"by_month": by_month,
	}


def _assert_reconciled(model: dict) -> None:
	"""INVARIANTES: si la evaluación no cuadra, **falla explícito** (nunca números inconsistentes en silencio).

	Verifica: ingreso/costo externo por grupo = total; costo total = externo+esfuerzo; margen = ingreso-costo;
	el calendario suma a los totales (ingreso/externo/esfuerzo/costo/margen); y por periodo, la suma de
	componentes (ingreso/externo/esfuerzo) = total del periodo."""
	t, groups, periods = model["totals"], model["groups"], model["periods"]

	def eq(a, b, label):
		if abs(flt(a) - flt(b)) > _RECON_TOL:
			raise EconomicEvaluationError(f"Evaluación económica no reconcilia — {label}: {a:.4f} ≠ {b:.4f}")

	eq(sum(g["revenue"] for g in groups.values()), t["revenue"], "ingreso por grupo vs total")
	eq(sum(g["external"] for g in groups.values()), t["external"], "costo externo por grupo vs total")
	eq(t["external"] + t["labor"], t["total_cost"], "costo total = externo + esfuerzo")
	eq(t["revenue"] - t["total_cost"], t["margin"], "margen = ingreso - costo total")
	eq(sum(p["revenue"] for p in periods), t["revenue"], "calendario: ingreso")
	eq(sum(p["external"] for p in periods), t["external"], "calendario: costo externo")
	eq(sum(p["labor"] for p in periods), t["labor"], "calendario: costo esfuerzo")
	eq(sum(p["total_cost"] for p in periods), t["total_cost"], "calendario: costo total")
	eq(sum(p["margin"] for p in periods), t["margin"], "calendario: margen")
	for p in periods:
		mp = p["period"]
		eq(sum(c["amount"] for c in p["revenue_components"]), p["revenue"], f"trazabilidad ingreso Mes {mp}")
		eq(
			sum(c["amount"] for c in p["external_components"]),
			p["external"],
			f"trazabilidad externo Mes {mp}",
		)
		eq(sum(c["amount"] for c in p["labor_components"]), p["labor"], f"trazabilidad esfuerzo Mes {mp}")

	# Puente APU: margen directo de componentes vendidos menos costos requeridos no asignados = margen operativo.
	apu = model.get("apu")
	if apu:
		eq(apu["sold_margin"] - apu["unassigned_cost"], t["margin"], "puente APU: vendidos - no asignados")
		eq(
			apu["unassigned_external"] + apu["unassigned_labor"],
			apu["unassigned_cost"],
			"APU: pool no asignado",
		)

	# ── Invariantes de Fase 2B (financiamiento) — aditivas; NO debilitan las de 2A ──
	# El principal NO es costo económico: financial_cost = interés + comisiones (nunca principal).
	eq(
		t["total_cost"] + t["financial_cost"],
		t["total_cost_with_financing"],
		"costo total con financiamiento",
	)
	eq(t["margin"] - t["financial_cost"], t["margin_after_financing"], "margen después de financiamiento")
	eq(sum(p["financial_cost"] for p in periods), t["financial_cost"], "calendario: costo financiero")
	eq(
		sum(p["total_cost_with_financing"] for p in periods),
		t["total_cost_with_financing"],
		"calendario: costo total con financiamiento",
	)
	eq(
		sum(p["margin_after_financing"] for p in periods),
		t["margin_after_financing"],
		"calendario: margen después de financiamiento",
	)
	fin = model.get("financing")
	if fin:
		sched = fin["schedule"]
		eq(
			sum(row["principal"] for row in sched),
			fin["financed_amount"],
			"amortización: Σ principal = monto financiado",
		)
		eq(
			sum(row["payment"] for row in sched),
			fin["financed_amount"] + fin["total_interest"],
			"amortización: Σ pago = principal + interés",
		)
		eq(sched[-1]["closing"], 0.0, "amortización: saldo final = 0")
		eq(
			fin["financial_cost_total"],
			fin["total_interest"] + fin["fees"],
			"costo financiero = interés + comisiones",
		)


def _collapse_periods(periods: list) -> list:
	"""Colapsa periodos **consecutivos idénticos** (mismos ingreso/externo/esfuerzo) en segmentos para una
	trazabilidad **inteligente** (p. ej. «Meses 2-11» en vez de 10 filas iguales). Cada segmento conserva los
	componentes del primer periodo del rango (representativos, por ser idénticos)."""
	segments = []
	for p in periods:
		# Incluye el costo financiero en la clave: periodos con distinto interés NO se agrupan.
		key = (
			round(p["revenue"], 4),
			round(p["external"], 4),
			round(p["labor"], 4),
			round(p.get("financial_cost", 0.0), 4),
		)
		if segments and segments[-1]["_key"] == key:
			segments[-1]["to"] = p["period"]
			segments[-1]["months"] += 1
			continue
		segments.append(
			{
				"_key": key,
				"from": p["period"],
				"to": p["period"],
				"months": 1,
				"revenue": p["revenue"],
				"external": p["external"],
				"labor": p["labor"],
				"total_cost": p["total_cost"],
				"margin": p["margin"],
				"financial_cost": p.get("financial_cost", 0.0),
				"total_cost_with_financing": p.get("total_cost_with_financing", p["total_cost"]),
				"margin_after_financing": p.get("margin_after_financing", p["margin"]),
				"revenue_components": p["revenue_components"],
				"external_components": p["external_components"],
				"labor_components": p["labor_components"],
			}
		)
	for s in segments:
		s.pop("_key", None)
		s["label"] = f"Mes {s['from']}" if s["from"] == s["to"] else f"Meses {s['from']}-{s['to']}"
	return segments

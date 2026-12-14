# Copyright (c) 2025, Consultoria en Negocios y Aplicaciones and contributors
# For license information, please see license.txt

"""Resumen económico compacto para el formulario de Quotation (Acuerdo 07 / ADR-0036).

NO duplica cálculo: reutiliza `get_profitability_data` (fuente única del motor, ya con permiso de lectura y
presentación en la moneda de la Quotation) y solo deriva participaciones e indicadores por hora. Respeta
los permisos de rentabilidad (System Manager / Proposals Manager): si el usuario no los tiene, no devuelve
datos. No persiste nada.
"""

import frappe
from frappe.utils import flt

from erpnext_proposals.erpnext_proposals.report.profitability_estimate.profitability_estimate import (
	get_profitability_data,
)
from erpnext_proposals.erpnext_proposals.utils.permissions import _MANAGE_ROLES


def _can_view_profitability() -> bool:
	"""Permiso de consulta de rentabilidad: mismos roles que la gestión de propuestas."""
	return bool(set(frappe.get_roles()) & set(_MANAGE_ROLES))


def _by_item_labor(labor_rows: list) -> dict:
	"""Agrega labor por item_code → {item_code: {"hours": h, "cost": c}} (criterio A)."""
	out: dict = {}
	for r in labor_rows or []:
		code = r.get("item_code") or ""
		if not code:
			continue
		agg = out.setdefault(code, {"hours": 0.0, "cost": 0.0})
		agg["hours"] += flt(r.get("hours"))
		agg["cost"] += flt(r.get("cost"))
	return out


def _by_item_external_sold(item_cost_rows: list) -> dict:
	"""Costo externo de los Items VENDIDOS por item_code (excluye required_items)."""
	out: dict = {}
	for r in item_cost_rows or []:
		if r.get("kind") != "sold":
			continue
		code = r.get("item_code") or ""
		if code:
			out[code] = out.get(code, 0.0) + flt(r.get("total_cost"))
	return out


def build_economic_summary(quotation_name: str) -> dict:
	"""Arma los tres bloques del resumen a partir de la fuente única. Lógica pura (testeable)."""
	d = get_profitability_data(quotation_name)  # reutiliza motor + check_permission("read")
	t = d["totals"]
	currency = d["quotation_meta"]["currency"]

	net_total = flt(t["net_total"])
	total_cost = flt(t["total_cost"])
	labor_cost = flt(t["labor_cost"])
	item_cost = flt(t["item_cost"])
	margin = flt(t["margin"])

	def _pct(part, whole):
		return (part / whole * 100.0) if whole else 0.0

	# Mano de obra: separa ESPECIALISTAS (facturable) de SOPORTE INTERNO (PMO y demás actividades internas,
	# `is_internal_cost_task`). Reutiliza las filas del motor (una sola fuente de verdad); no recalcula costos.
	spec_cost = supp_cost = supp_hours = 0.0
	spec_missing = (
		0  # filas facturables con horas pero SIN tarifa laboral → costo de especialistas incompleto
	)
	billable_hours_by_item: dict = {}
	billable_cost_by_item: dict = {}
	for r in d["labor_rows"]:
		h = flt(r.get("hours"))
		c = flt(r.get("cost"))
		if r.get("is_internal_cost_task"):
			supp_cost += c
			supp_hours += h
		else:
			spec_cost += c
			code = r.get("item_code") or ""
			if code:
				billable_hours_by_item[code] = billable_hours_by_item.get(code, 0.0) + h
				billable_cost_by_item[code] = billable_cost_by_item.get(code, 0.0) + c
			if h > 0 and r.get("notes") in (
				"sin_datos",
				"sin_grade",
				"incompleta",
				"sin_costing_rate",
			):
				spec_missing += 1

	# Punto 4: precio promedio por HORA COMERCIALIZADA = ingreso ÷ horas de los servicios VENDIDOS, usando
	# EXCLUSIVAMENTE las horas facturables de especialistas. No depende de que exista tarifa de costo y
	# EXCLUYE PMO y demás soporte interno.
	# Criterio A (anti-distorsión) — preservado del diseño aprobado: una línea vendida es "servicios
	# profesionales" solo si tiene horas facturables de especialistas Y su costo laboral NO es dominado por
	# el costo externo de la línea. Un producto (licencia/equipo) con mano de obra ACCESORIA —donde el
	# externo domina— NO cuenta como servicio y no distorsiona el precio/hora. Un servicio con horas pero sin
	# tarifa de costo (lc=0, ext=0) SÍ cuenta (no depende de la tarifa; su labor no es dominada por externo).
	ext_bi = _by_item_external_sold(d["item_cost_rows"])
	quotation = frappe.get_doc("Quotation", quotation_name)
	services_revenue = 0.0
	services_hours = 0.0
	for line in quotation.get("items") or []:
		code = line.item_code or ""
		bh = flt(billable_hours_by_item.get(code, 0.0))
		if bh > 0 and flt(billable_cost_by_item.get(code, 0.0)) >= flt(ext_bi.get(code, 0.0)):
			services_revenue += flt(line.net_amount)
			services_hours += bh

	total_hours = flt(t["labor_hours"])  # ejecución total (especialistas + soporte)
	precio_hora = (services_revenue / services_hours) if services_hours > 0 else None
	costo_hora_ejec = (labor_cost / total_hours) if total_hours > 0 else None
	# Promedios por hora por categoría: especialistas sobre horas comercializadas (0 legítimo si hay horas
	# pero falta tarifa), soporte sobre sus propias horas.
	costo_hora_esp = (spec_cost / services_hours) if services_hours > 0 else None
	costo_hora_sop = (supp_cost / supp_hours) if supp_hours > 0 else None

	return {
		"permitted": True,
		"currency": currency,
		"resumen": {
			"venta_contractual": net_total,
			"costo_integrado": total_cost,
			"utilidad": margin,
			"margen_pct": _pct(margin, net_total),
		},
		"composicion_costo": {
			"mano_obra": {"amount": labor_cost, "pct": _pct(labor_cost, total_cost)},
			"compras_externas": {"amount": item_cost, "pct": _pct(item_cost, total_cost)},
			"total": total_cost,
		},
		"servicios": {
			# Comercial (facturable)
			"horas_comercializadas": services_hours,
			"precio_promedio_hora_comercializada": precio_hora,  # None → sin horas facturables
			"costo_promedio_hora_especialistas": costo_hora_esp,  # 0 si hay horas pero falta tarifa
			# Soporte (no facturable) — PMO y demás actividades internas
			"horas_soporte": supp_hours,
			"costo_promedio_hora_soporte": costo_hora_sop,
			# Totales de ejecución (especialistas + soporte) — sección propia; el costo TOTAL incluye soporte
			"costo_mano_obra_especialistas": spec_cost,
			"costo_mano_obra_soporte": supp_cost,
			"horas_totales_ejecucion": total_hours,
			"costo_total_mano_obra": labor_cost,
			"costo_promedio_hora_ejecucion": costo_hora_ejec,  # None → sin horas
			# El costo de especialistas puede estar INCOMPLETO si faltan tarifas laborales (no definitivo).
			"costo_especialistas_incompleto": bool(spec_missing),
			"actividades_sin_tarifa": spec_missing,
			# Compatibilidad (claves previas)
			"horas_estimadas": total_hours,
			"costo_promedio_hora": costo_hora_ejec,
			"precio_promedio_hora": precio_hora,
			"servicios_horas": services_hours,
			"servicios_ingreso": services_revenue,
		},
	}


@frappe.whitelist()
def get_economic_summary(quotation: str) -> dict:
	"""Endpoint para el panel del formulario. Gatea por permiso de rentabilidad (no lanza: devuelve
	``{"permitted": False}`` para que el panel simplemente no se muestre) y reutiliza el motor."""
	if not _can_view_profitability():
		return {"permitted": False}
	if not quotation or not frappe.db.exists("Quotation", quotation):
		return {"permitted": False}
	return build_economic_summary(quotation)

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

	# Criterio A (anti-distorsión): una línea vendida es "servicios profesionales" si su MANO DE OBRA
	# DOMINA su costo externo (labor_cost_línea > external_línea). Así un producto (licencia/equipo) con
	# mano de obra ACCESORIA —donde el costo externo domina— NO cuenta como servicio y no distorsiona el
	# precio/hora. Ingreso y horas de servicios se restringen a esas líneas (numerador y denominador
	# consistentes).
	labor_bi = _by_item_labor(d["labor_rows"])
	ext_bi = _by_item_external_sold(d["item_cost_rows"])
	quotation = frappe.get_doc("Quotation", quotation_name)
	services_revenue = 0.0
	services_hours = 0.0
	for line in quotation.get("items") or []:
		code = line.item_code or ""
		lc = flt(labor_bi.get(code, {}).get("cost"))
		lh = flt(labor_bi.get(code, {}).get("hours"))
		ext = flt(ext_bi.get(code))
		if lc > 0 and lc > ext:  # mano de obra domina → servicio
			services_revenue += flt(line.net_amount)
			services_hours += lh

	total_hours = flt(t["labor_hours"])
	costo_hora = (labor_cost / total_hours) if total_hours > 0 else None
	precio_hora = (services_revenue / services_hours) if services_hours > 0 else None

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
			"horas_estimadas": total_hours,
			"costo_promedio_hora": costo_hora,  # None → "no aplicable" (sin horas)
			"precio_promedio_hora": precio_hora,  # None → "no aplicable" (sin horas de servicios)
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

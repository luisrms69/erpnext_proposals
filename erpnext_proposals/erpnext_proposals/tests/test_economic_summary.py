"""Pruebas del resumen económico del formulario (Acuerdo 07 / ADR-0036).

Lógica pura: se parcha `get_profitability_data` (fuente única del motor) y el doc de la Quotation, para
verificar las derivaciones, el criterio A anti-distorsión y los N/A sin horas. También el gate de permiso.
"""

import unittest
from unittest.mock import patch

import frappe

from erpnext_proposals.erpnext_proposals.utils import economic_summary as es


def _fake_data(labor_rows, item_cost_rows, totals):
	return {
		"quotation_meta": {"currency": "MXN"},
		"labor_rows": labor_rows,
		"item_cost_rows": item_cost_rows,
		"sales_rows": [],
		"totals": totals,
	}


def _fake_quotation(items):
	return frappe._dict(items=[frappe._dict(**it) for it in items])


class TestEconomicSummary(unittest.TestCase):
	def _build(self, labor_rows, item_cost_rows, totals, items):
		with (
			patch.object(
				es, "get_profitability_data", return_value=_fake_data(labor_rows, item_cost_rows, totals)
			),
			patch.object(es.frappe, "get_doc", return_value=_fake_quotation(items)),
		):
			return es.build_economic_summary("Q")

	def test_bloques_y_criterio_A_antidistorsion(self):
		labor = [
			{"item_code": "SVC", "hours": 10, "cost": 600},  # consultoría: labor domina → servicio
			{"item_code": "LIC_ACC", "hours": 2, "cost": 50},  # licencia con labor accesoria → NO servicio
		]
		items_cost = [
			{"kind": "sold", "item_code": "LIC", "total_cost": 1500},  # licencia pura
			{"kind": "sold", "item_code": "LIC_ACC", "total_cost": 400},  # externo domina (400 > 50)
		]
		totals = {
			"labor_hours": 12,
			"labor_cost": 650,
			"item_cost": 1900,
			"total_cost": 2550,
			"net_total": 3500,
			"margin": 950,
			"margin_pct": 950 / 3500 * 100,
		}
		items = [
			{"item_code": "SVC", "net_amount": 1000},
			{"item_code": "LIC", "net_amount": 2000},
			{"item_code": "LIC_ACC", "net_amount": 500},
		]
		s = self._build(labor, items_cost, totals, items)

		# Resumen
		self.assertEqual(s["resumen"]["venta_contractual"], 3500)
		self.assertEqual(s["resumen"]["costo_integrado"], 2550)
		self.assertEqual(s["resumen"]["utilidad"], 950)
		self.assertAlmostEqual(s["resumen"]["margen_pct"], 27.142857, places=4)
		# Composición (participaciones sobre el costo total)
		self.assertAlmostEqual(s["composicion_costo"]["mano_obra"]["pct"], 650 / 2550 * 100, places=4)
		self.assertAlmostEqual(s["composicion_costo"]["compras_externas"]["pct"], 1900 / 2550 * 100, places=4)
		# Servicios: solo SVC (anti-distorsión: LIC y LIC_ACC excluidos)
		self.assertEqual(s["servicios"]["servicios_ingreso"], 1000)  # NO incluye los 500 de LIC_ACC
		self.assertEqual(s["servicios"]["servicios_horas"], 10)  # NO incluye las 2h de LIC_ACC
		self.assertEqual(s["servicios"]["horas_estimadas"], 12)
		self.assertAlmostEqual(s["servicios"]["costo_promedio_hora"], 650 / 12, places=4)
		self.assertEqual(s["servicios"]["precio_promedio_hora"], 100.0)  # 1000 / 10

	def test_sin_horas_indicadores_na(self):
		totals = {
			"labor_hours": 0,
			"labor_cost": 0,
			"item_cost": 500,
			"total_cost": 500,
			"net_total": 800,
			"margin": 300,
			"margin_pct": 37.5,
		}
		s = self._build(
			[],
			[{"kind": "sold", "item_code": "LIC", "total_cost": 500}],
			totals,
			[{"item_code": "LIC", "net_amount": 800}],
		)
		self.assertIsNone(s["servicios"]["costo_promedio_hora"])  # sin horas → N/A
		self.assertIsNone(s["servicios"]["precio_promedio_hora"])  # sin horas de servicios → N/A

	def test_permiso_rentabilidad_requerido(self):
		with patch.object(es, "_can_view_profitability", return_value=False):
			self.assertEqual(es.get_economic_summary("Q"), {"permitted": False})

	def test_servicio_puro_con_insumo_menor_cuenta(self):
		# Servicio con un insumo externo MENOR (labor domina) → sí cuenta como servicio.
		labor = [{"item_code": "SVC", "hours": 20, "cost": 2000}]
		items_cost = [{"kind": "sold", "item_code": "SVC", "total_cost": 300}]  # 300 < 2000 → labor domina
		totals = {
			"labor_hours": 20,
			"labor_cost": 2000,
			"item_cost": 300,
			"total_cost": 2300,
			"net_total": 5000,
			"margin": 2700,
			"margin_pct": 54,
		}
		s = self._build(labor, items_cost, totals, [{"item_code": "SVC", "net_amount": 5000}])
		self.assertEqual(s["servicios"]["servicios_ingreso"], 5000)
		self.assertEqual(s["servicios"]["precio_promedio_hora"], 250.0)  # 5000 / 20

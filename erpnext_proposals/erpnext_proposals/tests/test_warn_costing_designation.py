"""Regresión: el warning de costeo (`_warn_non_blocking`) resuelve la tarifa por CATEGORÍA
(`Employee Grade`) vía Proposal Cost Matrix de la Company (ADR-0039), sin Activity Type.

- `get_category_cost(company, grade)` resuelve por categoría (ruta única; Activity Type no interviene).
- `_warn_non_blocking` marca "costo laboral incompleto" solo cuando la categoría no tiene costo usable.
- Valida el escenario DEMO: 500/650/800 → costo total 192,800 (PMO 36 h = 28,800).
"""

import unittest

import frappe
from frappe.utils import flt

from erpnext_proposals.erpnext_proposals.tests.company import get_test_company
from erpnext_proposals.erpnext_proposals.utils.cost_matrix import get_category_cost
from erpnext_proposals.erpnext_proposals.utils.workflow_validations import _warn_non_blocking

G_APPS = "_WT CONSULTOR APPS"
G_DEV = "_WT DESARROLLADOR"
G_PMO = "_WT MANAGER PMO"
G_NORATE = "_WT SIN TARIFA"
RATES = {G_APPS: 500, G_DEV: 650, G_PMO: 800}
INCOMPLETO = "costo laboral incompleto"


class TestWarnCostingGradeRate(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.company = get_test_company()
		cls._cm = []
		cls._grades = []
		for g in (G_APPS, G_DEV, G_PMO, G_NORATE):
			if not frappe.db.exists("Employee Grade", g):
				frappe.get_doc({"doctype": "Employee Grade", "__newname": g}).insert(ignore_permissions=True)
			cls._grades.append(g)
		# Tarifa por (Company, Employee Grade) (status=ok) para 3 categorías; G_NORATE sin fila (sin tarifa).
		for g, rate in RATES.items():
			row = frappe.get_doc(
				{
					"doctype": "Proposal Cost Matrix",
					"company": cls.company,
					"grade": g,
					"avg_costing_rate": rate,
					"status": "ok",
					"notes": "_WT",
				}
			).insert(ignore_permissions=True)
			cls._cm.append(row.name)

	@classmethod
	def tearDownClass(cls):
		for n in cls._cm:
			if frappe.db.exists("Proposal Cost Matrix", n):
				frappe.delete_doc("Proposal Cost Matrix", n, force=True, ignore_permissions=True)
		for g in cls._grades:
			if frappe.db.exists("Employee Grade", g):
				try:
					frappe.delete_doc("Employee Grade", g, force=True, ignore_permissions=True)
				except Exception:
					pass
		super().tearDownClass()

	# ── helpers ──────────────────────────────────────────────────────────────
	def _row(self, grade, hours, internal=False):
		return frappe._dict(
			include_in_proposal=(0 if internal else 1),
			is_internal_cost_task=(1 if internal else 0),
			grade=grade,
			estimated_hours=hours,
		)

	def _capture_warn(self, rows):
		doc = frappe._dict(company=self.company, currency="MXN", quotation_scope_items=rows)
		captured = []
		orig = frappe.msgprint
		frappe.msgprint = lambda *a, **k: captured.append(a[0] if a else k.get("msg", ""))
		try:
			_warn_non_blocking(doc)
		finally:
			frappe.msgprint = orig
		return " ".join(str(c) for c in captured)

	# ── tests ────────────────────────────────────────────────────────────────
	def test_general_rate_resolves_by_category(self):
		"""El motor resuelve la tarifa de la categoría (ruta única, sin Activity Type)."""
		rate, source = get_category_cost(self.company, G_PMO)
		self.assertEqual(flt(rate), 800.0)
		self.assertEqual(source, "matrix")

	def test_scenario_total_192800_and_no_false_warning(self):
		"""Escenario DEMO completo: 4 vendibles + 3 PMO internas, por categoría."""
		rows = [
			self._row(G_APPS, 56),
			self._row(G_APPS, 64),
			self._row(G_DEV, 120),
			self._row(G_DEV, 40),
			self._row(G_PMO, 8, internal=True),
			self._row(G_PMO, 8, internal=True),
			self._row(G_PMO, 20, internal=True),
		]
		# Costo laboral como lo calcula el reporte: hours * get_category_cost.
		total = sum(flt(r.estimated_hours) * flt(get_category_cost(self.company, r.grade)[0]) for r in rows)
		self.assertEqual(total, 192800.0)
		pmo = sum(flt(r.estimated_hours) * 800 for r in rows if r.grade == G_PMO)
		self.assertEqual(pmo, 28800.0)
		# Sin warning falso: todas las categorías tienen tarifa aunque no haya Activity Type.
		self.assertNotIn(INCOMPLETO, self._capture_warn(rows))

	def test_warning_when_grade_has_no_rate(self):
		"""Fila cuya categoría no tiene tarifa resoluble → SÍ marca costo incompleto."""
		rows = [self._row(G_APPS, 10), self._row(G_NORATE, 10)]
		self.assertIn(INCOMPLETO, self._capture_warn(rows))

	def test_internal_cost_row_evaluated(self):
		"""Las filas internas de costo (is_internal_cost_task) también se evalúan."""
		self.assertIn(INCOMPLETO, self._capture_warn([self._row(G_NORATE, 8, internal=True)]))
		self.assertNotIn(INCOMPLETO, self._capture_warn([self._row(G_PMO, 8, internal=True)]))


if __name__ == "__main__":
	unittest.main()

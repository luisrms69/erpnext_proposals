# Copyright (c) 2026, Consultoria en Negocios y Aplicaciones and contributors
# For license information, please see license.txt

"""Regresión ADR-0039 — resumen económico y reporte de rentabilidad por CATEGORÍA (Employee Grade).

Protege, con una cotización REAL y datos aislados (el costo lo produce el mecanismo real Employee.ctc →
Proposal Cost Matrix, NO se fuerza):

C. `economic_summary.build_economic_summary`:
   - una categoría SIN datos y una INCOMPLETA en filas facturables con horas → cuentan como costo de
     especialistas incompleto (`actividades_sin_tarifa`); una categoría con costo NO cuenta; las filas
     internas (PMO) no cuentan.
D. `profitability_estimate.get_profitability_data`:
   - cada fila laboral conserva su CATEGORÍA, horas y costo (no se pierde información);
   - costo = horas x tarifa de categoría; la nota refleja el estado real (matrix/sin_datos/incompleta).
"""

import unittest

import frappe

from erpnext_proposals.erpnext_proposals.report.profitability_estimate.profitability_estimate import (
	get_profitability_data,
)
from erpnext_proposals.erpnext_proposals.tests.company import (
	get_test_company,
	get_test_cost_center,
	get_test_item_group,
	get_test_price_list,
	get_test_uom,
)
from erpnext_proposals.erpnext_proposals.tests.fiscal_year import (
	cleanup_fiscal_year,
	ensure_current_fiscal_year,
)
from erpnext_proposals.erpnext_proposals.utils.economic_summary import build_economic_summary

TEMPLATE = "_ADR39E Template"
ITEM = "_ADR39E Item"
CUST = "_ADR39E Customer"


def _ensure_gender():
	if not frappe.db.exists("Gender", "Other"):
		frappe.get_doc({"doctype": "Gender", "gender": "Other"}).insert(ignore_permissions=True)
	return "Other"


class TestEconomicRegressionByGrade(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.company = get_test_company()
		if not cls.company:
			raise unittest.SkipTest("No Company on test site — run bench migrate first.")
		cls._fy = ensure_current_fiscal_year()
		cls.uom = get_test_uom()
		cls.cc = get_test_cost_center(cls.company)
		cls.price_list = get_test_price_list()
		cls.base = frappe.get_cached_value("Company", cls.company, "default_currency")
		cls.gender = frappe.db.get_value("Gender", {}, "name") or _ensure_gender()
		ig = get_test_item_group()
		cg = frappe.db.get_value("Customer Group", {"is_group": 0}, "name")
		terr = frappe.db.get_value("Territory", {}, "name")
		if not cg:
			raise unittest.SkipTest("No Customer Group on test site.")
		if not frappe.db.exists("Customer", CUST):
			frappe.get_doc(
				{"doctype": "Customer", "customer_name": CUST, "customer_group": cg, "territory": terr}
			).insert(ignore_permissions=True)
		if not frappe.db.exists("Item", ITEM):
			frappe.get_doc(
				{
					"doctype": "Item",
					"item_code": ITEM,
					"item_name": ITEM,
					"item_group": ig,
					"stock_uom": cls.uom,
					"is_stock_item": 0,
					"is_sales_item": 1,
				}
			).insert(ignore_permissions=True)
		if not frappe.db.exists("Proposal Template", TEMPLATE):
			frappe.get_doc(
				{"doctype": "Proposal Template", "template_name": TEMPLATE, "description": "t"}
			).insert(ignore_permissions=True)

		# Categorías con DATOS REALES (sin forzar la matriz):
		#  - grade_ok: 1 empleado activo ctc=500 → ok/warning, tarifa 500.
		#  - grade_incompleta: 2 empleados activos, uno ctc=400 y otro ctc=0 → estado incompleta (no usable).
		#  - grade_sindatos: sin empleados → sin_datos.
		cls._emps = []
		cls._grades = []
		cls.grade_ok = "_ADR39E OK " + frappe.generate_hash(length=5)
		cls.grade_incompleta = "_ADR39E INC " + frappe.generate_hash(length=5)
		cls.grade_sindatos = "_ADR39E SD " + frappe.generate_hash(length=5)
		for g in (cls.grade_ok, cls.grade_incompleta, cls.grade_sindatos):
			frappe.get_doc({"doctype": "Employee Grade", "__newname": g}).insert(ignore_permissions=True)
			cls._grades.append(g)
		cls._mk_emp(cls.grade_ok, 500)
		cls._mk_emp(cls.grade_incompleta, 400)
		cls._mk_emp(cls.grade_incompleta, 0)  # activo sin costo → incompleta
		cls._quotations = []
		frappe.db.commit()  # nosemgrep — fixtures de test

	@classmethod
	def _mk_emp(cls, grade, ctc):
		emp = frappe.get_doc(
			{
				"doctype": "Employee",
				"first_name": "_ADR39ELAB " + frappe.generate_hash(length=6),
				"company": cls.company,
				"status": "Active",
				"gender": cls.gender,
				"date_of_birth": "1990-01-01",
				"date_of_joining": "2020-01-01",
				"grade": grade,
				"ctc": ctc,
			}
		).insert(ignore_permissions=True)
		cls._emps.append(emp.name)
		return emp.name

	@classmethod
	def tearDownClass(cls):
		for name in cls._quotations:
			if frappe.db.exists("Quotation", name):
				frappe.delete_doc("Quotation", name, force=True, ignore_permissions=True)
		for e in cls._emps:
			frappe.db.delete("Activity Cost", {"employee": e})
			if frappe.db.exists("Employee", e):
				frappe.delete_doc("Employee", e, force=True, ignore_permissions=True)
		for g in cls._grades:
			frappe.db.delete("Proposal Cost Matrix", {"grade": g})
			if frappe.db.exists("Employee Grade", g):
				try:
					frappe.delete_doc("Employee Grade", g, force=True, ignore_permissions=True)
				except Exception:
					pass
		cleanup_fiscal_year(getattr(cls, "_fy", None))
		frappe.db.commit()  # nosemgrep — limpieza de fixtures de test
		super().tearDownClass()

	def _quotation(self):
		doc = frappe.get_doc(
			{
				"doctype": "Quotation",
				"quotation_to": "Customer",
				"party_name": CUST,
				"proposal_group": "ADR39E-" + frappe.generate_hash(length=6),
				"company": self.company,
				"currency": self.base,
				"conversion_rate": 1.0,
				"selling_price_list": self.price_list,
				"plc_conversion_rate": 1.0,
				"transaction_date": frappe.utils.today(),
				"proposal_cost_center": self.cc,
				"proposal_template": TEMPLATE,
				"proposal_title": "ADR39E " + frappe.generate_hash(length=4),
				"items": [{"item_code": ITEM, "item_name": ITEM, "qty": 1, "rate": 10000, "uom": self.uom}],
				"quotation_scope_items": [
					{
						"item_code": ITEM,
						"title": "OK",
						"grade": self.grade_ok,
						"estimated_hours": 4,
						"include_in_proposal": 1,
					},
					{
						"item_code": ITEM,
						"title": "INC",
						"grade": self.grade_incompleta,
						"estimated_hours": 4,
						"include_in_proposal": 1,
					},
					{
						"item_code": ITEM,
						"title": "SD",
						"grade": self.grade_sindatos,
						"estimated_hours": 4,
						"include_in_proposal": 1,
					},
					{
						"item_code": ITEM,
						"title": "PMO",
						"grade": self.grade_sindatos,
						"estimated_hours": 2,
						"include_in_proposal": 0,
						"is_internal_cost_task": 1,
					},
				],
			}
		)
		doc.insert(ignore_permissions=True, ignore_mandatory=True)
		self.__class__._quotations.append(doc.name)
		return doc.name

	# ── D: el reporte conserva categoría, horas y costo; nota refleja el estado real ──
	def test_profitability_preserves_grade_hours_cost(self):
		q = self._quotation()
		data = get_profitability_data(q)
		rows = {r["grade"]: r for r in data["labor_rows"]}
		self.assertIn(self.grade_ok, rows)
		self.assertIn(self.grade_incompleta, rows)
		self.assertIn(self.grade_sindatos, rows)
		# OK: 4h x 500 = 2000, nota "matrix"
		self.assertEqual(rows[self.grade_ok]["hours"], 4.0)
		self.assertEqual(rows[self.grade_ok]["costing_rate"], 500.0)
		self.assertEqual(rows[self.grade_ok]["cost"], 2000.0)
		self.assertEqual(rows[self.grade_ok]["notes"], "matrix")
		# INCOMPLETA y SIN_DATOS: costo 0 (no definitivo), horas conservadas, nota con el estado real
		self.assertEqual(rows[self.grade_incompleta]["cost"], 0.0)
		self.assertEqual(rows[self.grade_incompleta]["notes"], "incompleta")
		self.assertEqual(rows[self.grade_sindatos]["notes"], "sin_datos")
		# horas conservadas en todas las filas (no se pierde información)
		for g in (self.grade_ok, self.grade_incompleta, self.grade_sindatos):
			self.assertGreater(rows[g]["hours"], 0.0)

	# ── C: resumen económico cuenta incompleta y sin_datos (facturables), no la ok ni las internas ──
	def test_economic_summary_counts_missing_specialist_cost(self):
		q = self._quotation()
		summary = build_economic_summary(q)
		# 2 filas facturables con horas y categoría no usable (incompleta + sin_datos); la interna (PMO) NO cuenta.
		self.assertEqual(summary["servicios"]["actividades_sin_tarifa"], 2)
		self.assertTrue(summary["servicios"]["costo_especialistas_incompleto"])

	# ── C bis: escenario económicamente completo (todas con costo) → sin faltantes ──
	def test_economic_summary_complete_scenario_no_missing(self):
		doc = frappe.get_doc(
			{
				"doctype": "Quotation",
				"quotation_to": "Customer",
				"party_name": CUST,
				"proposal_group": "ADR39E-" + frappe.generate_hash(length=6),
				"company": self.company,
				"currency": self.base,
				"conversion_rate": 1.0,
				"selling_price_list": self.price_list,
				"plc_conversion_rate": 1.0,
				"transaction_date": frappe.utils.today(),
				"proposal_cost_center": self.cc,
				"proposal_template": TEMPLATE,
				"proposal_title": "ADR39E OK " + frappe.generate_hash(length=4),
				"items": [{"item_code": ITEM, "item_name": ITEM, "qty": 1, "rate": 10000, "uom": self.uom}],
				"quotation_scope_items": [
					{
						"item_code": ITEM,
						"title": "OK1",
						"grade": self.grade_ok,
						"estimated_hours": 4,
						"include_in_proposal": 1,
					},
					{
						"item_code": ITEM,
						"title": "OK2",
						"grade": self.grade_ok,
						"estimated_hours": 2,
						"include_in_proposal": 1,
					},
				],
			}
		)
		doc.insert(ignore_permissions=True, ignore_mandatory=True)
		self.__class__._quotations.append(doc.name)
		summary = build_economic_summary(doc.name)
		self.assertEqual(summary["servicios"]["actividades_sin_tarifa"], 0)
		self.assertFalse(summary["servicios"]["costo_especialistas_incompleto"])

	# ── D (reporte de costos): la vista de la matriz expone Company + Categoría y la tarifa real ──
	def test_costos_report_by_company_and_grade(self):
		from erpnext_proposals.erpnext_proposals.report.costos_estimados_por_designation.costos_estimados_por_designation import (
			execute,
		)

		columns, data = execute({"company": self.company, "grade": self.grade_ok})
		fieldnames = {c["fieldname"] for c in columns}
		self.assertIn("company", fieldnames)
		self.assertIn("grade", fieldnames)
		rows = [r for r in data if r.get("grade") == self.grade_ok]
		self.assertTrue(rows, "la categoría con costo real aparece en el reporte")
		self.assertEqual(rows[0]["avg_costing_rate"], 500.0)


if __name__ == "__main__":
	unittest.main()

# Copyright (c) 2026, Consultoria en Negocios y Aplicaciones and contributors
# For license information, please see license.txt

"""Edición de la CATEGORÍA (Employee Grade) de una actividad existente con recálculo en el guardado normal
(ADR-0039, bloque B). Datos reales y aislados: categorías con costo via Employee.ctc (mecanismo real); Item de
prueba SIN Scope Items (labor determinista). Verifica:

1. cambio categoría determinada→determinada → recalcula tarifa/costo al guardar;
2. cambio a categoría sin costo → costo 0 (no conserva la tarifa anterior) + estado flaggeado;
3. guardado sin cambio de categoría → no recalcula (idempotente);
4. las demás actividades conservan su costo;
5. propuesta formalizada → protegida server-side (no se cambia la categoría);
6. reconciliación económica/APU tras el cambio;
7. selector restringido a comercializables (contrato de commercial_grade_query);
8. categoría no comercializable rechazada server-side.
"""

import unittest

import frappe
from frappe.utils import flt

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

TEMPLATE = "_SGE Template"
ITEM = "_SGE Item"
CUST = "_SGE Customer"


def _ensure_gender():
	if not frappe.db.exists("Gender", "Other"):
		frappe.get_doc({"doctype": "Gender", "gender": "Other"}).insert(ignore_permissions=True)
	return "Other"


class TestScopeGradeEdit(unittest.TestCase):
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
		if not frappe.db.exists("Customer", CUST):
			frappe.get_doc(
				{"doctype": "Customer", "customer_name": CUST, "customer_group": cg, "territory": terr}
			).insert(ignore_permissions=True)
		# Item SIN Scope Items asociados → labor 100% controlada por las filas que agregamos.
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
					"is_purchase_item": 0,
				}
			).insert(ignore_permissions=True)
		if not frappe.db.exists("Proposal Template", TEMPLATE):
			frappe.get_doc(
				{"doctype": "Proposal Template", "template_name": TEMPLATE, "description": "t"}
			).insert(ignore_permissions=True)

		h = frappe.generate_hash(length=5)
		cls.GA = f"_SGE A {h}"  # ctc 350 (comercializable)
		cls.GB = f"_SGE B {h}"  # ctc 500 (comercializable)
		cls.GC = f"_SGE C {h}"  # sin empleados → sin costo (comercializable)
		cls.GX = f"_SGE X {h}"  # ctc 999 pero NO comercializable
		cls._grades = [cls.GA, cls.GB, cls.GC, cls.GX]
		cls._emps = []
		for g in cls._grades:
			frappe.get_doc({"doctype": "Employee Grade", "__newname": g}).insert(ignore_permissions=True)
		cls._mk_emp(cls.GA, 350)
		cls._mk_emp(cls.GB, 500)
		cls._mk_emp(cls.GX, 999)
		# Proposal Settings: comercializables = GA, GB, GC (NO GX). Conservar y restaurar las previas.
		ps = frappe.get_doc("Proposal Settings", cls.company)
		cls._prev_commercial = [r.grade for r in ps.get("commercial_grades") or []]
		ps.set("commercial_grades", [])
		for g in (cls.GA, cls.GB, cls.GC):
			ps.append("commercial_grades", {"grade": g})
		ps.save(ignore_permissions=True)
		cls._quotations = []
		frappe.db.commit()  # nosemgrep — fixtures de test

	@classmethod
	def _mk_emp(cls, grade, ctc):
		e = frappe.get_doc(
			{
				"doctype": "Employee",
				"first_name": "_SGELAB " + frappe.generate_hash(length=6),
				"company": cls.company,
				"status": "Active",
				"gender": cls.gender,
				"date_of_birth": "1990-01-01",
				"date_of_joining": "2020-01-01",
				"grade": grade,
				"ctc": ctc,
			}
		).insert(ignore_permissions=True)
		cls._emps.append(e.name)

	@classmethod
	def tearDownClass(cls):
		for q in cls._quotations:
			if frappe.db.exists("Quotation", q):
				d = frappe.get_doc("Quotation", q)
				if d.docstatus == 1:
					d.flags.ignore_permissions = True
					try:
						d.cancel()
					except Exception:
						pass
				frappe.delete_doc("Quotation", q, force=True, ignore_permissions=True)
		ps = frappe.get_doc("Proposal Settings", cls.company)
		ps.set("commercial_grades", [])
		for g in cls._prev_commercial:
			ps.append("commercial_grades", {"grade": g})
		ps.save(ignore_permissions=True)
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

	# ── helpers ──
	def _mk_q(self, scope, sell_rate=50000):
		doc = frappe.get_doc(
			{
				"doctype": "Quotation",
				"quotation_to": "Customer",
				"party_name": CUST,
				"proposal_group": "SGE-" + frappe.generate_hash(length=6),
				"company": self.company,
				"currency": self.base,
				"conversion_rate": 1.0,
				"selling_price_list": self.price_list,
				"plc_conversion_rate": 1.0,
				"transaction_date": frappe.utils.today(),
				"proposal_cost_center": self.cc,
				"proposal_template": TEMPLATE,
				"proposal_title": "SGE " + frappe.generate_hash(length=4),
				"items": [
					{"item_code": ITEM, "item_name": ITEM, "qty": 1, "rate": sell_rate, "uom": self.uom}
				],
				"quotation_scope_items": [
					{
						"item_code": ITEM,
						"title": s.get("title", "act"),
						"grade": s["grade"],
						"estimated_hours": s["hours"],
						"include_in_proposal": 1,
					}
					for s in scope
				],
			}
		)
		doc.insert(ignore_permissions=True, ignore_mandatory=True)
		self.__class__._quotations.append(doc.name)
		return doc

	def _row(self, doc, title):
		return next(r for r in doc.quotation_scope_items if (r.title or "").startswith(title))

	# ── 1 ──
	def test_01_change_determined_to_determined(self):
		doc = self._mk_q([{"grade": self.GA, "hours": 2, "title": "K"}])
		r = self._row(doc, "K")
		self.assertEqual(flt(r.costing_rate), 350.0)
		self.assertEqual(flt(r.estimated_hours) * flt(r.costing_rate), 700.0)
		r.grade = self.GB
		doc.save(ignore_permissions=True)
		r = self._row(doc, "K")
		self.assertEqual(flt(r.costing_rate), 500.0, "recalcula al cambiar categoría en guardado normal")
		self.assertEqual(flt(r.estimated_hours) * flt(r.costing_rate), 1000.0)
		self.assertEqual(r.rate_source, "matrix")

	# ── 2 ──
	def test_02_change_to_grade_without_cost(self):
		doc = self._mk_q([{"grade": self.GA, "hours": 2, "title": "K"}])
		self._row(doc, "K").grade = self.GC  # comercializable, sin costo
		doc.save(ignore_permissions=True)
		r = self._row(doc, "K")
		self.assertEqual(flt(r.costing_rate), 0.0, "no conserva la tarifa anterior")
		self.assertIn(r.rate_source, ("sin_datos", "incompleta"))

	# ── 3 ──
	def test_03_save_without_change_preserves(self):
		doc = self._mk_q([{"grade": self.GA, "hours": 2, "title": "K"}])
		doc.save(ignore_permissions=True)  # re-guardar sin cambiar categoría
		r = self._row(doc, "K")
		self.assertEqual(flt(r.costing_rate), 350.0)
		self.assertEqual(r.rate_source, "matrix")

	# ── 4 ──
	def test_04_other_rows_unchanged(self):
		doc = self._mk_q(
			[{"grade": self.GA, "hours": 2, "title": "K1"}, {"grade": self.GB, "hours": 4, "title": "K2"}]
		)
		self._row(doc, "K1").grade = self.GB
		doc.save(ignore_permissions=True)
		self.assertEqual(flt(self._row(doc, "K1").costing_rate), 500.0)
		r2 = self._row(doc, "K2")
		self.assertEqual(flt(r2.costing_rate), 500.0, "la otra fila conserva su costo")
		self.assertEqual(flt(r2.estimated_hours) * flt(r2.costing_rate), 2000.0)

	# ── 5 ──
	def test_05_formalized_protected(self):
		doc = self._mk_q([{"grade": self.GA, "hours": 2, "title": "K"}], sell_rate=50000)
		doc.flags.ignore_permissions = True
		doc.flags.ignore_mandatory = True
		doc.submit()
		frozen = flt(self._row(doc, "K").costing_rate)
		self.assertEqual(frozen, 350.0)
		# intento de cambiar la categoría en formalizado → rechazado (protección server-side)
		self._row(doc, "K").grade = self.GB
		with self.assertRaises(Exception):
			doc.save(ignore_permissions=True)
		doc.reload()
		self.assertEqual(flt(self._row(doc, "K").costing_rate), 350.0, "costo congelado preservado")

	# ── 6 ──
	def test_06_apu_and_margin_reconcile(self):
		doc = self._mk_q([{"grade": self.GA, "hours": 2, "title": "K"}], sell_rate=50000)
		self._row(doc, "K").grade = self.GB
		doc.save(ignore_permissions=True)
		data = get_profitability_data(doc.name)
		lr = next(r for r in data["labor_rows"] if r["grade"] == self.GB)
		self.assertEqual(flt(lr["cost"]), 1000.0)
		t = data["totals"]
		self.assertEqual(flt(t.get("total_labor_cost") or t.get("labor_cost")), 1000.0)

	# ── 7 ──
	def test_07_selector_restricted_to_commercializable(self):
		from erpnext_proposals.erpnext_proposals.utils.configurator import commercial_grade_query

		names = {r[0] for r in commercial_grade_query(filters={"company": self.company})}
		self.assertIn(self.GA, names)
		self.assertIn(self.GC, names)
		self.assertNotIn(self.GX, names, "la no comercializable no se ofrece")

	# ── 8 ──
	def test_08_non_commercializable_rejected_server_side(self):
		doc = self._mk_q([{"grade": self.GA, "hours": 2, "title": "K"}])
		self._row(doc, "K").grade = self.GX  # NO comercializable
		with self.assertRaises(frappe.ValidationError):
			doc.save(ignore_permissions=True)


if __name__ == "__main__":
	unittest.main()

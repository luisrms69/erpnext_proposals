# Copyright (c) 2026, Consultoria en Negocios y Aplicaciones and contributors
# For license information, please see license.txt

"""Proposal Cost Matrix derivada de Employee.ctc por (Company, Employee Grade) — ADR-0039, Etapa 5b.

Verifica: promedio aritmético del ctc (cada empleado una vez), estados ok/warning/incompleta/sin_datos,
exclusión de ctc<=0 / moneda inconsistente / no-activos, no mezcla de empresas, preservación de
``avg_billing_rate`` (venta), recálculo event-driven en ``Employee.on_update`` (edición de ctc, cambio de
grade, alta/baja) e idempotencia de ``rebuild_cost_matrix``. Datos de prueba aislados por grades únicos.
"""

import unittest

import frappe
from frappe.utils import flt

from erpnext_proposals.erpnext_proposals.tests.company import get_test_company
from erpnext_proposals.erpnext_proposals.utils.cost_matrix import (
	get_category_cost,
	rebuild_cost_matrix,
)

SECOND_COMPANY = "_Test Proposals Co 2"
SECOND_ABBR = "_TPC2"


def _ensure_second_company() -> str:
	if not frappe.db.exists("Company", SECOND_COMPANY):
		frappe.get_doc(
			{
				"doctype": "Company",
				"company_name": SECOND_COMPANY,
				"abbr": SECOND_ABBR,
				"default_currency": "MXN",
				"country": "Mexico",
			}
		).insert(ignore_permissions=True)
	return SECOND_COMPANY


class TestCostMatrixGrade(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.company = get_test_company()
		cls.base = frappe.db.get_value("Company", cls.company, "default_currency")
		cls.gender = frappe.db.get_value("Gender", {}, "name") or _ensure_gender()
		cls._emps = []
		cls._grades = []
		frappe.db.commit()

	@classmethod
	def tearDownClass(cls):
		for e in cls._emps:
			frappe.db.delete("Activity Cost", {"employee": e})
			if frappe.db.exists("Employee", e):
				frappe.delete_doc("Employee", e, force=True, ignore_permissions=True)
		for g in cls._grades:
			frappe.db.delete("Proposal Cost Matrix", {"grade": g})
			if frappe.db.exists("Employee Grade", g):
				frappe.delete_doc("Employee Grade", g, force=True, ignore_permissions=True)
		frappe.db.commit()
		super().tearDownClass()

	# ── helpers ──
	def _mk_grade(self) -> str:
		name = "_Test Grade " + frappe.generate_hash(length=6)
		frappe.get_doc({"doctype": "Employee Grade", "__newname": name}).insert(ignore_permissions=True)
		self.__class__._grades.append(name)
		return name

	def _mk_emp(self, ctc=0.0, grade=None, company=None, status="Active", salary_currency=None) -> str:
		doc = frappe.get_doc(
			{
				"doctype": "Employee",
				"first_name": "_CM " + frappe.generate_hash(length=6),
				"company": company or self.company,
				"status": status,
				"gender": self.gender,
				"date_of_birth": "1990-01-01",
				"date_of_joining": "2020-01-01",
				"ctc": ctc,
			}
		)
		if grade:
			doc.grade = grade
		if salary_currency:
			doc.salary_currency = salary_currency
		doc.insert(ignore_permissions=True)
		self.__class__._emps.append(doc.name)
		return doc.name

	def _row(self, grade, company=None):
		return frappe.db.get_value(
			"Proposal Cost Matrix",
			{"company": company or self.company, "grade": grade},
			["avg_costing_rate", "avg_billing_rate", "employee_count", "status"],
			as_dict=True,
		)

	# ── 1: promedio aritmético de dos empleados activos ──
	def test_01_avg_two_employees(self):
		g = self._mk_grade()
		self._mk_emp(ctc=400, grade=g)
		self._mk_emp(ctc=600, grade=g)
		r = self._row(g)
		self.assertIsNotNone(r)
		self.assertEqual(flt(r.avg_costing_rate), 500.0, "(400+600)/2")
		self.assertEqual(r.employee_count, 2)
		self.assertEqual(r.status, "ok")

	# ── 2: un solo empleado → warning ──
	def test_02_single_warning(self):
		g = self._mk_grade()
		self._mk_emp(ctc=750, grade=g)
		r = self._row(g)
		self.assertEqual(flt(r.avg_costing_rate), 750.0)
		self.assertEqual(r.employee_count, 1)
		self.assertEqual(r.status, "warning")

	# ── 3: ctc=0 excluido del promedio; categoría con activo sin costo → incompleta (parcial no definitivo) ──
	def test_03_zero_ctc_incompleta(self):
		g = self._mk_grade()
		self._mk_emp(ctc=600, grade=g)
		self._mk_emp(ctc=0, grade=g)
		r = self._row(g)
		self.assertEqual(r.status, "incompleta", "1 de 2 activos sin costo válido")
		self.assertEqual(r.employee_count, 1, "solo cuenta empleados con costo válido")
		# el promedio parcial NO es usable como costo definitivo
		rate, src = get_category_cost(self.company, g)
		self.assertEqual(flt(rate), 0.0)
		self.assertEqual(src, "incompleta")

	# ── 4: todos sin costo válido → sin_datos ──
	def test_04_all_zero_sin_datos(self):
		g = self._mk_grade()
		self._mk_emp(ctc=0, grade=g)
		r = self._row(g)
		self.assertEqual(r.status, "sin_datos")
		rate, src = get_category_cost(self.company, g)
		self.assertEqual(flt(rate), 0.0)
		self.assertEqual(src, "sin_datos")

	# ── 5: moneda inconsistente excluida del promedio ──
	def test_05_currency_mismatch_excluded(self):
		other = "USD" if self.base != "USD" else "INR"
		g = self._mk_grade()
		self._mk_emp(ctc=500, grade=g)  # válido
		self._mk_emp(ctc=9999, grade=g, salary_currency=other)  # excluido del promedio
		r = self._row(g)
		self.assertEqual(flt(r.avg_costing_rate), 500.0, "la moneda inconsistente no entra al promedio")
		self.assertEqual(r.status, "incompleta", "cuenta en total → incompleta")

	# ── 6: get_category_cost resuelve ok ──
	def test_06_get_category_cost_ok(self):
		g = self._mk_grade()
		self._mk_emp(ctc=300, grade=g)
		self._mk_emp(ctc=500, grade=g)
		rate, src = get_category_cost(self.company, g)
		self.assertEqual(flt(rate), 400.0)
		self.assertEqual(src, "matrix")

	# ── 7: empleado no activo totalmente excluido (ni cuenta ni promedia) ──
	def test_07_inactive_fully_excluded(self):
		g = self._mk_grade()
		self._mk_emp(ctc=500, grade=g)
		self._mk_emp(ctc=9000, grade=g, status="Inactive")
		r = self._row(g)
		self.assertEqual(flt(r.avg_costing_rate), 500.0)
		self.assertEqual(r.employee_count, 1)
		self.assertEqual(r.status, "warning", "el inactivo no cuenta en el total")

	# ── 8: preserva avg_billing_rate (venta) al recalcular ──
	def test_08_billing_preserved(self):
		g = self._mk_grade()
		e = self._mk_emp(ctc=500, grade=g)
		name = frappe.db.get_value("Proposal Cost Matrix", {"company": self.company, "grade": g}, "name")
		frappe.db.set_value("Proposal Cost Matrix", name, "avg_billing_rate", 1234.0, update_modified=False)
		# recalcular por edición de ctc
		d = frappe.get_doc("Employee", e)
		d.ctc = 800
		d.save(ignore_permissions=True)
		r = self._row(g)
		self.assertEqual(flt(r.avg_costing_rate), 800.0, "costo recalculado")
		self.assertEqual(flt(r.avg_billing_rate), 1234.0, "venta preservada")

	# ── 9: no mezcla empresas — misma categoría, dos empresas → dos filas independientes ──
	def test_09_company_separation(self):
		c2 = _ensure_second_company()
		g = self._mk_grade()
		self._mk_emp(ctc=400, grade=g, company=self.company)
		self._mk_emp(ctc=800, grade=g, company=c2)
		r1 = self._row(g, self.company)
		r2 = self._row(g, c2)
		self.assertEqual(flt(r1.avg_costing_rate), 400.0)
		self.assertEqual(flt(r2.avg_costing_rate), 800.0)

	# ── 10: cambio de grade recalcula ambas categorías ──
	def test_10_grade_change_recalcs_both(self):
		g1 = self._mk_grade()
		g2 = self._mk_grade()
		e = self._mk_emp(ctc=500, grade=g1)
		self.assertEqual(self._row(g1).status, "warning")
		d = frappe.get_doc("Employee", e)
		d.grade = g2
		d.save(ignore_permissions=True)
		self.assertEqual(self._row(g1).status, "sin_datos", "G1 queda sin empleados activos")
		r2 = self._row(g2)
		self.assertEqual(flt(r2.avg_costing_rate), 500.0)
		self.assertEqual(r2.status, "warning")

	# ── 11: recálculo event-driven al editar ctc ──
	def test_11_event_driven_ctc_edit(self):
		g = self._mk_grade()
		e = self._mk_emp(ctc=500, grade=g)
		self.assertEqual(flt(self._row(g).avg_costing_rate), 500.0)
		d = frappe.get_doc("Employee", e)
		d.ctc = 900
		d.save(ignore_permissions=True)
		self.assertEqual(flt(self._row(g).avg_costing_rate), 900.0, "la fila se actualiza sin rebuild manual")

	# ── 12: cada empleado se cuenta una sola vez (independiente de Activity Cost) ──
	def test_12_employee_counted_once(self):
		g = self._mk_grade()
		e = self._mk_emp(ctc=500, grade=g)
		# re-guardar no infla el conteo (upsert idempotente)
		frappe.get_doc("Employee", e).save(ignore_permissions=True)
		self.assertEqual(self._row(g).employee_count, 1)

	# ── 13: rebuild_cost_matrix completo es idempotente ──
	def test_13_rebuild_idempotent(self):
		g = self._mk_grade()
		self._mk_emp(ctc=400, grade=g)
		self._mk_emp(ctc=600, grade=g)
		rebuild_cost_matrix()
		r1 = self._row(g)
		rebuild_cost_matrix()
		r2 = self._row(g)
		self.assertEqual(flt(r1.avg_costing_rate), flt(r2.avg_costing_rate))
		self.assertEqual(r1.employee_count, r2.employee_count)
		self.assertEqual(flt(r2.avg_costing_rate), 500.0)
		# sin filas duplicadas para la categoría
		self.assertEqual(frappe.db.count("Proposal Cost Matrix", {"company": self.company, "grade": g}), 1)


def _ensure_gender():
	if not frappe.db.exists("Gender", "Other"):
		frappe.get_doc({"doctype": "Gender", "gender": "Other"}).insert(ignore_permissions=True)
	return "Other"

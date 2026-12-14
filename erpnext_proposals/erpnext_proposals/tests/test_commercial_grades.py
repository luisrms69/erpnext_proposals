# Copyright (c) 2026, Consultoria en Negocios y Aplicaciones and contributors
# For license information, please see license.txt

"""Categorías comercializables por Company — ADR-0039, Etapa 6.

Proposal Settings declara qué Employee Grades son comercializables. La disponibilidad comercial es
INDEPENDIENTE del costo: una categoría se ofrece aunque su costo esté incompleto, pero formalizar con una
categoría comercializable sin costo determinado se bloquea. Datos de prueba aislados por grades únicos.
"""

import unittest

import frappe

from erpnext_proposals.erpnext_proposals.tests.company import get_test_company
from erpnext_proposals.erpnext_proposals.utils.configurator import (
	assert_commercial_grades_resolvable,
	commercial_grade_cost_issues,
	commercial_grade_options,
	get_commercial_grades,
)


class TestCommercialGrades(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.company = get_test_company()
		cls.gender = frappe.db.get_value("Gender", {}, "name") or _ensure_gender()
		cls._emps = []
		cls._grades = []
		frappe.db.commit()

	@classmethod
	def tearDownClass(cls):
		# limpiar las categorías comercializables declaradas en la Proposal Settings de prueba
		ps = frappe.db.get_value("Proposal Settings", cls.company, "name")
		if ps:
			frappe.db.delete("Proposal Commercial Grade", {"parent": ps, "parenttype": "Proposal Settings"})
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
		name = "_Test CG " + frappe.generate_hash(length=6)
		frappe.get_doc({"doctype": "Employee Grade", "__newname": name}).insert(ignore_permissions=True)
		self.__class__._grades.append(name)
		return name

	def _mk_emp(self, ctc, grade) -> str:
		doc = frappe.get_doc(
			{
				"doctype": "Employee",
				"first_name": "_CG " + frappe.generate_hash(length=6),
				"company": self.company,
				"status": "Active",
				"gender": self.gender,
				"date_of_birth": "1990-01-01",
				"date_of_joining": "2020-01-01",
				"ctc": ctc,
				"grade": grade,
			}
		)
		doc.insert(ignore_permissions=True)
		self.__class__._emps.append(doc.name)
		return doc.name

	def _declare_commercial(self, grades):
		ps = frappe.get_doc("Proposal Settings", self.company)
		ps.set("commercial_grades", [])
		for g in grades:
			ps.append("commercial_grades", {"grade": g})
		ps.save(ignore_permissions=True)

	# ── 1: get_commercial_grades devuelve lo declarado, en orden ──
	def test_01_declared_in_order(self):
		g1, g2 = self._mk_grade(), self._mk_grade()
		self._declare_commercial([g1, g2])
		self.assertEqual(get_commercial_grades(self.company), [g1, g2])

	# ── 2: disponibilidad independiente del costo — categoría ofrecida aunque sin costo ──
	def test_02_available_without_cost(self):
		g = self._mk_grade()  # sin empleados → sin fila de matriz → sin_datos
		self._declare_commercial([g])
		opts = {o["grade"]: o for o in commercial_grade_options(self.company)}
		self.assertIn(g, opts, "se ofrece aunque no tenga costo")
		self.assertEqual(opts[g]["status"], "sin_datos")
		self.assertFalse(opts[g]["usable"], "marcada no usable")

	# ── 3: opción usable cuando la matriz está ok ──
	def test_03_option_usable_when_ok(self):
		g = self._mk_grade()
		self._mk_emp(400, g)
		self._mk_emp(600, g)  # ok
		self._declare_commercial([g])
		opts = {o["grade"]: o for o in commercial_grade_options(self.company)}
		self.assertEqual(opts[g]["status"], "ok")
		self.assertTrue(opts[g]["usable"])

	# ── 4: issues solo para comercializables NO usables ──
	def test_04_issues_only_commercializable_non_usable(self):
		ok_g = self._mk_grade()
		self._mk_emp(500, ok_g)
		self._mk_emp(700, ok_g)  # ok
		bad_g = self._mk_grade()  # sin_datos
		self._declare_commercial([ok_g, bad_g])
		issues = dict(commercial_grade_cost_issues(self.company, [ok_g, bad_g]))
		self.assertNotIn(ok_g, issues, "la usable no genera incidencia")
		self.assertEqual(issues.get(bad_g), "sin_datos")

	# ── 5: una categoría NO comercializable no genera incidencia aunque esté sin_datos ──
	def test_05_non_commercializable_ignored(self):
		com = self._mk_grade()
		self._mk_emp(500, com)
		self._mk_emp(500, com)  # ok, comercializable
		non_com = self._mk_grade()  # sin_datos, NO declarada comercializable
		self._declare_commercial([com])
		issues = commercial_grade_cost_issues(self.company, [com, non_com])
		self.assertEqual(issues, [], "solo las comercializables se evalúan")

	# ── 6: formalización bloqueada por comercializable sin costo en uso ──
	def test_06_assert_blocks_on_incomplete(self):
		g = self._mk_grade()  # sin_datos
		self._declare_commercial([g])
		with self.assertRaises(frappe.ValidationError):
			assert_commercial_grades_resolvable(self.company, [g])

	# ── 7: formalización permitida cuando las categorías en uso son usables ──
	def test_07_assert_passes_when_usable(self):
		g = self._mk_grade()
		self._mk_emp(500, g)
		self._mk_emp(900, g)  # ok
		self._declare_commercial([g])
		# no debe lanzar
		assert_commercial_grades_resolvable(self.company, [g])

	# ── 8: la categoría problemática fuera de uso no bloquea ──
	def test_08_assert_ignores_unused_problem(self):
		used = self._mk_grade()
		self._mk_emp(500, used)
		self._mk_emp(500, used)  # ok, en uso
		unused_bad = self._mk_grade()  # sin_datos, comercializable pero NO en uso
		self._declare_commercial([used, unused_bad])
		assert_commercial_grades_resolvable(self.company, [used])  # no lanza


def _ensure_gender():
	if not frappe.db.exists("Gender", "Other"):
		frappe.get_doc({"doctype": "Gender", "gender": "Other"}).insert(ignore_permissions=True)
	return "Other"

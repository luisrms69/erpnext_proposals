# Copyright (c) 2026, Consultoria en Negocios y Aplicaciones and contributors
# For license information, please see license.txt

"""Regresión ADR-0039 — gate de formalización `_validate_blocking` (Borrador→En Revisión).

Protege DOS cosas a la vez:
1. Que las validaciones PREEXISTENTES de `39bca45` (Proposal Template, Proposal Cost Center, venta neta root)
   siguen disparando exactamente igual — incluido el caso de un documento SIN actividades (que fue la
   regresión introducida y luego corregida con el guard `or []`).
2. Que el bloqueo NUEVO (categoría comercializable en uso sin costo determinado) funciona y NO afecta a las
   categorías no comercializables ni a las que sí tienen costo (resuelto por el mecanismo real de la matriz).

Datos reales y aislados (grades únicos + empleado con ctc). No se fuerza el estado de la matriz.
"""

import unittest

import frappe

from erpnext_proposals.erpnext_proposals.tests.company import get_test_company
from erpnext_proposals.erpnext_proposals.utils import workflow_validations as wfv

TEMPLATE = "_ADR39F Template"
COST_CENTER = "_ADR39F CC"


def _ensure_gender():
	if not frappe.db.exists("Gender", "Other"):
		frappe.get_doc({"doctype": "Gender", "gender": "Other"}).insert(ignore_permissions=True)
	return "Other"


class TestFormalizationGate(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.company = get_test_company()
		cls.gender = frappe.db.get_value("Gender", {}, "name") or _ensure_gender()
		cls._emps = []
		cls._grades = []
		# Categoría CON costo real: empleado activo ctc=500 → matriz (company, grade) por el mecanismo real.
		cls.grade_ok = "_ADR39F OK " + frappe.generate_hash(length=6)
		cls.grade_nocost = "_ADR39F NC " + frappe.generate_hash(length=6)  # sin empleados → sin_datos
		for g in (cls.grade_ok, cls.grade_nocost):
			frappe.get_doc({"doctype": "Employee Grade", "__newname": g}).insert(ignore_permissions=True)
			cls._grades.append(g)
		emp = frappe.get_doc(
			{
				"doctype": "Employee",
				"first_name": "_ADR39FLAB " + frappe.generate_hash(length=6),
				"company": cls.company,
				"status": "Active",
				"gender": cls.gender,
				"date_of_birth": "1990-01-01",
				"date_of_joining": "2020-01-01",
				"grade": cls.grade_ok,
				"ctc": 500,
			}
		).insert(ignore_permissions=True)
		cls._emps.append(emp.name)
		# Proposal Settings: declarar AMBAS categorías como comercializables (disponibilidad ≠ costo).
		ps = frappe.get_doc("Proposal Settings", cls.company)
		cls._prev_commercial = [r.grade for r in ps.get("commercial_grades") or []]
		ps.set("commercial_grades", [])
		for g in (cls.grade_ok, cls.grade_nocost):
			ps.append("commercial_grades", {"grade": g})
		ps.save(ignore_permissions=True)
		frappe.db.commit()  # nosemgrep — fixtures de test

	@classmethod
	def tearDownClass(cls):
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
		frappe.db.commit()  # nosemgrep — limpieza de fixtures de test
		super().tearDownClass()

	# ── helper: doc ligero equivalente al que usa el resto de la suite (p. ej. test_net_total_gate) ──
	def _doc(self, *, group="ROOT-A", net_total=1000, template=TEMPLATE, cc=COST_CENTER, rows=None):
		return frappe._dict(
			proposal_template=template,
			proposal_cost_center=cc,
			net_total=net_total,
			proposal_group=group,
			company=self.company,
			quotation_scope_items=rows,
		)

	def _row(self, grade, internal=False):
		return frappe._dict(
			include_in_proposal=(0 if internal else 1),
			is_internal_cost_task=(1 if internal else 0),
			grade=grade,
		)

	# ── 1. Validaciones PREEXISTENTES (39bca45) siguen disparando ──────────────────────────
	def test_01_missing_template_blocks(self):
		with self.assertRaises(frappe.ValidationError):
			wfv._validate_blocking(self._doc(template=None))

	def test_02_missing_cost_center_blocks(self):
		with self.assertRaises(frappe.ValidationError):
			wfv._validate_blocking(self._doc(cc=None))

	def test_03_root_net_total_zero_blocks(self):
		with self.assertRaises(frappe.ValidationError):
			wfv._validate_blocking(self._doc(group="ROOT-A", net_total=0))

	def test_04_addendum_net_total_zero_passes(self):
		# Addenda ROOT-*-ADD-* con net 0 debe pasar (comportamiento preexistente); sin categorías problemáticas.
		wfv._validate_blocking(self._doc(group="ROOT-A-ADD-01", net_total=0))

	def test_05_valid_root_passes(self):
		wfv._validate_blocking(self._doc(net_total=1000))

	# ── 2. Documento SIN actividades (la regresión): el bloque nuevo NO debe romper ni bloquear ──
	def test_06_doc_without_scope_items_passes(self):
		# quotation_scope_items = None (doc ligero) — no debe lanzar TypeError ni error de categoría.
		wfv._validate_blocking(self._doc(rows=None))

	def test_07_doc_empty_scope_items_passes(self):
		wfv._validate_blocking(self._doc(rows=[]))

	# ── 3. Bloqueo NUEVO: categoría comercializable en uso sin costo determinado ─────────────
	def test_08_commercializable_without_cost_blocks(self):
		with self.assertRaises(frappe.ValidationError):
			wfv._validate_blocking(self._doc(rows=[self._row(self.grade_nocost)]))

	def test_09_commercializable_with_real_cost_passes(self):
		# grade_ok tiene costo real (empleado ctc=500) → no bloquea.
		wfv._validate_blocking(self._doc(rows=[self._row(self.grade_ok)]))

	def test_10_internal_cost_row_also_evaluated(self):
		with self.assertRaises(frappe.ValidationError):
			wfv._validate_blocking(self._doc(rows=[self._row(self.grade_nocost, internal=True)]))

	def test_11_non_commercializable_without_cost_does_not_block(self):
		# Una categoría NO declarada comercializable, aunque no tenga costo, NO bloquea por esta vía.
		other = "_ADR39F EXT " + frappe.generate_hash(length=6)
		frappe.get_doc({"doctype": "Employee Grade", "__newname": other}).insert(ignore_permissions=True)
		self.__class__._grades.append(other)
		wfv._validate_blocking(self._doc(rows=[self._row(other)]))

	def test_12_blocked_message_names_category(self):
		frappe.clear_messages()
		with self.assertRaises(frappe.ValidationError):
			wfv._validate_blocking(self._doc(rows=[self._row(self.grade_nocost)]))
		joined = " ".join(
			(m.get("message") if isinstance(m, dict) else str(m)) for m in (frappe.local.message_log or [])
		).lower()
		self.assertIn("comercializable", joined)


if __name__ == "__main__":
	unittest.main()

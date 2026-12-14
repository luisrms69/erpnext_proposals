import unittest

import frappe

from erpnext_proposals.erpnext_proposals.tests.company import get_test_company


class TestProposalCostMatrix(unittest.TestCase):
	def test_create(self):
		company = get_test_company()
		grade = "__PCM Test Grade Create__"
		if not frappe.db.exists("Employee Grade", grade):
			frappe.get_doc({"doctype": "Employee Grade", "__newname": grade}).insert(ignore_permissions=True)
		if frappe.db.exists("Proposal Cost Matrix", {"company": company, "grade": grade}):
			self.skipTest("Categoría ya tiene tarifa en la matriz")

		doc = frappe.get_doc(
			{
				"doctype": "Proposal Cost Matrix",
				"company": company,
				"grade": grade,
				"avg_costing_rate": 500.0,
				"status": "ok",
			}
		)
		doc.insert(ignore_permissions=True)
		self.assertIsNotNone(doc.name)
		frappe.delete_doc("Proposal Cost Matrix", doc.name, ignore_permissions=True)
		frappe.delete_doc("Employee Grade", grade, force=True, ignore_permissions=True)

	def test_required_company_and_grade(self):
		doc = frappe.get_doc({"doctype": "Proposal Cost Matrix"})
		with self.assertRaises(frappe.exceptions.MandatoryError):
			doc.insert()

	def test_rebuild_runs_without_error(self):
		from erpnext_proposals.erpnext_proposals.utils.cost_matrix import rebuild_cost_matrix

		result = rebuild_cost_matrix()
		self.assertIn("created", result)
		self.assertIn("updated", result)
		self.assertIn("groups", result)

	def test_get_category_cost_no_data(self):
		from erpnext_proposals.erpnext_proposals.utils.cost_matrix import get_category_cost

		rate, source = get_category_cost(get_test_company(), "__nonexistent_grade__")
		self.assertEqual(rate, 0.0)
		self.assertEqual(source, "sin_datos")

	def test_get_category_cost_resolves_by_category(self):
		"""Ruta única con DATOS REALES: un Employee activo con ctc=777 produce (vía el mecanismo real
		Employee.on_update → rebuild) la fila (Company, Grade) de Proposal Cost Matrix, y get_category_cost la
		resuelve. Grade único → hermético (no colisiona con persistencia ni con otras pruebas)."""
		from erpnext_proposals.erpnext_proposals.utils.cost_matrix import get_category_cost

		company = get_test_company()
		g = "__PCM Perfil " + frappe.generate_hash(length=6)
		frappe.get_doc({"doctype": "Employee Grade", "__newname": g}).insert(ignore_permissions=True)
		gender = frappe.db.get_value("Gender", {}, "name") or _ensure_gender()
		emp = frappe.get_doc(
			{
				"doctype": "Employee",
				"first_name": "_PCMLAB " + frappe.generate_hash(length=6),
				"company": company,
				"status": "Active",
				"gender": gender,
				"date_of_birth": "1990-01-01",
				"date_of_joining": "2020-01-01",
				"grade": g,
				"ctc": 777,
			}
		).insert(ignore_permissions=True)
		try:
			rate, source = get_category_cost(company, g)
			self.assertEqual(rate, 777.0)
			self.assertEqual(source, "matrix")
		finally:
			frappe.db.delete("Activity Cost", {"employee": emp.name})
			frappe.delete_doc("Employee", emp.name, force=True, ignore_permissions=True)
			frappe.db.delete("Proposal Cost Matrix", {"grade": g})
			frappe.delete_doc("Employee Grade", g, force=True, ignore_permissions=True)


def _ensure_gender():
	if not frappe.db.exists("Gender", "Other"):
		frappe.get_doc({"doctype": "Gender", "gender": "Other"}).insert(ignore_permissions=True)
	return "Other"

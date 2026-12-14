"""Escalamiento de cantidades de ACTIVIDADES / alcance (ADR-0038).

El modo de cantidad del Scope Item (``fijo`` / ``proporcional`` / ``particular``) escala las horas de la
actividad respecto a la cantidad de la línea que la dispara, al sembrar el alcance y al resincronizar:

- ``fijo`` (default) → horas base (comportamiento histórico; la cantidad NO multiplica).
- ``proporcional`` → horas base x cantidad de la línea (recálculo desde el valor base también en resync).
- ``particular`` → 0 al sembrar; en resync NO se re-pulla (se conservan las horas capturadas).

Datos ficticios ``_SCL …``.
"""

import unittest

import frappe

from erpnext_proposals.erpnext_proposals.tests.company import (
	get_test_company,
	get_test_cost_center,
	get_test_price_list,
	get_test_uom,
)
from erpnext_proposals.erpnext_proposals.tests.fiscal_year import (
	cleanup_fiscal_year,
	ensure_current_fiscal_year,
)
from erpnext_proposals.erpnext_proposals.utils.quotation import resync_scope_from_catalog

SOLD = "_SCL Item"
PHASE = "_SCL_PHASE"
TEMPLATE = "_SCL Template"
CUST = "_SCL Cliente"
S_FIX = "_SCL_FIX"
S_PROP = "_SCL_PROP"
S_PART = "_SCL_PART"


class TestScopeScaling(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls._docs = []
		cls.company = get_test_company()
		if not cls.company:
			raise unittest.SkipTest("No Company on test site.")
		cls._fy = ensure_current_fiscal_year()
		cls.price_list = get_test_price_list()
		cls.cc = get_test_cost_center(cls.company)
		cls.uom = get_test_uom()
		cls.base = frappe.get_cached_value("Company", cls.company, "default_currency")
		ig = frappe.db.get_value("Item Group", {"is_group": 0}, "name")
		cg = frappe.db.get_value("Customer Group", {"is_group": 0}, "name")
		terr = frappe.db.get_value("Territory", {}, "name")
		if not frappe.db.exists("Customer", CUST):
			frappe.get_doc(
				{"doctype": "Customer", "customer_name": CUST, "customer_group": cg, "territory": terr}
			).insert(ignore_permissions=True)
		if not frappe.db.exists("Proposal Phase", PHASE):
			frappe.get_doc(
				{
					"doctype": "Proposal Phase",
					"phase_code": PHASE,
					"phase_name": PHASE,
					"sequence": 10,
					"enabled": 1,
				}
			).insert(ignore_permissions=True)
		if not frappe.db.exists("Item", SOLD):
			frappe.get_doc(
				{
					"doctype": "Item",
					"item_code": SOLD,
					"item_name": SOLD,
					"item_group": ig,
					"stock_uom": cls.uom,
					"is_stock_item": 0,
					"is_sales_item": 1,
				}
			).insert(ignore_permissions=True)
		frappe.db.set_value("Item", SOLD, "proposal_economic_behavior", "one_time")
		for code, hours, mode in ((S_FIX, 3, "fijo"), (S_PROP, 2, "proporcional"), (S_PART, 4, "particular")):
			cls._scope(code, hours, mode)
		if not frappe.db.exists("Proposal Template", TEMPLATE):
			frappe.get_doc(
				{"doctype": "Proposal Template", "template_name": TEMPLATE, "description": "t"}
			).insert(ignore_permissions=True)
		frappe.db.commit()  # nosemgrep — fixtures de test

	@classmethod
	def _scope(cls, code, hours, mode):
		if frappe.db.exists("Scope Item", code):
			frappe.delete_doc("Scope Item", code, force=True, ignore_permissions=True)
		frappe.get_doc(
			{
				"doctype": "Scope Item",
				"code": code,
				"title": code,
				"sequence": 10,
				"enabled": 1,
				"visible_in_proposal": 1,
				"estimated_hours": hours,
				"quantity_mode": mode,
				"phase": PHASE,
				"erpnext_item": SOLD,
			}
		).insert(ignore_permissions=True)

	@classmethod
	def tearDownClass(cls):
		for dt, name in reversed(cls._docs):
			if frappe.db.exists(dt, name):
				frappe.delete_doc(dt, name, force=True, ignore_permissions=True)
		for code in (S_FIX, S_PROP, S_PART):
			if frappe.db.exists("Scope Item", code):
				frappe.delete_doc("Scope Item", code, force=True, ignore_permissions=True)
		cleanup_fiscal_year(getattr(cls, "_fy", None))
		frappe.db.commit()  # nosemgrep — limpieza de fixtures de test
		super().tearDownClass()

	def _make_quotation(self, qty):
		doc = frappe.get_doc(
			{
				"doctype": "Quotation",
				"quotation_to": "Customer",
				"party_name": CUST,
				"proposal_group": "SCL-" + frappe.generate_hash(length=6),
				"company": self.company,
				"currency": self.base,
				"conversion_rate": 1.0,
				"selling_price_list": self.price_list,
				"plc_conversion_rate": 1.0,
				"transaction_date": frappe.utils.today(),
				"workflow_state": "Borrador",
				"proposal_template": TEMPLATE,
				"proposal_cost_center": self.cc,
				"proposal_title": "SCL " + frappe.generate_hash(length=4),
				"items": [{"item_code": SOLD, "item_name": SOLD, "qty": qty, "rate": 1000, "uom": self.uom}],
			}
		)
		doc.insert(ignore_permissions=True, ignore_mandatory=True)
		self.__class__._docs.append(("Quotation", doc.name))
		return doc.name

	def _hours(self, qname, code):
		doc = frappe.get_doc("Quotation", qname)
		return {r.code: r.estimated_hours for r in doc.quotation_scope_items}.get(code)

	def test_seed_scaling_modes(self):
		q = self._make_quotation(qty=5)
		self.assertEqual(self._hours(q, S_FIX), 3, "fijo: horas base sin escalar")
		self.assertEqual(self._hours(q, S_PROP), 10, "proporcional: 2 x 5 unidades")
		self.assertEqual(self._hours(q, S_PART), 0, "particular: 0 al sembrar (captura posterior)")

	def test_resync_recomputes_proporcional_from_base(self):
		q = self._make_quotation(qty=5)
		self.assertEqual(self._hours(q, S_PROP), 10)
		# Cambia la cantidad vendida y resincroniza → recálculo proporcional desde el valor base (2 x 3 = 6).
		doc = frappe.get_doc("Quotation", q)
		doc.items[0].qty = 3
		doc.save(ignore_permissions=True)
		resync_scope_from_catalog(q, dimensions='{"scope": 1}')
		self.assertEqual(self._hours(q, S_PROP), 6, "resync recalcula proporcional desde base")
		self.assertEqual(self._hours(q, S_FIX), 3, "fijo intacto")

	def test_resync_preserva_particular_capturado(self):
		q = self._make_quotation(qty=5)
		# La preventa captura horas en la actividad particular.
		doc = frappe.get_doc("Quotation", q)
		for r in doc.quotation_scope_items:
			if r.code == S_PART:
				r.estimated_hours = 7
		doc.save(ignore_permissions=True)
		resync_scope_from_catalog(q, dimensions='{"scope": 1}')
		self.assertEqual(self._hours(q, S_PART), 7, "particular: resync NO re-pulla; conserva lo capturado")


if __name__ == "__main__":
	unittest.main()

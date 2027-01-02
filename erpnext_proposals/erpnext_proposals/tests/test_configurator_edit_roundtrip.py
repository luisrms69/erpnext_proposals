"""Round-trip de datos del configurador en EDICIÓN (sobre renglón GUARDADO, identificador definitivo).

Comprueba el patrón NATIVO adoptado: las referencias entre renglones (`Quotation Scope Item.source_row`,
`Proposal Required Item.source_item_row`) se establecen contra el `name` DEFINITIVO del Quotation Item ya
persistido y por tanto SOBREVIVEN al guardado; la cantidad de insumos externos se guarda y se puede editar; y
con dos renglones del MISMO item_code cada enlace queda inequívoco. Datos ficticios ``_EDIT …``.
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

ITEM = "_EDIT Servicio"
INSUMO = "_EDIT Insumo"
GROUP = "_EDIT Group"
CUST = "_EDIT Cliente"
TEMPLATE = "_EDIT Template"


def _ensure_template():
	if not frappe.db.exists("Proposal Template", TEMPLATE):
		frappe.get_doc(
			{"doctype": "Proposal Template", "template_name": TEMPLATE, "description": "t"}
		).insert(ignore_permissions=True)


def _ensure_group():
	if not frappe.db.exists("Item Group", GROUP):
		frappe.get_doc(
			{
				"doctype": "Item Group",
				"item_group_name": GROUP,
				"parent_item_group": "All Item Groups",
				"is_group": 0,
			}
		).insert(ignore_permissions=True)


def _ensure_item(code, uom, is_sales=1, is_purchase=0):
	_ensure_group()
	if not frappe.db.exists("Item", code):
		frappe.get_doc(
			{
				"doctype": "Item",
				"item_code": code,
				"item_name": code,
				"item_group": GROUP,
				"stock_uom": uom,
				"is_stock_item": 0,
				"is_sales_item": is_sales,
				"is_purchase_item": is_purchase,
			}
		).insert(ignore_permissions=True)


class TestConfiguratorEditRoundtrip(unittest.TestCase):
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
		cg = frappe.db.get_value("Customer Group", {"is_group": 0}, "name")
		terr = frappe.db.get_value("Territory", {}, "name")
		if not frappe.db.exists("Customer", CUST):
			frappe.get_doc(
				{"doctype": "Customer", "customer_name": CUST, "customer_group": cg, "territory": terr}
			).insert(ignore_permissions=True)
		_ensure_item(ITEM, cls.uom, is_sales=1)
		_ensure_item(INSUMO, cls.uom, is_sales=0, is_purchase=1)
		_ensure_template()
		# `test_duplicate_item_code_links_unambiguous` usa el mismo item_code en varias filas → requiere el
		# ajuste nativo `Selling Settings.allow_multiple_items` (0 en el site fresco de CI). Se habilita y se restaura.
		cls._prev_ami = frappe.db.get_single_value("Selling Settings", "allow_multiple_items")
		frappe.db.set_single_value("Selling Settings", "allow_multiple_items", 1)
		frappe.db.commit()  # nosemgrep -- fixtures de test

	@classmethod
	def tearDownClass(cls):
		frappe.db.set_single_value(
			"Selling Settings", "allow_multiple_items", getattr(cls, "_prev_ami", 0) or 0
		)
		for dt, name in reversed(cls._docs):
			if frappe.db.exists(dt, name):
				frappe.delete_doc(dt, name, force=True, ignore_permissions=True)
		cleanup_fiscal_year(getattr(cls, "_fy", None))
		frappe.db.commit()  # nosemgrep -- limpieza de fixtures de test
		super().tearDownClass()

	def _draft(self, item_codes):
		doc = frappe.get_doc(
			{
				"doctype": "Quotation",
				"quotation_to": "Customer",
				"party_name": CUST,
				"proposal_group": "EDIT-" + frappe.generate_hash(length=6),
				"company": self.company,
				"currency": self.base,
				"conversion_rate": 1.0,
				"selling_price_list": self.price_list,
				"plc_conversion_rate": 1.0,
				"transaction_date": frappe.utils.today(),
				"proposal_cost_center": self.cc,
				"proposal_template": TEMPLATE,
				"proposal_title": "EDIT " + frappe.generate_hash(length=4),
				"items": [
					{"item_code": c, "item_name": c, "qty": 1, "rate": 100, "uom": self.uom}
					for c in item_codes
				],
			}
		)
		doc.insert(ignore_permissions=True, ignore_mandatory=True)
		self.__class__._docs.append(("Quotation", doc.name))
		return doc

	def test_links_use_definitive_name_and_survive_save(self):
		doc = self._draft([ITEM])
		item_name = doc.items[0].name  # name DEFINITIVO (post-insert)
		self.assertFalse(item_name.startswith("new-"))
		# Simula «Configurar producto o servicio»: agrega actividad comercial e insumo externo enlazados al
		# name definitivo del renglón, y guarda (update).
		doc.append(
			"quotation_scope_items",
			{
				"item_code": ITEM,
				"title": "Instalación",
				"estimated_hours": 10,
				"include_in_proposal": 1,
				"is_internal_cost_task": 0,
				"source_row": item_name,
			},
		)
		doc.append(
			"required_items",
			{
				"item": INSUMO,
				"qty": 3,
				"requirement_kind": "external_input",
				"source_item_row": item_name,
			},
		)
		doc.save(ignore_permissions=True)

		fresh = frappe.get_doc("Quotation", doc.name)
		scope = [
			s for s in fresh.quotation_scope_items if s.item_code == ITEM and not s.is_internal_cost_task
		]
		req = [r for r in fresh.required_items if r.item == INSUMO]
		self.assertEqual(len(scope), 1)
		self.assertEqual(len(req), 1)
		# Los enlaces siguen apuntando al name definitivo del renglón (sobreviven al guardado).
		self.assertEqual(scope[0].source_row, item_name)
		self.assertEqual(req[0].source_item_row, item_name)
		self.assertEqual(req[0].qty, 3)

	def test_external_qty_editable_persists(self):
		doc = self._draft([ITEM])
		item_name = doc.items[0].name
		doc.append(
			"required_items",
			{"item": INSUMO, "qty": 2, "requirement_kind": "external_input", "source_item_row": item_name},
		)
		doc.save(ignore_permissions=True)
		# Editar cantidad (reconcile = reemplazo del subconjunto de ESTE renglón).
		fresh = frappe.get_doc("Quotation", doc.name)
		fresh.required_items = [
			r
			for r in fresh.required_items
			if not (r.source_item_row == item_name and r.requirement_kind == "external_input")
		]
		fresh.append(
			"required_items",
			{"item": INSUMO, "qty": 5, "requirement_kind": "external_input", "source_item_row": item_name},
		)
		fresh.save(ignore_permissions=True)

		again = frappe.get_doc("Quotation", doc.name)
		req = [r for r in again.required_items if r.item == INSUMO and r.source_item_row == item_name]
		self.assertEqual(len(req), 1)
		self.assertEqual(req[0].qty, 5)

	# Nota: el ALTA real (captura antes del primer guardado) se prueba por el flujo `savedocs` en
	# `test_component_link_reconcile.py`, que es donde Frappe fija `localname` (no en `doc.insert()` directo).

	def test_duplicate_item_code_links_unambiguous(self):
		doc = self._draft([ITEM, ITEM])  # dos renglones del MISMO item_code
		n1, n2 = doc.items[0].name, doc.items[1].name
		self.assertNotEqual(n1, n2)
		doc.append(
			"quotation_scope_items",
			{
				"item_code": ITEM,
				"title": "A",
				"estimated_hours": 5,
				"include_in_proposal": 1,
				"source_row": n1,
			},
		)
		doc.append(
			"quotation_scope_items",
			{
				"item_code": ITEM,
				"title": "B",
				"estimated_hours": 7,
				"include_in_proposal": 1,
				"source_row": n2,
			},
		)
		doc.save(ignore_permissions=True)

		fresh = frappe.get_doc("Quotation", doc.name)
		by_src = {
			s.source_row: s.estimated_hours
			for s in fresh.quotation_scope_items
			if s.item_code == ITEM and not s.is_internal_cost_task and s.source_row in (n1, n2)
		}
		self.assertEqual(by_src.get(n1), 5)
		self.assertEqual(by_src.get(n2), 7)

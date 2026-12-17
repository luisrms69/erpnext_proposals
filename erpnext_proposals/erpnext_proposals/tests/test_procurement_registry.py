# Copyright (c) 2026, Consultoria en Negocios y Aplicaciones and contributors
# For license information, please see license.txt

"""Registro centralizado de requerimientos de adquisición en Proposal Required Item (espejo de abastecimiento).

Cubre: clasificación requirement_kind (sold_mirror vs external_input), canal derivado, NO doble conteo
económico del espejo, aporte de costo del insumo externo, exclusión de mano de obra propia, sincronización
(upsert/borrado) en Borrador, exclusión del espejo del aprovisionamiento (procurement_occurrences) y del
fingerprint económico de addendas conservando la detección de cambios de adquisición. Datos `_PR …`.
"""

import unittest

import frappe
from frappe.utils import flt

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
from erpnext_proposals.erpnext_proposals.utils import addendum as add
from erpnext_proposals.erpnext_proposals.utils import project as proj
from erpnext_proposals.erpnext_proposals.utils import quotation as qmod

EQ = "_PR Equipo"  # vendido + comprable → sold_mirror
SVC = "_PR Servicio Propio"  # vendido, NO comprable → sin espejo
EXT = "_PR Insumo Externo"  # insumo externo comprable → external_input
CUST = "_PR Cliente"
TEMPLATE = "_PR Template"
BUY_PL = "_PR Compra"


class TestProcurementRegistry(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.company = get_test_company()
		if not cls.company:
			raise unittest.SkipTest("No Company on test site.")
		cls._fy = ensure_current_fiscal_year()
		cls.uom = get_test_uom()
		cls.cc = get_test_cost_center(cls.company)
		cls.price_list = get_test_price_list()
		cls.base = frappe.get_cached_value("Company", cls.company, "default_currency")
		cls.ig = get_test_item_group()
		cls._docs = []
		# Lista de compra + items
		if not frappe.db.exists("Price List", BUY_PL):
			frappe.get_doc(
				{
					"doctype": "Price List",
					"price_list_name": BUY_PL,
					"buying": 1,
					"selling": 0,
					"currency": cls.base,
					"enabled": 1,
				}
			).insert(ignore_permissions=True)
		for code, sales, purchase in ((EQ, 1, 1), (SVC, 1, 0), (EXT, 0, 1)):
			if not frappe.db.exists("Item", code):
				frappe.get_doc(
					{
						"doctype": "Item",
						"item_code": code,
						"item_name": code,
						"item_group": cls.ig,
						"stock_uom": cls.uom,
						"is_stock_item": 0,
						"is_sales_item": sales,
						"is_purchase_item": purchase,
					}
				).insert(ignore_permissions=True)
		# Buying Item Price: EQ=45000, EXT=1000
		for code, rate in ((EQ, 45000.0), (EXT, 1000.0)):
			if not frappe.db.exists("Item Price", {"item_code": code, "price_list": BUY_PL}):
				frappe.get_doc(
					{
						"doctype": "Item Price",
						"item_code": code,
						"price_list": BUY_PL,
						"buying": 1,
						"price_list_rate": rate,
						"currency": cls.base,
						"uom": cls.uom,
					}
				).insert(ignore_permissions=True)
		cg = frappe.db.get_value("Customer Group", {"is_group": 0}, "name")
		terr = frappe.db.get_value("Territory", {}, "name")
		if not frappe.db.exists("Customer", CUST):
			frappe.get_doc(
				{"doctype": "Customer", "customer_name": CUST, "customer_group": cg, "territory": terr}
			).insert(ignore_permissions=True)
		if not frappe.db.exists("Proposal Template", TEMPLATE):
			frappe.get_doc(
				{"doctype": "Proposal Template", "template_name": TEMPLATE, "description": "t"}
			).insert(ignore_permissions=True)
		frappe.db.commit()  # nosemgrep — fixtures de test

	@classmethod
	def tearDownClass(cls):
		for dt, name in reversed(cls._docs):
			if frappe.db.exists(dt, name):
				d = frappe.get_doc(dt, name)
				if d.docstatus == 1:
					try:
						d.cancel()
					except Exception:
						pass
				frappe.delete_doc(dt, name, force=True, ignore_permissions=True)
		cleanup_fiscal_year(getattr(cls, "_fy", None))
		frappe.db.commit()  # nosemgrep — limpieza de fixtures de test
		super().tearDownClass()

	def _mk(self, lines, externals=None):
		doc = frappe.get_doc(
			{
				"doctype": "Quotation",
				"quotation_to": "Customer",
				"party_name": CUST,
				"proposal_group": "PR-" + frappe.generate_hash(length=6),
				"company": self.company,
				"currency": self.base,
				"conversion_rate": 1.0,
				"selling_price_list": self.price_list,
				"plc_conversion_rate": 1.0,
				"transaction_date": frappe.utils.today(),
				"proposal_cost_center": self.cc,
				"proposal_template": TEMPLATE,
				"proposal_title": "PR " + frappe.generate_hash(length=4),
				"items": [
					{"item_code": c, "item_name": c, "qty": q, "rate": r, "uom": self.uom}
					for c, q, r in lines
				],
			}
		)
		if externals:
			for e in externals:
				doc.append(
					"required_items",
					{
						"item": e[0],
						"qty": e[1],
						"requirement_kind": "external_input",
						"provisioning_channel": "material_request",
						"frozen_cost_rate": e[2],
					},
				)
		doc.insert(ignore_permissions=True, ignore_mandatory=True)
		self.__class__._docs.append(("Quotation", doc.name))
		return doc

	def _mirror(self, doc):
		return [r for r in doc.required_items if r.requirement_kind == "sold_mirror"]

	# 1. equipo vendido comprable → espejo
	def test_01_sold_purchasable_creates_mirror(self):
		doc = self._mk([(EQ, 2, 60000)])
		m = self._mirror(doc)
		self.assertEqual(len(m), 1)
		self.assertEqual(m[0].item, EQ)
		self.assertEqual(m[0].provisioning_channel, "sales_order")
		self.assertEqual(flt(m[0].qty), 2.0)
		self.assertTrue(m[0].auto_generated)
		self.assertTrue(m[0].source_item_row)

	# 2. servicio propio (no comprable) → sin espejo
	def test_02_own_service_no_mirror(self):
		doc = self._mk([(SVC, 1, 10000)])
		self.assertEqual(self._mirror(doc), [])

	# 3. espejo NO duplica costo económico (equipo: costo contado una vez = 45000, no 90000)
	def test_03_mirror_no_double_count(self):
		from erpnext_proposals.erpnext_proposals.report.profitability_estimate.profitability_estimate import (
			get_profitability_data,
		)

		doc = self._mk([(EQ, 1, 60000)])
		data = get_profitability_data(doc.name)
		ext = flt(data["totals"].get("item_cost"))
		self.assertEqual(ext, 45000.0, f"costo externo contado una vez; totals={data['totals']}")

	# 4. insumo externo SÍ aporta costo
	def test_04_external_input_contributes_cost(self):
		from erpnext_proposals.erpnext_proposals.report.profitability_estimate.profitability_estimate import (
			get_profitability_data,
		)

		doc = self._mk([(SVC, 1, 10000)], externals=[(EXT, 1, 1000.0)])
		data = get_profitability_data(doc.name)
		ext = flt(data["totals"].get("item_cost"))
		self.assertEqual(ext, 1000.0)

	# 5. sync en cambio de cantidad
	def test_05_mirror_sync_on_qty_change(self):
		doc = self._mk([(EQ, 1, 60000)])
		doc.items[0].qty = 3
		doc.save(ignore_permissions=True)
		m = self._mirror(doc)
		self.assertEqual(len(m), 1)
		self.assertEqual(flt(m[0].qty), 3.0)

	# 6. borrado de línea → espejo eliminado
	def test_06_mirror_removed_on_line_delete(self):
		doc = self._mk([(EQ, 1, 60000), (SVC, 1, 10000)])
		self.assertEqual(len(self._mirror(doc)), 1)
		doc.set("items", [r for r in doc.items if r.item_code != EQ])
		doc.save(ignore_permissions=True)
		self.assertEqual(self._mirror(doc), [])

	# 7. procurement_occurrences EXCLUYE el espejo (sales_order) e INCLUYE el insumo externo
	def test_07_procurement_excludes_mirror(self):
		doc = self._mk([(EQ, 1, 60000)], externals=[(EXT, 1, 1000.0)])
		occ = proj.procurement_occurrences(doc)
		items = {o["item_code"] for o in occ}
		self.assertIn(EXT, items, "insumo externo (material_request) sí aprovisiona")
		self.assertNotIn(EQ, items, "espejo (sales_order) NO aprovisiona (evita duplicar con OV→OC)")

	# 8. addenda: cambio de COSTO del espejo NO altera el fingerprint económico, pero SÍ el de adquisición
	def test_08_addenda_mirror_excluded_from_economic_but_detected_in_procurement(self):
		doc = self._mk([(EQ, 1, 60000)])
		p1 = add._addendum_delta_payload(doc)
		m = self._mirror(doc)[0]
		m.frozen_cost_rate = 99999.0  # cambia costo del espejo
		p2 = add._addendum_delta_payload(doc)
		self.assertEqual(p1["external"], p2["external"], "el espejo no entra al fingerprint económico")
		self.assertNotEqual(
			p1["procurement"], p2["procurement"], "el cambio de costo de adquisición SÍ se detecta"
		)

	# 9. canal derivado sin NCE disponible → sales_order/material_request (NCE requiere acti_customs)
	def test_09_channel_derivation_without_nce(self):
		self.assertEqual(qmod._provisioning_channel(EQ, "sold_mirror"), "sales_order")
		self.assertEqual(qmod._provisioning_channel(EXT, "external_input"), "material_request")


if __name__ == "__main__":
	unittest.main()

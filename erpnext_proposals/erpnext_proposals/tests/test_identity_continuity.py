"""Continuidad de identidad particular del producto Quotation → OV → OC (ADR-0038), PROBADA por tests.

No basta el diseño: estas pruebas verifican que el fabricante / No. de parte capturados en la propuesta
sobreviven a cada salto de la cadena comercial:

- Pierna A — ``make_sales_order`` NATIVO copia el CF ``proposal_manufacturer`` / ``proposal_manufacturer_part_no``
  del renglón de Quotation al renglón de Sales Order (mismo fieldname → el mapeo nativo lo arrastra).
- Pierna B — el hook propio (``purchase_order.map_identity_from_sales_order``) propaga esa identidad desde el
  renglón de OV a los campos NATIVOS (``manufacturer`` / ``manufacturer_part_no``) del renglón de OC enlazado.

Datos ficticios (`_CID …`); no usa información de ninguna organización.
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

ITEM = "_CID Equipo"
GROUP = "_CID Grupo"  # grupo propio del test: sin perfil → resuelve a `convencional` (ver setUpClass)
MFR = "_CID Fabricante"
PART = "PN-CID-001"
SUPPLIER = "_CID Proveedor"
CUST = "_CID Cliente"


class TestIdentityContinuity(unittest.TestCase):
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
		cg = frappe.db.get_value("Customer Group", {"is_group": 0}, "name")
		terr = frappe.db.get_value("Territory", {}, "name")
		sg = frappe.db.get_value("Supplier Group", {"is_group": 0}, "name")
		if not (cg and sg):
			raise unittest.SkipTest("Faltan Customer/Supplier Group en el site.")

		if not frappe.db.exists("Manufacturer", MFR):
			frappe.get_doc({"doctype": "Manufacturer", "short_name": MFR}).insert(ignore_permissions=True)
		if not frappe.db.exists("Customer", CUST):
			frappe.get_doc(
				{"doctype": "Customer", "customer_name": CUST, "customer_group": cg, "territory": terr}
			).insert(ignore_permissions=True)
		if not frappe.db.exists("Supplier", SUPPLIER):
			frappe.get_doc({"doctype": "Supplier", "supplier_name": SUPPLIER, "supplier_group": sg}).insert(
				ignore_permissions=True
			)
		# Grupo propio del test, SIN perfil de captura y bajo la raíz de grupos: `_CID Equipo` (equipo/hardware)
		# resuelve a `convencional` y NO hereda `bolsa_horas` de árboles de otros tests. Así este test —que
		# verifica la continuidad de IDENTIDAD (fabricante/No. de parte), no la captura— no queda sujeto a la
		# validación hora-bolsa (que exigiría asignar horas a perfiles). No toca metadata de la app.
		if not frappe.db.exists("Item Group", GROUP):
			frappe.get_doc(
				{
					"doctype": "Item Group",
					"item_group_name": GROUP,
					"parent_item_group": "All Item Groups",
					"is_group": 0,
				}
			).insert(ignore_permissions=True)
		if not frappe.db.exists("Item", ITEM):
			frappe.get_doc(
				{
					"doctype": "Item",
					"item_code": ITEM,
					"item_name": ITEM,
					"item_group": GROUP,
					"stock_uom": cls.uom,
					"is_stock_item": 0,
					"is_sales_item": 1,
					"is_purchase_item": 1,
				}
			).insert(ignore_permissions=True)
		# Idempotente: si el item persiste de una corrida previa en otro grupo (p. ej. uno que hereda
		# `bolsa_horas`), se reubica en el grupo propio del test. Es dato de prueba del propio test.
		frappe.db.set_value("Item", ITEM, "item_group", GROUP)
		frappe.db.set_value("Item", ITEM, "proposal_economic_behavior", "one_time")
		frappe.db.commit()  # nosemgrep — fixtures de test

	@classmethod
	def tearDownClass(cls):
		# Orden inverso de inserción = respeta dependencias (OC → OV → Quotation). Cancela lo submitted
		# antes de borrar (un submitted no se puede eliminar).
		for dt, name in reversed(cls._docs):
			if not frappe.db.exists(dt, name):
				continue
			if frappe.db.get_value(dt, name, "docstatus") == 1:
				frappe.get_doc(dt, name).cancel()
			frappe.delete_doc(dt, name, force=True, ignore_permissions=True)
		cleanup_fiscal_year(getattr(cls, "_fy", None))
		frappe.db.commit()  # nosemgrep — limpieza de fixtures de test
		super().tearDownClass()

	def _submitted_quotation(self):
		doc = frappe.get_doc(
			{
				"doctype": "Quotation",
				"quotation_to": "Customer",
				"party_name": CUST,
				"proposal_group": "CID-" + frappe.generate_hash(length=6),
				"company": self.company,
				"currency": "MXN",
				"selling_price_list": self.price_list,
				"transaction_date": frappe.utils.today(),
				"proposal_cost_center": self.cc,
				"proposal_title": "CID " + frappe.generate_hash(length=4),
				"items": [
					{
						"item_code": ITEM,
						"item_name": ITEM,
						"qty": 2,
						"rate": 1000,
						"uom": self.uom,
						"proposal_manufacturer": MFR,
						"proposal_manufacturer_part_no": PART,
					}
				],
			}
		)
		doc.insert(ignore_permissions=True, ignore_mandatory=True)
		self.__class__._docs.append(("Quotation", doc.name))
		doc.reload()
		doc.flags.ignore_mandatory = True
		doc.flags.ignore_links = True
		doc.submit()
		return doc

	def test_leg_a_quotation_identity_flows_to_sales_order(self):
		from erpnext.selling.doctype.quotation.quotation import make_sales_order

		q = self._submitted_quotation()
		# El renglón de la Quotation conserva la identidad capturada.
		self.assertEqual(q.items[0].proposal_manufacturer, MFR)
		self.assertEqual(q.items[0].proposal_manufacturer_part_no, PART)

		so = make_sales_order(q.name)
		# El mapeo NATIVO Quotation→OV arrastra el CF homónimo al renglón de la OV.
		self.assertEqual(so.items[0].get("proposal_manufacturer"), MFR, "fabricante preservado en la OV")
		self.assertEqual(so.items[0].get("proposal_manufacturer_part_no"), PART, "No. de parte en la OV")

	def test_leg_b_sales_order_identity_maps_to_purchase_order(self):
		from erpnext.selling.doctype.quotation.quotation import make_sales_order

		q = self._submitted_quotation()
		so = make_sales_order(q.name)
		so.delivery_date = so.transaction_date
		so.flags.ignore_permissions = True
		so.insert(ignore_permissions=True)
		self.__class__._docs.append(("Sales Order", so.name))
		so.submit()
		so_item = so.items[0]
		self.assertEqual(so_item.proposal_manufacturer, MFR)  # precondición de la pierna B

		# OC enlazada al renglón de la OV, exactamente como la crea el mapeo nativo (sales_order_item).
		po = frappe.get_doc(
			{
				"doctype": "Purchase Order",
				"supplier": SUPPLIER,
				"company": self.company,
				"currency": "MXN",
				"schedule_date": frappe.utils.today(),
				"items": [
					{
						"item_code": ITEM,
						"qty": 2,
						"rate": 500,
						"uom": self.uom,
						"schedule_date": frappe.utils.today(),
						"cost_center": self.cc,
						"sales_order": so.name,
						"sales_order_item": so_item.name,
					}
				],
			}
		)
		po.insert(ignore_permissions=True)  # validate → map_identity_from_sales_order
		self.__class__._docs.append(("Purchase Order", po.name))

		# La identidad particular aterriza en los campos NATIVOS del renglón de compra.
		self.assertEqual(po.items[0].manufacturer, MFR, "fabricante nativo preservado en la OC")
		self.assertEqual(po.items[0].manufacturer_part_no, PART, "No. de parte nativo preservado en la OC")

	def test_leg_b_no_sobrescribe_identidad_explicita(self):
		from erpnext.selling.doctype.quotation.quotation import make_sales_order

		q = self._submitted_quotation()
		so = make_sales_order(q.name)
		so.delivery_date = so.transaction_date
		so.flags.ignore_permissions = True
		so.insert(ignore_permissions=True)
		self.__class__._docs.append(("Sales Order", so.name))
		so.submit()

		po = frappe.get_doc(
			{
				"doctype": "Purchase Order",
				"supplier": SUPPLIER,
				"company": self.company,
				"currency": "MXN",
				"schedule_date": frappe.utils.today(),
				"items": [
					{
						"item_code": ITEM,
						"qty": 2,
						"rate": 500,
						"uom": self.uom,
						"schedule_date": frappe.utils.today(),
						"cost_center": self.cc,
						"sales_order": so.name,
						"sales_order_item": so.items[0].name,
						"manufacturer": MFR,
						"manufacturer_part_no": "PN-OVERRIDE",  # capturado explícitamente en la OC
					}
				],
			}
		)
		po.insert(ignore_permissions=True)  # fill-if-empty → NO pisa el valor explícito
		self.__class__._docs.append(("Purchase Order", po.name))
		self.assertEqual(
			po.items[0].manufacturer_part_no, "PN-OVERRIDE", "respeta la captura explícita de la OC"
		)


if __name__ == "__main__":
	unittest.main()

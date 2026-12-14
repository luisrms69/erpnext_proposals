"""Reutilización del configurador desde Sales Order y Purchase Order, sin Quotation previa (ADR-0038 p.6).

Comprueba que la captura opera directamente sobre documentos de venta y compra:
- **Orden de Venta** (sin Quotation): semántica de VENTA — precio por margen bruto + identidad particular en
  los CF ``proposal_manufacturer`` / ``proposal_manufacturer_part_no`` del Sales Order Item.
- **Orden de Compra** (sin Quotation): semántica de COMPRA — precio = costo, **SIN margen comercial**;
  identidad en los campos NATIVOS ``manufacturer`` / ``manufacturer_part_no``.
Reutiliza el motor económico (margen) solo donde aplica, sin dependencias de Quotation. Datos ``_SOP …``.
"""

import unittest

import frappe
from frappe.tests.utils import change_settings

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
from erpnext_proposals.erpnext_proposals.utils import capture

PROD = "_SOP Producto"
MFR = "_SOP Fabricante"
SUP = "_SOP Proveedor"
CUST = "_SOP Cliente"


class TestConfiguratorFromSalesAndPurchase(unittest.TestCase):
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
		sg = frappe.db.get_value("Supplier Group", {"is_group": 0}, "name")
		if not frappe.db.exists("Customer", CUST):
			frappe.get_doc(
				{"doctype": "Customer", "customer_name": CUST, "customer_group": cg, "territory": terr}
			).insert(ignore_permissions=True)
		if not frappe.db.exists("Manufacturer", MFR):
			frappe.get_doc({"doctype": "Manufacturer", "short_name": MFR}).insert(ignore_permissions=True)
		if not frappe.db.exists("Supplier", SUP):
			frappe.get_doc({"doctype": "Supplier", "supplier_name": SUP, "supplier_group": sg}).insert(
				ignore_permissions=True
			)
		if not frappe.db.exists("Item", PROD):
			frappe.get_doc(
				{
					"doctype": "Item",
					"item_code": PROD,
					"item_name": PROD,
					"item_group": ig,
					"stock_uom": cls.uom,
					"is_stock_item": 0,
					"is_sales_item": 1,
					"is_purchase_item": 1,
				}
			).insert(ignore_permissions=True)
		frappe.db.set_value("Item", PROD, "proposal_economic_behavior", "one_time")
		# CC válido y RESOLUBLE para la OV directa: se declara `cls.cc` como Item Default de VENTA del propio
		# item de prueba, de modo que la resolución NATIVA de ERPNext (get_default_cost_center) lo entregue a
		# las líneas de venta capturadas. Es dato de prueba del propio test (no toca metadata de la app).
		_item = frappe.get_doc("Item", PROD)
		if not any(
			d.company == cls.company and d.get("selling_cost_center")
			for d in (_item.get("item_defaults") or [])
		):
			_item.append("item_defaults", {"company": cls.company, "selling_cost_center": cls.cc})
			_item.save(ignore_permissions=True)
		frappe.db.commit()  # nosemgrep — fixtures de test

	@classmethod
	def tearDownClass(cls):
		for dt, name in reversed(cls._docs):
			if frappe.db.exists(dt, name):
				if frappe.db.get_value(dt, name, "docstatus") == 1:
					frappe.get_doc(dt, name).cancel()
				frappe.delete_doc(dt, name, force=True, ignore_permissions=True)
		cleanup_fiscal_year(getattr(cls, "_fy", None))
		frappe.db.commit()  # nosemgrep — limpieza de fixtures de test
		super().tearDownClass()

	def test_sales_order_sin_quotation(self):
		# Orden de Venta creada directamente (sin Quotation) + captura de venta (margen + identidad).
		so = frappe.get_doc(
			{
				"doctype": "Sales Order",
				"customer": CUST,
				"company": self.company,
				"currency": self.base,
				"conversion_rate": 1.0,
				"selling_price_list": self.price_list,
				"plc_conversion_rate": 1.0,
				"transaction_date": frappe.utils.today(),
				"delivery_date": frappe.utils.today(),
				"items": [
					{
						"item_code": PROD,
						"qty": 1,
						"rate": 1,
						"uom": self.uom,
						"cost_center": self.cc,  # renglón inicial creado por la prueba: CC explícito
						"delivery_date": frappe.utils.today(),
					}
				],
			}
		)
		so.insert(ignore_permissions=True, ignore_mandatory=True)
		self.__class__._docs.append(("Sales Order", so.name))
		self.assertFalse(so.items[0].get("prevdoc_docname"), "la OV no proviene de una Quotation")

		# PROD ya está en la OV (renglón inicial); la captura agrega una 2ª línea del MISMO maestro con
		# identidad particular. ERPNext lo bloquea salvo Selling Settings.allow_multiple_items=1 (default de
		# fábrica 0). Se habilita SOLO durante la captura (change_settings auto-restaura). Ver inventario Punto 26.
		with change_settings("Selling Settings", {"allow_multiple_items": 1}):
			capture.add_to_sales_order(
				so.name,
				lines=[
					{
						"item_code": PROD,
						"qty": 2,
						"cost": 75,
						"margin_pct": 25,
						"manufacturer": MFR,
						"part_no": "SO-1",
					}
				],
			)
		doc = frappe.get_doc("Sales Order", so.name)
		added = [r for r in doc.items if r.rate == 100.0]  # 75 / (1 - 0.25) = 100
		self.assertTrue(added, "precio por margen bruto aplicado en la OV")
		self.assertEqual(added[0].proposal_manufacturer, MFR, "identidad particular en la OV (CF)")
		self.assertEqual(added[0].proposal_manufacturer_part_no, "SO-1")
		# Fallo 5 (etapa 2): el renglón incorporado por `_capture_sold_line` recibe AUTOMÁTICAMENTE el CC
		# resuelto por la vía nativa (OV directa, sin Quotation) → permite guardar sin relajar la obligatoriedad.
		self.assertEqual(
			added[0].cost_center, self.cc, "CC auto-asignado al renglón capturado en la OV directa"
		)

	def test_purchase_order_sin_quotation_sin_margen(self):
		# Orden de Compra creada directamente (sin Quotation) + captura de COMPRA: costo sin margen + identidad nativa.
		po = frappe.get_doc(
			{
				"doctype": "Purchase Order",
				"supplier": SUP,
				"company": self.company,
				"currency": self.base,
				"conversion_rate": 1.0,
				"buying_price_list": None,
				"transaction_date": frappe.utils.today(),
				"schedule_date": frappe.utils.today(),
				"items": [
					{
						"item_code": PROD,
						"qty": 1,
						"rate": 1,
						"uom": self.uom,
						"schedule_date": frappe.utils.today(),
						"cost_center": self.cc,
					}
				],
			}
		)
		po.insert(ignore_permissions=True, ignore_mandatory=True)
		self.__class__._docs.append(("Purchase Order", po.name))

		# PROD ya está en la OC; la captura agrega una 2ª línea del MISMO maestro. ERPNext lo bloquea salvo
		# Buying Settings.allow_multiple_items=1 (default 0). Se habilita SOLO durante la captura. Ver Punto 26.
		with change_settings("Buying Settings", {"allow_multiple_items": 1}):
			capture.add_to_purchase_order(
				po.name,
				lines=[
					{
						"item_code": PROD,
						"qty": 3,
						"cost": 75,
						"margin_pct": 25,  # debe IGNORARSE en compra
						"manufacturer": MFR,
						"part_no": "PO-9",
						"schedule_date": frappe.utils.today(),
						"cost_center": self.cc,
					}
				],
			)
		doc = frappe.get_doc("Purchase Order", po.name)
		added = next(r for r in doc.items if r.qty == 3)
		self.assertEqual(added.rate, 75.0, "compra usa el COSTO, SIN margen comercial (no 100)")
		self.assertEqual(added.manufacturer, MFR, "identidad en el campo NATIVO de compra")
		self.assertEqual(added.manufacturer_part_no, "PO-9")

	def test_navegacion_compartida_sin_quotation(self):
		# La navegación/resolución de perfil es la misma, sin depender de Quotation.
		ig = frappe.db.get_value("Item", PROD, "item_group")
		self.assertIn(PROD, [r["item_code"] for r in capture.items_in_group(ig)])
		self.assertEqual(
			capture.resolve_profile(item_code=PROD, company=self.company)["profile"], "convencional"
		)


if __name__ == "__main__":
	unittest.main()

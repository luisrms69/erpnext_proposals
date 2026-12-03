# Copyright (c) 2026, Consultoria en Negocios y Aplicaciones and contributors
# For license information, please see license.txt

"""Regresión: resolución de costo externo respetando la lista de compra PREDETERMINADA del Item
(``Item Default.default_price_list`` por Company) con prioridad sobre ``Buying Settings``, y bloqueo por
costo faltante cuando esa lista no tiene precio vigente (sin caer a otra lista). Genérico, sin Microsoft.
Importes en MXN (base de la Company de pruebas) para aislar la LÓGICA DE SELECCIÓN de lista del tipo de
cambio. Datos ficticios.
"""

import unittest

import frappe

from erpnext_proposals.erpnext_proposals.tests.company import (
	get_test_company,
	get_test_item_group,
	get_test_uom,
)
from erpnext_proposals.erpnext_proposals.utils.item_cost import resolve_external_cost

UOM = "_Test UOM"
PL_PREF = "_IC Pref Buying"  # lista "preferida" (simula Microsoft NCE - Compra)
PL_GEN = "_IC Gen Buying"  # lista genérica (se fija como default global de Buying Settings)
OLD = "2000-01-01"


def _plist(name):
	if not frappe.db.exists("Price List", name):
		frappe.get_doc(
			{"doctype": "Price List", "price_list_name": name, "buying": 1, "selling": 0, "currency": "MXN"}
		).insert(ignore_permissions=True)


def _item(code, company, default_pl=None):
	if not frappe.db.exists("Item", code):
		frappe.get_doc(
			{
				"doctype": "Item",
				"item_code": code,
				"item_name": code,
				"item_group": get_test_item_group(),
				"stock_uom": UOM,
				"is_stock_item": 0,
				"is_sales_item": 1,
				"is_purchase_item": 1,
			}
		).insert(ignore_permissions=True)
	if default_pl:
		it = frappe.get_doc("Item", code)
		it.set("item_defaults", [])
		it.append("item_defaults", {"company": company, "default_price_list": default_pl})
		it.save(ignore_permissions=True)


def _price(item, price_list, rate, valid_upto=None):
	existing = frappe.db.exists("Item Price", {"item_code": item, "price_list": price_list})
	vals = {"price_list_rate": rate, "valid_from": OLD, "uom": UOM}
	if valid_upto:
		vals["valid_upto"] = valid_upto
	if existing:
		frappe.db.set_value("Item Price", existing, vals)
	else:
		frappe.get_doc(
			dict(doctype="Item Price", item_code=item, price_list=price_list, buying=1, **vals)
		).insert(ignore_permissions=True)


class TestItemCostDefaultPriceList(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.company = get_test_company()
		get_test_uom(UOM)
		_plist(PL_PREF)
		_plist(PL_GEN)
		# Buying Settings global apunta a la lista GENÉRICA (el "desempate" previo).
		cls._prev_bpl = frappe.db.get_single_value("Buying Settings", "buying_price_list")
		frappe.db.set_single_value("Buying Settings", "buying_price_list", PL_GEN)
		# Items de prueba.
		_item("_IC Default", cls.company, default_pl=PL_PREF)
		_price("_IC Default", PL_PREF, 100.0)
		_price("_IC Default", PL_GEN, 999.0)  # conflicto: la genérica NO debe ganar
		_item("_IC NoDefault", cls.company)
		_price("_IC NoDefault", PL_GEN, 50.0)  # sin default → única/global
		_item("_IC DefEmpty", cls.company, default_pl=PL_PREF)
		_price("_IC DefEmpty", PL_GEN, 77.0)  # default PREF SIN precio → bloquear (no usar GEN)
		_item("_IC DefZero", cls.company, default_pl=PL_PREF)
		_price("_IC DefZero", PL_PREF, 0.0)  # costo $0 legítimo en la predeterminada
		_item("_IC DefExpired", cls.company, default_pl=PL_PREF)
		_price("_IC DefExpired", PL_PREF, 120.0, valid_upto="2001-01-01")  # vencida → sin vigente → bloquear
		_price("_IC DefExpired", PL_GEN, 60.0)  # no debe usarse
		frappe.db.commit()  # nosemgrep — fixtures de test

	@classmethod
	def tearDownClass(cls):
		frappe.db.set_single_value("Buying Settings", "buying_price_list", cls._prev_bpl or "")
		frappe.db.commit()  # nosemgrep — restaurar global
		super().tearDownClass()

	def _ec(self, code, company=None):
		return resolve_external_cost(code, UOM, frappe.utils.today(), company or self.company)

	def test_default_pl_wins_over_global(self):
		ec = self._ec("_IC Default")
		self.assertEqual(ec.source, "buying_item_price")
		self.assertEqual(
			round(ec.amount, 2), 100.00, "usa la lista predeterminada del Item, no la global (999)"
		)

	def test_no_default_uses_previous_behavior(self):
		ec = self._ec("_IC NoDefault")
		self.assertEqual(ec.source, "buying_item_price")
		self.assertEqual(round(ec.amount, 2), 50.00)

	def test_default_without_valid_price_blocks(self):
		# Lista predeterminada configurada pero SIN precio vigente en ella → irresoluble (bloquea), no cae a GEN.
		ec = self._ec("_IC DefEmpty")
		self.assertEqual(ec.source, "ambiguo_price_list")
		self.assertIsNone(ec.amount)

	def test_default_zero_cost_is_valid(self):
		ec = self._ec("_IC DefZero")
		self.assertEqual(
			ec.source, "buying_item_price", "costo $0 en la predeterminada es válido, no sin_costo"
		)
		self.assertEqual(ec.amount, 0.0)

	def test_default_expired_price_blocks(self):
		# Precio en la predeterminada con vigencia vencida → no hay precio aplicable hoy → bloquea (no usa GEN).
		ec = self._ec("_IC DefExpired")
		self.assertEqual(ec.source, "ambiguo_price_list")
		self.assertIsNone(ec.amount)

	def test_multicompany_default_scoped_by_company(self):
		# Otra Company SIN fila de Item Default para el Item → no aplica el default; cae al comportamiento
		# previo (global GEN tiene precio 999 para _IC Default) → usa 999, no 100.
		other = "_IC Co B"
		if not frappe.db.exists("Company", other):
			frappe.get_doc(
				{
					"doctype": "Company",
					"company_name": other,
					"abbr": "_ICB",
					"default_currency": "MXN",
					"country": "Mexico",
				}
			).insert(ignore_permissions=True)
		ec = self._ec("_IC Default", company=other)
		self.assertEqual(ec.source, "buying_item_price")
		self.assertEqual(round(ec.amount, 2), 999.00, "sin default para esa Company → global GEN")


if __name__ == "__main__":
	unittest.main()

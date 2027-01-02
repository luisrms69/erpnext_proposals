"""Reconciliación server-side de enlaces de componentes vía el mapa NATIVO `localname → name` de Frappe.

En el flujo real `frappe/desk/form/save.py: savedocs → set_local_name`, cada fila NUEVA (`__islocal`) conserva
su nombre de cliente en `localname` y recibe el `name` definitivo ANTES de `validate`. El configurador estampa
`source_row`/`source_item_row` con ese nombre de cliente; `_reconcile_component_parent_links` (en
`on_quotation_validate`) lo traduce al `name` definitivo del Quotation Item padre. Sin identificador propio,
sin inferencia por orden/item_code. Se prueba con el flujo REAL `savedocs`, INSERT y UPDATE, incluyendo
productos sin actividades y con insumos externos. Datos ficticios ``_RL …``.
"""

import json
import unittest

import frappe
from frappe.desk.form import save as form_save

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

ITEM = "_RL Servicio"
INSUMO = "_RL Insumo"
GROUP = "_RL Group"
CUST = "_RL Cliente"
TEMPLATE = "_RL Template"


def _ensure(dt, exists_filter, doc):
	if not frappe.db.exists(dt, exists_filter):
		frappe.get_doc(doc).insert(ignore_permissions=True)


class TestComponentLinkReconcile(unittest.TestCase):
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
		_ensure(
			"Item Group",
			GROUP,
			{
				"doctype": "Item Group",
				"item_group_name": GROUP,
				"parent_item_group": "All Item Groups",
				"is_group": 0,
			},
		)
		_ensure(
			"Item",
			ITEM,
			{
				"doctype": "Item",
				"item_code": ITEM,
				"item_name": ITEM,
				"item_group": GROUP,
				"stock_uom": cls.uom,
				"is_stock_item": 0,
				"is_sales_item": 1,
			},
		)
		_ensure(
			"Item",
			INSUMO,
			{
				"doctype": "Item",
				"item_code": INSUMO,
				"item_name": INSUMO,
				"item_group": GROUP,
				"stock_uom": cls.uom,
				"is_stock_item": 0,
				"is_sales_item": 0,
				"is_purchase_item": 1,
			},
		)
		_ensure(
			"Customer",
			CUST,
			{"doctype": "Customer", "customer_name": CUST, "customer_group": cg, "territory": terr},
		)
		_ensure(
			"Proposal Template",
			TEMPLATE,
			{"doctype": "Proposal Template", "template_name": TEMPLATE, "description": "t"},
		)
		# item_code duplicado en varias filas (prueba deliberada) → requiere el ajuste nativo
		# `Selling Settings.allow_multiple_items` (0 en el site fresco de CI). Se habilita y se restaura.
		cls._prev_ami = frappe.db.get_single_value("Selling Settings", "allow_multiple_items")
		frappe.db.set_single_value("Selling Settings", "allow_multiple_items", 1)
		frappe.db.commit()  # nosemgrep -- fixtures de test

	@classmethod
	def tearDownClass(cls):
		frappe.db.set_single_value(
			"Selling Settings", "allow_multiple_items", getattr(cls, "_prev_ami", 0) or 0
		)
		for dt, name in reversed(cls._docs):
			if name and frappe.db.exists(dt, name):
				frappe.delete_doc(dt, name, force=True, ignore_permissions=True)
		cleanup_fiscal_year(getattr(cls, "_fy", None))
		frappe.db.commit()  # nosemgrep -- limpieza de fixtures de test
		super().tearDownClass()

	# --- Constructores de payload que imitan el navegador (nombres de cliente "new-…", __islocal) ----------
	def _line(self, token, activities=(), externals=()):
		item = {
			"doctype": "Quotation Item",
			"__islocal": 1,
			"name": token,
			"item_code": ITEM,
			"item_name": ITEM,
			"qty": 1,
			"rate": 100,
			"uom": self.uom,
		}
		scope, req = [], []
		for i, h in enumerate(activities):
			scope.append(
				{
					"doctype": "Quotation Scope Item",
					"__islocal": 1,
					"name": f"new-qsi-{token}-{i}",
					"item_code": ITEM,
					"title": f"Act {token}-{i}",
					"estimated_hours": h,
					"include_in_proposal": 1,
					"is_internal_cost_task": 0,
					"source_row": token,  # nombre de cliente del renglón (→ localname en el servidor)
				}
			)
		for i, q in enumerate(externals):
			req.append(
				{
					"doctype": "Proposal Required Item",
					"__islocal": 1,
					"name": f"new-pri-{token}-{i}",
					"item": INSUMO,
					"qty": q,
					"requirement_kind": "external_input",
					"source_item_row": token,
				}
			)
		return item, scope, req

	def _base_payload(self):
		return {
			"doctype": "Quotation",
			"__islocal": 1,
			"name": "new-quotation-" + frappe.generate_hash(length=6),
			"quotation_to": "Customer",
			"party_name": CUST,
			"proposal_group": "RL-" + frappe.generate_hash(length=8),
			"company": self.company,
			"currency": self.base,
			"conversion_rate": 1.0,
			"selling_price_list": self.price_list,
			"plc_conversion_rate": 1.0,
			"transaction_date": frappe.utils.today(),
			"proposal_cost_center": self.cc,
			"proposal_template": TEMPLATE,
			"proposal_title": "RL " + frappe.generate_hash(length=4),
			"items": [],
			"quotation_scope_items": [],
			"required_items": [],
		}

	def _savedocs(self, payload):
		form_save.savedocs(json.dumps(payload), "Save")
		name = frappe.db.get_value("Quotation", {"proposal_group": payload["proposal_group"]}, "name")
		if name and ("Quotation", name) not in self.__class__._docs:
			self.__class__._docs.append(("Quotation", name))
		return name

	# --- Pruebas ------------------------------------------------------------------------------------------
	def test_insert_resolves_localname_duplicate_item_code(self):
		# INSERT real por savedocs: dos líneas del MISMO item_code (tokens de cliente distintos), con actividad
		# e insumo. La reconciliación traduce source_row/source_item_row al name definitivo de CADA línea.
		p = self._base_payload()
		for token, hrs, qty in (("new-quotation-item-a", 5, 2), ("new-quotation-item-b", 7, 3)):
			it, sc, rq = self._line(token, activities=(hrs,), externals=(qty,))
			p["items"].append(it)
			p["quotation_scope_items"] += sc
			p["required_items"] += rq
		name = self._savedocs(p)
		doc = frappe.get_doc("Quotation", name)
		na = doc.items[0].name
		nb = doc.items[1].name
		act = {
			s.source_row: s.estimated_hours for s in doc.quotation_scope_items if not s.is_internal_cost_task
		}
		ext = {r.source_item_row: r.qty for r in doc.required_items if r.item == INSUMO}
		# token-a → items[0], token-b → items[1]; enlaces = name definitivo (no tokens "new-…").
		self.assertEqual(act.get(na), 5)
		self.assertEqual(act.get(nb), 7)
		self.assertEqual(ext.get(na), 2)
		self.assertEqual(ext.get(nb), 3)
		for key in list(act) + list(ext):
			self.assertFalse(str(key).startswith("new-"), f"token obsoleto sobrevivió: {key}")

	def test_update_new_line_resolves_localname(self):
		# UPDATE real por savedocs: a una cotización guardada se le agrega una línea NUEVA con actividad e insumo.
		p = self._base_payload()
		it, _, _ = self._line("new-quotation-item-x")  # línea inicial sin componentes
		p["items"].append(it)
		name = self._savedocs(p)

		# Segundo savedocs (update): doc existente + línea nueva con token de cliente.
		upd = frappe.get_doc("Quotation", name).as_dict()
		upd.pop("__islocal", None)
		it2, sc2, rq2 = self._line("new-quotation-item-y", activities=(9,), externals=(4,))
		upd["items"].append(it2)
		upd["quotation_scope_items"] = list(upd.get("quotation_scope_items") or []) + sc2
		upd["required_items"] = list(upd.get("required_items") or []) + rq2
		form_save.savedocs(frappe.as_json(upd), "Save")

		doc = frappe.get_doc("Quotation", name)
		names = {i.name for i in doc.items}
		act = [s for s in doc.quotation_scope_items if not s.is_internal_cost_task]
		ext = [r for r in doc.required_items if r.item == INSUMO]
		self.assertEqual(len(act), 1)
		self.assertEqual(len(ext), 1)
		self.assertIn(act[0].source_row, names)
		self.assertFalse(act[0].source_row.startswith("new-"))
		self.assertEqual(ext[0].source_item_row, act[0].source_row)
		self.assertEqual(ext[0].qty, 4)

	def test_product_without_activities_and_independent_external(self):
		# Línea SIN actividades (solo comercial) + un insumo independiente (sin source_item_row). No rompe ni
		# asocia incorrectamente.
		p = self._base_payload()
		it, _, _ = self._line("new-quotation-item-z")  # sin componentes
		p["items"].append(it)
		p["required_items"].append(
			{
				"doctype": "Proposal Required Item",
				"__islocal": 1,
				"name": "new-pri-indep",
				"item": INSUMO,
				"qty": 1,
				"requirement_kind": "external_input",
			}
		)
		name = self._savedocs(p)
		doc = frappe.get_doc("Quotation", name)
		self.assertEqual(len([s for s in doc.quotation_scope_items if not s.is_internal_cost_task]), 0)
		indep = [r for r in doc.required_items if r.item == INSUMO and not r.source_item_row]
		self.assertEqual(len(indep), 1)  # permanece independiente

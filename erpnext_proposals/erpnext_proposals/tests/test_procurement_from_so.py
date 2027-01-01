# Copyright (c) 2026, Consultoria en Negocios y Aplicaciones and contributors
# For license information, please see license.txt

"""ADR-0040 (corrección): aprovisionamiento OV → OC **sin Material Request**. Desde la Orden de Venta se
generan Órdenes de Compra NATIVAS con los requerimientos comprables PENDIENTES de la propuesta:

- Recupera productos vendidos comprables (`sold_mirror`) + insumos externos comprables (`external_input`).
- Excluye servicios no comprables (sin Required Item) y coordinación interna (`is_purchase_item=0`).
- Control de pendientes por `Purchase Order Item.proposal_required_item` (parciales, canceladas, concurrencia).
- Preserva identidad/cantidad/uom y `proposal_required_item`+Project; NO impone precio; qty = una ocurrencia.

Datos ficticios ``_PO …``. El control de pendientes se prueba a nivel de `Purchase Order Item.docstatus`
(0=Borrador reserva, 2=cancelada libera) sin depender de la maquinaria de submit nativa de Buying.
"""

import unittest

import frappe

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
from erpnext_proposals.erpnext_proposals.utils import purchasing as pur

UOM = "_PO UOM"
PROD = "_PO SoldProd"  # vendido COMPRABLE (sold_mirror)
SVC = "_PO Service"  # vendido NO comprable (servicio) → sin Required Item
EXT = "_PO Ext"  # insumo externo COMPRABLE (external_input)
INT = "_PO Internal"  # coordinación interna NO comprable (is_purchase_item=0)
SUP = "_PO Supplier"
CUST = "_PO Cliente"


def _reset_item_pricing():
	"""Hermeticidad: borra Item Prices y limpia `last_purchase_rate` de los items de prueba. Formalizar una OC
	crea un Item Price (Standard Buying) y fija last_purchase_rate; sin esto, una prueba que formaliza contamina
	el precio que `get_item_details` devuelve en pruebas posteriores (precio = flujo de compras, no del endpoint)."""
	for code in (PROD, SVC, EXT, INT):
		for ip in frappe.get_all("Item Price", filters={"item_code": code}, pluck="name"):
			frappe.delete_doc("Item Price", ip, force=True, ignore_permissions=True)
		if frappe.db.exists("Item", code):
			frappe.db.set_value("Item", code, "last_purchase_rate", 0, update_modified=False)


def _item(code, is_purchase):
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
				"is_purchase_item": is_purchase,
			}
		).insert(ignore_permissions=True)


class TestProcurementFromSO(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls._docs = []
		cls.company = get_test_company()
		if not cls.company:
			raise unittest.SkipTest("No Company on test site.")
		cls._fy = ensure_current_fiscal_year()
		cls.uom = get_test_uom(UOM)
		cls.cc = get_test_cost_center(cls.company)
		cls.pl = get_test_price_list()
		cls.base = frappe.get_cached_value("Company", cls.company, "default_currency")
		cg = frappe.db.get_value("Customer Group", {"is_group": 0}, "name")
		terr = frappe.db.get_value("Territory", {}, "name")
		if not frappe.db.exists("Customer", CUST):
			frappe.get_doc(
				{"doctype": "Customer", "customer_name": CUST, "customer_group": cg, "territory": terr}
			).insert(ignore_permissions=True)
		if not frappe.db.exists("Supplier", SUP):
			sg = frappe.db.get_value("Supplier Group", {}, "name")
			frappe.get_doc({"doctype": "Supplier", "supplier_name": SUP, "supplier_group": sg}).insert(
				ignore_permissions=True
			)
		_item(PROD, 1)
		_item(SVC, 0)
		_item(EXT, 1)
		_item(INT, 0)
		_reset_item_pricing()  # baseline de precios limpio (los items persisten entre corridas)
		# Project de destino.
		proj = frappe.get_doc(
			{
				"doctype": "Project",
				"project_name": "_PO Proyecto " + frappe.generate_hash(length=5),
				"company": cls.company,
				"cost_center": cls.cc,  # trazabilidad: propuesta → Project → cost_center (lo hereda la OC nativa)
			}
		).insert(ignore_permissions=True)
		cls.project = proj.name
		cls._docs.append(("Project", proj.name))
		# Quotation con vendidos (producto comprable + servicio) y required_items (sold_mirror + 2 external_input,
		# uno interno). Se simula formalizada (docstatus=1) y ligada al Project.
		q = frappe.get_doc(
			{
				"doctype": "Quotation",
				"quotation_to": "Customer",
				"party_name": CUST,
				"proposal_group": "POQ-" + frappe.generate_hash(length=8),
				"company": cls.company,
				"currency": cls.base,
				"conversion_rate": 1.0,
				"selling_price_list": cls.pl,
				"plc_conversion_rate": 1.0,
				"transaction_date": frappe.utils.today(),
				"proposal_cost_center": cls.cc,
				"proposal_project": cls.project,
				"items": [
					{"item_code": PROD, "item_name": PROD, "qty": 1, "rate": 100, "uom": cls.uom},
					{"item_code": SVC, "item_name": SVC, "qty": 1, "rate": 500, "uom": cls.uom},
				],
				"required_items": [
					{"item": PROD, "qty": 1, "requirement_kind": "sold_mirror", "uom": cls.uom},
					{"item": EXT, "qty": 3, "requirement_kind": "external_input", "uom": cls.uom},
					{"item": INT, "qty": 1, "requirement_kind": "external_input", "uom": cls.uom},
				],
			}
		)
		q.insert(ignore_permissions=True, ignore_mandatory=True)
		frappe.db.set_value("Quotation", q.name, "docstatus", 1, update_modified=False)  # formalizada (sim)
		cls.quotation = q.name
		cls._docs.append(("Quotation", q.name))
		qdoc = frappe.get_doc("Quotation", q.name)
		cls.req = {r.item: r.name for r in qdoc.required_items}
		# Cadena de trazabilidad del espejo sold_mirror: Quotation Item vendido → `source_item_row` del required.
		cls.qprod_item = next(it.name for it in qdoc.items if it.item_code == PROD)
		frappe.db.set_value(
			"Proposal Required Item", cls.req[PROD], "source_item_row", cls.qprod_item, update_modified=False
		)
		# Sales Order FORMALIZADA (docstatus=1) ligada al Project: el renglón vendido lleva `quotation_item` =
		# Quotation Item de origen, para re-ligar el espejo sold_mirror (vínculo nativo OV→OC) y poder comprobar
		# que ERPNext actualiza `Sales Order Item.ordered_qty` al formalizar/cancelar la OC.
		so = frappe.get_doc(
			{
				"doctype": "Sales Order",
				"customer": CUST,
				"company": cls.company,
				"currency": cls.base,
				"conversion_rate": 1.0,
				"selling_price_list": cls.pl,
				"plc_conversion_rate": 1.0,
				"transaction_date": frappe.utils.today(),
				"delivery_date": frappe.utils.today(),
				"project": cls.project,
				"cost_center": cls.cc,
				"items": [
					{
						"item_code": PROD,
						"qty": 1,
						"rate": 100,
						"uom": cls.uom,
						"cost_center": cls.cc,
						"delivery_date": frappe.utils.today(),
						"quotation_item": cls.qprod_item,
					}
				],
			}
		)
		so.flags.ignore_permissions = True
		so.insert(ignore_permissions=True)
		so.submit()
		cls.so = so.name
		cls.so_prod_item = so.items[0].name
		cls._docs.append(("Sales Order", so.name))
		frappe.db.commit()  # nosemgrep -- fixtures de test

	@classmethod
	def tearDownClass(cls):
		for dt, name in reversed(cls._docs):
			if frappe.db.exists(dt, name):
				try:
					d = frappe.get_doc(dt, name)
					if d.docstatus == 1:
						frappe.db.set_value(dt, name, "docstatus", 0, update_modified=False)
					frappe.delete_doc(dt, name, force=True, ignore_permissions=True)
				except Exception:
					pass
		cleanup_fiscal_year(getattr(cls, "_fy", None))
		frappe.db.commit()  # nosemgrep -- limpieza de fixtures de test
		super().tearDownClass()

	def tearDown(self):
		# Limpia OC de prueba entre casos para aislar el control de pendientes.
		for po in frappe.get_all("Purchase Order", filters={"project": self.project}, pluck="name"):
			frappe.db.set_value("Purchase Order", po, "docstatus", 0, update_modified=False)
			frappe.delete_doc("Purchase Order", po, force=True, ignore_permissions=True)
		_reset_item_pricing()  # una prueba que formaliza OC no contamina el precio de las siguientes
		frappe.db.commit()  # nosemgrep -- aislamiento entre casos

	# --- helpers ----------------------------------------------------------------------------------------
	def _draft_po(self, pri_name, qty, docstatus=0):
		"""Crea una OC Borrador con un renglón ligado a `pri_name`; opcionalmente simula estado (0/2)."""
		po = frappe.get_doc(
			{
				"doctype": "Purchase Order",
				"supplier": SUP,
				"company": self.company,
				"currency": self.base,
				"project": self.project,
				"transaction_date": frappe.utils.today(),
				"schedule_date": frappe.utils.today(),
				"items": [
					{
						"item_code": EXT,
						"qty": qty,
						"rate": 0,
						"uom": self.uom,
						"schedule_date": frappe.utils.today(),
						"proposal_required_item": pri_name,
					}
				],
			}
		)
		po.insert(ignore_permissions=True, ignore_mandatory=True)
		self.__class__._docs.append(("Purchase Order", po.name))
		if docstatus:
			# Simula el estado del renglón (2=cancelada libera) sin la maquinaria de submit de Buying.
			for it in po.items:
				frappe.db.set_value(
					"Purchase Order Item", it.name, "docstatus", docstatus, update_modified=False
				)
		return po.name

	def _pending(self, item):
		lines = pur.get_procurement_lines(self.so)["lines"]
		for ln in lines:
			if ln["item"] == item:
				return ln["pending_qty"]
		return None

	def _insert_po(self, pri_name, qty):
		"""Genera y GUARDA (borrador) una OC real desde los requerimientos, para la trazabilidad OV↔OC."""
		import json

		po = pur.make_purchase_order_from_requirements(
			self.so, SUP, json.dumps([{"requirement": pri_name, "qty": qty}])
		)
		po.flags.ignore_permissions = True
		po.insert(ignore_permissions=True)
		self.__class__._docs.append(("Purchase Order", po.name))
		return po.name

	# --- pruebas ----------------------------------------------------------------------------------------
	def test_lines_only_purchasable(self):
		lines = pur.get_procurement_lines(self.so)["lines"]
		items = {ln["item"]: ln for ln in lines}
		self.assertIn(PROD, items, "producto vendido comprable (sold_mirror) debe aparecer")
		self.assertIn(EXT, items, "insumo externo comprable (external_input) debe aparecer")
		self.assertNotIn(SVC, items, "servicio vendido NO comprable NO debe aparecer")
		self.assertNotIn(INT, items, "coordinación interna (is_purchase_item=0) NO debe aparecer")
		self.assertEqual(items[PROD]["requirement_kind"], "sold_mirror")
		self.assertEqual(items[EXT]["requirement_kind"], "external_input")
		self.assertEqual(items[EXT]["required_qty"], 3)

	def test_make_po_builds_native_unsaved(self):
		rows = [{"requirement": self.req[PROD], "qty": 1}, {"requirement": self.req[EXT], "qty": 3}]
		import json

		po = pur.make_purchase_order_from_requirements(self.so, SUP, json.dumps(rows))
		self.assertEqual(po.doctype, "Purchase Order")
		self.assertTrue(po.is_new(), "la OC se devuelve SIN guardar (el comprador la formaliza)")
		self.assertEqual(po.supplier, SUP)
		self.assertEqual(po.project, self.project)
		by_item = {it.item_code: it for it in po.items}
		self.assertEqual(set(by_item), {PROD, EXT})
		self.assertEqual(by_item[EXT].qty, 3)
		self.assertEqual(by_item[EXT].uom, self.uom)
		self.assertEqual(by_item[EXT].proposal_required_item, self.req[EXT])
		self.assertEqual(by_item[PROD].proposal_required_item, self.req[PROD])
		self.assertFalse(flt_or_zero(by_item[EXT].get("rate")), "NO se impone precio")
		# Precarga NATIVA de los campos obligatorios de la OC (incidencia del guardado): item_name, stock_uom y
		# cost_center los rellena el propio `set_missing_values` de ERPNext, no se replican a mano.
		for it in po.items:
			self.assertTrue(it.item_name, "item_name precargado por el mecanismo nativo")
			self.assertEqual(it.stock_uom, UOM, "stock_uom precargado desde el artículo")
			# Trazabilidad: el cost_center llega desde Project.cost_center (= cost center de la propuesta/OV).
			self.assertEqual(
				it.cost_center, self.cc, "cost_center hereda del Project (trazabilidad OV/propuesta)"
			)
		# La traza por renglón (marcador [PRI:<fila>]) sobrevive a la precarga nativa.
		self.assertIn(f"[PRI:{self.req[EXT]}]", by_item[EXT].description or "")
		# Vínculo NATIVO OV↔OC: TODAS las partidas llevan `sales_order` (enlace a nivel documento a la OV de
		# origen) → habilita las Conexiones nativas en ambos sentidos. Solo el espejo `sold_mirror` lleva además
		# `sales_order_item` (renglón vendido real, resuelto por source_item_row → quotation_item).
		self.assertEqual(by_item[PROD].get("sales_order"), self.so, "sold_mirror ligado a su OV")
		self.assertEqual(
			by_item[PROD].get("sales_order_item"), self.so_prod_item, "sold_mirror ligado a su renglón de OV"
		)
		# El insumo externo lleva `sales_order` (trazabilidad/Conexiones) pero NO `sales_order_item`: sin
		# asociación falsa a un renglón vendido y sin afectar `ordered_qty`.
		self.assertEqual(
			by_item[EXT].get("sales_order"), self.so, "external_input ligado a la OV (documento)"
		)
		self.assertFalse(
			by_item[EXT].get("sales_order_item"), "external_input NO se liga a un renglón vendido"
		)

	def test_native_connections_both_directions(self):
		"""Trazabilidad por Conexiones NATIVAS (sin botones ni override): tras guardar una OC de producto vendido
		y otra de SOLO insumo externo, el dashboard de la OV lista AMBAS (por `Purchase Order Item.sales_order`) y
		el de cada OC lista su OV de origen."""
		from frappe.desk.notifications import get_open_count

		sold = self._insert_po(self.req[PROD], 1)
		ext = self._insert_po(self.req[EXT], 1)

		def _po_count_from_so():
			oc = get_open_count("Sales Order", self.so)
			found = oc["count"]["external_links_found"] + oc["count"]["internal_links_found"]
			return next((e["count"] for e in found if e.get("doctype") == "Purchase Order"), 0)

		def _so_linked_from_po(po):
			oc = get_open_count("Purchase Order", po)
			found = oc["count"]["external_links_found"] + oc["count"]["internal_links_found"]
			return next((e.get("count", 0) for e in found if e.get("doctype") == "Sales Order"), 0)

		# OV → OC: el dashboard nativo cuenta las DOS OC (vendida + solo externa) por Purchase Order Item.sales_order.
		self.assertEqual(_po_count_from_so(), 2, "la OV lista sus 2 OC en Conexiones nativas")
		# OC → OV: cada OC (incluida la de solo insumo externo) muestra su OV de origen.
		self.assertGreaterEqual(_so_linked_from_po(sold), 1, "la OC vendida muestra su OV")
		self.assertGreaterEqual(_so_linked_from_po(ext), 1, "la OC de solo insumo externo muestra su OV")

	def test_external_input_sales_order_does_not_affect_ordered_qty(self):
		"""El insumo externo lleva `sales_order` pero NO `sales_order_item`: al formalizar la OC NO altera el
		`ordered_qty` de ningún renglón de la OV (el status_updater nativo une por `sales_order_item`)."""
		import json

		before = flt_or_zero(frappe.db.get_value("Sales Order Item", self.so_prod_item, "ordered_qty"))
		po = pur.make_purchase_order_from_requirements(
			self.so, SUP, json.dumps([{"requirement": self.req[EXT], "qty": 1}])
		)
		self.assertEqual(po.items[0].get("sales_order"), self.so, "external_input ligado a la OV (documento)")
		self.assertFalse(po.items[0].get("sales_order_item"), "external_input sin sales_order_item")
		for it in po.items:
			it.rate = 100
		po.flags.ignore_permissions = True
		po.insert(ignore_permissions=True)
		po.submit()
		self.__class__._docs.append(("Purchase Order", po.name))
		after = flt_or_zero(frappe.db.get_value("Sales Order Item", self.so_prod_item, "ordered_qty"))
		self.assertEqual(after, before, "una OC de solo insumo externo NO toca ordered_qty de la OV")

	def test_ordered_qty_updates_on_submit_and_cancel(self):
		"""OBLIGATORIO: con el vínculo nativo OV→OC, ERPNext actualiza `Sales Order Item.ordered_qty` al
		FORMALIZAR la OC y la revierte al CANCELARLA (status_updater nativo, join por `sales_order_item`)."""
		import json

		self.assertEqual(
			flt_or_zero(frappe.db.get_value("Sales Order Item", self.so_prod_item, "ordered_qty")),
			0,
			"ordered_qty parte en 0",
		)
		po = pur.make_purchase_order_from_requirements(
			self.so, SUP, json.dumps([{"requirement": self.req[PROD], "qty": 1}])
		)
		for it in po.items:
			it.rate = 100  # el flujo de compras fija el precio; aquí lo ponemos para formalizar la OC
		po.flags.ignore_permissions = True
		po.insert(ignore_permissions=True)
		po.submit()
		self.__class__._docs.append(("Purchase Order", po.name))
		self.assertEqual(
			flt_or_zero(frappe.db.get_value("Sales Order Item", self.so_prod_item, "ordered_qty")),
			1,
			"al formalizar la OC, ERPNext suma la cantidad ordenada en la OV",
		)
		po.reload()
		po.flags.ignore_permissions = True
		po.cancel()
		self.assertEqual(
			flt_or_zero(frappe.db.get_value("Sales Order Item", self.so_prod_item, "ordered_qty")),
			0,
			"al cancelar la OC, ERPNext revierte la cantidad ordenada en la OV",
		)

	def test_make_po_excludes_non_purchasable(self):
		import json

		# Intentar comprar el INTERNO (is_purchase_item=0) → se descarta en servidor (no hay partidas).
		rows = [{"requirement": self.req[INT], "qty": 1}]
		with self.assertRaises(frappe.ValidationError):
			pur.make_purchase_order_from_requirements(self.so, SUP, json.dumps(rows))

	def test_draft_po_reserves_pending(self):
		self.assertEqual(self._pending(EXT), 3)
		self._draft_po(self.req[EXT], 1)  # Borrador reserva 1
		self.assertEqual(self._pending(EXT), 2, "parcial: pendiente = requerida - ordenada")

	def test_cancelled_po_releases_pending(self):
		self._draft_po(self.req[EXT], 1, docstatus=2)  # cancelada (renglón docstatus=2) libera
		self.assertEqual(self._pending(EXT), 3, "una OC cancelada no consume pendiente")

	def test_fully_ordered_excluded_and_server_blocks(self):
		import json

		self._draft_po(self.req[EXT], 3)  # cubre todo el requerido
		self.assertIsNone(self._pending(EXT), "sin pendiente → no aparece en la lista")
		# El servidor revalida: pedir más de lo pendiente no genera renglón.
		rows = [{"requirement": self.req[EXT], "qty": 5}]
		with self.assertRaises(frappe.ValidationError):
			pur.make_purchase_order_from_requirements(self.so, SUP, json.dumps(rows))

	def test_server_caps_to_pending(self):
		import json

		self._draft_po(self.req[EXT], 1)  # pendiente queda en 2
		rows = [{"requirement": self.req[EXT], "qty": 99}]  # pide de más
		po = pur.make_purchase_order_from_requirements(self.so, SUP, json.dumps(rows))
		self.assertEqual(po.items[0].qty, 2, "la qty se limita al pendiente real (no sobre-ordena)")


def flt_or_zero(v):
	from frappe.utils import flt

	return flt(v)

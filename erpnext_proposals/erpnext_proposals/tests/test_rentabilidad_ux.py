# Copyright (c) 2026, Consultoria en Negocios y Aplicaciones and contributors
# For license information, please see license.txt

"""UX del PDF "Rentabilidad Estimada": trazabilidad de la fuente del costo externo, distinción entre
costo $0 VÁLIDO (Buying Item Price = 0) y ``sin_costo`` (sin fuente), warnings por línea, y terminología
(Mano de obra interna). El motor económico NO cambia; se verifica solo la PRESENTACIÓN (render del PF).

Datos ficticios; sin conocimiento de apps consumidoras. Company base = MXN.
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

OLD = "2000-01-01"
BPL = "_RUX Buying PL"
TMPL = "_RUX Template"
ACT = "_RUX Activity"
IT_BUY = "_RUX Buy 300"  # vendido comprable, Item Price 300 → buying_item_price
IT_ZERO = "_RUX Buy 0"  # vendido comprable, Item Price 0 → buying_item_price, costo $0 VÁLIDO
IT_NONE = "_RUX No Cost"  # vendido comprable, SIN precio ni last/valuation → sin_costo
IT_SVC = "_RUX Servicio"  # vendido NO comprable → MO por Scope
IT_REQ = "_RUX Req 150"  # requerido comprable, Item Price 150


def _item(code, purchase):
	if not frappe.db.exists("Item", code):
		frappe.get_doc(
			{
				"doctype": "Item",
				"item_code": code,
				"item_name": code,
				"item_group": get_test_item_group(),
				"stock_uom": "Nos",
				"is_stock_item": 0,
				"is_sales_item": 1,
				"is_purchase_item": 1 if purchase else 0,
			}
		).insert(ignore_permissions=True)


def _price(item, rate):
	name = frappe.db.exists("Item Price", {"item_code": item, "price_list": BPL})
	if name:
		frappe.db.set_value("Item Price", name, {"price_list_rate": rate, "valid_from": OLD})
	else:
		frappe.get_doc(
			{
				"doctype": "Item Price",
				"item_code": item,
				"price_list": BPL,
				"price_list_rate": rate,
				"valid_from": OLD,
			}
		).insert(ignore_permissions=True)


class TestRentabilidadUX(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.company = get_test_company()  # MXN
		cls._fy = ensure_current_fiscal_year()
		cls.cc = get_test_cost_center(cls.company)
		cls.pl = get_test_price_list()
		cg = frappe.db.get_value("Customer Group", {"is_group": 0}, "name")
		terr = frappe.db.get_value("Territory", {"is_group": 0}, "name") or frappe.db.get_value(
			"Territory", {}, "name"
		)
		get_test_uom("Nos")  # garantiza la UOM HABILITADA (autocontenido; no depende del orden de la suite)
		if not frappe.db.exists("Customer", "_RUX Customer"):
			frappe.get_doc(
				{
					"doctype": "Customer",
					"customer_name": "_RUX Customer",
					"customer_type": "Company",
					"customer_group": cg,
					"territory": terr,
				}
			).insert(ignore_permissions=True)
		cls.customer = "_RUX Customer"
		if not frappe.db.exists("Activity Type", ACT):
			frappe.get_doc({"doctype": "Activity Type", "activity_type": ACT}).insert(ignore_permissions=True)
		frappe.db.set_value("Activity Type", ACT, "costing_rate", 100)
		if not frappe.db.exists("Proposal Template", TMPL):
			frappe.get_doc({"doctype": "Proposal Template", "template_name": TMPL}).insert(
				ignore_permissions=True
			)
		if not frappe.db.exists("Scope Item", "_RUX SC"):
			frappe.get_doc(
				{"doctype": "Scope Item", "code": "_RUX SC", "title": "Configuración interna", "enabled": 1}
			).insert(ignore_permissions=True)
		if not frappe.db.exists("Price List", BPL):
			frappe.get_doc(
				{
					"doctype": "Price List",
					"price_list_name": BPL,
					"buying": 1,
					"selling": 0,
					"currency": "MXN",
				}
			).insert(ignore_permissions=True)
		cls._prev_bpl = frappe.db.get_single_value("Buying Settings", "buying_price_list")
		frappe.db.set_single_value("Buying Settings", "buying_price_list", BPL)
		for c, purchase in [
			(IT_BUY, True),
			(IT_ZERO, True),
			(IT_NONE, True),
			(IT_SVC, False),
			(IT_REQ, True),
		]:
			_item(c, purchase)
		_price(IT_BUY, 300)
		_price(IT_ZERO, 0)
		_price(IT_REQ, 150)
		# IT_NONE: deliberadamente sin Item Price ni last_purchase/valuation → sin_costo.
		cls._quotations = []
		cls._settings_company = None
		frappe.db.commit()  # nosemgrep — fixtures de test

	@classmethod
	def tearDownClass(cls):
		for n in cls._quotations:
			if frappe.db.exists("Quotation", n):
				try:
					frappe.delete_doc("Quotation", n, force=True, ignore_permissions=True)
				except Exception:
					pass
		frappe.db.set_single_value("Buying Settings", "buying_price_list", cls._prev_bpl or "")
		if getattr(cls, "_settings_company", None):
			nm = frappe.db.get_value("Proposal Settings", {"company": cls._settings_company}, "name")
			if nm:
				frappe.delete_doc("Proposal Settings", nm, force=True, ignore_permissions=True)
		cleanup_fiscal_year(getattr(cls, "_fy", None))
		frappe.db.commit()  # nosemgrep — limpieza de test
		super().tearDownClass()

	def _make(self, sold, required=None, labor_for=None):
		doc = frappe.get_doc(
			{
				"doctype": "Quotation",
				"quotation_to": "Customer",
				"party_name": self.customer,
				"proposal_group": "RUX-" + frappe.generate_hash(length=8),
				"company": self.company,
				"currency": "MXN",
				"transaction_date": frappe.utils.today(),
				"workflow_state": "Borrador",
				"proposal_template": TMPL,
				"proposal_cost_center": self.cc,
				"selling_price_list": self.pl,
				"items": [
					{"item_code": c, "item_name": c, "qty": 1, "rate": 1000, "uom": "Nos"} for c in sold
				],
				"required_items": [{"item": it, "qty": 1, "uom": "Nos"} for it in (required or [])],
			}
		)
		doc.insert(ignore_permissions=True, ignore_mandatory=True)
		if labor_for:
			doc = frappe.get_doc("Quotation", doc.name)
			doc.append(
				"quotation_scope_items",
				{
					"scope_item": "_RUX SC",
					"code": "_RUX SC",
					"title": "Configuración interna",
					"item_code": labor_for,
					"activity_type": ACT,
					"designation": "",
					"include_in_proposal": 1,
					"estimated_hours": 10,
					"costing_rate": 100,
					"rate_source": "matrix",
					"planned_start_offset_days": "0",
					"planned_duration_days": 0,
				},
			)
			doc.save(ignore_permissions=True)
		self.__class__._quotations.append(doc.name)
		return doc

	def _html(self, doc):
		return frappe.get_print("Quotation", doc.name, print_format="Rentabilidad Estimada", no_letterhead=1)

	# 1) Buying Item Price normal → muestra costo + fuente "precio de compra"
	def test_buying_price_source_shown(self):
		html = self._html(self._make([IT_BUY]))
		self.assertIn("precio de compra", html)
		self.assertNotIn("sin costo (no encontrado)", html)
		self.assertNotIn("Líneas con costo externo no determinado", html)

	# 2) Buying Item Price = 0 → $0 válido con fuente; NO sin_costo, NO warning falso
	def test_zero_is_valid_not_sin_costo(self):
		html = self._html(self._make([IT_ZERO]))
		self.assertIn("precio de compra", html)
		self.assertNotIn("sin costo (no encontrado)", html)
		self.assertNotIn("Líneas con costo externo no determinado", html)

	# 3) Sin costo encontrado → etiqueta explícita + warning con la línea afectada
	def test_sin_costo_flagged(self):
		html = self._html(self._make([IT_NONE]))
		self.assertIn("sin costo (no encontrado)", html)
		self.assertIn("Líneas con costo externo no determinado", html)
		self.assertIn(IT_NONE, html)

	# 4) Mano de obra: terminología del Print Format (redenominada a "Mano de obra" en 84bb7de)
	def test_labor_label(self):
		html = self._html(self._make([IT_SVC], labor_for=IT_SVC))
		self.assertIn("Mano de obra", html)

	# 5) Required Item: fuente del costo mostrada, sin inventar clasificación de subcontratación
	def test_required_item_source_shown(self):
		html = self._html(self._make([IT_SVC], required=[IT_REQ], labor_for=IT_SVC))
		self.assertIn("Costos requeridos no asignados", html)
		self.assertIn("precio de compra", html)
		self.assertNotIn("Subcontratación", html)  # no se etiqueta automáticamente

	# 6) Caso mixto: MO + Required externo; el motor no cambia (margen = ingreso - (external+labor))
	def test_mixed_engine_unchanged(self):
		from erpnext_proposals.erpnext_proposals.utils.economic_calendar import get_economic_evaluation

		doc = self._make([IT_SVC], required=[IT_REQ], labor_for=IT_SVC)
		ev = get_economic_evaluation(doc.name)
		t = ev["totals"]
		self.assertAlmostEqual(t["total_cost"], t["external"] + t["labor"], places=2)
		self.assertAlmostEqual(t["margin"], t["revenue"] - t["total_cost"], places=2)
		self.assertGreater(t["labor"], 0)  # MO interna del Scope
		self.assertGreater(t["external"], 0)  # costo del Required Item

	# 7) Reconciliación Rentabilidad <-> Evaluación Económica (licenciamiento recurrente).
	#    La Rentabilidad consume el MOTOR como fuente común: el costo externo CONTRACTUAL (costo por periodo
	#    x ocurrencias del compromiso) reconcilia ingresos, costos y márgenes. Company/Quotation MXN → factor 1.
	def _settings_recurring_itbuy(self):
		"""Proposal Settings de la company con regla IT_BUY → recurring Month/1 y plazo base 12. El hook de
		materialización en Borrador resuelve así el comportamiento recurrente (como una propuesta real)."""
		name = frappe.db.get_value("Proposal Settings", {"company": self.company}, "name")
		s = frappe.get_doc("Proposal Settings", name) if name else frappe.new_doc("Proposal Settings")
		s.company = self.company
		s.set("economic_behavior_rules", [])
		s.append(
			"economic_behavior_rules",
			{
				"source_type": "Item",
				"source": IT_BUY,
				"economic_behavior": "recurring",
				"interval": "Month",
				"interval_count": 1,
			},
		)
		s.default_contract_term_months = 12
		s.default_economic_behavior = "one_time"
		s.flags.ignore_permissions = True
		s.save(ignore_permissions=True)
		self.__class__._settings_company = self.company

	def _make_recurring_license(self):
		"""Quotation (Borrador) con un Item recurrente comprable (licenciamiento): rate CONTRACTUAL y la economía
		recurrente MATERIALIZADA por el hook desde Proposal Settings; compromiso 12 meses. MO interna atribuida al
		mismo Item. Costo externo por periodo = Buying Item Price (300)."""
		self._settings_recurring_itbuy()
		doc = frappe.get_doc(
			{
				"doctype": "Quotation",
				"quotation_to": "Customer",
				"party_name": self.customer,
				"proposal_group": "RUXREC-" + frappe.generate_hash(length=8),
				"company": self.company,
				"currency": "MXN",
				"transaction_date": frappe.utils.today(),
				"workflow_state": "Borrador",
				"proposal_template": TMPL,
				"proposal_cost_center": self.cc,
				"selling_price_list": self.pl,
				"proposal_contract_term_months": 12,
				"items": [
					{
						"item_code": IT_BUY,
						"item_name": IT_BUY,
						"qty": 2,
						"rate": 6000,  # precio unitario CONTRACTUAL (500/periodo x 12)
						"uom": "Nos",
					}
				],
			}
		)
		doc.insert(ignore_permissions=True, ignore_mandatory=True)
		doc = frappe.get_doc("Quotation", doc.name)
		doc.append(
			"quotation_scope_items",
			{
				"scope_item": "_RUX SC",
				"code": "_RUX SC",
				"title": "Configuración interna",
				"item_code": IT_BUY,
				"activity_type": ACT,
				"designation": "",
				"include_in_proposal": 1,
				"estimated_hours": 10,
				"costing_rate": 100,
				"rate_source": "matrix",
				"planned_start_offset_days": "0",
				"planned_duration_days": 0,
			},
		)
		doc.save(ignore_permissions=True)
		self.__class__._quotations.append(doc.name)
		return doc

	def test_profitability_reconciles_with_engine_recurring(self):
		from erpnext_proposals.erpnext_proposals.report.profitability_estimate.profitability_estimate import (
			get_profitability_data,
		)
		from erpnext_proposals.erpnext_proposals.utils.economic_calendar import get_economic_evaluation

		doc = self._make_recurring_license()
		ev = get_economic_evaluation(doc.name)["totals"]
		p = get_profitability_data(doc.name)["totals"]

		# El costo externo es CONTRACTUAL: 300/periodo x 2 licencias x 12 ocurrencias = 7200 (antes: 600).
		self.assertAlmostEqual(p["item_cost"], 7200.0, places=2)
		# MO: 10 h x 100 = 1000 (misma lógica en reporte y motor).
		self.assertAlmostEqual(p["labor_cost"], 1000.0, places=2)
		# Reconciliación plena Rentabilidad <-> Evaluación Económica (MXN, factor de presentación 1).
		self.assertAlmostEqual(p["net_total"], ev["revenue"], places=2)
		self.assertAlmostEqual(p["labor_cost"], ev["labor"], places=2)
		self.assertAlmostEqual(p["item_cost"], ev["external"], places=2)
		self.assertAlmostEqual(p["total_cost"], ev["total_cost"], places=2)
		self.assertAlmostEqual(p["margin"], ev["margin"], places=2)

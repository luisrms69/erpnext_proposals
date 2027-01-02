# Copyright (c) 2026, Consultoria en Negocios y Aplicaciones and contributors
# For license information, please see license.txt

"""ADR-0039 en cotizaciones multimoneda (ADR-0024: motor en moneda BASE, presentación en moneda de la
cotización = base / conversion_rate). FX determinista 1 USD = 20 MXN (conversion_rate=20 + Currency Exchange
para el costo externo de compra). Costos laborales SIEMPRE en base (matriz MXN). Verifica que no haya doble
conversión ni mezcla de monedas; reconciliación APU/totales/ingreso/margen en la moneda de la cotización;
conservación en formalizados; y versionamiento en USD. Esperados calculados independientemente del motor.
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
from erpnext_proposals.erpnext_proposals.utils.economic_calendar import (
	get_economic_evaluation,
	get_economic_evaluation_presented,
)

TEMPLATE = "_MC Template"
SELLM = "_MC Sell"  # servicio vendido (sin compra, sin scope)
BUYU = "_MC Buy USD"  # producto comprable, precio de compra en USD
CUST = "_MC Customer"
USD_BPL = "_MC Buying USD"
FX = 18.0  # 1 USD = 18 MXN (Currency Exchange determinista existente en el sitio de pruebas)


def _ensure_gender():
	if not frappe.db.exists("Gender", "Other"):
		frappe.get_doc({"doctype": "Gender", "gender": "Other"}).insert(ignore_permissions=True)
	return "Other"


class TestMulticurrencyADR0039(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.company = get_test_company()
		cls.base = frappe.get_cached_value("Company", cls.company, "default_currency")  # MXN
		if cls.base != "MXN":
			raise unittest.SkipTest("La Company de pruebas debe ser MXN para este escenario.")
		cls._fy = ensure_current_fiscal_year()
		cls.uom = get_test_uom()
		cls.cc = get_test_cost_center(cls.company)
		cls.sell_pl = get_test_price_list()  # MXN selling
		cls.gender = frappe.db.get_value("Gender", {}, "name") or _ensure_gender()
		ig = get_test_item_group()
		cg = frappe.db.get_value("Customer Group", {"is_group": 0}, "name")
		terr = frappe.db.get_value("Territory", {}, "name")
		if not frappe.db.exists("Customer", CUST):
			frappe.get_doc(
				{"doctype": "Customer", "customer_name": CUST, "customer_group": cg, "territory": terr}
			).insert(ignore_permissions=True)

		# FX determinista USD->MXN = FX (compra y venta), fecha antigua para cubrir hoy.
		if not frappe.db.exists(
			"Currency Exchange", {"from_currency": "USD", "to_currency": "MXN", "date": "2000-01-01"}
		):
			frappe.get_doc(
				{
					"doctype": "Currency Exchange",
					"date": "2000-01-01",
					"from_currency": "USD",
					"to_currency": "MXN",
					"exchange_rate": FX,
					"for_buying": 1,
					"for_selling": 1,
				}
			).insert(ignore_permissions=True)
		# El motor resuelve el FX de compra USD→MXN por la fecha de transacción (HOY), tomando el Currency
		# Exchange más reciente ≤ esa fecha. El site fresco de CI puede tener OTRO registro USD→MXN (p. ej. 17)
		# más reciente que el de 2000-01-01, y ese ganaría (causa del fallo: external=850=50x17, esperado
		# 900=50x18). Se fija/actualiza un registro a HOY con FX para que sea el resuelto de forma determinista.
		# No se toca el código operativo ni el resolver (que usa correctamente el tipo de cambio vigente).
		_today = frappe.utils.today()
		_ce_today = frappe.db.get_value(
			"Currency Exchange", {"from_currency": "USD", "to_currency": "MXN", "date": _today}, "name"
		)
		if _ce_today:
			# Existía: recordar su rate previo para restaurarlo en tearDownClass (NO se elimina).
			cls._ce_today_name = _ce_today
			cls._ce_today_created = False
			cls._ce_today_prev_rate = frappe.db.get_value("Currency Exchange", _ce_today, "exchange_rate")
			frappe.db.set_value("Currency Exchange", _ce_today, "exchange_rate", FX)
		else:
			# No existía: se crea temporalmente y se marca para ELIMINARLO en tearDownClass.
			cls._ce_today_name = (
				frappe.get_doc(
					{
						"doctype": "Currency Exchange",
						"date": _today,
						"from_currency": "USD",
						"to_currency": "MXN",
						"exchange_rate": FX,
						"for_buying": 1,
						"for_selling": 1,
					}
				)
				.insert(ignore_permissions=True)
				.name
			)
			cls._ce_today_created = True
			cls._ce_today_prev_rate = None

		for code, purchase in ((SELLM, 0), (BUYU, 1)):
			if not frappe.db.exists("Item", code):
				frappe.get_doc(
					{
						"doctype": "Item",
						"item_code": code,
						"item_name": code,
						"item_group": ig,
						"stock_uom": cls.uom,
						"is_stock_item": 0,
						"is_sales_item": 1,
						"is_purchase_item": purchase,
						"proposal_economic_behavior": "one_time",
					}
				).insert(ignore_permissions=True)
		# Lista de compra en USD + precio de compra 50 USD para BUYU → costo externo base = 50*20 = 1000 MXN.
		if not frappe.db.exists("Price List", USD_BPL):
			frappe.get_doc(
				{
					"doctype": "Price List",
					"price_list_name": USD_BPL,
					"buying": 1,
					"selling": 0,
					"currency": "USD",
				}
			).insert(ignore_permissions=True)
		if not frappe.db.exists("Item Price", {"item_code": BUYU, "price_list": USD_BPL}):
			frappe.get_doc(
				{
					"doctype": "Item Price",
					"item_code": BUYU,
					"price_list": USD_BPL,
					"uom": cls.uom,
					"price_list_rate": 50,
				}
			).insert(ignore_permissions=True)
		cls._prev_bpl = frappe.db.get_single_value("Buying Settings", "buying_price_list")
		frappe.db.set_single_value("Buying Settings", "buying_price_list", USD_BPL)

		if not frappe.db.exists("Proposal Template", TEMPLATE):
			frappe.get_doc(
				{"doctype": "Proposal Template", "template_name": TEMPLATE, "description": "t"}
			).insert(ignore_permissions=True)

		h = frappe.generate_hash(length=5)
		cls.GA = f"_MC A {h}"  # 500 MXN
		cls.GB = f"_MC B {h}"  # 300 MXN (PMO interno)
		cls._grades = [cls.GA, cls.GB]
		cls._emps = []
		for g in cls._grades:
			frappe.get_doc({"doctype": "Employee Grade", "__newname": g}).insert(ignore_permissions=True)
		cls._mk_emp(cls.GA, 500)
		cls._mk_emp(cls.GB, 300)
		cls._quotations = []
		frappe.db.commit()  # nosemgrep — fixtures de test

	@classmethod
	def _mk_emp(cls, grade, ctc):
		e = frappe.get_doc(
			{
				"doctype": "Employee",
				"first_name": "_MCLAB " + frappe.generate_hash(length=6),
				"company": cls.company,
				"status": "Active",
				"gender": cls.gender,
				"date_of_birth": "1990-01-01",
				"date_of_joining": "2020-01-01",
				"grade": grade,
				"ctc": ctc,
			}
		).insert(ignore_permissions=True)
		cls._emps.append(e.name)

	@classmethod
	def tearDownClass(cls):
		for q in cls._quotations:
			if frappe.db.exists("Quotation", q):
				d = frappe.get_doc("Quotation", q)
				if d.docstatus == 1:
					try:
						d.cancel()
					except Exception:
						pass
				frappe.delete_doc("Quotation", q, force=True, ignore_permissions=True)
		if getattr(cls, "_prev_bpl", None) is not None:
			frappe.db.set_single_value("Buying Settings", "buying_price_list", cls._prev_bpl)
		for e in cls._emps:
			frappe.db.delete("Activity Cost", {"employee": e})
			if frappe.db.exists("Employee", e):
				frappe.delete_doc("Employee", e, force=True, ignore_permissions=True)
		for g in cls._grades:
			frappe.db.delete("Proposal Cost Matrix", {"grade": g})
			if frappe.db.exists("Employee Grade", g):
				try:
					frappe.delete_doc("Employee Grade", g, force=True, ignore_permissions=True)
				except Exception:
					pass
		# Restaura el Currency Exchange temporal (a HOY): si lo creó este test, lo ELIMINA; si ya existía,
		# restaura su exchange_rate previo. Deja el site como estaba antes de las pruebas.
		_ce = getattr(cls, "_ce_today_name", None)
		if _ce and frappe.db.exists("Currency Exchange", _ce):
			if getattr(cls, "_ce_today_created", False):
				frappe.delete_doc("Currency Exchange", _ce, force=True, ignore_permissions=True)
			elif getattr(cls, "_ce_today_prev_rate", None) is not None:
				frappe.db.set_value("Currency Exchange", _ce, "exchange_rate", cls._ce_today_prev_rate)
		cleanup_fiscal_year(getattr(cls, "_fy", None))
		frappe.db.commit()  # nosemgrep — limpieza de fixtures de test
		super().tearDownClass()

	# ── helper ──
	def _q(self, currency, conv, items, scope):
		doc = frappe.get_doc(
			{
				"doctype": "Quotation",
				"quotation_to": "Customer",
				"party_name": CUST,
				"proposal_group": "MC-" + frappe.generate_hash(length=6),
				"company": self.company,
				"currency": currency,
				"conversion_rate": conv,
				"selling_price_list": self.sell_pl,
				"plc_conversion_rate": conv,
				"price_list_currency": currency,
				"transaction_date": frappe.utils.today(),
				"proposal_cost_center": self.cc,
				"proposal_template": TEMPLATE,
				"proposal_title": "MC " + frappe.generate_hash(length=4),
				"items": [
					{"item_code": c, "item_name": c, "qty": q, "rate": r, "uom": self.uom}
					for (c, q, r) in items
				],
				"quotation_scope_items": [
					{
						"item_code": items[0][0],
						"title": "a",
						"grade": g,
						"estimated_hours": h,
						"include_in_proposal": 0 if internal else 1,
						"is_internal_cost_task": 1 if internal else 0,
					}
					for (g, h, internal) in scope
				],
			}
		)
		doc.insert(ignore_permissions=True, ignore_mandatory=True)
		self.__class__._quotations.append(doc.name)
		return doc

	def _T(self, ev):
		return ev["totals"]

	# ── 1: MXN / labor MXN → base == presentado ──
	def test_1_mxn_labor_mxn(self):
		d = self._q("MXN", 1.0, [(SELLM, 1, 5000)], [(self.GA, 4, 0)])
		b = self._T(get_economic_evaluation(d.name))
		p = self._T(get_economic_evaluation_presented(d.name))
		self.assertEqual(flt(b["labor"]), 2000.0)
		self.assertEqual(flt(b["revenue"]), 5000.0)
		self.assertEqual(flt(b["total_cost"]), 2000.0)
		self.assertEqual(flt(b["margin"]), 3000.0)
		self.assertEqual(flt(p["labor"]), 2000.0, "factor 1 en MXN")
		self.assertEqual(flt(p["margin"]), 3000.0)

	# ── 2: USD / labor MXN → presentado = base/18, sin doble conversión ──
	def test_2_usd_labor_mxn(self):
		d = self._q("USD", FX, [(SELLM, 1, 500)], [(self.GA, 4, 0)])
		b = self._T(get_economic_evaluation(d.name))
		p = self._T(get_economic_evaluation_presented(d.name))
		self.assertEqual(flt(b["labor"]), 2000.0, "labor en base MXN")
		self.assertEqual(flt(b["revenue"]), 9000.0, "500 USD * 18")
		self.assertEqual(flt(b["margin"]), 7000.0)
		self.assertAlmostEqual(flt(p["labor"]), 2000.0 / FX, places=2)  # 111.11; NO doble conversión
		self.assertEqual(flt(p["revenue"]), 500.0)
		self.assertAlmostEqual(flt(p["margin"]), 7000.0 / FX, places=2)  # 388.89

	# ── 3: MXN / compra USD / labor MXN → externo normalizado a base ──
	def test_3_mxn_purchase_usd(self):
		d = self._q("MXN", 1.0, [(SELLM, 1, 5000), (BUYU, 1, 2000)], [(self.GA, 4, 0)])
		b = self._T(get_economic_evaluation(d.name))
		self.assertEqual(flt(b["labor"]), 2000.0)
		self.assertEqual(flt(b["external"]), 900.0, "50 USD * 18 = 900 MXN")
		self.assertEqual(flt(b["revenue"]), 7000.0)
		self.assertEqual(flt(b["total_cost"]), 2900.0)
		self.assertEqual(flt(b["margin"]), 4100.0)

	# ── 4: USD / compra USD + labor MXN → sin doble conversión en externo ──
	def test_4_usd_purchase_usd_labor_mxn(self):
		d = self._q("USD", FX, [(SELLM, 1, 500), (BUYU, 1, 100)], [(self.GA, 4, 0)])
		b = self._T(get_economic_evaluation(d.name))
		p = self._T(get_economic_evaluation_presented(d.name))
		self.assertEqual(flt(b["labor"]), 2000.0)
		self.assertEqual(flt(b["external"]), 900.0)
		self.assertEqual(flt(b["revenue"]), 10800.0, "(500+100)*18")
		self.assertEqual(flt(b["total_cost"]), 2900.0)
		self.assertEqual(flt(b["margin"]), 7900.0)
		self.assertAlmostEqual(flt(p["external"]), 50.0, places=2)  # 900/18 = 50 USD (round-trip)
		self.assertAlmostEqual(flt(p["labor"]), 2000.0 / FX, places=2)  # 111.11
		self.assertEqual(flt(p["revenue"]), 600.0)
		self.assertAlmostEqual(flt(p["margin"]), 7900.0 / FX, places=2)  # 438.89

	# ── 5: USD / PMO interno → costo interno convertido e incluido ──
	def test_5_usd_pmo_internal(self):
		d = self._q("USD", FX, [(SELLM, 1, 500)], [(self.GA, 4, 0), (self.GB, 3, 1)])
		b = self._T(get_economic_evaluation(d.name))
		p = self._T(get_economic_evaluation_presented(d.name))
		self.assertEqual(flt(b["labor"]), 2900.0, "GA 2000 + PMO GB 900")
		self.assertAlmostEqual(flt(p["labor"]), 2900.0 / FX, places=2)  # 161.11
		self.assertEqual(flt(b["total_cost"]), 2900.0)
		self.assertAlmostEqual(flt(p["margin"]), 500.0 - 2900.0 / FX, places=2)

	# ── 6: reconciliación en moneda de cotización (USD), sin mezcla ──
	def test_6_reconcile_presented_usd(self):
		d = self._q("USD", FX, [(SELLM, 1, 500), (BUYU, 1, 100)], [(self.GA, 4, 0)])
		p = get_economic_evaluation_presented(d.name)
		t = p["totals"]
		self.assertAlmostEqual(flt(t["margin"]), flt(t["revenue"]) - flt(t["total_cost"]), places=2)
		self.assertAlmostEqual(flt(t["total_cost"]), flt(t["labor"]) + flt(t["external"]), places=2)
		# suma de costos integrados de líneas + pool no asignado == total_cost (APU), en USD
		lines = []
		for g in p.get("groups", {}).values():
			lines += g.get("lines", [])
		integ = sum(flt(ln.get("integrated_cost")) for ln in lines)
		self.assertAlmostEqual(integ, flt(t["total_cost"]), places=2)

	# ── 7: formalizado conserva costos/conversión ──
	def test_7_formalized_preserved(self):
		d = self._q("USD", FX, [(SELLM, 1, 500)], [(self.GA, 4, 0)])
		d.flags.ignore_permissions = True
		d.flags.ignore_mandatory = True
		d.submit()
		b = self._T(get_economic_evaluation(d.name))
		p = self._T(get_economic_evaluation_presented(d.name))
		self.assertEqual(flt(b["labor"]), 2000.0, "congelado en base")
		self.assertAlmostEqual(flt(p["labor"]), 2000.0 / FX, places=2, msg="presentación estable")
		self.assertAlmostEqual(flt(p["margin"]), 7000.0 / FX, places=2)

	# ── 8: versionamiento en USD conserva moneda/conversión/categoría ──
	def test_8_versioning_usd(self):
		from erpnext_proposals.erpnext_proposals.utils.proposal_versioning import create_new_proposal_version

		d = self._q("USD", FX, [(SELLM, 1, 500)], [(self.GA, 4, 0)])
		d.flags.ignore_permissions = True
		d.flags.ignore_mandatory = True
		d.submit()
		# precondición de versión: Rechazada (se construye el estado; create_new_proposal_version es el mecanismo real)
		frappe.db.set_value(
			"Quotation", d.name, {"workflow_state": "Rechazada", "proposal_revision_reason": "test"}
		)
		new_name = create_new_proposal_version(d.name, reason="test")
		self.__class__._quotations.append(new_name)
		nv = frappe.get_doc("Quotation", new_name)
		self.assertEqual(nv.currency, "USD")
		self.assertEqual(flt(nv.conversion_rate), FX)
		grades = {r.grade for r in nv.quotation_scope_items}
		self.assertIn(self.GA, grades, "categoría conservada en la versión USD")


if __name__ == "__main__":
	unittest.main()

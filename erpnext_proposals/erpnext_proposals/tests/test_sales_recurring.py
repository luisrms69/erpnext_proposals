"""Recurrencia de VENTAS por Auto Repeat NATIVO (ADR-0040, Alternativa B).

Verifica las tres extensiones mínimas de Proposals sobre el Auto Repeat nativo: preparación de la factura
inicial (una por frecuencia, idempotente, importe/moneda del documento), conservación de `sales_order`/
`so_detail` vía el hook `on_recurring`, y absorción del remanente de redondeo en el último periodo
(reconciliación exacta, incl. multimoneda USD). Datos ficticios ``_SR …``.
"""

import unittest

import frappe
from frappe.utils import add_days, add_months, flt, getdate, nowdate

from erpnext_proposals.erpnext_proposals.tests.company import (
	get_test_company,
	get_test_cost_center,
	get_test_price_list,
	get_test_uom,
)
from erpnext_proposals.erpnext_proposals.tests.fiscal_year import (
	cleanup_fiscal_year,
	ensure_fiscal_years_around,
)

SOLD = "_SR Recurrente"
ONCE = "_SR Unico"
CUST = "_SR Cliente"
TEMPLATE = "_SR Template"


class TestSalesRecurring(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls._docs = []
		cls.company = get_test_company()
		if not cls.company:
			raise unittest.SkipTest("No Company on test site.")
		cls._fy = ensure_fiscal_years_around(years_after=1)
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
		for code in (SOLD, ONCE):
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
					}
				).insert(ignore_permissions=True)
		if not frappe.db.exists("Proposal Template", TEMPLATE):
			frappe.get_doc(
				{"doctype": "Proposal Template", "template_name": TEMPLATE, "description": "t"}
			).insert(ignore_permissions=True)
		frappe.db.commit()  # nosemgrep — fixtures de test

	@classmethod
	def tearDownClass(cls):
		for dt, name in reversed(cls._docs):
			try:
				if not frappe.db.exists(dt, name):
					continue
				if frappe.db.get_value(dt, name, "docstatus") == 1:
					frappe.get_doc(dt, name).cancel()
				frappe.delete_doc(dt, name, force=True, ignore_permissions=True)
			except Exception:
				pass  # best-effort, acotado a los docs de la prueba
		cleanup_fiscal_year(getattr(cls, "_fy", None))
		frappe.db.commit()  # nosemgrep — limpieza de fixtures de test
		super().tearDownClass()

	def _recurring_so(
		self,
		*,
		item=SOLD,
		recurring=True,
		months_ago=3,
		commitment=3,
		project=None,
		taxes_template=None,
		interval="Month",
		count=1,
		currency=None,
		conversion_rate=1.0,
		rate=500,
	):
		"""OV formalizada desde una propuesta ganada, con `item` y (si `recurring`) condiciones recurrentes
		AUTORIZADAS en el Quotation Item. `transaction_date` = hace `months_ago` meses (periodos vencidos).
		`project` (opcional) se fija en el encabezado de la OV (como el handoff al ganar). `taxes_template`
		(opcional) fija la plantilla fiscal y sus filas de impuestos en la propuesta → OV → SI (nativo)."""
		from erpnext.selling.doctype.quotation.quotation import make_sales_order

		q = frappe.get_doc(
			{
				"doctype": "Quotation",
				"quotation_to": "Customer",
				"party_name": CUST,
				"proposal_group": "SR-" + frappe.generate_hash(length=6),
				"company": self.company,
				"currency": currency or self.base,
				"conversion_rate": conversion_rate,
				"selling_price_list": self.price_list,
				"plc_conversion_rate": conversion_rate,
				"transaction_date": nowdate(),
				"proposal_template": TEMPLATE,
				"proposal_cost_center": self.cc,
				"proposal_contract_term_months": commitment,
				"proposal_title": "SR " + frappe.generate_hash(length=4),
				"items": [{"item_code": item, "item_name": item, "qty": 1, "rate": rate, "uom": self.uom}],
			}
		)
		if taxes_template:
			from erpnext.controllers.accounts_controller import get_taxes_and_charges

			q.taxes_and_charges = taxes_template
			for row in get_taxes_and_charges("Sales Taxes and Charges Template", taxes_template):
				q.append("taxes", row)
		q.insert(ignore_permissions=True, ignore_mandatory=True)
		self.__class__._docs.append(("Quotation", q.name))
		q.reload()
		q.flags.ignore_mandatory = True
		q.flags.ignore_links = True
		q.submit()
		frappe.db.set_value("Quotation", q.name, "workflow_state", "Ganada", update_modified=False)
		# Condiciones recurrentes AUTORIZADAS (frozen) por renglón vendido — post-submit (como en Compras).
		if recurring:
			frappe.db.set_value(
				"Quotation Item",
				q.items[0].name,
				{
					"proposal_economic_behavior": "recurring",
					"proposal_billing_interval": interval,
					"proposal_billing_interval_count": count,
					"proposal_commitment_months": commitment,
				},
				update_modified=False,
			)
		frappe.db.commit()  # nosemgrep — fixtures de test
		so = make_sales_order(q.name)
		so.transaction_date = getdate(add_months(nowdate(), -months_ago))
		so.delivery_date = getdate(add_days(nowdate(), 30))
		for it in so.items:
			it.delivery_date = so.delivery_date
		if project:
			so.project = project  # dimensión contable de la OV (como el handoff al ganar)
		so.flags.ignore_permissions = True
		so.insert(ignore_permissions=True, ignore_mandatory=True)
		self.__class__._docs.insert(0, ("Sales Order", so.name))
		so.submit()
		return q, so

	def _two_cadence_so(self):
		"""OV ganada con DOS renglones recurrentes de cadencias distintas (SOLD Mensual + ONCE Trimestral)."""
		from erpnext.selling.doctype.quotation.quotation import make_sales_order

		q = frappe.get_doc(
			{
				"doctype": "Quotation",
				"quotation_to": "Customer",
				"party_name": CUST,
				"proposal_group": "SR-" + frappe.generate_hash(length=6),
				"company": self.company,
				"currency": self.base,
				"conversion_rate": 1.0,
				"selling_price_list": self.price_list,
				"plc_conversion_rate": 1.0,
				"transaction_date": nowdate(),
				"proposal_template": TEMPLATE,
				"proposal_cost_center": self.cc,
				"proposal_contract_term_months": 12,
				"proposal_title": "SR " + frappe.generate_hash(length=4),
				"items": [
					{"item_code": SOLD, "item_name": SOLD, "qty": 1, "rate": 600, "uom": self.uom},
					{"item_code": ONCE, "item_name": ONCE, "qty": 1, "rate": 600, "uom": self.uom},
				],
			}
		)
		q.insert(ignore_permissions=True, ignore_mandatory=True)
		self.__class__._docs.append(("Quotation", q.name))
		q.reload()
		q.flags.ignore_mandatory = True
		q.flags.ignore_links = True
		q.submit()
		frappe.db.set_value("Quotation", q.name, "workflow_state", "Ganada", update_modified=False)
		frappe.db.set_value(
			"Quotation Item",
			q.items[0].name,
			{
				"proposal_economic_behavior": "recurring",
				"proposal_billing_interval": "Month",
				"proposal_billing_interval_count": 1,
				"proposal_commitment_months": 12,
			},
			update_modified=False,
		)
		frappe.db.set_value(
			"Quotation Item",
			q.items[1].name,
			{
				"proposal_economic_behavior": "recurring",
				"proposal_billing_interval": "Month",
				"proposal_billing_interval_count": 3,
				"proposal_commitment_months": 12,
			},
			update_modified=False,
		)
		frappe.db.commit()  # nosemgrep — fixtures de test
		so = make_sales_order(q.name)
		so.transaction_date = getdate(add_months(nowdate(), -1))
		so.delivery_date = getdate(add_days(nowdate(), 30))
		for it in so.items:
			it.delivery_date = so.delivery_date
		so.flags.ignore_permissions = True
		so.insert(ignore_permissions=True, ignore_mandatory=True)
		self.__class__._docs.insert(0, ("Sales Order", so.name))
		so.submit()
		return q, so

	def _safe_delete(self, dt, name):
		try:
			if frappe.db.exists(dt, name):
				if frappe.db.get_value(dt, name, "docstatus") == 1:
					frappe.get_doc(dt, name).cancel()
				frappe.delete_doc(dt, name, force=True, ignore_permissions=True)
				frappe.db.commit()  # nosemgrep — limpieza de fixtures de test
		except Exception:
			pass

	def _base_contractual_si(self, so, amount):
		"""Factura base CONTRACTUAL (periodo 0) por el mapeo nativo OV→SI, formalizada — referencia del Auto
		Repeat nativo."""
		from erpnext_proposals.erpnext_proposals.utils.sales_recurring import _build_invoice

		posting = getdate(add_months(nowdate(), -2))
		si = _build_invoice(so, [(so.items[0], amount)], posting)
		si.insert(ignore_permissions=True)
		self.addCleanup(self._safe_delete, "Sales Invoice", si.name)
		si.submit()
		return si

	def _auto_repeat_on(self, si, frequency="Monthly"):
		"""Auto Repeat NATIVO sobre una Sales Invoice (borrador al crear; lo revisa Contabilidad). `end_date` en
		el FUTURO para que quede ACTIVE (si venciera, el nativo lo marca Completed y DESLIGA `auto_repeat` del
		documento base)."""
		ar = frappe.get_doc(
			{
				"doctype": "Auto Repeat",
				"reference_doctype": "Sales Invoice",
				"reference_document": si.name,
				"frequency": frequency,
				"start_date": si.posting_date,
				"end_date": getdate(add_months(nowdate(), 24)),
				"submit_on_creation": 0,
			}
		).insert(ignore_permissions=True)
		self.addCleanup(self._safe_delete, "Auto Repeat", ar.name)
		ar.submit()
		return ar

	def _next_doc(self, ar):
		"""Un periodo más del Auto Repeat NATIVO, avanzando `next_schedule_date` como el scheduler (bucle de
		`create_repeated_entries`), sin tocar fechas del servidor."""
		new = ar.make_new_document()  # NATIVO → dispara on_recurring (hook)
		self.addCleanup(self._safe_delete, "Sales Invoice", new.name)
		sd = ar.get_next_schedule_date(schedule_date=getdate(ar.next_schedule_date))
		ar.db_set("next_schedule_date", sd)
		ar.reload()
		return new

	def test_auto_repeat_nativo_conserva_enlaces_y_per_billed(self):
		"""ADR-0040 Alternativa B: el Auto Repeat NATIVO regenera la SI y el hook `on_recurring` repone
		`sales_order`/`so_detail` (ERPNext los vacía por `no_copy=1`), conservando proyecto e impuestos. Al
		formalizar, `per_billed` de la OV avanza y las 2 facturas reconcilian el total contractual."""
		template = frappe.db.get_value("Sales Taxes and Charges Template", {"company": self.company}, "name")
		_q, so = self._recurring_so(months_ago=2, commitment=2, taxes_template=template)
		so_item = so.items[0]
		total = flt(so_item.amount)  # valor contractual de la línea
		per = flt(total / 2, 2)  # 2 periodos divisibles → reconciliación exacta
		base = self._base_contractual_si(so, per)
		ar = self._auto_repeat_on(base)
		new = ar.make_new_document()  # NATIVO → dispara on_recurring (hook de Proposals)
		self.addCleanup(self._safe_delete, "Sales Invoice", new.name)
		nit = new.items[0]
		# 1-2. Conservación de enlaces, proyecto, impuestos, dimensiones
		self.assertEqual(nit.so_detail, so_item.name, "so_detail repuesto por el hook on_recurring")
		self.assertEqual(nit.sales_order, so.name, "sales_order repuesto por el hook")
		self.assertEqual(nit.get("project"), so.get("project") or base.get("project"), "project conservado")
		if template:
			self.assertTrue(new.taxes, "impuestos conservados en la copia nativa")
		# 3. per_billed avanza al formalizar cada factura
		base.reload()
		so.reload()
		pb_tras_base = flt(so.per_billed)
		new.submit()
		so.reload()
		self.assertGreater(
			flt(so.per_billed), pb_tras_base, "per_billed avanza al formalizar la SI recurrente"
		)
		self.assertEqual(flt(so.per_billed), 100.0, "base + copia (2 periodos) llevan per_billed a 100%")
		# 4. Reconciliación exacta del total contractual (caso divisible)
		self.assertAlmostEqual(
			flt(base.net_total) + flt(new.net_total),
			total,
			places=2,
			msg="base + copia reconcilian el total contractual",
		)

	def test_auto_repeat_remanente_reconcilia_y_per_billed_100(self):
		"""Puntos 3 y 4: ciclo completo por Auto Repeat NATIVO; el último periodo absorbe el remanente de
		redondeo → las SI reconcilian EXACTAMENTE el subtotal contractual (caso NO divisible 500/3) y
		`per_billed` de la OV llega a 100%."""
		from erpnext_proposals.erpnext_proposals.utils.sales_recurring import (
			_doc_term_for_so,
			_engine_sold_line,
			_period_amounts,
			_period_dates,
			_recurring_conditions,
		)

		_q, so = self._recurring_so(months_ago=2, commitment=3)  # total 500 en 3 periodos (no divisible)
		so_item = so.items[0]
		total = flt(so_item.amount)
		cond = _recurring_conditions(so_item.quotation_item)
		dates = _period_dates(cond, getdate(so.transaction_date), _doc_term_for_so(so))
		amounts = _period_amounts(
			flt(_engine_sold_line(so_item.quotation_item, {}).get("revenue")), len(dates)
		)
		base = self._base_contractual_si(so, amounts[0])  # periodo 0
		ar = self._auto_repeat_on(base)
		sis = [base]
		for _ in range(len(dates) - 1):  # periodos 1..N-1 por Auto Repeat nativo
			new = self._next_doc(ar)
			new.submit()
			sis.append(new)
		so.reload()
		self.assertEqual(flt(so.per_billed), 100.0, "el ciclo completo lleva per_billed a 100%")
		self.assertAlmostEqual(
			sum(flt(si.net_total) for si in sis),
			total,
			places=2,
			msg="reconciliación EXACTA del subtotal contractual (último periodo absorbe el remanente)",
		)
		self.assertNotAlmostEqual(
			flt(sis[0].net_total),
			flt(sis[-1].net_total),
			places=2,
			msg="el último periodo difiere (remanente)",
		)

	def test_auto_repeat_periodicidad_trimestral_conserva_enlaces(self):
		"""Punto 1: distintas periodicidades — con cadencia trimestral el Auto Repeat nativo + hook conservan los
		enlaces igual (el gate es 'recurrente', no la frecuencia)."""
		_q, so = self._recurring_so(months_ago=3, commitment=12, interval="Month", count=3)
		per = flt(flt(so.items[0].amount) / 4, 2)  # 12 meses / cada 3 = 4 periodos
		base = self._base_contractual_si(so, per)
		ar = self._auto_repeat_on(base, frequency="Quarterly")
		new = self._next_doc(ar)  # borrador; el hook corre en make_new_document
		self.assertEqual(
			new.items[0].so_detail, so.items[0].name, "so_detail conservado (cadencia trimestral)"
		)
		self.assertEqual(new.items[0].sales_order, so.name, "sales_order conservado")

	def test_prepare_initial_recurring_invoices(self):
		"""Punto 1: Proposals prepara la factura inicial (periodo 0) con el importe del motor y por el mapeo
		nativo OV→SI (impuestos/dimensiones), SIN guardar. Una sola cadencia → una inicial."""
		from erpnext_proposals.erpnext_proposals.utils.sales_recurring import (
			_doc_term_for_so,
			_engine_sold_line,
			_period_amounts,
			_period_dates,
			_recurring_conditions,
			prepare_initial_recurring_invoices,
		)

		template = frappe.db.get_value("Sales Taxes and Charges Template", {"company": self.company}, "name")
		_q, so = self._recurring_so(months_ago=0, commitment=3, taxes_template=template)
		docs = prepare_initial_recurring_invoices(so.name)
		self.assertEqual(len(docs), 1, "una sola cadencia → una factura inicial")
		si = docs[0]
		self.assertTrue(si.is_new(), "la factura inicial se devuelve SIN guardar")
		it = si.items[0]
		self.assertEqual(it.so_detail, so.items[0].name, "ligada a la OV (so_detail)")
		self.assertEqual(si.get("project"), so.get("project"), "dimensión contable del mapeo nativo")
		cond = _recurring_conditions(so.items[0].quotation_item)
		dates = _period_dates(cond, getdate(so.transaction_date), _doc_term_for_so(so))
		amounts = _period_amounts(
			flt(_engine_sold_line(so.items[0].quotation_item, {}).get("revenue")), len(dates)
		)
		self.assertAlmostEqual(
			flt(it.rate) * flt(it.qty), flt(amounts[0]), places=2, msg="importe = periodo 0 del motor"
		)
		if template:
			self.assertEqual(si.get("taxes_and_charges"), template, "plantilla fiscal heredada del nativo")

	def test_prepare_initial_idempotente(self):
		"""Punto 1 (idempotencia): preparada y formalizada la inicial de una cadencia, re-preparar NO la duplica
		(devuelve lista vacía para esa cadencia)."""
		from erpnext_proposals.erpnext_proposals.utils.sales_recurring import (
			prepare_initial_recurring_invoices,
		)

		_q, so = self._recurring_so(months_ago=0, commitment=3)
		docs = prepare_initial_recurring_invoices(so.name)
		self.assertEqual(len(docs), 1)
		si = docs[0]
		si.insert(ignore_permissions=True)
		self.addCleanup(self._safe_delete, "Sales Invoice", si.name)
		si.submit()
		again = prepare_initial_recurring_invoices(so.name)
		self.assertEqual(again, [], "no re-prepara una cadencia cuya inicial ya existe (idempotente)")

	def test_prepare_initial_una_por_frecuencia(self):
		"""Punto 1 (distintas periodicidades en una misma OV): una factura inicial POR CADA frecuencia, sin
		agrupación manual de artículos."""
		from erpnext_proposals.erpnext_proposals.utils.sales_recurring import (
			prepare_initial_recurring_invoices,
		)

		_q, so = self._two_cadence_so()
		docs = prepare_initial_recurring_invoices(so.name)
		self.assertEqual(len(docs), 2, "dos cadencias (Mensual y Trimestral) → dos facturas iniciales")
		# cada inicial agrupa SOLO los renglones de su cadencia
		for si in docs:
			self.assertTrue(all(it.get("so_detail") for it in si.items), "renglones ligados a la OV")
		item_sets = {tuple(sorted(it.item_code for it in d.items)) for d in docs}
		self.assertEqual(len(item_sets), 2, "cada factura inicial corresponde a una cadencia distinta")

	def _ensure_fx(self, frm, to, rate):
		if not frappe.db.exists(
			"Currency Exchange", {"from_currency": frm, "to_currency": to, "date": nowdate()}
		):
			doc = frappe.get_doc(
				{
					"doctype": "Currency Exchange",
					"date": nowdate(),
					"from_currency": frm,
					"to_currency": to,
					"exchange_rate": rate,
					"for_buying": 1,
					"for_selling": 1,
				}
			).insert(ignore_permissions=True)
			frappe.db.commit()  # nosemgrep — fixtures de test
			self.addCleanup(self._safe_delete, "Currency Exchange", doc.name)

	def test_prepare_initial_multimoneda_usd(self):
		"""Regresión multimoneda: el importe por periodo está en la MONEDA DEL DOCUMENTO (USD), NO en base
		(MXN). OV USD 2,400 total, mensual, 12 periodos → 200 USD/mes (sin aplicar el tipo de cambio)."""
		if self.base == "USD":
			raise unittest.SkipTest("La base del site de pruebas ya es USD.")
		from erpnext_proposals.erpnext_proposals.utils.sales_recurring import (
			_engine_sold_line,
			prepare_initial_recurring_invoices,
		)

		self._ensure_fx("USD", self.base, 20.0)
		_q, so = self._recurring_so(
			currency="USD", conversion_rate=20.0, rate=2400, commitment=12, months_ago=0
		)
		self.assertEqual(so.currency, "USD")
		docs = prepare_initial_recurring_invoices(so.name)
		self.assertEqual(len(docs), 1)
		si = docs[0]
		self.assertEqual(si.currency, "USD", "la inicial está en la moneda del documento")
		per = sum(flt(it.rate) * flt(it.qty) for it in si.items)
		self.assertAlmostEqual(
			per, 200.0, places=2, msg="200 USD/mes (importe del documento, sin aplicar el tipo de cambio)"
		)
		# El motor devuelve el total en BASE (MXN = 2400 * 20): se confirma que NO se usa como importe del documento.
		line = _engine_sold_line(so.items[0].quotation_item, {})
		self.assertAlmostEqual(
			flt(line.get("revenue")), 2400 * 20, delta=5, msg="el motor da el total en base (MXN)"
		)

	def test_addenda_ov_propia_recurrente_mismo_proyecto(self):
		"""Punto 1: una addenda con ingresos recurrentes tiene su PROPIA OV sobre el MISMO proyecto raíz; la
		preparación inicial, el Auto Repeat nativo y el hook `on_recurring` operan igual (OV-agnóstico a
		raíz/addenda). La GENERACIÓN de la OV de addenda al ganar se cubre en test_addendum (Punto 161)."""
		from erpnext_proposals.erpnext_proposals.utils.sales_recurring import (
			prepare_initial_recurring_invoices,
		)

		root = frappe.get_doc(
			{
				"doctype": "Project",
				"project_name": "_SR Raiz " + frappe.generate_hash(length=5),
				"company": self.company,
				"status": "Open",
			}
		).insert(ignore_permissions=True)
		self.addCleanup(self._safe_delete, "Project", root.name)
		# OV raíz y OV de addenda, ambas sobre el MISMO proyecto raíz (la addenda tiene su OV propia).
		_qr, so_root = self._recurring_so(months_ago=0, commitment=3, project=root.name)
		_qa, so_add = self._recurring_so(months_ago=0, commitment=3, project=root.name)
		self.assertEqual(so_root.project, root.name)
		self.assertEqual(so_add.project, root.name, "la OV de la addenda comparte el proyecto raíz")
		# Preparación inicial de la OV de addenda (importe del documento, mapeo nativo).
		docs = prepare_initial_recurring_invoices(so_add.name)
		self.assertEqual(len(docs), 1)
		base = docs[0]
		base.insert(ignore_permissions=True)
		self.addCleanup(self._safe_delete, "Sales Invoice", base.name)
		base.submit()
		self.assertEqual(base.project, root.name, "la inicial de la addenda hereda el proyecto raíz")
		# Auto Repeat nativo sobre la inicial de la addenda → el hook conserva los enlaces.
		ar = self._auto_repeat_on(base)
		new = self._next_doc(ar)
		self.assertEqual(
			new.items[0].so_detail, so_add.items[0].name, "so_detail conservado en la copia de la addenda"
		)
		self.assertEqual(
			new.items[0].sales_order, so_add.name, "sales_order conservado (OV propia de la addenda)"
		)
		self.assertEqual(new.project, root.name, "la copia recurrente mantiene el proyecto raíz")

	def test_period_amounts_reconcilia_exacto(self):
		"""El reparto por periodo SUMA EXACTAMENTE el total contractual, incluso con totales no divisibles
		(el último periodo absorbe el remanente de redondeo)."""
		from erpnext_proposals.erpnext_proposals.utils.sales_recurring import _period_amounts

		for total, n in [(1000.0, 3), (4396.32, 12), (100.0, 7), (0.0, 3), (50.0, 1)]:
			amts = _period_amounts(total, n)
			self.assertEqual(len(amts), n, f"{n} periodos")
			self.assertAlmostEqual(sum(amts), flt(total, 2), places=2, msg=f"reconcilia {total}/{n}")
			self.assertTrue(all(a >= 0 for a in amts), "importes no negativos")
		self.assertEqual(_period_amounts(100.0, 0), [], "sin periodos → sin importes")


if __name__ == "__main__":
	unittest.main()

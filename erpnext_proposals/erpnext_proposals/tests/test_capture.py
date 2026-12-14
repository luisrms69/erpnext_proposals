"""Captura del configurador comercial (ADR-0038) — ``utils/capture.py``.

Cubre la capa server-side del despachador general: precio/margen (reutilizando el motor económico),
captura múltiple de productos con valores comunes + excepción por línea + precio directo, identidad
particular (fabricante / No. de parte / proveedor / descripción), congelamiento de costo capturado
(mismo y multimoneda), y navegación/resolución de perfil. Datos ficticios ``_CAP …``.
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

ITEM_A = "_CAP Item A"
ITEM_B = "_CAP Item B"
SEED = "_CAP Seed"  # línea dummy para sembrar el draft (Quotation exige items al insertar)
GROUP = "_CAP Group"  # grupo dedicado SIN perfil en su ascendencia (evita herencia de otros tests)
TEMPLATE = "_CAP Template"
MFR = "_CAP Fab"
SUPPLIER = "_CAP Prov"
CUST = "_CAP Cliente"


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
	return GROUP


def _ensure_item(code: str, uom: str) -> None:
	"""Crea el Item bajo GROUP (o fuerza su grupo si ya existía en una corrida previa) + behavior one_time."""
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
				"is_sales_item": 1,
			}
		).insert(ignore_permissions=True)
	frappe.db.set_value("Item", code, {"item_group": GROUP, "proposal_economic_behavior": "one_time"})


def _ensure_template():
	if not frappe.db.exists("Proposal Template", TEMPLATE):
		frappe.get_doc(
			{"doctype": "Proposal Template", "template_name": TEMPLATE, "description": "t"}
		).insert(ignore_permissions=True)
	return TEMPLATE


class TestCapturePricing(unittest.TestCase):
	def test_compute_price_margen_bruto(self):
		self.assertEqual(capture.compute_price(75, 25), 100.0)
		self.assertEqual(capture.compute_price(100, 25), 133.34)  # roundup real

	def test_compute_margin_desde_precio(self):
		self.assertEqual(capture.compute_margin(75, 100), 25.0)  # (1 - 75/100) * 100
		self.assertEqual(capture.compute_margin(100, 0), 0.0)  # precio no positivo → 0


class TestCaptureProducts(unittest.TestCase):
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
		if not frappe.db.exists("Manufacturer", MFR):
			frappe.get_doc({"doctype": "Manufacturer", "short_name": MFR}).insert(ignore_permissions=True)
		if not frappe.db.exists("Supplier", SUPPLIER):
			sg = frappe.db.get_value("Supplier Group", {"is_group": 0}, "name")
			frappe.get_doc({"doctype": "Supplier", "supplier_name": SUPPLIER, "supplier_group": sg}).insert(
				ignore_permissions=True
			)
		if not frappe.db.exists("Customer", CUST):
			frappe.get_doc(
				{"doctype": "Customer", "customer_name": CUST, "customer_group": cg, "territory": terr}
			).insert(ignore_permissions=True)
		for code in (ITEM_A, ITEM_B, SEED):
			_ensure_item(code, cls.uom)
		_ensure_template()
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

	def _draft(self, currency=None):
		doc = frappe.get_doc(
			{
				"doctype": "Quotation",
				"quotation_to": "Customer",
				"party_name": CUST,
				"proposal_group": "CAP-" + frappe.generate_hash(length=6),
				"company": self.company,
				"currency": currency or self.base,
				"conversion_rate": 1.0,
				"selling_price_list": self.price_list,
				"plc_conversion_rate": 1.0,
				"transaction_date": frappe.utils.today(),
				"proposal_cost_center": self.cc,
				"proposal_template": TEMPLATE,
				"proposal_title": "CAP " + frappe.generate_hash(length=4),
				"items": [{"item_code": SEED, "item_name": SEED, "qty": 1, "rate": 1, "uom": self.uom}],
			}
		)
		doc.insert(ignore_permissions=True, ignore_mandatory=True)
		self.__class__._docs.append(("Quotation", doc.name))
		return doc.name

	def test_captura_multiple_comun_excepcion_y_precio_directo(self):
		q = self._draft()
		res = capture.add_products(
			q,
			lines=[
				# margen común (25) + costo capturado + identidad
				{
					"item_code": ITEM_A,
					"qty": 2,
					"cost": 75,
					"manufacturer": MFR,
					"part_no": "PA-1",
					"description": "Equipo A particular",
				},
				# excepción de margen por línea (50) y precio directo (override de rate)
				{"item_code": ITEM_B, "qty": 1, "cost": 80, "rate": 200},
			],
			common={"margin_pct": 25, "supplier": SUPPLIER},
		)
		self.assertEqual(res["count"], 2)
		doc = frappe.get_doc("Quotation", q)
		by_item = {r.item_code: r for r in doc.items}

		a = by_item[ITEM_A]
		self.assertEqual(a.rate, 100.0, "precio por margen bruto común (75 / 0.75)")
		self.assertEqual(a.proposal_manufacturer, MFR)
		self.assertEqual(a.proposal_manufacturer_part_no, "PA-1")
		self.assertEqual(a.proposal_supplier, SUPPLIER, "proveedor común aplicado")
		self.assertEqual(a.description, "Equipo A particular")
		self.assertEqual(a.proposal_frozen_cost_rate, 75.0, "costo capturado congelado (base = quotation)")
		self.assertEqual(a.proposal_frozen_cost_source, capture.FROZEN_SOURCE_CAPTURE)

		b = by_item[ITEM_B]
		self.assertEqual(b.rate, 200.0, "precio directo (override) respetado")
		self.assertEqual(b.proposal_supplier, SUPPLIER, "proveedor común también en la excepción")
		self.assertEqual(b.proposal_frozen_cost_rate, 80.0, "costo capturado congelado")

	def test_captura_rechaza_si_no_borrador(self):
		q = self._draft()
		capture.add_products(q, lines=[{"item_code": ITEM_A, "qty": 1, "cost": 75, "margin_pct": 25}])
		doc = frappe.get_doc("Quotation", q)
		doc.flags.ignore_mandatory = True
		doc.flags.ignore_links = True
		doc.submit()
		with self.assertRaises(frappe.ValidationError):
			capture.add_products(q, lines=[{"item_code": ITEM_B, "qty": 1, "cost": 10, "margin_pct": 10}])

	def test_navegacion_y_perfil(self):
		# items_in_group devuelve los Items vendibles del grupo; resolve_profile cae a convencional sin config.
		ig = frappe.db.get_value("Item", ITEM_A, "item_group")
		codes = [r["item_code"] for r in capture.items_in_group(ig)]
		self.assertIn(ITEM_A, codes)
		prof = capture.resolve_profile(item_code=ITEM_A, company=self.company)
		self.assertEqual(prof["profile"], "convencional")
		self.assertNotIn("handler", prof)

	def test_versionamiento_preserva_identidad(self):
		"""La identidad particular capturada (fabricante / No. de parte / proveedor) sobrevive a una nueva
		versión de la propuesta (CFs con no_copy=0 → herencia por defecto, ADR-0021)."""
		from erpnext_proposals.erpnext_proposals.utils.proposal_versioning import create_new_proposal_version

		q = self._draft()
		capture.add_products(
			q,
			lines=[
				{
					"item_code": ITEM_A,
					"qty": 1,
					"cost": 100,
					"margin_pct": 25,
					"manufacturer": MFR,
					"part_no": "V-1",
				}
			],
		)
		doc = frappe.get_doc("Quotation", q)
		doc.flags.ignore_mandatory = True
		doc.flags.ignore_links = True
		doc.submit()
		# Rechazo (motivo requerido) para habilitar la nueva versión.
		frappe.db.set_value(
			"Quotation", q, {"workflow_state": "Rechazada", "proposal_revision_reason": "prueba de versión"}
		)
		v2 = create_new_proposal_version(q, summary="v2")
		self.__class__._docs.append(("Quotation", v2))
		row = next(r for r in frappe.get_doc("Quotation", v2).items if r.item_code == ITEM_A)
		self.assertEqual(row.proposal_manufacturer, MFR, "fabricante heredado en la nueva versión")
		self.assertEqual(row.proposal_manufacturer_part_no, "V-1", "No. de parte heredado")


class TestCaptureMulticurrency(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls._docs = []
		cls.company = get_test_company()
		if not cls.company:
			raise unittest.SkipTest("No Company on test site.")
		cls._fy = ensure_current_fiscal_year()
		cls.cc = get_test_cost_center(cls.company)
		cls.uom = get_test_uom()
		cls.base = frappe.get_cached_value("Company", cls.company, "default_currency")
		if cls.base == "USD":
			raise unittest.SkipTest("Company base en USD: el caso multimoneda usa USD como extranjera.")
		cls.rate = 17.0
		cls._ensure_fx("USD", cls.base, cls.rate)
		cg = frappe.db.get_value("Customer Group", {"is_group": 0}, "name")
		terr = frappe.db.get_value("Territory", {}, "name")
		if not frappe.db.exists("Customer", CUST):
			frappe.get_doc(
				{"doctype": "Customer", "customer_name": CUST, "customer_group": cg, "territory": terr}
			).insert(ignore_permissions=True)
		_ensure_item(ITEM_A, cls.uom)
		_ensure_item(SEED, cls.uom)
		_ensure_template()
		frappe.db.commit()  # nosemgrep — fixtures de test

	@classmethod
	def _ensure_fx(cls, frm, to, rate):
		if not frappe.db.exists("Currency Exchange", {"from_currency": frm, "to_currency": to}):
			frappe.get_doc(
				{
					"doctype": "Currency Exchange",
					"date": frappe.utils.today(),
					"from_currency": frm,
					"to_currency": to,
					"exchange_rate": rate,
					"for_buying": 1,
					"for_selling": 1,
				}
			).insert(ignore_permissions=True)

	@classmethod
	def tearDownClass(cls):
		for dt, name in reversed(cls._docs):
			if frappe.db.exists(dt, name):
				frappe.delete_doc(dt, name, force=True, ignore_permissions=True)
		cleanup_fiscal_year(getattr(cls, "_fy", None))
		frappe.db.commit()  # nosemgrep — limpieza de fixtures de test
		super().tearDownClass()

	def test_costo_capturado_multimoneda_se_congela_en_base(self):
		doc = frappe.get_doc(
			{
				"doctype": "Quotation",
				"quotation_to": "Customer",
				"party_name": CUST,
				"proposal_group": "CAPFX-" + frappe.generate_hash(length=6),
				"company": self.company,
				"currency": "USD",
				"conversion_rate": self.rate,
				"plc_conversion_rate": self.rate,
				"transaction_date": frappe.utils.today(),
				"proposal_cost_center": self.cc,
				"proposal_template": TEMPLATE,
				"proposal_title": "CAPFX " + frappe.generate_hash(length=4),
				"items": [{"item_code": SEED, "item_name": SEED, "qty": 1, "rate": 1, "uom": self.uom}],
			}
		)
		doc.insert(ignore_permissions=True, ignore_mandatory=True)
		self.__class__._docs.append(("Quotation", doc.name))
		# Costo capturado 100 USD → congelado a base (MXN) = 100 * 17 = 1700, con trazabilidad ADR-0024.
		capture.add_products(doc.name, lines=[{"item_code": ITEM_A, "qty": 1, "cost": 100, "margin_pct": 20}])
		row = next(r for r in frappe.get_doc("Quotation", doc.name).items if r.item_code == ITEM_A)
		# Trazabilidad ADR-0024: costo origen intacto + normalización a base por FX (invariante, robusto
		# ante la tasa vigente del site: rate_base == source_amount x exchange_rate).
		self.assertEqual(row.proposal_frozen_cost_source_amount, 100.0, "costo origen intacto")
		self.assertEqual(row.proposal_frozen_cost_source_currency, "USD")
		self.assertEqual(row.proposal_frozen_cost_currency, self.base, "normalizado a moneda base")
		self.assertGreater(row.proposal_frozen_cost_exchange_rate, 0, "FX aplicado (no se asume 1)")
		self.assertAlmostEqual(
			row.proposal_frozen_cost_rate,
			100.0 * row.proposal_frozen_cost_exchange_rate,
			places=2,
			msg="costo base = costo origen x tipo de cambio",
		)


SERVICE = "_CAP Servicio"
BUNDLE = "_CAP Bolsa"
EXT = "_CAP Externo"
ACT = "_CAP Actividad"  # Activity Type (clasificación / Timesheets)
GRADE = "_CAP Perfil"  # Employee Grade = categoría de cotización CON costo (Proposal Cost Matrix)


class TestCaptureServices(unittest.TestCase):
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
		if not frappe.db.exists("Activity Type", ACT):
			frappe.get_doc({"doctype": "Activity Type", "activity_type": ACT}).insert(ignore_permissions=True)
		if not frappe.db.exists("Employee Grade", GRADE):
			frappe.get_doc({"doctype": "Employee Grade", "__newname": GRADE}).insert(ignore_permissions=True)
		# Categoría con costo: fila en la matriz por (Company, Grade) → avg_costing_rate, estado usable.
		if not frappe.db.exists("Proposal Cost Matrix", {"company": cls.company, "grade": GRADE}):
			frappe.get_doc(
				{
					"doctype": "Proposal Cost Matrix",
					"company": cls.company,
					"grade": GRADE,
					"avg_costing_rate": 200,
					"status": "ok",
				}
			).insert(ignore_permissions=True)
		else:
			frappe.db.set_value(
				"Proposal Cost Matrix",
				{"company": cls.company, "grade": GRADE},
				{"avg_costing_rate": 200, "status": "ok"},
			)
		for code in (SERVICE, BUNDLE, SEED):
			_ensure_item(code, cls.uom)
		if not frappe.db.exists("Item", EXT):
			frappe.get_doc(
				{
					"doctype": "Item",
					"item_code": EXT,
					"item_name": EXT,
					"item_group": GROUP,
					"stock_uom": cls.uom,
					"is_stock_item": 0,
					"is_purchase_item": 1,
				}
			).insert(ignore_permissions=True)
		_ensure_template()
		frappe.db.commit()  # nosemgrep — fixtures de test

	@classmethod
	def tearDownClass(cls):
		for dt, name in reversed(cls._docs):
			if frappe.db.exists(dt, name):
				frappe.delete_doc(dt, name, force=True, ignore_permissions=True)
		cleanup_fiscal_year(getattr(cls, "_fy", None))
		frappe.db.commit()  # nosemgrep — limpieza de fixtures de test
		super().tearDownClass()

	def _draft(self):
		doc = frappe.get_doc(
			{
				"doctype": "Quotation",
				"quotation_to": "Customer",
				"party_name": CUST,
				"proposal_group": "CAPS-" + frappe.generate_hash(length=6),
				"company": self.company,
				"currency": self.base,
				"conversion_rate": 1.0,
				"selling_price_list": self.price_list,
				"plc_conversion_rate": 1.0,
				"transaction_date": frappe.utils.today(),
				"proposal_cost_center": self.cc,
				"proposal_template": TEMPLATE,
				"proposal_title": "CAPS " + frappe.generate_hash(length=4),
				"items": [{"item_code": SEED, "item_name": SEED, "qty": 1, "rate": 1, "uom": self.uom}],
			}
		)
		doc.insert(ignore_permissions=True, ignore_mandatory=True)
		self.__class__._docs.append(("Quotation", doc.name))
		return doc.name

	def test_servicio_profesional_completo(self):
		q = self._draft()
		capture.add_service(
			q,
			item_code=SERVICE,
			price=5000,
			economic={"behavior": "one_time"},
			activities=[
				{"activity_type": ACT, "grade": GRADE, "estimated_hours": 10, "title": "Configuración"}
			],
			externals=[{"item": EXT, "qty": 2}],
		)
		doc = frappe.get_doc("Quotation", q)
		svc = next(r for r in doc.items if r.item_code == SERVICE)
		self.assertEqual(svc.rate, 5000.0, "precio del servicio")
		self.assertEqual(svc.proposal_economic_behavior, "one_time", "economía fijada por línea")
		self.assertEqual(svc.proposal_economic_state, "exception", "preservada como excepción")
		# Actividad (alcance) con perfil y horas; costo de mano de obra materializado (hours x costing_rate).
		act = next(r for r in doc.quotation_scope_items if r.activity_type == ACT)
		self.assertEqual(act.estimated_hours, 10)
		self.assertGreater(act.costing_rate, 0, "costo de mano de obra materializado desde la matriz")
		# Costo externo como required item.
		ext = next(r for r in doc.required_items if r.item == EXT)
		self.assertEqual(ext.qty, 2)

	def test_bolsa_de_horas_completa(self):
		q = self._draft()
		capture.add_hours_bundle(
			q,
			item_code=BUNDLE,
			commercialized_hours=40,
			rate=600,
			economic={"behavior": "one_time"},
			profiles=[{"activity_type": ACT, "grade": GRADE, "estimated_hours": 35, "title": "Ejecución"}],
		)
		doc = frappe.get_doc("Quotation", q)
		bundle = next(r for r in doc.items if r.item_code == BUNDLE)
		self.assertEqual(bundle.qty, 40, "horas comercializadas = qty de la línea")
		self.assertEqual(bundle.rate, 600, "tarifa comercial por hora")
		# Composición de perfiles = actividad de ejecución estimada (35h) con su costo materializado.
		prof = next(r for r in doc.quotation_scope_items if r.activity_type == ACT)
		self.assertEqual(prof.estimated_hours, 35, "horas estimadas de ejecución")
		self.assertGreater(prof.costing_rate, 0, "costo estimado por perfil materializado")


class TestCaptureSameMasterItem(unittest.TestCase):
	"""Independencia entre configuraciones: dos líneas del MISMO Item maestro con identidad distinta."""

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
		for m in ("_CAP Fab X", "_CAP Fab Y"):
			if not frappe.db.exists("Manufacturer", m):
				frappe.get_doc({"doctype": "Manufacturer", "short_name": m}).insert(ignore_permissions=True)
		if not frappe.db.exists("Customer", CUST):
			frappe.get_doc(
				{"doctype": "Customer", "customer_name": CUST, "customer_group": cg, "territory": terr}
			).insert(ignore_permissions=True)
		for code in (ITEM_A, SEED):
			_ensure_item(code, cls.uom)
		_ensure_template()
		frappe.db.commit()  # nosemgrep — fixtures de test

	@classmethod
	def tearDownClass(cls):
		for dt, name in reversed(cls._docs):
			if frappe.db.exists(dt, name):
				frappe.delete_doc(dt, name, force=True, ignore_permissions=True)
		cleanup_fiscal_year(getattr(cls, "_fy", None))
		frappe.db.commit()  # nosemgrep — limpieza de fixtures de test
		super().tearDownClass()

	def test_mismo_item_maestro_lineas_independientes(self):
		doc = frappe.get_doc(
			{
				"doctype": "Quotation",
				"quotation_to": "Customer",
				"party_name": CUST,
				"proposal_group": "CAPM-" + frappe.generate_hash(length=6),
				"company": self.company,
				"currency": self.base,
				"conversion_rate": 1.0,
				"selling_price_list": self.price_list,
				"plc_conversion_rate": 1.0,
				"transaction_date": frappe.utils.today(),
				"proposal_cost_center": self.cc,
				"proposal_template": TEMPLATE,
				"proposal_title": "CAPM " + frappe.generate_hash(length=4),
				"items": [{"item_code": SEED, "item_name": SEED, "qty": 1, "rate": 1, "uom": self.uom}],
			}
		)
		doc.insert(ignore_permissions=True, ignore_mandatory=True)
		self.__class__._docs.append(("Quotation", doc.name))
		# Dos productos con el MISMO Item maestro pero identidad particular distinta. ERPNext bloquea el ítem
		# repetido salvo Selling Settings.allow_multiple_items=1 (default 0). Se habilita SOLO durante la
		# captura (change_settings auto-restaura). Ver inventario Punto 26.
		with change_settings("Selling Settings", {"allow_multiple_items": 1}):
			capture.add_products(
				doc.name,
				lines=[
					{
						"item_code": ITEM_A,
						"qty": 1,
						"cost": 100,
						"margin_pct": 25,
						"manufacturer": "_CAP Fab X",
						"part_no": "X-1",
					},
					{
						"item_code": ITEM_A,
						"qty": 1,
						"cost": 150,
						"margin_pct": 25,
						"manufacturer": "_CAP Fab Y",
						"part_no": "Y-1",
					},
				],
			)
		rows = [r for r in frappe.get_doc("Quotation", doc.name).items if r.item_code == ITEM_A]
		self.assertEqual(len(rows), 2, "dos líneas independientes del mismo Item maestro")
		identidades = {
			(r.proposal_manufacturer, r.proposal_manufacturer_part_no, r.proposal_frozen_cost_rate)
			for r in rows
		}
		self.assertEqual(
			identidades,
			{("_CAP Fab X", "X-1", 100.0), ("_CAP Fab Y", "Y-1", 150.0)},
			"cada línea conserva su identidad y costo particular, sin contaminarse entre sí",
		)


if __name__ == "__main__":
	unittest.main()

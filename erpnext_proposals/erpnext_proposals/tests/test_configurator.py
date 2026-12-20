"""Tests del núcleo del configurador comercial integral (ADR-0038): utils.configurator.

Cubre:
- Precio por margen BRUTO (`price_from_cost_and_margin`) con el redondeo REAL hacia arriba (roundup2),
  y que es DISTINTO del markup nativo de ERPNext.
- Resolución del perfil de captura por herencia Item → Item Group (ancestros) → raíz comercial → default.
- La raíz comercial de la Company actúa como tope de la herencia hacia arriba.
- El registro extensible de perfiles de captura (hook `proposal_capture_profiles`).

No usa datos de ninguna organización ni catálogo externo: todos los nombres son `_Test …` ficticios.
"""

import unittest

import frappe

from erpnext_proposals.erpnext_proposals.tests.company import (
	get_test_company,
	get_test_item_group,
	get_test_uom,
)
from erpnext_proposals.erpnext_proposals.utils import configurator as cfg
from erpnext_proposals.erpnext_proposals.utils.item_cost import resolve_external_cost

ABOVE = "_Test CFG Above"  # grupo POR ENCIMA de la raíz comercial, con perfil "bolsa_horas"
ROOT = "_Test CFG Root"  # raíz comercial (sin perfil)
MID = "_Test CFG Mid"  # intermedio (sin perfil; algún test lo setea)
LEAF = "_Test CFG Leaf"  # hoja (is_group=0)
ITEM_PLAIN = "_Test CFG Item Plain"  # sin perfil propio
ITEM_OWN = "_Test CFG Item Own"  # con perfil propio


def _ig(name: str, parent: str, is_group: int, profile: str | None = None) -> None:
	if not frappe.db.exists("Item Group", name):
		frappe.get_doc(
			{
				"doctype": "Item Group",
				"item_group_name": name,
				"parent_item_group": parent,
				"is_group": is_group,
			}
		).insert(ignore_permissions=True)
	# Fijar perfil explícitamente (idempotente); None = limpiar.
	frappe.db.set_value("Item Group", name, cfg.CAPTURE_PROFILE_FIELD, profile)


def _item(code: str, group: str, profile: str | None, uom: str) -> None:
	if not frappe.db.exists("Item", code):
		frappe.get_doc(
			{
				"doctype": "Item",
				"item_code": code,
				"item_name": code,
				"item_group": group,
				"stock_uom": uom,
				"is_stock_item": 0,
			}
		).insert(ignore_permissions=True)
	# Punto 11: el perfil ya NO se resuelve por Item; el campo puede no existir. Se fija solo si existe
	# (para poder demostrar que un valor individual se IGNORA mientras el campo siga presente).
	if frappe.get_meta("Item").has_field(cfg.CAPTURE_PROFILE_FIELD):
		frappe.db.set_value("Item", code, cfg.CAPTURE_PROFILE_FIELD, profile)


class TestConfiguratorPricing(unittest.TestCase):
	"""Semántica de margen bruto — función pura, sin BD."""

	def test_roundup2_siempre_hacia_arriba(self):
		self.assertEqual(cfg.roundup2(133.3333), 133.34)
		self.assertEqual(cfg.roundup2(100.0), 100.0)
		self.assertEqual(cfg.roundup2(0.001), 0.01)

	def test_precio_margen_bruto(self):
		# 100 de costo con 25 % de margen bruto → 100 / 0.75 = 133.333… → roundup2 = 133.34
		self.assertEqual(cfg.price_from_cost_and_margin(100, 0.25), 133.34)
		self.assertEqual(cfg.price_from_cost_and_margin(75, 0.25), 100.0)
		self.assertEqual(cfg.price_from_cost_and_margin(100, 0.0), 100.0)
		self.assertEqual(cfg.price_from_cost_and_margin(100, 0.5), 200.0)

	def test_costo_no_positivo_es_cero(self):
		self.assertEqual(cfg.price_from_cost_and_margin(0, 0.25), 0.0)
		self.assertEqual(cfg.price_from_cost_and_margin(-10, 0.25), 0.0)

	def test_margen_bruto_distinto_de_markup_nativo(self):
		# Markup nativo de ERPNext sobre un precio base de 100 y 25 % daría 125; el margen BRUTO da 133.34.
		self.assertNotEqual(cfg.price_from_cost_and_margin(100, 0.25), 125.0)
		self.assertGreater(cfg.price_from_cost_and_margin(100, 0.25), 125.0)

	def test_margen_fuera_de_rango_lanza(self):
		with self.assertRaises(frappe.ValidationError):
			cfg.price_from_cost_and_margin(100, 1.0)
		with self.assertRaises(frappe.ValidationError):
			cfg.price_from_cost_and_margin(100, -0.1)


class TestConfiguratorProfileResolution(unittest.TestCase):
	"""Resolución del perfil de captura por herencia."""

	@classmethod
	def setUpClass(cls):
		cls.uom = get_test_uom()
		# Árbol aislado: Above(bolsa_horas) → Root(—) → Mid(—) → Leaf(—)
		_ig(ABOVE, "All Item Groups", 1, cfg.PROFILE_HOURS)
		_ig(ROOT, ABOVE, 1, None)
		_ig(MID, ROOT, 1, None)
		_ig(LEAF, MID, 0, None)
		_item(ITEM_PLAIN, LEAF, None, cls.uom)
		_item(ITEM_OWN, LEAF, cfg.PROFILE_SERVICE, cls.uom)
		frappe.db.commit()  # nosemgrep — fixtures de test

	@classmethod
	def tearDownClass(cls):
		# Hermeticidad: eliminar EXCLUSIVAMENTE los registros creados por estas pruebas (ítems y el subárbol
		# _Test CFG …, que incluye el grupo `bolsa_horas` ABOVE y su hoja is_group=0 LEAF). Sin esta limpieza,
		# ese subárbol persiste en el site y contamina la clasificación de perfil de otros módulos de test.
		# Orden: hijos antes que padres (ítems → hojas → ancestros).
		for code in (ITEM_PLAIN, ITEM_OWN):
			if frappe.db.exists("Item", code):
				frappe.delete_doc("Item", code, force=True, ignore_permissions=True)
		for grp in (LEAF, MID, ROOT, ABOVE):
			if frappe.db.exists("Item Group", grp):
				frappe.delete_doc("Item Group", grp, force=True, ignore_permissions=True)
		frappe.db.commit()  # nosemgrep — limpieza de fixtures de test

	def test_perfil_individual_de_item_se_ignora(self):
		# Punto 11: la resolución es EXCLUSIVAMENTE por Item Group. ITEM_OWN tiene un valor individual
		# (SERVICE) que debe IGNORARSE; resuelve por su FAMILIA igual que ITEM_PLAIN (ambos en LEAF).
		self.assertEqual(
			cfg.resolve_capture_profile(item_code=ITEM_OWN, company=None),
			cfg.resolve_capture_profile(item_code=ITEM_PLAIN, company=None),
		)
		self.assertNotEqual(
			cfg.resolve_capture_profile(item_code=ITEM_OWN, company=None), cfg.PROFILE_SERVICE
		)

	def test_hereda_de_ancestro_item_group(self):
		# Mid declara "producto"; el Item en Leaf (sin perfil) lo hereda subiendo Leaf→Mid.
		frappe.db.set_value("Item Group", MID, cfg.CAPTURE_PROFILE_FIELD, cfg.PROFILE_PRODUCT)
		try:
			self.assertEqual(cfg.resolve_capture_profile(item_code=ITEM_PLAIN), cfg.PROFILE_PRODUCT)
		finally:
			frappe.db.set_value("Item Group", MID, cfg.CAPTURE_PROFILE_FIELD, None)

	def test_default_convencional_cuando_nada_resuelve(self):
		# Sin company (sin raíz) y sin perfiles en Mid/Root; pero Above SÍ tiene perfil → ver test de tope.
		# Aquí probamos el default puro: item/grupo inexistentes.
		self.assertEqual(
			cfg.resolve_capture_profile(item_code=None, item_group=None), cfg.PROFILE_CONVENTIONAL
		)

	def test_sin_raiz_hereda_por_encima(self):
		# Sin company configurada, la herencia sube sin tope: Leaf→Mid→Root→Above(bolsa_horas).
		self.assertEqual(cfg.resolve_capture_profile(item_code=ITEM_PLAIN, company=None), cfg.PROFILE_HOURS)

	def test_raiz_comercial_es_tope_de_herencia(self):
		# Con la raíz comercial = Root, la herencia NO sube a Above: Leaf→Mid→Root (tope) → default.
		company = get_test_company()
		settings = frappe.db.get_value("Proposal Settings", {"company": company}, "name")
		prev = frappe.db.get_value("Proposal Settings", settings, "commercial_root_item_group")
		frappe.db.set_value("Proposal Settings", settings, "commercial_root_item_group", ROOT)
		try:
			self.assertEqual(
				cfg.resolve_capture_profile(item_code=ITEM_PLAIN, company=company),
				cfg.PROFILE_CONVENTIONAL,
			)
		finally:
			frappe.db.set_value("Proposal Settings", settings, "commercial_root_item_group", prev)


class TestCaptureProfileRegistry(unittest.TestCase):
	def test_handlers_sin_apps_registradas(self):
		# erpnext_proposals declara el hook vacío; sin otras apps que lo extiendan → lista vacía.
		self.assertEqual(cfg.get_capture_profile_handlers(), [])


class TestCommercialSalesItemQueryFilters(unittest.TestCase):
	"""Regresión: la link-query debe aceptar `filters` como dict (ruta del Link get_query) y como string
	JSON (ruta `frappe.call` con objeto, que Frappe serializa por HTTP) sin lanzar
	`AttributeError: 'str' object has no attribute 'get'`, devolviendo el mismo resultado."""

	def test_filters_dict_y_string_json_equivalentes(self):
		import json

		company = get_test_company()
		filt = {"company": company, "item_group": "_EP No Existe Grupo"}
		as_dict = cfg.commercial_sales_item_query(
			txt="", searchfield="name", start=0, page_len=20, filters=filt
		)
		as_str = cfg.commercial_sales_item_query(
			txt="", searchfield="name", start=0, page_len=20, filters=json.dumps(filt)
		)
		self.assertIsInstance(as_dict, list)
		self.assertIsInstance(as_str, list)
		self.assertEqual(as_dict, as_str)

	def test_filters_string_sin_item_group_no_lanza(self):
		import json

		# Sin item_group: resuelve raíz comercial; con string JSON tampoco debe lanzar.
		res = cfg.commercial_sales_item_query(filters=json.dumps({"company": get_test_company()}))
		self.assertIsInstance(res, list)


class TestExternalCostPreview(unittest.TestCase):
	"""`external_cost_preview` es un passthrough de SOLO LECTURA al resolutor ÚNICO del motor
	(`resolve_external_cost`): el costo unitario y la moneda deben coincidir EXACTAMENTE, y el total ser
	``unit * qty``. Garantiza que lo mostrado en el configurador es idéntico a la evaluación económica."""

	UOM = "_EP ExtPrev UOM"
	PL = "_EP ExtPrev Buying"
	ITEM = "_EP ExtPrev Item"

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.company = get_test_company()
		get_test_uom(cls.UOM)
		if not frappe.db.exists("Price List", cls.PL):
			frappe.get_doc(
				{
					"doctype": "Price List",
					"price_list_name": cls.PL,
					"buying": 1,
					"selling": 0,
					"currency": "MXN",
				}
			).insert(ignore_permissions=True)
		if not frappe.db.exists("Item", cls.ITEM):
			frappe.get_doc(
				{
					"doctype": "Item",
					"item_code": cls.ITEM,
					"item_name": cls.ITEM,
					"item_group": get_test_item_group(),
					"stock_uom": cls.UOM,
					"is_stock_item": 0,
					"is_purchase_item": 1,
					"item_defaults": [{"company": cls.company, "default_price_list": cls.PL}],
				}
			).insert(ignore_permissions=True)
		if not frappe.db.exists("Item Price", {"item_code": cls.ITEM, "price_list": cls.PL}):
			frappe.get_doc(
				{
					"doctype": "Item Price",
					"item_code": cls.ITEM,
					"price_list": cls.PL,
					"buying": 1,
					"price_list_rate": 250.0,
					"valid_from": "2000-01-01",
					"uom": cls.UOM,
				}
			).insert(ignore_permissions=True)
		frappe.db.commit()  # nosemgrep — fixtures de test

	def test_preview_espeja_resolutor_y_escala_total(self):
		txn = frappe.utils.today()
		ec = resolve_external_cost(self.ITEM, self.UOM, txn, self.company)
		p = cfg.external_cost_preview(
			item_code=self.ITEM, qty=3, company=self.company, transaction_date=txn, uom=self.UOM
		)
		self.assertAlmostEqual(p["unit"], float(ec.amount or 0), places=4)
		self.assertAlmostEqual(p["total"], float(ec.amount or 0) * 3, places=4)
		self.assertEqual(p["currency"], ec.normalized_currency)
		self.assertEqual(p["source"], ec.source)

	def test_preview_sin_item_devuelve_vacio(self):
		self.assertEqual(cfg.external_cost_preview(item_code=None), {})

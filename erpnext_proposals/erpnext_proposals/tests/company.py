# Copyright (c) 2026, Consultoria en Negocios y Aplicaciones and contributors
# For license information, please see license.txt

"""Helpers comunes de pruebas: masters deterministas (Company MXN + Item Group hoja).

Los tests que crean Quotations con ``currency="MXN"`` deben usar SIEMPRE la misma Company en MXN,
nunca "la primera Company" del site. `frappe.db.get_value("Company", {}, "name")` es NO determinista:
cuando en el site coexisten las Companies de prueba de ERPNext (creadas por el bootstrap de otras
apps — p. ej. al correr la suite de facturacion_mexico) puede devolver una Company USD/INR, y una
Quotation MXN contra una Company de otra moneda exige un tipo de cambio inexistente → falla.

Regla: en `setUpClass`/`_setup_master_data` usar `get_test_company()` en lugar de
`frappe.db.get_value("Company", {}, "name")`.

De forma análoga, los tests que crean `Item` deben usar `get_test_item_group()` en lugar de
`frappe.db.get_value("Item Group", {"is_group": 0}, "name")`. Un `bench new-site` + `install-app
erpnext` SIN Setup Wizard (como el site de CI) solo crea el grupo raíz `All Item Groups`
(`is_group=1`) y NINGÚN grupo hoja, por lo que el lookup directo devuelve ``None`` y el `Item`
falla con `MandatoryError: item_group`. El helper garantiza un grupo hoja (lo crea si falta),
igual que `get_test_company()` garantiza la Company.
"""

import frappe

TEST_COMPANY = "_Test Proposals Co"
TEST_COMPANY_ABBR = "_TPC"
TEST_COMPANY_CURRENCY = "MXN"

TEST_ITEM_GROUP = "_Test Proposals Item Group"
TEST_PRICE_LIST = "_Test Proposals Selling"


def get_test_company() -> str:
	"""Devuelve la Company de pruebas de erpnext_proposals en MXN.

	Determinista e idempotente:
	- Si `_Test Proposals Co` existe, la devuelve (es MXN por construcción).
	- Si no existe, la crea mínima en MXN.
	- Nunca selecciona "la primera Company" del site ni depende de Global Defaults.
	- No modifica ni elimina Companies creadas por otras suites (ERPNext, etc.).
	"""
	_ensure_shared_masters()
	if not frappe.db.exists("Company", TEST_COMPANY):
		frappe.get_doc(
			{
				"doctype": "Company",
				"company_name": TEST_COMPANY,
				"abbr": TEST_COMPANY_ABBR,
				"default_currency": TEST_COMPANY_CURRENCY,
				"country": "Mexico",
			}
		).insert(ignore_permissions=True)
	_ensure_economic_default(TEST_COMPANY)
	return TEST_COMPANY


def _ensure_economic_default(company: str) -> None:
	"""Overhaul NCE: el one_time dejó de ser implícito en el código y es un DEFAULT por Company. Las pruebas
	que crean propuestas formales sin configurar economía necesitan ese default para que sus Items resuelvan
	(equivale a la semántica previa "sin regla → one_time"). Se fija a nivel Company de pruebas; cada test que
	valide la resolución específica (regla/default/unresolved) lo sobrescribe en su cuerpo. Solo se establece
	si falta o está vacío (no clobbera una configuración explícita del test)."""
	name = frappe.db.get_value("Proposal Settings", {"company": company}, "name")
	if not name:
		frappe.get_doc(
			{"doctype": "Proposal Settings", "company": company, "default_economic_behavior": "one_time"}
		).insert(ignore_permissions=True)
	elif not frappe.db.get_value("Proposal Settings", name, "default_economic_behavior"):
		frappe.db.set_value("Proposal Settings", name, "default_economic_behavior", "one_time")


def _ensure_shared_masters() -> None:
	"""Siembra los masters globales que el Setup Wizard normalmente crea y que el site fresco de CI
	(bench new-site + install-app SIN Setup Wizard) NO tiene. Sin ellos:

	- `Warehouse Type "Transit"`: ERPNext lo referencia al crear el almacén "Goods In Transit" por
	  defecto de la Company → `create_default_warehouses` lanza LinkValidationError y aborta la Company.
	- `Party Type "Customer"/"Supplier"` (con `account_type`): el validate de la Quotation llama
	  `get_party_account`, que lee `Party Type.account_type`; si el Party Type no existe da
	  `AttributeError: 'NoneType' object has no attribute 'lower'`.

	Idempotente; no altera los registros si ya existen.
	"""
	if not frappe.db.exists("Warehouse Type", "Transit"):
		# Warehouse Type usa autoname Prompt → el nombre se fija con `__newname`.
		frappe.get_doc({"doctype": "Warehouse Type", "__newname": "Transit"}).insert(ignore_permissions=True)
	for party_type, account_type in (("Customer", "Receivable"), ("Supplier", "Payable")):
		if not frappe.db.exists("Party Type", party_type):
			frappe.get_doc(
				{"doctype": "Party Type", "party_type": party_type, "account_type": account_type}
			).insert(ignore_permissions=True)
	_ensure_base_exchange_rates()


def _ensure_base_exchange_rates() -> None:
	"""Siembra tipos de cambio DETERMINISTAS entre la moneda global por defecto de ERPNext (INR en un
	`bench new-site` sin Setup Wizard) y la moneda de la Company de pruebas (MXN).

	Por qué: ERPNext nativo resuelve la moneda de objetos auxiliares (Supplier/Employee/Salary sin
	`default_currency`) a la **moneda global por defecto** (INR). En operaciones contra la Company MXN
	(p. ej. `make_purchase_order` desde una Material Request, o el costeo de Timesheet) eso exige un tipo
	de cambio INR↔MXN que un **site fresco de CI no tiene** (sin Setup Wizard ni acceso al proveedor FX
	online), y la operación falla con «No exchange rate ... INR to MXN». En un site de dev ya existe (o se
	auto-obtiene), por lo que el hueco solo aparece en CI y de forma intermitente.

	Rate = 1.0 con fecha antigua: estos cruces son **espurios** (los escenarios son MXN-nativos o de pura
	identidad), por lo que un rate 1.0 preserva los importes numéricos y NO altera ninguna aserción; solo
	provee el registro que ERPNext busca. Idempotente; no toca registros existentes ni los USD↔MXN que
	otros tests crean con rates reales."""
	for from_cur, to_cur in (("INR", TEST_COMPANY_CURRENCY), (TEST_COMPANY_CURRENCY, "INR")):
		if from_cur == to_cur:
			continue
		if not frappe.db.exists("Currency", from_cur) or not frappe.db.exists("Currency", to_cur):
			continue
		if frappe.db.exists(
			"Currency Exchange", {"from_currency": from_cur, "to_currency": to_cur, "date": "2000-01-01"}
		):
			continue
		frappe.get_doc(
			{
				"doctype": "Currency Exchange",
				"from_currency": from_cur,
				"to_currency": to_cur,
				"exchange_rate": 1.0,
				"date": "2000-01-01",
			}
		).insert(ignore_permissions=True)


def get_test_item_group() -> str:
	"""Devuelve un Item Group hoja de pruebas DETERMINISTA y a prueba de contaminación.

	SIEMPRE devuelve `_Test Proposals Item Group` colgando directamente de «All Item Groups» (raíz del
	árbol, SIN perfil de captura). NO reutiliza un leaf arbitrario del site (`get_value(is_group=0)`) ni
	cuelga de un `is_group=1` arbitrario: otro test (p. ej. test_configurator) puede dejar un subárbol con
	`Item Group.proposal_capture_profile = bolsa_horas` y un leaf `is_group=0` dentro de él. En un site
	FRESCO (CI) ese sería el único leaf disponible y, sin raíz comercial configurada, la herencia de perfil
	sube sin tope y clasificaría el Item como «bolsa de horas» (misclasificación que rompe el `insert`).
	Colgar de «All Item Groups» garantiza perfil convencional en cualquier site (fresco o acumulado).
	"""
	root = "All Item Groups"
	if not frappe.db.exists("Item Group", root):
		root = (
			frappe.get_doc({"doctype": "Item Group", "item_group_name": root, "is_group": 1})
			.insert(ignore_permissions=True)
			.name
		)
	if not frappe.db.exists("Item Group", TEST_ITEM_GROUP):
		frappe.get_doc(
			{
				"doctype": "Item Group",
				"item_group_name": TEST_ITEM_GROUP,
				"is_group": 0,
				"parent_item_group": root,
			}
		).insert(ignore_permissions=True)
	return TEST_ITEM_GROUP


def get_test_cost_center(company: str | None = None) -> str:
	"""Devuelve un Cost Center hoja para la Company de pruebas, determinista e idempotente.

	El site fresco de CI crea el árbol de cuentas de la Company pero NO cost centers, por lo que
	`proposal_cost_center` (reqd=1) queda vacío y la Quotation falla con `MandatoryError`. El helper
	crea la raíz del árbol de cost centers de la Company (si falta) y un cost center hoja bajo ella.
	"""
	company = company or get_test_company()
	existing = frappe.db.get_value("Cost Center", {"is_group": 0, "company": company}, "name")
	if existing:
		return existing
	# ERPNext crea la raíz del árbol con flags.ignore_mandatory (no puede hacerse con un insert normal
	# porque `parent_cost_center` es obligatorio salvo en la raíz). Reutilizamos su propio método.
	frappe.get_doc("Company", company).create_default_cost_center()
	return frappe.db.get_value("Cost Center", {"is_group": 0, "company": company}, "name")


def get_test_price_list() -> str:
	"""Devuelve una Price List de venta en MXN, determinista e idempotente.

	El site fresco de CI no siembra ninguna Price List, por lo que `Quotation.selling_price_list`
	(y `price_list_currency`/`plc_conversion_rate` derivados) quedan vacíos y la Quotation falla al
	guardarse sin `ignore_mandatory`. El helper devuelve una Price List de venta existente o crea una
	en MXN (misma moneda que `get_test_company`, para conversion_rate = 1).
	"""
	existing = frappe.db.get_value("Price List", {"selling": 1}, "name")
	if existing:
		return existing
	if not frappe.db.exists("Price List", TEST_PRICE_LIST):
		frappe.get_doc(
			{
				"doctype": "Price List",
				"price_list_name": TEST_PRICE_LIST,
				"selling": 1,
				"currency": TEST_COMPANY_CURRENCY,
			}
		).insert(ignore_permissions=True)
	return TEST_PRICE_LIST


def get_test_uom(name: str = "_Test UOM") -> str:
	"""Devuelve una UOM de pruebas GARANTIZADA (habilitada), creándola si falta. Determinista y portable.

	Los tests NO deben asumir que exista una UOM concreta en el site: ni `Nos` (puede estar deshabilitada),
	ni `_Test UOM` (es un *test record* de Frappe que `run-tests --app` no carga en un site fresco), ni las
	UOM SAT que siembra `facturacion_mexico` (que **no** es dependencia de `erpnext_proposals` y por tanto no
	está instalada en su CI). Este helper crea/ habilita la UOM indicada y la devuelve, de modo que la suite
	es autocontenida en cualquier site (CI nuevo, dev, etc.).
	"""
	if not frappe.db.exists("UOM", name):
		frappe.get_doc({"doctype": "UOM", "uom_name": name, "enabled": 1}).insert(ignore_permissions=True)
	elif not frappe.db.get_value("UOM", name, "enabled"):
		frappe.db.set_value("UOM", name, "enabled", 1)
	return name

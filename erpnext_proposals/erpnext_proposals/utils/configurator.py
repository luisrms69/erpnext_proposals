"""Configurador comercial integral (ADR-0038).

Núcleo GENÉRICO, independiente de cualquier organización o catálogo externo. Resuelve tres cosas:

1. **Precio a partir de costo y margen BRUTO** (sobre el precio de venta)::

       precio = roundup2(costo / (1 - margen))

   Semántica de margen bruto: 100 de costo con 25 % → 133.34 (redondeo hacia arriba a 2 decimales).
   Es DISTINTA del margen nativo de ERPNext (markup sobre ``price_list_rate``: 100 → 125). El
   configurador calcula el precio y lo escribe en el campo nativo ``rate``; el margen lo DERIVA el
   motor económico existente a partir del costo congelado («un costo, un origen»). No se usa
   ``margin_type``/``margin_rate_or_amount`` nativos.

2. **Perfil de captura de una línea**: cómo se captura comercialmente un Item (Producto / Servicio
   profesional / Bolsa de horas / Catálogo externo / Convencional). Se resuelve por herencia
   ``Item`` → ``Item Group`` (y sus ancestros hasta la raíz comercial de la Company) → Convencional.

3. **Registro extensible de perfiles de captura**: las integraciones especializadas (p. ej. un
   catálogo externo) se conectan por el hook ``proposal_capture_profiles``, sin acoplar la app a
   ninguna organización. El núcleo NO conoce catálogos concretos; solo expone los handlers que otras
   apps registran (mismo precedente que ``proposal_title_classifiers`` / ``proposal_renderer_profile``).
"""

import math

import frappe
from frappe import _
from frappe.utils import flt

# --- Perfiles de captura (claves estables; el label es traducible en la UI) ------------------
PROFILE_PRODUCT = "producto"
PROFILE_SERVICE = "servicio_profesional"
PROFILE_HOURS = "bolsa_horas"
PROFILE_EXTERNAL = "externo"
PROFILE_CONVENTIONAL = "convencional"

BASE_CAPTURE_PROFILES = (
	PROFILE_PRODUCT,
	PROFILE_SERVICE,
	PROFILE_HOURS,
	PROFILE_EXTERNAL,
	PROFILE_CONVENTIONAL,
)

DEFAULT_CAPTURE_PROFILE = PROFILE_CONVENTIONAL

# Campo genérico (Custom Field) que asocia un Item o un Item Group a su perfil de captura.
CAPTURE_PROFILE_FIELD = "proposal_capture_profile"


# --- Precio / margen bruto -------------------------------------------------------------------
def roundup2(value: float) -> float:
	"""ROUNDUP a 2 decimales (siempre hacia arriba).

	Idéntico al redondeo usado por los catálogos externos, para que el precio sea reproducible en
	toda la cadena comercial (propuesta → OV → OC)."""
	return math.ceil(round(flt(value) * 100.0, 6)) / 100.0


def price_from_cost_and_margin(cost: float, margin_fraction: float) -> float:
	"""Precio unitario de venta a partir de COSTO y MARGEN BRUTO (fracción 0..1)::

	    precio = roundup2(costo / (1 - margen))

	Margen bruto sobre el precio de venta (no markup sobre lista). ``cost <= 0`` → 0.0. El margen debe
	estar en ``[0, 1)``; un margen ≥ 1 implicaría precio infinito y se rechaza."""
	cost = flt(cost)
	if cost <= 0:
		return 0.0
	margin_fraction = flt(margin_fraction)
	if margin_fraction < 0 or margin_fraction >= 1:
		frappe.throw(_("El margen bruto debe estar entre 0 y 1 (exclusivo)."))
	return roundup2(cost / (1.0 - margin_fraction))


# --- Raíz comercial por Company --------------------------------------------------------------
def commercial_root_item_group(company: str | None) -> str | None:
	"""Item Group raíz desde el que se navega el catálogo comercial de una Company.

	Se lee de ``Proposal Settings`` (uno por Company, ``autoname = field:company``). Sin settings o sin
	raíz configurada → ``None`` (no hay raíz; la resolución de perfil cae al default)."""
	if not company:
		return None
	if not frappe.db.exists("Proposal Settings", company):
		return None
	return frappe.db.get_value("Proposal Settings", company, "commercial_root_item_group") or None


@frappe.whitelist()
def templates_for_item(item_code: str | None = None) -> list[str]:
	"""Proposal Templates que declaran ``item_code`` en su tabla de productos por defecto (``template_items``,
	ADR-0038). Permite auto-seleccionar la plantilla al incorporar un producto: **única** → el cliente la
	aplica; **varias** → el vendedor elige. Solo lectura; NO impone ni sobrescribe la plantilla (eso lo
	decide el cliente, que nunca pisa una plantilla ya elegida)."""
	if not item_code:
		return []
	rows = frappe.get_all(
		"Proposal Template Item",
		filters={"item": item_code, "parenttype": "Proposal Template"},
		fields=["parent"],
		distinct=True,
	)
	return sorted({r.parent for r in rows})


# --- Resolución del perfil de captura --------------------------------------------------------
def resolve_capture_profile(
	item_code: str | None = None,
	item_group: str | None = None,
	company: str | None = None,
) -> str:
	"""Perfil de captura de una línea comercial, resuelto EXCLUSIVAMENTE por **Item Group** (punto 11):

	    ``Item Group.proposal_capture_profile`` (subiendo por los ancestros hasta la raíz comercial)
	      → Convencional (default)

	El perfil YA NO se configura ni se resuelve por Item individual: la configuración vive solo en la
	familia (Item Group) y se hereda desde los nodos superiores de la jerarquía. ``item_code`` se usa solo
	para derivar su Item Group. Tolerante a metadata no migrada: si el campo aún no existe, devuelve
	Convencional (toda línea se comporta como convencional mientras no se configuren perfiles)."""
	if item_code and not item_group:
		item_group = frappe.db.get_value("Item", item_code, "item_group")

	if item_group:
		profile = _profile_up_item_group_tree(item_group, company)
		if profile:
			return profile

	return DEFAULT_CAPTURE_PROFILE


def _profile_up_item_group_tree(item_group: str, company: str | None) -> str | None:
	"""Sube por la cadena ``parent_item_group`` desde ``item_group`` hasta la raíz comercial
	(inclusive), devolviendo el primer perfil declarado. ``None`` si ninguno declara perfil."""
	meta = frappe.get_meta("Item Group")
	if not meta.has_field(CAPTURE_PROFILE_FIELD):
		return None
	root = commercial_root_item_group(company)
	current = item_group
	seen: set[str] = set()
	while current and current not in seen:
		seen.add(current)
		row = frappe.db.get_value(
			"Item Group", current, [CAPTURE_PROFILE_FIELD, "parent_item_group"], as_dict=True
		)
		if not row:
			return None
		if row.get(CAPTURE_PROFILE_FIELD):
			return row[CAPTURE_PROFILE_FIELD]
		if current == root:
			break  # no subir más allá de la raíz comercial de la Company
		current = row.get("parent_item_group")
	return None


# --- Registro extensible de perfiles de captura ----------------------------------------------
def get_capture_profile_handlers() -> list[dict]:
	"""Handlers de captura registrados por otras apps vía el hook ``proposal_capture_profiles``.

	El hook es una lista de dotted-paths (mismo patrón que ``proposal_title_classifiers``); cada uno
	apunta a un callable que devuelve uno o varios handlers declarativos. El núcleo solo los agrega y
	expone — NO conoce catálogos concretos. Estructura esperada por handler::

	    {
	        "profile": "<clave>",
	        "item_group": "<Item Group del catálogo>",
	        "label": "...",
	        "dialog": "<ruta.al.metodo.whitelisted de captura>",
	    }
	"""
	handlers: list[dict] = []
	for dotted in frappe.get_hooks("proposal_capture_profiles") or []:
		fn = frappe.get_attr(dotted)
		result = fn() if callable(fn) else fn
		if not result:
			continue
		handlers.extend(result if isinstance(result, list) else [result])
	return handlers

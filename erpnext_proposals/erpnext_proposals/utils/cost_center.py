# Copyright (c) 2026, Consultoria en Negocios y Aplicaciones and contributors
# For license information, please see license.txt

"""Asignación automática del centro de costos de la propuesta (``proposal_cost_center``).

Reutiliza la **configuración nativa de ERPNext** de centros de costos por artículo y familia comercial,
respetando su precedencia de venta: Item Default → Item Group Default → Brand Default (``selling_cost_center``),
siempre acotada a la Company del documento. NO introduce Custom Fields, tablas ni mecanismos paralelos: la
fuente de verdad de los centros de costos sigue siendo la metadata nativa de Item / Item Group / Brand.

Política (fill-if-empty, no invasiva):
- Si el vendedor ya eligió un centro de costos (campo no vacío) → NO se sobrescribe.
- Si TODOS los artículos resuelven —por la precedencia nativa— al MISMO centro de costos → se asigna.
- Si resuelven a centros DISTINTOS, o algún artículo NO tiene configuración predeterminada → se deja vacío
  para selección manual (el campo conserva su obligatoriedad en la formalización; aquí no se relaja nada).

Dos puntos de aplicación que comparten el MISMO resolutor (``_resolve_unique_cost_center``):
1. **En vivo, antes de guardar** (``resolve_cost_center_for_items``, whitelisted): el configurador comercial
   lo invoca al incorporar artículos y setea el campo en el formulario, para que la propuesta pueda guardarse.
2. **Al guardar** (``autofill_proposal_cost_center``, hook ``before_validate``): red de seguridad fill-if-empty.
"""

import frappe

# Cadena de precedencia nativa de venta (misma que `erpnext...get_default_cost_center`), sin el fallback a
# la Company: queremos resolver por artículo/familia; "no existe default a nivel item/grupo/marca" = manual.
_NATIVE_DEFAULTS = (
	"erpnext.stock.get_item_details.get_item_defaults",
	"erpnext.stock.get_item_details.get_item_group_defaults",
	"erpnext.stock.get_item_details.get_brand_defaults",
)


def _native_selling_cost_center(item_code: str, company: str) -> str | None:
	"""Primer ``selling_cost_center`` que aporte la precedencia nativa (Item → Item Group → Brand) para la
	Company dada. ``None`` si ninguna fuente define uno."""
	for path in _NATIVE_DEFAULTS:
		data = frappe.get_attr(path)(item_code, company)
		if data and data.get("selling_cost_center"):
			return data.get("selling_cost_center")
	return None


def _resolve_unique_cost_center(company: str | None, item_codes: list) -> str | None:
	"""Centro de costos ÚNICO e inequívoco para un conjunto de artículos, por la precedencia nativa de venta
	y acotado a la Company. Devuelve ``None`` (→ selección manual) si algún artículo no tiene default, si los
	artículos resuelven a centros DISTINTOS, o si un centro pertenece a otra Company."""
	if not company or not item_codes:
		return None
	resolved: set[str] = set()
	for item_code in item_codes:
		if not item_code:
			continue
		cc = _native_selling_cost_center(item_code, company)
		if not cc:
			return None  # artículo sin configuración predeterminada → selección manual
		if frappe.get_cached_value("Cost Center", cc, "company") != company:
			return None  # el default pertenece a otra Company → no aplica, selección manual
		resolved.add(cc)
	return next(iter(resolved)) if len(resolved) == 1 else None


def autofill_proposal_cost_center(doc, method: str | None = None) -> None:
	"""Red de seguridad al guardar (hook ``before_validate``): precarga ``proposal_cost_center`` fill-if-empty.
	No sobrescribe una selección expresa del vendedor. Comparte el resolutor con el endpoint en vivo."""
	if doc.get("proposal_cost_center"):
		return
	item_codes = [it.item_code for it in (doc.get("items") or []) if it.get("item_code")]
	cc = _resolve_unique_cost_center(doc.get("company"), item_codes)
	if cc:
		doc.proposal_cost_center = cc


@frappe.whitelist()
def resolve_cost_center_for_items(company: str, item_codes: str) -> str | None:
	"""Resuelve, EN VIVO y antes de guardar, el centro de costos único para un conjunto de artículos.

	Lo invoca el configurador comercial al incorporar artículos para setear ``proposal_cost_center`` en el
	formulario (el campo es obligatorio y bloquearía el guardado si quedara vacío). Reutiliza exactamente el
	mismo resolutor que la red de seguridad del servidor. ``item_codes`` llega como JSON (lista) desde el
	cliente. Devuelve el nombre del centro de costos o ``None`` (→ el vendedor elige manualmente)."""
	codes = frappe.parse_json(item_codes) if isinstance(item_codes, str) else (item_codes or [])
	return _resolve_unique_cost_center(company, list(codes))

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


# --- Categorías comercializables por Company (ADR-0039, Etapa 6) -----------------------------
# La categoría de cotización es el `Employee Grade`. Proposal Settings declara, por Company, qué
# categorías son COMERCIALIZABLES (child table `commercial_grades`). La **disponibilidad comercial es
# independiente del costo**: una categoría se ofrece en el configurador aunque su costo esté incompleto
# (`incompleta`/`sin_datos`); lo que se bloquea es **formalizar** una propuesta que use una categoría
# comercializable sin costo determinado (no inflar margen con un costo parcial o nulo).


def get_commercial_grades(company: str | None) -> list[str]:
	"""Employee Grades declarados comercializables en Proposal Settings de la Company (orden de captura).
	Sin settings o sin filas → ``[]`` (el configurador no restringe por categoría en ese caso)."""
	if not company or not frappe.db.exists("Proposal Settings", company):
		return []
	return [
		r.grade
		for r in frappe.get_all(
			"Proposal Commercial Grade",
			filters={"parent": company, "parenttype": "Proposal Settings"},
			fields=["grade"],
			order_by="idx asc",
		)
		if r.grade
	]


@frappe.whitelist()
def commercial_grade_options(company: str | None = None) -> list[dict]:
	"""Opciones de categoría para el configurador: cada categoría comercializable con su estado de costo
	(``ok``/``warning``/``incompleta``/``sin_datos``) y si es ``usable``. Ofrece TODAS las comercializables
	(disponibilidad ≠ costo) y marca las no usables para que el vendedor vea el riesgo. Solo lectura; no
	expone importes individuales (solo el estado del costo representativo)."""
	out = []
	for g in get_commercial_grades(company):
		status = (
			frappe.db.get_value("Proposal Cost Matrix", {"company": company, "grade": g}, "status")
			or "sin_datos"
		)
		out.append({"grade": g, "status": status, "usable": status in ("ok", "warning")})
	return out


@frappe.whitelist()
def estimate_service_cost(
	company: str | None = None, activities: str | None = None, conversion_rate: float | None = None
) -> dict:
	"""Estimación AGREGADA (solo presentación) del costo laboral de un servicio profesional, para el panel
	dinámico del configurador: suma ``horas por tarifa de categoria`` (Proposal Cost Matrix, ADR-0039) sobre las
	actividades capturadas. Devuelve únicamente el TOTAL y las horas (no expone tarifas por categoria:
	coherente con ``commercial_grade_options``). Solo lectura: no persiste, no cambia la semántica de captura
	ni el motor económico. ``complete=False`` si alguna categoría con horas no tiene costo representativo.

	La Proposal Cost Matrix expresa la tarifa en la MONEDA BASE de la Company. El total se devuelve en la
	MONEDA DE LA COTIZACIÓN aplicando el ``conversion_rate`` del documento (misma conversión que usa el motor
	económico: base = cotizacion * conversion_rate, por lo que cotizacion = base / conversion_rate). Sin ``conversion_rate``
	válido (p. ej. moneda = base) se asume 1 (sin conversión)."""
	import json as _json

	from erpnext_proposals.erpnext_proposals.utils.cost_matrix import get_category_cost

	rows = _json.loads(activities) if isinstance(activities, str) else (activities or [])
	total_hours = 0.0
	total_cost_base = 0.0
	complete = True
	for a in rows:
		hours = flt(a.get("estimated_hours"))
		total_hours += hours
		grade = a.get("grade")
		rate, _src = get_category_cost(company, grade) if grade else (0.0, "sin_datos")
		if rate:
			total_cost_base += hours * flt(rate)
		elif hours and grade:
			complete = False
	cr = flt(conversion_rate)
	total_cost = (total_cost_base / cr) if cr > 0 else total_cost_base
	return {"total_hours": total_hours, "total_cost": total_cost, "complete": complete}


@frappe.whitelist()
def commercial_grade_query(
	doctype: str | None = None,
	txt: str | None = None,
	searchfield: str | None = None,
	start: int = 0,
	page_len: int = 20,
	filters: dict | None = None,
) -> list:
	"""Link-query para el configurador: restringe ``Employee Grade`` a las categorías COMERCIALIZABLES de la
	Company (``filters.company``). Devuelve [[grade], …] filtrado por ``txt``. Sin company o sin comercializables
	→ lista vacía (el configurador no ofrece categorías no autorizadas)."""
	company = (filters or {}).get("company")
	t = (txt or "").lower()
	return [[g] for g in get_commercial_grades(company) if t in g.lower()]


# --- Catálogos externos registrados (Inc-02) -------------------------------------------------
# Un «catálogo externo» es un Item Group servido por el cotizador propio de otra app (p. ej. el
# Cotizador Microsoft de acti_customs), registrado por el hook OPCIONAL ``proposal_capture_profiles``.
# El núcleo NO conoce catálogos concretos ni depende de ninguna app: sin handlers registrados, estas
# funciones devuelven vacío y el asistente se comporta igual que antes.


def _external_catalog_handlers() -> list[dict]:
	"""Handlers de catálogo externo con ``item_group`` y ``client_handler`` declarados (Inc-02). Son los
	catálogos que se incorporan por su PROPIO cotizador, no ítem por ítem desde el selector convencional."""
	return [h for h in get_capture_profile_handlers() if h.get("item_group") and h.get("client_handler")]


def _external_catalog_group_names() -> set:
	"""Nombres de TODOS los Item Groups cubiertos por algún catálogo externo (el grupo del handler y su
	subárbol). Inc-02: se excluyen del selector comercial convencional; esos ítems se incorporan por su
	cotizador. Sin handlers (p. ej. app sin acti_customs) → conjunto vacío (no excluye nada)."""
	names: set = set()
	for h in _external_catalog_handlers():
		ig = frappe.db.get_value("Item Group", h["item_group"], ["lft", "rgt"], as_dict=True)
		if ig:
			names.update(
				frappe.get_all(
					"Item Group", filters={"lft": [">=", ig.lft], "rgt": ["<=", ig.rgt]}, pluck="name"
				)
			)
	return names


@frappe.whitelist()
def commercial_sales_item_query(
	doctype: str | None = None,
	txt: str | None = None,
	searchfield: str | None = None,
	start: int = 0,
	page_len: int = 20,
	filters: dict | str | None = None,
) -> list:
	"""Link-query del selector «Producto o servicio» del configurador (ADR-0038): Items **vendibles y
	activos** acotados a la **familia TERMINAL elegida** (``filters.item_group``) o, si aún no se eligió
	familia, al **subárbol de la raíz comercial** de la Company (``commercial_root_item_group`` de Proposal
	Settings). **Nunca** devuelve Items fuera de la raíz comercial (sin raíz configurada → lista vacía).
	Mecanismo NATIVO de Frappe (``get_query → query``); reutiliza el mismo selector/diálogo, no agrega
	configuración. Devuelve ``[[item_code, item_name], …]``.

	``filters`` admite **dict** (ruta del Link ``get_query``, que lo entrega ya parseado) **o string JSON**
	(cuando se invoca por ``frappe.call`` con un objeto, que Frappe serializa por HTTP). Se normaliza para
	evitar ``AttributeError: 'str' object has no attribute 'get'``."""
	filters = frappe.parse_json(filters) if isinstance(filters, str) else (filters or {})
	company = filters.get("company")
	item_group = filters.get("item_group")
	item_filters = {"is_sales_item": 1, "disabled": 0}
	# Inc-02: los catálogos externos (p. ej. Microsoft) se incorporan por su propio cotizador; se excluyen
	# del selector convencional tanto en la navegación por familia como en la búsqueda directa.
	ext_groups = _external_catalog_group_names()
	if item_group:
		# Inc-01: familia elegida → Items de la familia Y de sus descendientes (subárbol), no solo la terminal.
		ig = frappe.db.get_value("Item Group", item_group, ["lft", "rgt"], as_dict=True)
		if ig:
			subtree = frappe.get_all(
				"Item Group", filters={"lft": [">=", ig.lft], "rgt": ["<=", ig.rgt]}, pluck="name"
			)
			subtree = [s for s in subtree if s not in ext_groups]  # Inc-02
			item_filters["item_group"] = ["in", subtree or ["__none__"]]
		else:
			item_filters["item_group"] = item_group
	else:
		root = commercial_root_item_group(company)
		if not root:
			return []  # sin raíz comercial no se acota: no ofrecer Items (evita todo el sistema)
		rg = frappe.db.get_value("Item Group", root, ["lft", "rgt"], as_dict=True)
		if not rg:
			return []
		subtree = frappe.get_all(
			"Item Group", filters={"lft": [">=", rg.lft], "rgt": ["<=", rg.rgt]}, pluck="name"
		)
		subtree = [s for s in subtree if s not in ext_groups]  # Inc-02
		item_filters["item_group"] = ["in", subtree or ["__none__"]]
	or_filters = None
	if txt:
		like = f"%{txt}%"
		or_filters = {"name": ["like", like], "item_name": ["like", like]}
	rows = frappe.get_all(
		"Item",
		filters=item_filters,
		or_filters=or_filters,
		fields=["name", "item_name"],
		order_by="item_name asc",
		start=int(start or 0),
		page_length=int(page_len or 20),
	)
	return [[r.name, r.item_name] for r in rows]


@frappe.whitelist()
def commercial_families(company: str | None = None) -> list:
	"""Familias comerciales del asistente (Inc-01): Item Groups **inmediatamente inferiores** a la raíz
	comercial (`parent_item_group == commercial_root_item_group` de Proposal Settings) con **al menos un Item
	vendible y activo en su SUBÁRBOL** (la familia o cualquiera de sus descendientes). Al elegir una, el
	selector lista los Items de la familia y de todos sus descendientes (ver ``commercial_sales_item_query``),
	conservando la clasificación real de cada Item. Solo lectura; no agrega configuración. Sin raíz → ``[]``.

	Inc-02: los **catálogos externos** registrados (p. ej. Cotizador Microsoft, vía el hook opcional
	``proposal_capture_profiles``) se presentan como una tarjeta propia (``external=1`` + ``client_handler``).
	Al elegirla el asistente abre su cotizador en vez de listar SKU individualmente, y sus Items se EXCLUYEN
	del conteo convencional de las familias (se incorporan por el cotizador, no ítem por ítem). Sin handlers
	registrados → comportamiento idéntico a Inc-01.

	Devuelve ``[{name, label, count}]`` (+ ``external``/``client_handler`` en las tarjetas de catálogo externo),
	con las familias convencionales ordenadas por `lft` y los catálogos externos al final."""
	root = commercial_root_item_group(company)
	if not root:
		return []
	ext_groups = _external_catalog_group_names()
	children = frappe.get_all(
		"Item Group",
		filters={"parent_item_group": root},
		fields=["name", "lft", "rgt"],
		order_by="lft asc",
		limit_page_length=0,
	)
	out = []
	for g in children:
		subtree = frappe.get_all(
			"Item Group", filters={"lft": [">=", g.lft], "rgt": ["<=", g.rgt]}, pluck="name"
		)
		conv = [s for s in subtree if s not in ext_groups]  # Inc-02: no contar ítems de catálogos externos
		count = frappe.db.count(
			"Item", {"item_group": ["in", conv or ["__none__"]], "is_sales_item": 1, "disabled": 0}
		)
		if count:
			out.append({"name": g.name, "label": g.name, "count": count})
	# Inc-02: tarjeta por catálogo externo registrado cuyo Item Group esté DENTRO de la raíz comercial.
	rg = frappe.db.get_value("Item Group", root, ["lft", "rgt"], as_dict=True)
	for h in _external_catalog_handlers():
		node = frappe.db.get_value("Item Group", h["item_group"], ["lft", "rgt"], as_dict=True)
		if not (rg and node and rg.lft <= node.lft and node.rgt <= rg.rgt):
			continue  # catálogo externo fuera de la raíz comercial de esta Company
		sub = frappe.get_all(
			"Item Group", filters={"lft": [">=", node.lft], "rgt": ["<=", node.rgt]}, pluck="name"
		)
		count = frappe.db.count(
			"Item", {"item_group": ["in", sub or ["__none__"]], "is_sales_item": 1, "disabled": 0}
		)
		out.append(
			{
				"name": h["item_group"],
				"label": h.get("label") or h["item_group"],
				"count": count,
				"external": 1,
				"client_handler": h["client_handler"],
			}
		)
	return out


def commercial_grade_cost_issues(company: str | None, grades) -> list[tuple]:
	"""``(grade, status)`` de las categorías **comercializables** presentes en ``grades`` cuyo costo NO es
	usable (``incompleta``/``sin_datos``/ausente). Base del bloqueo de formalización. Las categorías no
	comercializables y las usables no generan incidencia."""
	commercializable = set(get_commercial_grades(company))
	issues = []
	for g in dict.fromkeys(grades or []):  # únicas, preserva orden
		if g and g in commercializable:
			status = frappe.db.get_value("Proposal Cost Matrix", {"company": company, "grade": g}, "status")
			if status not in ("ok", "warning"):
				issues.append((g, status or "sin_datos"))
	return issues


def assert_commercial_grades_resolvable(company: str | None, grades) -> None:
	"""Bloquea la formalización si alguna categoría comercializable en uso no tiene costo determinado.
	No expone importes. Se invoca desde la validación de formalización de la propuesta (ADR-0039)."""
	issues = commercial_grade_cost_issues(company, grades)
	if issues:
		frappe.throw(
			_("No se puede formalizar: categorías comercializables sin costo determinado:")
			+ "\n"
			+ "\n".join(_("Categoría '{0}': {1}").format(g, s) for g, s in issues),
			title=_("Costo de categoría requerido"),
		)


def _item_group_chain_nearest_first(item_group: str | None) -> list[str]:
	"""Cadena de herencia de un Item Group ordenada de MÁS ESPECÍFICO a MÁS GENERAL: el grupo directo, luego
	su padre, su abuelo… hasta la raíz (nested set lft/rgt; ``order_by lft desc`` = el propio nodo tiene el mayor
	``lft`` de su cadena de ancestros). Inc-05: una plantilla asignada a un grupo aplica a ese grupo y a todos sus
	descendientes; la PRECEDENCIA es grupo directo > ancestro más cercano > … > raíz."""
	if not item_group:
		return []
	node = frappe.db.get_value("Item Group", item_group, ["lft", "rgt"], as_dict=True)
	if not node:
		return []
	return frappe.get_all(
		"Item Group",
		filters={"lft": ["<=", node.lft], "rgt": [">=", node.rgt]},
		order_by="lft desc",
		pluck="name",
	)


def _enabled_templates_for(field: str, value: str) -> list[str]:
	"""Proposal Templates HABILITADAS que declaran ``<field> == value`` en ``template_items`` (field ∈
	{``item``, ``item_group``}). Excluye deshabilitadas (Punto 4) y deduplica. Devuelve lista ordenada."""
	names = {
		r.parent
		for r in frappe.get_all(
			"Proposal Template Item",
			filters={field: value, "parenttype": "Proposal Template"},
			fields=["parent"],
			distinct=True,
		)
	}
	if not names:
		return []
	enabled = set(
		frappe.get_all("Proposal Template", filters={"name": ["in", list(names)], "enabled": 1}, pluck="name")
	)
	return sorted(n for n in names if n in enabled)


@frappe.whitelist()
def templates_for_item(item_code: str | None = None) -> list[str]:
	"""Proposal Templates sugeridas para un Item, por PRECEDENCIA de nivel (Inc-05), sobre la única tabla de
	configuración ``Proposal Template.template_items``:

	1. **Item** (asignación directa — compatibilidad con las asignaciones históricas, que solo usan ``item``).
	2. **Item Group directo** del Item.
	3. **Ancestro más cercano**, subiendo por el árbol hasta la raíz.

	Devuelve las plantillas HABILITADAS del **primer nivel** que tenga alguna coincidencia y se detiene ahí
	(un nivel más específico OCULTA a los más generales). Si en ese nivel hay **varias**, se devuelven todas para
	que el vendedor elija; si hay **una**, se auto-selecciona. Solo lectura; NO impone ni sobrescribe la plantilla
	ya elegida (eso lo decide el cliente). Deshabilitadas excluidas (Punto 4): si un nivel solo tiene plantillas
	deshabilitadas, se continúa al siguiente nivel."""
	if not item_code:
		return []
	# Nivel 1: Item (máxima especificidad; asignaciones históricas).
	by_item = _enabled_templates_for("item", item_code)
	if by_item:
		return by_item
	# Niveles 2..n: grupo directo → ancestros (más cercano primero); el primer nivel con match gana.
	for group in _item_group_chain_nearest_first(frappe.db.get_value("Item", item_code, "item_group")):
		by_group = _enabled_templates_for("item_group", group)
		if by_group:
			return by_group
	return []


@frappe.whitelist()
def suggest_template_for_items(item_codes: str | list | None = None) -> str:
	"""Plantilla ÚNICA e inequívoca para un CONJUNTO de artículos, aplicando a la plantilla el MISMO criterio
	que ``resolve_cost_center_for_items`` aplica al centro de costos: si **todos** los artículos convergen en una
	**única** plantilla candidata → se devuelve para auto-selección; si convergen en más de una, o algún artículo
	no tiene plantilla asignada, o no hay consenso → ``""`` (el vendedor la elige manualmente).

	Reutiliza ``templates_for_item`` (precedencia Item→Item Group→ancestro, Inc-05) por artículo y toma la
	**intersección** de sus candidatas: una plantilla común a todos. No introduce reglas nuevas ni tablas: es el
	agregador «único-o-manual» espejo del de centro de costos, invocado en vivo por el configurador antes de
	guardar. Devuelve el nombre de la plantilla o cadena vacía."""
	codes = frappe.parse_json(item_codes) if isinstance(item_codes, str) else (item_codes or [])
	codes = [c for c in codes if c]
	if not codes:
		return ""
	common: set[str] | None = None
	for code in codes:
		tpls = set(templates_for_item(code))
		if not tpls:
			return ""  # un artículo sin plantilla asignada → indeterminado → selección manual
		common = tpls if common is None else (common & tpls)
		if not common:
			return ""  # sin plantilla común a todos → indeterminado → selección manual
	return next(iter(common)) if common and len(common) == 1 else ""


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


@frappe.whitelist()
def external_cost_preview(
	item_code: str | None = None,
	qty: float | str | None = 1,
	company: str | None = None,
	transaction_date: str | None = None,
	uom: str | None = None,
) -> dict:
	"""Costo externo de REFERENCIA (solo lectura) para el configurador comercial (insumos externos).

	NO introduce cálculo, resolutor ni conversión nueva: delega en ``resolve_external_cost`` —el resolutor
	ÚNICO del motor económico— con los MISMOS argumentos que usa la evaluación económica (UOM = ``stock_uom``
	del Item como en ``required_items``; ``transaction_date`` y Company de la cotización; SIN ``target_currency``
	→ moneda base/normalizada, idéntica a economics). El total es ``unit * qty`` (no es un cálculo económico).
	No persiste nada ni crea Item Prices. Devuelve ``{}`` si no hay Item."""
	from erpnext_proposals.erpnext_proposals.utils.item_cost import resolve_external_cost

	if not item_code:
		return {}
	company = company or frappe.defaults.get_global_default("company")
	txn = transaction_date or frappe.utils.today()
	uom = uom or frappe.db.get_value("Item", item_code, "stock_uom")
	ec = resolve_external_cost(item_code, uom, txn, company)
	q = flt(qty) or 1
	unit = flt(ec.amount)
	return {
		"unit": unit,
		"total": unit * q,
		"currency": ec.normalized_currency,
		"source": ec.source,
	}


# --- Selector gráfico de Item Groups para insumos externos (navegación de la jerarquía NATIVA) ---------
# Etiqueta (Tag nativa de Frappe) convenida para marcar grupos FINALES recomendados. La asigna el
# responsable del catálogo por la GUI (sidebar de Tags); es config COMPARTIDA (tag a nivel documento) y
# respeta permisos. No usa Custom Fields, child tables, localStorage ni catálogos paralelos.
PROPOSAL_RECOMMENDED_TAG = "Recomendado-Propuestas"


@frappe.whitelist()
def external_classification_root(company: str | None = None) -> str:
	"""Raíz del selector de insumos externos: Proposal Settings.external_classification_root_item_group de la
	Company; si no hay, «All Item Groups»."""
	root = None
	if company and frappe.db.exists("Proposal Settings", company):
		root = frappe.db.get_value("Proposal Settings", company, "external_classification_root_item_group")
	return root or "All Item Groups"


@frappe.whitelist()
def item_group_children(parent: str | None = None, company: str | None = None) -> dict:
	"""Hijos de un Item Group para el selector gráfico (jerarquía NATIVA, sin nombres/niveles hardcodeados).
	`parent` vacío → raíz configurada. Respeta permisos (get_list). Incluye la descripción de ayuda
	(``proposal_group_hint``) y, para grupos finales, el nº de ítems comprables. Devuelve también si `parent`
	es la raíz (para que el cliente muestre u oculte «Recomendados» y el botón de regreso)."""
	root = external_classification_root(company)
	node = parent or root
	children = frappe.get_list(
		"Item Group",
		filters={"parent_item_group": node},
		fields=["name", "is_group", "proposal_group_hint"],
		order_by="is_group desc, name asc",
		limit_page_length=0,
	)
	out = []
	for c in children:
		count = (
			0
			if c.is_group
			else frappe.db.count("Item", {"item_group": c.name, "is_purchase_item": 1, "disabled": 0})
		)
		out.append(
			{"name": c.name, "is_group": c.is_group, "hint": c.proposal_group_hint or "", "count": count}
		)
	return {"root": root, "parent": node, "is_root": node == root, "children": out}


@frappe.whitelist()
def recommended_item_groups(company: str | None = None) -> list:
	"""Grupos FINALES (is_group=0) recomendados: dentro del subárbol de la raíz configurada y etiquetados con
	la Tag nativa convenida (``PROPOSAL_RECOMMENDED_TAG``). Config compartida y administrable por GUI (Tags),
	respeta permisos. Sin recomendados → ``[]``."""
	root = external_classification_root(company)
	rg = frappe.db.get_value("Item Group", root, ["lft", "rgt"], as_dict=True)
	if not rg:
		return []
	rows = frappe.get_list(
		"Item Group",
		filters={
			"is_group": 0,
			"lft": [">=", rg.lft],
			"rgt": ["<=", rg.rgt],
			"_user_tags": ["like", f"%{PROPOSAL_RECOMMENDED_TAG}%"],
		},
		fields=["name", "proposal_group_hint"],
		order_by="name asc",
		limit_page_length=0,
	)
	return [{"name": r.name, "hint": r.proposal_group_hint or ""} for r in rows]


# --- Nomenclatura definitiva de productos del configurador de insumos externos -----------------------
# Palabras de enlace que NO aportan al prefijo (se eliminan al derivarlo del nombre del Item Group).
_PREFIX_STOPWORDS = frozenset(
	{"DE", "Y", "E", "LA", "EL", "LOS", "LAS", "PARA", "CON", "A", "DEL", "EN", "POR", "U", "O"}
)


def proposal_item_code_prefix(item_group: str | None) -> str:
	"""Prefijo DETERMINISTA derivado del nombre del Item Group (sin tabla de mapeo ni campo de prefijo):
	normaliza a mayúsculas sin acentos ni caracteres especiales, elimina palabras de enlace, toma las 3
	primeras letras de cada palabra significativa y limita a 9 caracteres. Ej.: «Equipos de Cómputo» →
	`EQUCOM`. Si dos grupos derivan el mismo prefijo COMPARTEN serie (es el comportamiento natural de
	``make_autoname``/``tabSeries``), lo cual es aceptable: el Item Group ya identifica el grupo."""
	import re
	import unicodedata

	name = (
		(frappe.db.get_value("Item Group", item_group, "item_group_name") or item_group or "")
		if item_group
		else ""
	)
	norm = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii").upper()
	words = [w for w in re.split(r"[^A-Z0-9]+", norm) if w and w not in _PREFIX_STOPWORDS]
	return ("".join(w[:3] for w in words)[:9]) or "ITEM"


def item_before_insert_autoname(doc, method=None) -> None:
	"""`before_insert` de Item: genera el ``item_code`` DEFINITIVO al guardar un producto creado SIN código
	(flujo del configurador de insumos externos). Prefijo del Item Group (``proposal_item_code_prefix``) +
	consecutivo nativo de 4 dígitos (``make_autoname`` → ``tabSeries``, atómico y único ante concurrencia).

	Solo actúa si ``item_code`` viene VACÍO: en un sitio con ``item_naming_by='Item Code'`` eso únicamente
	ocurre en este flujo, por lo que NO toca Microsoft NCE (que fija su ``item_code`` explícito) ni productos
	existentes. Corre ANTES de ``autoname`` (que hará ``name = item_code``). El consecutivo se consume solo al
	guardar (no en la navegación ni al cancelar)."""
	if doc.get("item_code") or not doc.get("item_group"):
		return
	from frappe.model.naming import make_autoname

	prefix = proposal_item_code_prefix(doc.get("item_group"))
	code = make_autoname(prefix + "-.####")
	# Colisión con un código PREEXISTENTE (p. ej. importado fuera de la serie): avanzar el consecutivo nativo
	# hasta obtener uno libre. `make_autoname`/`tabSeries` ya es atómico ante concurrencia; este guard cubre
	# choques con nombres previos sin recurrir a hashes ni a búsquedas de máximo.
	guard = 0
	while frappe.db.exists("Item", code) and guard < 1000:
		code = make_autoname(prefix + "-.####")
		guard += 1
	doc.item_code = code

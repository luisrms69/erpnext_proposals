import json

import frappe
from frappe import _
from frappe.utils import cint, flt

# Excepciones de json.loads (ValueError incluye JSONDecodeError; TypeError si el valor no es str/bytes).
# Constante nombrada para evitar la tupla literal en el `except`, cuya forma con/sin paréntesis es
# inestable entre versiones de ruff-format (mismo patrón que utils/printing._JSON_ERRORS).
_JSON_ERRORS = (ValueError, TypeError)


def on_quotation_before_insert(doc, method=None):
	"""
	Last line of defense for Quotation creation.
	proposal_group is a required Data field — user enters their CRM deal ID.
	"""
	from erpnext_proposals.erpnext_proposals.utils.proposal_versioning import (
		_next_version,
		_validate_previous_proposal_basic,
		_validate_previous_proposal_under_lock,
		_validate_proposal_version_sequential,
		assert_single_live_proposal_for_group,
	)

	# Issue #17: si la Quotation se creó desde Frappe CRM (campo `crm_deal`) y no se capturó un
	# `proposal_group` manual, se usa el Deal como grupo — copia exacta, sin prefijos ni
	# transformaciones. `doc.get(...)` es seguro en sitios sin el campo `crm_deal` (CRM no instalado).
	if not doc.get("proposal_group") and doc.get("crm_deal"):
		doc.proposal_group = doc.get("crm_deal")

	# Namespace reservado -ADD-NN (fail-closed): una Quotation normal creada manualmente no puede
	# introducir un grupo de addenda. Solo lo permiten los flujos autorizados (creación de addenda /
	# versionado que conserva el grupo), señalados por flags transitorios. Semántica centralizada en
	# utils.addendum — proposal_group sigue siendo opaco para el resto de la app.
	from erpnext_proposals.erpnext_proposals.utils.addendum import assert_group_not_reserved

	assert_group_not_reserved(doc)

	has_previous = bool(getattr(doc, "previous_proposal", None))
	has_group = bool(getattr(doc, "proposal_group", None))

	if has_previous:
		# ── Path 2: Versioning — controlled flow only ───────────────────
		if not doc.flags.get("from_proposal_versioning"):
			frappe.throw(
				_(
					"Las versiones de propuesta deben crearse usando la acción "
					"'Crear nueva versión de propuesta'. "
					"No se permite crear versiones directamente."
				)
			)
		_validate_previous_proposal_basic(doc)
		_validate_previous_proposal_under_lock(doc)
		assert_single_live_proposal_for_group(doc.proposal_group)
		_validate_proposal_version_sequential(doc)

	elif has_group:
		# ── Path 3: New quotation with explicit proposal_group ──────────
		assert_single_live_proposal_for_group(doc.proposal_group)
		if not getattr(doc, "proposal_version", None):
			doc.set("proposal_version", int(_next_version(doc.proposal_group) or 1))

	else:
		frappe.throw(
			_(
				"El campo 'Grupo de propuesta' es obligatorio. "
				"Ingresa el ID del deal de tu CRM (HubSpot, Salesforce, etc.)."
			)
		)


def _reconcile_component_parent_links(doc, method=None):
	"""Reconcilia los enlaces de componentes al renglón vendido usando el MAPA NATIVO de Frappe
	`localname → name`. En el flujo real de guardado (`frappe/desk/form/save.py: set_local_name`), cada fila
	NUEVA (`__islocal`) conserva su nombre de cliente en `localname` y recibe el `name` DEFINITIVO antes de
	`validate`. El configurador estampa `source_row`/`source_item_row` con ese nombre de cliente; aquí, en
	nuestra validación existente, se traduce al `name` definitivo del Quotation Item padre.

	Sin identificador/campo propio, sin inferencia por orden ni por item_code: coincidencia EXACTA de
	`localname`. Inequívoco con item_code repetido (cada renglón tiene su propio `localname`). Enlaces ya
	definitivos (sin `localname`, p. ej. edición sobre renglón guardado) se respetan; filas sin `localname`
	coincidente (insumo independiente, línea sin componentes) quedan intactas."""
	if doc.docstatus != 0:
		return
	name_by_local = {}
	for it in doc.get("items") or []:
		ln = it.get("localname")
		if ln and it.name and ln != it.name:
			name_by_local[ln] = it.name
	if not name_by_local:
		return
	for s in doc.get("quotation_scope_items") or []:
		if s.get("source_row") in name_by_local:
			s.source_row = name_by_local[s.source_row]
	for r in doc.get("required_items") or []:
		if r.get("source_item_row") in name_by_local:
			r.source_item_row = name_by_local[r.source_item_row]


def on_quotation_validate(doc, method=None):
	# Assign proposal_version = 1 when not set and not a new version created by create_new_proposal_version.
	# Uses validate (not before_insert) because validate is confirmed to run in web context.
	if not doc.get("proposal_version") and not doc.get("previous_proposal"):
		doc.proposal_version = 1
	# UX "Contenido de propuesta": el usuario reordena las secciones por arrastre libre (idx). `sequence` es
	# el orden SEMÁNTICO (con el landmark 500 del bloque de Items del PF) y se reasigna por PUNTO MEDIO entre
	# vecinos desde el orden visual, SIN exponerse al usuario; un drag puede cruzar la frontera 500. Corre en
	# TODO guardado en Borrador (antes de los early-return), para capturar reordenes aunque no se regenere
	# el alcance.
	_sync_proposal_section_sequence(doc)
	# Plazo contractual = CONSECUENCIA DERIVADA de los compromisos (ADR-0041, supersede Alt 4): se RECALCULA
	# en cada guardado en Borrador = mayor compromiso contractual EFECTIVO de los componentes, y el campo es
	# read-only (el usuario ya no lo captura). DESPUÉS de materializar las condiciones — ver
	# `_derive_contract_term` más abajo. En documentos formalizados NO se toca (preserva lo materializado).
	# Fase 2B: precargar plazo/tasa de financiamiento al ACTIVAR el financiamiento (transición 0→1).
	_default_financing(doc)
	# Banderas de alcance: una fila no puede ser vendible E interna a la vez.
	_validate_internal_cost_flags(doc)
	# Trazabilidad de componentes (patrón nativo Packed Item / make_packing_list): fija en `validate` los
	# enlaces source_row/source_item_row al `name` DEFINITIVO del Quotation Item padre, reutilizando los
	# campos existentes (sin identificador propio). Ver _reconcile_component_parent_links.
	_reconcile_component_parent_links(doc)
	# Punto 13 (backstop de servidor): en cada BOLSA DE HORAS, las horas asignadas a perfiles profesionales
	# no pueden superar las horas comercializadas. Corre ANTES de los early-returns de generación de alcance
	# para aplicar en cualquier guardado/edición. Complementa (no reemplaza) la validación del configurador.
	_validate_hours_bundle_allocation(doc)
	# Print Format comercial: al aplicar/cambiar la plantilla (o si el override está vacío), poblar
	# `proposal_print_format` con el formato de la Proposal Template. Luego validar (Caso F).
	from erpnext_proposals.erpnext_proposals.utils.print_format import (
		assert_assignable_print_format,
		materialize_proposal_print_format,
		materialize_sow_print_format,
		sync_letter_head_from_template,
		sync_proposal_print_format_from_template,
	)

	sync_proposal_print_format_from_template(doc)
	# Letter Head dedicado: la plantilla puede fijar `letter_head`; se copia al campo NATIVO de la
	# Quotation para que la selección sea EXPLÍCITA por nombre e independiente del default del sitio.
	sync_letter_head_from_template(doc)
	# Change-aware: solo bloquea ADOPTAR un formato no elegible; una propuesta que ya referencia un
	# formato luego deshabilitado (sin cambiarlo) NO se invalida retroactivamente.
	assert_assignable_print_format(doc, "proposal_print_format")
	# B8/B9: materializa los Print Formats efectivos (comercial y SOW) en campos normales durante Draft,
	# de modo que queden guardados antes del Submit e inmutables por docstatus. El freeze ya no los congela.
	materialize_proposal_print_format(doc)
	materialize_sow_print_format(doc)
	# Versionado: las filas de `quotation_scope_items` heredadas llegan SIN `source_row` (el versionado lo
	# excluye para no arrastrar names obsoletos de la versión anterior). Re-vincularlas a la fila origen
	# ACTUAL del mismo item_code DEBE correr ANTES de los guards que omiten la generación — es el único punto
	# donde se corrige. Sin esto, una propuesta V2+ al llegar a «Ganada» falla al crear el Project porque
	# `_item_parent_task` recibe `source_row=None` (MandatoryError: subject).
	_relink_inherited_scope_source_rows(doc)
	# Skip scope generation when creating a new version (scope already copied)
	if doc.flags.get("skip_scope_generation"):
		return
	# Structural guard: if this is a new version with scope already copied, skip regeneration
	if doc.get("previous_proposal") and doc.quotation_scope_items:
		return
	# Protect proposal_group: immutable once proposal_version is assigned
	if not doc.is_new() and doc.has_value_changed("proposal_group"):
		if int(doc.proposal_version or 0) >= 1:
			frappe.throw(
				_("El Grupo de propuesta no puede modificarse una vez que la versión ha sido asignada.")
			)
	if not doc.proposal_template:
		return
	# Copia el contenido general del Item a las líneas nativas Quotation Item (congelado): el PDF y las
	# versiones usan la copia, no el Item maestro. Solo en Borrador y generación (no en versiones).
	_copy_item_proposal_fields(doc)
	# Sections narrativas MATERIALIZADAS: se copian del Template a `proposal_sections` (child) solo si la
	# tabla aún está vacía (generación inicial en Borrador). Un guardado normal no reconstruye ni consulta
	# maestros; cambios posteriores en Proposal Template/Section NO se propagan (reaplicar es explícito).
	_materialize_proposal_sections(doc)
	# Fase 1 bis: precargar Items requeridos configurados por los Items vendidos nuevos, ANTES de generar
	# el alcance, para que sus Scope Items entren en la misma pasada.
	_autoload_required_items(doc)
	# Registro centralizado de adquisiciones: espejo de abastecimiento de los productos vendidos comprables
	# (sold_mirror). No aporta costo económico ni genera MR; se sincroniza (upsert/borrado) en cada guardado.
	_sync_sold_mirror_required_items(doc)
	# Las filas de `required_items` agregadas por `_autoload_required_items` en ESTE mismo `validate`
	# aún no tienen `name` (Frappe nombra los children en `set_name_in_children`, que corre ANTES de
	# `validate`). Sin name, `_generate_scope_items` grabaría `source_row=NULL` y rompería la identidad por
	# ocurrencia `(source_row, scope_item)`. Asignar el name nativo AHORA, antes de materializar.
	_assign_pending_required_item_names(doc)
	_generate_scope_items(doc)
	# ADR-0039: validación server-side de los cambios de CATEGORÍA (grade) editados en el grid de actividades
	# (inmutabilidad de formalizados + categoría comercializable), antes de materializar. No depende del JS.
	_validate_scope_grade_changes(doc)
	# Economía materializada en Draft (patrón nativo): tarifas laborales, costos externos y comportamiento
	# económico se resuelven y persisten en las filas AÚN NO materializadas. Un guardado normal no recalcula
	# ni consulta masters; cambios posteriores NO se propagan (reaplicar es explícito vía resync). Excepción
	# ADR-0039: una fila cuya CATEGORÍA cambió en este guardado SÍ se re-materializa (ver _materialize_costing_rates).
	_materialize_economics(doc)
	# ADR-0041: DERIVAR el plazo contractual = mayor compromiso efectivo de los componentes, ya con los
	# compromisos materializados. Se recalcula en cada guardado en Borrador (read-only para el usuario).
	_derive_contract_term(doc)
	# Título comercial de la propuesta: VALOR INICIAL (solo si está vacío), sugerido desde la clasificación
	# existente (Item Group de los vendidos, con respaldo en el Proposal Template). Nunca sobrescribe un
	# título capturado/editado por el usuario. Respaldo server-side del prellenado del formulario (cubre API).
	_seed_proposal_title(doc)


def _validate_internal_cost_flags(doc) -> None:
	"""Combinación inválida: include_in_proposal=1 e is_internal_cost_task=1.

	Una fila del alcance es vendible (visible al cliente) O trabajo interno de costo, nunca ambas.
	"""
	for row in doc.quotation_scope_items or []:
		if row.get("include_in_proposal") and row.get("is_internal_cost_task"):
			frappe.throw(
				_(
					"Fila de alcance '{0}': no puede estar marcada como 'Include in Proposal' y "
					"'Tarea interna de costo' a la vez. Una actividad es vendible o interna, no ambas."
				).format(row.title or row.code or row.scope_item)
			)


def _bolsa_hours_map(doc) -> dict:
	"""Para cada BOLSA DE HORAS del documento: ``{item_code: {"com": horas comercializadas (qty de la
	línea), "asg": horas asignadas a PERFILES profesionales}}``. Excluye PMO y demás actividades internas de
	soporte (``is_internal_cost_task``). ``{}`` si no hay bolsas."""
	from erpnext_proposals.erpnext_proposals.utils import configurator as cfg

	company = doc.get("company")
	com: dict = {}
	for it in doc.get("items") or []:
		if cfg.resolve_capture_profile(item_code=it.item_code, company=company) == cfg.PROFILE_HOURS:
			com[it.item_code] = com.get(it.item_code, 0.0) + flt(it.qty)
	if not com:
		return {}
	asg = dict.fromkeys(com, 0.0)
	for s in doc.get("quotation_scope_items") or []:
		if s.get("is_internal_cost_task"):
			continue
		if s.item_code in com:
			asg[s.item_code] += flt(s.get("estimated_hours"))
	return {k: {"com": com[k], "asg": asg[k]} for k in com}


def _validate_hours_bundle_allocation(doc) -> None:
	"""Punto 13 — regla de negocio (backstop de servidor): en cada BOLSA DE HORAS, la suma de horas asignadas
	a los PERFILES profesionales (Quotation Scope Items NO internos) debe ser **EXACTAMENTE IGUAL** a las horas
	COMERCIALIZADAS (``qty`` de la línea): ni excedente ni faltante. Se EXCLUYEN PMO y demás actividades
	internas de soporte. Independiente del mecanismo de captura/edición; complementa (no reemplaza) la
	validación del configurador. No toca el motor económico ni agrega campos.

	Grandfather: NO rompe cotizaciones preexistentes cuyo desajuste YA existía y NO cambió en este guardado;
	solo bloquea cuando la bolsa es nueva o sus horas (comercializadas/asignadas) cambian en este guardado.
	"""
	cur = _bolsa_hours_map(doc)
	if not cur:
		return
	prior: dict = {}
	if not doc.is_new():
		before = doc.get_doc_before_save()
		if before:
			prior = _bolsa_hours_map(before)

	for item_code, d in cur.items():
		com, asg = flt(d["com"]), flt(d["asg"])
		if abs(asg - com) < 0.001:
			continue  # exactamente igual → cumple
		p = prior.get(item_code)
		if p and abs(flt(p["com"]) - com) < 0.001 and abs(flt(p["asg"]) - asg) < 0.001:
			continue  # desajuste preexistente sin cambios → grandfather (no romper existente)
		diff = asg - com
		detalle = (
			_("Excedente: {0} horas.").format(round(diff, 2))
			if diff > 0
			else _("Faltante: {0} horas.").format(round(-diff, 2))
		)
		frappe.throw(
			_(
				"Bolsa de horas «{0}»: las horas asignadas a los perfiles ({1}) deben ser EXACTAMENTE "
				"iguales a las comercializadas ({2}). {3} Ajuste la composición de perfiles."
			).format(item_code, round(asg, 2), round(com, 2), detalle)
		)


def on_quotation_before_update_after_submit(doc, method=None):
	"""Block Update Items on submitted proposals — changes must go through a new version.

	Workflow state transitions also trigger this hook, so we only block
	when workflow_state has NOT changed (i.e. not a workflow action).
	"""
	if not doc.proposal_group:
		return
	if doc.has_value_changed("workflow_state"):
		return
	frappe.throw(
		_(
			"No se permite modificar una propuesta enviada a revisión. "
			"Para realizar cambios, crea una nueva versión desde la propuesta rechazada."
		)
	)


def on_quotation_before_submit(doc, method=None):
	"""Gate de formalización: exige que la economía esté MATERIALIZADA antes del Submit.

	El flujo nuevo ya no congela nada en el submit (narrativa/economía/Print Format se materializan en
	Draft e inmutan por docstatus). Como defensa en profundidad, si algo quedó sin materializar
	(bug/regresión), el submit FALLA — una propuesta formal nunca resuelve desde datos vivos.
	"""
	assert_economic_snapshot_complete(doc)


def on_quotation_on_submit(doc, method=None):
	"""Genera los PDF oficiales de la propuesta DESPUÉS de que Frappe persista ``docstatus=1`` (la
	formalización Borrador→En Revisión es el único submit 0→1). Antes se generaban en ``validate``, cuando
	el re-fetch de la evaluación económica aún leía ``docstatus=0`` de la BD y marcaba el documento OFICIAL
	como «Borrador». En ``on_submit`` el estado congelado ya está comprometido (``is_frozen=True`` → snapshot
	congelado), de modo que el PDF oficial se renderiza como documento FORMALIZADO. No bloqueante (ver
	``attach_proposal_pdfs``). Se limita a la formalización (``workflow_state == 'En Revision'``)."""
	if doc.get("workflow_state") == "En Revision":
		attach_proposal_pdfs(doc)


def _dependency_codes_map(scope_item_names: list) -> dict:
	"""Devuelve {scope_item_name: json_de_codigos_predecesores} para congelar en la Quotation.

	Los predecesores son otros Scope Items (el Link `depends_on` == su código estable, porque
	Scope Item se nombra por `code`). El JSON es una lista ordenada de códigos; ausencia de
	dependencias → ``"[]"``. Una consulta única sobre la child table del catálogo.
	"""
	names = list({n for n in (scope_item_names or []) if n})
	result = {n: [] for n in names}
	if not names:
		return {}
	rows = frappe.get_all(
		"Scope Item Dependency",
		filters={
			"parenttype": "Scope Item",
			"parentfield": "depends_on_scope_items",
			"parent": ["in", names],
		},
		fields=["parent", "depends_on"],
	)
	for r in rows:
		if r.depends_on:
			result[r.parent].append(r.depends_on)
	return {n: json.dumps(sorted(codes), ensure_ascii=False) for n, codes in result.items()}


_SCOPE_GEN_FIELDS = (
	"name",
	"sequence",
	"code",
	"title",
	"description",
	"deliverable",
	"phase",
	"default_designation",
	"default_grade",
	"estimated_hours",
	"quantity_mode",
	"visible_in_proposal",
	"is_internal_cost_task",
	"planned_start_offset_days",
	"moment",
	"planned_duration_days",
	"is_milestone",
)


def _proposal_settings(company: str | None):
	"""Proposal Settings **de la Company** dada (ADR-0017, Fase 1 bis). Separación estricta por Company:
	sin fallback global. Devuelve el doc cacheado por request o ``None`` si esa Company no tiene settings."""
	if not company:
		return None
	name = frappe.db.get_value("Proposal Settings", {"company": company}, "name")
	if not name:
		return None
	return frappe.get_cached_doc("Proposal Settings", name)


def _configured_required_items(item_code: str, company: str | None) -> list:
	"""Items requeridos configurados para un Item vendido, por el Proposal Settings de la Company
	(ADR-0017, Fase 1 bis). Precedencia: regla específica de Item; si no hay, regla de su Item Group
	inmediato; si tampoco, la regla del Item Group ANCESTRO configurado más cercano (herencia por la cadena
	de grupos, igual que el perfil de captura — Inc-05). Se devuelven las reglas del PRIMER nivel que
	resuelve; no se mezclan niveles. Solo PRECARGA (la propuesta manda después).

	Devuelve dicts ``{item, quantity_mode, base_qty}`` (ADR-0038): el modo de cantidad y la cantidad base
	viajan desde la regla para que la precarga calcule la cantidad del Item requerido (``_required_item_qty``).
	Se conserva el primer match por Item requerido (dedup estable)."""
	settings = _proposal_settings(company)
	if not settings:
		return []

	def _rule_dict(r) -> dict:
		return {
			"item": r.required_item,
			"quantity_mode": r.get("quantity_mode") or "fijo",
			"base_qty": r.get("base_qty"),
		}

	rules = settings.get("required_item_rules") or []
	item_rules = [
		_rule_dict(r) for r in rules if r.source_type == "Item" and r.source == item_code and r.required_item
	]
	if item_rules:
		return _dedup_required(item_rules)
	group = frappe.db.get_value("Item", item_code, "item_group")
	if not group:
		return []
	# Cadena de grupos de MÁS específico a MÁS general (grupo directo → padre → … → raíz). Se reutiliza el
	# mismo mecanismo de ancestros del perfil de captura para que una regla sobre un grupo aplique también a
	# sus descendientes. Gana el PRIMER grupo de la cadena que tenga reglas (ancestro más cercano).
	from erpnext_proposals.erpnext_proposals.utils.configurator import _item_group_chain_nearest_first

	for grp in _item_group_chain_nearest_first(group):
		group_rules = [
			_rule_dict(r)
			for r in rules
			if r.source_type == "Item Group" and r.source == grp and r.required_item
		]
		if group_rules:
			return _dedup_required(group_rules)
	return []


def _dedup_required(rows: list) -> list:
	"""Dedup estable por Item requerido, conservando el primer match (y su modo/cantidad)."""
	out, seen = [], set()
	for row in rows:
		if row["item"] in seen:
			continue
		seen.add(row["item"])
		out.append(row)
	return out


def _required_item_qty(rule: dict, sold_line) -> float:
	"""Cantidad del Item requerido a precargar según el modo (ADR-0038), evaluada en la precarga:

	- ``fijo`` → cantidad base (1 si no se configuró; preserva el comportamiento histórico).
	- ``proporcional`` → cantidad base por cantidad de la línea vendida que lo dispara.
	- ``particular`` → 0 (la preventa captura la cantidad por propuesta).
	"""
	mode = rule.get("quantity_mode") or "fijo"
	if mode == "particular":
		return 0.0
	base = flt(rule.get("base_qty")) or 1.0
	if mode == "proporcional":
		return base * flt(getattr(sold_line, "qty", 0) or 0)
	return base


def _operative_assignee_for_item(item_code: str | None, company: str | None) -> str | None:
	"""Responsable configurado para la Task operativa «Entregar» de un Item vendido, por el **Item Group** del
	Item y las reglas ``operative_assignee_rules`` del Proposal Settings de la Company. Genérico y configurable
	(no hardcodea usuarios ni grupos): sirve para licencias Microsoft o cualquier otro grupo. Match por Item
	Group exacto (primera regla que coincide); sin regla para ese grupo → ``None`` (la operativa queda sin
	asignar, comportamiento por defecto). Separación estricta por Company (sin fallback global)."""
	if not item_code:
		return None
	settings = _proposal_settings(company)
	if not settings:
		return None
	group = frappe.db.get_value("Item", item_code, "item_group")
	if not group:
		return None
	for r in settings.get("operative_assignee_rules") or []:
		if r.item_group == group and r.assignee:
			return r.assignee
	return None


ONE_TIME = "one_time"
_ECONOMIC_BEHAVIORS = ("one_time", "recurring", "infrastructure")


# Título comercial de la propuesta — mecanismo GENÉRICO (ADR-0035). erpnext_proposals NO conoce taxonomías
# de catálogo: solo orquesta. La clasificación Item Group → título la aportan OTRAS apps vía el hook
# `proposal_title_classifiers` (lista de dotted-paths); cada clasificador recibe (item_groups, template) y
# devuelve {"item_titles": [...], "template_title": str|None}. Aquí se agrega el resultado con la regla:
# una sola categoría por los artículos → ese título; varias (mixto) → fallback; sin clasificación por
# artículos → respaldo por plantilla; y si no hay señal (sin artículos ni plantilla) → None (no prellenar).
PROPOSAL_TITLE_FALLBACK = "Propuesta comercial"


def _proposal_item_groups(doc) -> list:
	"""Item Groups (hoja) de las líneas vendidas de la propuesta. Resuelve desde `item_code` si la fila aún
	no trae `item_group` poblado (p. ej. alta reciente)."""
	groups = []
	for row in doc.get("items") or []:
		ig = row.get("item_group") or (
			frappe.get_cached_value("Item", row.get("item_code"), "item_group")
			if row.get("item_code")
			else None
		)
		if ig:
			groups.append(ig)
	return groups


def _run_title_classifiers(item_groups: list, template: str | None) -> tuple:
	"""Ejecuta los clasificadores registrados (hook). Devuelve (item_titles:set, template_title:str|None)."""
	item_titles = set()
	template_title = None
	uniq = sorted(set(item_groups))
	for path in frappe.get_hooks("proposal_title_classifiers") or []:
		try:
			res = frappe.get_attr(path)(item_groups=uniq, template=template) or {}
		except Exception:
			frappe.log_error(title="proposal_title_classifier", message=path)
			continue
		for t in res.get("item_titles") or []:
			if t:
				item_titles.add(t)
		template_title = template_title or res.get("template_title")
	return item_titles, template_title


def suggest_proposal_title(doc) -> str | None:
	"""Título comercial sugerido (lógica pura, sin escribir). Reglas (ADR-0035):
	1. Artículos que clasifican a UNA sola categoría → ese título.
	2. Artículos que clasifican a VARIAS categorías (mixto) → `PROPOSAL_TITLE_FALLBACK` (sin prioridad especial).
	3. Hay artículos pero NINGUNO clasifica → `PROPOSAL_TITLE_FALLBACK`.
	4. Sin artículos: si la PLANTILLA clasifica → ese título; si hay plantilla sin clasificación → fallback.
	5. Sin artículos NI plantilla → None (no se prellena; evita el genérico prematuro)."""
	item_groups = _proposal_item_groups(doc)
	template = doc.get("proposal_template")
	item_titles, template_title = _run_title_classifiers(item_groups, template)
	if len(item_titles) == 1:
		return next(iter(item_titles))
	if len(item_titles) > 1:
		return PROPOSAL_TITLE_FALLBACK
	# 0 títulos por artículos
	if item_groups:
		return PROPOSAL_TITLE_FALLBACK
	if template_title:
		return template_title
	if template:
		return PROPOSAL_TITLE_FALLBACK
	return None


@frappe.whitelist()
def suggest_proposal_title_for_form(
	item_codes: str | None = None, proposal_template: str | None = None
) -> str:
	"""Sugerencia para el PRELLENADO en el formulario (incl. Quotation NUEVA/sin guardar). Recibe la lista
	de `item_codes` capturados y la plantilla; construye un doc liviano y reutiliza `suggest_proposal_title`
	(misma y única lógica). Devuelve "" cuando no hay señal (el JS no prellena)."""
	codes = frappe.parse_json(item_codes) if isinstance(item_codes, str) else (item_codes or [])
	doc = frappe._dict(
		items=[frappe._dict(item_code=c) for c in (codes or []) if c],
		proposal_template=proposal_template or None,
	)
	return suggest_proposal_title(doc) or ""


def _seed_proposal_title(doc) -> None:
	"""Siembra `proposal_title` como VALOR INICIAL (solo si está vacío). Respaldo server-side del prellenado
	del formulario: cubre alta por API/integraciones. Nunca sobrescribe un título capturado/editado."""
	if doc.get("proposal_title"):
		return
	title = suggest_proposal_title(doc)
	if title:
		doc.proposal_title = title


def _line_contract_commitment(
	row, item_code, company, behavior_field, commitment_field, distribute_field
) -> int:
	"""Compromiso contractual EFECTIVO de una línea para DERIVAR el plazo general (ver `_derive_contract_term`),
	con definición **NO circular** (no consulta el plazo general derivado). Primero se decide si la línea
	NECESITA horizonte; sólo entonces se resuelve su valor:
	  0) **Gate de entrega única (criterio 3):** sólo aportan horizonte los `recurring`, `infrastructure`
	     (CAPEX, su duración = amortización) y `one_time` **DISTRIBUIDO** (servicio/bolsa que reparte su
	     importe). Un `one_time` NO distribuido (producto de entrega única) devuelve **0 aunque tenga un
	     compromiso materializado** desde defaults — NO adquiere duración artificial.
	  1) valor EXPLÍCITO de la línea (`proposal_commitment_months`/`commitment_months`) si > 0; si no,
	  2a) término de SKU/regla/`default_commitment_months` (`_commitment_for_item`, p. ej. P1Y→12); si 0,
	  2b) **plazo por defecto de la Company** (`default_contract_term_months`) como horizonte del contrato
	      (servicio recurrente de plazo uniforme sin compromiso por línea).
	La renovación del SKU y la periodicidad de facturación NO entran aquí (son otras duraciones)."""
	if not item_code:
		return 0
	behavior = row.get(behavior_field) or _economic_behavior_for_item(item_code, company)[0]
	needs_horizon = behavior in ("recurring", "infrastructure") or (
		behavior == "one_time" and bool(row.get(distribute_field))
	)
	if not needs_horizon:
		return 0
	explicit = cint(row.get(commitment_field))
	if explicit > 0:
		return explicit
	sku = cint(_commitment_for_item(item_code, company) or 0)
	if sku > 0:
		return sku
	settings = _proposal_settings(company)
	return cint(settings.get("default_contract_term_months")) if settings else 0


def _derive_contract_term(doc) -> None:
	"""Deriva `proposal_contract_term_months` = MAYOR compromiso contractual EFECTIVO de los componentes
	(ADR-0041, supersede Alt 4: el plazo deja de ser decisión comercial editable y pasa a ser una
	consecuencia read-only de los compromisos). Se RECALCULA en CADA guardado en Borrador (docstatus=0);
	en documentos formalizados (docstatus!=0) NO se toca (preserva lo materializado). Definición **no
	circular**: NO usa el propio plazo general como insumo (ver `_line_contract_commitment`). Contribuyen
	los Quotation Items y los Proposal Required Items que NO sean `sold_mirror` ni paquetes internos
	(`auto_generated`, p. ej. PMO): su costo/plazo ya vive en la línea vendida o es interno y NO debe
	determinar el plazo contractual. Si no hay ningún compromiso, el plazo queda en **0** (sin fallback a
	`default_contract_term_months` → una propuesta de entrega única no adquiere duración artificial). El
	horizonte económico sigue siendo `max(term, max_commitment, labor, 1)`, de modo que el plazo nunca lo
	trunca. Al agregar/editar/eliminar componentes (incl. reducir el de mayor plazo) el valor se recalcula
	de cero → siempre refleja el mayor compromiso vigente."""
	if doc.docstatus != 0:
		return
	company = doc.get("company")
	term = 0
	for row in doc.get("items") or []:
		term = max(
			term,
			_line_contract_commitment(
				row,
				row.item_code,
				company,
				"proposal_economic_behavior",
				"proposal_commitment_months",
				"proposal_distribute_over_term",
			),
		)
	for row in doc.get("required_items") or []:
		# PMO interno y sold_mirror (ambos `auto_generated`) NO determinan el plazo contractual (precaución 3).
		if row.get("requirement_kind") == "sold_mirror" or row.get("auto_generated"):
			continue
		term = max(
			term,
			_line_contract_commitment(
				row,
				row.get("item"),
				company,
				"economic_behavior",
				"commitment_months",
				"distribute_over_term",
			),
		)
	doc.proposal_contract_term_months = cint(term)


def _default_financing(doc) -> None:
	"""Precarga la **tasa** de financiamiento desde la Company **al ACTIVAR** el financiamiento (transición
	0→1), no en cada guardado (ADR-0018 Fase 2B). Después el usuario controla el valor; no se reescribe.
	El **plazo** NO se precarga aquí: el financiamiento usa el plazo contractual único de la propuesta
	(`proposal_contract_term_months`, sembrado por `_seed_contract_term`), sin plazo financiero propio.
	El `financed_amount` lo precarga el cliente (= costo de adquisición CAPEX) y el motor aplica ese default
	si queda vacío. Nunca infiere tasa en silencio durante el cálculo."""
	if not doc.get("proposal_financing_enabled"):
		return
	before = doc.get_doc_before_save()
	if before and before.get("proposal_financing_enabled"):
		return  # ya estaba activado → no re-precargar (soberanía del usuario)
	settings = _proposal_settings(doc.get("company"))
	if not settings:
		return
	if not doc.get("proposal_financing_annual_cost_rate") and settings.get("default_financing_cost_rate"):
		doc.proposal_financing_annual_cost_rate = flt(settings.get("default_financing_cost_rate"))


# Códigos de origen de las condiciones económicas de una línea (trazabilidad / UX de Vista previa).
SRC_ITEM = "item"
SRC_RULE = "company_rule"
SRC_DEFAULT = "company_default"
SRC_INHERITED = "inherited"

# Estado económico consolidado del renglón (Quotation Item, campo `proposal_economic_state`): derivado
# automáticamente / heredado por versionado / excepción comercial manual. Sustituye a los antiguos
# proposal_economic_source + proposal_economic_override. Los Required Items (DocType propio) NO se
# consolidan: conservan economic_source + economic_override.
STATE_DERIVED = "derived"
STATE_INHERITED = "inherited"
STATE_EXCEPTION = "exception"


def apply_line_commitment_exception(row, company, commitment_months) -> bool:
	"""Inc-03: fija en una línea (Quotation Item, en memoria) una DURACIÓN de licenciamiento contractual que
	OVERRIDE el término por defecto del SKU, marcándola como **excepción comercial** para que la materialización
	económica (`_materialize_row_economic`) la PRESERVE en vez de re-derivarla desde el Item en cada guardado.

	Escribe el snapshot económico resuelto del Item (mismo `_resolve_economic` que usa la materialización) con el
	``commitment_months`` indicado y ``proposal_economic_state = exception``. Pensada para que una app integradora
	(p. ej. el cotizador Microsoft de acti_customs) capture una duración distinta del término del SKU sin conocer
	los internals económicos ni crear un mecanismo paralelo. Devuelve ``True`` si se aplicó; ``False`` si no hay
	Item, el commitment no es positivo, o el Item no resuelve comportamiento económico. No persiste (opera sobre la
	fila; el guardado posterior la conserva por ser excepción)."""
	item_code = row.get("item_code")
	months = cint(commitment_months)
	if not item_code or months <= 0:
		return False
	behavior, interval, count, _source, distribute = _resolve_economic(item_code, company)
	if not behavior:
		return False
	row.set("proposal_economic_behavior", behavior)
	row.set("proposal_billing_interval", interval or "")
	row.set("proposal_billing_interval_count", int(count or 0))
	row.set("proposal_commitment_months", months)
	row.set("proposal_distribute_over_term", int(bool(distribute)))
	row.set("proposal_economic_state", STATE_EXCEPTION)
	return True


def _resolve_economic(item_code: str, company: str | None) -> tuple:
	"""Resuelve condiciones económicas de un Item y su ORIGEN. Fuente única de la precedencia (ADR-0018).

	Devuelve ``(behavior, interval, interval_count, source, distribute)``. Precedencia **sin one_time
	implícito**: 1) atributos del propio **Item** -> ``item``; 2) **regla por Company** (Item -> Item Group)
	-> ``company_rule``; 3) **default de la Company** -> ``company_default``. ``distribute`` (bool) viaja con
	la MISMA fuente que resolvió el comportamiento (no es una precedencia aparte): un False en la fuente es
	'distribución desactivada explícitamente', no ausencia. El **nivel Item ya no aporta** ``distribute`` (se
	retiró el Custom Field de Item): se configura por **regla / Settings**, o como **excepción por renglón**
	en la línea (Quotation Item). Si nada resuelve -> ``(None, None, None, None,
	False)`` (NO one_time): la línea queda sin comportamiento y el gate de formalización la bloquea.
	Solo aplica a one_time en el motor; para recurring/infrastructure se ignora."""
	itf = (
		frappe.db.get_value(
			"Item",
			item_code,
			[
				"proposal_economic_behavior",
				"proposal_billing_interval",
				"proposal_billing_interval_count",
			],
			as_dict=True,
		)
		or {}
	)
	if itf.get("proposal_economic_behavior"):
		# El Item YA NO define `distribute` (se retiró el Custom Field de Item): la distribución se configura
		# por Proposal Economic Behavior Rule / Proposal Settings, o como excepción por renglón en la línea.
		return (
			itf["proposal_economic_behavior"],
			itf.get("proposal_billing_interval") or None,
			itf.get("proposal_billing_interval_count") or None,
			SRC_ITEM,
			False,
		)
	settings = _proposal_settings(company)
	if not settings:
		return (None, None, None, None, False)
	rules = settings.get("economic_behavior_rules") or []
	for r in rules:
		if r.source_type == "Item" and r.source == item_code:
			return (
				r.economic_behavior,
				r.interval,
				r.interval_count,
				SRC_RULE,
				bool(r.get("distribute_over_term")),
			)
	group = frappe.db.get_value("Item", item_code, "item_group")
	if group:
		for r in rules:
			if r.source_type == "Item Group" and r.source == group:
				return (
					r.economic_behavior,
					r.interval,
					r.interval_count,
					SRC_RULE,
					bool(r.get("distribute_over_term")),
				)
	if settings.get("default_economic_behavior"):
		return (
			settings.get("default_economic_behavior"),
			settings.get("default_billing_interval") or None,
			settings.get("default_billing_interval_count") or None,
			SRC_DEFAULT,
			bool(settings.get("default_distribute_over_term")),
		)
	return (None, None, None, None, False)


def _economic_behavior_for_item(item_code: str, company: str | None) -> tuple:
	"""Compat: ``(behavior, interval, interval_count)`` (sin origen/distribute); delegado a
	``_resolve_economic``. Lo consume el motor económico para la evaluación en vivo (Draft)."""
	behavior, interval, count, _src, _dist = _resolve_economic(item_code, company)
	return (behavior, interval, count)


def _distribute_for_item(item_code: str, company: str | None) -> bool:
	"""Indicador de distribución efectivo (bool) resuelto por la misma precedencia. Usado por el motor en
	la evaluación en vivo (Draft) cuando la línea aún no está materializada."""
	return _resolve_economic(item_code, company)[4]


def _commitment_for_item(item_code: str, company: str | None) -> int | None:
	"""Compromiso contractual (meses) POR DEFECTO de un Item (duración del compromiso de la línea; NO el
	plazo por-documento ni renovaciones). Precedencia paralela a ``_economic_behavior_for_item``:
	1) ``Item.proposal_commitment_months`` (producto-nativo; adaptadores lo pueblan); 2) regla por Company
	(Item → Item Group, campo ``commitment_months``); 3) **default de la Company**
	(``default_commitment_months``); 4) ``None`` (no resoluble). Genérico, sin lógica de proveedor.
	Devuelve meses > 0 o ``None``."""
	v = frappe.db.get_value("Item", item_code, "proposal_commitment_months")
	if v and cint(v) > 0:
		return cint(v)
	settings = _proposal_settings(company)
	if settings:
		rules = settings.get("economic_behavior_rules") or []
		group = frappe.db.get_value("Item", item_code, "item_group")
		for r in rules:
			if r.source_type == "Item" and r.source == item_code and cint(r.get("commitment_months")) > 0:
				return cint(r.commitment_months)
		for r in rules:
			if r.source_type == "Item Group" and r.source == group and cint(r.get("commitment_months")) > 0:
				return cint(r.commitment_months)
		if cint(settings.get("default_commitment_months")) > 0:
			return cint(settings.get("default_commitment_months"))
	return None


def _applicable_scope_items(item_code: str) -> list:
	"""Scope Items que aplican a un item_code: los de la relación N:M (FUENTE ÚNICA). Compartido por la
	generación y el resync para que ambos vean el MISMO conjunto. El abastecimiento/compra ya NO se modela
	en la propuesta (se gestiona en Buying nativo de ERPNext; ADR-0026)."""
	from erpnext_proposals.erpnext_proposals.utils.scope_item_links import resolve_scope_items_for_item

	return resolve_scope_items_for_item(item_code, enabled_only=True)


def _autoload_required_items(doc) -> None:
	"""Precarga Items requeridos configurados al agregar Items VENDIDOS nuevos (ADR-0017, Fase 1 bis).

	Copia el patrón de la generación de alcance: solo para líneas vendidas **nuevas** (diff con
	``get_doc_before_save``); agrega los Required Items configurados que falten (por Item), marcándolos
	``auto_generated=1``. NO repone los que el usuario borró (un guardado normal no trae items nuevos), y
	NO agrega un Item que ya sea línea vendida (evita duplicar una reventa en required_items)."""
	company = doc.get("company")
	before = doc.get_doc_before_save()
	prev_sold = {i.item_code for i in (before.items if before else []) if i.item_code}
	sold_now = {i.item_code for i in (doc.get("items") or []) if i.item_code}
	present_required = {r.item for r in (doc.get("required_items") or []) if r.item}
	for it in doc.get("items") or []:
		if not it.item_code or it.item_code in prev_sold:
			continue  # no es una línea vendida nueva → no precargar
		for rule in _configured_required_items(it.item_code, company):
			req = rule["item"]
			if req in present_required or req in sold_now:
				continue  # ya está como requerido, o ya es una línea vendida → no duplicar
			doc.append(
				"required_items",
				{
					"item": req,
					"qty": _required_item_qty(rule, it),
					"auto_generated": 1,
					# Trazabilidad propuesta → adquisición (ADR-0038): renglón vendido que dispara el componente.
					"source_item_row": it.name,
					# Registro centralizado: un insumo externo APORTA costo económico.
					"requirement_kind": "external_input",
					"provisioning_channel": _provisioning_channel(req, "external_input"),
				},
			)
			present_required.add(req)


def _item_is_nce(item_code: str) -> bool:
	"""True si el Item pertenece al catálogo Microsoft NCE. Discriminador = `ms_product_id` (identificador
	REAL de producto Microsoft; presente solo en los items del catálogo NCE). NO se usa `ms_catalog_active`:
	ese flag de acti_customs tiene default=1 para TODO Item nuevo → no distingue NCE de un equipo ordinario.
	El canal de aprovisionamiento NCE es INDEPENDIENTE de la clasificación económica (sold_mirror/external_input)."""
	if not item_code:
		return False
	meta = frappe.get_meta("Item")
	if not meta.has_field("ms_product_id"):
		return False
	return bool(frappe.db.get_value("Item", item_code, "ms_product_id"))


def _provisioning_channel(item_code: str, requirement_kind: str) -> str:
	"""Canal de aprovisionamiento DERIVADO (sin captura): nce si es Item NCE; si no, sales_order para el
	producto vendido (su compra va por la cadena nativa OV → OC, NO genera MR) y material_request para el
	insumo externo (compra genérica MR → OC)."""
	if _item_is_nce(item_code):
		return "nce"
	return "sales_order" if requirement_kind == "sold_mirror" else "material_request"


def _sync_sold_mirror_required_items(doc) -> None:
	"""Registra en `required_items` un ESPEJO de abastecimiento por cada producto VENDIDO que requiere
	adquisición (criterio: `is_purchase_item=1`, usando la configuración comercial del Item; NO mano de obra
	propia ni actividades internas de PMO, que son `is_purchase_item=0`/Scope Items). Idempotente: inserta,
	ACTUALIZA (qty/proveedor/costo/canal al cambiar la línea) y ELIMINA huérfanos (línea borrada o ya no
	comprable). El espejo NO aporta costo económico (su costo ya está en la línea vendida: `requirement_kind=
	sold_mirror`) y NO genera MR (su compra va por OV → OC: `provisioning_channel=sales_order`, salvo NCE).
	Solo en Borrador (docstatus=0); en formalizadas no se toca."""
	if doc.docstatus != 0:
		return
	# Líneas vendidas que requieren adquisición (capacidad comercial del Item = is_purchase_item).
	purchasable = {}
	for it in doc.get("items") or []:
		if not it.item_code or not it.name:
			continue
		if frappe.db.get_value("Item", it.item_code, "is_purchase_item"):
			purchasable[it.name] = it
	# 1) Eliminar espejos auto huérfanos (línea origen ausente o ya no comprable). Preserva todo lo demás
	#    (insumos externos, espejos manuales).
	kept = []
	for r in doc.get("required_items") or []:
		if (
			(r.get("requirement_kind") == "sold_mirror")
			and r.get("auto_generated")
			and (r.get("source_item_row") not in purchasable)
		):
			continue  # huérfano → drop
		kept.append(r)
	if len(kept) != len(doc.get("required_items") or []):
		doc.set("required_items", kept)
	# 2) Upsert espejo por línea comprable (identidad por `source_item_row`).
	present = {
		r.get("source_item_row"): r
		for r in doc.get("required_items") or []
		if r.get("requirement_kind") == "sold_mirror" and r.get("auto_generated")
	}
	for name, it in purchasable.items():
		chan = _provisioning_channel(it.item_code, "sold_mirror")
		vals = {
			"item": it.item_code,
			"qty": flt(it.qty) or 1.0,
			"uom": it.get("uom") or frappe.db.get_value("Item", it.item_code, "stock_uom"),
			"manufacturer": it.get("proposal_manufacturer"),
			"manufacturer_part_no": it.get("proposal_manufacturer_part_no"),
			"source_item_row": name,
			"requirement_kind": "sold_mirror",
			"provisioning_channel": chan,
			"auto_generated": 1,
			# Presupuesto autorizado = costo congelado de la línea vendida (misma fuente; NO se recaptura).
			"frozen_cost_rate": it.get("proposal_frozen_cost_rate"),
			"frozen_cost_source": it.get("proposal_frozen_cost_source"),
			"frozen_cost_currency": it.get("proposal_frozen_cost_currency"),
			"frozen_cost_source_amount": it.get("proposal_frozen_cost_source_amount"),
			"frozen_cost_source_currency": it.get("proposal_frozen_cost_source_currency"),
			"frozen_cost_exchange_rate": it.get("proposal_frozen_cost_exchange_rate"),
		}
		row = present.get(name)
		if row:
			for k, v in vals.items():
				row.set(k, v)
		else:
			doc.append("required_items", vals)


def _assign_pending_required_item_names(doc) -> None:
	"""Asigna el ``name`` nativo (``set_new_name``) a las filas de ``required_items`` que aún no lo tienen.

	Frappe nombra los child rows en ``set_name_in_children``, que corre ANTES de ``validate``; las filas que
	el autoload ``_autoload_required_items`` agrega DURANTE ``validate`` llegan sin ``name`` y no se re-nombran
	después, así que persisten al ``db_insert`` con el name asignado aquí.
	Sin este paso, ``_source_rows`` leería ``ri.name = None`` y ``_generate_scope_items`` materializaría
	``source_row=NULL``, rompiendo la identidad por ocurrencia ``(source_row, scope_item)`` (resync/poda). Usa el
	mecanismo nativo de Frappe; no inventa IDs paralelos ni cambia la identidad a ``item_code``."""
	from frappe.model.naming import set_new_name

	for ri in doc.get("required_items") or []:
		if not ri.name:
			set_new_name(ri)


def _source_rows(doc) -> list:
	"""Filas que aportan alcance, **por OCURRENCIA** (no deduplicadas por item_code): cada Quotation Item
	(``sold``) y cada Proposal Required Item (``required``), con el ``name`` estable de su child row. Dos
	filas del MISMO Item son ocurrencias distintas y se materializan por separado (Tema 1). Frappe ya asignó
	el ``name`` de cada child row antes de ``validate`` (``set_new_name``/``set_name_in_children``), así que
	es un identificador estable disponible en la generación. La qty NO multiplica: 1 fila comercial → 1
	materialización de cada Scope Item asociado."""
	rows = []
	for it in doc.get("items") or []:
		if it.item_code:
			rows.append(
				{
					"source_type": "sold",
					"source_row": it.name,
					"item_code": it.item_code,
					"qty": flt(it.qty) or 1.0,
				}
			)
	for ri in doc.get("required_items") or []:
		# El espejo de abastecimiento (sold_mirror) NO aporta alcance: su Scope ya proviene de la línea
		# vendida de origen. Incluirlo duplicaría Scope Items / actividades. Es solo registro de adquisición.
		if ri.get("requirement_kind") == "sold_mirror":
			continue
		if ri.item:
			rows.append(
				{
					"source_type": "required",
					"source_row": ri.name,
					"item_code": ri.item,
					"qty": flt(ri.qty) or 1.0,
				}
			)
	return rows


def _relink_inherited_scope_source_rows(doc) -> None:
	"""Re-vincula las filas de alcance heredadas por versionado a la fila ORIGEN ACTUAL del mismo item_code.

	El versionado (`create_new_proposal_version`) copia `quotation_scope_items` pero EXCLUYE `source_row`/
	`source_type` (para no arrastrar names obsoletos de la versión anterior) e inserta con
	`skip_scope_generation`, por lo que la generación —que normalmente deriva `source_row`— no corre. Sin
	este paso las filas quedan con `source_row=NULL` de forma permanente y la creación del Project de la
	nueva versión falla.

	Re-deriva contra las filas origen de ESTA versión (names nuevos, nunca los obsoletos), preservando la
	identidad por OCURRENCIA: el k-ésimo duplicado de un mismo `(item_code, scope_item)` se asigna a la
	k-ésima ocurrencia de ese item_code. Solo actúa en propuestas versionadas (`previous_proposal`) y solo
	sobre filas sin `source_row`; es idempotente (un guardado posterior ya las encuentra vinculadas) y no
	toca snapshots legacy de documentos no versionados."""
	if not doc.get("previous_proposal"):
		return
	occ_by_item: dict = {}
	for src in _source_rows(doc):
		occ_by_item.setdefault(src["item_code"], []).append(src)
	seen: dict = {}  # (item_code, scope_item) -> siguiente índice de ocurrencia a asignar
	for row in doc.get("quotation_scope_items") or []:
		if row.get("source_row") or not row.get("item_code"):
			continue
		occs = occ_by_item.get(row.item_code)
		if not occs:
			continue  # sin fila origen actual para ese item_code → no re-vincular (no inventar procedencia)
		key = (row.item_code, row.scope_item)
		idx = min(seen.get(key, 0), len(occs) - 1)
		src = occs[idx]
		row.source_row = src["source_row"]
		row.source_type = src["source_type"]
		seen[key] = seen.get(key, 0) + 1


def _existing_scope_keys(doc) -> set:
	"""Claves de identidad de las filas de alcance ya presentes. Para filas con ``source_row`` (identidad
	Tema 1): ``(source_row, scope_item)`` — distingue ocurrencias del mismo Item. Para snapshots LEGACY sin
	``source_row``: ``("__legacy__", item_code, scope_item)`` — conserva la semántica anterior por item_code
	(sin backfill; compatibilidad razonable)."""
	keys = set()
	for r in doc.get("quotation_scope_items") or []:
		if not r.scope_item:
			continue
		if r.get("source_row"):
			keys.add((r.source_row, r.scope_item))
		elif r.item_code:
			keys.add(("__legacy__", r.item_code, r.scope_item))
	return keys


def _scaled_scope_hours(si, src: dict) -> float:
	"""Horas de la actividad al sembrar el alcance, según el modo de cantidad del Scope Item (ADR-0038):

	- ``fijo`` (default) → horas base tal cual (comportamiento histórico; ``qty`` NO multiplica).
	- ``proporcional`` → horas base x cantidad de la línea origen que la dispara.
	- ``particular`` → 0 (la preventa captura las horas por propuesta).

	Defensivo: ``src`` sin ``qty`` (p. ej. caminos legacy) equivale a cantidad 1 → fijo."""
	mode = (si.get("quantity_mode") if hasattr(si, "get") else getattr(si, "quantity_mode", None)) or "fijo"
	if mode == "particular":
		return 0.0
	base = flt(si.estimated_hours)
	if mode == "proporcional":
		return base * (flt(src.get("qty")) or 1.0)
	return base


def _append_one_scope(doc, si, src: dict, existing: set, dep_codes: dict) -> int:
	"""Materializa UNA fila de alcance (``si`` = Scope Item, dict/doc) para la ocurrencia ``src``, con la
	identidad por fila origen ``(source_row, scope_item)`` (y compat legacy por item_code). Devuelve 1 si la
	añadió, 0 si ya existía. ``existing`` se actualiza in situ. La fase se toma SIEMPRE de ``si.phase``."""
	if (src["source_row"], si.name) in existing or ("__legacy__", src["item_code"], si.name) in existing:
		return 0
	doc.append(
		"quotation_scope_items",
		{
			"scope_item": si.name,
			"item_code": src["item_code"],
			"source_type": src["source_type"],
			"source_row": src["source_row"],
			"sequence": si.sequence,
			"code": si.code,
			"title": si.title,
			"description": si.description,
			"deliverable": si.deliverable,
			"phase": si.phase,
			"designation": si.default_designation,
			"grade": si.get("default_grade"),
			"estimated_hours": _scaled_scope_hours(si, src),
			# Valor inicial de include_in_proposal desde el catálogo (visible_in_proposal). Después es
			# propiedad de la propuesta; el resync NO lo sobrescribe.
			"include_in_proposal": 1 if si.visible_in_proposal else 0,
			"is_internal_cost_task": si.is_internal_cost_task or 0,
			# Planeación PMO congelada (opcional; puede venir vacía).
			"planned_start_offset_days": si.planned_start_offset_days,
			# Momento relativo de ejecución (snapshot comercial; puede venir vacío).
			"moment": si.moment,
			"planned_duration_days": si.planned_duration_days,
			"is_milestone": si.is_milestone or 0,
			"dependency_scope_item_codes": dep_codes.get(si.name, "[]"),
			"auto_generated": 1,
		},
	)
	existing.add((src["source_row"], si.name))
	return 1


def _append_scope_rows_for_row(doc, src: dict, existing: set) -> int:
	"""Materializa el **alcance propio** del Item de UNA fila origen ``src`` (``{source_type, source_row,
	item_code}``) por la relación N:M (``resolve_scope_items_for_item``: child + legacy, habilitados).

	Un Item (vendido o requerido) **sin alcance propio** NO genera Scope aquí: para un Item **vendido**, su
	seguimiento/cierre lo representa la **Task operativa** del padre-Item al generar el Project (ADR-0025).
	El abastecimiento/compra ya **no** se modela en la propuesta (se gestiona en Buying nativo de ERPNext).

	Identidad por fila origen ``(source_row, scope_item)`` (no dedup por item_code); la fase vive SIEMPRE en
	el Scope Item. ``existing`` se actualiza in situ. Forward-only: solo corre para ``source_row`` nuevas
	(``_generate_scope_items``) o en la acción MANUAL ``add_missing_scope_items_from_items``."""
	item_code = src["item_code"]
	own_added = 0
	names = _applicable_scope_items(item_code)
	if names:
		scope_items = frappe.get_all(
			"Scope Item",
			filters={"name": ["in", names]},
			fields=list(_SCOPE_GEN_FIELDS),
			order_by="sequence asc",
		)
		dep_codes = _dependency_codes_map([si.name for si in scope_items])
		for si in scope_items:
			own_added += _append_one_scope(doc, si, src, existing, dep_codes)

	# El alcance es SOLO el propio del Item (relación N:M). Un Item vendido sin alcance propio NO genera
	# Scope aquí: su seguimiento/cierre lo representa la Task operativa del padre-Item al generar el Project
	# (ADR-0025). El abastecimiento/compra ya NO se modela en la propuesta (se gestiona en Buying nativo).
	return own_added


def _source_item_codes(doc) -> list:
	"""item_codes (deduplicados) de las líneas que aportan alcance: Items **vendidos** (`doc.items`) +
	**Required Items** (`doc.required_items`), en ese orden. Se usa solo donde importa el item_code y no la
	ocurrencia (p. ej. traer el catálogo). Para materializar/identificar por ocurrencia usar ``_source_rows``."""
	codes = []
	seen = set()
	for src in _source_rows(doc):
		if src["item_code"] not in seen:
			codes.append(src["item_code"])
			seen.add(src["item_code"])
	return codes


def _generate_scope_items(doc):
	"""Autopoblado SOLO para FILAS ORIGEN nuevas (una ocurrencia de Item vendido o Required Item cuyo
	``source_row`` no existía en el guardado previo). Un guardado normal NO repuebla: si el usuario borró una
	fila de alcance, no reaparece; editar precio/cantidad/texto no reconstruye nada. La identidad es por fila
	origen (Tema 1): dos filas del mismo Item se materializan por separado; ``qty`` no multiplica. Recuperar
	faltantes a posteriori es una acción MANUAL explícita (``add_missing_scope_items_from_items``)."""
	before = doc.get_doc_before_save()
	prev_rows = {src["source_row"] for src in _source_rows(before)} if before else set()
	existing = _existing_scope_keys(doc)
	for src in _source_rows(doc):
		# Ocurrencia (fila origen) que ya estaba en el guardado previo → no repoblar.
		if src["source_row"] in prev_rows:
			continue
		_append_scope_rows_for_row(doc, src, existing)


# Contenido general del Item que se CONGELA en la línea nativa Quotation Item (bloque del servicio).
_FROZEN_ITEM_FIELDS = (
	# item_name incluido: el nombre comercial mostrado en la propuesta se congela desde el Item y el
	# resync explícito lo refresca (p. ej. cuando el catálogo renombra el Item).
	"item_name",
	"description",
	"proposal_methodology",
	"proposal_expected_result",
	"proposal_scope_limit",
)


def _copy_item_proposal_fields(doc, force: bool = False) -> None:
	"""Congela el contenido general del Item (description + proposal_*) en cada línea nativa Quotation
	Item, para que el PDF y las versiones usen la copia y NUNCA relean el Item maestro.

	- Sin `force` (generación inicial): solo congela las líneas NUEVAS (Item recién incorporado). Un
	  guardado normal de un Borrador NO relee ni actualiza líneas ya congeladas (no toca el Item).
	- `force=True` (resync explícito del catálogo en Borrador): refresca los cuatro valores en TODAS
	  las líneas desde el Item maestro.
	"""
	for row in doc.items or []:
		if not row.item_code:
			continue
		if not force and not row.is_new():
			# Guardado normal: la línea ya está congelada; no se relee el Item.
			continue
		vals = frappe.db.get_value("Item", row.item_code, _FROZEN_ITEM_FIELDS, as_dict=True) or {}
		for f in _FROZEN_ITEM_FIELDS:
			row.set(f, vals.get(f))


# Campos del Quotation Scope Item controlados por el catálogo Scope Item.
# Solo estos se refrescan en resync_scope_from_catalog; el resto (include_in_proposal,
# auto_generated, costing_rate, rate_locked, etc.) se preservan.
# include_in_proposal NO está aquí: es propiedad de la propuesta (valor inicial desde
# visible_in_proposal, luego el usuario lo ajusta y el resync lo preserva).
_CATALOG_CONTROLLED_FIELDS = (
	"sequence",
	"code",
	"title",
	"description",
	"deliverable",
	"phase",
	"designation",
	"grade",
	"estimated_hours",
	"is_internal_cost_task",
	# Planeación PMO congelada — el resync explícito en Borrador la refresca desde el catálogo.
	"planned_start_offset_days",
	"moment",
	"planned_duration_days",
	"is_milestone",
	"dependency_scope_item_codes",
)


def _catalog_rows_for_items(item_codes: list) -> dict:
	"""Scope Items de catálogo habilitados asociados a los item_codes, por la FUENTE ÚNICA
	(``resolve_scope_items_for_item``: child N:N + legacy), mapeados a los campos del child con clave
	(item_code, scope_item_name). Un mismo Scope Item puede aplicar a varios Items."""
	result: dict = {}
	codes = list({c for c in (item_codes or []) if c})
	if not codes:
		return result
	per_item = {code: _applicable_scope_items(code) for code in codes}
	all_names = sorted({n for names in per_item.values() for n in names})
	if not all_names:
		return result
	rows = frappe.get_all(
		"Scope Item",
		filters={"name": ["in", all_names]},
		fields=[
			"name",
			"sequence",
			"code",
			"title",
			"description",
			"deliverable",
			"phase",
			"default_designation",
			"default_grade",
			"estimated_hours",
			"quantity_mode",
			"is_internal_cost_task",
			"visible_in_proposal",
			"planned_start_offset_days",
			"moment",
			"planned_duration_days",
			"is_milestone",
		],
		order_by="sequence asc",
	)
	by_name = {si.name: si for si in rows}
	dep_codes = _dependency_codes_map(all_names)
	for code, names in per_item.items():
		for name in names:
			si = by_name.get(name)
			if not si:
				continue
			result[(code, name)] = {
				"sequence": si.sequence,
				"code": si.code,
				"title": si.title,
				"description": si.description,
				"deliverable": si.deliverable,
				"phase": si.phase,
				"designation": si.default_designation,
				"grade": si.get("default_grade"),
				"estimated_hours": si.estimated_hours,
				# Modo de cantidad (ADR-0038): el resync recalcula las horas proporcionales desde el valor
				# base por la cantidad vigente de la fila origen (ver bucle de aplicación).
				"quantity_mode": si.get("quantity_mode") or "fijo",
				"is_internal_cost_task": si.is_internal_cost_task or 0,
				# Planeación PMO congelada — controlada por catálogo (refrescada en resync).
				"planned_start_offset_days": si.planned_start_offset_days,
				# Momento relativo de ejecución — snapshot comercial (refrescado en resync).
				"moment": si.moment,
				"planned_duration_days": si.planned_duration_days,
				"is_milestone": si.is_milestone or 0,
				"dependency_scope_item_codes": dep_codes.get(si.name, "[]"),
				# Solo informativo (valor inicial de include_in_proposal). NO está en
				# _CATALOG_CONTROLLED_FIELDS, por lo que el UPDATE del resync nunca lo sobrescribe.
				"include_in_proposal": 1 if si.visible_in_proposal else 0,
			}
	return result


# Defaults seguros de la sincronización selectiva (ADR-0034). ``costs`` DESMARCADO: un resync nunca
# sobrescribe costos ya materializados por defecto (p. ej. ajustes de proveedor alternativo del cotizador);
# refrescar costos es una decisión EXPLÍCITA del usuario = "resetear al costo vigente del catálogo".
_RESYNC_DIMENSION_DEFAULTS = {"scope": True, "rates": True, "costs": False, "behavior": True}


def _resolve_resync_dimensions(dimensions) -> dict:
	"""Normaliza el parámetro ``dimensions`` del resync a un dict de 4 banderas booleanas.

	Acepta ``None`` (usa ``_RESYNC_DIMENSION_DEFAULTS``), un dict, o su JSON (como llega desde la UI por
	``frappe.call``). Cada clave ausente cae a su default (en particular ``costs`` → ``False``)."""
	if dimensions is None:
		return dict(_RESYNC_DIMENSION_DEFAULTS)
	if isinstance(dimensions, str):
		dimensions = frappe.parse_json(dimensions) or {}
	return {key: bool(dimensions.get(key, default)) for key, default in _RESYNC_DIMENSION_DEFAULTS.items()}


@frappe.whitelist()
def resync_scope_from_catalog(quotation_name: str, dimensions: str | None = None) -> dict:
	"""Sincroniza explícitamente la propuesta con el catálogo, por DIMENSIONES seleccionables (ADR-0034).

	``dimensions`` es un dict (o su JSON) con banderas booleanas; si es ``None`` se usan los defaults
	seguros (``scope``/``rates``/``behavior`` activos, ``costs`` DESMARCADO). Las dimensiones NO
	seleccionadas se PRESERVAN (mismo mecanismo idempotente del guardado normal). Solo disponible en
	Borrador.

	Dimensiones:

	- ``scope``: sobre filas ``auto_generated=1`` actualiza los campos controlados por catálogo y elimina
	  las que ya no tienen respaldo (Scope Item deshabilitado/borrado o Item quitado). **NO agrega**
	  combinaciones faltantes (eso es ``add_missing_scope_items_from_items``). También refresca el
	  contenido editorial de los Items vendidos (``_copy_item_proposal_fields``). Las filas
	  ``auto_generated=0`` (personalizaciones de la propuesta) nunca se tocan.
	- ``rates``: tarifas laborales (Proposal Cost Matrix).
	- ``costs``: costos externos (``proposal_frozen_cost_*``) — reemplaza por el costo vigente del catálogo.
	- ``behavior``: condiciones económicas (comportamiento/periodicidad/compromiso).

	Nunca reconstruye ``proposal_sections`` (la narrativa es fuente única e inmutable, ADR-0022/0032; su
	vía explícita es ``regenerate_sections_from_template``).
	"""
	doc = frappe.get_doc("Quotation", quotation_name)
	doc.check_permission("write")

	if doc.docstatus != 0 or doc.get("workflow_state") != "Borrador" or not doc.get("proposal_template"):
		frappe.throw(
			_(
				"La sincronización de alcance solo está disponible en una propuesta en "
				"Borrador con un template asignado."
			)
		)

	dims = _resolve_resync_dimensions(dimensions)
	if not any(dims.values()):
		frappe.throw(_("Selecciona al menos una dimensión para sincronizar."))

	updated = 0
	removed = 0
	if dims["scope"]:
		item_codes = _source_item_codes(doc)
		catalog = _catalog_rows_for_items(item_codes)
		src_rows = _source_rows(doc)
		current_rows = {src["source_row"] for src in src_rows}
		qty_by_row = {src["source_row"]: (flt(src.get("qty")) or 1.0) for src in src_rows}

		kept = []
		for row in list(doc.quotation_scope_items or []):
			if not row.auto_generated:
				# Fila propiedad de la propuesta — nunca se toca ni elimina.
				kept.append(row)
				continue
			# Identidad Tema 1: si la FILA ORIGEN (ocurrencia) ya no existe en la propuesta, quitar su snapshot.
			# (Solo aplica a filas con source_row; los snapshots legacy siguen la regla por item_code de abajo.)
			if row.get("source_row") and row.source_row not in current_rows:
				removed += 1
				continue
			fields = catalog.get((row.item_code, row.scope_item))
			if fields is None:
				# Sin respaldo en catálogo (deshabilitado/borrado o Item quitado) → eliminar.
				removed += 1
				continue
			row_changed = False
			for field in _CATALOG_CONTROLLED_FIELDS:
				if field == "estimated_hours":
					# Escalamiento de horas (ADR-0038): fijo → base; proporcional → base x cantidad vigente de la
					# fila origen (recálculo desde el valor base del catálogo); particular → NO se re-pulla
					# (se conservan las horas capturadas por la preventa).
					mode = fields.get("quantity_mode") or "fijo"
					if mode == "particular":
						continue
					target = flt(fields["estimated_hours"])
					if mode == "proporcional":
						target = target * (qty_by_row.get(row.get("source_row")) or 1.0)
				else:
					target = fields[field]
				if row.get(field) != target:
					row.set(field, target)
					row_changed = True
			if row_changed:
				updated += 1
			kept.append(row)

		doc.set("quotation_scope_items", kept)

		# El resync NO agrega combinaciones faltantes: solo actualiza las filas auto-generadas contra el
		# catálogo y elimina las que perdieron respaldo. Recuperar faltantes es una acción MANUAL explícita
		# (`add_missing_scope_items_from_items`); el guardado y el resync nunca repueblan.

		# Contenido editorial de los Items vendidos (dimensión `scope`). **NO** reconstruye
		# `proposal_sections`: la narrativa materializada es la fuente única del contenido (ADR-0022/0032) y
		# NUNCA se re-pulla desde el Template/Section por un resync (su vía es `regenerate_sections_from_template`).
		_copy_item_proposal_fields(doc, force=True)

	# Reaplicación explícita de la economía SOLO en las dimensiones seleccionadas; las no seleccionadas se
	# preservan. Es la única vía de refresco de economía (nada se actualiza "mágicamente"); `costs` viene
	# desmarcado por defecto para no pisar costos ya materializados (ADR-0034).
	_materialize_economics(doc, rates=dims["rates"], costs=dims["costs"], behavior=dims["behavior"])
	doc.save()
	return {
		"updated": updated,
		"removed": removed,
		"total": len(doc.quotation_scope_items),
		"dimensions": dims,
	}


@frappe.whitelist()
def add_missing_scope_items_from_items(quotation_name: str) -> dict:
	"""Acción MANUAL explícita: revisa TODOS los Items actuales de la Quotation y agrega únicamente las
	combinaciones (Item, Scope Item) FALTANTES, resolviendo por la FUENTE ÚNICA (child N:N + legacy,
	habilitados). No elimina nada, no actualiza filas existentes y no duplica. Es distinta del guardado
	(que nunca repuebla) y del resync (que nunca agrega). Solo en Borrador."""
	doc = frappe.get_doc("Quotation", quotation_name)
	doc.check_permission("write")
	if doc.docstatus != 0 or doc.get("workflow_state") != "Borrador":
		frappe.throw(_("Solo disponible en una propuesta en Borrador."))

	existing = _existing_scope_keys(doc)
	added = 0
	for src in _source_rows(doc):
		added += _append_scope_rows_for_row(doc, src, existing)
	if added:
		doc.save()
	return {"added": added, "total": len(doc.quotation_scope_items)}


@frappe.whitelist()
def regenerate_sections_from_template(quotation: str) -> dict:
	"""Regeneración EXPLÍCITA del contenido narrativo desde el Proposal Template vigente.

	Es la acción que respalda la confirmación de la UI al CAMBIAR el Proposal Template: REEMPLAZA por
	completo ``proposal_sections`` con la composición del Template (título/contenido/hide_title/
	``page_break_before``/orden). Las ediciones o eliminaciones previas se descartan a propósito (el
	usuario confirmó la sustitución). Solo en Borrador; no toca economía ni alcance. Si el usuario CANCELA
	la confirmación, la UI revierte el Template y este endpoint no se invoca (contenido intacto)."""
	doc = frappe.get_doc("Quotation", quotation)
	doc.check_permission("write")
	if doc.docstatus != 0 or doc.get("workflow_state") != "Borrador" or not doc.get("proposal_template"):
		frappe.throw(
			_(
				"La regeneración de contenido solo está disponible en una propuesta en Borrador con un "
				"template asignado."
			)
		)
	_materialize_proposal_sections(doc, force=True)
	doc.save()
	return {"sections": len(doc.get("proposal_sections") or [])}


# Sequence-frontera (LANDMARK fijo) del bloque sintético de Items/Inversión en el Print Format comercial:
# las secciones con `sequence < 500` se imprimen ANTES de ese bloque; las de `sequence >= 500`, DESPUÉS.
_ITEMS_BLOCK_BOUNDARY = 500


def _section_seq(row) -> int:
	try:
		return int(row.get("sequence") or 0)
	except TypeError, ValueError:
		return 0


def _sync_proposal_section_sequence(doc) -> None:
	"""Asigna ``sequence`` a ``proposal_sections`` desde el orden visual (drag), por PUNTO MEDIO entre vecinos.

	``sequence`` es dato **SEMÁNTICO** (posición real del documento), oculto al usuario, NO un espejo de
	``idx``. En el Print Format comercial el bloque sintético Plan/Entregables/Inversión se ancla en
	``sequence == 500`` (``<500`` va antes, ``>=500`` después). El usuario reordena por **arrastre libre**
	(puede cruzar esa frontera): al soltar, cada fila movida (o ad-hoc, sin ``sequence``) recibe un valor
	**entre sus vecinos reales** del nuevo orden; una fila cuyo ``sequence`` ya respeta el orden se conserva.
	Si no hay hueco entero entre dos vecinos, se **renumera preservando el orden y el lado de 500**. Nunca
	``sequence = idx``, nunca ``0``/vacío. Solo en Borrador (``docstatus=0``); idempotente."""
	if doc.docstatus != 0:
		return
	rows = list(doc.get("proposal_sections") or [])
	if not rows:
		return
	boundary = _ITEMS_BLOCK_BOUNDARY

	# Rank estrictamente creciente en orden visual, con MÍNIMO cambio: se conserva el `sequence` existente
	# de una fila si respeta el orden; una fila movida o ad-hoc recibe el punto medio (float) entre su
	# vecino previo ya fijado y la próxima ANCLA existente. El float nunca colisiona → da el orden y el lado
	# de 500 de cada fila aunque el drag cruce la frontera.
	ranks = []
	prev = 0.0
	for i, r in enumerate(rows):
		cur = _section_seq(r)
		nxt = None
		for j in range(i + 1, len(rows)):
			s = _section_seq(rows[j])
			if s > prev:
				nxt = float(s)
				break
		if cur > prev and (nxt is None or cur < nxt):
			rk = float(cur)
		else:
			rk = (prev + nxt) / 2.0 if nxt is not None else prev + 10.0
		ranks.append(rk)
		prev = rk

	# Sin cambios (no hubo reorden ni ad-hoc): todos los ranks son el entero ya almacenado → salir.
	if all(rk == _section_seq(rows[i]) for i, rk in enumerate(ranks)):
		return

	# Intento directo: usar los ranks como enteros si quedan estrictamente crecientes y > 0.
	ints = [int(rk) for rk in ranks]
	if ints[0] > 0 and all(ints[k] > ints[k - 1] for k in range(1, len(ints))):
		for r, s in zip(rows, ints, strict=False):
			r.sequence = s
	else:
		# Fallback (sin hueco entero entre vecinos): renumerar preservando ORDEN y LADO de 500. El lado lo
		# da el rank (float): ``< 500`` va antes del bloque; ``>= 500``, después.
		lo = [i for i, rk in enumerate(ranks) if rk < boundary]
		hi = [i for i, rk in enumerate(ranks) if rk >= boundary]
		for pos, i in enumerate(lo):
			rows[i].sequence = max(1, int(boundary * (pos + 1) / (len(lo) + 1)))  # entero en (0, 500)
		for pos, i in enumerate(hi):
			rows[i].sequence = boundary + (pos + 1) * 10  # 510, 520, … (>= 500)

	# `idx` (orden persistido) sigue al orden canónico de `sequence`.
	doc.get("proposal_sections").sort(key=lambda r: _section_seq(r))


def _materialize_proposal_sections(doc, force: bool = False) -> None:
	"""Materializa las Sections narrativas del Template en la child table `proposal_sections`.

	Modelo nativo (Master/Template → Draft autosuficiente): copia los valores EFECTIVOS de cada
	Proposal Template Section + Proposal Section a filas propias de la Quotation. Desde ese momento las
	filas son datos de la Quotation; cambios posteriores en los maestros NO se propagan.

	- ``force=True`` (regeneración explícita del usuario, vía confirmación al cambiar Template o acción
	  manual): REEMPLAZA por completo las filas actuales con la composición vigente del Template. Sin
	  merge, diff ni preservación selectiva.
	- Sin ``force``: SOLO inicialización automática cuando NO hay contenido que perder — es decir, cuando
	  el Template se asigna por primera vez (documento nuevo o cambio de Template) y la tabla está VACÍA.
	  Un guardado normal (sin cambio de Template) NUNCA reconstruye: así se respeta la eliminación
	  deliberada de secciones (incluida la eliminación TOTAL) — el contenido no se regenera al guardar.
	- Sin ``force``, con contenido ya materializado: el guardado normal NO reconstruye el contenido
	  existente, pero SÍ incorpora de forma INCREMENTAL las secciones OPCIONALES recién seleccionadas que
	  aún falten (dedup por ``proposal_section``, respetando la ``sequence`` del Template, sin eliminar
	  nada al deseleccionar). Ver ``_incorporate_selected_optional_sections``.

	No escribe ``proposal_sections_snapshot``: el flujo nuevo no usa el snapshot JSON.
	"""
	if not getattr(doc, "proposal_template", None):
		return
	if force:
		doc.set("proposal_sections", _build_proposal_section_rows(doc))
		return
	# Inicialización automática: solo si el Template es nuevo/cambió Y no hay contenido existente que
	# perder. Si hay contenido y el Template cambió, la regeneración es EXPLÍCITA (confirmación en la UI →
	# `regenerate_sections_from_template`, force=True); un guardado normal jamás repuebla.
	existing = doc.get("proposal_sections") or []
	template_is_new = bool(doc.is_new()) or doc.has_value_changed("proposal_template")
	if template_is_new and not existing:
		doc.set("proposal_sections", _build_proposal_section_rows(doc))
		return
	# Contenido ya materializado: no se reconstruye, pero se incorporan incrementalmente las secciones
	# opcionales que el vendedor activó DESPUÉS de la materialización inicial (no destructivo).
	_incorporate_selected_optional_sections(doc)


def _incorporate_selected_optional_sections(doc) -> None:
	"""Agrega a ``proposal_sections`` SOLO las secciones OPCIONALES recién seleccionadas aún ausentes.

	Incorporación INCREMENTAL y NO destructiva durante el guardado nativo de la Quotation. Garantías:

	- Conserva íntegramente el contenido y las ediciones de las filas existentes (nunca las toca ni repuebla).
	- Agrega únicamente las opcionales que faltan, deduplicando por ``proposal_section``. Idempotente: tras
	  el primer guardado ya están presentes, de modo que guardados posteriores no duplican.
	- NO elimina secciones materializadas cuando se deselecciona una opción (solo agrega).
	- Reutiliza ``_build_proposal_section_rows`` para tomar los valores EFECTIVOS del Template (título,
	  contenido, ``sequence``), de modo que la nueva fila respeta la secuencia definida en el Template.
	- Reordena por ``sequence`` para que ``idx`` siga el orden canónico (mismo invariante que
	  ``_sync_proposal_section_sequence``): así la sección aparece en su posición semántica tanto en la
	  vista previa (ordena por ``idx``) como en el PDF (ordena por ``sequence``).
	"""
	selected_optional = {
		r.proposal_section for r in (doc.get("proposal_optional_sections") or []) if r.proposal_section
	}
	if not selected_optional:
		return
	present = {r.proposal_section for r in (doc.get("proposal_sections") or []) if r.get("proposal_section")}
	missing = selected_optional - present
	if not missing:
		return
	# La composición del Template aplica los mismos filtros/valores efectivos que la generación inicial;
	# tomamos SOLO las filas cuya Section está en `missing` (opcionales seleccionadas aún ausentes).
	appended = False
	for row in _build_proposal_section_rows(doc):
		if row.get("proposal_section") in missing:
			doc.append("proposal_sections", row)
			appended = True
	if appended:
		doc.get("proposal_sections").sort(key=_section_seq)


def _build_proposal_section_rows(doc) -> list:
	"""Filas de `proposal_sections` derivadas del Template (mismos filtros que el snapshot legacy).

	Ordena por ``sequence``, excluye Sections deshabilitadas, opcionales no seleccionadas y contenido
	vacío. Cada fila copia: ``proposal_section`` (Link a la Section origen), ``sequence``, ``title`` y
	``content`` EFECTIVOS (override del Template si aplica), ``hide_title`` e ``is_executive_summary``.
	Hard-fails si no puede leer una Section — sin fallback silencioso a maestros vivos.
	"""
	try:
		tmpl = frappe.get_doc("Proposal Template", doc.proposal_template)
		rows = []

		# Secciones opcionales activadas explícitamente en esta Quotation (Table MultiSelect).
		# Solo aplican a filas del Template marcadas como opcionales (include_by_default=0).
		selected_optional = {
			r.proposal_section for r in (doc.get("proposal_optional_sections") or []) if r.proposal_section
		}

		for row in sorted(tmpl.sections, key=lambda r: r.sequence or 0):
			try:
				ps = frappe.get_doc("Proposal Section", row.proposal_section)
			except Exception as e:
				frappe.throw(
					_("No se pudo leer la sección '{0}': {1}").format(row.proposal_section, str(e)),
					title=_("Error al materializar secciones"),
				)

			if not ps.enabled:
				continue

			# Sección opcional (include_by_default apagado): solo entra si la propuesta la activó.
			if not row.include_by_default and row.proposal_section not in selected_optional:
				continue

			content = row.custom_content if row.use_custom_content else ps.content
			if not content:
				continue

			rows.append(
				{
					"sequence": row.sequence or 0,
					"proposal_section": ps.name,
					"title": row.custom_title or ps.title or ps.section_name,
					"content": content,
					"hide_title": int(row.hide_title or 0),
					"page_break_before": int(row.get("page_break_before") or 0),
					"is_executive_summary": int(ps.is_executive_summary or 0),
				}
			)
		return rows

	except frappe.exceptions.ValidationError:
		raise  # re-raise frappe.throw calls
	except Exception as e:
		frappe.throw(
			_("No se pudieron materializar las secciones de la propuesta: {0}").format(str(e)),
			title=_("Error al materializar secciones"),
		)


def _convert_legacy_snapshot_to_rows(raw) -> list:
	"""Convierte UNA VEZ un `proposal_sections_snapshot` legacy (JSON) a filas `proposal_sections`.

	Compatibilidad de ENTRADA únicamente: al versionar una Rechazada histórica que aún NO tiene filas
	materializadas, su snapshot congelado se traduce a filas para el nuevo Draft (que desde entonces
	renderiza SOLO desde filas — no se mantiene un renderer legacy paralelo). Los documentos históricos
	no se modifican. Fail-closed: entradas sin contenido se descartan; si la Proposal Section de origen
	ya no existe, se conserva el contenido como fila manual (`proposal_section` vacío) sin romper el Link.
	"""
	if not (raw or "").strip():
		return []
	try:
		data = json.loads(raw)
	except _JSON_ERRORS:
		return []
	if not isinstance(data, list):
		return []
	rows = []
	for e in data:
		if not isinstance(e, dict):
			continue
		content = e.get("content") or ""
		if not content.strip():
			continue
		src = e.get("source_section") or ""
		rows.append(
			{
				"sequence": int(e.get("sequence") or 0),
				"proposal_section": src if (src and frappe.db.exists("Proposal Section", src)) else None,
				"title": e.get("title") or "",
				"content": content,
				"hide_title": int(e.get("hide_title") or 0),
				"is_executive_summary": int(e.get("is_executive_summary") or 0),
			}
		)
	rows.sort(key=lambda r: r["sequence"])
	return rows


@frappe.whitelist()
def get_template_optional_sections(template: str) -> list:
	"""Secciones OPCIONALES de un Proposal Template para el selector `proposal_optional_sections`.

	Fuente única de verdad: el Template. Devuelve solo las filas con ``include_by_default = 0`` cuya
	Proposal Section esté habilitada. Las filas ``include_by_default = 1`` entran automáticamente y no
	se listan aquí. Ordenadas por ``sequence``. Cada entrada: ``{name, title}``.
	"""
	if not template:
		return []
	rows = frappe.get_all(
		"Proposal Template Section",
		filters={
			"parent": template,
			"parenttype": "Proposal Template",
			"include_by_default": 0,
		},
		fields=["proposal_section"],
		order_by="sequence asc",
	)
	out = []
	for r in rows:
		if not r.proposal_section:
			continue
		ps = frappe.db.get_value(
			"Proposal Section",
			r.proposal_section,
			["name", "title", "section_name", "enabled"],
			as_dict=True,
		)
		if ps and ps.enabled:
			out.append({"name": ps.name, "title": ps.title or ps.section_name})
	return out


def _materialize_economics(
	doc,
	force: bool = False,
	*,
	rates: bool | None = None,
	costs: bool | None = None,
	behavior: bool | None = None,
) -> None:
	"""Materializa la economía de la propuesta en la Quotation Draft (patrón nativo, como la narrativa).

	Resuelve y persiste en las filas los valores económicos desde masters/configuración:
	tarifa laboral (Proposal Cost Matrix), costo externo (pricing nativo) y comportamiento económico
	(Proposal Settings). Desde ese momento son datos propios de la Quotation; cambios posteriores en los
	masters NO se propagan. ``docstatus=1`` los congela; el freeze ya no recalcula.

	- Sin ``force`` ni banderas: solo materializa las filas AÚN NO materializadas (marcador: ``*_source`` /
	  behavior presente). Un guardado normal no recalcula ni consulta masters.
	- ``force=True`` (reaplicación explícita en bloque): recalcula y reemplaza en TODAS las filas.
	- ``rates`` / ``costs`` / ``behavior`` (reaplicación SELECTIVA vía resync): cada dimensión se refresca
	  solo si su bandera es ``True``; las no seleccionadas se PRESERVAN. Cuando una bandera es ``None`` cae
	  al valor de ``force`` (retrocompatibilidad: el ``validate`` llama sin banderas → todo preserva).
	"""
	rates = force if rates is None else rates
	costs = force if costs is None else costs
	behavior = force if behavior is None else behavior
	_materialize_costing_rates(doc, rates)
	_materialize_item_costs(doc, costs)
	_materialize_economic_behavior(doc, behavior)


def _scope_rows_with_changed_grade(doc) -> set:
	"""Nombres de filas de ``quotation_scope_items`` cuya ``grade`` cambió respecto al último estado guardado
	(edición en Borrador). Vacío en documentos nuevos o formalizados. Permite recalcular SOLO las categorías
	editadas en un guardado normal, sin tocar las demás filas ni los costos congelados."""
	if doc.is_new() or doc.docstatus != 0:
		return set()
	before = doc.get_doc_before_save()
	if not before:
		return set()
	prev = {r.name: (r.get("grade") or None) for r in (before.get("quotation_scope_items") or [])}
	return {
		row.name
		for row in (doc.quotation_scope_items or [])
		if row.name in prev and (row.get("grade") or None) != prev[row.name]
	}


def _validate_scope_grade_changes(doc) -> None:
	"""ADR-0039 — controles server-side al cambiar la categoría de una actividad (no depende del JS):
	1. **Inmutabilidad:** si el documento está formalizado (docstatus!=0) y se intenta cambiar una categoría
	   (programáticamente), se rechaza; los costos congelados se preservan.
	2. **Comercializable:** la categoría nueva (no vacía) debe estar declarada comercializable para la Company.
	Una categoría comercializable SIN costo determinado puede capturarse en Borrador (conserva las advertencias
	y el bloqueo de formalización de ADR-0039)."""
	if doc.is_new():
		return
	before = doc.get_doc_before_save()
	if not before:
		return
	prev = {r.name: (r.get("grade") or None) for r in (before.get("quotation_scope_items") or [])}
	changed = [
		row
		for row in (doc.quotation_scope_items or [])
		if row.name in prev and (row.get("grade") or None) != prev[row.name]
	]
	if not changed:
		return
	if doc.docstatus != 0:
		frappe.throw(
			_("No se puede cambiar la categoría de una actividad en una propuesta formalizada."),
			title=_("Propuesta formalizada"),
		)
	from erpnext_proposals.erpnext_proposals.utils.configurator import get_commercial_grades

	commercial = set(get_commercial_grades(doc.get("company")))
	for row in changed:
		g = row.get("grade")
		if g and g not in commercial:
			frappe.throw(
				_("La categoría '{0}' no está habilitada como comercializable para la Company.").format(g),
				title=_("Categoría no comercializable"),
			)


def _materialize_costing_rates(doc, force: bool = False) -> None:
	"""Tarifa laboral por Scope Item desde Proposal Cost Matrix, persistida en la fila.

	Idempotente por presencia de ``rate_source`` (marcador de materializado; ``costing_rate=0`` es un 0
	legítimo, por eso el marcador es la fuente, no la tarifa). No escribe ``rate_locked`` (legacy).

	ADR-0039: la tarifa se resuelve por **categoría** (``Employee Grade``) vía Proposal Cost Matrix de la
	``Company`` de la Quotation (``get_category_cost``). Designation ya NO interviene en el costeo. Además de
	las filas aún no materializadas, se re-resuelven las filas cuya **categoría cambió** en este guardado
	(edición en Borrador); las demás se preservan (incluidos costos congelados de formalizados)."""
	from erpnext_proposals.erpnext_proposals.utils.cost_matrix import get_category_cost

	company = doc.get("company")
	regraded = _scope_rows_with_changed_grade(doc)
	for row in doc.quotation_scope_items or []:
		# Costeo/materialización: filas vendibles O internas de costo.
		if not (row.include_in_proposal or row.is_internal_cost_task):
			continue
		if not force and row.get("rate_source") and row.name not in regraded:
			continue  # ya materializada y sin cambio de categoría — no recalcular
		rate, source = get_category_cost(company, row.get("grade"))
		row.costing_rate = flt(rate)
		row.rate_source = source


def _materialize_item_costs(doc, force: bool = False) -> None:
	"""Costo EXTERNO por línea (Item vendido + Required Item), persistido en la fila.

	Aditivo al costo laboral. Idempotente por presencia de ``*_cost_source`` (marcador). Resuelve con el
	pricing NATIVO (``resolve_external_cost``: gate ``is_purchase_item`` → Item Price compra → last_purchase
	→ valuation). No escribe ``proposal_cost_locked`` / ``cost_locked`` (legacy)."""
	from erpnext_proposals.erpnext_proposals.utils.item_cost import resolve_external_cost

	txn = doc.get("transaction_date")
	company = doc.get("company")
	# ADR-0024: el costo externo se NORMALIZA a la moneda base de la Company (moneda canónica del análisis)
	# y se congela CON su trazabilidad de origen: importe base (``*_rate``) + moneda base (``*_currency``) +
	# importe original + moneda origen + FX usado (``*_source_amount``/``*_source_currency``/
	# ``*_exchange_rate``). Un costo congelado nunca queda como un ``180`` sin contexto. Estados irresolubles
	# (``sin_tipo_cambio``/``ambiguo_price_list``) se persisten como source (rate 0) para que el gate de
	# snapshot los bloquee al formalizar; nunca se degradan silenciosamente a un 0 que parezca ``sin_costo``.
	# Estados de costo "NO determinado": SOLO mientras la propuesta es EDITABLE (docstatus=0 Y workflow_state
	# "Borrador" — misma frontera de editabilidad del resto del módulo) se RE-RESUELVEN en cada guardado (no se
	# congelan como finales). Secuencia real: al incorporar un insumo cuyo Item Price aún no existía, la fila
	# quedaba pegada `sin_costo`/0; registrado el precio después, el siguiente guardado EN BORRADOR la actualiza.
	# Fuera de Borrador (En Revisión/Aprobada/Enviada al Cliente, aunque sigan en docstatus=0) NO se re-resuelve:
	# la economía ya revisada/aprobada es INMUTABLE. Un costo YA determinado (precio de compra/última compra/
	# valuación) PERMANECE siempre (idempotente, «un costo, un origen»). `docstatus=1` congela y el gate de
	# formalización bloquea costos no determinados.
	not_determined = {"", "sin_costo", "no_purchase", "sin_tipo_cambio", "ambiguo_price_list"}
	editable = doc.docstatus == 0 and doc.get("workflow_state") == "Borrador"
	for row in doc.get("items") or []:
		src = row.get("proposal_frozen_cost_source")
		if not force and src and not (editable and src in not_determined):
			continue  # ya materializada con costo determinado (o doc no editable)
		ec = resolve_external_cost(row.item_code, row.get("uom"), txn, company)
		_apply_external_cost(row, ec, "proposal_frozen_cost")
	for row in doc.get("required_items") or []:
		src = row.get("frozen_cost_source")
		if not force and src and not (editable and src in not_determined):
			continue  # ya materializada con costo determinado (o doc no editable)
		ec = resolve_external_cost(row.item, row.get("uom"), txn, company)
		_apply_external_cost(row, ec, "frozen_cost")


def _apply_external_cost(row, ec, prefix: str) -> None:
	"""Persiste el ``ExternalCost`` (ADR-0024) en la fila con trazabilidad completa. ``prefix`` es
	``proposal_frozen_cost`` (Quotation Item) o ``frozen_cost`` (Proposal Required Item)."""
	row.set(f"{prefix}_rate", flt(ec.amount or 0))
	row.set(f"{prefix}_source", ec.source)
	row.set(f"{prefix}_currency", ec.normalized_currency or "")
	row.set(f"{prefix}_source_amount", flt(ec.source_amount or 0))
	row.set(f"{prefix}_source_currency", ec.source_currency or "")
	row.set(f"{prefix}_exchange_rate", flt(ec.exchange_rate or 0))


def _materialize_row_economic(
	row, company, before_row, force, *, item_field, b, i, c, m, dist, state=None, src=None, ovr=None
) -> None:
	"""Materializa (o preserva) la economía de UNA fila. Reglas del overhaul NCE:

	- **Item swap** (``item_field`` cambió vs el guardado previo): limpia condiciones + estado y re-deriva
	  desde cero (precisión A: una excepción del producto anterior NUNCA se traslada).
	- **Edición manual en Borrador** (la preventa cambió un campo económico y la fila no es excepción ni
	  heredada): marca la fila como **excepción** para preservarla (no se vuelve a re-derivar).
	- **Excepción o heredado por versionado**: no se re-deriva (``force`` refresca solo lo heredado, nunca
	  una excepción manual).
	- En cualquier otro caso (auto): **re-deriva en cada guardado** -> corrige el staleness al cambiar el
	  Item/reglas/default. Sin resolución -> deja vacío (el gate de formalización bloquea; sin one_time).

	**Representación del estado:** Quotation Item usa un único ``state`` (``proposal_economic_state`` ∈
	derived/inherited/exception); los Required Items (DocType PROPIO, fuera de la consolidación) conservan
	``src`` (``economic_source``) + ``ovr`` (``economic_override``). Pasar exactamente uno de los dos modos."""
	item_code = row.get(item_field)
	if not item_code:
		return

	def _is_inherited():
		return row.get(state) == STATE_INHERITED if state else row.get(src) == SRC_INHERITED

	def _is_exception():
		return row.get(state) == STATE_EXCEPTION if state else bool(row.get(ovr))

	def _set_exception():
		row.set(state, STATE_EXCEPTION) if state else row.set(ovr, 1)

	def _clear_state():
		if state:
			row.set(state, "")
		else:
			row.set(src, "")
			row.set(ovr, 0)

	def _set_derived(resolved_source):
		if state:
			row.set(state, STATE_DERIVED)
		else:
			row.set(src, resolved_source)
			row.set(ovr, 0)

	if before_row is not None and before_row.get(item_field) != item_code:
		# Item sustituido: borrar toda condición previa y su estado (no arrastrar excepción obsoleta).
		for f in (b, i, m):
			row.set(f, "")
		row.set(c, 0)
		row.set(dist, 0)
		_clear_state()
	elif before_row is not None and not _is_exception() and not _is_inherited():
		if any(before_row.get(f) != row.get(f) for f in (b, i, c, m, dist)):
			_set_exception()  # excepción comercial capturada por la preventa (incluye distribución)
	if _is_exception() or (not force and _is_inherited()):
		return
	behavior, interval, count, source, distribute = _resolve_economic(item_code, company)
	if behavior:
		row.set(b, behavior)
		row.set(i, interval or "")
		row.set(c, int(count or 0))
		row.set(m, cint(_commitment_for_item(item_code, company) or 0))
		row.set(dist, int(bool(distribute)))
		_set_derived(source)
	else:
		# No resoluble: sin one_time implícito. Vacío -> assert_economic_snapshot_complete bloquea.
		for f in (b, i):
			row.set(f, "")
		row.set(c, 0)
		row.set(m, 0)
		row.set(dist, 0)
		_clear_state()


def _materialize_economic_behavior(doc, force: bool = False) -> None:
	"""Comportamiento económico efectivo por línea (ADR-0018 + overhaul NCE), persistido en la fila.

	Precedencia del valor (fuente ``_resolve_economic``): Item -> regla Company -> default Company; sin
	resolución la línea queda sin comportamiento (NO one_time implícito). Las auto-líneas se **re-derivan en
	cada guardado en Borrador** (corrige staleness); las excepciones manuales (``*_override``) y las
	condiciones **heredadas por versionado** (``*_source == inherited``) se preservan. Estampa además el
	ORIGEN (``*_source``) para la trazabilidad en «Vista previa rentabilidad». El plazo efectivo es
	``proposal_contract_term_months`` (nivel documento)."""
	company = doc.get("company")
	before = doc.get_doc_before_save()
	bmap = {r.name: r for r in (before.get("items") or [])} if before else {}
	for row in doc.get("items") or []:
		_materialize_row_economic(
			row,
			company,
			bmap.get(row.name),
			force,
			item_field="item_code",
			b="proposal_economic_behavior",
			i="proposal_billing_interval",
			c="proposal_billing_interval_count",
			m="proposal_commitment_months",
			dist="proposal_distribute_over_term",
			state="proposal_economic_state",
		)
	rmap = {r.name: r for r in (before.get("required_items") or [])} if before else {}
	for row in doc.get("required_items") or []:
		_materialize_row_economic(
			row,
			company,
			rmap.get(row.name),
			force,
			item_field="item",
			b="economic_behavior",
			i="billing_interval",
			c="billing_interval_count",
			m="commitment_months",
			src="economic_source",
			ovr="economic_override",
			dist="distribute_over_term",
		)


def assert_economic_snapshot_complete(doc) -> None:
	"""Validación CANÓNICA ÚNICA del invariante de producto: una propuesta formal nunca existe/avanza sin
	snapshot económico COMPLETO. Reutilizada por: ``on_quotation_before_submit`` (gate de formalización),
	las transiciones de workflow de propuestas submitted, y el contrato económico (``project_economics``).

	Exige que los valores estén MATERIALIZADOS por línea (flujo nuevo; no depende de flags de lock): cada
	Scope Item costable (vendible o interno de costo) con ``rate_source``; cada Item vendido con
	``proposal_frozen_cost_source`` + ``proposal_economic_behavior``; cada Required con ``frozen_cost_source``
	+ ``economic_behavior``. Si falta algo → fail-closed (nunca se opera con datos vivos). No repara ni
	reconstruye: solo detecta corrupción/regresión. (Nota: el marcador es el ``*_source`` —siempre no vacío
	tras materializar—, no la tarifa: ``costing_rate=0`` es un 0 legítimo; ver
	``economic_calendar._labor_rate_source``.)

	Solo aplica a propuestas FORMALES: las que se congelan tienen ``proposal_template`` (``freeze_proposal``
	retorna temprano sin template; y la transición a En Revisión / ``create_project`` lo exigen). Una
	Quotation SIN template no es una propuesta formal y nunca se congela → no se le exige snapshot (mismo
	gate que el freeze; evita falsos positivos en cálculos en vivo/aislados)."""
	if not doc.get("proposal_template"):
		return
	from erpnext_proposals.erpnext_proposals.utils.item_cost import UNRESOLVED_SOURCES

	missing = []
	for row in doc.get("quotation_scope_items") or []:
		if (row.get("include_in_proposal") or row.get("is_internal_cost_task")) and not row.get(
			"rate_source"
		):
			missing.append(f"Scope '{row.get('code') or row.get('scope_item')}': tarifa sin materializar")
	for row in doc.get("items") or []:
		if not row.get("proposal_frozen_cost_source"):
			missing.append(f"Item '{row.get('item_code')}': costo externo sin materializar")
		elif row.get("proposal_frozen_cost_source") in UNRESOLVED_SOURCES:
			# ADR-0024: costo externo irresoluble (sin tipo de cambio / lista de compra ambigua). No se
			# formaliza con un costo que no se pudo normalizar a moneda base.
			missing.append(
				f"Item '{row.get('item_code')}': costo externo irresoluble ({row.get('proposal_frozen_cost_source')})"
			)
		if not row.get("proposal_economic_behavior"):
			missing.append(f"Item '{row.get('item_code')}': sin proposal_economic_behavior")
	for row in doc.get("required_items") or []:
		if not row.get("frozen_cost_source"):
			missing.append(f"Required '{row.get('item')}': costo externo sin materializar")
		elif row.get("frozen_cost_source") in UNRESOLVED_SOURCES:
			missing.append(
				f"Required '{row.get('item')}': costo externo irresoluble ({row.get('frozen_cost_source')})"
			)
		if not row.get("economic_behavior"):
			missing.append(f"Required '{row.get('item')}': sin economic_behavior")
	if missing:
		frappe.throw(
			_(
				"Snapshot económico incompleto en {0}: una propuesta formal no puede existir ni avanzar sin "
				"congelamiento completo (fail-closed, sin datos vivos). Faltantes: {1}"
			).format(doc.name, "; ".join(missing[:8]))
		)
	_assert_economic_coherence(doc)


_VALID_BEHAVIORS = _ECONOMIC_BEHAVIORS
_VALID_INTERVALS = ("Month", "Year", "Week", "Day")


def _coherence_errors_for_line(label, behavior, interval, count, commitment, doc_term, distribute=False):
	"""Devuelve la lista de incoherencias de UNA línea económica (precisión E). No decide importes: valida
	la ESTRUCTURA (comportamiento/periodicidad/intervalos/compromiso/horizonte -> nº de pagos definible)."""
	errs = []
	if behavior not in _VALID_BEHAVIORS:
		errs.append(f"{label}: comportamiento económico inválido ({behavior!r})")
		return errs
	if behavior == "recurring":
		if interval not in _VALID_INTERVALS:
			errs.append(f"{label}: recurrente sin periodicidad válida (Month/Year/Week/Day)")
		if cint(count) <= 0:
			errs.append(f"{label}: recurrente sin número de intervalos por periodo (> 0)")
		if cint(commitment) <= 0 and cint(doc_term) <= 0:
			errs.append(
				f"{label}: recurrente sin horizonte (compromiso de línea ni plazo contractual) — el número de pagos queda indefinido"
			)
	elif behavior == ONE_TIME:
		# Cargo único: no admite periodicidad de facturación (contradicción clara).
		if interval or cint(count) > 0:
			errs.append(
				f"{label}: cargo único (one_time) no admite periodicidad/intervalos de facturación (configuración contradictoria)"
			)
		# Distribución sobre el plazo exige un horizonte válido (compromiso de línea o plazo del documento);
		# sin él la distribución degeneraría a Mes 0 → se bloquea con mensaje claro (precisión §4).
		if distribute and cint(commitment) <= 0 and cint(doc_term) <= 0:
			errs.append(
				f"{label}: distribución en el plazo activada pero sin horizonte (ni compromiso de línea ni plazo contractual) — no puede distribuirse"
			)
	# infrastructure (CAPEX): el motor lo proyecta con el plazo/financiamiento; puede llevar periodicidad de
	# amortización -> sin restricción estructural adicional aquí.
	return errs


def _assert_economic_coherence(doc) -> None:
	"""Valida la COHERENCIA del conjunto económico por línea antes de formalizar (precisión E del overhaul
	NCE). Complementa a ``assert_economic_snapshot_complete`` (que exige presencia): aquí se exige que las
	condiciones no sean contradictorias ni incompletas de forma que el nº de pagos / horizonte queden
	indefinidos. Una incoherencia IMPIDE la formalización con un mensaje que identifica el renglón. No
	introduce un estado «Pendiente» ni recupera el one_time implícito: la línea se corrige o no avanza."""
	if not doc.get("proposal_template"):
		return
	doc_term = cint(doc.get("proposal_contract_term_months"))
	errs = []
	for row in doc.get("items") or []:
		label = f"Item '{row.get('item_code')}'"
		errs += _coherence_errors_for_line(
			label,
			row.get("proposal_economic_behavior"),
			row.get("proposal_billing_interval"),
			row.get("proposal_billing_interval_count"),
			row.get("proposal_commitment_months"),
			doc_term,
			row.get("proposal_distribute_over_term"),
		)
	for row in doc.get("required_items") or []:
		label = f"Required '{row.get('item')}'"
		errs += _coherence_errors_for_line(
			label,
			row.get("economic_behavior"),
			row.get("billing_interval"),
			row.get("billing_interval_count"),
			row.get("commitment_months"),
			doc_term,
			row.get("distribute_over_term"),
		)
	# Alt 4: el plazo contractual es una DECISIÓN COMERCIAL; que sea inferior a un compromiso de línea NO
	# bloquea la formalización (el motor nunca trunca —horizonte = max(term, max_commitment…)—). La
	# incoherencia se informa con un aviso NO bloqueante en la evaluación económica (ver economic_calendar).
	if errs:
		frappe.throw(
			_(
				"Condiciones económicas incoherentes en {0}: corrige los renglones antes de formalizar. {1}"
			).format(doc.name, "; ".join(errs[:8]))
		)


def attach_proposal_pdfs(doc) -> None:
	"""Generate and attach PDF snapshots when proposal enters formal review.

	Genera Propuesta Comercial y Rentabilidad Estimada, ambas como ``File`` PRIVADO
	(``is_private=1``): son la evidencia formal de la propuesta y no deben quedar accesibles por URL
	pública. Los usuarios autorizados las abren/descargan normalmente desde los adjuntos de la
	Quotation (Frappe valida el permiso sobre el documento adjunto).
	PDF generation failure is non-blocking but logged with a visible warning.
	The snapshot JSON is the hard protection; the PDF is the evidence artifact.
	"""
	from erpnext_proposals.erpnext_proposals.utils.print_format import (
		resolve_commercial_print_format,
		resolve_sow_print_format,
	)

	commercial_pf = resolve_commercial_print_format(doc)
	_attach_pdf(
		doc,
		print_format=commercial_pf,
		filename=f"{commercial_pf} - {doc.name}",
		is_private=1,
	)
	_attach_pdf(
		doc,
		print_format="Rentabilidad Estimada",
		filename=f"Rentabilidad Estimada - {doc.name}",
		is_private=1,
	)
	# SOW: OTRA REPRESENTACIÓN del mismo contenido congelado. Mismo pipeline (_attach_pdf → renderer),
	# mismo snapshot, misma protección histórica. Solo se adjunta si la plantilla define un PF de SOW.
	sow_pf = resolve_sow_print_format(doc)
	if sow_pf:
		_attach_pdf(
			doc,
			print_format=sow_pf,
			filename=f"SOW - {doc.name}",
			is_private=1,
		)
	# Signal client to reload attachments once files are committed
	frappe.publish_realtime(
		"erpnext_proposals_pdfs_attached",
		{"doctype": doc.doctype, "name": doc.name},
		user=frappe.session.user,
		after_commit=True,
	)


def _attach_pdf(doc, print_format: str, filename: str, is_private: int) -> None:
	"""Generate a PDF from a Print Format and attach it to the Quotation."""
	try:
		from frappe.utils.file_manager import save_file

		from erpnext_proposals.erpnext_proposals.utils.official_document_protection import (
			INTERNAL_REPLACE_FLAG,
			OFFICIAL_FLAG_FIELD,
		)
		from erpnext_proposals.erpnext_proposals.utils.print_format import render_proposal_pdf

		# Genérico: aplica portada separada (2 renders + merge) si la Proposal Template lo pide y es su
		# Print Format comercial; en otro caso un solo render. No afecta otros Print Formats.
		pdf_bytes = render_proposal_pdf(doc, print_format)

		# Remove previous version(s) of this attachment if they exist. `save_file` añade un sufijo hash
		# al nombre, por lo que la coincidencia es por PREFIJO (`{filename}%`) + `attached_to`, NO por
		# nombre exacto (que nunca casa por el hash → duplicaba en cada regeneración). La coincidencia
		# NO filtra por `is_private`: cada documento (comercial / rentabilidad) tiene un prefijo de
		# nombre distinto, así que basta el prefijo para identificar sus versiones previas, y así un
		# re-freeze reemplaza también cualquier copia heredada guardada con otra privacidad (p. ej. un
		# comercial público de antes de que ambos pasaran a privados). La versión previa puede estar
		# marcada como documento oficial y protegida contra borrado; el reemplazo por el propio flujo de
		# generación se exime de forma explícita mediante INTERNAL_REPLACE_FLAG (única vía además de
		# Administrator). El flag se limpia inmediatamente.
		previous = frappe.get_all(
			"File",
			filters={
				"attached_to_doctype": doc.doctype,
				"attached_to_name": doc.name,
				"file_name": ["like", f"{filename}%"],
			},
			pluck="name",
		)
		for _prev in previous:
			frappe.flags[INTERNAL_REPLACE_FLAG] = True
			try:
				frappe.delete_doc("File", _prev, ignore_permissions=True)
			finally:
				frappe.flags[INTERNAL_REPLACE_FLAG] = False

		_official = save_file(
			fname=f"{filename}.pdf",
			content=pdf_bytes,
			dt=doc.doctype,
			dn=doc.name,
			is_private=is_private,
		)
		# Marcar inequívocamente el archivo como documento oficial de la propuesta (protegido).
		frappe.db.set_value("File", _official.name, OFFICIAL_FLAG_FIELD, 1, update_modified=False)

	except Exception as e:
		frappe.log_error(f"Error generating PDF '{print_format}' for {doc.name}: {e}")
		frappe.msgprint(
			_(
				"No se pudo generar el PDF '{0}'. El proceso continúa pero revisa los adjuntos manualmente."
			).format(print_format),
			indicator="orange",
			alert=True,
		)


@frappe.whitelist()
def get_proposal_documents_status(quotation: str) -> dict:
	"""Comprobación REAL de que los documentos oficiales de la propuesta ya fueron generados/adjuntados.

	Los documentos oficiales los produce ``attach_proposal_pdfs`` al congelar (Borrador → En Revisión):
	la propuesta comercial (privada, ``{formato efectivo} - {name}``) y la propuesta económica /
	Rentabilidad Estimada (privada, ``Rentabilidad Estimada - {name}``). ``save_file`` puede añadir un
	sufijo hash al nombre, por lo que la coincidencia es por PREFIJO. La generación es no-bloqueante
	(puede fallar), así que ``docstatus`` no basta: se verifica la existencia real de cada adjunto.

	Lo usa el botón ``Propuesta`` (JS) para ocultar las acciones de RE-GENERAR ("Imprimir …") de cada
	documento oficial una vez que ese documento existe, sin quitar el acceso a los adjuntos ya generados.
	"""
	from erpnext_proposals.erpnext_proposals.utils.print_format import resolve_commercial_print_format

	doc = frappe.get_doc("Quotation", quotation)
	doc.check_permission("read")

	def _attached(prefix: str, is_private: int) -> bool:
		return bool(
			frappe.db.exists(
				"File",
				{
					"attached_to_doctype": "Quotation",
					"attached_to_name": doc.name,
					"is_private": is_private,
					"file_name": ["like", f"{prefix}%"],
				},
			)
		)

	commercial_pf = resolve_commercial_print_format(doc)
	commercial = _attached(f"{commercial_pf} - {doc.name}", 1)
	rentabilidad = _attached(f"Rentabilidad Estimada - {doc.name}", 1)
	return {
		"commercial": commercial,
		"rentabilidad": rentabilidad,
		"official_present": commercial and rentabilidad,
	}

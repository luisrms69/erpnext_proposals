import json

import frappe
from frappe import _
from frappe.utils import add_days, add_months, cint, flt, getdate

from erpnext_proposals.erpnext_proposals.utils.permissions import assert_can_manage_proposals
from erpnext_proposals.erpnext_proposals.utils.phase import phase_sequence


def _parse_dep_codes(raw) -> list:
	"""Parsea el JSON congelado de códigos de Scope Items predecesores. Tolerante a valores vacíos."""
	if not raw:
		return []
	try:
		value = json.loads(raw)
	except ValueError, TypeError:
		return []
	return [str(c) for c in value if c] if isinstance(value, list) else []


def _offset_value(raw):
	"""Convierte el offset (Data nullable) a int, o None si NO hay offset explícito.

	Vacío/NULL → None (sin offset → se programa por dependencias o queda sin fecha).
	'0' → 0 (inicio explícito en la fecha de inicio del proyecto). ±N → int. La conversión a int
	ocurre solo aquí (al calcular), nunca se almacena convertido."""
	if raw is None:
		return None
	s = str(raw).strip()
	if s == "":
		return None
	try:
		return int(s)
	except ValueError:
		return None


# Nombre del Project: `Project.project_name` es Data (varchar 140), único.
_PROJECT_NAME_MAXLEN = 140
_PROJECT_NAME_SEP = " — "


def _build_project_name(customer_name: str, proposal_title, proposal_group) -> str:
	"""Nombre del Project con el **Proposal Group al FINAL** (Tema 2).

	- Base = `proposal_title` si existe; si no, `<customer> — <group>` (regla previa).
	- El Proposal Group se añade al final con el separador consistente de la app, salvo que la base **ya
	  termine** con ese group como sufijo inequívoco (precedido de espacio/guion) → no se duplica ni se recorta
	  ninguna palabra legítima.
	- Sin Proposal Group: se conserva el nombre base tal cual (sin guiones vacíos, `None` ni espacios sobrantes).
	- Respeta el límite del campo (140): si el nombre excede, se trunca **solo la base** de forma determinista,
	  conservando el Proposal Group completo al final.
	"""
	group = (proposal_group or "").strip()
	base = (proposal_title or "").strip()
	if not base:
		base = (
			f"{customer_name}{_PROJECT_NAME_SEP}{group}".strip() if group else (customer_name or "").strip()
		)
	if not group:
		return base[:_PROJECT_NAME_MAXLEN].rstrip() or "Proyecto"
	# ¿el group ya está al final como sufijo inequívoco (con separador delante o siendo el nombre completo)?
	already = base == group or (
		base.endswith(group) and base[-len(group) - 1 : -len(group)] in {" ", "-", "—"}
	)
	if already:
		if len(base) <= _PROJECT_NAME_MAXLEN:
			return base
		# Excede: conservar el group al final; truncar solo la cabecera.
		head_max = _PROJECT_NAME_MAXLEN - len(group) - 1
		head = base[: -len(group)].rstrip(" -—")
		return (f"{head[:head_max]} " if head_max > 0 else "") + group
	suffix = f"{_PROJECT_NAME_SEP}{group}"
	keep = _PROJECT_NAME_MAXLEN - len(suffix)
	if keep <= 0:
		return group[:_PROJECT_NAME_MAXLEN].strip()
	return f"{base[:keep].rstrip()}{suffix}"


def _resolve_project_type(quotation) -> str | None:
	"""Project Type inferido de los **paquetes de alcance** presentes en `required_items` (issue #55, commit 2).

	Cada Item-paquete puede declarar el custom field opcional `proposal_project_type`. Política **fail-closed**:
	0 tipos → ``None`` (Project sin tipo); 1 tipo distinto → ese tipo; **≥2 tipos distintos → bloquear** (nunca
	last-wins), identificando los paquetes y tipos en conflicto. Solo considera `required_items` (los paquetes),
	**nunca** `Quotation.items`: la metodología la define el paquete, no el servicio vendido.

	El guard `has_field` mantiene el comportamiento seguro (sin tipo) si el sitio aún no aplicó el custom field
	(`bench migrate`) — sin errores de columna inexistente."""
	if not frappe.get_meta("Item").has_field("proposal_project_type"):
		return None
	by_type: dict[str, list[str]] = {}
	for r in quotation.get("required_items") or []:
		if not r.item:
			continue
		pt = frappe.db.get_value("Item", r.item, "proposal_project_type")
		if pt:
			by_type.setdefault(pt, []).append(r.item)
	if not by_type:
		return None
	if len(by_type) == 1:
		return next(iter(by_type))
	detalle = "; ".join(f"{t} ← {', '.join(sorted(set(items)))}" for t, items in sorted(by_type.items()))
	frappe.throw(
		_(
			"No se puede crear el Proyecto: hay paquetes de alcance con tipos de proyecto distintos "
			"({0}). Deja un solo tipo de proyecto entre los paquetes antes de crear el Proyecto."
		).format(detalle)
	)


def _validate_scope_for_project(quotation) -> list:
	"""Preflight compartido por la creación y por el addendum: valida Proposal Template + que exista
	programa que generar (≥1 Item vendido o ≥1 fila ejecutable). Se ejecuta ANTES de resolver/crear
	cualquier Project, para no dejar un Project huérfano si un preflight falla. La fase dejó de ser
	obligatoria (ya no agrupa ni genera Tasks padre). Devuelve las filas ejecutables (hijas de scope)."""
	if not quotation.proposal_template:
		frappe.throw(_("La Cotización no tiene Proposal Template asignado."))
	# Filas ejecutables: vendibles O internas de costo (participan en costo y Tasks hijas).
	exec_rows = [
		r for r in quotation.quotation_scope_items if r.include_in_proposal or r.is_internal_cost_task
	]
	# Cada Item vendido genera su Task padre (con Task operativa si no tiene alcance), así que una
	# propuesta con Items vendidos SÍ genera Proyecto aunque sea de solo licenciamiento.
	if not exec_rows and not (quotation.get("items") or []):
		frappe.throw(
			_(
				"No hay Items vendidos ni actividades ejecutables en esta propuesta: no hay programa "
				"que generar para el Proyecto."
			)
		)
	return exec_rows


@frappe.whitelist()
def create_project_from_quotation(quotation_name: str):
	assert_can_manage_proposals()

	from erpnext_proposals.erpnext_proposals.utils.addendum import is_addendum_group
	from erpnext_proposals.erpnext_proposals.utils.proposal_versioning import (
		assert_can_create_project,
	)

	quotation = frappe.get_doc("Quotation", quotation_name)

	# Guard fail-closed: una addenda NUNCA crea Project. Su alcance se incorpora al Project raíz existente
	# mediante `apply_addendum_to_project` (aplicación explícita gobernada por PMO), nunca por esta ruta.
	if is_addendum_group(quotation.proposal_group):
		frappe.throw(
			_(
				"Una addenda no crea un Proyecto. Su alcance se incorpora al Proyecto de la propuesta raíz "
				"mediante la aplicación explícita de la addenda."
			)
		)

	assert_can_create_project(quotation)  # validates docstatus, state, superseded, project

	exec_rows = _validate_scope_for_project(quotation)

	# Project Type inferido de los paquetes (issue #55): se valida ANTES de crear nada — si hay ambigüedad,
	# se bloquea sin dejar Project a medias.
	resolved_project_type = _resolve_project_type(quotation)

	# ── Project (idempotente: reutiliza si ya existe) ──────────────────────────
	if quotation.proposal_project and frappe.db.exists("Project", quotation.proposal_project):
		project = frappe.get_doc("Project", quotation.proposal_project)
	else:
		customer = quotation.party_name
		customer_name = frappe.db.get_value("Customer", customer, "customer_name") or customer
		project_name = _build_project_name(customer_name, quotation.proposal_title, quotation.proposal_group)
		# Recovery: reutiliza si el Project existe pero la referencia no se guardó (fallo parcial).
		if frappe.db.exists("Project", project_name):
			project = frappe.get_doc("Project", project_name)
		else:
			project = frappe.get_doc(
				{
					"doctype": "Project",
					"project_name": project_name,
					"company": quotation.company,
					"customer": customer,
					"cost_center": quotation.proposal_cost_center or None,
					"expected_start_date": quotation.transaction_date,
					"status": "Open",
					"project_type": resolved_project_type or None,
				}
			)
			project.insert(ignore_permissions=True)
		frappe.db.set_value(
			"Quotation", quotation_name, "proposal_project", project.name, update_modified=False
		)

	res = _materialize_scope_into_project(quotation, project, exec_rows)
	# Contrato económico: espeja Project.estimated_costing con el autorizado (root recién creado) ANTES del
	# commit existente, para que un fallo económico no deje un Project económicamente incompleto.
	from erpnext_proposals.erpnext_proposals.utils.project_economics import sync_project_authorized_cost

	sync_project_authorized_cost(project.name)
	frappe.db.commit()  # nosemgrep
	# Nombre descriptivo del Project (no solo el id PROJ-####) para feedback/navegación en la UI.
	res["project_name"] = project.get("project_name") or project.name
	return res


def auto_create_project_on_won(quotation_name: str) -> None:
	"""Orquestador post-commit del **handoff operativo al ganar** (issue #39). Ejecuta en orden pasos
	**INDEPENDIENTES**, cada uno **fail-soft**: (1) Project · (2) Sales Order (según Proposal Settings) ·
	(3) correo de propuesta ganada. Un fallo en la generación/formalización de un documento **NO** aborta
	los demás pasos ni impide el correo; cada fallo se registra (Error Log) y es reintentable sin duplicar
	(guards por enlace existente). No crea un camino paralelo: reutiliza `create_project_from_quotation`,
	el mapeo nativo `make_sales_order` y el enqueue de `won_notification`."""
	# 1) Project — independiente.
	try:
		_create_project_on_won(quotation_name)
	except Exception:
		frappe.log_error(
			title="erpnext_proposals: handoff — fallo al crear Project",
			message=f"Quotation={quotation_name}\n{frappe.get_traceback()}",
		)
	# 2) Sales Order — independiente (según Proposal Settings).
	try:
		_maybe_create_sales_order_on_won(quotation_name)
	except Exception:
		frappe.log_error(
			title="erpnext_proposals: handoff — fallo al crear/formalizar Sales Order",
			message=f"Quotation={quotation_name}\n{frappe.get_traceback()}",
		)
	# 3) Correo — independiente de los pasos anteriores; nunca contiene información de fallos. Se omite para
	# addendas (no crean Project ni envían correo de ganada: el orquestador puede correr por una addenda con
	# ingreso solo para generar su OV — ADR-0040 — sin alterar el flujo de notificación de la propuesta raíz).
	try:
		from erpnext_proposals.erpnext_proposals.utils.addendum import is_addendum_group
		from erpnext_proposals.erpnext_proposals.utils.workflow_validations import (
			_maybe_enqueue_won_notification,
		)

		doc = frappe.get_doc("Quotation", quotation_name)
		if not is_addendum_group(doc.get("proposal_group")):
			_maybe_enqueue_won_notification(doc)
	except Exception:
		frappe.log_error(
			title="erpnext_proposals: handoff — fallo al encolar correo ganada",
			message=f"Quotation={quotation_name}\n{frappe.get_traceback()}",
		)


def _create_project_on_won(quotation_name: str) -> None:
	"""Paso 1 del handoff: crea el Project **reutilizando** `create_project_from_quotation` (idempotente,
	con preflights/Project Type/materialización). Guards re-chequeados (el estado pudo cambiar entre encolar
	y ejecutar): solo actúa si la Quotation sigue `Ganada` (`docstatus=1`), no es addenda y no tiene ya un
	Project. El botón manual sigue de respaldo."""
	from erpnext_proposals.erpnext_proposals.utils.addendum import is_addendum_group

	doc = frappe.get_doc("Quotation", quotation_name)
	if doc.docstatus != 1 or doc.get("workflow_state") != "Ganada":
		return
	if is_addendum_group(doc.proposal_group):
		return
	if doc.get("proposal_project") and frappe.db.exists("Project", doc.proposal_project):
		return
	res = create_project_from_quotation(quotation_name)
	# Feedback confiable (async): al crearse el Project, notificar al usuario que disparó la transición.
	frappe.publish_realtime(
		"erpnext_proposals_project_created",
		{
			"quotation": quotation_name,
			"project": res.get("project"),
			"project_name": res.get("project_name"),
			"tasks_created": res.get("tasks_created"),
		},
		user=frappe.session.user,
	)


def _has_additional_revenue(quotation) -> bool:
	"""¿La propuesta/addenda aporta INGRESO real? (algún renglón vendido con importe > 0). Es la base de la
	decisión de generar OV para una addenda (ADR-0040): solo las addendas con **ingreso adicional** generan su
	propia OV; las de solo costo o solo cronograma no."""
	return any(
		flt(it.get("net_amount") or it.get("amount") or (flt(it.get("rate")) * flt(it.get("qty")))) > 0
		for it in (quotation.get("items") or [])
	)


def _existing_sales_order_for(quotation_name: str) -> str | None:
	"""Nombre de una Sales Order (borrador o formalizada, NO cancelada) ya ligada a la Quotation por el mapeo
	nativo (`Sales Order Item.prevdoc_docname`). Base del guard de idempotencia: cubre OV creadas por este
	handoff, por reintentos o manualmente antes."""
	return frappe.db.get_value(
		"Sales Order Item", {"prevdoc_docname": quotation_name, "docstatus": ["<", 2]}, "parent"
	)


def _maybe_create_sales_order_on_won(quotation_name: str) -> None:
	"""Paso 2 del handoff: crea la Sales Order por **mapeo nativo** (`make_sales_order`) según Proposal
	Settings por Company. Idempotente: no crea si ya existe una OV ligada a la Quotation (manual o previa).
	El `project` y el `cost_center` (cabecera + renglones) los fija el hook `validate` existente
	(`_sync_project_from_quotation`) al insertar; la asignación es **silenciosa** (se mutea `msgprint` — los
	errores reales se elevan por excepción, no se mutean). Enlaza Project↔SO aunque la OV quede en borrador.
	Formalización opcional e independiente: si falla, la OV se conserva en borrador."""
	from erpnext_proposals.erpnext_proposals.utils.addendum import (
		is_addendum_group,
		resolve_root_group,
		resolve_root_project,
	)
	from erpnext_proposals.erpnext_proposals.utils.sales_order import _link_project_to_sales_order

	quotation = frappe.get_doc("Quotation", quotation_name)
	if quotation.docstatus != 1 or quotation.get("workflow_state") != "Ganada":
		return
	# Una addenda genera su PROPIA OV SOLO si aporta INGRESO ADICIONAL real; las de solo costo/cronograma no.
	# Respeta las MISMAS Proposal Settings (auto crear/formalizar) que la raíz y se liga al PROYECTO RAÍZ
	# (resuelto por el grupo raíz, NO por PMO). No crea otro Project (ese paso ya excluye addendas).
	is_addendum = is_addendum_group(quotation.get("proposal_group"))
	if is_addendum and not _has_additional_revenue(quotation):
		return
	company = quotation.get("company")
	if not company:
		return
	settings = frappe.db.get_value(
		"Proposal Settings",
		{"company": company},
		["auto_create_sales_order_on_won", "auto_submit_sales_order_on_won"],
		as_dict=True,
	)
	# Generación automática desactivada (o sin settings) → creación manual con el mecanismo existente.
	if not settings or not settings.auto_create_sales_order_on_won:
		return
	if _existing_sales_order_for(quotation_name):
		return  # idempotencia: ya hay OV ligada (manual, previa o de un reintento)

	from erpnext.selling.doctype.quotation.quotation import make_sales_order

	prev_mute = frappe.flags.mute_messages
	frappe.flags.mute_messages = True  # asignación silenciosa de project/cost_center en operación normal
	try:
		so = make_sales_order(quotation_name)
		# Addenda con ingreso: su OV se liga al PROYECTO RAÍZ (resuelto por el grupo raíz, no por PMO). Se fija
		# ANTES del insert: el hook `_sync_project_from_quotation` respeta un project explícito (`if not project`).
		# Si el root no es resoluble (estado transitorio), la OV se crea igual y se vincula al aplicar la addenda.
		if is_addendum:
			try:
				so.project = resolve_root_project(resolve_root_group(quotation.proposal_group))
			except Exception:
				pass
		# Centro de costo de la propuesta: AUTORITATIVO en la OV creada automáticamente. Se fija en cabecera y
		# renglones aquí (en la creación), porque el mapeo nativo / el validate de ERPNext pre-asignan a los
		# renglones el centro de costo por defecto de la Company (que puede diferir del de la propuesta). El hook
		# `_sync_project_from_quotation` NO sobrescribe un CC explícito de renglón (ver test_cost_center_guard),
		# por eso la autoridad se aplica en este punto de creación automática, no en el hook.
		pcc = quotation.get("proposal_cost_center")
		if pcc:
			so.cost_center = pcc
			for _it in so.items:
				_it.cost_center = pcc
		# delivery_date: en la GUI la captura el usuario; en el handoff automático se fija un default
		# neutro (= fecha del documento) para poder insertar el BORRADOR. El usuario lo ajusta antes de
		# formalizar. Sin esto, `validate_delivery_date` nativo bloquea el insert («Please enter Delivery Date»).
		if not so.get("delivery_date"):
			so.delivery_date = so.get("transaction_date") or frappe.utils.nowdate()
		so.flags.ignore_permissions = True
		so.insert(
			ignore_permissions=True
		)  # BORRADOR; el validate hook fija project + cost_center (+ renglones)
	finally:
		frappe.flags.mute_messages = prev_mute

	_link_project_to_sales_order(so)  # enlace Project↔SO aunque quede en borrador

	if settings.auto_submit_sales_order_on_won:
		# Savepoint explícito: a nivel top-level Frappe NO revierte automáticamente un submit fallido (el
		# `docstatus=1` ya se escribió antes de `on_submit`). Revertimos solo el submit para conservar el
		# BORRADOR ya insertado (el savepoint se toma DESPUÉS del insert, por lo que la OV draft persiste).
		savepoint = "ep_handoff_so_submit"
		frappe.db.savepoint(savepoint)
		try:
			so.submit()
		except Exception:
			# Formalización independiente: si falla, la OV se conserva en borrador; error registrado.
			frappe.db.rollback(save_point=savepoint)
			so.reload()
			frappe.log_error(
				title="erpnext_proposals: handoff — fallo al formalizar Sales Order (se conserva en borrador)",
				message=f"Quotation={quotation_name} SalesOrder={so.name}\n{frappe.get_traceback()}",
			)


def _origin_display(row) -> tuple:
	"""Nombre legible + qty + UOM de la ocurrencia origen de una fila de scope, por `(source_type,
	source_row)`. Solo lectura; sin campos nuevos. Fallback al item_code si no se resuelve."""
	if row.get("source_type") == "sold" and row.get("source_row"):
		qi = frappe.db.get_value("Quotation Item", row.source_row, ["item_name", "qty", "uom"], as_dict=True)
		if qi:
			return (qi.item_name or row.item_code, qi.qty, qi.uom)
	elif row.get("source_type") == "required" and row.get("source_row"):
		ri = frappe.db.get_value(
			"Proposal Required Item", row.source_row, ["item", "qty", "uom"], as_dict=True
		)
		if ri:
			return (frappe.db.get_value("Item", ri.item, "item_name") or ri.item, ri.qty, ri.uom)
	return (row.item_code, None, None)


def _scope_task_subject(row) -> str:
	"""Subject humano de la Task hija de scope: ``título — item_code`` (o solo el título). El subject
	"Entregar — <item>" de la Task operativa de un Item vendido sin alcance se arma en la materialización."""
	if row.item_code:
		return f"{row.title or row.code} — {row.item_code}"
	return row.title or row.code


def _assign_task_to_user(task_name: str, user: str | None, context: str = "") -> None:
	"""Asigna una Task recién creada a ``user`` con el mecanismo **nativo** de Frappe (``assign_to`` → ToDo +
	``_assign``, reconocido por PMO). No-op si ``user`` es vacío o el usuario no existe / está deshabilitado.
	Fail-soft: un fallo nunca rompe la materialización (se registra y sigue). Solo debe invocarse sobre Tasks
	**recién creadas** (nunca reutilizadas): así respeta asignaciones existentes y no duplica en reintentos;
	``assign_to`` además trae guard nativo de ToDo abierto duplicado."""
	if not user:
		return
	if not frappe.db.exists("User", user) or not frappe.db.get_value("User", user, "enabled"):
		return
	try:
		# `_add(ignore_permissions=True)`: la materialización es server-side y ya inserta las Tasks con
		# permisos ignorados; no queremos que el `check_permission` sobre el usuario de sesión (que depende
		# de su rol) bloquee la asignación. Trae el guard nativo de ToDo abierto duplicado.
		from frappe.desk.form.assign_to import _add as assign_to_add

		assign_to_add({"assign_to": [user], "doctype": "Task", "name": task_name}, ignore_permissions=True)
	except Exception:
		frappe.log_error(
			title="erpnext_proposals: fallo al asignar Task",
			message=f"Task={task_name} {context} user={user}\n{frappe.get_traceback()}",
		)


def _assign_scope_task(task_name: str, scope_item_code: str | None) -> None:
	"""Asigna una Task **hija de scope** recién creada al «Responsable de ejecución» (``default_assignee``)
	configurado en su Scope Item de origen. No aplica a Tasks padre ni —por esta vía— a las operativas; la
	asignación de la operativa «Entregar» se resuelve aparte por Item Group (`operative_assignee_rules`)."""
	if not scope_item_code:
		return
	_assign_task_to_user(
		task_name,
		frappe.db.get_value("Scope Item", scope_item_code, "default_assignee"),
		context=f"scope_item={scope_item_code}",
	)


def operative_occurrences(quotation) -> list:
	"""Lógica ÚNICA (solo lectura) que determina las **actividades operativas** que Proposals genera
	automáticamente: cada ocurrencia de Item **VENDIDO** sin alcance ejecutable propio produce **una**
	actividad operativa «Entregar — <item>» (ADR-0025), sin crear Scope Items.

	Extraída del bucle de materialización para que la consuman por igual la **generación de Project**
	(crea la Task) y la **evaluación económica** (la lista como esfuerzo), garantizando que ambas vean el
	MISMO conjunto desde una sola definición (no un mecanismo paralelo). Devuelve
	``[{source_row, item_code, subject, hours}]``. Las horas son **0** (el esfuerzo operativo todavía no se
	parametriza ni se congela). No escribe nada; sirve en Borrador, En Revisión y al generar el Project."""
	from erpnext_proposals.erpnext_proposals.utils.quotation import _source_rows

	# Mismo criterio de "fila ejecutable" que `_validate_scope_for_project` (include_in_proposal O interna de
	# costo), pero SIN sus validaciones que lanzan: esta función corre también en la evaluación (Borrador).
	exec_rows = [
		r
		for r in (quotation.get("quotation_scope_items") or [])
		if r.include_in_proposal or r.is_internal_cost_task
	]
	# Una ocurrencia vendida con ≥1 hija ejecutable propia (misma fila origen) YA tiene alcance → no genera
	# operativa. Independencia POR OCURRENCIA (Tema 1): el alcance ligado por `source_row` solo cubre esa línea.
	rows_with_children = {r.source_row for r in exec_rows if r.source_row}
	# Alcance capturado POR ITEM (sin `source_row`; p. ej. bolsa de horas / servicio vía
	# `capture.add_hours_bundle`→`_append_activities`, que liga por `item_code`, no por ocurrencia): cubre TODAS
	# las ocurrencias de ese `item_code`. Es el MISMO fallback de `item_code` que usa `_item_parent_task` al
	# materializar (sin él, una línea con alcance por item generaría un «Entregar» redundante — ADR-0038).
	item_codes_with_unlinked_children = {r.item_code for r in exec_rows if not r.source_row and r.item_code}
	out = []
	for src in _source_rows(quotation):
		if src["source_type"] != "sold":
			continue
		if src["source_row"] in rows_with_children or src["item_code"] in item_codes_with_unlinked_children:
			continue
		item_name, _q, _u = _origin_display(frappe._dict(src))
		out.append(
			{
				"source_row": src["source_row"],
				"item_code": src["item_code"],
				"subject": _("Entregar") + f" — {item_name or src['item_code']}",
				"hours": 0.0,
			}
		)
	return out


def procurement_occurrences(quotation) -> list:
	"""Actividades de **APROVISIONAMIENTO** (ADR-0038, punto 5) que Proposals genera en el Project al ganar:
	cada **componente externo** (``Proposal Required Item``) sin alcance ejecutable propio produce **una**
	actividad operativa «Aprovisionar — <item>». Es el **ancla operativa del requerimiento de adquisición**
	del que procede la compra **NATIVA** (Buying) — **no** crea Material Requests, **no** toca PMO, **no** suma
	costo (``hours=0``: el costo del componente ya se cuenta **una sola vez** como costo externo en la
	rentabilidad). Está **separada** de ``operative_occurrences`` (que alimenta la evaluación económica) para
	no interferir con ella: el aprovisionamiento es solo seguimiento operativo.

	La adquisición de los **productos VENDIDOS** NO pasa por aquí: su continuidad es la cadena nativa
	Quotation -> Orden de Venta -> Orden de Compra (identidad preservada, ``utils/purchase_order.py``);
	duplicar una Task de compra para ellos generaría un requerimiento redundante. Devuelve
	``[{source_row, item_code, subject, qty, uom}]`` -- una ocurrencia por fila de Required Item (independencia
	por ocurrencia, Tema 1: dos componentes del mismo Item maestro son filas distintas)."""
	# Un Required Item con alcance EJECUTABLE ya está representado por Tasks de ejecución (no es un simple
	# componente a comprar) → no genera «Aprovisionar». Se detecta por source_row (identidad por ocurrencia) y
	# también por item_code (robustez ante snapshots legacy con source_row vacío, que agrupan por item_code).
	exec_scope = [
		r
		for r in (quotation.get("quotation_scope_items") or [])
		if r.include_in_proposal or r.is_internal_cost_task
	]
	scope_source_rows = {r.source_row for r in exec_scope if r.source_row}
	scope_item_codes = {r.item_code for r in exec_scope if r.item_code}
	out = []
	for ri in quotation.get("required_items") or []:
		if not ri.item or ri.name in scope_source_rows or ri.item in scope_item_codes:
			continue
		# Canales que generan aprovisionamiento OPERATIVO aquí:
		#  - `material_request` (o `None`/vacío legacy): insumo externo → UNA actividad «Aprovisionar» en Mes 0.
		#  - `nce` (Inc-03, licenciamiento Microsoft): suscripción → aprovisionamiento inicial + RENOVACIONES
		#    (meses 0, term, 2·term… según la duración contractual y el término de la suscripción). Es solo
		#    seguimiento operativo (hours=0, SIN costo, SIN generar OC automática): la periodicidad de COMPRA/
		#    renovación es independiente de la de pago/facturación.
		# Se EXCLUYE `sales_order` (producto vendido → compra por la cadena nativa OV → OC; evita duplicar).
		channel = ri.get("provisioning_channel")
		if channel == "sales_order":
			continue
		if channel and channel not in ("material_request", "nce"):
			continue
		item_name = frappe.db.get_value("Item", ri.item, "item_name") or ri.item
		common = {
			"source_row": ri.name,
			"item_code": ri.item,
			"qty": ri.qty,
			"uom": ri.uom,
			# Identidad particular del componente (ADR-0038) para la actividad y la compra nativa.
			"manufacturer": ri.get("manufacturer"),
			"manufacturer_part_no": ri.get("manufacturer_part_no"),
			"supplier": ri.get("supplier"),
			"description": ri.get("description"),
		}
		offsets = _nce_renewal_offsets(quotation, ri) if channel == "nce" else [0]
		total = len(offsets)
		for idx, month in enumerate(offsets):
			if month == 0:
				subject = _("Aprovisionar") + f" — {item_name}"
			else:
				subject = (
					_("Renovar")
					+ f" — {item_name} ("
					+ _("renovación {0}/{1}, mes {2}").format(idx + 1, total, month)
					+ ")"
				)
			out.append(
				{
					**common,
					"subject": subject,
					"period_month": month,
					"renewal_index": idx,
					"renewal_count": total,
				}
			)
	return out


def _nce_renewal_offsets(quotation, ri) -> list:
	"""Meses (relativos al inicio del proyecto) en los que una suscripción NCE requiere compra/renovación
	(Inc-03): ``[0, term, 2·term, …]`` dentro de la DURACIÓN contractual, donde ``term`` = término de la
	suscripción del SKU (``Item.proposal_commitment_months``, p. ej. P1Y→12) y la duración = compromiso de
	la línea vendida de origen (o del propio Required Item), con respaldo en el plazo del documento.

	La periodicidad de RENOVACIÓN (recompra del SKU) es INDEPENDIENTE de la de pago/facturación. Ej.: SKU
	P1Y (term=12) contratado 36 meses → ``[0, 12, 24]`` (3 compromisos). Si ``term`` ≥ duración o falta
	información → ``[0]`` (solo aprovisionamiento inicial)."""
	term = cint(frappe.db.get_value("Item", ri.item, "proposal_commitment_months"))
	duration = 0
	if ri.get("requirement_kind") == "sold_mirror" and ri.get("source_item_row"):
		src = next(
			(it for it in (quotation.get("items") or []) if it.name == ri.get("source_item_row")), None
		)
		if src:
			duration = cint(src.get("proposal_commitment_months"))
	if not duration:
		duration = cint(ri.get("commitment_months"))
	if not duration:
		duration = cint(quotation.get("proposal_contract_term_months"))
	if term > 0 and duration > term:
		return list(range(0, duration, term))
	return [0]


def _procurement_task_description(act: dict) -> str:
	"""Descripción de la Task «Aprovisionar»: cantidad + identidad particular capturada (fabricante /
	No. de parte / proveedor / descripción), para la visibilidad operativa y la compra nativa (ADR-0038)."""
	lines = [_("Cantidad a adquirir: {0} {1}").format(act["qty"], act["uom"] or "")]
	if act.get("manufacturer"):
		lines.append(_("Fabricante: {0}").format(act["manufacturer"]))
	if act.get("manufacturer_part_no"):
		lines.append(_("No. de parte: {0}").format(act["manufacturer_part_no"]))
	if act.get("supplier"):
		lines.append(_("Proveedor sugerido: {0}").format(act["supplier"]))
	if act.get("description"):
		lines.append(act["description"])
	return "\n".join(lines)


def _materialize_scope_into_project(quotation, project, exec_rows) -> dict:
	"""Materializa el programa sobre un Project **ya resuelto**: una Task padre (`is_group=1`) por cada
	**ocurrencia de Item contratada**, con sus Scope Items ejecutables como Tasks hijas; si una ocurrencia
	**vendida** no tiene alcance ejecutable, una única **Task operativa** inicial (sin crear Scope Items
	artificiales). NO crea Project y NO hace `frappe.db.commit()` (composable: el caller decide la
	transacción). Idempotente por `(project, source_quotation_item_row, is_group=1)` para el padre,
	`(project, source_quotation_item_row, is_group=0)` para la Task operativa, y
	`(project, source_quotation_scope_item)` para las hijas de scope: reejecutar —o reaplicar la misma
	addenda— no duplica. La fase ya NO agrupa ni es obligatoria."""
	from erpnext_proposals.erpnext_proposals.utils.quotation import _source_rows

	counters = {
		"parent_created": 0,
		"parent_reused": 0,
		"tasks_created": 0,
		"tasks_skipped": 0,
	}

	# Ocurrencias (filas origen) del documento, con orden y metadatos para el padre-por-Item.
	occ_rows = _source_rows(quotation)
	occ_order = {src["source_row"]: i for i, src in enumerate(occ_rows)}
	occ_meta = {src["source_row"]: src for src in occ_rows}
	item_parent_by_row: dict = {}
	# Grupos COMPARTIDOS por Project (uno por tipo de actividad operativa), para NO proliferar una Task padre
	# por cada producto. Clave = subject estable del grupo.
	shared_groups: dict = {}

	def _shared_group_task(label: str) -> str:
		"""Task padre ÚNICA por Project (``is_group=1``) que agrupa actividades operativas del mismo tipo
		(p. ej. «Aprovisionamiento externo», «Entrega de productos»), en lugar de un grupo por cada producto.
		Idempotente por ``(project, subject=label, is_group=1)`` sin fila origen; reutiliza en reintentos y
		adendas. No se asigna a nadie (los responsables viven en las Tasks hijas).

		**No** fija ``source_quotation``: el grupo es un agregador de PROYECTO que puede abarcar ocurrencias de
		varias materializaciones (Won + addendas), y ERPNext re-guarda el padre al insertar cada hija
		(``Task.populate_depends_on``), revalidando sus enlaces. Pinnearlo a una sola Quotation lo rompería si
		esa Quotation se elimina o si el grupo se reutiliza entre materializaciones. La trazabilidad vive en las
		Tasks hijas (``source_quotation`` + ``source_quotation_item_row``)."""
		if label in shared_groups:
			return shared_groups[label]
		existing = frappe.db.get_value(
			"Task",
			{
				"project": project.name,
				"is_group": 1,
				"subject": label,
				"source_quotation_item_row": ["in", ("", None)],
			},
			"name",
		)
		if existing:
			counters["parent_reused"] += 1
			name = existing
		else:
			grp = frappe.get_doc(
				{
					"doctype": "Task",
					"subject": label,
					"project": project.name,
					"is_group": 1,
					"expected_time": 0,
					"status": "Open",
					"source_quotation_item_row": "",
				}
			)
			grp.insert(ignore_permissions=True)
			counters["parent_created"] += 1
			name = grp.name
		shared_groups[label] = name
		return name

	def _item_parent_task(source_row: str, item_code: str | None = None) -> str:
		"""Task padre por **ocurrencia de Item** (`is_group=1`). Idempotente por
		`(project, source_quotation_item_row, is_group=1)` — inequívocamente distinta de la Task operativa
		(`is_group=0`) aunque compartan `source_quotation_item_row`. PMO puede editar/ampliar sin romper la
		identidad (el campo es read-only y no se toca).

		Defensa en profundidad: si la fila de alcance llega SIN `source_row` (p. ej. un snapshot heredado que
		no se re-vinculó), se agrupa por `item_code` y el `subject` NUNCA queda vacío — así una referencia
		ausente no provoca `MandatoryError: subject` ni colapsa Items distintos en un mismo padre."""
		group_key = source_row or f"__item__:{item_code or ''}"
		if group_key in item_parent_by_row:
			return item_parent_by_row[group_key]
		# `occ_meta` indexa por `source_row`; si falta, conservar el `item_code` real de la fila (no perderlo)
		# para que `_origin_display` resuelva un subject legible en vez de None.
		src = occ_meta.get(source_row) or {"item_code": item_code}
		subject, _q, _u = _origin_display(frappe._dict(src))
		subject = subject or src.get("item_code") or item_code or source_row or _("Actividades del proyecto")
		if source_row:
			existing = frappe.db.get_value(
				"Task",
				{"project": project.name, "source_quotation_item_row": source_row, "is_group": 1},
				"name",
			)
		else:
			# Sin fila origen: identidad estable por item_code (vía subject) dentro del Project; agrupa las
			# filas del mismo Item en un único padre y no duplica en reintentos del job.
			existing = frappe.db.get_value(
				"Task",
				{
					"project": project.name,
					"is_group": 1,
					"subject": subject,
					"source_quotation_item_row": ["in", ("", None)],
				},
				"name",
			)
		if existing:
			counters["parent_reused"] += 1
			name = existing
		else:
			parent = frappe.get_doc(
				{
					"doctype": "Task",
					"subject": subject,
					"project": project.name,
					"is_group": 1,
					"expected_time": 0,
					"status": "Open",
					"source_quotation": quotation.name,
					"source_quotation_item_row": source_row,
				}
			)
			parent.insert(ignore_permissions=True)
			counters["parent_created"] += 1
			name = parent.name
		item_parent_by_row[group_key] = name
		return name

	# Orden: por ocurrencia (orden del documento), luego fase (sub-orden cuando exista), scope e idx.
	exec_rows.sort(
		key=lambda r: (occ_order.get(r.source_row, 1 << 30), phase_sequence(r.phase), r.sequence or 0, r.idx)
	)

	# Nodos contratados con su Task, para los pasos de dependencias y programación. Incluye Tasks
	# reutilizadas de una corrida previa: un reintento completa deps/fechas faltantes sin duplicar.
	contracted: list = []  # [{scope, source_row, task, parent, offset, duration, milestone, dep_codes}]
	# Resolución de dependencias por OCURRENCIA (Tema 1): (source_row, scope_code) -> Task; y todas las
	# materializaciones de cada scope_code, para el fallback único (sin last-wins ni regla cross-item).
	task_by_row_scope: dict = {}
	task_by_scope_all: dict = {}

	for row in exec_rows:
		parent = _item_parent_task(row.source_row, row.get("item_code"))
		# Idempotencia de la hija: por referencia guardada o por trazabilidad.
		if row.project_task and frappe.db.exists("Task", row.project_task):
			task_name = row.project_task
			counters["tasks_skipped"] += 1
		else:
			existing_child = frappe.db.get_value(
				"Task", {"project": project.name, "source_quotation_scope_item": row.name}, "name"
			)
			if existing_child:
				frappe.db.set_value(
					"Quotation Scope Item", row.name, "project_task", existing_child, update_modified=False
				)
				task_name = existing_child
				counters["tasks_skipped"] += 1
			else:
				subject = _scope_task_subject(row)
				desc_parts = []
				if row.description:
					desc_parts.append(row.description)
				if row.deliverable:
					desc_parts.append(f"<p><strong>Entregable:</strong></p>{row.deliverable}")
				# Perfil ejecutor para la Task operativa (PMO): categoría (Employee Grade, ADR-0039); fallback al
				# Designation histórico si la fila congelada aún no tiene categoría.
				profile = row.get("grade") or row.get("designation")
				if profile:
					desc_parts.append(f"<p><strong>Perfil:</strong> {profile}</p>")

				task = frappe.get_doc(
					{
						"doctype": "Task",
						"subject": subject,
						"project": project.name,
						"parent_task": parent,
						"is_group": 0,
						"expected_time": row.estimated_hours or 0,
						"description": "".join(desc_parts),
						"status": "Open",
						"is_milestone": 1 if row.is_milestone else 0,
						"source_quotation": quotation.name,
						"source_quotation_item_row": row.source_row,
						"source_quotation_scope_item": row.name,
					}
				)
				task.insert(ignore_permissions=True)
				counters["tasks_created"] += 1
				frappe.db.set_value(
					"Quotation Scope Item", row.name, "project_task", task.name, update_modified=False
				)
				task_name = task.name
				# Asignación nativa al Responsable de ejecución del Scope Item (solo en creación → no duplica
				# en reintentos ni pisa asignaciones existentes). `row.scope_item` = Link al Scope Item del
				# catálogo, poblado tanto para alcance de Item vendido como de paquete (Required Item).
				_assign_scope_task(task_name, row.scope_item)

		contracted.append(
			{
				"scope": row.scope_item or row.name,
				"source_row": row.get("source_row"),
				"task": task_name,
				"parent": parent,
				"offset": row.planned_start_offset_days,
				"duration": row.planned_duration_days,
				"milestone": 1 if row.is_milestone else 0,
				"dep_codes": row.dependency_scope_item_codes,
			}
		)
		if row.scope_item and task_name:
			task_by_row_scope[(row.get("source_row"), row.scope_item)] = task_name
			task_by_scope_all.setdefault(row.scope_item, []).append(task_name)

	# ── Task operativa inicial: una por cada actividad operativa de la lógica COMPARTIDA ──
	# `operative_occurrences` es la MISMA función que consume la evaluación económica (una sola definición):
	# ocurrencia VENDIDA sin alcance ejecutable → «Entregar — <item>», SIN crear Scope Items. El output (subject,
	# padre, 0 h, idempotencia) es idéntico al previo. Idempotente por (project, source_quotation_item_row, is_group=0).
	for act in operative_occurrences(quotation):
		source_row = act["source_row"]
		# Un producto VENDIDO sin alcance ejecutable solo aporta su «Entregar»: no justifica una Task padre
		# propia. Todas las «Entregar» cuelgan de un único grupo «Entrega de productos» (evita la
		# proliferación de grupos por producto). Los productos CON alcance conservan su padre por Item.
		parent = _shared_group_task(_("Entrega de productos"))
		if frappe.db.get_value(
			"Task",
			{"project": project.name, "source_quotation_item_row": source_row, "is_group": 0},
			"name",
		):
			counters["tasks_skipped"] += 1
			continue
		# La Task operativa hereda SOLO la fecha de inicio = ancla del Project (`expected_start_date`), para
		# que entre al cronograma con un punto de partida; NO se le asigna fin (el PMO lo define al planear).
		# Idempotente: el guard de arriba evita re-crearla, así que nunca sobrescribe una fecha ya puesta.
		op_task = frappe.get_doc(
			{
				"doctype": "Task",
				"subject": act["subject"],
				"project": project.name,
				"parent_task": parent,
				"is_group": 0,
				"expected_time": act["hours"],
				"exp_start_date": project.get("expected_start_date") or None,
				"status": "Open",
				"source_quotation": quotation.name,
				"source_quotation_item_row": source_row,
			}
		)
		op_task.insert(ignore_permissions=True)
		counters["tasks_created"] += 1
		# Responsable configurable de la operativa por Item Group del producto (reutiliza Proposal Settings →
		# `operative_assignee_rules`). Sin regla para ese grupo → sin asignar (comportamiento por defecto). Solo
		# en creación → no duplica en reintentos. Independiente de las asignaciones de scope (COORD-* / Tony).
		from erpnext_proposals.erpnext_proposals.utils.quotation import _operative_assignee_for_item

		_assign_task_to_user(
			op_task.name,
			_operative_assignee_for_item(act["item_code"], quotation.company),
			context=f"operativa item={act['item_code']}",
		)

	# ── Actividades de APROVISIONAMIENTO de componentes externos (ADR-0038, punto 5) ──
	# Cada Proposal Required Item sin alcance ejecutable → «Aprovisionar — <item>» (is_group=0), ancla
	# operativa del requerimiento de adquisición; de aquí procede la compra NATIVA (Buying), SIN auto-MR y
	# SIN tocar PMO. hours=0 (el costo del componente ya se cuenta una vez en rentabilidad → sin duplicidad).
	# Trazabilidad: source_quotation + source_quotation_item_row (= fila del Required Item) + cantidad/uom en la
	# descripción. Idempotente por (project, source_quotation_item_row, is_group=0); el namespace de source_row
	# de los Required Items es distinto del de las líneas vendidas, así que NO colisiona con «Entregar».
	for act in procurement_occurrences(quotation):
		source_row = act["source_row"]
		# Todos los aprovisionamientos (productos, servicios, licencias, insumos, subcontrataciones de
		# terceros) cuelgan de una ÚNICA Task padre «Aprovisionamiento externo», en lugar de un grupo por
		# producto. Cada hija conserva su responsable, su trazabilidad y su fecha de compromiso.
		parent = _shared_group_task(_("Aprovisionamiento externo"))
		# Idempotente por (project, source_row, subject, is_group=0): el `subject` distingue el aprovisionamiento
		# inicial de cada RENOVACIÓN NCE (Inc-03), así varias ocurrencias del mismo renglón NO se colapsan en una.
		if frappe.db.get_value(
			"Task",
			{
				"project": project.name,
				"source_quotation_item_row": source_row,
				"is_group": 0,
				"subject": act["subject"],
			},
			"name",
		):
			counters["tasks_skipped"] += 1
			continue
		from erpnext_proposals.erpnext_proposals.utils.quotation import _operative_assignee_for_item

		# Fecha de compromiso = inicio del Project + offset del periodo (renovaciones en meses 0, term, 2·term…).
		base_start = project.get("expected_start_date")
		exp_start = add_months(base_start, act.get("period_month") or 0) if base_start else None
		proc_task = frappe.get_doc(
			{
				"doctype": "Task",
				"subject": act["subject"],
				"project": project.name,
				"parent_task": parent,
				"is_group": 0,
				"expected_time": 0,
				"exp_start_date": exp_start,
				"description": _procurement_task_description(act),
				"status": "Open",
				"source_quotation": quotation.name,
				"source_quotation_item_row": source_row,
			}
		)
		proc_task.insert(ignore_permissions=True)
		counters["tasks_created"] += 1
		_assign_task_to_user(
			proc_task.name,
			_operative_assignee_for_item(act["item_code"], quotation.company),
			context=f"aprovisionamiento item={act['item_code']}",
		)

	# ── 2º paso idempotente: dependencias nativas (Task.depends_on / Task Depends On) ──
	dep_edges = _resolve_native_dependencies(contracted, task_by_row_scope, task_by_scope_all, counters)

	# ── Programación de fechas (offset o propagación por predecesoras) ──
	undatable = _schedule_tasks(project, contracted, dep_edges)

	# ── Rango de cada Task padre (envelope de sus hijas) + rango del Project ──
	# Se pasan TODOS los padres materializados: por Item (scope) Y los grupos compartidos («Entrega de
	# productos», «Aprovisionamiento externo»). El rollup lee las hijas persistidas en BD, así incluye las
	# operativas «Entregar» y las de aprovisionamiento (que no están en `contracted`) y es robusto.
	_rollup_parent_dates(set(item_parent_by_row.values()) | set(shared_groups.values()), project)

	return {
		"project": project.name,
		"parent_tasks_created": counters["parent_created"],
		"parent_tasks_reused": counters["parent_reused"],
		"tasks_created": counters["tasks_created"],
		"tasks_skipped": counters["tasks_skipped"],
		"dependencies_created": counters.get("deps_created", 0),
		"dependencies_ambiguous": counters.get("deps_ambiguous", 0),
		# Tasks realmente no fechables (sin offset y sin predecesora con fecha): no se inventan fechas.
		"undatable_tasks": undatable,
		# Project Type inferido desde paquetes (issue #55); None si ningún paquete lo declara.
		"project_type": project.get("project_type"),
	}


def apply_addendum_to_project(quotation: str, project: str) -> dict:
	"""Aplica una **addenda canónica Ganada** a un Project **existente** (apply-split, ADR-0019 §7.1).

	**Fase 1 — SIEMPRE:** asocia `proposal_project` y sincroniza la economía autorizada del Project. Se
	ejecuta para toda addenda válida y Ganada, aunque NO tenga scope ejecutable (económica-only, costo
	absorbido, solo Required, delta $0 o puramente contractual). **Fase 2 — SOLO si hay scope ejecutable**
	(`include_in_proposal` O `is_internal_cost_task`): valida y materializa los Scope Items como Tasks
	(reuse + dedup). Sin scope ejecutable: la addenda queda correctamente aplicada con 0 Tasks (no se
	inventan Tasks).

	Contrato consumido por `pmo` Change Control (ADR-0005) vía `frappe.get_attr` — **server-side, NO
	whitelisted** (PMO no lo llama por HTTP). Garantía estructural: **nunca crea un Project** (llama a la
	primitive sobre un Project ya resuelto). **NO** hace commit: es atómico con la transacción externa del
	request de PMO (un fallo en cualquier fase revierte asociación + sync + materialización juntas).

	Autoridades separadas: la Quotation `Ganada` aporta la autoridad **comercial** (validada por
	`assert_can_create_project`: submitted + Ganada + no superseded + single-live del grupo); el permiso
	`write` sobre el Project destino aporta la autoridad **operacional** (con `pmo` instalado, sus hooks P4
	lo vuelven owner-only, sin que `erpnext_proposals` dependa de `pmo`). No se exige Proposals Manager.

	Devuelve el mismo resumen (dict) que la materialización. Lanza `frappe.throw`/`PermissionError` en
	fallo; PMO propaga la excepción y NO marca el CR como aplicado."""
	from erpnext_proposals.erpnext_proposals.utils.proposal_versioning import assert_can_create_project

	if not project or not frappe.db.exists("Project", project):
		frappe.throw(_("El Project destino ({0}) no existe.").format(project or "—"))
	project_doc = frappe.get_doc("Project", project)
	# Autoridad operacional: escritura efectiva sobre el Project destino (con pmo, P4 => owner-only).
	project_doc.check_permission("write")

	quotation_doc = frappe.get_doc("Quotation", quotation)
	# Autoridad comercial + invariantes de versión (reutilizado, sin duplicar guards). Para una addenda,
	# `assert_can_create_project` valida single-live DENTRO de su propio grupo ROOT-ADD-NN: ADD-01 y ADD-02
	# son grupos/versionados independientes.
	assert_can_create_project(quotation_doc)

	# Semántica de addenda (contrato canónico, centralizado en utils.addendum): si la Quotation pertenece
	# al namespace -ADD-NN, el Project destino NO es arbitrario. Se deriva el ROOT, se resuelve el Project
	# desde la propuesta raíz Ganada vigente (nunca por nombre) y DEBE coincidir exactamente con el `project`
	# recibido. Una addenda nunca crea Project (esta primitive no tiene rama de creación).
	from erpnext_proposals.erpnext_proposals.utils.addendum import (
		is_addendum_group,
		resolve_root_group,
		resolve_root_project,
	)

	# Opción A (contrato económico): SOLO addendas canónicas «ROOT-ADD-NN» pueden aplicarse a un Project
	# existente. Una propuesta de grupo normal nunca es un "cambio" aplicable → el modelo queda por
	# construcción «1 Project = 1 raíz + N addendas», que hace válido el invariante de root única.
	if not is_addendum_group(quotation_doc.proposal_group):
		frappe.throw(
			_(
				"apply_addendum_to_project solo acepta addendas canónicas «ROOT-ADD-NN». Una Cotización de "
				"grupo normal ({0}) no puede aplicarse a un Project existente."
			).format(quotation_doc.proposal_group)
		)
	root = resolve_root_group(quotation_doc.proposal_group)
	resolved_project = resolve_root_project(root)
	if project != resolved_project:
		frappe.throw(
			_(
				"El Project recibido ({0}) no coincide con el Project de la propuesta raíz ({1}). "
				"Una addenda solo puede aplicarse al Project de su grupo raíz."
			).format(project, resolved_project)
		)

	# Coherencia con el Project destino (invariantes que la creación garantiza por construcción).
	if quotation_doc.company != project_doc.company:
		frappe.throw(
			_("La Company de la Cotización ({0}) no coincide con la del Project ({1}).").format(
				quotation_doc.company, project_doc.company
			)
		)
	if quotation_doc.party_name != project_doc.customer:
		frappe.throw(
			_("El Customer de la Cotización ({0}) no coincide con el del Project ({1}).").format(
				quotation_doc.party_name, project_doc.customer
			)
		)
	if quotation_doc.proposal_project and quotation_doc.proposal_project != project:
		frappe.throw(
			_("La Cotización ya está asociada a otro Project ({0}).").format(quotation_doc.proposal_project)
		)

	# ── Apply-split (ADR-0019 §7.1, Change Control v2 B2) ────────────────────────────────────────────
	# Fase 1 — SIEMPRE: asociar + sincronizar economía. Se ejecuta para TODA addenda válida y Ganada,
	# aunque NO tenga scope ejecutable. La asociación se escribe ANTES del sync porque el contrato
	# económico identifica las addendas aplicadas por proposal_project==project: recomputa el autorizado
	# COMPLETO (root + addendas aplicadas) y espeja Project.estimated_costing. Sin commit interno: un fallo
	# aquí (o en la Fase 2) revierte asociación + estimated_costing + Tasks con la transacción externa.
	if not quotation_doc.proposal_project:
		frappe.db.set_value("Quotation", quotation, "proposal_project", project, update_modified=False)
	from erpnext_proposals.erpnext_proposals.utils.project_economics import sync_project_authorized_cost

	sync_project_authorized_cost(project)

	# Fase 2 — SOLO si la addenda aporta TRABAJO NUEVO, con el MISMO criterio que la creación del root:
	# ≥1 Item vendido (→ padre-Item + Task operativa si no trae Scope) o ≥1 fila ejecutable (→ Tasks de
	# Scope). Una addenda **exclusivamente económica** (sin Items vendidos: solo Required / delta $0 /
	# contractual) queda aplicada con 0 Tasks. Una licencia nueva NO es un ajuste económico. La addenda es
	# DELTA (no re-enuncia el alcance de la raíz) → sin padres duplicados.
	has_new_work = bool(quotation_doc.get("items")) or any(
		r.include_in_proposal or r.is_internal_cost_task for r in quotation_doc.quotation_scope_items
	)
	if has_new_work:
		exec_rows = _validate_scope_for_project(quotation_doc)
		result = _materialize_scope_into_project(quotation_doc, project_doc, exec_rows)
		result["scope_materialized"] = True
		return result

	return {
		"project": project,
		"parent_tasks_created": 0,
		"parent_tasks_reused": 0,
		"tasks_created": 0,
		"tasks_skipped": 0,
		"dependencies_created": 0,
		"dependencies_ambiguous": 0,
		"undatable_tasks": [],
		"project_type": project_doc.get("project_type"),
		"scope_materialized": False,
	}


def _resolve_native_dependencies(
	contracted: list, task_by_row_scope: dict, task_by_scope_all: dict, counters: dict
) -> dict:
	"""Traduce los códigos congelados en dependencias nativas Task.depends_on. Idempotente y **por
	OCURRENCIA** (Tema 1):

	1. Resuelve el predecesor dentro de la MISMA fila origen (misma ocurrencia comercial): si el Scope Item
	   dependiente y su predecesor provienen de la misma ocurrencia, se enlaza `S1@fila → S2@fila`.
	2. Si no hay materialización del predecesor en esa ocurrencia pero el predecesor es **único** en toda la
	   propuesta, se usa esa única materialización (caso no repetido / intra-item de una sola ocurrencia).
	3. Si el predecesor tiene **varias** materializaciones y ninguna en la ocurrencia actual (dependencia
	   cross-ocurrencia ambigua), **NO** se elige arbitrariamente (se elimina el last-wins) → se omite y se
	   cuenta en `deps_ambiguous`. No se inventa una regla cross-item.

	- Solo crea la relación si AMBAS Tasks existen dentro del mismo Project (predecesora contratada).
	- Omite predecesores no contratados y evita duplicar relaciones existentes.
	- Valida ciclos sobre el subgrafo contratado antes de escribir (rollback si hay ciclo).
	Devuelve el grafo {task_sucesora: set(task_predecesora)} para la etapa de programación.
	"""
	dep_edges: dict = {}
	ambiguous = 0
	for node in contracted:
		task = node["task"]
		src_row = node.get("source_row")
		for pcode in _parse_dep_codes(node["dep_codes"]):
			ptask = task_by_row_scope.get((src_row, pcode))  # 1) misma ocurrencia
			if not ptask:
				cands = task_by_scope_all.get(pcode, [])
				if len(cands) == 1:
					ptask = cands[0]  # 2) predecesor único → sin ambigüedad
				elif len(cands) > 1:
					ambiguous += 1  # 3) cross-ocurrencia ambiguo → no inventar; omitir
					continue
			if not ptask or ptask == task:  # no contratada o auto-referencia → omitir
				continue
			dep_edges.setdefault(task, set()).add(ptask)

	_assert_no_task_cycle(dep_edges, [n["task"] for n in contracted])

	created = 0
	for stask, ptasks in dep_edges.items():
		existing = set(
			frappe.get_all("Task Depends On", filters={"parenttype": "Task", "parent": stask}, pluck="task")
		)
		to_add = ptasks - existing
		if not to_add:
			continue
		doc = frappe.get_doc("Task", stask)
		for pt in sorted(to_add):
			doc.append("depends_on", {"task": pt})
		doc.save(ignore_permissions=True)
		created += len(to_add)
	counters["deps_created"] = created
	counters["deps_ambiguous"] = ambiguous
	return dep_edges


def _assert_no_task_cycle(dep_edges: dict, all_tasks: list) -> None:
	"""Kahn sobre el subgrafo contratado. Si no se pueden ordenar todos los nodos → hay ciclo."""
	nodes = set(all_tasks)
	preds = {t: set(dep_edges.get(t, set())) & nodes for t in nodes}
	indeg = {t: len(preds[t]) for t in nodes}
	succ: dict = {t: [] for t in nodes}
	for t, ps in preds.items():
		for p in ps:
			succ[p].append(t)
	queue = [t for t in nodes if indeg[t] == 0]
	seen = 0
	while queue:
		t = queue.pop()
		seen += 1
		for s in succ[t]:
			indeg[s] -= 1
			if indeg[s] == 0:
				queue.append(s)
	if seen != len(nodes):
		frappe.throw(
			_("Dependencia cíclica entre Tasks del Proyecto: no se puede programar. Revise el catálogo.")
		)


def _topo_order(tasks: list, preds: dict) -> list:
	"""Orden topológico (Kahn) para procesar cada Task después de sus predecesoras contratadas."""
	indeg = {t: len(preds[t]) for t in tasks}
	succ: dict = {t: [] for t in tasks}
	for t, ps in preds.items():
		for p in ps:
			succ[p].append(t)
	queue = [t for t in tasks if indeg[t] == 0]
	order = []
	while queue:
		t = queue.pop(0)
		order.append(t)
		for s in succ[t]:
			indeg[s] -= 1
			if indeg[s] == 0:
				queue.append(s)
	return order


def _schedule_tasks(project, contracted: list, dep_edges: dict) -> list:
	"""Programa exp_start_date/exp_end_date por Task. Orden (por diseño):

	1. Offset EXPLÍCITO (Data no vacío, incluye '0') → fecha = Project.expected_start_date + offset
	   (admite negativos). '0' inicia en la fecha de inicio del proyecto.
	2. Sin offset pero con predecesoras fechadas → inicio = día siguiente al fin más tardío de ellas
	   (el orden topológico repite la resolución por dependencias hasta no poder calcular más).
	3. Sin offset y sin predecesora fechada → sin fechas (no se inventan); se reporta.

	Vacío y '0' son distintos: vacío = sin offset (regla 2/3); '0' = inicio explícito (regla 1).

	Fin: hito -> exp_end_date = exp_start_date; normal con duracion -> inicio + max(dur,1) - 1;
	con inicio pero sin duración → mismo día (mínimo determinista para encadenar sucesoras).
	"""
	nodes = {n["task"]: n for n in contracted}
	preds = {t: set(dep_edges.get(t, set())) & set(nodes) for t in nodes}
	project_start = getdate(project.expected_start_date) if project.expected_start_date else None

	start_by_task: dict = {}
	end_by_task: dict = {}
	undatable: list = []

	for task in _topo_order(list(nodes), preds):
		node = nodes[task]
		offset = _offset_value(node["offset"])
		start = None
		if offset is not None and project_start is not None:
			# 1) Offset explícito (incluye '0') → fecha de inicio del proyecto + offset.
			start = add_days(project_start, offset)
		elif offset is None:
			# 2) Sin offset → día siguiente al fin más tardío de sus predecesoras YA fechadas.
			#    El orden topológico garantiza que las predecesoras contratadas ya se resolvieron
			#    (equivale a repetir la resolución por dependencias hasta no poder calcular más).
			pred_ends = [end_by_task[p] for p in preds[task] if end_by_task.get(p)]
			if pred_ends:
				start = add_days(max(pred_ends), 1)

		if start is None:
			# 4) Ni offset explícito ni predecesora fechada → sin fechas; se reporta.
			undatable.append({"task": task, "subject": node["scope"]})
			continue

		start = getdate(start)
		if node["milestone"]:
			end = start
		elif node["duration"]:
			end = add_days(start, max(int(node["duration"]), 1) - 1)
		else:
			end = start  # inicio conocido sin duración → 1 día calendario (determinista)
		end = getdate(end)

		start_by_task[task] = start
		end_by_task[task] = end
		frappe.db.set_value(
			"Task",
			task,
			{"exp_start_date": start, "exp_end_date": end, "is_milestone": 1 if node["milestone"] else 0},
			update_modified=False,
		)

	# Guardar en el nodo para el roll-up de padres.
	for node in contracted:
		node["_start"] = start_by_task.get(node["task"])
		node["_end"] = end_by_task.get(node["task"])
	return undatable


def _rollup_parent_dates(parent_task_names, project) -> None:
	"""Rango de cada Task padre-Item = **envelope real de sus Tasks hijas persistidas** (`is_group=0`):
	inicio = `min(exp_start_date de hijas con inicio)`, fin = `max(exp_end_date de hijas con fin)`.

	**Inicio y fin son INDEPENDIENTES:** un padre cuyas hijas tienen inicio pero **ninguna** tiene fin recibe
	**solo inicio** (no se inventa fin); si alguna tiene fin, el padre refleja el más tardío. Un padre sin
	ninguna hija fechada no recibe fechas.

	Lee las fechas **persistidas en BD** (no solo las calculadas en esta corrida), de modo que incluye las
	Task operativas «Entregar» —que NO están en `contracted`— y es **idempotente/robusto** ante hijas
	creadas en corridas previas o con fechas editadas manualmente (el envelope refleja esos valores reales).
	Solo escribe los campos que calcula (nunca borra una fecha existente del padre).

	Además fija el **fin del Project** (`expected_end_date`) como el fin más tardío del plan. El inicio del
	Project se mantiene como su ancla (`expected_start_date` = fecha de la Cotización); **no se toca aquí**.
	"""
	all_ends: list = []
	for parent in parent_task_names:
		children = frappe.get_all(
			"Task",
			filters={"parent_task": parent, "is_group": 0},
			fields=["exp_start_date", "exp_end_date"],
		)
		starts = [getdate(c.exp_start_date) for c in children if c.exp_start_date]
		ends = [getdate(c.exp_end_date) for c in children if c.exp_end_date]
		updates: dict = {}
		if starts:
			updates["exp_start_date"] = min(starts)
		if ends:
			updates["exp_end_date"] = max(ends)
		if updates:
			frappe.db.set_value("Task", parent, updates, update_modified=False)
		all_ends.extend(ends)
	# Fin del Project = fin más tardío del plan (contiene todas las fases). Solo si hay fechas de fin.
	if all_ends:
		frappe.db.set_value(
			"Project", project.name, {"expected_end_date": max(all_ends)}, update_modified=False
		)

import frappe
from frappe import _
from frappe.utils import flt, now_datetime


def on_quotation_validate_workflow(doc, method=None):
	"""
	Handles workflow-related validation and traceability for Quotation.

	Called on every validate (Frappe v16 does not fire before_workflow_action
	server-side — it is a JavaScript-only event). State transition is detected
	by comparing doc.workflow_state against the persisted value.
	"""
	if doc.is_new():
		return

	old_state = doc.get_value_before_save("workflow_state") or "Borrador"
	new_state = doc.workflow_state or "Borrador"

	if old_state == new_state:
		return  # regular save, not a workflow transition

	_on_workflow_transition(doc, old_state, new_state)


def _on_workflow_transition(doc, old_state: str, new_state: str):
	"""Dispatch validation and traceability logic based on the state transition."""

	# Defensa en profundidad (invariante de producto): una propuesta ya submitted+congelada no puede avanzar
	# por workflow si su economía congelada está incompleta (corrupción/regresión). Misma validación canónica
	# que el submit y el contrato económico. Se EXCLUYE la transición Borrador→En Revisión: es la que
	# SUBMIT+congela (Frappe fija docstatus=1 ANTES de validar, y el freeze corre en esta misma transición y
	# en before_submit); esa ruta la valida `on_quotation_before_submit` DESPUÉS del freeze.
	if doc.docstatus == 1 and not (old_state == "Borrador" and new_state == "En Revision"):
		from erpnext_proposals.erpnext_proposals.utils.quotation import assert_economic_snapshot_complete

		assert_economic_snapshot_complete(doc)

	# Motivo de rechazo OBLIGATORIO desde el SERVIDOR, para AMBAS transiciones a Rechazada
	# («Rechazar» desde En Revisión y «Rechazar por Cliente» desde Enviada al Cliente). Garantía
	# server-side fail-closed: aunque se intente por API o cualquier otra vía, sin motivo la transición
	# NO se completa. El flujo normal lo setea atómicamente en `proposal_rejection.reject_proposal` antes
	# de aplicar la transición; este guard es la red de seguridad.
	if new_state == "Rechazada" and not (doc.get("proposal_revision_reason") or "").strip():
		frappe.throw(_("El motivo de rechazo es obligatorio para rechazar la propuesta."))

	# Borrador → En Revision: validate + warn. Los PDF oficiales NO se generan aquí.
	# Note: Rechazada → Borrador is impossible at doc level since Rechazada has
	# doc_status=1. Frappe blocks all transitions from submitted to draft natively.
	if old_state == "Borrador" and new_state == "En Revision":
		_validate_blocking(doc)
		_warn_non_blocking(doc)
		# Los PDF oficiales se generan en `on_quotation_on_submit` (hook `on_submit`), DESPUÉS de que Frappe
		# persista docstatus=1, para renderizarlos desde el estado CONGELADO ya comprometido (is_frozen=True →
		# snapshot congelado) y NO desde el estado en vuelo del `validate` (que leía docstatus=0 por re-fetch y
		# marcaba el documento oficial como «Borrador»). El gate de completitud vive en
		# on_quotation_before_submit (assert_economic_snapshot_complete).
		return

	# En Revision → Aprobada or Rechazada: fill reviewer traceability
	if old_state == "En Revision" and new_state in ("Aprobada", "Rechazada"):
		_fill_traceability(doc, new_state)
		return

	# → Ganada: handoff operativo (issue #39, Fase 1). La DETECCIÓN de la transición ocurre aquí (en
	# validate), pero la ACCIÓN (crear Project) se DIFIERE con enqueue_after_commit=True para no producir
	# efectos secundarios antes de persistir la transición ni revertir `Ganada` si el Project falla.
	if new_state == "Ganada":
		# Invariante: toda Quotation que llega a «Ganada» DEBE crear su Project y programa (fail-closed).
		# La notificación a PMO NO se encola aquí: se encadena al FINAL de `auto_create_project_on_won`
		# (tras crear y vincular el Project), para garantizar el orden Project→correo sin duplicar ni crear
		# un mecanismo nuevo. Ver `_maybe_enqueue_won_notification`, reutilizado desde ese job.
		_ensure_project_on_won(doc)
		return


def _ensure_project_on_won(doc) -> None:
	"""Invariante funcional: **toda Quotation que llega a «Ganada» DEBE crear su Project y programa**. La
	creación ya NO es opcional — el antiguo toggle ``auto_create_project_on_won`` queda **DEPRECADO** (no se
	lee). Se valida SINCRÓNICAMENTE el programa dentro de la transición (fail-closed): si no puede construirse,
	`frappe.throw` revierte la transición y la Quotation **no** queda «Ganada» sin Project. La creación real se
	encola **post-commit** (idempotente), por lo que un fallo posterior no deja estado inconsistente: la
	transición ya quedó validada.

	Addendas: una addenda NUNCA crea Project (su alcance se aplica al Project raíz por
	`apply_addendum_to_project`, no por esta vía). Pero una addenda con **ingreso adicional** real DEBE generar
	su propia OV al ganar (ADR-0040), sin depender de PMO: se encola el MISMO handoff post-commit (el paso de
	Project se auto-excluye para addendas; solo corre el paso de OV). Las addendas de solo costo/cronograma no
	encolan nada."""
	from erpnext_proposals.erpnext_proposals.utils.addendum import is_addendum_group
	from erpnext_proposals.erpnext_proposals.utils.project import _has_additional_revenue

	if is_addendum_group(doc.get("proposal_group")):
		# Sin prerrequisitos de Project (la addenda no lo crea); solo se encola si hay ingreso adicional real.
		if doc.get("company") and _has_additional_revenue(doc):
			_enqueue_won_handoff(doc)
		return
	if not doc.get("company"):
		return
	# Prerrequisitos del programa (fail-closed, ANTES del commit de la transición): template + ≥1 fila
	# ejecutable o Item vendido (`_validate_scope_for_project`) y Project Type no ambiguo
	# (`_resolve_project_type`). El abastecimiento/compra ya NO impone prerrequisito (ADR-0026): un Item
	# comprable sin alcance genera su Task operativa, no requiere Scope de compra configurado.
	from erpnext_proposals.erpnext_proposals.utils.project import (
		_resolve_project_type,
		_validate_scope_for_project,
	)

	_validate_scope_for_project(doc)
	_resolve_project_type(doc)
	_enqueue_won_handoff(doc)


def _enqueue_won_handoff(doc) -> None:
	"""Encola (post-commit, idempotente) el handoff `auto_create_project_on_won`. El job corre como el usuario
	que dispara la transición (`frappe.enqueue` captura `frappe.session.user`) y no revierte la transición ya
	validada. Para una propuesta raíz crea Project + OV + correo; para una addenda con ingreso, solo su OV
	(los pasos de Project y correo se auto-excluyen para addendas)."""
	frappe.enqueue(
		"erpnext_proposals.erpnext_proposals.utils.project.auto_create_project_on_won",
		quotation_name=doc.name,
		enqueue_after_commit=True,
		queue="short",
		job_name=f"auto_create_project_on_won::{doc.name}",
	)


def _maybe_enqueue_won_notification(doc) -> None:
	"""Issue #39, Fase 1 (2ª acción): si la Company tiene ``send_won_notification_email`` activo y un correo
	destino configurado, encola el envío del correo de propuesta ganada. **Se invoca al FINAL de
	``auto_create_project_on_won``** (tras crear y vincular el Project), no en la transición: así el correo
	siempre ve el Project ya creado. ``enqueue_after_commit=True`` lo dispara tras el commit final del job.
	Idempotencia/anti-duplicado: el job que lo invoca retorna temprano si el Project ya existía + dedup nativo
	(``job_id`` + ``deduplicate=True``), sin DocType/estado/log propio. Si el toggle está ON pero falta el
	correo (config inválida), no encola. El job corre como el usuario capturado por ``frappe.enqueue``."""
	company = doc.get("company")
	if not company:
		return
	s = frappe.db.get_value(
		"Proposal Settings",
		{"company": company},
		["send_won_notification_email", "won_notification_email"],
		as_dict=True,
	)
	if not s or not s.send_won_notification_email or not s.won_notification_email:
		return
	frappe.enqueue(
		"erpnext_proposals.erpnext_proposals.utils.won_notification.send_won_notification_email",
		quotation_name=doc.name,
		enqueue_after_commit=True,
		queue="short",
		job_id=f"won_notification::{doc.name}",
		deduplicate=True,
	)


def _validate_blocking(doc):
	from erpnext_proposals.erpnext_proposals.utils.addendum import is_addendum_group

	errors = []

	if not doc.proposal_template:
		errors.append(_("La Cotización debe tener un Proposal Template asignado."))

	if not doc.proposal_cost_center:
		errors.append(_("La Cotización debe tener un Proposal Cost Center asignado."))

	# Gate de venta neta: obligatorio SOLO para propuestas root (grupo normal). Una addenda `ROOT-ADD-NN`
	# puede tener net_total 0 (cambio de costo/plan/absorción o puramente contractual); exigirle venta neta > 0
	# bloquearía formalizarla. `proposal_template` y `proposal_cost_center` siguen siendo obligatorios para
	# ambos (requisito de formalización — ver ADR-0015 de pmo / ADR-0019 §7.1). Change Control v2, bloque B1.
	if not is_addendum_group(doc.get("proposal_group")) and not flt(doc.net_total):
		errors.append(_("La venta neta no puede ser cero."))

	# ADR-0039: no se formaliza una propuesta que use una categoría COMERCIALIZABLE (declarada en Proposal
	# Settings) cuyo costo representativo no esté determinado (incompleta/sin_datos). No infla margen con un
	# costo parcial o nulo. Las categorías no comercializables no bloquean aquí.
	from erpnext_proposals.erpnext_proposals.utils.configurator import commercial_grade_cost_issues

	costable = [
		r
		for r in (doc.get("quotation_scope_items") or [])
		if r.include_in_proposal or r.is_internal_cost_task
	]
	for grade, status in commercial_grade_cost_issues(doc.get("company"), [r.get("grade") for r in costable]):
		errors.append(_("Categoría comercializable '{0}' sin costo determinado ({1}).").format(grade, status))

	if errors:
		frappe.throw("<br>".join(errors), title=_("No se puede avanzar en el flujo"))


def _warn_non_blocking(doc):
	from erpnext_proposals.erpnext_proposals.utils.cost_matrix import get_category_cost

	# Filas costables = las mismas que costea el reporte (vendibles O internas de costo).
	scope_rows = [r for r in doc.quotation_scope_items if r.include_in_proposal or r.is_internal_cost_task]

	# Costo laboral incompleto = filas SIN tarifa resoluble. El costeo es `horas x tarifa(categoría)`:
	# `get_category_cost` resuelve por la Company + Employee Grade en Proposal Cost Matrix (ADR-0039). Solo se
	# marca incompleto cuando la categoría no tiene costo usable (incompleta/sin_datos → 0).
	company = doc.get("company")
	missing_rate = sum(1 for r in scope_rows if not flt(get_category_cost(company, r.get("grade"))[0]))

	company_currency = (
		frappe.db.get_value("Company", doc.company, "default_currency") if doc.company else None
	)

	msgs = []
	if missing_rate:
		msgs.append(
			_(
				"{0} tarea(s) sin tarifa de costo resoluble (categoría sin costo) — costo laboral incompleto."
			).format(missing_rate)
		)
	if company_currency and doc.currency != company_currency:
		msgs.append(
			_("Moneda de Quotation ({0}) difiere de moneda base ({1}).").format(
				doc.currency, company_currency
			)
		)

	if msgs:
		frappe.msgprint(
			"<br>".join(msgs),
			title=_("Advertencias de costeo"),
			indicator="orange",
			alert=True,
		)


def _fill_traceability(doc, new_state: str):
	"""Fill reviewer/approver fields when transitioning to Aprobada or Rechazada.

	Uses frappe.db.set_value to ensure the fields are written directly to DB.
	This bypasses any submitted-doc field restriction in Frappe's save pipeline.
	"""
	user = frappe.session.user
	now = now_datetime()

	updates = {
		"proposal_reviewed_by": user,
		"proposal_reviewed_on": now,
	}

	if new_state == "Aprobada":
		updates["proposal_approved_by"] = user
		updates["proposal_approved_on"] = now

	frappe.db.set_value("Quotation", doc.name, updates, update_modified=False)

	# Keep in-memory doc in sync
	doc.proposal_reviewed_by = user
	doc.proposal_reviewed_on = now
	if new_state == "Aprobada":
		doc.proposal_approved_by = user
		doc.proposal_approved_on = now

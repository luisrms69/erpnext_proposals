# Copyright (c) 2025, Consultoria en Negocios y Aplicaciones and contributors
# For license information, please see license.txt

"""Rechazo de propuesta con captura OBLIGATORIA y ATÓMICA del motivo (Acuerdo / ADR-0037).

Reutiliza el campo existente `proposal_revision_reason` como «motivo de rechazo de ESTA versión»
(capturado al Rechazar, en el doc rechazado). El motivo y la transición de workflow ocurren en la MISMA
transacción (sin commit intermedio): si la transición falla, el motivo se revierte. Soporta las dos
transiciones existentes: «Rechazar» (En Revisión) y «Rechazar por Cliente» (Enviada al Cliente).
"""

import frappe
from frappe import _
from frappe.model.workflow import apply_workflow

from erpnext_proposals.erpnext_proposals.utils.permissions import assert_can_manage_proposals

_REJECT_ACTIONS = ("Rechazar", "Rechazar por Cliente")


@frappe.whitelist()
def reject_proposal(quotation: str, reason: str, action: str = "Rechazar") -> str:
	"""Rechaza la propuesta `quotation` aplicando `action` y registrando `reason` (obligatorio) de forma
	atómica. El motivo se escribe en `proposal_revision_reason` del doc rechazado con
	`frappe.db.set_value(update_modified=False)` (mismo patrón que `_fill_traceability`, sortea la
	restricción de documento submitted); acto seguido se aplica la transición en la misma transacción."""
	assert_can_manage_proposals()
	reason = (reason or "").strip()
	if not reason:
		frappe.throw(_("El motivo de rechazo es obligatorio para rechazar la propuesta."))
	if action not in _REJECT_ACTIONS:
		frappe.throw(_("Acción de rechazo inválida: {0}").format(action))

	doc = frappe.get_doc("Quotation", quotation)

	# 1) Persistir el motivo en el doc rechazado (campo existente). update_modified=False: no altera el
	#    timestamp. Escritura directa → inmutable por docstatus/allow_on_submit en el flujo normal.
	frappe.db.set_value("Quotation", doc.name, "proposal_revision_reason", reason, update_modified=False)
	doc.proposal_revision_reason = reason  # in-memory en sync para el guard de la transición

	# 2) Transición de workflow en la MISMA transacción → atómico. `apply_workflow` valida que la acción
	#    sea legal desde el estado actual y que el rol esté permitido; el guard server-side exige el motivo.
	apply_workflow(doc, action)
	return doc.name

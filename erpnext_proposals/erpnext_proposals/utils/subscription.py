# Copyright (c) 2026, Consultoria en Negocios y Aplicaciones and contributors
# For license information, please see license.txt

"""Trazabilidad y rentabilidad de operaciones recurrentes (ADR-0029).

Subscription es el contrato/facturador recurrente autónomo: no genera Sales Order y sus Sales Invoice
**no** reciben `project` de forma nativa (`Subscription.create_invoice` solo propaga `cost_center`). Este
módulo propaga el **Project** del Subscription a la factura recurrente y sus renglones, para que la
rentabilidad nativa del Project (`Project.total_billed_amount`, que agrega `Sales Invoice Item.project`)
reconozca el ingreso. El Project se toma del Custom Field propio `Subscription.proposal_project`; si no
está, se deriva de `Subscription.proposal_quotation` → `Quotation.proposal_project` (la cotización raíz o
addenda que originó la suscripción). El `cost_center` nativo **no** se toca.
"""

import frappe
from frappe import _


def validate_subscription_proposal_links(doc, method=None):
	"""doc_event `validate` de Subscription: si **ambos** `proposal_project` y `proposal_quotation` están
	presentes, verifica que la cotización (raíz **o addenda**) pertenezca a ese Project
	(`Quotation.proposal_project == proposal_project`). **Independencia funcional:** cualquiera de los dos
	puede ir solo sin error; solo se valida la coherencia cuando ambos existen. Las addendas son coherentes
	por diseño (al aplicarse fijan su `proposal_project` al mismo Project). Si la cotización aún no tiene
	Project vinculado, no bloquea (independencia)."""
	project = doc.get("proposal_project")
	quotation = doc.get("proposal_quotation")
	if not (project and quotation):
		return
	q_project = frappe.db.get_value("Quotation", quotation, "proposal_project")
	if q_project and q_project != project:
		frappe.throw(
			_(
				"Inconsistencia de trazabilidad: la cotización {0} pertenece al proyecto {1}, no a {2}."
			).format(quotation, q_project, project)
		)


def _resolve_subscription_project(subscription_name: str) -> str | None:
	"""Project de una Subscription: directo por `proposal_project`; si falta, derivado de la Quotation
	vinculada (`proposal_quotation` → `Quotation.proposal_project`). Solo lectura."""
	vals = frappe.db.get_value(
		"Subscription", subscription_name, ["proposal_project", "proposal_quotation"], as_dict=True
	)
	if not vals:
		return None
	if vals.get("proposal_project"):
		return vals["proposal_project"]
	if vals.get("proposal_quotation"):
		return frappe.db.get_value("Quotation", vals["proposal_quotation"], "proposal_project")
	return None


def propagate_project_from_subscription(doc, method=None):
	"""doc_event `validate` de Sales Invoice: si la factura proviene de una Subscription con Project
	resoluble, estampa `project` en la cabecera y en **cada renglón** (solo si están vacíos; idempotente).
	No sobrescribe el `cost_center` (nativo). No aplica a facturas ajenas a Subscription."""
	subscription = doc.get("subscription")
	if not subscription:
		return
	project = _resolve_subscription_project(subscription)
	if not project:
		return
	if not doc.get("project"):
		doc.project = project
	for row in doc.get("items") or []:
		if not row.get("project"):
			row.project = project

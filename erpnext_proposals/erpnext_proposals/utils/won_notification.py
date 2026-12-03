# Copyright (c) 2026, Consultoria en Negocios y Aplicaciones and contributors
# For license information, please see license.txt

"""Issue #39, Fase 1 (2ª acción): notificación por correo al pasar una Quotation a `Ganada`.

Se encadena **tras la creación del Project** (invocada al final de `auto_create_project_on_won`), de modo que
el correo siempre ve el Project ya creado y vinculado. Reutiliza el DocType nativo `Email Template` cuando está
configurado (render con un contexto enriquecido: Quotation + Project + productos + entregables) y
`frappe.sendmail` + Email Queue nativo para el envío (enlazado a la Quotation por
`reference_doctype`/`reference_name`, trazabilidad nativa). Sin motor de templates propio, sin
DocType/log/estado/retry propios: el anti-duplicado se resuelve con el retorno temprano del job de creación
(idempotente) + `frappe.enqueue(deduplicate=True, job_id=...)`.
"""

import frappe
from frappe import _


def send_won_notification_email(quotation_name: str) -> None:
	"""Job post-handoff: envía el correo de propuesta ganada al destino configurado por Company. Guards:
	solo envía si la Quotation sigue `Ganada`, el toggle está ON y hay correo destino. El correo es una
	comunicación **comercial** (áreas comercial/PMO/financiera): referencia **siempre** la Quotation, y el
	**Project** y la **Sales Order** (con su estado comercial) **solo cuando existen** (se omite el bloque si
	no). Es **INDEPENDIENTE** del éxito de la generación de documentos: puede faltar Project y/o SO y el
	correo igual se envía con los bloques disponibles. **NUNCA** contiene información de fallos técnicos."""
	quotation = frappe.get_doc("Quotation", quotation_name)
	if quotation.get("workflow_state") != "Ganada":
		return
	company = quotation.get("company")
	if not company:
		return
	settings = frappe.db.get_value(
		"Proposal Settings",
		{"company": company},
		["send_won_notification_email", "won_notification_email", "won_notification_email_template"],
		as_dict=True,
	)
	if not settings or not settings.send_won_notification_email or not settings.won_notification_email:
		return
	# Project y Sales Order OPCIONALES: el correo NO depende de su existencia (independiente de fallos).
	project = None
	project_name = quotation.get("proposal_project")
	if project_name and frappe.db.exists("Project", project_name):
		project = frappe.get_doc("Project", project_name)
	from erpnext_proposals.erpnext_proposals.utils.project import _existing_sales_order_for

	so_name = _existing_sales_order_for(quotation_name)
	sales_order = frappe.get_doc("Sales Order", so_name) if so_name else None
	subject, message = _render_won_email(
		quotation, project, sales_order, settings.won_notification_email_template
	)
	frappe.sendmail(
		recipients=[settings.won_notification_email],
		subject=subject,
		message=message,
		reference_doctype="Quotation",
		reference_name=quotation_name,
	)


def _so_status_label(sales_order) -> str:
	"""Estado COMERCIAL legible de la Sales Order para el correo: «Borrador» si no está formalizada; si lo
	está, su estado nativo (`status`) o «Formalizada» como respaldo."""
	if sales_order.docstatus == 0:
		return _("Borrador")
	return sales_order.get("status") or _("Formalizada")


def _build_email_context(quotation, project, sales_order) -> dict:
	"""Contexto Jinja para la Email Template: la Quotation (`as_dict`) más datos resueltos en Python. El
	**Project** y la **Sales Order** son OPCIONALES: sus claves quedan en `None` cuando el documento no existe
	(la plantilla omite el bloque con `{% if project_id %}` / `{% if sales_order_id %}`). Sin información de
	fallos: solo datos de documentos existentes."""
	ctx = quotation.as_dict()
	customer = quotation.get("party_name")
	ctx["customer_display"] = (
		(frappe.db.get_value("Customer", customer, "customer_name") or customer) if customer else "—"
	)
	ctx["company_display"] = quotation.get("company") or "—"
	ctx["proposal_group_display"] = quotation.get("proposal_group") or "—"
	ctx["proposal_title_display"] = quotation.get("proposal_title") or quotation.name
	ctx["quotation_url"] = frappe.utils.get_url_to_form("Quotation", quotation.name)
	ctx["products"] = [
		{"item": (it.get("item_name") or it.get("item_code")), "qty": it.get("qty"), "uom": it.get("uom")}
		for it in (quotation.get("items") or [])
	]
	# Project (opcional): claves presentes (None si no existe) + entregables/actividades.
	ctx["project_id"] = project.name if project else None
	ctx["project_display"] = (project.get("project_name") or project.name) if project else None
	ctx["project_url"] = frappe.utils.get_url_to_form("Project", project.name) if project else None
	if project:
		tasks = frappe.get_all(
			"Task",
			filters={"project": project.name},
			fields=["subject", "is_group"],
			order_by="is_group desc, creation asc",
		)
		ctx["workstreams"] = [t.subject for t in tasks if t.is_group]
		ctx["deliverables"] = [t.subject for t in tasks if not t.is_group]
	else:
		ctx["workstreams"] = []
		ctx["deliverables"] = []
	# Sales Order (opcional): id/enlace/estado comercial, None si no existe.
	ctx["sales_order_id"] = sales_order.name if sales_order else None
	ctx["sales_order_url"] = (
		frappe.utils.get_url_to_form("Sales Order", sales_order.name) if sales_order else None
	)
	ctx["sales_order_status"] = _so_status_label(sales_order) if sales_order else None
	return ctx


def _render_won_email(quotation, project, sales_order, template_name: str | None) -> tuple[str, str]:
	"""Devuelve (subject, message). Con Email Template válido: `get_formatted_email` con el contexto
	enriquecido (Project/SO opcionales). Sin plantilla: fallback del app con enlace a la Quotation siempre, y
	al Project y la Sales Order (con su estado) **solo cuando existen**."""
	if template_name and frappe.db.exists("Email Template", template_name):
		context = _build_email_context(quotation, project, sales_order)
		formatted = frappe.get_doc("Email Template", template_name).get_formatted_email(context)
		subject = formatted.get("subject")
		message = formatted.get("message")
		if subject and message:
			return subject, message

	# Fallback simple (nunca "No Subject" / "No Message"). Solo datos de documentos existentes.
	title = quotation.get("proposal_title") or quotation.name
	customer = quotation.get("party_name")
	customer_name = (
		(frappe.db.get_value("Customer", customer, "customer_name") or customer) if customer else "—"
	)
	subject = _("Propuesta ganada: {0}").format(title)
	message = _("La propuesta {0} de {1} ha sido marcada como Ganada.").format(quotation.name, customer_name)
	links = [
		'<a href="{0}">{1}</a> ({2})'.format(
			frappe.utils.get_url_to_form("Quotation", quotation.name), quotation.name, _("Cotización")
		)
	]
	if project:
		links.append(
			'<a href="{0}">{1}</a> ({2})'.format(
				frappe.utils.get_url_to_form("Project", project.name),
				project.get("project_name") or project.name,
				_("Proyecto"),
			)
		)
	if sales_order:
		links.append(
			'<a href="{0}">{1}</a> ({2} — {3})'.format(
				frappe.utils.get_url_to_form("Sales Order", sales_order.name),
				sales_order.name,
				_("Orden de Venta"),
				_so_status_label(sales_order),
			)
		)
	message += "<br>" + " · ".join(links)
	return subject, message

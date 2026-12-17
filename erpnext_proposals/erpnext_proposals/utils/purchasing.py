"""Continuidad hacia la compra NATIVA (ADR-0038, punto 5).

Mecanismo **operativo disparado por el usuario** (no automático al ganar) para convertir los requerimientos
de adquisición de una propuesta —los **componentes externos** (``Proposal Required Item`` sin alcance
ejecutable)— en documentos **NATIVOS de Buying**: una **Material Request** tipo *Purchase* y, desde ella, la
**Orden de Compra** nativa. Preserva la **identidad particular** (fabricante / No. de parte / descripción /
cantidad / uom), el **proveedor sugerido** (aplicado al generar la OC) y la **trazabilidad por renglón**
(Project + un marcador estable ``[PRI:<fila>]`` que acompaña la descripción y llega hasta la OC, además del
enlace nativo ``Purchase Order Item.material_request_item``).

Respeta los controles nativos: valida permisos (lectura de la propuesta + creación de Material Request),
exige que la propuesta esté formalizada y vinculada a su Project, e **impide duplicar** requerimientos ya
solicitados en una Material Request vigente del mismo Project. NO inserta documentos con ``ignore_permissions``
(el operador los formaliza con sus propios permisos), NO crea nada automáticamente al ganar, NO introduce
procesos paralelos y NO toca PMO.
"""

import re

import frappe
from frappe import _
from frappe.utils import add_days, flt, nowdate

# Marcador estable de trazabilidad: liga cada renglón de compra a su Proposal Required Item de origen sin
# depender de un Custom Field nativo (se preserva en la descripción, que fluye MR → OC de forma nativa).
_PRI_MARKER = "[PRI:{row}]"
_PRI_RE = re.compile(r"\[PRI:([^\]]+)\]")


def _already_requested_rows(project: str) -> set:
	"""Filas de Proposal Required Item ya solicitadas en una Material Request vigente (no cancelada) del
	mismo Project, detectadas por el marcador ``[PRI:<fila>]`` de la descripción. Base de la idempotencia."""
	rows: set = set()
	if not project:
		return rows
	mrs = frappe.get_all(
		"Material Request", filters={"project": project, "docstatus": ["<", 2]}, pluck="name"
	)
	if not mrs:
		return rows
	for d in frappe.get_all("Material Request Item", filters={"parent": ["in", mrs]}, fields=["description"]):
		rows.update(_PRI_RE.findall(d.description or ""))
	return rows


@frappe.whitelist()
def make_material_request(quotation: str):
	"""Construye (sin guardar) una **Material Request** *Purchase* nativa con los componentes externos de la
	propuesta **aún no solicitados**, preservando identidad y trazabilidad. La invoca el operador; el
	documento se revisa y formaliza con el flujo nativo de Buying (este endpoint no lo inserta)."""
	from erpnext_proposals.erpnext_proposals.utils.project import procurement_occurrences

	q = frappe.get_doc("Quotation", quotation)
	q.check_permission("read")  # permiso nativo sobre la propuesta de origen
	frappe.has_permission("Material Request", "create", throw=True)  # permiso nativo de creación

	if q.docstatus != 1:
		frappe.throw(_("La propuesta debe estar formalizada para generar el requerimiento de adquisición."))
	project = q.get("proposal_project")
	if not project or not frappe.db.exists("Project", project):
		frappe.throw(
			_("La propuesta no está vinculada a un Proyecto; genere el Proyecto antes de aprovisionar.")
		)

	occ = procurement_occurrences(q)
	already = _already_requested_rows(project)
	pending = [a for a in occ if a["source_row"] not in already]
	if not occ:
		frappe.throw(_("La propuesta no tiene componentes externos para aprovisionar."))
	if not pending:
		frappe.throw(_("Los componentes externos ya tienen una Material Request vigente (sin duplicar)."))

	schedule = add_days(nowdate(), 7)
	mr = frappe.new_doc("Material Request")
	mr.material_request_type = "Purchase"
	mr.company = q.company
	mr.transaction_date = nowdate()
	mr.project = project  # trazabilidad propuesta → adquisición (nivel documento)
	for a in pending:
		desc = (a.get("description") or a["item_code"]).strip()
		mr.append(
			"items",
			{
				"item_code": a["item_code"],
				"qty": flt(a["qty"]) or 1.0,
				"uom": a.get("uom"),
				"schedule_date": schedule,
				"manufacturer": a.get("manufacturer"),
				"manufacturer_part_no": a.get("manufacturer_part_no"),
				# Identidad + marcador de trazabilidad por renglón (fluye nativamente a la OC).
				"description": f"{desc}\n{_PRI_MARKER.format(row=a['source_row'])}",
				# Trazabilidad robusta por requerimiento: name de la fila hija Proposal Required Item (Data).
				# Fluye por los enlaces nativos material_request_item → purchase_order_item hacia OC/Factura.
				"proposal_required_item": a["source_row"],
				"project": project,
			},
		)
	return mr


@frappe.whitelist()
def make_purchase_order_from_material_request(material_request: str, supplier: str | None = None):
	"""Genera (sin guardar) la **Orden de Compra NATIVA** desde una Material Request *Purchase*, aplicando el
	**proveedor sugerido** (del componente en la propuesta, si no se indica otro). Reutiliza el mapeo nativo
	``make_purchase_order`` de ERPNext (identidad, uom, cantidad y enlace ``material_request_item`` por
	renglón) — sin eludir controles nativos."""
	from erpnext.stock.doctype.material_request.material_request import (
		make_purchase_order as native_make_po,
	)

	frappe.get_doc("Material Request", material_request).check_permission("read")
	frappe.has_permission("Purchase Order", "create", throw=True)

	if not supplier:
		supplier = _suggested_supplier(material_request)
	po = native_make_po(material_request, args={"supplier": supplier} if supplier else None)
	return po


def _suggested_supplier(material_request: str) -> str | None:
	"""Proveedor sugerido para la OC: el del Proposal Required Item de origen (vía el marcador ``[PRI:<fila>]``
	de la descripción de la Material Request). Si los renglones sugieren proveedores distintos, no se asume
	uno (el operador decide); si todos coinciden, se aplica ese."""
	suppliers = set()
	for d in frappe.get_all(
		"Material Request Item", filters={"parent": material_request}, fields=["description"]
	):
		for row in _PRI_RE.findall(d.description or ""):
			sup = frappe.db.get_value("Proposal Required Item", row, "supplier")
			if sup:
				suppliers.add(sup)
	return next(iter(suppliers)) if len(suppliers) == 1 else None

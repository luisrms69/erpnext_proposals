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
from frappe.utils import add_days, add_months, cint, flt, nowdate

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
	from erpnext_proposals.erpnext_proposals.utils.addendum import (
		is_addendum_group,
		resolve_root_group,
		resolve_root_project,
	)
	from erpnext_proposals.erpnext_proposals.utils.project import procurement_occurrences

	q = frappe.get_doc("Quotation", quotation)
	q.check_permission("read")  # permiso nativo sobre la propuesta de origen
	frappe.has_permission("Material Request", "create", throw=True)  # permiso nativo de creación

	if q.docstatus != 1:
		frappe.throw(_("La propuesta debe estar formalizada para generar el requerimiento de adquisición."))
	project = q.get("proposal_project")
	# Addenda: el requerimiento externo se liga al PROYECTO RAÍZ (resuelto por el grupo raíz), sin esperar a que
	# PMO aplique la addenda. Ganada (docstatus=1) es la puerta comercial; el Project es solo trazabilidad.
	if (not project or not frappe.db.exists("Project", project)) and is_addendum_group(
		q.get("proposal_group")
	):
		try:
			project = resolve_root_project(resolve_root_group(q.get("proposal_group")))
		except Exception:
			project = None
	if not project or not frappe.db.exists("Project", project):
		frappe.throw(
			_("La propuesta no está vinculada a un Proyecto; genere el Proyecto antes de aprovisionar.")
		)

	occ = procurement_occurrences(q)
	already = _already_requested_rows(project)
	ri_by_row = {r.name: r for r in (q.get("required_items") or [])}

	# COMPLEMENTO: solo los insumos externos realmente COMPRABLES NO representados en una OV.
	#  - Excluye `nce` (licenciamiento VENDIDO): se adquiere por el nativo Orden de Venta → Material Request
	#    (+ Auto Repeat, Bloque 2). Incluirlo aquí duplicaría la compra.
	#  - Exige `is_purchase_item=1`: COORD-LICENCIAS y similares (coordinación interna) NO son una compra
	#    externa; permanecen como tarea operativa «Aprovisionar», no como requerimiento de compra.
	def _is_complement(a):
		ri = ri_by_row.get(a["source_row"])
		if ri and ri.get("provisioning_channel") == "nce":
			return False
		return bool(frappe.db.get_value("Item", a["item_code"], "is_purchase_item"))

	complement = [a for a in occ if _is_complement(a)]
	pending = [a for a in complement if a["source_row"] not in already]
	if not complement:
		frappe.throw(
			_(
				"La propuesta no tiene insumos externos comprables para aprovisionar; los productos vendidos "
				"se adquieren por el flujo nativo Orden de Venta → Material Request."
			)
		)
	if not pending:
		frappe.throw(_("Los insumos externos ya tienen una Material Request vigente (sin duplicar)."))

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
	"""Atajo programático sobre el mapeo **NATIVO** ``make_purchase_order`` de ERPNext (identidad, uom,
	cantidad, enlace ``material_request_item``), aplicando el **proveedor sugerido** del componente como
	DEFAULT (el comprador puede cambiarlo). **NO impone costo ni precarga condiciones**: el precio lo resuelve
	el flujo nativo de compra. El `backfill_proposal_required_item` (hook) conserva la trazabilidad en la OC."""
	from erpnext.stock.doctype.material_request.material_request import (
		make_purchase_order as native_make_po,
	)

	frappe.get_doc("Material Request", material_request).check_permission("read")
	frappe.has_permission("Purchase Order", "create", throw=True)

	if not supplier:
		supplier = _suggested_supplier(material_request)
	return native_make_po(material_request, args={"supplier": supplier} if supplier else None)


def _project_from_required(pri: str | None) -> str | None:
	"""Project de la propuesta de origen de un Proposal Required Item (su Quotation padre). Trazabilidad."""
	if not pri:
		return None
	qn = frappe.db.get_value("Proposal Required Item", pri, "parent")
	return frappe.db.get_value("Quotation", qn, "proposal_project") if qn else None


def backfill_proposal_required_item(doc, method=None) -> None:
	"""**`before_validate`** de Material Request y de Purchase Order (ADR-0040): en un documento creado por el
	mapeo **NATIVO** Orden de Venta → MR/OC, estampa ``proposal_required_item`` en cada renglón ligado a una OV
	resolviendo el espejo ``sold_mirror`` de origen (``sales_order_item → quotation_item →`` Proposal Required
	Item cuyo ``source_item_row`` es ese Quotation Item). Conserva la **trazabilidad** a la propuesta en la OC
	nativa y, por ser ``no_copy=0``, **sobrevive a la regeneración por Auto Repeat** y alimenta la comparación
	estimado/real. **NO impone costo** (el precio lo fija el comprador/proveedor). **Sin campo nuevo** en Sales
	Order Item y **sin tocar** el mapeo nativo. También eleva el **Project** al encabezado (TRAZABILIDAD, NO
	costo; fill-if-empty) para la comparación estimado/real. Idempotente (no sobrescribe valores presentes)."""
	for it in doc.get("items") or []:
		if it.get("proposal_required_item") or not it.get("sales_order_item"):
			continue
		qi = frappe.db.get_value("Sales Order Item", it.sales_order_item, "quotation_item")
		if not qi:
			continue
		pri = frappe.db.get_value(
			"Proposal Required Item",
			{"source_item_row": qi, "requirement_kind": "sold_mirror"},
			"name",
		)
		if pri:
			it.proposal_required_item = pri
	# Project al encabezado desde el requerimiento enlazado (trazabilidad; el precio NO se toca). El mapeo
	# nativo OV→OC ya trae `project` del proyecto de la OV; esto cubre la ruta MR→OC de insumos no vendidos.
	if not doc.get("project"):
		doc.project = next(
			(it.get("project") for it in (doc.get("items") or []) if it.get("project")), None
		) or _project_from_required(
			next(
				(
					it.proposal_required_item
					for it in (doc.get("items") or [])
					if it.get("proposal_required_item")
				),
				None,
			)
		)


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


# ──────────────────────────────────────────────────────────────────────────────
# Bloque 2 (ADR-0040) — Automatización de Compras: agrupación por condiciones compatibles,
# configuración de Auto Repeat NATIVO (con confirmación del comprador), vista de compromisos y
# trazabilidad hasta Purchase Invoice. Reutiliza el motor económico (`economic_calendar`) y los
# mecanismos nativos; NO recalcula el motor ni recaptura: lee las condiciones AUTORIZADAS (frozen).
# ──────────────────────────────────────────────────────────────────────────────

# Cadencia del motor (Month/Year/Week/Day + «cada N») → frecuencia NATIVA de Auto Repeat.
_AUTO_REPEAT_FREQUENCY = {
	("Day", 1): "Daily",
	("Week", 1): "Weekly",
	("Week", 2): "Fortnightly",
	("Month", 1): "Monthly",
	("Month", 3): "Quarterly",
	("Month", 6): "Half-yearly",
	("Month", 12): "Yearly",
	("Year", 1): "Yearly",
}


def _auto_repeat_frequency(interval: str | None, count: int | None) -> str | None:
	"""Frecuencia nativa de Auto Repeat equivalente a la cadencia del motor, o ``None`` si no hay una nativa
	exacta (en cuyo caso el comprador define la recurrencia a mano)."""
	return _AUTO_REPEAT_FREQUENCY.get((interval or "Month", cint(count or 1)))


def _authorized_conditions(ri) -> dict:
	"""Condiciones de adquisición AUTORIZADAS (frozen, sin recálculo) de una fila Proposal Required Item."""
	interval = ri.get("billing_interval") or "Month"
	count = cint(ri.get("billing_interval_count") or 1)
	behavior = ri.get("economic_behavior") or "one_time"
	return {
		"supplier": ri.get("supplier") or None,
		"frozen_cost_rate": flt(ri.get("frozen_cost_rate")),
		"currency": ri.get("frozen_cost_currency") or None,
		"cost_locked": bool(ri.get("cost_locked")),
		"behavior": behavior,
		"interval": interval,
		"interval_count": count,
		"commitment_months": cint(ri.get("commitment_months") or 0),
		"frequency": _auto_repeat_frequency(interval, count) if behavior == "recurring" else None,
	}


def _committed_external_by_row(quotation_name: str) -> dict:
	"""``{source_row: {external, periods}}`` de los componentes externos, **consumido del motor económico**
	(`get_economic_evaluation`): ``external`` es el costo contractual AUTORIZADO por línea — el motor ya
	respeta ``distribute_over_term`` (total distribuido vs por-periodo), las ocurrencias y la normalización a
	base. NO se recalcula aquí (no se asume que el frozen sea un importe periódico)."""
	from erpnext_proposals.erpnext_proposals.utils.economic_calendar import get_economic_evaluation

	ev = get_economic_evaluation(quotation_name)
	out: dict = {}
	for g in (ev.get("groups") or {}).values():
		for line in g.get("lines") or []:
			# Se indexan AMBOS orígenes por su `source_row` (sin colisión: `required` → Proposal Required Item;
			# `sold` → Quotation Item). El costo de un espejo `sold_mirror` NO vive en una línea `required` (el
			# motor la omite para no doblar), sino en la línea VENDIDA: el Plan la resuelve por `source_item_row`.
			if line.get("origin") in ("required", "sold") and line.get("source_row"):
				out[line["source_row"]] = {
					"external": flt(line.get("external")),
					"periods": len(line.get("impact_periods") or []) or cint(line.get("occurrences")) or 1,
				}
	return out


@frappe.whitelist()
def plan_procurement(quotation: str) -> dict:
	"""Plan de compras de una propuesta autorizada (**solo lectura**): agrupa los componentes externos por
	**condiciones de adquisición compatibles** (proveedor + moneda + comportamiento + cadencia + compromiso)
	— una OC/Auto Repeat por grupo — y sugiere la frecuencia de Auto Repeat. El **costo comprometido** se
	**consume del motor económico** (`get_economic_evaluation`, total contractual por línea), sin recalcular
	ni asumir periodicidad del frozen. No crea documentos."""
	from erpnext_proposals.erpnext_proposals.utils.project import procurement_occurrences

	q = frappe.get_doc("Quotation", quotation)
	q.check_permission("read")
	occ_rows = {o["source_row"] for o in procurement_occurrences(q)}
	already = _already_requested_rows(q.get("proposal_project"))
	committed_by_row = _committed_external_by_row(q.name)

	groups: dict = {}
	for ri in q.get("required_items") or []:
		if ri.name not in occ_rows:
			continue
		cond = _authorized_conditions(ri)
		# El espejo `sold_mirror` NO tiene línea económica propia (su costo vive en la línea VENDIDA): se
		# resuelve por `source_item_row` → Quotation Item. El insumo `external_input` se resuelve por su name.
		eng_key = (
			ri.get("source_item_row")
			if ri.get("requirement_kind") == "sold_mirror" and ri.get("source_item_row")
			else ri.name
		)
		eng = committed_by_row.get(eng_key, {})
		committed = flt(eng.get("external"))  # del motor (autorizado); no recálculo
		key = (
			cond["supplier"] or "",
			cond["currency"] or "",
			cond["behavior"],
			cond["interval"],
			cond["interval_count"],
			cond["commitment_months"],
		)
		g = groups.setdefault(
			key,
			{
				"supplier": cond["supplier"],
				"currency": cond["currency"],
				"behavior": cond["behavior"],
				"interval": cond["interval"],
				"interval_count": cond["interval_count"],
				"commitment_months": cond["commitment_months"],
				"frequency": cond["frequency"],
				"auto_repeat_supported": bool(cond["frequency"]),
				"recurring": cond["behavior"] == "recurring",
				"rows": [],
				"committed_cost": 0.0,
			},
		)
		g["rows"].append(
			{
				"source_row": ri.name,
				"item": ri.item,
				"qty": flt(ri.qty),
				"uom": ri.uom,
				"cost_locked": cond["cost_locked"],
				"periods": eng.get("periods", 1),
				"committed_cost": committed,
				"already_requested": ri.name in already,
			}
		)
		g["committed_cost"] = flt(g["committed_cost"]) + committed

	group_list = list(groups.values())
	return {
		"quotation": q.name,
		"project": q.get("proposal_project"),
		"group_count": len(group_list),
		"groups": group_list,
		"total_committed": sum(flt(g["committed_cost"]) for g in group_list),
	}


@frappe.whitelist()
def suggest_auto_repeat(purchase_order: str) -> dict | None:
	"""Configuración SUGERIDA (sin guardar) de un Auto Repeat **nativo** para una Orden de Compra recurrente,
	derivada de las condiciones AUTORIZADAS de sus Proposal Required Item. Devuelve el documento **sin
	insertar** — el **comprador lo revisa y confirma** (submit). Para compras únicas/anticipadas devuelve
	``None`` (1 OC + 1 factura, sin recurrencia). Exige condiciones homogéneas (la agrupación previa las
	garantiza)."""
	po = frappe.get_doc("Purchase Order", purchase_order)
	po.check_permission("read")
	conds = [
		_authorized_conditions(frappe.get_doc("Proposal Required Item", it.proposal_required_item))
		for it in po.items
		if it.get("proposal_required_item")
		and frappe.db.exists("Proposal Required Item", it.proposal_required_item)
	]
	recurring = [c for c in conds if c["behavior"] == "recurring" and c["frequency"]]
	if not recurring:
		return None
	freqs = {c["frequency"] for c in recurring}
	commitments = {c["commitment_months"] for c in recurring}
	if len(freqs) != 1 or len(commitments) != 1:
		frappe.throw(
			_(
				"La Orden de Compra mezcla cadencias o compromisos distintos; agrupe por condiciones "
				"compatibles antes de configurar el Auto Repeat."
			)
		)
	commitment = next(iter(commitments))
	start = po.transaction_date or nowdate()
	return {
		"doctype": "Auto Repeat",
		"reference_doctype": "Purchase Order",
		"reference_document": po.name,
		"frequency": next(iter(freqs)),
		"start_date": start,
		# Required-By = fin del compromiso (cierra el Auto Repeat sin generar de más); abierto si no hay compromiso.
		"end_date": add_months(start, commitment) if commitment else None,
		"submit_on_creation": 0,  # el comprador confirma (no se fuerza la recurrencia)
	}


@frappe.whitelist()
def get_purchase_commitments(project: str) -> dict:
	"""Compromisos de compra de un Project (**solo lectura**, trazabilidad hasta Purchase Invoice): por cada
	Orden de Compra ligada a la propuesta (renglón con ``proposal_required_item``), el **comprometido**
	(costo contractual autorizado **consumido del motor económico** por línea), lo **facturado** (Purchase
	Invoice Item por ``purchase_order``) y el **calendario** de OC futuras cuando hay un Auto Repeat activo
	(``get_auto_repeat_schedule`` nativo). No crea documentos ni recalcula."""
	pos = frappe.get_all("Purchase Order", filters={"project": project, "docstatus": ["<", 2]}, pluck="name")
	lines = []
	total_committed = total_billed = 0.0
	ev_cache: dict = {}  # quotation → {source_row: {external, periods}} (motor, una vez por propuesta)
	for po_name in pos:
		po = frappe.get_doc("Purchase Order", po_name)
		pri_items = [it for it in po.items if it.get("proposal_required_item")]
		if not pri_items:
			continue
		committed = 0.0
		for it in pri_items:
			pri = it.proposal_required_item
			if not frappe.db.exists("Proposal Required Item", pri):
				continue
			row = frappe.db.get_value(
				"Proposal Required Item", pri, ["parent", "requirement_kind", "source_item_row"], as_dict=True
			)
			qn = row.parent if row else None
			if qn and qn not in ev_cache:
				ev_cache[qn] = _committed_external_by_row(qn)
			# El espejo `sold_mirror` se resuelve por `source_item_row` (Quotation Item vendido); el motor no
			# tiene línea `required` propia para él. El `external_input` se resuelve por el name del PRI.
			eng_key = (
				row.source_item_row
				if row and row.requirement_kind == "sold_mirror" and row.source_item_row
				else pri
			)
			committed += flt((ev_cache.get(qn) or {}).get(eng_key, {}).get("external"))
		billed = sum(
			flt(d.amount)
			for d in frappe.get_all(
				"Purchase Invoice Item",
				filters={"purchase_order": po_name, "docstatus": 1},
				fields=["amount"],
			)
		)
		ar = frappe.db.get_value(
			"Auto Repeat",
			{"reference_doctype": "Purchase Order", "reference_document": po_name, "status": "Active"},
			"name",
		)
		schedule = frappe.get_doc("Auto Repeat", ar).get_auto_repeat_schedule() if ar else []
		lines.append(
			{
				"purchase_order": po_name,
				"supplier": po.supplier,
				"currency": po.currency,
				"committed": committed,
				"billed": billed,
				"auto_repeat": ar,
				"scheduled_orders": len(schedule),
			}
		)
		total_committed += committed
		total_billed += billed
	return {
		"project": project,
		"orders": lines,
		"total_committed": total_committed,
		"total_billed": total_billed,
	}

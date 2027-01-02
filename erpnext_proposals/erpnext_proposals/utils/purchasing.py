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


# ──────────────────────────────────────────────────────────────────────────────
# ADR-0040 (corrección 2026-12): aprovisionamiento OV → OC SIN Material Request. Desde el menú
# «Aprovisionamiento» de la Orden de Venta, el comprador genera Órdenes de Compra NATIVAS a partir de los
# requerimientos AUTORIZADOS de la propuesta (productos vendidos comprables `sold_mirror` + insumos externos
# comprables `external_input`), eligiendo proveedor y partidas pendientes. Reutiliza `Proposal Required Item`,
# `proposal_required_item`, `_authorized_conditions` y el marcador `[PRI:<fila>]`. El control de pendientes se
# basa en `Purchase Order Item` (NO en Material Request). Sin campos/tablas nuevos.
# ──────────────────────────────────────────────────────────────────────────────


def _ordered_qty_for_required(pri_name: str) -> float:
	"""Cantidad YA ordenada de un Proposal Required Item: Σ ``Purchase Order Item.qty`` con
	``proposal_required_item`` = esa fila, en OC **no canceladas** (``docstatus < 2``). Base del control de
	pendientes SIN Material Request: las compras **parciales** acumulan; una OC **cancelada** (docstatus=2)
	**libera** su cantidad; una OC en **Borrador** la reserva (evita duplicar ante solicitudes simultáneas)."""
	if not pri_name:
		return 0.0
	return flt(
		sum(
			flt(d.qty)
			for d in frappe.get_all(
				"Purchase Order Item",
				filters={"proposal_required_item": pri_name, "docstatus": ["<", 2]},
				fields=["qty"],
			)
		)
	)


def _purchasable_requirement_rows(project: str) -> list:
	"""Filas ``Proposal Required Item`` COMPRABLES y PENDIENTES de TODAS las propuestas formalizadas ligadas a
	este Project (raíz + addendas con ``proposal_project`` = este proyecto; así los insumos de una addenda SIN
	ingreso se adquieren desde la OV del proyecto RAÍZ). Comprable = ``requirement_kind`` ∈
	{``sold_mirror``, ``external_input``} con ``Item.is_purchase_item=1``. Excluye servicios vendidos (no
	tienen Required Item) y coordinación interna (``is_purchase_item=0``, p. ej. PMO). Pendiente = qty
	requerida - qty ya ordenada (sin duplicar)."""
	rows = []
	q_names = frappe.get_all("Quotation", filters={"proposal_project": project, "docstatus": 1}, pluck="name")
	for qn in q_names:
		q = frappe.get_doc("Quotation", qn)
		for ri in q.get("required_items") or []:
			if ri.get("requirement_kind") not in ("sold_mirror", "external_input"):
				continue
			if not frappe.db.get_value("Item", ri.item, "is_purchase_item"):
				continue
			required = flt(ri.qty) or 1.0
			ordered = _ordered_qty_for_required(ri.name)
			pending = flt(required - ordered)
			if pending <= 0:
				continue
			cond = _authorized_conditions(ri)
			rows.append(
				{
					"source_quotation": qn,
					"requirement": ri.name,
					"requirement_kind": ri.get("requirement_kind"),
					"item": ri.item,
					"item_name": frappe.db.get_value("Item", ri.item, "item_name") or ri.item,
					"uom": ri.get("uom"),
					"required_qty": required,
					"ordered_qty": ordered,
					"pending_qty": pending,
					"supplier": cond["supplier"],
					"currency": cond["currency"],
					"recurring": cond["behavior"] == "recurring",
					"frequency": cond["frequency"],
					"manufacturer": ri.get("manufacturer"),
					"manufacturer_part_no": ri.get("manufacturer_part_no"),
					"description": ri.get("description"),
				}
			)
	return rows


@frappe.whitelist()
def get_procurement_lines(sales_order: str) -> dict:
	"""Partidas comprables PENDIENTES para aprovisionar desde una Orden de Venta (ADR-0040, OV → OC sin MR):
	productos vendidos comprables (``sold_mirror``) + insumos externos comprables (``external_input``) de las
	propuestas del Project de la OV. **Solo lectura**; el comprador elige proveedor y cantidad en la GUI."""
	so = frappe.get_doc("Sales Order", sales_order)
	so.check_permission("read")
	project = so.get("project")
	if not project:
		frappe.throw(
			_("La Orden de Venta no está vinculada a un Proyecto; no hay requerimientos que aprovisionar.")
		)
	return {"sales_order": so.name, "project": project, "lines": _purchasable_requirement_rows(project)}


@frappe.whitelist()
def make_purchase_order_from_requirements(sales_order: str, supplier: str, rows: str | None = None):
	"""Construye (SIN guardar) una **Orden de Compra NATIVA** con los requerimientos comprables PENDIENTES
	seleccionados desde la OV (ADR-0040, OV → OC **sin** Material Request). Preserva identidad/cantidad/uom y
	la trazabilidad (``proposal_required_item`` + marcador ``[PRI:<fila>]`` + Project); **NO impone precio**
	(lo fija el flujo de compras) ni fuerza el guardado (el comprador revisa/formaliza). **Revalida los
	PENDIENTES EN SERVIDOR** (parciales, OC canceladas, solicitudes simultáneas) y excluye servicios y
	coordinación interna. La cantidad es la de **UNA ocurrencia** (no el total contractual); la recurrencia la
	configura Auto Repeat (``suggest_auto_repeat``). Para addendas sin ingreso, la OV es la del proyecto RAÍZ."""
	so = frappe.get_doc("Sales Order", sales_order)
	so.check_permission("read")
	frappe.has_permission("Purchase Order", "create", throw=True)
	if not supplier:
		frappe.throw(_("Selecciona un proveedor para generar la Orden de Compra."))
	project = so.get("project")
	selected = frappe.parse_json(rows) if isinstance(rows, str) else (rows or [])
	want = {r["requirement"]: flt(r.get("qty")) for r in selected if r.get("requirement")}
	if not want:
		frappe.throw(_("Selecciona al menos una partida pendiente."))

	# Trazabilidad NATIVA OV↔OC por `Purchase Order Item.sales_order` (enlace a nivel de documento, NO drop-ship):
	#  - Habilita las Conexiones nativas en AMBOS sentidos SIN botones ni override de dashboard:
	#      · OC→OV: dashboard de Purchase Order, internal_links {"Sales Order": ["items","sales_order"]}.
	#      · OV→OC: el dashboard de Sales Order prueba el sentido externo (no hay drop-ship en `items.purchase_order`)
	#        y cuenta las OC por `Purchase Order Item.sales_order == esta OV`.
	#  - `sales_order` se fija en TODAS las partidas de aprovisionamiento (vendidas y externas), porque la OC se
	#    genera DESDE esa OV y le sirve. NO afecta `ordered_qty`: el status_updater nativo une por `sales_order_item`.
	#  - `sales_order_item` se fija SOLO en el espejo `sold_mirror` (renglón vendido real): eso alimenta el
	#    `ordered_qty` de la OV. Los `external_input` NO llevan `sales_order_item` (no existen como renglón vendido):
	#    sin asociación falsa y sin tocar `ordered_qty`.
	so_item_by_qi = {it.quotation_item: it.name for it in so.items if it.get("quotation_item")}
	so_items_by_code = {}
	for it in so.items:
		so_items_by_code.setdefault(it.item_code, []).append(it.name)

	po = frappe.new_doc("Purchase Order")
	po.supplier = supplier
	po.company = so.company
	po.project = project
	po.transaction_date = nowdate()
	schedule = add_days(nowdate(), 7)
	currency = None
	for pri_name, qty_req in want.items():
		if not frappe.db.exists("Proposal Required Item", pri_name):
			continue
		ri = frappe.get_doc("Proposal Required Item", pri_name)
		# Defensa en servidor: solo comprables; servicios/coordinación interna quedan fuera.
		if ri.get("requirement_kind") not in ("sold_mirror", "external_input"):
			continue
		if not frappe.db.get_value("Item", ri.item, "is_purchase_item"):
			continue
		# Revalidación FRESCA del pendiente (parciales, canceladas, concurrencia): nunca se ordena de más.
		pending = flt((flt(ri.qty) or 1.0) - _ordered_qty_for_required(pri_name))
		qty = min(flt(qty_req) or pending, pending)
		if qty <= 0:
			continue
		cond = _authorized_conditions(ri)
		currency = currency or cond["currency"]
		desc = (ri.get("description") or ri.item).strip()
		item_row = {
			"item_code": ri.item,
			"qty": qty,  # ocurrencia, NO total contractual (Auto Repeat replica)
			"uom": ri.get("uom"),
			"schedule_date": schedule,
			"manufacturer": ri.get("manufacturer"),
			"manufacturer_part_no": ri.get("manufacturer_part_no"),
			"description": f"{desc}\n{_PRI_MARKER.format(row=pri_name)}",
			"proposal_required_item": pri_name,
			"project": project,
			# Enlace a nivel documento a la OV de origen (todas las partidas). Habilita Conexiones nativas OV↔OC.
			"sales_order": so.name,
		}
		# Solo el espejo `sold_mirror` lleva además `sales_order_item` (renglón vendido real) → alimenta el
		# `ordered_qty` nativo de la OV. Se resuelve por el Quotation Item de origen
		# (`source_item_row` → `Sales Order Item.quotation_item`); respaldo por item_code SOLO si es inequívoco.
		# `external_input` NO lleva `sales_order_item` (sin asociación falsa, sin afectar `ordered_qty`).
		if ri.get("requirement_kind") == "sold_mirror":
			so_item = so_item_by_qi.get(ri.get("source_item_row"))
			if not so_item:
				codes = so_items_by_code.get(ri.item) or []
				so_item = codes[0] if len(codes) == 1 else None
			if so_item:
				item_row["sales_order_item"] = so_item
		po.append("items", item_row)
	if not po.items:
		frappe.throw(_("No hay cantidades pendientes por aprovisionar (ya ordenadas o canceladas)."))
	if currency:
		po.currency = currency
	# Precarga NATIVA de ERPNext (idéntica al postprocess de `make_purchase_order`): rellena los campos de
	# artículo y documento (item_name, stock_uom, conversion_factor, description faltante, impuestos) SIN
	# replicar su lógica. El cost_center NO lo fijamos a mano: get_item_details lo resuelve desde el `project`
	# del renglón (que estampamos) → `Project.cost_center` = el cost center de la propuesta/OV, conservando la
	# trazabilidad OV ↔ propuesta ↔ Project. No sobreescribe `description` (lleva el marcador `[PRI:<fila>]`:
	# no está en `force_item_fields`) ni `project`.
	po.run_method("set_missing_values")
	po.run_method("calculate_taxes_and_totals")
	return po

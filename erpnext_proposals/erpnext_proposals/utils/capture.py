"""Captura del configurador comercial (ADR-0038) — endpoints server-side del despachador general.

El despachador «Agregar producto o servicio» navega la jerarquía comercial (Item Groups nativos),
resuelve el **perfil de captura** de cada Item y presenta el mecanismo correspondiente. Estos endpoints
son la capa autoritativa que el cliente consume; reutilizan el **motor económico genérico**
(``configurator``), el **congelamiento de costo multimoneda** (``currency``, ADR-0024) y los campos y
estructuras existentes (Quotation Item + ``proposal_frozen_cost_*`` + identidad del producto).

No contienen lógica de ningún catálogo concreto: los catálogos externos se conectan por el registro de
``configurator.get_capture_profile_handlers`` (hook ``proposal_capture_profiles``).
"""

import frappe
from frappe import _
from frappe.utils import cint, flt

from erpnext_proposals.erpnext_proposals.utils import configurator as cfg
from erpnext_proposals.erpnext_proposals.utils.currency import get_company_currency, try_convert

# Marcador del origen del costo capturado: el materializador (``_materialize_item_costs`` force=False)
# PRESERVA todo renglón con ``proposal_frozen_cost_source`` no vacío (no re-resuelve el costo del catálogo).
FROZEN_SOURCE_CAPTURE = "configurador"


# --- Precio / margen (reutiliza el motor económico «un costo, un origen») --------------------
@frappe.whitelist()
def compute_price(cost: float, margin_pct: float) -> float:
	"""Precio de venta a partir de costo y **margen bruto** (%). Reutiliza el motor económico genérico."""
	return cfg.price_from_cost_and_margin(flt(cost), flt(margin_pct) / 100.0)


@frappe.whitelist()
def compute_margin(cost: float, price: float) -> float:
	"""Margen bruto (%) implícito en un precio dado — permite **modificar el precio y actualizar el margen**.
	``price <= 0`` → 0. Se expresa como margen sobre el precio de venta (coherente con ``compute_price``)."""
	price = flt(price)
	cost = flt(cost)
	if price <= 0:
		return 0.0
	return round((1.0 - cost / price) * 100.0, 4)


# --- Navegación de la jerarquía comercial ----------------------------------------------------
@frappe.whitelist()
def commercial_tree(company: str | None = None, parent: str | None = None) -> list[dict]:
	"""Hijos (Item Groups) de un nodo para navegar la jerarquía comercial. Sin ``parent`` arranca en la
	**raíz comercial** de la Company (Proposal Settings) o, si no hay, en el grupo raíz del catálogo."""
	if not parent:
		parent = cfg.commercial_root_item_group(company) or frappe.db.get_value(
			"Item Group", {"is_group": 1, "parent_item_group": ["in", ["", None]]}, "name"
		)
	rows = frappe.get_all(
		"Item Group",
		filters={"parent_item_group": parent} if parent else {},
		fields=["name", "is_group"],
		order_by="name",
	)
	return [{"name": r.name, "is_group": cint(r.is_group)} for r in rows]


@frappe.whitelist()
def items_in_group(item_group: str, txt: str | None = None) -> list[dict]:
	"""Items vendibles de un Item Group (para filtrar la familia). Incluye el perfil de captura resuelto."""
	or_filters = None
	if txt:
		or_filters = {"item_code": ["like", f"%{txt}%"], "item_name": ["like", f"%{txt}%"]}
	rows = frappe.get_all(
		"Item",
		filters={"item_group": item_group, "disabled": 0, "is_sales_item": 1},
		or_filters=or_filters,
		fields=["item_code", "item_name", "stock_uom"],
		order_by="item_name",
		limit=200,
	)
	return [{"item_code": r.item_code, "item_name": r.item_name, "stock_uom": r.stock_uom} for r in rows]


@frappe.whitelist()
def resolve_profile(
	item_code: str | None = None, item_group: str | None = None, company: str | None = None
) -> dict:
	"""Perfil de captura de un Item (o Item Group) + handler externo si el perfil es «catálogo externo».
	El handler lo aporta una app vía el registro de ``configurator`` (p. ej. un catálogo externo)."""
	profile = cfg.resolve_capture_profile(item_code=item_code, item_group=item_group, company=company)
	out = {"profile": profile}
	if profile == cfg.PROFILE_EXTERNAL:
		ig = item_group or (frappe.db.get_value("Item", item_code, "item_group") if item_code else None)
		for handler in cfg.get_capture_profile_handlers():
			hig = handler.get("item_group")
			if hig and (hig == ig or (ig and _is_descendant(ig, hig))):
				out["handler"] = handler
				break
	return out


def _is_descendant(item_group: str, ancestor: str) -> bool:
	"""¿``item_group`` está dentro del subárbol de ``ancestor``? (nested set nativo lft/rgt)."""
	anc = frappe.db.get_value("Item Group", ancestor, ["lft", "rgt"], as_dict=True)
	node = frappe.db.get_value("Item Group", item_group, ["lft", "rgt"], as_dict=True)
	if not anc or not node:
		return False
	return anc.lft <= node.lft and node.rgt <= anc.rgt


# --- Captura de productos (document-agnostic: venta Quotation/Sales Order; ADR-0038 punto 6) --
def _set_if_field(row, fieldname: str, value) -> None:
	"""Fija ``fieldname`` solo si el renglón tiene ese campo (respeta las diferencias entre documentos:
	p. ej. Sales Order Item no tiene ``proposal_supplier`` ni costo congelado)."""
	if value and row.meta.has_field(fieldname):
		row.set(fieldname, value)


def _capture_sold_line(doc, ln: dict, common: dict, base_currency: str | None, freeze: bool):
	"""Agrega UNA línea VENDIDA (Quotation Item o Sales Order Item): precio por **margen bruto** (o ``rate``
	directo) + identidad particular (los campos que el renglón soporte). ``freeze`` congela el costo capturado
	solo donde existen los campos (Quotation Item). Devuelve ``(row, descripción_pendiente|None)``."""
	qty = flt(ln.get("qty")) or 1.0
	margin_pct = flt(ln.get("margin_pct", common.get("margin_pct") or 0))
	cost = flt(ln.get("cost"))
	rate = flt(ln.get("rate")) if ln.get("rate") not in (None, "") else compute_price(cost, margin_pct)
	row = doc.append("items", {"item_code": ln["item_code"], "qty": qty, "rate": rate})
	_set_if_field(row, "proposal_supplier", ln.get("supplier") or common.get("supplier"))
	_set_if_field(row, "proposal_manufacturer", ln.get("manufacturer"))
	_set_if_field(row, "proposal_manufacturer_part_no", ln.get("part_no"))
	if freeze and cost > 0 and row.meta.has_field("proposal_frozen_cost_rate"):
		_freeze_captured_cost(row, cost, doc.get("currency"), base_currency, doc.get("transaction_date"))
	# Orden de Venta creada DIRECTAMENTE (sin Quotation): el ítem de venta tiene `cost_center` obligatorio
	# (guard de la app) y, al no provenir de una Quotation, nadie lo rellena. Fill-if-empty reutilizando la
	# resolución NATIVA de ERPNext (Item→Grupo→Marca→Company) —el mismo mecanismo que la OV usaría al teclear
	# el ítem—, sin tocar el resolutor del punto 3 ni su precedencia. NO aplica a Quotation (su CC vive en el
	# header `proposal_cost_center`) ni al mapeo nativo Quotation→OV; respeta un CC ya asignado; no relaja la
	# obligatoriedad (si no resuelve, el campo sigue vacío y el guard bloquea).
	if doc.doctype == "Sales Order" and row.meta.has_field("cost_center") and not row.get("cost_center"):
		from erpnext.stock.get_item_details import get_default_cost_center

		cc = get_default_cost_center(
			frappe._dict(
				item_code=ln["item_code"],
				company=doc.get("company"),
				customer=doc.get("customer"),
			),
			company=doc.get("company"),
		)
		if cc:
			row.cost_center = cc
	return row, ((row, ln["description"]) if ln.get("description") else None)


def _add_sold_lines(doctype: str, name: str, lines, common) -> dict:
	"""Captura de líneas de VENTA en un documento en Borrador (Quotation o Sales Order), sin requerir una
	Quotation previa. Reutiliza el motor económico (margen bruto) y la identidad particular; el costo
	congelado «un costo, un origen» solo aplica a Quotation (donde existen esos campos)."""
	lines = frappe.parse_json(lines) if isinstance(lines, str) else lines
	common = frappe.parse_json(common) if isinstance(common, str) else (common or {})
	doc = frappe.get_doc(doctype, name)
	doc.check_permission("write")
	if doc.docstatus != 0:
		frappe.throw(_("El documento no está en Borrador."))

	base_currency = get_company_currency(doc.get("company"))
	freeze = doctype == "Quotation"
	child_dt = f"{doctype} Item"
	added, pending = [], []
	for ln in lines or []:
		if not ln.get("item_code"):
			continue
		_row, pend = _capture_sold_line(doc, ln, common, base_currency, freeze)
		if pend:
			pending.append(pend)
		added.append(ln["item_code"])
	doc.save()
	# Descripción particular: el fetch nativo (``get_item_details``) la sobrescribe al guardar el renglón
	# nuevo; se fija después del save sobre la fila ya persistida (misma técnica en venta y compra).
	for row, desc in pending:
		frappe.db.set_value(child_dt, row.name, "description", desc, update_modified=False)
	return {"doctype": doctype, "name": doc.name, "added": added, "count": len(added)}


@frappe.whitelist()
def add_products(quotation: str, lines: str | list, common: str | dict | None = None) -> dict:
	"""Captura múltiple de productos en una **propuesta** (Quotation) en Borrador (ADR-0038): precio por
	margen bruto, identidad particular y costo congelado multimoneda. Reutiliza ``_add_sold_lines``."""
	res = _add_sold_lines("Quotation", quotation, lines, common)
	return {"quotation": res["name"], "added": res["added"], "count": res["count"]}


@frappe.whitelist()
def add_to_sales_order(sales_order: str, lines: str | list, common: str | dict | None = None) -> dict:
	"""Captura múltiple de productos directamente en una **Orden de Venta** en Borrador, **sin Quotation
	previa** (ADR-0038 punto 6): misma semántica de VENTA (margen bruto + identidad particular en los CF
	``proposal_manufacturer`` / ``proposal_manufacturer_part_no`` del Sales Order Item). La Orden de Venta no
	tiene el motor económico/alcance de la propuesta (no se duplica); el costo congelado no aplica aquí."""
	return _add_sold_lines("Sales Order", sales_order, lines, common)


@frappe.whitelist()
def add_to_purchase_order(purchase_order: str, lines: str | list) -> dict:
	"""Captura múltiple de productos en una **Orden de Compra** en Borrador, **sin Quotation previa**
	(ADR-0038 punto 6). Reutiliza la navegación/perfiles y la identidad particular, pero con **semántica de
	COMPRA**: el precio es el **costo** de compra (``rate = cost``), **SIN margen comercial** (concepto de
	venta que no corresponde a compra). La identidad va a los campos **NATIVOS** del renglón de compra
	(``manufacturer`` / ``manufacturer_part_no``). ``cost_center`` por línea respeta el guard nativo."""
	lines = frappe.parse_json(lines) if isinstance(lines, str) else lines
	po = frappe.get_doc("Purchase Order", purchase_order)
	po.check_permission("write")
	if po.docstatus != 0:
		frappe.throw(_("La Orden de Compra no está en Borrador."))

	added, pending = [], []
	for ln in lines or []:
		item_code = ln.get("item_code")
		if not item_code:
			continue
		cost = ln.get("cost") if ln.get("cost") not in (None, "") else ln.get("rate")
		values = {"item_code": item_code, "qty": flt(ln.get("qty")) or 1.0, "rate": flt(cost)}
		if ln.get("schedule_date"):
			values["schedule_date"] = frappe.utils.getdate(ln["schedule_date"])
		if ln.get("cost_center"):
			values["cost_center"] = ln["cost_center"]
		row = po.append("items", values)
		# Identidad particular en campos NATIVOS de compra (sin CF nuevos, sin margen de venta).
		if ln.get("manufacturer"):
			row.manufacturer = ln["manufacturer"]
		if ln.get("part_no"):
			row.manufacturer_part_no = ln["part_no"]
		if ln.get("description"):
			pending.append((row, ln["description"]))
		added.append(item_code)
	po.save()
	for row, desc in pending:
		frappe.db.set_value("Purchase Order Item", row.name, "description", desc, update_modified=False)
	return {"doctype": "Purchase Order", "name": po.name, "added": added, "count": len(added)}


STATE_EXCEPTION = (
	"exception"  # Quotation Item.proposal_economic_state → economía fijada como excepción de línea
)


def _apply_line_economic(row, economic: dict | None) -> None:
	"""Fija las condiciones económicas de una línea (servicio / bolsa) como EXCEPCIÓN de línea
	(``proposal_economic_state = exception``) para que el materializador preserve la vigencia y las
	condiciones capturadas (comportamiento / periodicidad / compromiso / distribución; ADR-0018/0038)."""
	economic = economic or {}
	behavior = economic.get("behavior")
	if not behavior:
		return
	row.proposal_economic_behavior = behavior
	row.proposal_billing_interval = economic.get("billing_interval") or ""
	row.proposal_billing_interval_count = cint(economic.get("billing_interval_count") or 0)
	row.proposal_commitment_months = cint(economic.get("commitment_months") or 0)
	row.proposal_distribute_over_term = cint(bool(economic.get("distribute")))
	row.proposal_economic_state = STATE_EXCEPTION


def _append_activities(doc, item_code: str, activities: list) -> None:
	"""Agrega actividades de alcance (``Quotation Scope Item``) de un servicio/bolsa: reutilizables
	(``scope_item`` del catálogo) o PARTICULARES (sin ``scope_item``). El perfil profesional es
	``activity_type`` y las horas ``estimated_hours``; el costo de mano de obra (``costing_rate``) lo
	materializa la app en ``save`` desde la matriz de costos. ``include_in_proposal`` por defecto 1."""
	for act in activities or []:
		title = act.get("title")
		hours = flt(act.get("estimated_hours"))
		scope_item = act.get("scope_item")
		if scope_item and not title:
			si = frappe.db.get_value(
				"Scope Item", scope_item, ["title", "estimated_hours", "phase"], as_dict=True
			)
			if si:
				title = si.title
				hours = hours or flt(si.estimated_hours)
		doc.append(
			"quotation_scope_items",
			{
				"scope_item": scope_item or None,
				"item_code": item_code,
				"title": title or item_code,
				"activity_type": act.get("activity_type"),
				"designation": act.get("designation"),
				"grade": act.get("grade"),
				"estimated_hours": hours,
				"phase": act.get("phase"),
				"include_in_proposal": 1 if act.get("include_in_proposal", 1) else 0,
				"auto_generated": 0,  # captura particular/manual (no del catálogo)
			},
		)


def _append_externals(doc, externals: list) -> list:
	"""Agrega costos externos del servicio como ``Proposal Required Item`` con su **identidad particular**
	(fabricante / No. de parte / proveedor / descripción; ADR-0038). Devuelve las filas agregadas (para fijar
	después del save la referencia al renglón de origen, cuyo ``name`` se asigna al guardar)."""
	rows = []
	for ext in externals or []:
		item = ext.get("item")
		if not item:
			continue
		from erpnext_proposals.erpnext_proposals.utils.quotation import _provisioning_channel

		rows.append(
			doc.append(
				"required_items",
				{
					"item": item,
					"qty": flt(ext.get("qty")) or 1.0,
					"uom": ext.get("uom") or frappe.db.get_value("Item", item, "stock_uom"),
					"manufacturer": ext.get("manufacturer"),
					"manufacturer_part_no": ext.get("part_no"),
					"supplier": ext.get("supplier"),
					"description": ext.get("description"),
					# Registro centralizado: insumo externo que APORTA costo; canal derivado (nce/material_request).
					"requirement_kind": "external_input",
					"provisioning_channel": _provisioning_channel(item, "external_input"),
				},
			)
		)
	return rows


@frappe.whitelist()
def add_service(
	quotation: str,
	item_code: str,
	price: float | None = None,
	cost: float | None = None,
	margin_pct: float | None = None,
	economic: str | dict | None = None,
	activities: str | list | None = None,
	externals: str | list | None = None,
) -> dict:
	"""Captura de un **servicio profesional** (ADR-0038): una línea de servicio + sus actividades (alcance
	con perfil profesional y horas) + costos externos (required items) + condiciones económicas. Reutiliza
	las estructuras y el motor económico existentes.

	El precio se fija directo (``price``) o se deriva de ``cost`` + ``margin_pct`` (margen bruto). El costo de
	mano de obra sale de ``estimated_hours x costing_rate`` (matriz de costos, materializado en ``save``) y los
	costos externos de ``required_items``; el margen lo deriva el motor económico («un costo, un origen»)."""
	economic = frappe.parse_json(economic) if isinstance(economic, str) else economic
	activities = frappe.parse_json(activities) if isinstance(activities, str) else activities
	externals = frappe.parse_json(externals) if isinstance(externals, str) else externals
	q = frappe.get_doc("Quotation", quotation)
	q.check_permission("write")
	if q.docstatus != 0:
		frappe.throw(_("La propuesta no está en Borrador."))

	rate = flt(price) if price not in (None, "") else compute_price(flt(cost), flt(margin_pct))
	row = q.append("items", {"item_code": item_code, "qty": 1, "rate": rate})
	_apply_line_economic(row, economic)
	_append_activities(q, item_code, activities)
	ext_rows = _append_externals(q, externals)
	q.save()

	# Renglón de origen de cada componente externo = la línea de servicio (su `name` se asigna al guardar).
	# Trazabilidad propuesta → adquisición (ADR-0038).
	for ext_row in ext_rows:
		frappe.db.set_value(
			"Proposal Required Item", ext_row.name, "source_item_row", row.name, update_modified=False
		)
	return {"quotation": q.name, "service_row": row.name, "rate": rate}


@frappe.whitelist()
def add_hours_bundle(
	quotation: str,
	item_code: str,
	commercialized_hours: float,
	rate: float | None = None,
	cost_per_hour: float | None = None,
	margin_pct: float | None = None,
	economic: str | dict | None = None,
	profiles: str | list | None = None,
) -> dict:
	"""Captura de una **bolsa de horas** (ADR-0038): línea con ``qty = horas comercializadas`` y ``rate =
	tarifa comercial por hora``; su composición de **perfiles profesionales** (``activity_type`` +
	``estimated_hours``) materializa el costo estimado de ejecución y, al ganar, las actividades se vuelven
	Tasks del proyecto para el seguimiento por **Timesheets** (ADR-0025). Condiciones económicas = vigencia.

	La tarifa se fija directa (``rate``) o se deriva de ``cost_per_hour`` + ``margin_pct`` (margen bruto)."""
	economic = frappe.parse_json(economic) if isinstance(economic, str) else economic
	profiles = frappe.parse_json(profiles) if isinstance(profiles, str) else profiles
	q = frappe.get_doc("Quotation", quotation)
	q.check_permission("write")
	if q.docstatus != 0:
		frappe.throw(_("La propuesta no está en Borrador."))

	hours = flt(commercialized_hours) or 1.0
	unit_rate = flt(rate) if rate not in (None, "") else compute_price(flt(cost_per_hour), flt(margin_pct))
	line = q.append("items", {"item_code": item_code, "qty": hours, "rate": unit_rate})
	_apply_line_economic(line, economic)
	# Perfiles profesionales = actividades de ejecución estimada (horas por perfil).
	_append_activities(q, item_code, profiles)
	q.save()
	return {"quotation": q.name, "bundle_row": line.name, "commercialized_hours": hours, "rate": unit_rate}


def _freeze_captured_cost(row, cost: float, q_currency: str, base_currency: str | None, date) -> None:
	"""Congela el costo capturado (origen «vendido») en ``proposal_frozen_cost_*`` normalizado a moneda
	base vía FX nativo (ADR-0024). El marcador ``source`` hace que el materializador (force=False) lo
	preserve en lugar de re-resolver el costo del catálogo. Fail-closed si falta el tipo de cambio."""
	base_amount, rate = try_convert(cost, q_currency, base_currency, date, for_buying=True)
	if base_amount is None:
		frappe.throw(
			_("No hay tipo de cambio {0} → {1} para congelar el costo capturado.").format(
				q_currency, base_currency
			)
		)
	row.proposal_frozen_cost_rate = base_amount
	row.proposal_frozen_cost_source = FROZEN_SOURCE_CAPTURE
	row.proposal_frozen_cost_currency = base_currency
	row.proposal_frozen_cost_source_amount = cost
	row.proposal_frozen_cost_source_currency = q_currency
	row.proposal_frozen_cost_exchange_rate = rate

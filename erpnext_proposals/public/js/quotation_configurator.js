// Configurador comercial integral (ADR-0038) — despachador general «Agregar producto o servicio».
//
// Un único punto de entrada que: navega la jerarquía comercial (Item Groups), resuelve el PERFIL DE
// CAPTURA del Item y presenta el mecanismo correspondiente (producto / servicio profesional / bolsa de
// horas / catálogo externo registrado). Un catálogo externo conserva su propio botón por compatibilidad y
// además puede invocarse desde aquí por el mecanismo de extensión (sin duplicar su lógica). El cálculo
// autoritativo (precio por margen bruto, costo congelado, identidad) vive en el servidor (utils/capture.py).

frappe.provide("erpnext_proposals.configurator");
const CFG = erpnext_proposals.configurator;
const M = "erpnext_proposals.erpnext_proposals.utils.capture";

frappe.ui.form.on("Quotation", {
	refresh(frm) {
		if (frm.doc.docstatus !== 0) return; // solo en Borrador
		frm.add_custom_button(
			__("Agregar producto o servicio"),
			() => CFG.open(frm),
			__("Configurador")
		);
	},
});

// --- Precio / margen (espejo del motor económico server-side, solo para vista previa inmediata) ------
CFG.roundup2 = (v) => Math.ceil(Math.round(flt(v) * 100 * 1e6) / 1e6) / 100;
CFG.price = (cost, margin_pct) =>
	flt(cost) > 0 ? CFG.roundup2(flt(cost) / (1 - flt(margin_pct) / 100)) : 0;
CFG.margin = (cost, price) =>
	flt(price) > 0 ? Math.round((1 - flt(cost) / flt(price)) * 1e4) / 1e2 : 0;

CFG._global = function (path) {
	// Resuelve un dotted-path global del handler de catálogo externo (p. ej. "<app>.<ns>.<abrir_dialogo>").
	return path.split(".").reduce((o, k) => (o ? o[k] : undefined), window);
};

// --- Paso 1: navegar la familia comercial y elegir el Item ------------------------------------------
CFG.open = function (frm) {
	const d = new frappe.ui.Dialog({
		title: __("Agregar producto o servicio"),
		fields: [
			{
				fieldtype: "Link",
				fieldname: "item_group",
				label: __("Familia comercial"),
				options: "Item Group",
				description: __("Navega la jerarquía comercial de grupos."),
			},
			{
				fieldtype: "Link",
				fieldname: "item_code",
				label: __("Producto o servicio"),
				options: "Item",
				reqd: 1,
				get_query: () => {
					const ig = d.get_value("item_group");
					const filters = { is_sales_item: 1, disabled: 0 };
					if (ig) filters.item_group = ig;
					return { filters };
				},
			},
			{ fieldtype: "HTML", fieldname: "hint" },
		],
		primary_action_label: __("Continuar"),
		primary_action: () => {
			const item_code = d.get_value("item_code");
			if (!item_code) return;
			frappe.call({
				method: M + ".resolve_profile",
				args: {
					item_code,
					item_group: d.get_value("item_group"),
					company: frm.doc.company,
				},
				callback: (r) => {
					d.hide();
					CFG.dispatch(frm, item_code, d.get_value("item_group"), r.message || {});
				},
			});
		},
	});
	d.show();
};

// --- Despacho por perfil de captura -----------------------------------------------------------------
CFG.dispatch = function (frm, item_code, item_group, resolved) {
	const profile = resolved.profile;
	if (profile === "externo") {
		const handler = resolved.handler || {};
		const fn = handler.client_handler && CFG._global(handler.client_handler);
		if (typeof fn === "function") {
			fn(frm); // reutiliza el diálogo de captura del catálogo externo registrado
			return;
		}
		frappe.msgprint({
			title: __("Catálogo externo"),
			message: __("Este catálogo externo no expone un mecanismo de captura en cliente."),
			indicator: "orange",
		});
		return;
	}
	if (profile === "servicio_profesional") return CFG.capture_service(frm, item_code);
	if (profile === "bolsa_horas") return CFG.capture_hours(frm, item_code);
	return CFG.capture_products(frm, item_group, item_code); // producto / convencional
};

// --- Captura múltiple de productos (tabla nativa como destino) --------------------------------------
CFG.capture_products = function (frm, item_group, first_item) {
	const lines = [];
	const d = new frappe.ui.Dialog({
		title: __("Captura de productos"),
		size: "large",
		fields: [
			{
				fieldtype: "Section Break",
				label: __("Valores comunes (aplican salvo excepción por línea)"),
			},
			{
				fieldtype: "Link",
				fieldname: "common_supplier",
				label: __("Proveedor"),
				options: "Supplier",
			},
			{ fieldtype: "Column Break" },
			{
				fieldtype: "Float",
				fieldname: "common_margin",
				label: __("Margen % común"),
				default: 0,
			},
			{ fieldtype: "Section Break", label: __("Producto") },
			{
				fieldtype: "Link",
				fieldname: "item_code",
				label: __("Producto"),
				options: "Item",
				default: first_item,
				get_query: () => {
					const filters = { is_sales_item: 1, disabled: 0 };
					if (item_group) filters.item_group = item_group;
					return { filters };
				},
			},
			{ fieldtype: "Float", fieldname: "qty", label: __("Cantidad"), default: 1 },
			{
				fieldtype: "Currency",
				fieldname: "cost",
				label: __("Costo unitario (en moneda de la propuesta)"),
			},
			{ fieldtype: "Float", fieldname: "margin", label: __("Margen % (excepción)") },
			{ fieldtype: "Column Break" },
			{
				fieldtype: "Currency",
				fieldname: "rate",
				label: __("Precio directo (opcional, actualiza margen)"),
			},
			{
				fieldtype: "Link",
				fieldname: "manufacturer",
				label: __("Fabricante"),
				options: "Manufacturer",
			},
			{ fieldtype: "Data", fieldname: "part_no", label: __("No. de parte del fabricante") },
			{
				fieldtype: "Link",
				fieldname: "supplier",
				label: __("Proveedor (excepción)"),
				options: "Supplier",
			},
			{
				fieldtype: "Small Text",
				fieldname: "description",
				label: __("Descripción particular"),
			},
			{ fieldtype: "HTML", fieldname: "preview" },
			{ fieldtype: "Section Break", label: __("Productos a agregar") },
			{ fieldtype: "HTML", fieldname: "list" },
		],
		primary_action_label: __("Agregar a la lista"),
		primary_action: () => {
			const row = CFG._collect_row(d);
			if (!row) return;
			lines.push(row);
			CFG._render_list(d, lines);
			// limpiar campos por línea (conserva comunes) para captura continua
			[
				"item_code",
				"cost",
				"margin",
				"rate",
				"manufacturer",
				"part_no",
				"supplier",
				"description",
			].forEach((f) => d.set_value(f, f === "item_code" ? "" : f === "margin" ? 0 : ""));
			d.set_value("qty", 1);
			CFG._render_preview(d);
		},
	});

	// vista previa de precio/margen en vivo
	["cost", "margin", "rate", "common_margin"].forEach(
		(f) => d.fields_dict[f] && (d.fields_dict[f].df.onchange = () => CFG._render_preview(d))
	);

	d.set_secondary_action_label(__("Finalizar y agregar a la propuesta"));
	d.set_secondary_action(() => {
		const pending = CFG._collect_row(d, true);
		if (pending) lines.push(pending);
		if (!lines.length) {
			frappe.msgprint(__("No hay productos capturados."));
			return;
		}
		frappe.call({
			method: M + ".add_products",
			args: {
				quotation: frm.doc.name,
				lines: JSON.stringify(lines),
				common: JSON.stringify({
					supplier: d.get_value("common_supplier") || undefined,
					margin_pct: flt(d.get_value("common_margin")),
				}),
			},
			freeze: true,
			freeze_message: __("Agregando productos…"),
			callback: (r) => {
				d.hide();
				frm.reload_doc().then(() =>
					frappe.show_alert({
						message: __("{0} producto(s) agregado(s). Puede editarlos en la tabla.", [
							(r.message && r.message.count) || lines.length,
						]),
						indicator: "green",
					})
				);
			},
		});
	});

	CFG._render_preview(d);
	CFG._render_list(d, lines);
	d.show();
};

CFG._collect_row = function (d, silent) {
	const item_code = d.get_value("item_code");
	if (!item_code) {
		if (!silent) frappe.msgprint(__("Seleccione un producto."));
		return null;
	}
	const cost = flt(d.get_value("cost"));
	const margin = flt(d.get_value("margin")) || flt(d.get_value("common_margin"));
	const rate = flt(d.get_value("rate"));
	return {
		item_code,
		qty: flt(d.get_value("qty")) || 1,
		cost: cost || undefined,
		margin_pct: margin || undefined,
		rate: rate || undefined,
		manufacturer: d.get_value("manufacturer") || undefined,
		part_no: d.get_value("part_no") || undefined,
		supplier: d.get_value("supplier") || undefined,
		description: d.get_value("description") || undefined,
	};
};

CFG._render_preview = function (d) {
	const cost = flt(d.get_value("cost"));
	const margin = flt(d.get_value("margin")) || flt(d.get_value("common_margin"));
	let rate = flt(d.get_value("rate"));
	let msg;
	if (rate > 0 && cost > 0) {
		msg = __("Precio directo {0} → margen {1}%", [
			format_currency(rate),
			CFG.margin(cost, rate),
		]);
	} else if (cost > 0) {
		rate = CFG.price(cost, margin);
		msg = __("Costo {0} + margen {1}% → precio {2}", [
			format_currency(cost),
			margin,
			format_currency(rate),
		]);
	} else {
		msg = __("Capture el costo y margen, o un precio directo.");
	}
	d.fields_dict.preview.$wrapper.html(
		`<div class="text-muted small">${frappe.utils.escape_html(msg)}</div>`
	);
};

CFG._render_list = function (d, lines) {
	if (!lines.length) {
		d.fields_dict.list.$wrapper.html(
			`<div class="text-muted small">${__("Sin productos aún.")}</div>`
		);
		return;
	}
	const rows = lines
		.map(
			(l, i) =>
				`<tr><td>${i + 1}</td><td>${frappe.utils.escape_html(
					l.item_code
				)}</td><td class="text-right">${l.qty}</td>` +
				`<td class="text-right">${
					l.rate
						? format_currency(l.rate)
						: l.cost
						? format_currency(CFG.price(l.cost, l.margin_pct || 0))
						: "—"
				}</td>` +
				`<td>${frappe.utils.escape_html(l.manufacturer || "")}</td>` +
				`<td><button class="btn btn-xs btn-default" data-rm="${i}">${__(
					"Quitar"
				)}</button></td></tr>`
		)
		.join("");
	const html =
		`<table class="table table-bordered table-sm"><thead><tr><th>#</th><th>${__(
			"Producto"
		)}</th>` +
		`<th class="text-right">${__("Cant.")}</th><th class="text-right">${__("Precio")}</th>` +
		`<th>${__("Fabricante")}</th><th></th></tr></thead><tbody>${rows}</tbody></table>`;
	d.fields_dict.list.$wrapper.html(html);
	d.fields_dict.list.$wrapper.find("[data-rm]").on("click", function () {
		lines.splice(cint($(this).attr("data-rm")), 1);
		CFG._render_list(d, lines);
	});
};

// --- Utilidades comunes para actividades/perfiles (lista continua) ----------------------------------
CFG._activity_fields = function () {
	return [
		{
			fieldtype: "Link",
			fieldname: "designation",
			label: __("Perfil profesional"),
			options: "Designation",
		},
		{
			fieldtype: "Link",
			fieldname: "activity_type",
			label: __("Tipo de actividad"),
			options: "Activity Type",
		},
		{ fieldtype: "Column Break" },
		{ fieldtype: "Float", fieldname: "estimated_hours", label: __("Horas estimadas") },
		{ fieldtype: "Data", fieldname: "title", label: __("Actividad") },
	];
};
CFG._collect_activity = function (d) {
	const hours = flt(d.get_value("estimated_hours"));
	const designation = d.get_value("designation");
	if (!(hours > 0) && !designation) return null;
	return {
		designation: designation || undefined,
		activity_type: d.get_value("activity_type") || undefined,
		estimated_hours: hours || undefined,
		title: d.get_value("title") || undefined,
	};
};
CFG._clear_activity = function (d) {
	["designation", "activity_type", "title"].forEach((f) => d.set_value(f, ""));
	d.set_value("estimated_hours", 0);
};
CFG._render_activity_list = function (d, field, list) {
	if (!list.length) {
		d.fields_dict[field].$wrapper.html(
			`<div class="text-muted small">${__("Sin actividades aún.")}</div>`
		);
		return;
	}
	const rows = list
		.map(
			(a, i) =>
				`<tr><td>${i + 1}</td><td>${frappe.utils.escape_html(
					a.title || a.designation || ""
				)}</td>` +
				`<td>${frappe.utils.escape_html(a.designation || "")}</td><td class="text-right">${
					a.estimated_hours || 0
				}</td>` +
				`<td><button class="btn btn-xs btn-default" data-rm="${i}">${__(
					"Quitar"
				)}</button></td></tr>`
		)
		.join("");
	d.fields_dict[field].$wrapper.html(
		`<table class="table table-bordered table-sm"><thead><tr><th>#</th><th>${__(
			"Actividad"
		)}</th>` +
			`<th>${__("Perfil")}</th><th class="text-right">${__(
				"Horas"
			)}</th><th></th></tr></thead><tbody>${rows}</tbody></table>`
	);
	d.fields_dict[field].$wrapper.find("[data-rm]").on("click", function () {
		list.splice(cint($(this).attr("data-rm")), 1);
		CFG._render_activity_list(d, field, list);
	});
};

// --- Configurador de SERVICIO PROFESIONAL -----------------------------------------------------------
CFG.capture_service = function (frm, item_code) {
	const activities = [];
	const externals = [];
	const d = new frappe.ui.Dialog({
		title: __("Servicio profesional: {0}", [item_code]),
		size: "large",
		fields: [
			{ fieldtype: "Section Break", label: __("Precio y condiciones económicas") },
			{
				fieldtype: "Currency",
				fieldname: "price",
				label: __("Precio del servicio"),
				reqd: 1,
			},
			{
				fieldtype: "Select",
				fieldname: "behavior",
				label: __("Comportamiento económico"),
				options: "\none_time\nrecurring\ninfrastructure",
				default: "one_time",
			},
			{ fieldtype: "Column Break" },
			{ fieldtype: "Int", fieldname: "commitment_months", label: __("Compromiso (meses)") },
			{
				fieldtype: "Select",
				fieldname: "billing_interval",
				label: __("Periodicidad (si recurrente)"),
				options: "\nMonth\nYear\nWeek\nDay",
				depends_on: "eval:doc.behavior=='recurring'",
			},
			{ fieldtype: "Section Break", label: __("Actividades (perfil profesional + horas)") },
			...CFG._activity_fields(),
			{ fieldtype: "Button", fieldname: "add_activity", label: __("Agregar actividad") },
			{ fieldtype: "HTML", fieldname: "activity_list" },
			{ fieldtype: "Section Break", label: __("Costos externos (Items requeridos)") },
			{
				fieldtype: "Link",
				fieldname: "ext_item",
				label: __("Item externo"),
				options: "Item",
			},
			{ fieldtype: "Float", fieldname: "ext_qty", label: __("Cantidad"), default: 1 },
			{ fieldtype: "Button", fieldname: "add_external", label: __("Agregar externo") },
			{ fieldtype: "HTML", fieldname: "external_list" },
		],
		primary_action_label: __("Agregar servicio a la propuesta"),
		primary_action: () => {
			const act = CFG._collect_activity(d);
			if (act) activities.push(act);
			const ext = d.get_value("ext_item")
				? { item: d.get_value("ext_item"), qty: flt(d.get_value("ext_qty")) || 1 }
				: null;
			if (ext) externals.push(ext);
			if (!flt(d.get_value("price"))) {
				frappe.msgprint(__("Capture el precio del servicio."));
				return;
			}
			frappe.call({
				method: M + ".add_service",
				args: {
					quotation: frm.doc.name,
					item_code,
					price: flt(d.get_value("price")),
					economic: JSON.stringify({
						behavior: d.get_value("behavior"),
						billing_interval: d.get_value("billing_interval") || undefined,
						commitment_months: cint(d.get_value("commitment_months")),
					}),
					activities: JSON.stringify(activities),
					externals: JSON.stringify(externals),
				},
				freeze: true,
				callback: () => {
					d.hide();
					frm.reload_doc().then(() =>
						frappe.show_alert({
							message: __("Servicio agregado."),
							indicator: "green",
						})
					);
				},
			});
		},
	});
	d.fields_dict.add_activity.$input.on("click", () => {
		const act = CFG._collect_activity(d);
		if (!act) {
			frappe.msgprint(__("Capture el perfil y/o las horas de la actividad."));
			return;
		}
		activities.push(act);
		CFG._render_activity_list(d, "activity_list", activities);
		CFG._clear_activity(d);
	});
	d.fields_dict.add_external.$input.on("click", () => {
		if (!d.get_value("ext_item")) return;
		externals.push({ item: d.get_value("ext_item"), qty: flt(d.get_value("ext_qty")) || 1 });
		CFG._render_external_list(d, externals);
		d.set_value("ext_item", "");
		d.set_value("ext_qty", 1);
	});
	CFG._render_activity_list(d, "activity_list", activities);
	CFG._render_external_list(d, externals);
	d.show();
};

CFG._render_external_list = function (d, externals) {
	if (!externals.length) {
		d.fields_dict.external_list.$wrapper.html(
			`<div class="text-muted small">${__("Sin externos aún.")}</div>`
		);
		return;
	}
	const rows = externals
		.map(
			(e, i) =>
				`<tr><td>${i + 1}</td><td>${frappe.utils.escape_html(
					e.item
				)}</td><td class="text-right">${e.qty}</td>` +
				`<td><button class="btn btn-xs btn-default" data-rmx="${i}">${__(
					"Quitar"
				)}</button></td></tr>`
		)
		.join("");
	d.fields_dict.external_list.$wrapper.html(
		`<table class="table table-bordered table-sm"><thead><tr><th>#</th><th>${__(
			"Item externo"
		)}</th>` +
			`<th class="text-right">${__(
				"Cant."
			)}</th><th></th></tr></thead><tbody>${rows}</tbody></table>`
	);
	d.fields_dict.external_list.$wrapper.find("[data-rmx]").on("click", function () {
		externals.splice(cint($(this).attr("data-rmx")), 1);
		CFG._render_external_list(d, externals);
	});
};

// --- Configurador de BOLSA DE HORAS -----------------------------------------------------------------
CFG.capture_hours = function (frm, item_code) {
	const profiles = [];
	const d = new frappe.ui.Dialog({
		title: __("Bolsa de horas: {0}", [item_code]),
		size: "large",
		fields: [
			{ fieldtype: "Section Break", label: __("Comercial y condiciones económicas") },
			{
				fieldtype: "Float",
				fieldname: "commercialized_hours",
				label: __("Horas comercializadas"),
				reqd: 1,
			},
			{
				fieldtype: "Currency",
				fieldname: "rate",
				label: __("Tarifa comercial por hora"),
				reqd: 1,
			},
			{ fieldtype: "Column Break" },
			{
				fieldtype: "Select",
				fieldname: "behavior",
				label: __("Comportamiento económico"),
				options: "\none_time\nrecurring",
				default: "one_time",
			},
			{
				fieldtype: "Int",
				fieldname: "commitment_months",
				label: __("Vigencia / compromiso (meses)"),
			},
			{
				fieldtype: "Section Break",
				label: __("Composición de perfiles (horas estimadas de ejecución)"),
			},
			...CFG._activity_fields(),
			{ fieldtype: "Button", fieldname: "add_activity", label: __("Agregar perfil") },
			{ fieldtype: "HTML", fieldname: "activity_list" },
		],
		primary_action_label: __("Agregar bolsa a la propuesta"),
		primary_action: () => {
			const act = CFG._collect_activity(d);
			if (act) profiles.push(act);
			if (
				!(flt(d.get_value("commercialized_hours")) > 0) ||
				!(flt(d.get_value("rate")) > 0)
			) {
				frappe.msgprint(__("Capture horas comercializadas y tarifa."));
				return;
			}
			frappe.call({
				method: M + ".add_hours_bundle",
				args: {
					quotation: frm.doc.name,
					item_code,
					commercialized_hours: flt(d.get_value("commercialized_hours")),
					rate: flt(d.get_value("rate")),
					economic: JSON.stringify({
						behavior: d.get_value("behavior"),
						commitment_months: cint(d.get_value("commitment_months")),
					}),
					profiles: JSON.stringify(profiles),
				},
				freeze: true,
				callback: () => {
					d.hide();
					frm.reload_doc().then(() =>
						frappe.show_alert({
							message: __("Bolsa de horas agregada."),
							indicator: "green",
						})
					);
				},
			});
		},
	});
	d.fields_dict.add_activity.$input.on("click", () => {
		const act = CFG._collect_activity(d);
		if (!act) {
			frappe.msgprint(__("Capture el perfil y las horas."));
			return;
		}
		profiles.push(act);
		CFG._render_activity_list(d, "activity_list", profiles);
		CFG._clear_activity(d);
	});
	CFG._render_activity_list(d, "activity_list", profiles);
	d.show();
};

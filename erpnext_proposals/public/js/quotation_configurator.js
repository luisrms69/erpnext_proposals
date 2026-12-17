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
const TPL = "erpnext_proposals.erpnext_proposals.utils.configurator";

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

CFG._global = function (path) {
	// Resuelve un dotted-path global del handler de catálogo externo (p. ej. "<app>.<ns>.<abrir_dialogo>").
	return path.split(".").reduce((o, k) => (o ? o[k] : undefined), window);
};

// Fuente ÚNICA del alta de líneas del configurador en `items`. Reutiliza la fila vacía inicial que
// ERPNext deja en un documento NUEVO (mismo criterio probado del cotizador Microsoft: `__islocal` sin
// item_code/qty/rate) en vez de crear una segunda fila con `add_child` y dejar la vacía HUÉRFANA —esa
// fila vacía bloquea el guardado y el grid la re-crea al borrarla—. En un documento ya guardado (sin
// fila vacía inicial) agrega con `add_child` normal. TODAS las capturas (producto, servicio, bolsa de
// horas) pasan por aquí para no dejar filas vacías. No elimina filas ni toca la validación fiscal.
CFG._claim_item_row = function (frm, values) {
	let row = (frm.doc.items || []).find(
		(it) => it.__islocal && !it.item_code && !flt(it.qty) && !flt(it.rate)
	);
	if (row) {
		Object.assign(row, values);
	} else {
		row = frm.add_child("items", values);
	}
	return row;
};

// --- Paso 1: navegar la familia comercial y elegir el Item ------------------------------------------
// ÚNICA diferencia respecto al modal original: el campo «Familia comercial» se filtra al subárbol de la
// categoría raíz del catálogo (commercial_root_item_group en Proposal Settings) con el filtro NATIVO de
// Frappe (get_query sobre lft/rgt). Sin raíz configurada, se comporta como el original (sin filtro).
CFG.open = function (frm) {
	const build = (g) => {
		const d = new frappe.ui.Dialog({
			title: __("Agregar producto o servicio"),
			fields: [
				{
					fieldtype: "Link",
					fieldname: "item_group",
					label: __("Familia comercial"),
					options: "Item Group",
					description: __(
						"Navega la jerarquía comercial; selecciona una familia terminal."
					),
					get_query: () =>
						// Solo familias TERMINALES (is_group=0) del subárbol de la raíz comercial.
						g
							? { filters: { lft: [">=", g.lft], rgt: ["<=", g.rgt], is_group: 0 } }
							: { filters: { is_group: 0 } },
				},
				{
					fieldtype: "Link",
					fieldname: "item_code",
					label: __("Producto o servicio"),
					options: "Item",
					reqd: 1,
					get_query: () => ({
						// Link-query NATIVA de servidor: vendibles + activos, acotados a la familia
						// terminal elegida o, si aún no se elige, al subárbol de la raíz comercial
						// (nunca todo el sistema). No sustituye el selector; solo corrige el filtro.
						query: TPL + ".commercial_sales_item_query",
						filters: {
							company: frm.doc.company,
							item_group: d.get_value("item_group") || "",
						},
					}),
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
		// Mostrar el NOMBRE comercial del Item bajo el selector (componente nativo: descripción del campo),
		// conservando internamente el código. Sin cambios globales a Item.
		d.fields_dict.item_code.df.onchange = () => {
			const code = d.get_value("item_code");
			if (!code) return d.fields_dict.item_code.set_description("");
			frappe.db
				.get_value("Item", code, "item_name")
				.then((x) =>
					d.fields_dict.item_code.set_description((x.message || {}).item_name || "")
				);
		};
		d.show();
	};

	// Resolver el subárbol de la raíz comercial (lft/rgt) antes de abrir; sin raíz → sin filtro (original).
	frappe.db
		.get_value("Proposal Settings", { company: frm.doc.company }, "commercial_root_item_group")
		.then((r) => {
			const root = (r.message || {}).commercial_root_item_group;
			if (!root) return build(null);
			frappe.db.get_value("Item Group", root, ["lft", "rgt"]).then((x) => {
				const g = x.message || {};
				build(g.lft >= 0 ? g : null);
			});
		});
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
	// Resolver el NOMBRE comercial una sola vez y pasarlo a la captura (se muestra en lugar del código).
	frappe.db.get_value("Item", item_code, "item_name").then((r) => {
		const item_name = (r.message || {}).item_name || item_code;
		if (profile === "servicio_profesional")
			return CFG.capture_service(frm, item_code, item_name);
		if (profile === "bolsa_horas") return CFG.capture_hours(frm, item_code, item_name);
		return CFG.capture_products(frm, item_group, item_code, item_name); // producto / convencional
	});
};

// --- Captura de UN producto (tabla nativa de Items como destino, vía frm.add_child) ------------------
// Mecanismo NATIVO: el producto se agrega a `frm.doc.items` con frm.add_child + el evento nativo
// `item_code` (get_item_details), que puebla nombre, UdM, factor de conversión y precio de lista — igual
// que al teclear el artículo en la grilla. Funciona en cotizaciones nuevas sin guardar. El artículo ya
// viene elegido del selector comercial (paso 1); aquí se muestra por su NOMBRE (no por el código).
CFG.capture_products = function (frm, item_group, item_code, item_name) {
	const currency = frm.doc.currency || "";
	const d = new frappe.ui.Dialog({
		title: __("Agregar producto"),
		fields: [
			{
				fieldtype: "Data",
				fieldname: "item_display",
				label: __("Producto"),
				read_only: 1,
				default: item_name || item_code,
			},
			{ fieldtype: "Float", fieldname: "qty", label: __("Cantidad"), default: 1 },
			{ fieldtype: "Column Break" },
			{
				fieldtype: "Currency",
				fieldname: "rate",
				label: currency ? __("Precio unitario ({0})", [currency]) : __("Precio unitario"),
				description: __("Opcional; si se omite, toma el de la lista de precios."),
			},
			{ fieldtype: "Section Break", label: __("Datos opcionales") },
			{
				fieldtype: "Link",
				fieldname: "supplier",
				label: __("Proveedor"),
				options: "Supplier",
			},
			{
				fieldtype: "Link",
				fieldname: "manufacturer",
				label: __("Fabricante"),
				options: "Manufacturer",
			},
			{ fieldtype: "Data", fieldname: "part_no", label: __("No. de parte del fabricante") },
		],
		primary_action_label: __("Agregar y elegir otro"),
		primary_action: async () => {
			if (!(await CFG._add_product_line(frm, item_code, d))) return; // error → no cierra
			CFG._suggest_template(frm, item_code);
			d.hide();
			frappe.show_alert({
				message: __("«{0}» agregado. Elija otro producto o servicio.", [
					item_name || item_code,
				]),
				indicator: "green",
			});
			CFG.open(frm); // vuelve al selector comercial (permite agregar de otras familias)
		},
	});
	d.set_secondary_action_label(__("Agregar y cerrar"));
	d.set_secondary_action(async () => {
		if (!(await CFG._add_product_line(frm, item_code, d))) return;
		CFG._suggest_template(frm, item_code);
		d.hide();
		frappe.show_alert({
			message: __("«{0}» agregado a la propuesta. Revise y guarde.", [
				item_name || item_code,
			]),
			indicator: "green",
		});
	});
	d.show();
};

// Agrega UNA línea de producto a la tabla nativa. Devuelve true si tuvo éxito; en error avisa y devuelve
// false SIN cerrar el diálogo (recuperación de captura sin bloqueo).
CFG._add_product_line = async function (frm, item_code, d) {
	let row;
	try {
		const qty = flt(d.get_value("qty")) || 1;
		row = CFG._claim_item_row(frm, { item_code, qty });
		await frm.script_manager.trigger("item_code", row.doctype, row.name);
		if (d.get_value("supplier")) row.proposal_supplier = d.get_value("supplier");
		if (d.get_value("manufacturer")) row.proposal_manufacturer = d.get_value("manufacturer");
		if (d.get_value("part_no")) row.proposal_manufacturer_part_no = d.get_value("part_no");
		const rate = flt(d.get_value("rate"));
		if (rate) await frappe.model.set_value(row.doctype, row.name, "rate", rate);
		frm.refresh_field("items");
		CFG._autofill_cost_center(frm);
		return true;
	} catch (e) {
		// Recuperación: si el evento nativo falló, retira la fila parcial para no dejar la cotización
		// en un estado imposible de guardar, y deja el diálogo abierto para reintentar.
		if (row) {
			frm.doc.items = (frm.doc.items || []).filter((r) => r.name !== row.name);
			frm.refresh_field("items");
		}
		frappe.msgprint({
			title: __("No se pudo agregar el producto"),
			message: (e && e.message) || __("Revise los datos e intente de nuevo."),
			indicator: "red",
		});
		return false;
	}
};

// Asignación automática del centro de costos de la propuesta (ADR-0038 punto 3): al incorporar artículos
// por el configurador, reutiliza el resolutor nativo de ERPNext (Item/Item Group/Brand `selling_cost_center`)
// vía endpoint whitelisted y setea `proposal_cost_center` EN EL FORMULARIO, antes de guardar (el campo es
// obligatorio y bloquea el guardado si queda vacío). Respeta una selección manual previa (no sobrescribe) y
// deja el campo vacío para selección manual cuando no hay un centro de costos único inequívoco. La validación
// del servidor (hook `before_validate`) conserva el mismo fill-if-empty como red de seguridad.
CFG._autofill_cost_center = function (frm) {
	if (frm.doc.proposal_cost_center || !frm.doc.company) return; // respeta selección manual / valor previo
	const item_codes = (frm.doc.items || []).map((r) => r.item_code).filter(Boolean);
	if (!item_codes.length) return;
	frappe
		.call({
			method: "erpnext_proposals.erpnext_proposals.utils.cost_center.resolve_cost_center_for_items",
			args: { company: frm.doc.company, item_codes: JSON.stringify(item_codes) },
		})
		.then((r) => {
			const cc = r && r.message;
			if (cc && !frm.doc.proposal_cost_center) frm.set_value("proposal_cost_center", cc);
		});
};

// Selección predeterminada de plantilla por producto (ADR-0038): si el Item está asociado a Proposal
// Template(s) por su tabla `template_items`. NUNCA sobrescribe una plantilla ya elegida: única → se
// aplica; varias → el vendedor elige (sin imponer).
CFG._suggest_template = function (frm, item_code) {
	if (frm.doc.proposal_template || !item_code) return;
	frappe.call({ method: TPL + ".templates_for_item", args: { item_code } }).then((r) => {
		const tpls = (r && r.message) || [];
		if (!tpls.length || frm.doc.proposal_template) return;
		if (tpls.length === 1) {
			frm.set_value("proposal_template", tpls[0]);
			frappe.show_alert({
				message: __("Plantilla seleccionada automáticamente: {0}", [tpls[0]]),
				indicator: "blue",
			});
			return;
		}
		frappe.prompt(
			[
				{
					fieldtype: "Select",
					fieldname: "tpl",
					label: __("Plantilla sugerida"),
					options: [""].concat(tpls).join("\n"),
				},
			],
			(v) => {
				if (v.tpl && !frm.doc.proposal_template) frm.set_value("proposal_template", v.tpl);
			},
			__("Varias plantillas aplican a este producto"),
			__("Usar plantilla")
		);
	});
};

// --- Utilidades comunes para actividades/perfiles (lista continua) ----------------------------------
CFG._activity_fields = function (frm) {
	// Sin «Tipo de actividad» (Activity Type) en la captura comercial: el costeo laboral se resuelve por
	// CATEGORÍA (Employee Grade) → Proposal Cost Matrix (ADR-0039). Se ofrecen EXCLUSIVAMENTE las categorías
	// comercializables declaradas en Proposal Settings de la Company (link-query commercial_grade_query).
	return [
		{
			fieldtype: "Link",
			fieldname: "grade",
			label: __("Categoría (perfil profesional)"),
			options: "Employee Grade",
			get_query: () => ({
				query: "erpnext_proposals.erpnext_proposals.utils.configurator.commercial_grade_query",
				filters: { company: frm.doc.company },
			}),
		},
		{ fieldtype: "Column Break" },
		{ fieldtype: "Float", fieldname: "estimated_hours", label: __("Horas estimadas") },
		{ fieldtype: "Data", fieldname: "title", label: __("Actividad") },
	];
};
CFG._collect_activity = function (d) {
	const hours = flt(d.get_value("estimated_hours"));
	const grade = d.get_value("grade");
	if (!(hours > 0) && !grade) return null;
	return {
		grade: grade || undefined,
		estimated_hours: hours || undefined,
		title: d.get_value("title") || undefined,
	};
};
CFG._clear_activity = function (d) {
	["grade", "title"].forEach((f) => d.set_value(f, ""));
	d.set_value("estimated_hours", 0);
};
// Anota en el campo de categoría qué categorías comercializables tienen costo incompleto o inexistente
// (se pueden ofrecer —disponibilidad ≠ costo—, pero bloquearán la formalización). Solo informativo.
CFG._wire_grade_status = function (frm, d) {
	const f = d.fields_dict.grade;
	if (!f) return;
	frappe
		.xcall("erpnext_proposals.erpnext_proposals.utils.configurator.commercial_grade_options", {
			company: frm.doc.company,
		})
		.then((opts) => {
			const bad = (opts || []).filter((o) => !o.usable).map((o) => o.grade);
			if (bad.length) {
				f.set_description(
					__(
						"Categorías con costo incompleto/inexistente (bloquean la formalización): {0}",
						[bad.join(", ")]
					)
				);
			}
		});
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
					a.title || a.grade || ""
				)}</td>` +
				`<td>${frappe.utils.escape_html(a.grade || "")}</td><td class="text-right">${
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
			`<th>${__("Categoría")}</th><th class="text-right">${__(
				"Horas"
			)}</th><th></th></tr></thead><tbody>${rows}</tbody></table>`
	);
	d.fields_dict[field].$wrapper.find("[data-rm]").on("click", function () {
		list.splice(cint($(this).attr("data-rm")), 1);
		CFG._render_activity_list(d, field, list);
	});
};

// --- Escritura NATIVA en las tablas del documento en memoria (frm.add_child) ------------------------
// Espejo de utils/capture.py para servicio/bolsa, SIN congelamiento cambiario ni vinculación source_item_row
// (enriquecimiento posterior desde la cotización). El costo/tarifa laboral se materializan en `validate`.
CFG._add_activities = function (frm, item_code, activities) {
	// Actividades de alcance (Quotation Scope Items): perfil profesional + horas estimadas (captura particular).
	// El comportamiento económico (recurrencia/vigencia) NO se captura aquí: lo resuelve el motor económico
	// existente al materializar en `validate` (sin que el vendedor lo decida manualmente).
	(activities || []).forEach((a) => {
		frm.add_child("quotation_scope_items", {
			item_code,
			title: a.title || item_code,
			grade: a.grade,
			estimated_hours: a.estimated_hours,
			include_in_proposal: 1,
			auto_generated: 0,
		});
	});
	frm.refresh_field("quotation_scope_items");
};
CFG._add_externals = function (frm, externals) {
	// Costos externos estimados (Proposal Required Items): equipos, capacitación, servicios externos u otros
	// insumos. `uom` se resuelve por fetch_from nativo (item.stock_uom). Admite descripción comercial propia.
	(externals || []).forEach((e) => {
		frm.add_child("required_items", {
			item: e.item,
			qty: e.qty || 1,
			description: e.description || undefined,
		});
	});
	frm.refresh_field("required_items");
};

// Plazo contractual (campo header existente `proposal_contract_term_months`): precarga el valor de la
// propuesta o, si está vacío, el default de la Company (Proposal Settings). Editable por negociación. NO es
// un campo nuevo ni toca el motor económico: el horizonte ya lee este campo (max con compromisos/labor).
CFG._apply_term_default = function (frm, d) {
	const current = cint(frm.doc.proposal_contract_term_months);
	if (current > 0) {
		d.set_value("contract_term_months", current);
		return;
	}
	frappe.db
		.get_value(
			"Proposal Settings",
			{ company: frm.doc.company },
			"default_contract_term_months"
		)
		.then((r) => {
			const def = cint((r.message || {}).default_contract_term_months);
			if (def > 0) d.set_value("contract_term_months", def);
		});
};
CFG._write_contract_term = function (frm, d) {
	// Escribe el plazo capturado al campo header. _seed_contract_term (en guardado) respeta un valor ya
	// puesto; así la negociación prevalece. Si queda en 0, no se fuerza (el seed aplicará el default).
	const term = cint(d.get_value("contract_term_months"));
	if (term > 0 && term !== cint(frm.doc.proposal_contract_term_months)) {
		frm.set_value("proposal_contract_term_months", term);
	}
};

// --- Configurador de SERVICIO PROFESIONAL -----------------------------------------------------------
CFG.capture_service = function (frm, item_code, item_name) {
	const activities = [];
	const externals = [];
	const currency = frm.doc.currency || "";
	const d = new frappe.ui.Dialog({
		title: __("Servicio profesional: {0}", [item_name || item_code]),
		size: "large",
		fields: [
			{ fieldtype: "Section Break", label: __("Precio") },
			{
				fieldtype: "Currency",
				fieldname: "price",
				label: currency
					? __("Precio del servicio ({0})", [currency])
					: __("Precio del servicio"),
				description: __("Opcional; si se omite, toma el de la lista de precios."),
			},
			{ fieldtype: "Column Break" },
			{
				fieldtype: "Int",
				fieldname: "contract_term_months",
				label: __("Plazo contractual (meses)"),
				description: __(
					"Duración del contrato de la propuesta; alimenta el horizonte de evaluación. Distinta de la periodicidad de facturación y del comportamiento económico."
				),
			},
			{ fieldtype: "Section Break", label: __("Actividades (perfil profesional + horas)") },
			...CFG._activity_fields(frm),
			{ fieldtype: "Button", fieldname: "add_activity", label: __("Agregar actividad") },
			{ fieldtype: "HTML", fieldname: "activity_list" },
			{
				fieldtype: "Section Break",
				label: __("Insumos externos (equipos, capacitación, servicios…)"),
			},
			{
				fieldtype: "Link",
				fieldname: "ext_item",
				label: __("Insumo externo"),
				options: "Item",
				get_query: () => ({ filters: { is_purchase_item: 1, disabled: 0 } }),
			},
			{ fieldtype: "Float", fieldname: "ext_qty", label: __("Cantidad"), default: 1 },
			{ fieldtype: "Column Break" },
			{
				fieldtype: "Small Text",
				fieldname: "ext_description",
				label: __("Descripción del insumo (opcional)"),
			},
			{ fieldtype: "Button", fieldname: "add_external", label: __("Agregar insumo") },
			{ fieldtype: "HTML", fieldname: "external_list" },
		],
		primary_action_label: __("Agregar servicio a la propuesta"),
		primary_action: async () => {
			const act = CFG._collect_activity(d);
			if (act) activities.push(act);
			if (d.get_value("ext_item"))
				externals.push({
					item: d.get_value("ext_item"),
					qty: flt(d.get_value("ext_qty")) || 1,
					description: d.get_value("ext_description") || undefined,
				});
			try {
				// Línea de servicio NATIVA (en memoria): el evento nativo `item_code` puebla nombre/UdM/
				// factor y el precio de lista. El precio capturado (opcional) prevalece; si se omite, se
				// conserva el de lista. El comportamiento económico lo resuelve el motor económico en `validate`.
				const row = CFG._claim_item_row(frm, { item_code, qty: 1 });
				await frm.script_manager.trigger("item_code", row.doctype, row.name);
				const price = flt(d.get_value("price"));
				if (price) await frappe.model.set_value(row.doctype, row.name, "rate", price);
				frm.refresh_field("items");
				CFG._add_activities(frm, item_code, activities);
				CFG._add_externals(frm, externals);
				CFG._autofill_cost_center(frm);
			} catch (e) {
				frappe.msgprint({
					title: __("No se pudo agregar el servicio"),
					message: (e && e.message) || __("Revise los datos e intente de nuevo."),
					indicator: "red",
				});
				return;
			}
			CFG._write_contract_term(frm, d);
			CFG._suggest_template(frm, item_code);
			d.hide();
			frappe.show_alert({
				message: __("Servicio agregado a la propuesta. Revise y guarde."),
				indicator: "green",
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
		externals.push({
			item: d.get_value("ext_item"),
			qty: flt(d.get_value("ext_qty")) || 1,
			description: d.get_value("ext_description") || undefined,
		});
		CFG._render_external_list(d, externals);
		d.set_value("ext_item", "");
		d.set_value("ext_qty", 1);
		d.set_value("ext_description", "");
	});
	CFG._render_activity_list(d, "activity_list", activities);
	CFG._render_external_list(d, externals);
	d.show();
	CFG._apply_term_default(frm, d);
	CFG._wire_grade_status(frm, d);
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
CFG.capture_hours = function (frm, item_code, item_name) {
	const profiles = [];
	const currency = frm.doc.currency || "";
	const d = new frappe.ui.Dialog({
		title: __("Bolsa de horas: {0}", [item_name || item_code]),
		size: "large",
		fields: [
			{ fieldtype: "Section Break", label: __("Comercial") },
			{
				fieldtype: "Float",
				fieldname: "commercialized_hours",
				label: __("Horas comercializadas"),
				reqd: 1,
			},
			{ fieldtype: "Column Break" },
			{
				fieldtype: "Currency",
				fieldname: "rate",
				label: currency
					? __("Tarifa comercial por hora ({0})", [currency])
					: __("Tarifa comercial por hora"),
				reqd: 1,
			},
			{
				fieldtype: "Int",
				fieldname: "contract_term_months",
				label: __("Plazo contractual (meses)"),
				description: __(
					"Duración del contrato de la propuesta; alimenta el horizonte de evaluación. Distinta de la periodicidad de facturación y del comportamiento económico."
				),
			},
			{
				fieldtype: "Section Break",
				label: __("Composición de perfiles (horas estimadas de ejecución)"),
			},
			...CFG._activity_fields(frm),
			{ fieldtype: "Button", fieldname: "add_activity", label: __("Agregar perfil") },
			{ fieldtype: "HTML", fieldname: "activity_list" },
		],
		primary_action_label: __("Agregar bolsa a la propuesta"),
		primary_action: async () => {
			const act = CFG._collect_activity(d);
			const hours = flt(d.get_value("commercialized_hours"));
			const unit_rate = flt(d.get_value("rate"));
			if (!(hours > 0) || !(unit_rate > 0)) {
				frappe.msgprint(__("Capture horas comercializadas y tarifa."));
				return;
			}
			// Punto 13: la suma de horas asignadas a los PERFILES profesionales debe ser EXACTAMENTE igual a
			// las horas comercializadas (ni excedente ni faltante). Se valida ANTES de incorporar (incluye el
			// perfil pendiente en los campos, sin agregarlo aún para no perderlo ni duplicarlo). Las
			// actividades internas de soporte (PMO) NO cuentan: no se capturan en este diálogo.
			const assigned =
				profiles.reduce((s, p) => s + flt(p.estimated_hours), 0) +
				(act ? flt(act.estimated_hours) : 0);
			if (Math.abs(assigned - hours) > 0.001) {
				const diff = assigned - hours;
				const detalle =
					diff > 0
						? __("Excedente: {0} horas.", [diff])
						: __("Faltante: {0} horas.", [-diff]);
				frappe.msgprint({
					title: __("Las horas de perfiles deben igualar las comercializadas"),
					message: __(
						"Horas comercializadas: {0} · Asignadas a perfiles: {1}. {2} Ajuste la composición de perfiles y vuelva a intentar.",
						[hours, assigned, detalle]
					),
					indicator: "red",
				});
				return; // no cierra el diálogo ni pierde los perfiles capturados
			}
			if (act) profiles.push(act);
			try {
				// Línea de bolsa NATIVA: qty = horas comercializadas; el evento nativo `item_code` puebla
				// nombre/UdM/factor; luego la tarifa comercial por hora prevalece sobre la de lista.
				const row = CFG._claim_item_row(frm, { item_code, qty: hours });
				await frm.script_manager.trigger("item_code", row.doctype, row.name);
				await frappe.model.set_value(row.doctype, row.name, "rate", unit_rate);
				frm.refresh_field("items");
				CFG._add_activities(frm, item_code, profiles);
				CFG._autofill_cost_center(frm);
			} catch (e) {
				frappe.msgprint({
					title: __("No se pudo agregar la bolsa de horas"),
					message: (e && e.message) || __("Revise los datos e intente de nuevo."),
					indicator: "red",
				});
				return;
			}
			CFG._write_contract_term(frm, d);
			CFG._suggest_template(frm, item_code);
			d.hide();
			frappe.show_alert({
				message: __("Bolsa de horas agregada a la propuesta. Revise y guarde."),
				indicator: "green",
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
	CFG._apply_term_default(frm, d);
	CFG._wire_grade_status(frm, d);
};

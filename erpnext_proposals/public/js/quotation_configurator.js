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
		// Botón DIRECTO (sin submenú «Configurador»); abre el asistente visual. Para incorporaciones
		// posteriores en una propuesta ya con cliente/items, el asistente muestra solo familias + búsqueda.
		frm.add_custom_button(__("Agregar producto o servicio"), () => CFG.openWizard(frm));
		// Acceso directo al configurador ÚNICO de insumos externos (equipos/materiales/servicios de compra).
		frm.add_custom_button(__("Agregar insumos externos"), () => CFG.captureExternals(frm));
		CFG._maybeAutoOpenWizard(frm);
		// «Configurar producto o servicio»: edición GENERAL por modalidad (ADR-0038). Reabre el MISMO
		// configurador del renglón SELECCIONADO en modo edición, usando su identificador DEFINITIVO. Solo sobre
		// cotización guardada y sin cambios pendientes (patrón nativo: referencias al `name` ya persistido).
		if (frm.fields_dict.items && frm.fields_dict.items.grid) {
			frm.fields_dict.items.grid.add_custom_button(
				__("Configurar producto o servicio"),
				() => CFG.edit_row(frm)
			);
		}
	},
});

// Inc-05: sugerir la plantilla también cuando el artículo se incorpora por una vía DISTINTA al asistente
// (grilla nativa o Cotizador Microsoft, que dispara el evento nativo `item_code` del renglón). Reutiliza
// EXACTAMENTE el mismo mecanismo (_suggest_template → templates_for_item, que ya resuelve Item + Item Group
// con herencia). Respeta la selección previa (no sobrescribe) y solo actúa en Borrador. No modifica
// acti_customs: engancha el evento nativo del renglón.
frappe.ui.form.on("Quotation Item", {
	item_code(frm, cdt, cdn) {
		if (frm.doc.docstatus !== 0) return;
		const row = locals[cdt] && locals[cdt][cdn];
		if (!row || !row.item_code) return;
		CFG._suggest_template(frm); // reconciliador único-o-manual (sobre todos los artículos)
		CFG._autofill_cost_center(frm);
	},
});

// Al ELIMINAR un renglón, recomputar: una sugerencia automática (plantilla / centro de costos) que dependía
// del artículo retirado debe retirarse o recalcularse. Independiente del orden de incorporación/eliminación.
frappe.ui.form.on("Quotation", {
	items_remove(frm) {
		if (frm.doc.docstatus !== 0) return;
		CFG._suggest_template(frm);
		CFG._autofill_cost_center(frm);
	},
});

// Auto-apertura del asistente en una Quotation NUEVA, con guardas (no interferir con Frappe CRM ni con
// la precarga asíncrona de `erpnext_quotation_prefill.js`, no reabrir en cada refresh, no en existentes).
CFG._maybeAutoOpenWizard = function (frm) {
	if (frm.__ep_wizard_shown) return; // una sola vez por formulario
	if (!frm.is_new() || frm.doc.docstatus !== 0) return; // solo documentos nuevos en Borrador
	// Origen CRM: nunca auto-abrir (la precarga del Deal maneja cliente/items).
	if (frm.doc.crm_deal || (frappe.route_options && frappe.route_options.crm_deal)) return;
	if ((frm.doc.items || []).some((i) => i.item_code)) return; // ya hay items (precarga)
	frm.__ep_wizard_shown = true; // marca ANTES del defer para no encolar múltiples por refresh
	// Diferir para dejar que la precarga ASÍNCRONA del CRM (frappe.call en onload) asiente los items;
	// re-verificar las guardas justo antes de abrir.
	setTimeout(() => {
		if (!frm.is_new() || frm.doc.docstatus !== 0) return;
		if (frm.doc.crm_deal || (frappe.route_options && frappe.route_options.crm_deal)) return;
		if ((frm.doc.items || []).some((i) => i.item_code)) return;
		CFG.openWizard(frm);
	}, 700);
};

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

// --- Edición GENERAL por renglón (todas las modalidades) --------------------------------------------
// Entrada única desde el botón de grid: toma el renglón SELECCIONADO (identidad por `name`, no solo por
// item_code), resuelve su modalidad con el MISMO resolutor que usó al crearlo y reabre su configurador en
// modo edición. Las modalidades núcleo (convencional/servicio/bolsa) reusan sus `capture_*`; el handler
// externo (p. ej. Cotizador Microsoft) se atenderá en su app con el MISMO contrato `editCtx`.
CFG.edit_row = function (frm) {
	if (frm.doc.docstatus !== 0) return;
	// Solo sobre cotización GUARDADA y SIN cambios pendientes: así el renglón tiene su `name` definitivo y los
	// enlaces (source_row/source_item_row) se establecen contra identificadores persistidos (patrón nativo).
	if (frm.is_new() || frm.is_dirty()) {
		frappe.msgprint(
			__(
				"Guarde la cotización (sin cambios pendientes) antes de «Configurar producto o servicio»: así el renglón tiene su identificador definitivo."
			)
		);
		return;
	}
	const sel = (frm.fields_dict.items.grid.get_selected_children() || []).filter(Boolean);
	if (sel.length === 0) {
		frappe.msgprint(__("Seleccione (☑) el renglón que desea configurar."));
		return;
	}
	if (sel.length > 1) {
		frappe.msgprint(__("Seleccione un solo renglón para configurarlo."));
		return;
	}
	const row = sel[0];
	if (!row.item_code) {
		frappe.msgprint(__("El renglón seleccionado no tiene un artículo."));
		return;
	}
	frappe
		.xcall(M + ".resolve_profile", { item_code: row.item_code, company: frm.doc.company })
		.then((res) => {
			const profile = (res && res.profile) || "convencional";
			frappe.db.get_value("Item", row.item_code, "item_name").then((r) => {
				const item_name = (r.message || {}).item_name || row.item_code;
				const editCtx = { mode: "edit", row, context: CFG._load_row_context(frm, row) };
				if (profile === "servicio_profesional")
					return CFG.capture_service(frm, row.item_code, item_name, editCtx);
				if (profile === "bolsa_horas")
					return CFG.capture_hours(frm, row.item_code, item_name, editCtx);
				if (profile === "convencional")
					return CFG.capture_products(
						frm,
						row.item_group,
						row.item_code,
						item_name,
						editCtx
					);
				// Handler externo / modalidad sin editor propio todavía: el contrato `editCtx` ya está listo
				// para que su app (p. ej. acti_customs) lo consuma. Entre tanto, no se edita (sin duplicar).
				frappe.msgprint(
					__(
						"La edición de esta modalidad ({0}) se habilitará junto con su configurador. El contrato de edición ya está disponible para integrarlo.",
						[profile]
					)
				);
			});
		});
};

// Localiza el Quotation Item existente por su `name` (identidad inequívoca del renglón).
CFG._find_item_row = function (frm, rowname) {
	return (frm.doc.items || []).find((r) => r.name === rowname) || null;
};

// Recupera —en memoria, sin endpoint— TODA la información capturada del renglón, agnóstica de modalidad:
// campos del propio Quotation Item + derivados (actividades comerciales e insumos externos de ESTE renglón).
// Clave de pertenencia: `source_row`/`source_item_row == row.name` (preferente) con respaldo por `item_code`
// para filas heredadas sin enlace. NO incluye PMO (is_internal_cost_task=1) ni sold_mirror (técnicos).
CFG._load_row_context = function (frm, row) {
	// Respaldo por `item_code`: si `source_row` quedó OBSOLETO (nombre de cliente del alta que Frappe rehasheó
	// al guardar y no corresponde a ningún renglón actual) o está vacío, se recupera por `item_code` del renglón.
	const itemNames = new Set((frm.doc.items || []).map((r) => r.name));
	const belongsScope = (s) =>
		!s.is_internal_cost_task &&
		!s.auto_generated &&
		(s.source_row === row.name ||
			((!s.source_row || !itemNames.has(s.source_row)) && s.item_code === row.item_code));
	const activities = (frm.doc.quotation_scope_items || [])
		.filter(belongsScope)
		.map((s) => ({ grade: s.grade, estimated_hours: s.estimated_hours, title: s.title }));
	const externals = (frm.doc.required_items || [])
		// Solo insumos externos REALES capturados por el comercial: external_input + NO auto_generated. Excluye
		// paquetes de coordinación interna (p. ej. COORD-PMO-CASCADA, generado por regla, auto_generated=1) y
		// sold_mirror. Discriminador existente; no confundir interno con externo.
		.filter(
			(r) =>
				r.source_item_row === row.name &&
				r.requirement_kind === "external_input" &&
				!r.auto_generated
		)
		.map((e) => ({
			item: e.item,
			qty: e.qty,
			uom: e.uom,
			supplier: e.supplier,
			description: e.description,
			source_item_row: row.name,
		}));
	return {
		rate: row.rate,
		qty: row.qty,
		term: row.proposal_commitment_months,
		supplier: row.proposal_supplier,
		manufacturer: row.proposal_manufacturer,
		part_no: row.proposal_manufacturer_part_no,
		activities,
		externals,
	};
};

// Reemplaza EXCLUSIVAMENTE las actividades comerciales de ESTE renglón (no toca PMO/internas ni actividades
// de otros renglones) y re-agrega el set editado estampando `source_row` para dejar la relación inequívoca.
CFG._reconcile_commercial_activities = function (frm, row, activities) {
	// Mismo criterio de pertenencia que la recuperación (incluye respaldo por item_code si source_row obsoleto).
	const itemNames = new Set((frm.doc.items || []).map((r) => r.name));
	const belongs = (s) =>
		!s.is_internal_cost_task &&
		!s.auto_generated &&
		(s.source_row === row.name ||
			((!s.source_row || !itemNames.has(s.source_row)) && s.item_code === row.item_code));
	frm.doc.quotation_scope_items = (frm.doc.quotation_scope_items || []).filter(
		(s) => !belongs(s)
	);
	frm.refresh_field("quotation_scope_items");
	CFG._add_activities(frm, row.item_code, activities, row.name);
};

// Reemplaza EXCLUSIVAMENTE los insumos externos de ESTE renglón (preserva sold_mirror, paquetes internos y
// los insumos de otros renglones).
CFG._reconcile_externals = function (frm, row, externals) {
	// Reemplaza SOLO los insumos externos REALES del comercial (external_input + NO auto_generated). PRESERVA
	// los paquetes de coordinación interna (COORD-PMO-CASCADA, auto_generated=1) y sold_mirror → no se borran
	// accidentalmente al guardar, y sus actividades/costos/vínculos PMO quedan intactos.
	frm.doc.required_items = (frm.doc.required_items || []).filter(
		(r) =>
			!(
				r.source_item_row === row.name &&
				r.requirement_kind === "external_input" &&
				!r.auto_generated
			)
	);
	frm.refresh_field("required_items");
	CFG._add_externals(
		frm,
		(externals || []).map((e) => Object.assign({}, e, { source_item_row: row.name }))
	);
};

// Homologa las acciones de TODOS los configuradores especializados con los botones NATIVOS del
// `frappe.ui.Dialog`: «Agregar» (incorpora y regresa a la cotización), «Agregar y seleccionar otro»
// (incorpora y regresa al asistente inicial) y «Regresar» (vuelve al asistente SIN incorporar).
// `addFn` devuelve Promise<boolean> (true si incorporó; false si validación/error — no cierra).
CFG._wireConfigActions = function (frm, d, addFn, opts) {
	// opts.reopen: a dónde volver tras «Agregar y seleccionar otro» (default: asistente comercial).
	// opts.onReturn: a dónde volver con «Regresar» sin incorporar (default: igual que reopen).
	opts = opts || {};
	const reopen = opts.reopen || (() => CFG.openWizard(frm));
	const onReturn = opts.onReturn || reopen;
	d.set_primary_action(__("Agregar"), async () => {
		if (await addFn()) d.hide();
	});
	d.set_secondary_action_label(__("Agregar y seleccionar otro"));
	d.set_secondary_action(async () => {
		if (await addFn()) {
			d.hide();
			reopen();
		}
	});
	d.add_custom_action(__("Regresar"), () => {
		d.hide();
		onReturn();
	});
};

// --- Asistente inicial (modal nativo + tarjetas de familia) -----------------------------------------
// Contenedor: frappe.ui.Dialog. Campos de captura/selección: controles NATIVOS (Link cliente, Data
// referencia, Link producto con la link-query corregida). Las TARJETAS son solo presentación visual de
// las familias comerciales (generadas desde `commercial_families`) y solo enlazan con la lógica existente
// (commercial_sales_item_query → resolve_profile → CFG.dispatch → configuradores especializados, que
// reutilizan CFG._claim_item_row). No duplica consultas, validaciones ni captura.
CFG.openWizard = function (frm) {
	// Prefill con los valores VIGENTES del documento (controles nativos). Tres bloques visuales.
	const curCustomer = frm.doc.quotation_to === "Customer" ? frm.doc.party_name || "" : "";
	const fields = [
		{ fieldtype: "Section Break", label: __("Datos comerciales") },
		{
			fieldtype: "Link",
			fieldname: "wiz_customer",
			label: __("Cliente"),
			options: "Customer",
			default: curCustomer,
		},
		{ fieldtype: "Column Break" },
		{
			fieldtype: "Data",
			fieldname: "wiz_group",
			label: __("Referencia HubSpot/CRM (opcional)"),
			default: frm.doc.proposal_group || "",
		},
		{ fieldtype: "Section Break", label: __("Condiciones comerciales") },
		{
			fieldtype: "Link",
			fieldname: "wiz_currency",
			label: __("Moneda de cotización"),
			options: "Currency",
			default: frm.doc.currency || "",
			description: __("Se precarga de la predeterminada del cliente; puedes cambiarla."),
		},
		{ fieldtype: "Section Break", label: __("Selección de productos y servicios") },
		{
			fieldtype: "Link",
			fieldname: "wiz_item",
			label: __("Buscar producto o servicio"),
			options: "Item",
			get_query: () => ({
				query: TPL + ".commercial_sales_item_query",
				filters: { company: frm.doc.company, item_group: CFG._wizFamily || "" },
			}),
		},
		{ fieldtype: "HTML", fieldname: "families" },
		{ fieldtype: "HTML", fieldname: "new_product_mock" },
	];

	CFG._wizFamily = ""; // familia activa para acotar el Link de producto
	const d = new frappe.ui.Dialog({
		title: __("Asistente de propuesta"),
		size: "large",
		fields,
		primary_action_label: __("Continuar"),
		primary_action: async () => {
			const item = d.get_value("wiz_item");
			if (!item) {
				frappe.show_alert({
					message: __("Elige una familia o busca un producto."),
					indicator: "orange",
				});
				return;
			}
			await CFG._wizApplyHeader(frm, d);
			CFG._wizDispatch(frm, d, item);
		},
		secondary_action_label: __("Omitir (captura nativa)"),
		secondary_action: () => d.hide(),
	});
	// Moneda: si el vendedor la cambia EXPRESAMENTE, se marca «touched» (su elección no se pisa). El cambio
	// programático al elegir cliente se suprime con `_wizSuppressCurrency` para no marcar touched falsamente.
	d.fields_dict.wiz_currency.df.onchange = () => {
		if (!d._wizSuppressCurrency) d._wizCurrencyTouched = true;
	};
	// Al elegir cliente en el asistente: actualizar la moneda MOSTRADA con la predeterminada nativa del
	// Customer (solo si el vendedor no la fijó expresamente). La sincronización autoritativa al documento
	// (lista + moneda nativas) ocurre en _wizApplyHeader al fijar party_name.
	d.fields_dict.wiz_customer.df.onchange = () => {
		const cust = d.get_value("wiz_customer");
		if (!cust || d._wizCurrencyTouched) return;
		frappe.db.get_value("Customer", cust, "default_currency").then((r) => {
			const dc = (r.message || {}).default_currency;
			if (dc && !d._wizCurrencyTouched) {
				d._wizSuppressCurrency = true;
				d.set_value("wiz_currency", dc);
				setTimeout(() => {
					d._wizSuppressCurrency = false;
				}, 0);
			}
		});
	};
	d.show();
	frappe
		.call({ method: TPL + ".commercial_families", args: { company: frm.doc.company } })
		.then((r) => CFG._renderFamilyCards(frm, d, (r && r.message) || []));
	CFG._renderNewProductMock(d);
};

// Mockup visual (Inc-02, ajuste 2): tarjeta DESHABILITADA «Crear nuevo producto», con la misma estética de
// la creación de insumos externos (ep-act-card). NO implementa creación de productos: es solo presentación,
// no reacciona al click y lleva la nota «Por confirmar con el cliente» (decisión pendiente con el cliente).
CFG._renderNewProductMock = function (d) {
	CFG._injectFamStyle();
	const $w = d.fields_dict.new_product_mock.$wrapper;
	const accent = "hsl(262,62%,52%)";
	const chip = "hsla(262,70%,55%,.16)";
	$w.html(
		`<div class="ep-act-grid" style="margin-top:12px">` +
			`<div class="ep-act-card" aria-disabled="true" title="${__(
				"Por confirmar con el cliente"
			)}" ` +
			`style="--fam-accent:${accent};--fam-chip:${chip};opacity:.55;cursor:not-allowed;pointer-events:none">` +
			`<div class="ep-act-ico">➕</div>` +
			`<div class="ep-act-txt"><span class="ep-act-name">${__(
				"Crear nuevo producto"
			)}</span>` +
			`<span class="ep-act-desc">${__("Por confirmar con el cliente")}</span></div></div>` +
			`</div>`
	);
};

// Sincroniza al documento, por los campos/handlers NATIVOS, el contexto comercial capturado en el
// asistente, ANTES de abrir cualquier configurador. Orden deliberado: cliente → moneda (solo si el
// vendedor la cambió) → referencia. El cliente va PRIMERO: su selección dispara la recuperación NATIVA
// (get_party_details) de lista de precios y moneda predeterminadas; la moneda del vendedor, si la cambió,
// se aplica DESPUÉS para que prevalezca. Encadenado (no paralelo) para respetar la cadena nativa.
CFG._wizApplyHeader = function (frm, d) {
	const seq = [];
	const cust = d.get_value("wiz_customer");
	const curCust = frm.doc.quotation_to === "Customer" ? frm.doc.party_name || "" : "";
	if (cust && cust !== curCust) {
		seq.push(() =>
			frm.set_value("quotation_to", "Customer").then(() => frm.set_value("party_name", cust))
		);
	}
	// Moneda: SOLO si el vendedor la cambió EXPRESAMENTE. Así, al fijar el cliente, el default nativo del
	// Customer (lista + moneda, vía get_party_details) no se pisa con un valor anterior del asistente; si el
	// vendedor eligió otra moneda, prevalece (se aplica DESPUÉS del cliente). La lista de precios NO se toca
	// desde el asistente: la recupera el mecanismo nativo al fijar el cliente.
	const cur = d.get_value("wiz_currency");
	if (d._wizCurrencyTouched && cur && cur !== frm.doc.currency)
		seq.push(() => frm.set_value("currency", cur));
	const grp = d.get_value("wiz_group");
	if (grp && grp !== frm.doc.proposal_group)
		seq.push(() => frm.set_value("proposal_group", grp));
	return seq.reduce((p, fn) => p.then(fn), Promise.resolve());
};

// Despacho: reutiliza resolve_profile + CFG.dispatch (configuradores especializados + _claim_item_row).
// El PERFIL DE CAPTURA se resuelve SIEMPRE por el GRUPO REAL del Item (resolve_capture_profile lo deriva de
// `item_code` cuando no se pasa item_group y sube por sus ancestros). NO se pasa la familia seleccionada: tras
// Inc-01 las familias son los grupos de PRIMER NIVEL (sin perfil), y pasarlas hacía que la resolución subiera
// desde el nivel equivocado y cayera a Convencional (regresión de servicio_profesional/bolsa_horas). Pasar
// vacío restaura el comportamiento original (igual que la búsqueda directa, que nunca se rompió).
CFG._wizDispatch = function (frm, d, item_code) {
	frappe
		.call({
			method: M + ".resolve_profile",
			args: { item_code, item_group: "", company: frm.doc.company },
		})
		.then((r) => {
			d.hide();
			CFG.dispatch(frm, item_code, "", (r && r.message) || {});
		});
};

// Al elegir familia: 1 producto elegible → despacha directo; varios → acota el Link nativo a esa familia.
CFG._wizPickFamily = async function (frm, d, family) {
	if (!family) return;
	// Inc-02: catálogo externo (p. ej. Cotizador Microsoft) → abre su propio cotizador en vez de listar SKU.
	// Reutiliza EXACTAMENTE el despacho `externo` existente (CFG.dispatch → client_handler registrado);
	// el asistente no conoce el catálogo, solo enruta al handler que declaró la app integradora.
	if (family.external && family.client_handler) {
		await CFG._wizApplyHeader(frm, d);
		d.hide();
		CFG.dispatch(frm, "", family.name, {
			profile: "externo",
			handler: {
				client_handler: family.client_handler,
				item_group: family.name,
				label: family.label,
			},
		});
		return;
	}
	try {
		const r = await frappe.call({
			method: TPL + ".commercial_sales_item_query",
			args: {
				txt: "",
				searchfield: "name",
				start: 0,
				page_len: 500,
				filters: { company: frm.doc.company, item_group: family.name },
			},
		});
		const items = (r && r.message) || [];
		if (items.length === 1) {
			await CFG._wizApplyHeader(frm, d);
			CFG._wizDispatch(frm, d, items[0][0]);
			return;
		}
		// Varios: acota el control NATIVO de producto a la familia y enfoca (sin pasos intermedios extra).
		CFG._wizFamily = family.name;
		d.fields_dict.wiz_item.set_value("");
		d.fields_dict.wiz_item.df.label = __("Producto de {0}", [family.label]);
		d.fields_dict.wiz_item.refresh();
		frappe.show_alert({
			message: __("{0}: elige el producto.", [family.label]),
			indicator: "blue",
		});
		if (d.fields_dict.wiz_item.$input) d.fields_dict.wiz_item.$input.focus();
	} catch (e) {
		// Conserva la excepción ORIGINAL para diagnóstico (consola) y la muestra al usuario sin ocultarla.
		console.error("[configurador] error al abrir familia:", e);
		const detail = (e && (e.message || e.toString())) || __("Error desconocido.");
		frappe.msgprint({
			title: __("No se pudo abrir la familia"),
			message: frappe.utils.escape_html(detail),
			indicator: "red",
		});
	}
};

// Estilo scoped de las tarjetas (inyectado UNA sola vez). HTML/CSS EXCLUSIVAMENTE presentación (autorizado):
// rejilla balanceada, jerarquía, hover y compatibilidad de tema vía variables de Frappe. Sin Vue ni libs.
CFG._injectFamStyle = function () {
	if (document.getElementById("ep-fam-style")) return;
	const css =
		".ep-fam-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(168px,1fr));gap:12px;margin-top:8px}" +
		".ep-fam-card{display:flex;flex-direction:column;gap:9px;padding:14px;border-radius:10px;" +
		"border:1px solid var(--border-color);border-top:3px solid var(--fam-accent,var(--border-color));" +
		"background:var(--card-bg,var(--fg-color));cursor:pointer;outline:none;" +
		"transition:transform .12s ease,box-shadow .12s ease,border-color .12s ease}" +
		".ep-fam-card:hover,.ep-fam-card:focus{transform:translateY(-3px);" +
		"box-shadow:var(--shadow-lg,0 8px 20px rgba(0,0,0,.14));border-color:var(--fam-accent,var(--primary))}" +
		".ep-fam-ico{width:42px;height:42px;border-radius:9px;display:flex;align-items:center;" +
		"justify-content:center;font-size:22px;line-height:1;background:var(--fam-chip,var(--control-bg))}" +
		".ep-fam-name{font-weight:600;color:var(--text-color);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}" +
		".ep-fam-count{font-size:var(--text-sm);color:var(--text-muted)}" +
		".ep-fam-card--sel{border-color:var(--fam-accent,var(--primary));" +
		"box-shadow:0 0 0 2px var(--fam-accent,var(--primary)) inset}" +
		// Variante HORIZONTAL compacta (acciones secundarias: alta de producto). Dos tarjetas repartidas a lo
		// ancho, icono a la izquierda y texto a la derecha; menos alto que las tarjetas de familia.
		".ep-act-grid{display:grid;grid-template-columns:1fr 1fr;gap:10px;margin:2px 0 2px}" +
		".ep-act-card{display:flex;align-items:center;gap:10px;padding:8px 11px;border-radius:9px;" +
		"border:1px solid var(--border-color);border-left:3px solid var(--fam-accent,var(--border-color));" +
		"background:var(--card-bg,var(--fg-color));cursor:pointer;outline:none;" +
		"transition:transform .1s ease,box-shadow .1s ease,border-color .1s ease}" +
		".ep-act-card:hover,.ep-act-card:focus{transform:translateY(-1px);" +
		"box-shadow:var(--shadow-sm,0 4px 10px rgba(0,0,0,.1));border-color:var(--fam-accent,var(--primary))}" +
		".ep-act-ico{flex:0 0 auto;width:30px;height:30px;border-radius:7px;display:flex;align-items:center;" +
		"justify-content:center;font-size:16px;line-height:1;background:var(--fam-chip,var(--control-bg))}" +
		".ep-act-txt{display:flex;flex-direction:column;min-width:0}" +
		".ep-act-name{font-weight:600;font-size:var(--text-sm);color:var(--text-color);line-height:1.15}" +
		".ep-act-desc{font-size:11px;color:var(--text-muted);line-height:1.2}";
	const el = document.createElement("style");
	el.id = "ep-fam-style";
	el.textContent = css;
	document.head.appendChild(el);
};

// Emoji pictórico por familia: heurística GENÉRICA por término comercial (NO nombres de familia
// hardcodeados ni estructura de ningún catálogo de cliente); fallback distinto por índice para no repetir ícono.
CFG._famEmoji = function (name, idx) {
	const n = (name || "").toLowerCase();
	const map = [
		[/cotizador/, "🧮"],
		[/hora|bolsa/, "⏱️"],
		[/licenc|software|suscrip/, "🔑"],
		[/consultor|asesor/, "🧠"],
		[/soporte|ayuda|mesa|desk/, "🎧"],
		[/equipo|c[oó]mputo|hardware|dispositivo/, "💻"],
		[/almacen|disco|servidor|server|storage/, "🗄️"],
		[/azure|cloud|infra|nube/, "☁️"],
		[/correo|email|mensaj|sendgrid/, "✉️"],
		[/comisi/, "💰"],
		[/capacit|entrena|curso|formaci/, "🎓"],
		[/staffing|personal|recluta/, "👥"],
		[/administr|gesti[oó]n/, "🗂️"],
		[/managed|operaci/, "🛠️"],
	];
	for (const [re, emo] of map) if (re.test(n)) return emo;
	const fb = ["🏷️", "📦", "🧩", "📁", "🧾", "⭐", "🔷", "📊"];
	return fb[idx % fb.length];
};

// Tarjetas de familia (presentación). Generación DINÁMICA desde `commercial_families`. La selección,
// validación y captura siguen en los controles/lógica nativos: cada tarjeta solo invoca CFG._wizPickFamily.
CFG._renderFamilyCards = function (frm, d, families) {
	CFG._injectFamStyle();
	const $w = d.fields_dict.families.$wrapper;
	if (!families.length) {
		$w.html(
			`<div class="text-muted small">${__(
				"No hay familias comerciales con productos elegibles."
			)}</div>`
		);
		return;
	}
	const hues = [211, 145, 32, 275, 190, 340, 48, 262];
	const cards = families
		.map((f, i) => {
			const h = hues[i % hues.length];
			const accent = `hsl(${h},62%,52%)`;
			const chip = `hsla(${h},70%,55%,.16)`;
			const label = frappe.utils.escape_html(f.label);
			return (
				`<div class="ep-fam-card" data-idx="${i}" role="button" tabindex="0" title="${label}" ` +
				`style="--fam-accent:${accent};--fam-chip:${chip}">` +
				`<div class="ep-fam-ico">${CFG._famEmoji(f.name, i)}</div>` +
				`<div class="ep-fam-name">${label}</div>` +
				`<div class="ep-fam-count">${f.count} ${__("producto(s)")}</div>` +
				`</div>`
			);
		})
		.join("");
	$w.html(`<div class="ep-fam-grid">${cards}</div>`);
	// Delegación sobre la RAÍZ del diálogo (`d.$wrapper`), estable aunque Frappe re-renderice el wrapper
	// del campo HTML (causa real del click que no respondía). Marca visualmente la familia seleccionada.
	const handle = (el) => {
		d.$wrapper.find(".ep-fam-card").removeClass("ep-fam-card--sel");
		$(el).addClass("ep-fam-card--sel");
		CFG._wizPickFamily(frm, d, families[$(el).data("idx")]);
	};
	d.$wrapper.off("click.epfam keydown.epfam");
	d.$wrapper.on("click.epfam", ".ep-fam-card", function () {
		handle(this);
	});
	d.$wrapper.on("keydown.epfam", ".ep-fam-card", function (e) {
		if (e.key === "Enter" || e.key === " ") {
			e.preventDefault();
			handle(this);
		}
	});
};

// --- Selector gráfico de Item Group (navegación de la jerarquía NATIVA) -----------------------------
// Reutiliza tarjetas/estilos del selector de familias. Navega hijos por nivel (breadcrumb + regresar),
// muestra «Recomendados» (Tag nativa) en la raíz y permite seleccionar SOLO grupos finales (is_group=0).
// `onPick(itemGroupName)` recibe el grupo final elegido. Sin librerías nuevas; respeta permisos (server).
CFG.pickItemGroup = function (frm, onPick) {
	CFG._injectFamStyle();
	const esc = frappe.utils.escape_html;
	const CFGQ = "erpnext_proposals.erpnext_proposals.utils.configurator";
	const d = new frappe.ui.Dialog({
		title: __("Clasificar producto: elegir grupo"),
		size: "large",
		fields: [
			{ fieldtype: "HTML", fieldname: "crumbs" },
			{ fieldtype: "HTML", fieldname: "groups" },
		],
	});
	const path = []; // nombres navegados; path[0] = raíz
	const hues = [211, 145, 32, 275, 190, 340, 48, 262];
	const card = (name, hint, isGroup, count, kind, i) => {
		const h = hues[i % hues.length];
		const sub = hint ? esc(hint) : isGroup ? __("Familia") : `${count} ${__("ítem(s)")}`;
		return (
			`<div class="ep-fam-card" data-name="${esc(name)}" data-group="${isGroup ? 1 : 0}" ` +
			`role="button" tabindex="0" title="${esc(name)}" ` +
			`style="--fam-accent:hsl(${h},62%,52%);--fam-chip:hsla(${h},70%,55%,.16)">` +
			`<div class="ep-fam-ico">${kind === "rec" ? "⭐" : CFG._famEmoji(name, i)}</div>` +
			`<div class="ep-fam-name">${esc(name)}</div>` +
			`<div class="ep-fam-count">${esc(sub)}</div></div>`
		);
	};
	const renderCrumbs = () => {
		const crumbs = path
			.map(
				(n, i) =>
					`<a href="#" data-lvl="${i}" style="color:#1e3a5f;text-decoration:none;">${esc(
						n
					)}</a>`
			)
			.join(' <span style="color:#8592a3;">›</span> ');
		const back =
			path.length > 1
				? ` &nbsp; <a href="#" data-back="1" style="color:#1e3a5f;">↩ ${__(
						"Regresar"
				  )}</a>`
				: "";
		d.fields_dict.crumbs.$wrapper.html(
			`<div style="font-size:12px;margin:2px 0 6px;">${crumbs}${back}</div>`
		);
	};
	const load = (parent) => {
		frappe
			.call({
				method: CFGQ + ".item_group_children",
				args: { parent: parent || undefined, company: frm.doc.company },
			})
			.then((r) => {
				const data = (r && r.message) || {
					children: [],
					root: "All Item Groups",
					is_root: true,
				};
				if (!path.length) path.push(data.root);
				renderCrumbs();
				const render = (rec) => {
					let i = 0;
					let html = "";
					if (data.is_root && rec && rec.length) {
						const recs = rec
							.map((g) => card(g.name, g.hint, false, 0, "rec", i++))
							.join("");
						html +=
							`<div style="font-weight:600;color:#1e3a5f;margin:4px 0;">⭐ ${__(
								"Recomendados"
							)}</div>` +
							`<div class="ep-fam-grid">${recs}</div>` +
							`<div style="font-weight:600;color:#1e3a5f;margin:14px 0 4px;">${__(
								"Todas las familias"
							)}</div>`;
					}
					const cards = (data.children || [])
						.map((c) => card(c.name, c.hint, c.is_group, c.count, "child", i++))
						.join("");
					html += `<div class="ep-fam-grid">${
						cards || `<div class="text-muted small">${__("Sin subgrupos.")}</div>`
					}</div>`;
					d.fields_dict.groups.$wrapper.html(html);
				};
				if (data.is_root) {
					frappe
						.call({
							method: CFGQ + ".recommended_item_groups",
							args: { company: frm.doc.company },
						})
						.then((rr) => render((rr && rr.message) || []));
				} else {
					render([]);
				}
			});
	};
	const handle = (el) => {
		const name = $(el).data("name");
		if (String($(el).data("group")) === "1") {
			path.push(name);
			load(name);
		} else {
			d.hide();
			onPick(name);
		}
	};
	d.$wrapper.off("click.epig keydown.epig");
	d.$wrapper.on("click.epig", ".ep-fam-card", function () {
		handle(this);
	});
	d.$wrapper.on("keydown.epig", ".ep-fam-card", function (e) {
		if (e.key === "Enter" || e.key === " ") {
			e.preventDefault();
			handle(this);
		}
	});
	d.$wrapper.on("click.epig", "[data-lvl]", function (e) {
		e.preventDefault();
		path.splice(cint($(this).data("lvl")) + 1);
		load(path[path.length - 1]);
	});
	d.$wrapper.on("click.epig", "[data-back]", function (e) {
		e.preventDefault();
		if (path.length > 1) {
			path.pop();
			load(path[path.length - 1]);
		}
	});
	load();
	d.show();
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
// Wrapper de compatibilidad: producto convencional = base de precio UNITARIA. El configurador es ÚNICO
// (`capture_service`, abajo); este nombre se conserva para el dispatch y la edición existentes. El producto
// puede llevar actividades/insumos opcionales (secciones colapsadas → interfaz simple si no se necesitan).
CFG.capture_products = function (frm, item_group, item_code, item_name, editCtx) {
	return CFG.capture_service(frm, item_code, item_name, editCtx, { basis: "unit" });
};

// Reconciliador genérico «único-o-manual» para un campo de cabecera (centro de costos / plantilla) a partir
// de TODOS los artículos actuales del documento. Criterio uniforme (ADR-0038):
//   - todos los artículos convergen en un ÚNICO valor → se sugiere automáticamente;
//   - valores distintos o indeterminado → se deja vacío para selección MANUAL;
//   - selección MANUAL del vendedor → se respeta (no se sobrescribe);
//   - una sugerencia AUTOMÁTICA que dejó de ser válida al cambiar los artículos → se RETIRA.
// Distingue auto vs manual con una marca TRANSITORIA en el form (`frm[autoKey]`, no persistente, sin campo
// nuevo): guarda el último valor que fijó la automatización; si el campo difiere de esa marca, es manual.
// Reutiliza el resolutor existente (no añade reglas ni tablas) y recomputa sobre el conjunto COMPLETO de
// artículos, por lo que es independiente del orden de incorporación. La red de seguridad del servidor
// (`before_validate`) mantiene el mismo fill-if-empty para el centro de costos.
// Devuelve SIEMPRE una Promesa que se resuelve cuando la reconciliación —incluido el `set_value`— terminó,
// para que los llamadores que incorporan artículos puedan ESPERARLA antes de guardar (evita la carrera en la
// que el `set_value` tardío se pierde al guardar/recargar). No cambia la lógica único-o-manual ni la
// precedencia; solo hace esperable el efecto.
CFG._reconcile_header_field = function (frm, field, autoKey, resolver) {
	if (frm.doc.docstatus !== 0) return Promise.resolve();
	const current = frm.doc[field];
	const isManual = current && frm[autoKey] !== current; // valor presente que la automatización no fijó
	if (isManual) return Promise.resolve(); // respeta selección manual
	const item_codes = (frm.doc.items || []).map((r) => r.item_code).filter(Boolean);
	const revoke = () => {
		const shouldClear = frm[autoKey] && frm.doc[field] === frm[autoKey];
		frm[autoKey] = null;
		return shouldClear ? frm.set_value(field, "") : Promise.resolve();
	};
	if (!item_codes.length) return revoke(); // sin artículos: retira una sugerencia automática previa
	return resolver(item_codes).then((value) => {
		// re-evaluar manual por si el usuario editó durante el await
		if (frm.doc[field] && frm[autoKey] !== frm.doc[field]) return;
		if (value) {
			frm[autoKey] = value;
			return frm.doc[field] !== value ? frm.set_value(field, value) : undefined;
		}
		return revoke(); // ya no hay valor único inequívoco → retirar sugerencia automática
	});
};

// Centro de costos (ADR-0038 punto 3): resolutor nativo Item/Item Group/Brand `selling_cost_center`, único o manual.
CFG._autofill_cost_center = function (frm) {
	if (!frm.doc.company) return;
	CFG._reconcile_header_field(frm, "proposal_cost_center", "__ep_cc_auto", (item_codes) =>
		frappe
			.call({
				method: "erpnext_proposals.erpnext_proposals.utils.cost_center.resolve_cost_center_for_items",
				args: { company: frm.doc.company, item_codes: JSON.stringify(item_codes) },
			})
			.then((r) => (r && r.message) || "")
	);
};

// Plantilla (ADR-0038 / Inc-05): MISMO criterio único-o-manual, vía `suggest_template_for_items` (reutiliza
// `templates_for_item` con precedencia Item→Item Group→ancestro y toma la plantilla común a todos). El 2º
// argumento (item_code) se conserva por compatibilidad con los llamadores (p. ej. el evento nativo del
// renglón y el Cotizador Microsoft) pero ya no se usa: el reconciliador opera sobre todos los artículos.
CFG._suggest_template = function (frm, _item_code) {
	return CFG._reconcile_header_field(frm, "proposal_template", "__ep_tpl_auto", (item_codes) =>
		frappe
			.call({
				method: TPL + ".suggest_template_for_items",
				args: { item_codes: JSON.stringify(item_codes) },
			})
			.then((r) => (r && r.message) || "")
	);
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
			// Aviso GENÉRICO: no se enumeran nombres de categorías para no exponer en la UI grades
			// provisionales/de prueba o de configuración interna. El bloqueo real por costo faltante ocurre
			// en la formalización con el detalle por categoría.
			const bad = (opts || []).filter((o) => !o.usable);
			if (bad.length) {
				f.set_description(
					__(
						"Algunas categorías no tienen costo configurado y bloquearán la formalización."
					)
				);
			}
		});
};
// Envoltura visual común para los listados «a incorporar» de los configuradores: borde + encabezado con
// color suave nativo. Solo presentación; no altera los datos capturados.
CFG._capPanel = function (headerText, innerHtml) {
	return (
		`<div style="border:1px solid #c9d3df;border-radius:6px;overflow:hidden;margin-top:4px;">` +
		`<div style="background:#1e3a5f;color:#fff;padding:5px 10px;font-size:11px;font-weight:600;letter-spacing:.03em;">` +
		`✓ ${frappe.utils.escape_html(headerText)}</div>` +
		`${innerHtml}</div>`
	);
};
CFG._render_activity_list = function (d, field, list, onAfterChange) {
	const $w = d.fields_dict[field].$wrapper;
	if (!list.length) {
		$w.html(
			`<div class="text-muted small" style="padding:6px 2px;">${__(
				"Sin actividades aún."
			)}</div>`
		);
		if (onAfterChange) onAfterChange();
		return;
	}
	const totalH = list.reduce((s, a) => s + flt(a.estimated_hours), 0);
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
	// Panel diferenciado (recursos nativos + colores suaves): deja claro que estas filas se incorporarán.
	$w.html(
		CFG._capPanel(
			`${__("Se incorporarán a la propuesta")} · ${list.length} · ${totalH} h`,
			`<table class="table table-sm" style="margin:0;background:#f8fafd;">` +
				`<thead><tr style="background:#eef3f9;"><th>#</th><th>${__(
					"Actividad"
				)}</th><th>${__("Categoría")}</th><th class="text-right">${__(
					"Horas"
				)}</th><th></th></tr></thead><tbody>${rows}</tbody></table>`
		)
	);
	$w.find("[data-rm]").on("click", function () {
		list.splice(cint($(this).attr("data-rm")), 1);
		CFG._render_activity_list(d, field, list, onAfterChange);
	});
	if (onAfterChange) onAfterChange();
};

// Inc-09 — Panel dinámico de horas (SOLO presentación): horas totales, duración, promedio h/mes y costo
// total estimado. No persiste, no cambia la semántica de captura ni el motor económico; el costo lo
// devuelve AGREGADO el endpoint read-only estimate_service_cost (no expone tarifas por categoría).
CFG._render_service_summary = function (frm, d, activities) {
	const fd = d.fields_dict.hours_summary;
	if (!fd) return;
	const $w = fd.$wrapper;
	const totalH = (activities || []).reduce((s, a) => s + flt(a.estimated_hours), 0);
	// Duración EFECTIVA (solo presentación): la INDIVIDUAL del componente si está definida; si no, el plazo
	// GENERAL de la propuesta (`proposal_contract_term_months`) — la misma que usa el motor económico. Si no
	// hay ninguna, queda PENDIENTE. No modifica datos ni el motor.
	const individual = cint(d.get_value("contract_term_months"));
	const general = cint(frm.doc.proposal_contract_term_months);
	const months = individual > 0 ? individual : general;
	const inherited = !(individual > 0) && general > 0;
	const avg = months > 0 ? totalH / months : 0;
	const f2 = (n) => frappe.format(n, { fieldtype: "Float", precision: 2 });
	const PENDIENTE = `<span class="text-muted">${__("pendiente de definir")}</span>`;
	const cur = frm.doc.currency || "";
	const panel = (costTxt, note) =>
		CFG._capPanel(
			__("Resumen de horas"),
			`<table class="table table-sm" style="margin:0;background:#f8fafd;">` +
				`<tr><td>${__("Horas totales")}</td><td class="text-right"><b>${f2(
					totalH
				)} h</b></td></tr>` +
				`<tr><td>${__("Duración (meses)")}</td><td class="text-right">${
					months > 0
						? months +
						  ` <small class="text-muted">(${
								inherited ? __("heredada de la propuesta") : __("individual")
						  })</small>`
						: PENDIENTE
				}</td></tr>` +
				`<tr><td>${__("Promedio horas/mes")}</td><td class="text-right">${
					months > 0 ? f2(avg) + " h" : PENDIENTE
				}</td></tr>` +
				`<tr><td>${__(
					"Costo total estimado"
				)}</td><td class="text-right">${costTxt}</td></tr>` +
				`</table>` +
				(note
					? `<div class="text-muted small" style="padding:4px 2px;">${note}</div>`
					: "")
		);
	const hasGrades = (activities || []).some((a) => a.grade && flt(a.estimated_hours) > 0);
	if (!hasGrades || !frm.doc.company) {
		$w.html(panel("—", ""));
		return;
	}
	$w.html(panel(`<span class="text-muted">${__("calculando…")}</span>`, ""));
	frappe.call({
		method: "erpnext_proposals.erpnext_proposals.utils.configurator.estimate_service_cost",
		args: {
			company: frm.doc.company,
			activities: JSON.stringify(activities),
			// Convertir el costo (moneda base) a la moneda de la cotización con el conversion_rate del documento.
			conversion_rate: flt(frm.doc.conversion_rate) || 1,
		},
		callback: (r) => {
			const m = r.message || {};
			const cost = flt(m.total_cost);
			const costTxt = cost
				? (cur ? frappe.format(cost, { fieldtype: "Currency", options: cur }) : f2(cost)) +
				  (m.complete === false ? " *" : "")
				: "—";
			$w.html(
				panel(
					costTxt,
					m.complete === false
						? "* " + __("Alguna categoría no tiene costo representativo configurado.")
						: ""
				)
			);
		},
	});
};

// --- Escritura NATIVA en las tablas del documento en memoria (frm.add_child) ------------------------
// Espejo de utils/capture.py para servicio/bolsa, SIN congelamiento cambiario ni vinculación source_item_row
// (enriquecimiento posterior desde la cotización). El costo/tarifa laboral se materializan en `validate`.
CFG._add_activities = function (frm, item_code, activities, source_row) {
	// Actividades de alcance (Quotation Scope Items): perfil profesional + horas estimadas (captura particular).
	// El comportamiento económico (recurrencia/vigencia) NO se captura aquí: lo resuelve el motor económico
	// existente al materializar en `validate` (sin que el vendedor lo decida manualmente).
	// `source_row` (opcional): enlaza la actividad a su línea vendida (`Quotation Item.name`); se estampa en
	// la EDICIÓN para dejar la pertenencia inequívoca. En el ALTA se omite (comportamiento idéntico al previo).
	(activities || []).forEach((a) => {
		frm.add_child("quotation_scope_items", {
			item_code,
			title: a.title || item_code,
			grade: a.grade,
			estimated_hours: a.estimated_hours,
			include_in_proposal: 1,
			auto_generated: 0,
			source_row: source_row || undefined,
		});
	});
	frm.refresh_field("quotation_scope_items");
};
CFG._add_externals = function (frm, externals) {
	// Costos externos estimados (Proposal Required Items): equipos, capacitación, servicios externos u otros
	// insumos. `uom` se resuelve por fetch_from nativo (item.stock_uom) si no se captura. Admite descripción,
	// proveedor y asociación opcional al componente vendido (`source_item_row`). `requirement_kind` se fija
	// EXPLÍCITO a `external_input` para preservar la distinción con `sold_mirror` (el motor solo excluye el
	// espejo); no toca el motor económico ni crea campos nuevos.
	(externals || []).forEach((e) => {
		frm.add_child("required_items", {
			item: e.item,
			qty: e.qty || 1,
			uom: e.uom || undefined,
			supplier: e.supplier || undefined,
			description: e.description || undefined,
			source_item_row: e.source_item_row || undefined,
			requirement_kind: "external_input",
		});
	});
	frm.refresh_field("required_items");
};

// ADR-0041: la DURACIÓN INDIVIDUAL del componente se precarga desde el término PROPIO del Item (SKU
// recurrente, `proposal_commitment_months` con `proposal_economic_behavior=recurring`). Los productos de
// ENTREGA ÚNICA quedan VACÍOS (no adquieren duración artificial). NO hereda del plazo general (ahora
// derivado/read-only): heredarlo induciría una duración inexistente y una dependencia circular con el plazo
// general (que se calcula justamente como el máximo de estas duraciones).
CFG._apply_term_default = function (frm, d, item_code) {
	if (!item_code) return;
	frappe.db
		.get_value("Item", item_code, ["proposal_economic_behavior", "proposal_commitment_months"])
		.then((r) => {
			const m = r.message || {};
			if (
				(m.proposal_economic_behavior || "") === "recurring" &&
				cint(m.proposal_commitment_months) > 0
			) {
				d.set_value("contract_term_months", cint(m.proposal_commitment_months));
			}
		});
};
CFG._write_contract_term = function (frm, d, row) {
	// Inc-13: la duración capturada es la DURACIÓN INDIVIDUAL del componente, NO el plazo general del proyecto.
	// Se escribe en el campo POR LÍNEA `proposal_commitment_months` del renglón recién incorporado y se marca la
	// línea como condición comercial: one_time DISTRIBUIDO sobre su propio compromiso (`proposal_distribute_over_term`)
	// y estado `exception` para que la materialización económica la PRESERVE (no re-derive al término del SKU/doc).
	// Con eso el motor distribuye INGRESO y COSTO EXTERNO de este componente sobre SU duración (ruta `is_distributed`,
	// span = compromiso de la línea) sin alterar a las demás líneas. El plazo GENERAL del documento NO se
	// sobrescribe al incorporar servicios: lo fija el encabezado del proyecto / el seed del servidor.
	if (!row) return;
	const term = cint(d.get_value("contract_term_months"));
	if (term > 0) {
		// Captura de duración individual: escribe la FIRMA del override del configurador.
		const eco = {
			proposal_commitment_months: term,
			proposal_distribute_over_term: 1,
			proposal_economic_behavior: "one_time",
			proposal_billing_interval: "",
			proposal_billing_interval_count: 0,
			proposal_economic_state: "exception",
		};
		Object.keys(eco).forEach((k) => frappe.model.set_value(row.doctype, row.name, k, eco[k]));
		return;
	}
	// Inc-14: capturar 0 o dejar vacío ELIMINA la duración individual y la línea vuelve a HEREDAR el plazo
	// general de la propuesta (`proposal_contract_term_months`), que el motor re-deriva cuando la línea no
	// declara compromiso ni comportamiento propio. Precaución: solo se retiran los overrides que introdujo
	// ESTE configurador — su firma exacta (one_time DISTRIBUIDO marcado como `exception`). Si la línea tiene
	// otra configuración económica legítima (recurrencia/facturación/compromiso propios), NO se toca nada.
	const is_cfg_override =
		(row.proposal_economic_state || "") === "exception" &&
		cint(row.proposal_distribute_over_term) === 1 &&
		(row.proposal_economic_behavior || "") === "one_time";
	if (!is_cfg_override) return;
	const revert = {
		proposal_commitment_months: 0,
		proposal_distribute_over_term: 0,
		proposal_economic_behavior: "",
		proposal_billing_interval: "",
		proposal_billing_interval_count: 0,
		proposal_economic_state: "",
	};
	Object.keys(revert).forEach((k) =>
		frappe.model.set_value(row.doctype, row.name, k, revert[k])
	);
};

// --- Configurador de SERVICIO PROFESIONAL -----------------------------------------------------------
// Configurador COMERCIAL ÚNICO y adaptable (ADR-0038): un solo diálogo para producto, servicio profesional
// y bolsa de horas, con secciones OPCIONALES (revelación progresiva). `opts.basis` ∈ {unit,total,hour} es el
// PRESET inicial de base de precio (editable). Reutiliza íntegramente los componentes existentes (actividades,
// insumos externos, resúmenes, reconcile de edición). No crea tablas/campos/endpoints. Q1/Q4: las actividades
// son COSTO atribuido a la línea vendida (is_internal_cost_task=0), no ingreso. Q5: distingue precio
// unitario/total/por-hora; la validación Σhoras aplica SOLO al modo «por hora» (bolsa).
CFG.capture_service = function (frm, item_code, item_name, editCtx, opts) {
	opts = opts || {};
	const activities = [];
	const externals = [];
	const currency = frm.doc.currency || "";
	// Encabezado de sección prominente (componente nativo HTML field): mayor tamaño/peso + separador.
	const HEADER = (t) =>
		`<div style="font-size:15px;font-weight:600;color:#1f272e;border-bottom:2px solid #d1d8dd;` +
		`padding-bottom:6px;margin:12px 0 2px;">${frappe.utils.escape_html(t)}</div>`;
	const d = new frappe.ui.Dialog({
		title: editCtx
			? __("Configurar producto o servicio: {0}", [item_name || item_code])
			: __("Agregar producto o servicio: {0}", [item_name || item_code]),
		size: "large",
		fields: [
			{ fieldtype: "Section Break" },
			{
				fieldtype: "HTML",
				fieldname: "h_commercial",
				options: HEADER(__("Información comercial")),
			},
			// Modelo NATIVO ERPNext: importe = cantidad × precio unitario (sin selector de base de precio).
			{ fieldtype: "Float", fieldname: "qty", label: __("Cantidad"), default: 1 },
			{
				fieldtype: "Data",
				fieldname: "uom_display",
				label: __("Unidad de medida"),
				read_only: 1,
			},
			{ fieldtype: "Column Break" },
			{
				fieldtype: "Currency",
				fieldname: "price",
				label: currency ? __("Precio unitario ({0})", [currency]) : __("Precio unitario"),
				description: __("Opcional; si se omite, toma el de la lista de precios."),
			},
			{
				fieldtype: "Currency",
				fieldname: "total_amount",
				label: currency ? __("Importe total ({0})", [currency]) : __("Importe total"),
				read_only: 1,
				description: __("Calculado: cantidad × precio unitario."),
			},
			{ fieldtype: "Section Break" },
			{
				fieldtype: "Int",
				fieldname: "contract_term_months",
				label: __("Duración de este componente (meses)"),
				description: __(
					"Duración INDIVIDUAL de este componente: define SU calendario económico (ingresos y costos se distribuyen durante estos meses). Si se deja vacío, usa el plazo general del proyecto. Independiente de la periodicidad de facturación."
				),
			},
			{ fieldtype: "HTML", fieldname: "tax_note" },
			{ fieldtype: "Section Break" },
			{
				fieldtype: "HTML",
				fieldname: "h_activities",
				options: HEADER(__("Actividades y esfuerzo laboral (opcional)")),
			},
			...CFG._activity_fields(frm),
			// Section Break → el botón y el LISTADO de actividades ocupan el ancho completo (ambas columnas).
			{ fieldtype: "Section Break" },
			{
				fieldtype: "Button",
				fieldname: "add_activity",
				label: __("Agregar actividad / perfil"),
			},
			{ fieldtype: "HTML", fieldname: "activity_list" },
			{ fieldtype: "HTML", fieldname: "hours_summary" },
			{ fieldtype: "Section Break" },
			{
				fieldtype: "HTML",
				fieldname: "h_externals",
				options: HEADER(__("Insumos externos (opcional)")),
			},
			// Reutiliza el configurador ÚNICO de insumos externos (modo collect): no duplica la captura.
			{
				fieldtype: "Button",
				fieldname: "add_external",
				label: __("Agregar insumos externos"),
			},
			{ fieldtype: "HTML", fieldname: "external_list" },
		],
	});
	const addFn = async () => {
		// Modelo NATIVO: importe = cantidad × precio unitario. El configurador de ALTA captura todo
		// (actividades + insumos); la EDICIÓN opera sobre el renglón guardado (name definitivo).
		const act = CFG._collect_activity(d);
		const basis = opts.basis || "total";
		const qty = flt(d.get_value("qty")) || 1;
		const rate = flt(d.get_value("price"));
		if (basis === "hour") {
			if (!(qty > 0) || !(rate > 0)) {
				frappe.msgprint(__("Capture horas vendidas y tarifa por hora."));
				return false;
			}
			// Bolsa de horas: Σ horas de perfiles == horas vendidas (incluye el perfil pendiente).
			const assigned =
				activities.reduce((s, p) => s + flt(p.estimated_hours), 0) +
				(act ? flt(act.estimated_hours) : 0);
			if (Math.abs(assigned - qty) > 0.001) {
				const diff = assigned - qty;
				frappe.msgprint({
					title: __("Las horas de perfiles deben igualar las vendidas"),
					message: __("Horas vendidas: {0} · Asignadas a perfiles: {1}. {2}", [
						qty,
						assigned,
						diff > 0
							? __("Excedente: {0} horas.", [diff])
							: __("Faltante: {0} horas.", [-diff]),
					]),
					indicator: "red",
				});
				return false;
			}
		}
		if (act) activities.push(act);
		try {
			if (editCtx) {
				// EDICIÓN (renglón GUARDADO, name definitivo): reemplaza SOLO las actividades comerciales e
				// insumos de ESTE renglón (preserva PMO/sold_mirror/paquetes internos/frozen). Enlaces con
				// `editCtx.row.name` (definitivo) → sobreviven al guardado.
				const row = editCtx.row;
				await frappe.model.set_value(row.doctype, row.name, "qty", qty);
				if (rate) await frappe.model.set_value(row.doctype, row.name, "rate", rate);
				CFG._write_contract_term(frm, d, row);
				CFG._reconcile_commercial_activities(frm, row, activities);
				CFG._reconcile_externals(frm, row, externals);
			} else {
				// ALTA: incorpora el renglón comercial + actividades + insumos. El evento nativo `item_code`
				// puebla nombre/UdM/factor/precio de lista; el precio capturado (opcional) prevalece.
				const row = CFG._claim_item_row(frm, { item_code, qty });
				await frm.script_manager.trigger("item_code", row.doctype, row.name);
				if (rate) await frappe.model.set_value(row.doctype, row.name, "rate", rate);
				frm.refresh_field("items");
				CFG._write_contract_term(frm, d, row); // Inc-13: duración individual por línea
				CFG._add_activities(frm, item_code, activities, row.name);
				CFG._add_externals(
					frm,
					(externals || []).map((e) =>
						Object.assign({}, e, { source_item_row: row.name })
					)
				);
			}
			frm.refresh_field("items");
			CFG._autofill_cost_center(frm);
			await CFG._suggest_template(frm);
		} catch (e) {
			frappe.msgprint({
				title: editCtx
					? __("No se pudo actualizar el producto o servicio")
					: __("No se pudo agregar el producto o servicio"),
				message: (e && e.message) || __("Revise los datos e intente de nuevo."),
				indicator: "red",
			});
			return false;
		}
		frappe.show_alert({
			message: editCtx
				? __("Producto o servicio actualizado.")
				: __("Producto o servicio agregado a la propuesta."),
			indicator: "green",
		});
		return true;
	};
	if (editCtx) {
		d.set_primary_action(__("Guardar cambios"), async () => {
			if (await addFn()) d.hide();
		});
	} else {
		CFG._wireConfigActions(frm, d, addFn);
	}
	// Captura de actividades e insumos: disponible en ALTA y en EDICIÓN (configurador completo en ambos).
	d.fields_dict.add_activity.$input.on("click", () => {
		const act = CFG._collect_activity(d);
		if (!act) {
			frappe.msgprint(__("Capture el perfil y/o las horas de la actividad."));
			return;
		}
		activities.push(act);
		CFG._render_activity_list(d, "activity_list", activities, () =>
			CFG._render_service_summary(frm, d, activities)
		);
		CFG._clear_activity(d);
	});
	// El botón abre el configurador ÚNICO de insumos externos en modo COLLECT.
	d.fields_dict.add_external.$input.on("click", () => {
		CFG.captureExternals(frm, {
			collect: externals,
			onChange: () => CFG._render_external_list(d, externals),
		});
	});
	// EDICIÓN: precarga la información existente del renglón (precio, cantidad, duración, actividades, insumos).
	if (editCtx) {
		const c = editCtx.context || {};
		if (c.rate) d.set_value("price", c.rate);
		if (c.qty) d.set_value("qty", c.qty);
		(c.activities || []).forEach((a) => activities.push(a));
		(c.externals || []).forEach((e) => externals.push(e));
		// La duración INDIVIDUAL guardada define el resumen (duración/promedio). `set_value` puede resolver de
		// forma asíncrona antes de que el diálogo esté renderizado; si el resumen se dibuja antes, leería 0 y
		// mostraría «pendiente». Re-renderizamos al CONFIRMARSE el valor, con las actividades ya cargadas.
		if (c.term) {
			Promise.resolve(d.set_value("contract_term_months", c.term)).then(() =>
				CFG._render_service_summary(frm, d, activities)
			);
		}
	}
	CFG._render_activity_list(d, "activity_list", activities, () =>
		CFG._render_service_summary(frm, d, activities)
	);
	CFG._render_external_list(d, externals);
	// Recupera el costo de referencia (unitario/total/moneda) de los insumos reabiertos (que llegan sin
	// `cost`), por el mecanismo de costos existente. No habilita captura manual.
	CFG._hydrateExternalCosts(frm, d, externals);
	d.show();
	if (!editCtx) CFG._apply_term_default(frm, d, item_code); // en edición el plazo ya viene del renglón
	CFG._wire_grade_status(frm, d);
	// Unidad de medida del artículo: en edición, la del renglón; en alta, la stock_uom del maestro.
	if (editCtx && editCtx.row) {
		d.set_value("uom_display", editCtx.row.uom || "");
	} else {
		frappe.db
			.get_value("Item", item_code, "stock_uom")
			.then((r) => d.set_value("uom_display", (r.message || {}).stock_uom || ""));
	}
	// Importe total calculado (NO editable): cantidad × precio unitario; se actualiza al cambiar cualquiera.
	const recomputeTotal = () =>
		d.set_value("total_amount", flt(d.get_value("qty")) * flt(d.get_value("price")));
	d.fields_dict.qty.df.onchange = recomputeTotal;
	d.fields_dict.price.df.onchange = recomputeTotal;
	recomputeTotal();
	// Indicador de IVA según la configuración fiscal REAL de la cotización (sin hardcodear el tratamiento).
	CFG._renderTaxNote(frm, d);
	// Inc-09: recalcular el panel de horas al cambiar el plazo + render inicial.
	d.fields_dict.contract_term_months.df.onchange = () =>
		CFG._render_service_summary(frm, d, activities);
	CFG._render_service_summary(frm, d, activities);
};

// Nota de IVA: refleja la configuración fiscal REAL de la cotización (impuestos aplicados + si están
// incluidos en el precio, `included_in_print_rate`). No hardcodea tratamiento ni tasas.
CFG._renderTaxNote = function (frm, d) {
	const f = d.fields_dict.tax_note;
	if (!f) return;
	const taxes = frm.doc.taxes || [];
	const tmpl = frm.doc.taxes_and_charges;
	let text;
	let bg = "#eef4fb";
	let border = "#4a90d9";
	if (!taxes.length && !tmpl) {
		text = __("Sin impuestos configurados en la cotización: los precios se toman tal cual.");
		bg = "#f6f7f9";
		border = "#b0b8c1";
	} else {
		const inclusive = taxes.some((t) => t.included_in_print_rate);
		const suf = tmpl ? " (" + tmpl + ")" : "";
		text = inclusive
			? __("Los precios INCLUYEN impuestos{0}.", [suf])
			: __("Los precios NO incluyen impuestos; se agregan al total{0}.", [suf]);
	}
	f.$wrapper.html(
		`<div style="font-size:11px;padding:6px 10px;border-radius:5px;margin:4px 0;` +
			`background:${bg};border-left:3px solid ${border};color:#3a4658;">` +
			`${frappe.utils.escape_html(text)}</div>`
	);
};

// Etiqueta legible del origen del costo externo (espejo del `srclabel` del Print Format de rentabilidad).
CFG._extSrcLabel = function (code) {
	const map = {
		buying_item_price: __("Lista de precios de compra (Item Price)"),
		last_purchase_rate: __("Último precio de compra"),
		valuation_rate: __("Costo de valuación"),
		no_purchase: __("sin compra"),
		sin_costo: __("sin costo (no encontrado)"),
		sin_tipo_cambio: __("sin tipo de cambio"),
		ambiguo_price_list: __("lista de compra ambigua"),
	};
	return map[code] || "";
};
// Costo externo de REFERENCIA (solo lectura): delega en el endpoint whitelisted que a su vez usa el
// resolutor ÚNICO del motor económico. No calcula nada en el cliente (el total viene del servidor).
CFG._fetchExtCost = function (frm, item, qty, uom) {
	if (!item) return Promise.resolve(null);
	return frappe
		.xcall("erpnext_proposals.erpnext_proposals.utils.configurator.external_cost_preview", {
			item_code: item,
			qty: qty || 1,
			company: frm.doc.company,
			transaction_date: frm.doc.transaction_date,
			uom: uom || undefined,
		})
		.then((r) => r || null)
		.catch(() => null);
};
// Preview inline del costo del insumo seleccionado (antes de incorporarlo). Solo informativo.
CFG._renderExtPreview = function (d, cost, qty, uom) {
	const $w = d.fields_dict.ext_cost_preview.$wrapper;
	if (!cost || !d.get_value("ext_item")) {
		$w.html("");
		return;
	}
	const box = (bg, border, html) =>
		`<div style="font-size:11px;padding:6px 10px;border-radius:5px;margin:2px 0 4px;` +
		`background:${bg};border-left:3px solid ${border};color:#3a4658;">${html}</div>`;
	// Sin costo disponible → cero en la evaluación económica (mensaje literal acordado).
	if (!cost.currency || ["no_purchase", "sin_costo"].includes(cost.source)) {
		$w.html(
			box(
				"#fdf9ec",
				"#e0a800",
				`⚠ ${__(
					"Costo de adquisición no determinado. Actualmente se considera cero en la evaluación económica."
				)}`
			)
		);
		return;
	}
	// Costo no resoluble (FX/lista ambigua) → advertir sin afirmar un valor confiable.
	if (["sin_tipo_cambio", "ambiguo_price_list"].includes(cost.source)) {
		$w.html(
			box(
				"#fdf9ec",
				"#e0a800",
				`⚠ ${__("Costo no determinado")} (${frappe.utils.escape_html(
					CFG._extSrcLabel(cost.source)
				)}) — ${__("revíselo antes de confiar en el margen.")}`
			)
		);
		return;
	}
	// Costo determinado: origen · UdM · cantidad · unitario · total · moneda. SÍ se incorpora.
	// Etiquetas INEQUÍVOCAS según la fuente real resuelta por el motor (no «precio de compra» a secas).
	const origenMap = {
		buying_item_price: __("Lista de precios de compra (Item Price)"),
		last_purchase_rate: __("Último precio de compra"),
		valuation_rate: __("Costo de valuación"),
	};
	const origen = origenMap[cost.source] || __("Costo no determinado");
	const m = (v) => format_currency(v, cost.currency);
	const u = uom ? "/" + frappe.utils.escape_html(uom) : "";
	$w.html(
		box(
			"#f1f7f1",
			"#1a7a44",
			`${__("Origen")}: <b>${frappe.utils.escape_html(origen)}</b> · ${m(cost.unit)}${u} × ${
				qty || 1
			} = <b>${m(cost.total)}</b> ${frappe.utils.escape_html(cost.currency)}. ` +
				`${__("Se incorpora a la evaluación económica.")}`
		)
	);
};
CFG._render_external_list = function (d, externals) {
	const $w = d.fields_dict.external_list.$wrapper;
	if (!externals.length) {
		$w.html(
			`<div class="text-muted small" style="padding:6px 2px;">${__(
				"Sin externos aún."
			)}</div>`
		);
		return;
	}
	const rows = externals
		.map((e, i) => {
			const c = e.cost || {};
			const cur = c.currency || "";
			const unit = cur ? format_currency(c.unit, cur) : "—";
			const total = cur ? format_currency(c.total, cur) : "—";
			return (
				`<tr><td>${i + 1}</td><td>${frappe.utils.escape_html(
					e.item
				)}</td><td>${frappe.utils.escape_html(e.supplier || "—")}</td>` +
				`<td class="text-right"><input type="number" min="0" step="any" class="form-control input-xs" ` +
				`style="width:72px;text-align:right;display:inline-block" data-qtyx="${i}" value="${e.qty}"></td>` +
				`<td class="text-right">${unit}</td><td class="text-right">${total}</td>` +
				`<td>${frappe.utils.escape_html(cur || "—")}</td>` +
				`<td><button class="btn btn-xs btn-default" data-rmx="${i}">${__(
					"Quitar"
				)}</button></td></tr>`
			);
		})
		.join("");
	$w.html(
		CFG._capPanel(
			`${__("Insumos externos a incorporar")} · ${externals.length}`,
			`<table class="table table-sm" style="margin:0;background:#f8fafd;">` +
				`<thead><tr style="background:#eef3f9;"><th>#</th><th>${__(
					"Item externo"
				)}</th><th>${__("Proveedor")}</th><th class="text-right">${__("Cant.")}</th>` +
				`<th class="text-right">${__(
					"Costo unit. (ref.)"
				)}</th><th class="text-right">${__("Total (ref.)")}</th><th>${__(
					"Moneda"
				)}</th><th></th></tr></thead><tbody>${rows}</tbody></table>`
		)
	);
	$w.find("[data-rmx]").on("click", function () {
		externals.splice(cint($(this).attr("data-rmx")), 1);
		CFG._render_external_list(d, externals);
	});
	// Cantidad editable del insumo (al incorporar y al editar): actualiza el modelo en memoria y recalcula el
	// importe total de referencia = costo unitario × cantidad; re-renderiza. Al reconciliar fluye a `required_items`.
	$w.find("[data-qtyx]").on("change", function () {
		const idx = cint($(this).attr("data-qtyx"));
		if (!externals[idx]) return;
		const q = flt($(this).val()) || 1;
		externals[idx].qty = q;
		const c = externals[idx].cost;
		if (c && c.unit != null) c.total = flt(c.unit) * q;
		CFG._render_external_list(d, externals);
	});
};

// Hidrata el costo de referencia (unitario/total/moneda) de insumos recuperados SIN costo, usando el
// mecanismo de costos existente (`_fetchExtCost` → external_cost_preview). No habilita captura manual.
CFG._hydrateExternalCosts = function (frm, d, externals) {
	const pending = (externals || []).filter((e) => e && e.item && !e.cost);
	if (!pending.length) return;
	Promise.all(
		pending.map((e) =>
			CFG._fetchExtCost(frm, e.item, e.qty, e.uom).then((c) => {
				e.cost = c || {};
			})
		)
	).then(() => CFG._render_external_list(d, externals));
};

// Tarjetas de ACCIÓN de alta (presentación, secundaria). Tarjetas HORIZONTALES compactas repartidas a lo
// ancho, reutilizando los tokens de estilo del asistente (`ep-act-*` en `_injectFamStyle`). Solo invocan la
// lógica existente `createItem(withPrice)`; no duplican captura ni tocan los Quick Entry nativos. Se colocan
// DEBAJO del selector de producto existente (alta = opción complementaria, no la operación principal).
CFG._renderExtCreateActions = function (d, onPick) {
	CFG._injectFamStyle();
	const $w = d.fields_dict.ext_actions.$wrapper;
	const cards = [
		{
			key: "priced",
			hue: 145,
			ico: "💲",
			name: __("Con precio"),
			desc: __("Registra su costo ahora"),
		},
		{ key: "noprice", hue: 211, ico: "📦", name: __("Sin precio"), desc: __("Costo después") },
	];
	const html = cards
		.map((c) => {
			const accent = `hsl(${c.hue},62%,52%)`;
			const chip = `hsla(${c.hue},70%,55%,.16)`;
			return (
				`<div class="ep-act-card" data-act="${
					c.key
				}" role="button" tabindex="0" title="${frappe.utils.escape_html(
					c.name
				)}" style="--fam-accent:${accent};--fam-chip:${chip}">` +
				`<div class="ep-act-ico">${c.ico}</div>` +
				`<div class="ep-act-txt"><span class="ep-act-name">${frappe.utils.escape_html(
					c.name
				)}</span><span class="ep-act-desc">${frappe.utils.escape_html(
					c.desc
				)}</span></div></div>`
			);
		})
		.join("");
	$w.html(`<div class="ep-act-grid">${html}</div>`);
	const trigger = (key) => onPick(key === "priced");
	$w.off("click.epext keydown.epext");
	$w.on("click.epext", ".ep-act-card", function () {
		trigger($(this).attr("data-act"));
	});
	$w.on("keydown.epext", ".ep-act-card", function (e) {
		if (e.key === "Enter" || e.key === " ") {
			e.preventDefault();
			trigger($(this).attr("data-act"));
		}
	});
};

// --- Configurador ÚNICO de INSUMOS EXTERNOS ---------------------------------------------------------
// Reutilizable desde la cotización (modo COMMIT: escribe a `required_items`) y desde Servicios
// profesionales (modo COLLECT: acumula en `opts.collect`; el flujo del servicio lo incorpora al agregar
// el servicio). Reutiliza _capPanel/_wireConfigActions/_add_externals/_fetchExtCost/external_cost_preview
// — NO duplica el mecanismo de captura. No toca el motor económico ni crea campos/DocTypes.
CFG.captureExternals = function (frm, opts) {
	opts = opts || {};
	const collectMode = Array.isArray(opts.collect);
	const externals = collectMode ? opts.collect : [];
	// Detección de DUPLICIDAD de costo (reutiliza los registros existentes de items vendidos y required_items):
	// un producto que ya es línea vendida —o su espejo `sold_mirror`— YA tiene su costo de compra incorporado
	// automáticamente a la evaluación económica; agregarlo como insumo externo lo contaría dos veces.
	const isAlreadyCosted = (item) =>
		(frm.doc.items || []).some((r) => r.item_code === item) ||
		(frm.doc.required_items || []).some(
			(r) => r.item === item && r.requirement_kind === "sold_mirror"
		);
	const confirmIfDuplicate = (item) =>
		new Promise((resolve) => {
			if (!isAlreadyCosted(item)) {
				resolve(true);
				return;
			}
			frappe.confirm(
				__(
					"«{0}» ya está incluido como artículo vendido; su costo de compra ya se incorpora automáticamente a la evaluación económica. Agregarlo como insumo externo podría contar ese costo <b>dos veces</b>.<br><br>¿Confirmas que es una <b>cantidad adicional</b> realmente requerida?",
					[item]
				),
				() => resolve(true), // confirmó: cantidad adicional legítima
				() => resolve(false) // canceló: evita la incorporación accidental
			);
		});

	const fields = [
		// Operación PRINCIPAL: seleccionar un producto existente + datos del insumo (dos columnas, ancho útil).
		{ fieldtype: "Section Break", label: __("Producto existente") },
		{
			fieldtype: "Link",
			fieldname: "ext_item",
			label: __("Producto (comprable)"),
			options: "Item",
			get_query: () => ({ filters: { is_purchase_item: 1, disabled: 0 } }),
			description: __("Busca un producto ya existente; o créalo abajo si no existe."),
		},
		{
			fieldtype: "Link",
			fieldname: "ext_supplier",
			label: __("Proveedor (opcional)"),
			options: "Supplier",
		},
		{ fieldtype: "Column Break" },
		{ fieldtype: "Float", fieldname: "ext_qty", label: __("Cantidad"), default: 1 },
		{
			fieldtype: "Link",
			fieldname: "ext_uom",
			label: __("Unidad de medida (opcional)"),
			options: "UOM",
			description: __("Si se omite, toma la UdM de almacén del producto."),
		},
		// Descripción a ancho completo, JUNTO con los demás datos de captura del producto existente.
		{ fieldtype: "Section Break" },
		{
			fieldtype: "Small Text",
			fieldname: "ext_description",
			label: __("Descripción para esta propuesta"),
			description: __(
				"Se precarga la descripción general del producto; adáptala solo para esta propuesta (no modifica el maestro)."
			),
		},
		// Aviso de costo + acción de incorporar + panel de insumos a incorporar (ancho completo).
		{ fieldtype: "Section Break" },
		{ fieldtype: "HTML", fieldname: "ext_cost_preview" },
		{
			fieldtype: "HTML",
			fieldname: "ext_cost_source_note",
			options:
				`<div style="font-size:11px;color:#6b7684;margin:2px 0 4px;">` +
				__(
					"El costo proviene de la <b>lista de precios de compra</b> del artículo (fuente autorizada); no se captura un costo manual aquí. Para actualizarlo: modifica el <b>Item Price de compra</b> y luego, en la cotización, usa <b>«Sincronizar alcance desde catálogo → Costos externos»</b>."
				) +
				`</div>`,
		},
		{ fieldtype: "Button", fieldname: "add_external", label: __("Agregar a la lista") },
		{ fieldtype: "HTML", fieldname: "external_list" },
		// Opción COMPLEMENTARIA al FINAL (debajo del panel de insumos, antes del footer): alta de producto
		// nuevo como tarjetas horizontales compactas.
		{ fieldtype: "Section Break", label: __("¿No existe? Crear producto nuevo") },
		{ fieldtype: "HTML", fieldname: "ext_actions" },
	];

	const d = new frappe.ui.Dialog({
		title: __("Agregar insumos externos"),
		size: "large",
		fields,
	});

	const refreshExtPreview = () => {
		const qty = flt(d.get_value("ext_qty")) || 1;
		const uom = d.get_value("ext_uom");
		return CFG._fetchExtCost(frm, d.get_value("ext_item"), qty, uom).then((c) =>
			CFG._renderExtPreview(d, c, qty, uom)
		);
	};

	const pushPending = async () => {
		const item = d.get_value("ext_item");
		if (!item) return false;
		if (!(await confirmIfDuplicate(item))) return false; // posible duplicidad no confirmada
		const qty = flt(d.get_value("ext_qty")) || 1;
		const uom = d.get_value("ext_uom") || undefined;
		const cost = await CFG._fetchExtCost(frm, item, qty, uom);
		externals.push({
			item,
			qty,
			uom,
			supplier: d.get_value("ext_supplier") || undefined,
			// Si no se capturó descripción específica, respaldo con la del Item (solo en este insumo).
			description: d.get_value("ext_description") || lastItemDesc || undefined,
			cost,
		});
		return true;
	};
	const clearInputs = () => {
		["ext_item", "ext_supplier", "ext_uom", "ext_description"].forEach((f) =>
			d.set_value(f, "")
		);
		d.set_value("ext_qty", 1);
		lastItemDesc = "";
		CFG._renderExtPreview(d, null);
	};

	// Al elegir el producto: precargar su UdM estándar y su descripción (valores NATIVOS del Item), ambos
	// EDITABLES para esta propuesta. La descripción editada se guarda SOLO en el insumo (nunca en el maestro
	// Item). Si el vendedor la deja vacía, se usa la del Item como respaldo (ver pushPending).
	let lastItemDesc = "";
	const onItemChange = async () => {
		const item = d.get_value("ext_item");
		lastItemDesc = "";
		if (item) {
			const r = await frappe.db.get_value("Item", item, ["stock_uom", "description"]);
			const v = (r && r.message) || {};
			if (v.stock_uom) d.set_value("ext_uom", v.stock_uom);
			// Item.description es HTML (Text Editor); se limpia a texto plano para el Small Text del insumo.
			const desc = (v.description || "")
				.replace(/<[^>]*>/g, " ")
				.replace(/\s+/g, " ")
				.trim();
			lastItemDesc = desc;
			if (desc) d.set_value("ext_description", desc);
		}
		refreshExtPreview();
	};

	// Mecanismo NATIVO de alta de Item Price (compra) encadenado (Opción B). El precio vive SOLO en Item
	// Price; al guardar (o al omitir) se regresa al configurador y el resolutor existente actualiza el aviso.
	// No captura costo libre en la propuesta ni actualiza precios automáticamente (lo guarda el vendedor).
	const openItemPriceEntry = async (item, uom, supplier) => {
		if (!item) {
			frappe.msgprint(__("Selecciona o crea un producto primero."));
			return;
		}
		// Lista de compra PREDETERMINADA (Buying Settings) recuperada dinámicamente (no se codifica); el
		// vendedor no la elige. Si no hubiera default válido, se deja el selector visible (restringido a compra).
		let defaultPL = null;
		try {
			defaultPL = await frappe.db.get_single_value("Buying Settings", "buying_price_list");
		} catch (e) {
			defaultPL = null;
		}
		frappe.model.with_doctype("Item Price", () => {
			const p = frappe.model.get_new_doc("Item Price");
			p.item_code = item;
			p.buying = 1;
			// Vigencia = fecha de ESTA cotización (no el default nativo "hoy"). El resolutor usa
			// `get_item_price`, que exige `valid_from <= transaction_date` de la cotización; con el default
			// "hoy", un precio registrado después de la fecha de la cotización no aplicaba (→ sin_costo). Se
			// precarga `valid_from` con la fecha de la cotización desde la que se crea el producto, se conserva
			// el mecanismo nativo de vigencia y NO se pide el dato al vendedor. No se vuelve vigente para
			// cualquier fecha histórica ni se alteran precios existentes.
			p.valid_from = frm.doc.transaction_date || frappe.datetime.get_today();
			if (uom) p.uom = uom;
			if (supplier) p.supplier = supplier;
			if (defaultPL) p.price_list = defaultPL;
			frappe.ui.form
				.make_quick_entry(
					"Item Price",
					() => {
						refreshExtPreview(); // el resolutor recupera el precio recién registrado
						frappe.show_alert({
							message: __("Precio de compra registrado."),
							indicator: "green",
						});
					},
					null,
					p,
					true
				)
				.then((qe) => {
					if (!qe) return;
					// `valid_from` ya viene precargado con la fecha de la cotización; si el Quick Entry lo
					// expone, no se pide al vendedor: se oculta conservando ese valor.
					if (qe.fields_dict && qe.fields_dict.valid_from) {
						qe.set_df_property("valid_from", "hidden", 1);
					}
					if (qe.fields_dict && qe.fields_dict.price_list) {
						if (defaultPL) {
							// Hay lista predeterminada → se oculta el selector (ya precargada).
							qe.set_df_property("price_list", "hidden", 1);
						} else {
							// Sin default → mantener visible, restringido a listas de compra, e informar.
							qe.fields_dict.price_list.df.get_query = () => ({
								filters: { buying: 1, enabled: 1 },
							});
							frappe.show_alert({
								message: __("Sin lista de compra predeterminada: selecciona una."),
								indicator: "orange",
							});
						}
					}
					// «Cancelar»: regresar al configurador sin registrar el precio.
					if (qe.add_custom_action)
						qe.add_custom_action(__("Cancelar"), () => qe.hide());
				});
		});
	};

	d.fields_dict.add_external.$input.on("click", async () => {
		if (!d.get_value("ext_item")) {
			frappe.msgprint(__("Selecciona o crea un producto."));
			return;
		}
		if (!(await pushPending())) return; // duplicidad no confirmada → no incorpora
		CFG._render_external_list(d, externals);
		if (collectMode && opts.onChange) opts.onChange();
		clearInputs();
	});

	// Alta de producto con Quick Entry NATIVO de Item (respeta permisos/validaciones nativas). Dos acciones
	// (punto 3): `withPrice` encadena el alta nativa de Item Price; si no, regresa directo al configurador.
	// Defaults sobre el nuevo doc: NO inventariable, comprable, no de venta. `force=true` muestra el diálogo
	// rápido aunque Item no tenga `quick_entry=1`.
	const createItem = (withPrice) => {
		// 1) El vendedor elige el GRUPO DEFINITIVO navegando la jerarquía nativa (selector gráfico). El grupo
		//    aporta la clasificación fiscal/contable (facturacion_mexico). Cancelar el selector → no se crea.
		CFG.pickItemGroup(frm, (pickedGroup) => {
			// 2) Alta: UdM NATIVA del sitio (Stock Settings, sin hardcode). El `item_code` se deja VACÍO: lo
			//    genera el servidor AL GUARDAR (hook before_insert → prefijo del grupo + consecutivo nativo),
			//    sin consumir serie en la navegación ni al cancelar.
			frappe.db.get_single_value("Stock Settings", "stock_uom").then((defaultUom) => {
				frappe.model.with_doctype("Item", () => {
					const newItem = frappe.model.get_new_doc("Item");
					newItem.is_stock_item = 0;
					newItem.is_purchase_item = 1;
					newItem.is_sales_item = 0;
					if (defaultUom) newItem.stock_uom = defaultUom;
					newItem.item_group = pickedGroup; // grupo definitivo elegido en el selector
					frappe.ui.form
						.make_quick_entry(
							"Item",
							(doc) => {
								d.set_value("ext_item", doc.name);
								onItemChange(); // precarga UdM + descripción del nuevo Item
								frappe.show_alert({
									message: __("Producto «{0}» creado.", [
										doc.item_name || doc.name,
									]),
									indicator: "green",
								});
								if (withPrice) {
									openItemPriceEntry(
										doc.name,
										doc.stock_uom,
										d.get_value("ext_supplier")
									);
								}
							},
							null,
							newItem,
							true
						)
						.then((qe) => {
							// Ocultar SOLO en este contexto los campos ya resueltos por el alta (no se piden al
							// vendedor): grupo (selector), código (se genera al guardar) y stock/activo. Además se
							// quita `reqd` de `item_code` EN ESTE diálogo para que el guardado proceda con el código
							// vacío (lo completa el servidor); no toca el DocType ni otros flujos.
							[
								"is_stock_item",
								"is_fixed_asset",
								"asset_category",
								"item_group",
							].forEach((f) => {
								if (qe && qe.fields_dict && qe.fields_dict[f])
									qe.set_df_property(f, "hidden", 1);
							});
							if (qe && qe.fields_dict && qe.fields_dict.item_code) {
								qe.set_df_property("item_code", "reqd", 0);
								qe.set_df_property("item_code", "hidden", 1);
							}
							// `description` (habilitado en el Quick Entry por el Property Setter nativo) se
							// reetiqueta SOLO en este diálogo a «Descripción general del producto», sin renombrar
							// el campo globalmente. Opcional; se guarda en el maestro `Item.description`.
							if (qe && qe.fields_dict && qe.fields_dict.description) {
								qe.set_df_property(
									"description",
									"label",
									__("Descripción general del producto")
								);
								qe.set_df_property("description", "reqd", 0);
							}
						});
				});
			});
		});
	};
	// Las acciones de alta ahora son tarjetas (presentación); conservan la lógica `createItem(withPrice)`.
	CFG._renderExtCreateActions(d, (withPrice) => createItem(withPrice));

	d.fields_dict.ext_item.df.onchange = onItemChange;
	d.fields_dict.ext_qty.df.onchange = refreshExtPreview;
	d.fields_dict.ext_uom.df.onchange = refreshExtPreview;

	const addFn = async () => {
		if (d.get_value("ext_item")) await pushPending();
		if (!externals.length) {
			frappe.msgprint(__("Agrega al menos un insumo externo."));
			return false;
		}
		if (collectMode) {
			if (opts.onChange) opts.onChange();
			return true; // el flujo del servicio incorpora a required_items al agregar el servicio
		}
		CFG._add_externals(frm, externals);
		CFG._autofill_cost_center(frm);
		frappe.show_alert({
			message: __("{0} insumo(s) externo(s) agregado(s) a la propuesta.", [
				externals.length,
			]),
			indicator: "green",
		});
		return true;
	};

	// Claridad de acciones (sin botones redundantes): el botón «Agregar a la lista» acumula el insumo tecleado
	// en la lista (sin cerrar); la acción PRIMARIA CONFIRMA los insumos seleccionados (final). «Regresar»
	// cierra sin incorporar (revela la cotización o el diálogo del producto que está debajo). Se retira la
	// secundaria «Agregar y seleccionar otro» por ser equivalente a «Agregar a la lista».
	d.set_primary_action(
		collectMode ? __("Incorporar al producto") : __("Incorporar a la propuesta"),
		async () => {
			if (await addFn()) d.hide();
		}
	);
	d.add_custom_action(__("Regresar"), () => d.hide());
	CFG._render_external_list(d, externals);
	d.show();
	// Evitar que el selector de producto abra automáticamente su lista al iniciar el modal (el foco inicial
	// del diálogo caía en el Link y desplegaba el awesomplete). Se le quita el foco tras mostrar.
	setTimeout(() => {
		const il = d.fields_dict.ext_item;
		if (il) {
			if (il.awesomplete) il.awesomplete.close();
			if (il.$input) il.$input.blur();
		}
	}, 30);
};

// --- Configurador de BOLSA DE HORAS -----------------------------------------------------------------
// Wrapper de compatibilidad: bolsa de horas = base de precio POR HORA (qty = horas vendidas; validación
// Σ perfiles == horas vendidas, específica de esta modalidad). Configurador ÚNICO (`capture_service`).
CFG.capture_hours = function (frm, item_code, item_name, editCtx) {
	return CFG.capture_service(frm, item_code, item_name, editCtx, { basis: "hour" });
};

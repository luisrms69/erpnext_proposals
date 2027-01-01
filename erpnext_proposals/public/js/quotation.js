frappe.ui.form.on("Quotation", "onload", function (frm) {
	// Feedback confiable de la creación ASÍNCRONA del Project al pasar a «Ganada» (detalle de staging
	// v0.36.0): el job post-commit emite `erpnext_proposals_project_created` dirigido al usuario. Para NO
	// acumular handlers al navegar entre cotizaciones, se desregistra el anterior (`off`) y se registra uno
	// nuevo ligado por closure a ESTE `frm` (sin el global deprecado). Muestra el aviso (nombre + enlace)
	// y recarga para poblar `proposal_project` y mostrar el botón «Ver Proyecto». Reabrir una cotización YA
	// ganada NO dispara aviso (el evento solo se emite al crearse realmente); el estado persistente lo da
	// el indicador del form.
	frappe.realtime.off("erpnext_proposals_project_created");
	frappe.realtime.on("erpnext_proposals_project_created", (data) => {
		if (!data || data.quotation !== frm.doc.name) return;
		const label = data.project_name || data.project;
		frappe.show_alert(
			{
				message: __("Proyecto creado: {0}", [
					`<a href="/app/project/${data.project}">${label}</a>`,
				]),
				indicator: "green",
			},
			10
		);
		frm.reload_doc();
	});

	// Patch ERPNext's QuotationController to suppress native buttons on proposals.
	// ERPNext adds these buttons inside its own controller.refresh(), which runs before
	// frappe.ui.form.on handlers. Patching here ensures removal after they are added.
	const ctrl = frm.cscript;
	if (!ctrl || ctrl.__proposal_patch_applied) return;
	const _origRefresh = ctrl.refresh.bind(ctrl);
	ctrl.refresh = function (...args) {
		_origRefresh(...args);
		if (frm.doc.proposal_group && frm.doc.docstatus === 1) {
			frm.remove_custom_button(__("Update Items"));
			frm.remove_custom_button(__("Set as Lost"));
			// Sales Order only after client accepts (Ganada) and project exists
			if (frm.doc.workflow_state !== "Ganada" || !frm.doc.proposal_project) {
				frm.remove_custom_button(__("Sales Order"), __("Create"));
			}
		}
	};
	ctrl.__proposal_patch_applied = true;
});

// Issue #17: en una Quotation NUEVA creada desde Frappe CRM, copiar `crm_deal` a `proposal_group`
// cuando este está vacío (espejo cliente del respaldo de servidor en on_quotation_before_insert, que
// no alcanza a correr porque el formulario valida los obligatorios en el navegador antes de insertar).
// Solo en Draft nuevo (frm.is_new()); nunca sobrescribe un grupo capturado manualmente; copia exacta.
function autofill_proposal_group_from_crm_deal(frm) {
	if (frm.is_new() && !frm.doc.proposal_group && frm.doc.crm_deal) {
		frm.set_value("proposal_group", frm.doc.crm_deal);
	}
}

// Asistencia de captura (A): aviso NO bloqueante que lista SOLO los campos obligatorios de propuesta que
// faltan y ofrece navegación hacia ellos. Se actualiza dinámicamente (en refresh y al cambiar cada campo) y
// desaparece cuando todos están completos. Solo en Borrador (docstatus=0). Como se basa en "qué falta",
// una Cotización creada desde el CRM con los campos ya poblados NO muestra aviso ni pasos adicionales.
// No usa ventanas emergentes, no agrega pasos obligatorios y no toca el workflow.
function proposal_capture_notice(frm) {
	const REQUIRED = [
		{ fn: "proposal_template", label: __("Proposal Template") },
		{ fn: "proposal_group", label: __("Folio de control HUBSPOT/CRM") },
		{ fn: "proposal_cost_center", label: __("Proposal Cost Center") },
	];
	frm.remove_custom_button(__("Completar datos de la propuesta"));
	if (frm.doc.docstatus !== 0) {
		frm.set_intro("");
		return;
	}
	const missing = REQUIRED.filter((f) => !frm.doc[f.fn]);
	if (!missing.length) {
		frm.set_intro("");
		return;
	}
	frm.set_intro(
		__(
			"Faltan datos obligatorios de la propuesta: {0}. Complétalos en la pestaña «Propuesta».",
			[missing.map((f) => f.label).join(", ")]
		),
		"orange"
	);
	// Navegación: salta a la pestaña Propuesta y resalta el primer campo faltante.
	frm.add_custom_button(__("Completar datos de la propuesta"), () =>
		frm.scroll_to_field(missing[0].fn)
	);
}

// Secciones opcionales: la ÚNICA fuente es el Proposal Template. El selector
// `proposal_optional_sections` solo ofrece las Sections opcionales (include_by_default=0) de ese
// Template; se oculta si el Template no tiene opcionales; y al cambiar de Template se podan las
// selecciones que dejaron de ser válidas (evita estados inconsistentes).
function refresh_optional_sections(frm) {
	const field = "proposal_optional_sections";
	if (!frm.doc.proposal_template) {
		frm._optional_sections = [];
		frm.set_df_property(field, "hidden", 1);
		if (frm.doc.docstatus === 0 && (frm.doc[field] || []).length) {
			frm.clear_table(field);
			frm.refresh_field(field);
		}
		return;
	}
	frappe.call({
		method: "erpnext_proposals.erpnext_proposals.utils.quotation.get_template_optional_sections",
		args: { template: frm.doc.proposal_template },
		callback: (r) => {
			const opts = r.message || [];
			const names = opts.map((o) => o.name);
			frm._optional_sections = names;
			// Ocultar el campo si el Template no define ninguna Section opcional.
			frm.set_df_property(field, "hidden", names.length ? 0 : 1);
			// Podar selecciones que ya no pertenecen al Template o dejaron de ser opcionales.
			if (frm.doc.docstatus === 0) {
				const rows = frm.doc[field] || [];
				const keep = rows.filter((row) => names.includes(row.proposal_section));
				if (keep.length !== rows.length) {
					frm.clear_table(field);
					keep.forEach((row) => {
						frm.add_child(field, { proposal_section: row.proposal_section });
					});
					frm.refresh_field(field);
				}
			}
		},
	});
}

// Acceso directo al Project generado (navegación, no re-crear). Muestra el NOMBRE descriptivo del
// Project (no solo el id PROJ-####) tanto en el botón como en un indicador del tablero del form. Se
// resuelve el nombre con una sola lectura; si falla, cae al id. Funciona con 0 Scope Items.
function show_project_link(frm) {
	if (frm.doc.docstatus !== 1 || !frm.doc.proposal_project) return;
	const go = (name) => {
		frm.add_custom_button(
			__("Ver Proyecto: {0}", [name]),
			() => frappe.set_route("Form", "Project", frm.doc.proposal_project),
			__("Propuesta")
		);
		frm.dashboard.add_indicator(__("Proyecto: {0}", [name]), "green");
	};
	frappe.db
		.get_value("Project", frm.doc.proposal_project, "project_name")
		.then((r) => go((r.message && r.message.project_name) || frm.doc.proposal_project))
		.catch(() => go(frm.doc.proposal_project));
}

// 182.35 — Actualización automática del menú «Propuesta» al pasar a «Ganada». El Project se crea en un job
// ASÍNCRONO; mientras el vínculo `proposal_project` aún no está en el doc cargado, se consulta por la API
// NATIVA (`frappe.db.get_value`) en un sondeo BREVE y ACOTADO. Al aparecer el vínculo se ejecuta UNA sola vez
// `frm.reload_doc()` → el `refresh` existente dibuja «Ver Proyecto» (misma lógica que tras un refresh manual).
// No sustituye ni modifica nada del lado servidor; complementa al receptor realtime (si el evento llega antes,
// reload_doc ocurre y el sondeo se autodetiene por la guarda de `proposal_project`). Evita consultas
// solapadas/duplicadas y se detiene al abandonar la cotización o al alcanzar el tiempo límite.
function poll_proposal_project_link(frm) {
	// Solo cuando aplica: Ganada, formalizada y SIN vínculo aún en el doc cargado.
	if (frm.is_new() || frm.doc.docstatus !== 1) return;
	if (frm.doc.workflow_state !== "Ganada" || frm.doc.proposal_project) return;
	if (frm.__pp_poll) return; // ya hay un sondeo activo para este form → no duplicar

	const name = frm.doc.name;
	const deadline = Date.now() + 7000; // ventana breve acotada (máx. 7 s)
	const stop = () => {
		if (frm.__pp_poll) {
			clearInterval(frm.__pp_poll);
			frm.__pp_poll = null;
		}
		frm.__pp_inflight = false;
	};
	frm.__pp_poll = setInterval(() => {
		// Abandono de la cotización o vínculo ya poblado → detener SIN aviso. Se detecta por la ruta activa
		// (sin la global de formulario deprecada); si ya no estamos en el formulario de ESTA cotización, parar.
		const route = frappe.get_route();
		const on_this_form =
			route && route[0] === "Form" && route[1] === "Quotation" && route[2] === name;
		if (!on_this_form || frm.doc.proposal_project) {
			stop();
			return;
		}
		// Tiempo límite (7 s) sin detectar el proyecto → aviso NO bloqueante y detener. Sin reintentar la
		// creación ni ejecutar acciones adicionales: solo informar.
		if (Date.now() > deadline) {
			stop();
			frappe.show_alert(
				{
					message: __("Aún no se ha confirmado la creación del proyecto"),
					indicator: "orange",
				},
				7
			);
			return;
		}
		if (frm.__pp_inflight) return; // evita consultas solapadas/duplicadas
		frm.__pp_inflight = true;
		frappe.db
			.get_value("Quotation", name, "proposal_project")
			.then((r) => {
				frm.__pp_inflight = false;
				const link = r && r.message && r.message.proposal_project;
				if (!link) return;
				stop();
				// Reutiliza la recarga existente SOLO una vez; el refresh redibuja «Ver Proyecto».
				const route = frappe.get_route();
				const on_this_form =
					route && route[0] === "Form" && route[1] === "Quotation" && route[2] === name;
				if (on_this_form && !frm.doc.proposal_project) {
					frm.reload_doc();
				}
			})
			.catch(() => {
				frm.__pp_inflight = false;
			});
	}, 1000);
}

// ── Vista previa de la propuesta (pestaña "Vista previa") ──────────────────────
// Render editorial (solo lectura) de las secciones materializadas. Lee EXCLUSIVAMENTE
// frm.doc.proposal_sections (sin segunda copia, sin Page, sin llamada al servidor). Reutiliza la
// sanitización NATIVA del Text Editor (frappe.dom.remove_script_and_style) para el contenido HTML.
// Ordena por `idx` (estado visual actual del grid, que refleja arrastres en memoria). `sequence` es el
// orden SEMÁNTICO/canónico (con la frontera 500 del bloque de Items) y lo sincroniza el servidor por
// grupo al guardar — NO es espejo de idx. Se re-renderiza en refresh, ante cambios de contenido/alta/baja
// de filas y al activar la pestaña, de modo que el contenido esté actualizado SIN recargar el formulario.
function render_proposal_preview(frm) {
	const field = frm.get_field("proposal_preview_html");
	if (!field) return;
	const rows = (frm.doc.proposal_sections || [])
		.slice()
		.sort((a, b) => (a.idx || 0) - (b.idx || 0));
	if (!rows.length) {
		field.html(
			`<div class="text-muted" style="padding:1rem;">Sin secciones todavía. Aplica un Proposal Template o agrega secciones en la pestaña "Contenido de propuesta".</div>`
		);
		return;
	}
	const parts = rows.map((r) => {
		const title =
			!cint(r.hide_title) && r.title
				? `<h3 style="margin:1.4rem 0 .4rem;">${frappe.utils.escape_html(r.title)}</h3>`
				: "";
		// Misma sanitización que aplica el propio control Text Editor a su valor.
		const content = frappe.dom.remove_script_and_style(r.content || "");
		return `<section style="margin-bottom:1rem;">${title}<div>${content}</div></section>`;
	});
	field.html(
		`<div class="proposal-preview" style="max-width:820px;margin:0 auto;padding:1rem;line-height:1.5;">${parts.join(
			""
		)}</div>`
	);
}

// Ediciones en el formulario hijo (Text Editor y demás) → refrescar la vista previa en memoria.
frappe.ui.form.on("Proposal Quotation Section", {
	content: (frm) => render_proposal_preview(frm),
	title: (frm) => render_proposal_preview(frm),
	hide_title: (frm) => render_proposal_preview(frm),
});

// Alta/baja de filas de la tabla → refrescar la vista previa.
frappe.ui.form.on("Quotation", {
	proposal_sections_add: (frm) => render_proposal_preview(frm),
	proposal_sections_remove: (frm) => render_proposal_preview(frm),
});

// ── Sincronización SELECTIVA con catálogo (ADR-0034) ───────────────────────────
// Acción EXPLÍCITA y separada (botón "Sincronizar alcance desde catálogo"). El usuario elige por
// casilla qué dimensiones reemplazar con el catálogo vigente; lo que no marca se PRESERVA. "Costos
// externos" viene DESMARCADO por defecto: refrescar costos = resetear al costo del catálogo (descarta
// ajustes manuales/cotizador). NUNCA reconstruye la narrativa (`proposal_sections`) ni es requisito
// para ver/imprimir (el preview/PDF es de solo lectura; ver generate_pdf).

// Diálogo con una casilla por dimensión. Al confirmar, invoca on_confirm(dimensions).
function proposal_resync_dialog(on_confirm) {
	const intro = __(
		"Elige qué información quieres reemplazar con el catálogo vigente. Lo que no marques se conserva tal como está. Afecta solo esta propuesta en Borrador y no toca la narrativa de las secciones."
	);
	const d = new frappe.ui.Dialog({
		title: __("Sincronizar desde el catálogo"),
		fields: [
			{
				fieldtype: "HTML",
				options: `<p style="line-height:1.5;margin-bottom:8px">${intro}</p>`,
			},
			{
				fieldname: "scope",
				fieldtype: "Check",
				label: __(
					"Alcance y actividades (título, horas, fase, perfil; agrega/elimina según catálogo)"
				),
				default: 1,
			},
			{
				fieldname: "rates",
				fieldtype: "Check",
				label: __("Tarifas laborales (desde la matriz de costos)"),
				default: 1,
			},
			{
				fieldname: "behavior",
				fieldtype: "Check",
				label: __("Condiciones económicas (periodicidad, compromiso)"),
				default: 1,
			},
			{
				fieldname: "costs",
				fieldtype: "Check",
				label: __(
					"Costos externos — reemplaza por el costo del catálogo (descarta ajustes de costo propios)"
				),
				default: 0,
			},
		],
		primary_action_label: __("Sincronizar"),
		primary_action(values) {
			const dimensions = {
				scope: values.scope ? 1 : 0,
				rates: values.rates ? 1 : 0,
				behavior: values.behavior ? 1 : 0,
				costs: values.costs ? 1 : 0,
			};
			if (
				!dimensions.scope &&
				!dimensions.rates &&
				!dimensions.behavior &&
				!dimensions.costs
			) {
				frappe.msgprint(__("Selecciona al menos una dimensión para sincronizar."));
				return;
			}
			d.hide();
			on_confirm(dimensions);
		},
	});
	d.show();
}

// Muestra el diálogo selectivo; si el usuario confirma: guarda pendientes → ejecuta el resync real con
// las dimensiones elegidas → recarga → ejecuta on_done (p. ej. abrir el PDF). Si cancela: nada.
function confirm_and_resync(frm, on_done) {
	proposal_resync_dialog((dimensions) => {
		const _resync = () =>
			frappe.call({
				method: "erpnext_proposals.erpnext_proposals.utils.quotation.resync_scope_from_catalog",
				args: { quotation_name: frm.doc.name, dimensions: JSON.stringify(dimensions) },
				freeze: true,
				freeze_message: __("Sincronizando…"),
				callback(r) {
					if (!r.message) return;
					const { updated, removed } = r.message;
					frappe.show_alert({
						message: __("Sincronizado — {0} actualizadas, {1} eliminadas", [
							updated,
							removed,
						]),
						indicator: "green",
					});
					frm.reload_doc().then(() => {
						if (on_done) on_done();
					});
				},
			});
		if (frm.is_dirty()) frm.save().then(_resync);
		else _resync();
	});
	// Cancelar (No / cerrar): no sincroniza y no ejecuta on_done → no se genera el PDF.
}

// Generación de PDF/preview solicitada por el usuario: es una acción de LECTURA — NUNCA reconstruye la
// narrativa materializada ni ejecuta un resync de catálogo. Solo PERSISTE las ediciones pendientes del
// usuario (el PDF se renderiza server-side desde la Quotation guardada, así que un guardado previo hace
// que el PDF refleje sus cambios) y luego genera. La sincronización con catálogo es una acción explícita
// y separada (botón "Sincronizar alcance desde catálogo"); nunca un requisito implícito para ver/imprimir.
function generate_pdf(frm, generate_fn) {
	if (frm.is_dirty()) frm.save().then(generate_fn);
	else generate_fn();
}

frappe.ui.form.on("Quotation", {
	onload(frm) {
		// ADR-0039: el selector de Categoría (Employee Grade) en la tabla de actividades ofrece SOLO las
		// categorías comercializables de la Company (misma fuente que el configurador). La validación real es
		// server-side (_validate_scope_grade_changes); este filtro es la ayuda de captura. Edición solo en Borrador.
		frm.set_query("grade", "quotation_scope_items", () => ({
			query: "erpnext_proposals.erpnext_proposals.utils.configurator.commercial_grade_query",
			filters: { company: frm.doc.company },
		}));

		// Reload attachments when server signals PDFs are ready (after_commit)
		frappe.realtime.on("erpnext_proposals_pdfs_attached", (data) => {
			if (frm.doctype === data.doctype && frm.docname === data.name) {
				frm.attachments.refresh();
				frm.reload_doc();
			}
		});

		// Al ACTIVAR la pestaña "Vista previa", re-renderizar desde el estado ACTUAL del formulario
		// (frm.doc.proposal_sections en orden idx). Así un arrastre en "Contenido de propuesta" se refleja
		// de inmediato al entrar a la pestaña, aún sin guardar. El nav-link nativo del Tab Break lleva
		// data-fieldname; binding delegado y namespaced (no se apila entre recargas). Sin hooks al drag.
		frm.$wrapper
			.off("click.proposalpreview")
			.on("click.proposalpreview", '.nav-link[data-fieldname="proposal_preview_tab"]', () =>
				render_proposal_preview(frm)
			);
	},

	// Reload after workflow transition so PDF attachments appear immediately
	after_workflow_action(frm) {
		if (frm.doc.proposal_group) {
			frm.reload_doc();
		}
	},

	// Issue #17: al cambiar el Frappe CRM Deal, autocompletar proposal_group en la Quotation nueva.
	crm_deal(frm) {
		autofill_proposal_group_from_crm_deal(frm);
	},

	// Al cambiar el Proposal Template: recalcular opciones de Sections opcionales y, si ya hay contenido
	// materializado, CONFIRMAR antes de sustituirlo (criterio de arquitectura: el cambio de Template NO
	// pierde silenciosamente las ediciones). Confirmar → regenerar desde la plantilla; cancelar → revertir
	// el Template anterior y conservar el contenido.
	proposal_template(frm) {
		refresh_optional_sections(frm);
		proposal_capture_notice(frm);
		prefill_proposal_title(frm);

		// Reversión en curso (evita re-disparar el handler al restaurar el valor previo).
		if (frm.__reverting_template) {
			frm.__reverting_template = false;
			frm.__prev_template = frm.doc.proposal_template;
			return;
		}

		const prev = frm.__prev_template;
		const now = frm.doc.proposal_template;
		const has_content = (frm.doc.proposal_sections || []).length > 0;

		// Inicialización silenciosa: documento nuevo, sin template previo, mismo valor, o sin contenido que
		// perder. El servidor materializa al guardar; no se pide confirmación.
		if (frm.is_new() || !prev || prev === now || !has_content) {
			frm.__prev_template = now;
			return;
		}

		// Cambio de Template con contenido existente → confirmación de sustitución.
		frappe.confirm(
			__(
				"Cambiar el Proposal Template reemplazará por completo el contenido actual de la pestaña 'Contenido de propuesta' por el de la nueva plantilla. Se perderán las ediciones y eliminaciones de secciones hechas en este documento. ¿Continuar?"
			),
			() => {
				// Confirmar: persistir el nuevo Template y regenerar el contenido desde la plantilla.
				frm.save().then(() => {
					frappe
						.call({
							method: "erpnext_proposals.erpnext_proposals.utils.quotation.regenerate_sections_from_template",
							args: { quotation: frm.doc.name },
							freeze: true,
							freeze_message: __("Regenerando contenido desde la plantilla…"),
						})
						.then(() => {
							frm.__prev_template = frm.doc.proposal_template;
							frm.reload_doc();
							frappe.show_alert({
								message: __("Contenido regenerado desde la plantilla."),
								indicator: "green",
							});
						});
				});
			},
			() => {
				// Cancelar: revertir el Template anterior y conservar el contenido tal cual.
				frm.__reverting_template = true;
				frm.set_value("proposal_template", prev);
				frappe.show_alert({
					message: __("Cambio de plantilla cancelado; se conservó el contenido."),
					indicator: "orange",
				});
			}
		);
	},

	// Asistencia de captura (A): actualizar el aviso al completar cada obligatorio de propuesta.
	proposal_group(frm) {
		proposal_capture_notice(frm);
	},

	proposal_cost_center(frm) {
		proposal_capture_notice(frm);
	},

	// Fase 2B: activar financiamiento → precargar el monto financiado con el costo de adquisición del CAPEX
	// y refrescar la visibilidad de la sección de financiamiento (disclosure según haya CAPEX).
	proposal_financing_enabled(frm) {
		if (frm.doc.proposal_financing_enabled && !frm.doc.proposal_financed_amount) {
			const capex = frm.__eco && frm.__eco.groups && frm.__eco.groups.CAPEX;
			if (capex && capex.external) frm.set_value("proposal_financed_amount", capex.external);
		}
		refresh_financing_ui(frm);
	},

	// El plazo contractual es el plazo único del financiamiento: al cambiarlo, refrescar la pista derivada.
	proposal_contract_term_months(frm) {
		refresh_financing_ui(frm);
	},

	refresh(frm) {
		// Issue #17: cubre las Quotations nuevas creadas desde Frappe CRM con crm_deal ya poblado.
		autofill_proposal_group_from_crm_deal(frm);

		// Asistencia de captura (A): aviso dinámico de obligatorios faltantes (se omite si están completos).
		proposal_capture_notice(frm);

		// Fase 2B: refrescar la UX de financiamiento CAPEX (disclosure de la sección según haya CAPEX).
		refresh_financing_ui(frm);

		// Rastrear el Template vigente para detectar cambios y permitir revertir (confirmación de cambio).
		frm.__prev_template = frm.doc.proposal_template;

		// Pestaña "Vista previa": render inicial desde las filas materializadas.
		render_proposal_preview(frm);

		// ADR-0041: el plazo contractual es DERIVADO (mayor compromiso efectivo de los componentes) y lo
		// calcula el servidor en cada guardado en Borrador → read-only en la GUI (el usuario no lo captura).
		frm.set_df_property("proposal_contract_term_months", "read_only", 1);

		// proposal_version and proposal_group are server-assigned — lock UI editing
		frm.set_df_property("proposal_version", "read_only", 1);
		if (frm.doc.proposal_version >= 1) {
			frm.set_df_property("proposal_group", "read_only", 1);
		}

		// Submitted proposals: hide Cancel button
		// Update Items: blocked in backend (before_update_after_submit). UI hide pending —
		// button origin unknown without runtime inspection; see TODO in PR.
		// Sales Order: left visible — Aprobada → SO is an accepted flow.
		if (frm.doc.docstatus === 1 && frm.doc.proposal_group) {
			frm.page.btn_secondary.hide();
		}

		if (frm.fields_dict.quotation_scope_items) {
			frm.fields_dict.quotation_scope_items.grid.get_field("scope_item").get_query = () => ({
				filters: { enabled: 1 },
			});
		}

		// Punto 4: el filtro de habilitación de `proposal_template` (enabled=1) y de `proposal_print_format`
		// (doc_type=Quotation, disabled=0) se declara de forma NATIVA en `link_filters` del Custom Field
		// (fixtures/custom_field.json) → se refleja en el filtro nativo del selector. Sin set_query en JS.

		// Sincronizar alcance desde catálogo: solo en Borrador (docstatus=0) — documento editable
		if (
			!frm.is_new() &&
			frm.doc.proposal_template &&
			frm.doc.docstatus === 0 &&
			frm.doc.workflow_state === "Borrador"
		) {
			// Acción manual: mismo aviso y misma lógica real de resync (centralizados).
			frm.add_custom_button(
				__("Sincronizar alcance desde catálogo"),
				() => confirm_and_resync(frm),
				__("Propuesta")
			);

			// Acción manual EXPLÍCITA para recuperar/agregar Scope Items faltantes desde los Items de la
			// cotización. Distinta del guardado (que nunca repuebla) y del resync (que nunca agrega).
			frm.add_custom_button(
				__("Agregar Scope Items desde Items"),
				() => {
					frappe
						.call({
							method: "erpnext_proposals.erpnext_proposals.utils.quotation.add_missing_scope_items_from_items",
							args: { quotation_name: frm.doc.name },
						})
						.then((r) => {
							const m = r.message || {};
							frappe.show_alert({
								message: __("Scope Items agregados: {0}.", [m.added || 0]),
								indicator: "green",
							});
							frm.reload_doc();
						});
				},
				__("Propuesta")
			);

			// Issue #55: agregar "paquetes de alcance" (Items organizativos no vendibles) a required_items.
			// Ayuda UX SEPARADA: el grid required_items conserva su doble propósito (hardware, licencias,
			// partners…); este diálogo solo filtra paquetes e inserta filas. La materialización de sus Scope
			// Items la hace el flujo normal al guardar (_generate_scope_items), sin mecanismo aparte.
			frm.add_custom_button(
				__("Agregar paquete de alcance"),
				() => open_scope_package_dialog(frm),
				__("Propuesta")
			);
		}

		// Punto 3: botón de BIBLIOTECA directamente en la tabla de secciones (grid nativo), donde el vendedor
		// edita el contenido — más visible que un botón agrupado. Copia un SNAPSHOT editable (título/
		// contenido/posición/salto de página) e INDEPENDIENTE del maestro (mismo modelo que la
		// materialización). Conserva la restricción de edición existente (solo Borrador). grid.add_custom_button
		// deduplica internamente por etiqueta.
		if (
			frm.doc.docstatus === 0 &&
			frm.doc.workflow_state === "Borrador" &&
			frm.fields_dict.proposal_sections
		) {
			frm.fields_dict.proposal_sections.grid.add_custom_button(
				__("Agregar desde biblioteca"),
				() => open_library_section_dialog(frm)
			);
		}

		// PDF buttons — available in all states (including Borrador for preview)
		if (!frm.is_new()) {
			// Acciones que RE-GENERAN una nueva representación desde el Print Format. Una vez que el
			// sistema generó y adjuntó el documento oficial correspondiente (comprobación REAL de los
			// adjuntos vía get_proposal_documents_status), se ocultan para evitar reimprimir/generar
			// accidentalmente una versión distinta tras formalizar la propuesta. Los botones de
			// descarga de abajo (acceso a lo YA generado) permanecen intactos.
			frappe.call({
				method: "erpnext_proposals.erpnext_proposals.utils.quotation.get_proposal_documents_status",
				args: { quotation: frm.doc.name },
				callback(r) {
					const st = r.message || {};

					if (!st.commercial) {
						frm.add_custom_button(
							__("Vista previa comercial"),
							() =>
								// Lectura: persiste ediciones pendientes y abre el PDF. NUNCA resync/rebuild de la narrativa.
								generate_pdf(frm, () => {
									frappe
										.call({
											method: "erpnext_proposals.erpnext_proposals.utils.print_format.get_effective_commercial_print_format",
											args: { quotation: frm.doc.name },
										})
										.then((r2) => {
											const fmt = r2.message || "Propuesta Comercial";
											const url = `/printview?doctype=Quotation&name=${encodeURIComponent(
												frm.doc.name
											)}&format=${encodeURIComponent(fmt)}&no_letterhead=0`;
											window.open(url, "_blank");
										});
								}),
							__("Propuesta")
						);
					}

					if (!st.rentabilidad) {
						frm.add_custom_button(
							__("Vista previa rentabilidad"),
							() =>
								generate_pdf(frm, () => {
									const url = `/printview?doctype=Quotation&name=${encodeURIComponent(
										frm.doc.name
									)}&format=Rentabilidad%20Estimada&no_letterhead=0`;
									window.open(url, "_blank");
								}),
							__("Propuesta")
						);
					}
				},
			});

			// Solo en Borrador: descargar un PDF de BORRADOR (no oficial) para revisión externa. Genera con
			// el renderer configurado en servidor (render_proposal_pdf, ADR-0015) y descarga con un nombre
			// prefijado "BORRADOR". NO adjunta, NO congela, NO cambia estado ni invoca el flujo formal: el
			// documento oficial se genera aparte al pasar a En Revisión. El filename lo pone el servidor.
			if (frm.doc.docstatus === 0 && frm.doc.workflow_state === "Borrador") {
				frm.add_custom_button(
					__("Descargar PDF comercial"),
					() =>
						// Lectura: persiste ediciones pendientes y genera el borrador. NUNCA resync/rebuild de la narrativa.
						generate_pdf(frm, () => {
							open_url_post(
								"/api/method/erpnext_proposals.erpnext_proposals.utils.print_format.download_commercial_draft_pdf",
								{ quotation: frm.doc.name }
							);
						}),
					__("Propuesta")
				);
				// Descargar PDF de la Rentabilidad Estimada (mismo render_proposal_pdf, PF interno).
				frm.add_custom_button(
					__("Descargar PDF rentabilidad"),
					() =>
						generate_pdf(frm, () => {
							open_url_post(
								"/api/method/erpnext_proposals.erpnext_proposals.utils.print_format.download_rentabilidad_draft_pdf",
								{ quotation: frm.doc.name }
							);
						}),
					__("Propuesta")
				);
			}

			// Solo en Borrador: generar/descargar el SOW (otra representación del mismo contenido). Mismo
			// mecanismo que el borrador comercial (render_proposal_pdf), variando solo el Print Format SOW.
			// Solo se muestra si la plantilla configura un Print Format de SOW.
			if (frm.doc.docstatus === 0 && frm.doc.workflow_state === "Borrador") {
				frappe
					.call({
						method: "erpnext_proposals.erpnext_proposals.utils.print_format.get_effective_sow_print_format",
						args: { quotation: frm.doc.name },
					})
					.then((r) => {
						if (r.message) {
							const sowFmt = r.message;
							// Vista previa SOW → HTML (mismo /printview que el comercial, con el PF SOW).
							frm.add_custom_button(
								__("Vista previa SOW"),
								() =>
									generate_pdf(frm, () => {
										const url = `/printview?doctype=Quotation&name=${encodeURIComponent(
											frm.doc.name
										)}&format=${encodeURIComponent(sowFmt)}&no_letterhead=0`;
										window.open(url, "_blank");
									}),
								__("Propuesta")
							);
							// Descargar PDF SOW → PDF (mismo render_proposal_pdf que el comercial).
							frm.add_custom_button(
								__("Descargar PDF SOW"),
								() =>
									generate_pdf(frm, () => {
										open_url_post(
											"/api/method/erpnext_proposals.erpnext_proposals.utils.print_format.download_sow_draft_pdf",
											{ quotation: frm.doc.name }
										);
									}),
								__("Propuesta")
							);
						}
					});
			}

			// Mostrar el Print Format comercial efectivo que se usará.
			frappe
				.call({
					method: "erpnext_proposals.erpnext_proposals.utils.print_format.get_effective_commercial_print_format",
					args: { quotation: frm.doc.name },
				})
				.then((r) => {
					if (r.message && frm.get_field("proposal_print_format")) {
						frm.set_df_property(
							"proposal_print_format",
							"description",
							__("Formato efectivo actual: {0}", [r.message])
						);
					}
				});

			// Show attached PDFs if they exist
			frappe.call({
				method: "frappe.client.get_list",
				args: {
					doctype: "File",
					filters: {
						attached_to_doctype: "Quotation",
						attached_to_name: frm.doc.name,
						file_name: ["like", "%.pdf"],
					},
					fields: ["file_name", "file_url"],
					limit: 10,
				},
				callback(r) {
					if (r.message && r.message.length) {
						r.message.forEach((f) => {
							frm.add_custom_button(
								__("↓ {0}", [f.file_name]),
								() => window.open(f.file_url),
								__("Propuesta")
							);
						});
					}
				},
			});
		}

		// Button: Nueva versión — submitted + Rechazada + not yet superseded
		if (
			frm.doc.docstatus === 1 &&
			frm.doc.workflow_state === "Rechazada" &&
			frm.doc.proposal_group &&
			!frm.doc.superseded_by_proposal
		) {
			frm.add_custom_button(
				__("Crear nueva versión"),
				() => {
					const fields = [
						{
							// Consulta (solo lectura) del MOTIVO DEL RECHAZO ya registrado en esta propuesta
							// rechazada; no se vuelve a pedir. El autor documenta los cambios en el resumen.
							fieldname: "rejection_reason_display",
							label: __("Motivo del rechazo"),
							fieldtype: "Small Text",
							read_only: 1,
							default:
								frm.doc.proposal_revision_reason || __("(sin motivo registrado)"),
						},
						{
							fieldname: "summary",
							label: __("Resumen de cambios"),
							fieldtype: "Small Text",
						},
					];
					frappe.prompt(
						fields,
						({ summary }) => {
							frappe.call({
								method: "erpnext_proposals.erpnext_proposals.utils.proposal_versioning.create_new_proposal_version",
								args: {
									quotation_name: frm.doc.name,
									summary: summary || "",
								},
								freeze: true,
								freeze_message: __("Creando nueva versión…"),
								callback(r) {
									if (r.message) {
										frappe.set_route("Form", "Quotation", r.message);
									}
								},
							});
						},
						__("Nueva versión de propuesta"),
						__("Crear versión")
					);
				},
				__("Propuesta")
			);
		}

		// Estados en los que la propuesta ya fue aceptada por el cliente y procede crear Project. ÚNICA
		// fuente en el JS; debe coincidir con el guard de Python (`assert_can_create_project`) — lo verifica
		// test_js_project_states_match_python_guard.
		const _projectStates = ["Ganada"];
		// Navegación: si el Project ya existe (p. ej. creado automáticamente al pasar a «Ganada»),
		// mostrar SIEMPRE un acceso directo al Project — independientemente de que haya Scope Items
		// (una propuesta de puro licenciamiento válida tiene 0 QSI; ver ADR-0026). Muestra el NOMBRE
		// descriptivo del Project, no solo el id PROJ-####.
		if (frm.doc.docstatus === 1 && frm.doc.proposal_project) {
			show_project_link(frm);
		} else if (
			// Crear: Ganada + template, con algún programa que generar (≥1 Item vendido o ≥1 QSI
			// ejecutable). Sin QSI pero con Items vendidos sigue siendo válido (ADR-0025/0026).
			frm.doc.docstatus === 1 &&
			_projectStates.includes(frm.doc.workflow_state) &&
			frm.doc.proposal_template &&
			((frm.doc.quotation_scope_items && frm.doc.quotation_scope_items.length > 0) ||
				(frm.doc.items && frm.doc.items.length > 0))
		) {
			frm.add_custom_button(
				__("Crear Proyecto desde Propuesta"),
				() => {
					frappe.confirm(__("¿Crear Proyecto y Tasks desde esta propuesta?"), () => {
						frappe.call({
							method: "erpnext_proposals.erpnext_proposals.utils.project.create_project_from_quotation",
							args: { quotation_name: frm.doc.name },
							callback(r) {
								if (r.message) {
									const { project, project_name, tasks_created, tasks_skipped } =
										r.message;
									frappe.msgprint(
										__("Proyecto: {0}<br>Tasks nuevas: {1} | Omitidas: {2}", [
											`<a href="/app/project/${project}">${
												project_name || project
											}</a>`,
											tasks_created,
											tasks_skipped,
										])
									);
									frm.reload_doc();
								}
							},
						});
					});
				},
				__("Propuesta")
			);
			// Ganada y aún sin vínculo (Project creándose en background): sondeo breve que, al aparecer
			// `proposal_project`, hace `reload_doc()` una vez → el menú pasa a «Ver Proyecto» sin refresco manual.
			poll_proposal_project_link(frm);
		}

		// Selector de secciones opcionales (Table MultiSelect). Va AL FINAL y PROTEGIDO: un fallo aquí
		// nunca debe impedir construir el grupo `Propuesta`. (Regresión previa: set_query con forma de
		// child table lanzaba TypeError en un Table MultiSelect y abortaba todo el refresh.)
		try {
			// Table MultiSelect (ControlLink) → forma 2-arg de set_query, NO la de child table (.grid).
			frm.set_query("proposal_optional_sections", () => ({
				filters: [["name", "in", frm._optional_sections || []]],
			}));
			refresh_optional_sections(frm);
		} catch (e) {
			console.error("proposal_optional_sections selector error:", e);
		}

		// Campo Link `proposal_print_format`: la elegibilidad (doc_type=Quotation, disabled=0) se declara
		// de forma NATIVA en `link_filters` del Custom Field → se refleja en el filtro nativo del selector.
		// La validación de servidor y el aviso de referencia obsoleta siguen vigentes (warn_if_obsolete).
	},
});

// ─────────────────────────────────────────────────────────────────────────────
// Composer de Email (envío de propuestas) — ajustes SOLO para Quotations de propuesta.
//
// Se parchea el prototipo de frappe.views.CommunicationComposer SIN modificar Frappe core.
// Todos los overrides delegan primero en el método original y luego actúan únicamente cuando
// `is_proposal_composer()` es verdadero (Quotation con campos de propuesta). Para el resto de
// documentos/DocTypes el comportamiento nativo queda intacto.
//
// Problemas corregidos en Frappe v16 (apps/frappe/.../views/communication.js):
//   A. check_email_template_html(): si el Email Template tiene use_html=1, el composer solo MUESTRA
//      la casilla "Use HTML" pero NO la activa → el HTML del template se inserta en el editor Quill
//      (fieldname "content") y se degrada. Aquí además ACTIVAMOS use_html y movemos el contenido
//      actual (incluida la firma nativa ya agregada) al editor HTML (fieldname "html_content").
//   B. setup_email()/form.js abren el composer con attach_document_print=true → en Quotation puede
//      adjuntar el Print Format "Standard" (interno). Aquí lo iniciamos DESMARCADO y, cuando el
//      usuario lo active manualmente, preseleccionamos el formato de propuesta válido (efectivo →
//      configurado) en lugar de "Standard"/primer formato.
// La firma (C) NO se reimplementa: sigue viniendo del mecanismo nativo (User.email_signature o, en su
// defecto, Email Account.signature con add_signature=1). Solo se garantiza que el modo HTML no la pierda.
(function patch_communication_composer_for_proposals() {
	const CC = frappe.views && frappe.views.CommunicationComposer;
	if (!CC || CC.prototype.__erpnext_proposals_patched) return;
	CC.prototype.__erpnext_proposals_patched = true;

	// Una Quotation "manejada por erpnext_proposals": tiene template o algún formato de propuesta.
	function is_proposal_composer(self) {
		const doc = self && self.frm && self.frm.doc;
		return !!(
			doc &&
			self.frm.doctype === "Quotation" &&
			(doc.proposal_template ||
				doc.proposal_effective_print_format ||
				doc.proposal_print_format)
		);
	}

	// Formato de propuesta a usar si el usuario adjunta el print: efectivo → configurado.
	// Se valida que exista y corresponda a Quotation (vía la lista de formatos de la meta).
	function proposal_print_format(self) {
		const doc = self.frm.doc;
		const valid = frappe.meta.get_print_formats("Quotation") || [];
		for (const candidate of [doc.proposal_effective_print_format, doc.proposal_print_format]) {
			if (candidate && valid.indexOf(candidate) !== -1) {
				return candidate;
			}
		}
		return null;
	}

	// A. Email Template con use_html=1 → activar "Use HTML" automáticamente y preservar contenido/firma.
	const _check_email_template_html = CC.prototype.check_email_template_html;
	CC.prototype.check_email_template_html = async function (email_template) {
		await _check_email_template_html.call(this, email_template);
		if (!is_proposal_composer(this) || !email_template) return;

		const r = await frappe.db.get_value("Email Template", email_template, "use_html");
		if (!(r && r.message && r.message.use_html === 1)) return;

		const use_html_field = this.dialog.fields_dict.use_html;
		use_html_field.toggle(true); // mantener visible (el nativo ya lo mostró)

		if (!this.dialog.get_value("use_html")) {
			// Contenido actual (Quill) — incluye la firma nativa ya agregada por set_content().
			const current = this.dialog.get_value("content") || "";
			await this.dialog.set_value("use_html", 1); // activar el valor real, no solo mostrar
			// on_use_html_toggle nativo solo mueve el contenido ante un evento DOM real; al fijar el
			// valor por código, movemos nosotros el contenido al editor HTML si aún está vacío.
			if (!this.dialog.get_value("html_content") && current) {
				await this.dialog.set_value("html_content", current);
			}
		}
	};

	// B. Attach Document Print: iniciar DESMARCADO en propuestas y preseleccionar el formato de propuesta.
	const _setup_print = CC.prototype.setup_print;
	CC.prototype.setup_print = function () {
		_setup_print.call(this);
		if (!is_proposal_composer(this)) return;

		const fields = this.dialog.fields_dict;
		// form.js abre el composer con attach_document_print=true; setup_email() lo auto-marca después
		// de este método. Al ponerlo en 0 aquí, ese auto-marcado no ocurre y arranca OFF.
		this.attach_document_print = 0;
		fields.attach_document_print.set_input(0);
		$(fields.select_print_format.wrapper).toggle(false);

		// Preseleccionar el formato de propuesta (para cuando el usuario active el checkbox
		// manualmente); si no hay uno válido, se conserva el valor nativo (no se fuerza "Standard").
		const fmt = proposal_print_format(this);
		if (fmt) {
			$(fields.select_print_format.input).val(fmt);
			if (typeof this.guess_language === "function") {
				this.guess_language();
			}
		}
	};
})();

// ─────────────────────────── Financiamiento CAPEX — UX (Fase 2B) ───────────────────────────
// La pestaña "Evaluación Económica" fue retirada: el reporte de lectura/aprobación es el PDF
// «Rentabilidad» (Print Format), que consume get_economic_evaluation. En el cliente solo permanece la UX
// del financiamiento: mostrar la sección solo si la propuesta contiene CAPEX y precargar el monto financiado.
// No se renderiza ninguna memoria en la Quotation (get_economic_evaluation sigue siendo la fuente única).
function refresh_financing_ui(frm) {
	if (!frm.doc.proposal_template || frm.is_new()) return;
	frappe.call({
		method: "erpnext_proposals.erpnext_proposals.utils.economic_calendar.get_economic_evaluation",
		args: { quotation_name: frm.doc.name },
		callback: (r) => {
			if (r && r.message) {
				frm.__eco = r.message;
				apply_financing_disclosure(frm, r.message);
			}
		},
	});
}

// Fase 2B — Progressive disclosure del bloque de financiamiento:
// el disclosure es a nivel de CAMPOS, nunca de Section Break. Regla de diseño: NINGÚN Section Break de la
// pestaña Propuesta se oculta dinámicamente (ocultar un Section Break arrastra todo lo que le sigue hasta el
// próximo break — origen del bug que ocultaba Scope Items / Required Items). El encabezado "Financiamiento
// CAPEX" queda SIEMPRE visible; sin CAPEX solo se ocultan sus campos internos.
function apply_financing_disclosure(frm, ev) {
	const has_capex = !!(ev && ev.groups && ev.groups.CAPEX && ev.groups.CAPEX.count > 0);
	// Solo campos individuales — NUNCA `proposal_financing_section`. Con CAPEX se muestra
	// `proposal_financing_enabled`; los montos/tasas siguen respetando su `depends_on: financing_enabled`.
	const fields = [
		"proposal_financing_enabled",
		"proposal_financed_amount",
		"proposal_financing_annual_cost_rate",
		"proposal_financing_fees_amount",
	];
	fields.forEach((f) => frm.toggle_display(f, has_capex));
	// El financiamiento usa el plazo contractual único (proposal_contract_term_months). No hay input de plazo
	// financiero: se muestra el plazo DERIVADO como pista read-only en la sección.
	const term = cint(frm.doc.proposal_contract_term_months);
	const hint =
		term > 0
			? __("Plazo: {0} meses (plazo contractual)", [term])
			: __("El financiamiento requiere un plazo contractual (meses) mayor que 0.");
	frm.set_df_property("proposal_financing_section", "description", hint);
	// Si desaparece el CAPEX y el financiamiento quedó activo, apagarlo para no arrastrar costo huérfano.
	if (!has_capex && frm.doc.proposal_financing_enabled) {
		frm.set_value("proposal_financing_enabled", 0);
	}
}

// ─────────────────────────── Biblioteca de secciones — Punto 3 ───────────────────────────
// Diálogo de ayuda para incorporar una Proposal Section HABILITADA al contenido narrativo de la
// propuesta (`proposal_sections`). Copia un SNAPSHOT (título + contenido efectivos) a una fila propia de
// la Quotation: desde ese momento es dato de la Quotation (editable en «Contenido de propuesta»:
// título/contenido/posición/salto de página) e INDEPENDIENTE del maestro — cambios posteriores en la
// Section maestra NO se propagan (mismo modelo que la materialización desde Template). Usa componentes
// NATIVOS (Link + Check); no crea un editor propio. La `sequence` por defecto ubica la sección en el
// bloque narrativo (antes de la frontera de Inversión en 500); el vendedor puede ajustarla luego.
function open_library_section_dialog(frm) {
	const d = new frappe.ui.Dialog({
		title: __("Agregar sección de biblioteca"),
		fields: [
			{
				fieldname: "proposal_section",
				fieldtype: "Link",
				options: "Proposal Section",
				label: __("Sección de biblioteca"),
				reqd: 1,
				description: __(
					"Solo secciones habilitadas. Se copia una versión editable; el maestro no se modifica."
				),
				get_query: () => ({ filters: { enabled: 1 } }),
			},
			{
				fieldname: "page_break_before",
				fieldtype: "Check",
				label: __("Salto de página antes"),
			},
		],
		primary_action_label: __("Agregar"),
		primary_action: (values) => {
			const section = values.proposal_section;
			if (!section) return;
			frappe.db
				.get_value("Proposal Section", section, [
					"title",
					"section_name",
					"content",
					"is_executive_summary",
				])
				.then((r) => {
					const s = (r && r.message) || {};
					if (!s.content) {
						frappe.show_alert({
							message: __("La sección '{0}' no tiene contenido.", [section]),
							indicator: "orange",
						});
						return;
					}
					const rows = frm.doc.proposal_sections || [];
					// Ubicar en el bloque narrativo: justo después de la última sección antes de la
					// frontera de Inversión (sequence 500). Clamp por debajo de 500. El usuario puede ajustar.
					const narrative_max = rows
						.map((x) => x.sequence || 0)
						.filter((n) => n < 500)
						.reduce((m, n) => Math.max(m, n), 0);
					const next_seq = Math.min(narrative_max + 10, 490);
					frm.add_child("proposal_sections", {
						proposal_section: section,
						title: s.title || s.section_name || section,
						content: s.content,
						hide_title: 0,
						page_break_before: values.page_break_before ? 1 : 0,
						sequence: next_seq,
						is_executive_summary: 0,
					});
					frm.refresh_field("proposal_sections");
					d.hide();
					frappe.show_alert({
						message: __(
							"Sección agregada. Edítala en «Contenido de propuesta» y guarda."
						),
						indicator: "green",
					});
				});
		},
	});
	d.show();
}

// ─────────────────────────── Paquetes de alcance — UX (issue #55) ───────────────────────────
// Diálogo de ayuda para agregar Items-paquete (no vendibles, no comprables, con Scope Items) a
// `required_items`. NO crea otro mecanismo de materialización ni toca el query general del grid: solo
// filtra paquetes (scope_package_query), muestra un preview simple de sus Scope Items y agrega filas
// (dedup contra las ya presentes). Al cerrar, si hubo cambios, guarda una vez → el flujo normal
// (_generate_scope_items) materializa los Quotation Scope Item como `source_type="required"`.
function open_scope_package_dialog(frm) {
	let dirty = false;
	const present = () =>
		new Set((frm.doc.required_items || []).map((r) => r.item).filter(Boolean));

	const d = new frappe.ui.Dialog({
		title: __("Agregar paquete de alcance"),
		fields: [
			{
				fieldname: "package",
				fieldtype: "Link",
				options: "Item",
				label: __("Paquete de alcance"),
				description: __(
					"Items organizativos no vendibles con Scope Items. No crean línea comercial."
				),
				get_query: () => ({
					query: "erpnext_proposals.erpnext_proposals.utils.scope_item_links.scope_package_query",
				}),
			},
			{ fieldname: "preview", fieldtype: "HTML" },
		],
		primary_action_label: __("Agregar"),
		primary_action: () => {
			const pkg = d.get_value("package");
			if (!pkg) return;
			if (present().has(pkg)) {
				frappe.show_alert({
					message: __("El paquete '{0}' ya está en Items requeridos.", [pkg]),
					indicator: "orange",
				});
				return;
			}
			frm.add_child("required_items", { item: pkg, qty: 1 });
			frm.refresh_field("required_items");
			dirty = true;
			frappe.show_alert({
				message: __("Paquete agregado: {0}.", [pkg]),
				indicator: "green",
			});
			d.set_value("package", "");
			d.fields_dict.preview.$wrapper.empty();
		},
		secondary_action_label: __("Guardar y cerrar"),
		secondary_action: () => {
			if (dirty) frm.save().then(() => d.hide());
			else d.hide();
		},
	});

	// Preview simple de los Scope Items del paquete elegido (solo lectura).
	d.fields_dict.package.df.onchange = () => {
		const pkg = d.get_value("package");
		const $w = d.fields_dict.preview.$wrapper.empty();
		if (!pkg) return;
		frappe.call({
			method: "erpnext_proposals.erpnext_proposals.utils.scope_item_links.get_scope_package_scope_items",
			args: { item: pkg },
			callback: (r) => {
				const rows = r.message || [];
				if (!rows.length) {
					$w.html(
						`<div class="text-muted small">${__("Sin Scope Items habilitados.")}</div>`
					);
					return;
				}
				const items = rows
					.map((s) => `<li>${frappe.utils.escape_html(s.title || s.code)}</li>`)
					.join("");
				$w.html(
					`<div class="small" style="margin-top:4px"><b>${__(
						"Scope Items"
					)}</b><ul style="margin:4px 0 0 16px">${items}</ul></div>`
				);
			},
		});
	};

	d.show();
}

// ── Título comercial sugerido — prellenado visible (ADR-0035) ──────────────────
// Prellena `proposal_title` DURANTE la captura (set-if-empty-o-auto): nunca pisa un título que el
// usuario escribió/editó; solo actualiza mientras el valor siga siendo el que nosotros sugerimos
// (`frm._auto_proposal_title`). No asigna nada hasta que haya señal (artículos o plantilla) → evita
// el genérico prematuro. La taxonomía Item Group→título la aporta otra app vía hook (Opción II); aquí
// solo se consume el resultado del resolutor server-side (fuente única de la lógica).
function prefill_proposal_title(frm) {
	if (frm.doc.docstatus !== 0) return;
	const current = (frm.doc.proposal_title || "").trim();
	// Respeta lo capturado/editado: solo sigue si está vacío o si el valor actual es el último auto-sugerido.
	if (current && current !== (frm._auto_proposal_title || "")) return;
	const item_codes = (frm.doc.items || []).map((r) => r.item_code).filter(Boolean);
	if (!item_codes.length && !frm.doc.proposal_template) return; // sin señal → no prellenar
	frappe
		.xcall(
			"erpnext_proposals.erpnext_proposals.utils.quotation.suggest_proposal_title_for_form",
			{
				item_codes: JSON.stringify(item_codes),
				proposal_template: frm.doc.proposal_template || null,
			}
		)
		.then((title) => {
			if (!title) return;
			const now = (frm.doc.proposal_title || "").trim();
			if (now && now !== (frm._auto_proposal_title || "")) return; // el usuario escribió mientras tanto
			frm._auto_proposal_title = title;
			frm.set_value("proposal_title", title);
		});
}

// Dispara el prellenado al cambiar los artículos (selección de item_code o baja de líneas).
frappe.ui.form.on("Quotation Item", {
	item_code(frm) {
		prefill_proposal_title(frm);
	},
});

frappe.ui.form.on("Quotation", {
	items_remove(frm) {
		prefill_proposal_title(frm);
	},
});

// ── Resumen económico compacto en el formulario (Acuerdo 07 / ADR-0036) ────────
// Sección <details> COLAPSADA por defecto, insertada ARRIBA de la tabla de productos (primera pestaña).
// Reutiliza el motor económico (endpoint get_economic_summary); respeta el permiso de rentabilidad (si
// no está permitido, no se muestra). NO persiste nada. El motor lee el estado GUARDADO → si el formulario
// tiene cambios sin guardar se muestra un aviso para evitar presentar información desactualizada.
function _fmt_money(v, cur) {
	return format_currency(flt(v), cur);
}

function _ep_econ_block(title, rows) {
	const body = rows
		.map(
			(r) =>
				`<tr><td style="color:var(--text-muted)">${r[0]}</td>` +
				`<td style="text-align:right"><b>${r[1]}</b></td>` +
				(r[2] != null
					? `<td style="text-align:right;color:var(--text-muted)">${r[2]}</td>`
					: "<td></td>") +
				`</tr>`
		)
		.join("");
	return (
		`<div style="flex:1;min-width:210px"><div style="font-weight:600;margin-bottom:4px">${title}</div>` +
		`<table class="table table-bordered" style="margin:0;font-size:12px"><tbody>${body}</tbody></table></div>`
	);
}

function render_economic_summary(frm) {
	const grid = frm.fields_dict.items && frm.fields_dict.items.$wrapper;
	if (!grid) return;
	const cleanup = () => grid.parent().find(".ep-econ-summary").remove();
	if (frm.is_new() || !frm.doc.name) {
		cleanup();
		return;
	}
	frappe.call({
		method: "erpnext_proposals.erpnext_proposals.utils.economic_summary.get_economic_summary",
		args: { quotation: frm.doc.name },
		callback(r) {
			cleanup();
			const s = r.message;
			if (!s || !s.permitted) return; // sin permiso de rentabilidad → no se muestra
			const cur = s.currency;
			const na = __("No aplicable");
			const pct = (v) => flt(v).toFixed(1) + "%";
			const resumen = _ep_econ_block(__("Resumen económico"), [
				[__("Venta contractual"), _fmt_money(s.resumen.venta_contractual, cur)],
				[__("Costo integrado"), _fmt_money(s.resumen.costo_integrado, cur)],
				[__("Utilidad estimada"), _fmt_money(s.resumen.utilidad, cur)],
				[__("Margen"), pct(s.resumen.margen_pct)],
			]);
			const c = s.composicion_costo;
			const costo = _ep_econ_block(__("Composición del costo"), [
				[__("Mano de obra"), _fmt_money(c.mano_obra.amount, cur), pct(c.mano_obra.pct)],
				[
					__("Compras externas"),
					_fmt_money(c.compras_externas.amount, cur),
					pct(c.compras_externas.pct),
				],
				[__("Total"), _fmt_money(c.total, cur), "100%"],
			]);
			const sv = s.servicios;
			const incompleto = sv.costo_especialistas_incompleto
				? " ⚠️ " +
				  __("incompleto: {0} actividad(es) sin tarifa", [sv.actividades_sin_tarifa])
				: "";
			const comercial = _ep_econ_block(__("Comercial (facturable)"), [
				[__("Horas comercializadas"), flt(sv.horas_comercializadas).toFixed(1)],
				[
					__("Precio prom./hora"),
					sv.precio_promedio_hora_comercializada == null
						? na
						: _fmt_money(sv.precio_promedio_hora_comercializada, cur),
				],
				[
					__("Costo prom./hora especialistas") + incompleto,
					sv.costo_promedio_hora_especialistas == null
						? na
						: _fmt_money(sv.costo_promedio_hora_especialistas, cur),
				],
			]);
			const soporte = _ep_econ_block(__("Soporte (no facturable)"), [
				[__("Horas de soporte"), flt(sv.horas_soporte).toFixed(1)],
				[
					__("Costo prom./hora de soporte"),
					sv.costo_promedio_hora_soporte == null
						? na
						: _fmt_money(sv.costo_promedio_hora_soporte, cur),
				],
			]);
			const ejecucion = _ep_econ_block(__("Mano de obra (ejecución)"), [
				[__("Horas totales de ejecución"), flt(sv.horas_totales_ejecucion).toFixed(1)],
				[__("Costo total mano de obra"), _fmt_money(sv.costo_total_mano_obra, cur)],
				[
					__("Costo prom./hora de ejecución"),
					sv.costo_promedio_hora_ejecucion == null
						? na
						: _fmt_money(sv.costo_promedio_hora_ejecucion, cur),
				],
			]);
			const dirty = frm.is_dirty()
				? `<div style="color:var(--yellow-600,#b7791f);font-size:11px;margin-top:4px">${__(
						"Hay cambios sin guardar — guarda para recalcular el resumen."
				  )}</div>`
				: "";
			const html =
				`<details class="ep-econ-summary" style="margin:8px 0;border:1px solid var(--border-color,#d1d8dd);border-radius:6px;padding:6px 10px">` +
				`<summary style="cursor:pointer;font-weight:600">${__(
					"Resumen económico"
				)}</summary>` +
				`<div style="display:flex;gap:12px;flex-wrap:wrap;margin-top:8px">${resumen}${costo}${comercial}${soporte}${ejecucion}</div>` +
				dirty +
				`</details>`;
			$(html).insertBefore(grid);
		},
	});
}

frappe.ui.form.on("Quotation", {
	refresh(frm) {
		render_economic_summary(frm);
	},
});

// Al cambiar artículos, re-render (actualiza el aviso de "sin guardar"; tras guardar muestra cifras frescas).
frappe.ui.form.on("Quotation Item", {
	items_remove(frm) {
		render_economic_summary(frm);
	},
	item_code(frm) {
		render_economic_summary(frm);
	},
	qty(frm) {
		render_economic_summary(frm);
	},
	rate(frm) {
		render_economic_summary(frm);
	},
});

// ── Rechazo con captura OBLIGATORIA del motivo (ADR-0037) ──────────────────────
// `before_workflow_action` es JS-only (v16). Para las acciones de rechazo interceptamos: Frappe YA
// congeló la pantalla antes del trigger y solo descongela si se aplica la transición nativa; por eso
// aquí descongelamos, pedimos el motivo (obligatorio) y ejecutamos `reject_proposal` (que registra el
// motivo y aplica la transición de forma ATÓMICA en el servidor), y devolvemos una promesa pendiente
// para NO disparar además la transición nativa (evita doble). El guard server-side exige el motivo igual.
const _REJECT_ACTIONS = ["Rechazar", "Rechazar por Cliente"];
frappe.ui.form.on("Quotation", {
	before_workflow_action(frm) {
		const action = frm.selected_workflow_action;
		if (!_REJECT_ACTIONS.includes(action)) return; // otras acciones: flujo nativo normal
		frappe.dom.unfreeze(); // deshacer el freeze que Frappe aplicó antes del trigger
		frappe.prompt(
			[
				{
					fieldname: "reason",
					label: __("Motivo del rechazo"),
					fieldtype: "Small Text",
					reqd: 1,
				},
			],
			({ reason }) => {
				frappe
					.call({
						method: "erpnext_proposals.erpnext_proposals.utils.proposal_rejection.reject_proposal",
						args: { quotation: frm.doc.name, reason, action },
						freeze: true,
						freeze_message: __("Rechazando…"),
					})
					.then((r) => {
						if (r.message) {
							frappe.show_alert({
								message: __("Propuesta rechazada"),
								indicator: "orange",
							});
							frm.reload_doc();
						}
					});
			},
			__("Rechazar propuesta"),
			__("Rechazar")
		);
		// Promesa pendiente: la transición NATIVA no se aplica (la hace reject_proposal). Si el usuario
		// cancela el diálogo, no ocurre ninguna transición y la pantalla ya quedó descongelada.
		return new Promise(() => {});
	},
});

// ADR-0040 Bloque 2 — Aprovisionamiento: accesos del comprador desde la propuesta GANADA. Reutilizan
// documentos nativos (abre la Material Request NATIVA para revisar/formalizar) + una vista de plan. Sin
// pantallas ni asistentes propios. Handler adicional (Frappe fusiona los handlers del mismo doctype).
frappe.ui.form.on("Quotation", {
	refresh(frm) {
		if (
			frm.doc.docstatus !== 1 ||
			frm.doc.workflow_state !== "Ganada" ||
			!frm.doc.proposal_project
		) {
			return;
		}
		frm.add_custom_button(
			__("Plan de compras"),
			() => {
				frappe
					.call({
						method: "erpnext_proposals.erpnext_proposals.utils.purchasing.plan_procurement",
						args: { quotation: frm.doc.name },
					})
					.then((r) => erpnext_proposals_show_plan(r.message));
			},
			__("Aprovisionamiento")
		);
		// ADR-0040 (corrección 2026-12): Material Request RETIRADO del flujo operativo. El aprovisionamiento
		// (productos vendidos comprables + insumos externos) se genera como Orden de Compra NATIVA desde el
		// menú «Aprovisionamiento» de la ORDEN DE VENTA (ver sales_order.js). `make_material_request` se
		// conserva como mecanismo histórico (no se cablea ningún botón).
	},
});

function erpnext_proposals_show_plan(plan) {
	if (!plan || !(plan.groups || []).length) {
		frappe.msgprint(__("La propuesta no tiene componentes externos por aprovisionar."));
		return;
	}
	const fmt = (v) => format_currency(v);
	const rows = plan.groups
		.map((g) => {
			const items = (g.rows || [])
				.map(
					(r) =>
						`${frappe.utils.escape_html(r.item)} ×${r.qty}${
							r.already_requested ? " ✓" : ""
						}`
				)
				.join("<br>");
			const rec = g.recurring
				? `${g.frequency || __("recurrente")} · ${g.commitment_months} ${__("meses")}`
				: __("única");
			return (
				`<tr><td>${frappe.utils.escape_html(g.supplier || __("(sin proveedor)"))}</td>` +
				`<td>${g.currency || ""}</td><td>${rec}</td><td>${items}</td>` +
				`<td class="text-right">${fmt(g.committed_cost)}</td></tr>`
			);
		})
		.join("");
	frappe.msgprint({
		title: __("Plan de compras (agrupado por condiciones)"),
		indicator: "blue",
		message:
			`<table class="table table-bordered"><thead><tr><th>${__("Proveedor")}</th><th>${__(
				"Moneda"
			)}</th>` +
			`<th>${__("Recurrencia")}</th><th>${__("Componentes")}</th>` +
			`<th class="text-right">${__(
				"Comprometido"
			)}</th></tr></thead><tbody>${rows}</tbody></table>` +
			`<p class="text-muted">${__("Total comprometido")}: ${fmt(plan.total_committed)}. ` +
			`${__(
				"Genere el requerimiento de compra para crear la Material Request nativa."
			)}</p>`,
	});
}

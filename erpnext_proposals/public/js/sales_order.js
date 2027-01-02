// Prefill de propuesta en la Sales Order (UX): cuando la OV se crea desde una Quotation de propuesta
// (los renglones traen `prevdoc_docname`), muestra `project` y `cost_center` en el BORRADOR de inmediato,
// sin esperar al guardado. El servidor sigue siendo la fuente de verdad: `_sync_project_from_quotation`
// (hook `validate`) los persiste al guardar; este script solo adelanta la visibilidad en el formulario.
// Solo rellena campos VACÍOS: nunca sobreescribe una elección explícita del usuario.
frappe.ui.form.on("Sales Order", {
	refresh(frm) {
		_prefill_from_proposal(frm);
	},
	onload_post_render(frm) {
		_prefill_from_proposal(frm);
	},
});

function _prefill_from_proposal(frm) {
	// Solo en borrador (docstatus 0): tras submit el estado es inmutable.
	if (frm.doc.docstatus !== 0) {
		return;
	}
	const source_row = (frm.doc.items || []).find((d) => d.prevdoc_docname);
	if (!source_row) {
		return; // OV no creada desde una Quotation → nada que heredar.
	}
	const lines_missing = (frm.doc.items || []).some((d) => !d.cost_center);
	// Nada pendiente → evitar refetch y no ensuciar el formulario.
	if (frm.doc.project && frm.doc.cost_center && !lines_missing) {
		return;
	}
	frappe.db
		.get_value("Quotation", source_row.prevdoc_docname, [
			"proposal_project",
			"proposal_cost_center",
		])
		.then((r) => {
			const v = (r && r.message) || {};
			if (!v.proposal_project && !v.proposal_cost_center) {
				return; // La Quotation no es una propuesta con estos campos.
			}
			if (v.proposal_project && !frm.doc.project) {
				frm.set_value("project", v.proposal_project);
			}
			if (v.proposal_cost_center) {
				if (!frm.doc.cost_center) {
					frm.set_value("cost_center", v.proposal_cost_center);
				}
				(frm.doc.items || []).forEach((d) => {
					if (!d.cost_center) {
						frappe.model.set_value(
							d.doctype,
							d.name,
							"cost_center",
							v.proposal_cost_center
						);
					}
				});
			}
		});
}

// ADR-0040 (Alternativa B) — Recurrencia de ventas por Auto Repeat NATIVO. El botón prepara la(s) FACTURA(S)
// INICIAL(ES) (periodo 0) con los importes del motor económico y por el mapeo nativo OV→SI, UNA POR FRECUENCIA
// (el Auto Repeat nativo tiene una sola cadencia) e idempotente. El operador las formaliza y configura un Auto
// Repeat nativo en cada una (el hook `on_recurring` conserva sales_order/so_detail y el último periodo absorbe
// el redondeo). Proposals no genera los periodos siguientes. No se añaden botones nuevos (se reutiliza este).
frappe.ui.form.on("Sales Order", {
	refresh(frm) {
		const linked = (frm.doc.items || []).some((it) => it.quotation_item);
		if (frm.doc.docstatus !== 1 || !linked) return;
		frm.add_custom_button(
			__("Generar facturas recurrentes"),
			() => {
				frappe
					.call({
						method: "erpnext_proposals.erpnext_proposals.utils.sales_recurring.prepare_initial_recurring_invoices",
						args: { sales_order: frm.doc.name },
						freeze: true,
						freeze_message: __(
							"Preparando factura(s) inicial(es) con los importes del motor…"
						),
					})
					.then((r) => {
						const docs = r.message || [];
						if (!docs.length) {
							frappe.msgprint(
								__(
									"No hay cadencias recurrentes por preparar (o sus facturas iniciales ya existen)."
								)
							);
							return;
						}
						const synced = frappe.model.sync(docs);
						if (synced.length > 1) {
							const links = synced
								.map((d) => `<a href="/app/sales-invoice/${d.name}">${d.name}</a>`)
								.join("<br>");
							frappe.msgprint({
								title: __("Facturas iniciales preparadas (una por frecuencia)"),
								indicator: "blue",
								message:
									__(
										"Revísalas, formalízalas y configura un Auto Repeat nativo en cada una:"
									) +
									"<br>" +
									links,
							});
						}
						frappe.set_route("Form", "Sales Invoice", synced[0].name);
					});
			},
			__("Aprovisionamiento")
		);
	},
});

// ADR-0040 (OV → OC sin Material Request) — Aprovisionamiento desde la Orden de Venta: el comprador genera
// Órdenes de Compra NATIVAS a partir de los requerimientos AUTORIZADOS de la propuesta (productos vendidos
// comprables `sold_mirror` + insumos externos comprables `external_input`), eligiendo proveedor y partidas
// PENDIENTES. Excluye servicios y coordinación interna (filtro de servidor por `is_purchase_item`). No usa MR.
//
// El botón se (re)registra en `refresh` Y en `onload_post_render`: Frappe limpia los botones en cada refresh
// pero NO siempre dispara `refresh` al volver a un formulario ya renderizado (p. ej. navegación SPA de regreso
// tras generar la OC), lo que hacía desaparecer el menú aunque quedaran partidas pendientes. `add_inner_button`
// deduplica por etiqueta dentro del grupo, así que registrar en ambos eventos es idempotente (no duplica).
frappe.ui.form.on("Sales Order", {
	refresh(frm) {
		erpnext_proposals_add_po_button(frm);
	},
	onload_post_render(frm) {
		erpnext_proposals_add_po_button(frm);
	},
});

function erpnext_proposals_add_po_button(frm) {
	if (frm.doc.docstatus !== 1 || !frm.doc.project) return;
	const linked = (frm.doc.items || []).some((it) => it.quotation_item);
	if (!linked) return;
	frm.add_custom_button(
		__("Generar Orden de Compra"),
		() => erpnext_proposals_generate_po(frm),
		__("Aprovisionamiento")
	);
}

function erpnext_proposals_generate_po(frm) {
	frappe
		.call({
			method: "erpnext_proposals.erpnext_proposals.utils.purchasing.get_procurement_lines",
			args: { sales_order: frm.doc.name },
			freeze: true,
		})
		.then((r) => {
			const lines = (r.message || {}).lines || [];
			if (!lines.length) {
				frappe.msgprint(
					__("No hay insumos comprables pendientes por aprovisionar para este proyecto.")
				);
				return;
			}
			const esc = frappe.utils.escape_html;
			const rows_html = lines
				.map((l, i) => {
					const sup = l.supplier ? ` · ${esc(l.supplier)}` : "";
					const rec = l.recurring ? ` · ${esc(l.frequency || __("recurrente"))}` : "";
					return (
						`<tr>` +
						`<td><input type="checkbox" data-sel="${i}" checked></td>` +
						`<td>${esc(l.item_name || l.item)}<br><small class="text-muted">${esc(
							l.item
						)}${sup}${rec}</small></td>` +
						`<td class="text-right">${l.ordered_qty}/${l.required_qty}</td>` +
						`<td><input type="number" class="form-control input-sm" data-qty="${i}" value="${l.pending_qty}" min="0" max="${l.pending_qty}" step="any" style="width:90px"></td>` +
						`<td>${esc(l.uom || "")}</td>` +
						`</tr>`
					);
				})
				.join("");
			const d = new frappe.ui.Dialog({
				title: __("Generar Orden de Compra desde requerimientos"),
				fields: [
					{
						fieldname: "supplier",
						fieldtype: "Link",
						label: __("Proveedor"),
						options: "Supplier",
						reqd: 1,
					},
					{ fieldtype: "HTML", fieldname: "lines" },
				],
				primary_action_label: __("Generar"),
				primary_action(values) {
					const sel = [];
					d.fields_dict.lines.$wrapper.find("input[data-sel]:checked").each(function () {
						const i = this.getAttribute("data-sel");
						const qty = flt(
							d.fields_dict.lines.$wrapper.find(`input[data-qty="${i}"]`).val()
						);
						if (qty > 0) sel.push({ requirement: lines[i].requirement, qty });
					});
					if (!sel.length) {
						frappe.msgprint(
							__("Selecciona al menos una partida con cantidad mayor que 0.")
						);
						return;
					}
					frappe
						.call({
							method: "erpnext_proposals.erpnext_proposals.utils.purchasing.make_purchase_order_from_requirements",
							args: {
								sales_order: frm.doc.name,
								supplier: values.supplier,
								rows: JSON.stringify(sel),
							},
							freeze: true,
							freeze_message: __("Generando Orden de Compra…"),
						})
						.then((res) => {
							if (!res.message) return;
							d.hide();
							const doclist = frappe.model.sync(res.message);
							frappe.set_route("Form", "Purchase Order", doclist[0].name);
						});
				},
			});
			d.fields_dict.lines.$wrapper.html(
				`<table class="table table-sm" style="margin:0">` +
					`<thead><tr><th></th><th>${__("Insumo")}</th><th class="text-right">${__(
						"Ordenado/Req."
					)}</th><th>${__("Cantidad")}</th><th>${__("UdM")}</th></tr></thead>` +
					`<tbody>${rows_html}</tbody></table>` +
					`<div class="text-muted small" style="padding:4px 2px">${__(
						"Solo partidas comprables pendientes (productos vendidos e insumos externos). Servicios y coordinación interna quedan fuera. El precio lo fija el flujo de compras."
					)}</div>`
			);
			d.show();
		});
}

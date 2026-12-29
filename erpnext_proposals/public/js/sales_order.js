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

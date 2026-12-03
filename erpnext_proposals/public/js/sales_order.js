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

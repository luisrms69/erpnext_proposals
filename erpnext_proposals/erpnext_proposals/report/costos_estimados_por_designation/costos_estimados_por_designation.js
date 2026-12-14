frappe.query_reports["Costos estimados por Designation"] = {
	filters: [
		{
			fieldname: "company",
			label: __("Company"),
			fieldtype: "Link",
			options: "Company",
		},
		{
			fieldname: "grade",
			label: __("Categoría (Employee Grade)"),
			fieldtype: "Link",
			options: "Employee Grade",
		},
		{
			fieldname: "status",
			label: __("Estado"),
			fieldtype: "Select",
			options: "\nok\nwarning\nincompleta\nsin_datos",
		},
	],

	onload(report) {
		report.page.add_inner_button(__("Recalcular Costos"), () => {
			frappe.confirm(
				__(
					"¿Recalcular la matriz de costos por categoría (Employee Grade) desde empleados activos?"
				),
				() => {
					frappe.show_alert({ message: __("Recalculando..."), indicator: "blue" });
					frappe.call({
						method: "erpnext_proposals.erpnext_proposals.utils.cost_matrix.rebuild_cost_matrix",
						callback(r) {
							if (r.message) {
								const { created, updated } = r.message;
								frappe.show_alert(
									{
										message: __("Listo — Creados: {0} | Actualizados: {1}", [
											created,
											updated,
										]),
										indicator: "green",
									},
									5
								);
								report.refresh();
							}
						},
					});
				}
			);
		});
	},
};

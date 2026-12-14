// Reutilización del configurador comercial desde Sales Order y Purchase Order (ADR-0038, punto 6).
//
// Permite capturar productos directamente en una Orden de Venta o de Compra, SIN requerir una Quotation
// previa, reutilizando la navegación por familia comercial y la identidad particular. Respeta las
// diferencias funcionales: en VENTA el precio sale del margen bruto (motor económico compartido); en
// COMPRA el precio es el costo, SIN margen comercial. El cálculo autoritativo vive en el servidor
// (utils/capture.add_to_sales_order / add_to_purchase_order).

frappe.provide("erpnext_proposals.sop");
const SOP = erpnext_proposals.sop;
const M = "erpnext_proposals.erpnext_proposals.utils.capture";

SOP.price = (cost, margin_pct) =>
	flt(cost) > 0
		? Math.ceil(Math.round((flt(cost) / (1 - flt(margin_pct) / 100)) * 100 * 1e6) / 1e6) / 100
		: 0;

frappe.ui.form.on("Sales Order", {
	refresh(frm) {
		if (frm.doc.docstatus !== 0) return;
		frm.add_custom_button(
			__("Agregar producto"),
			() => SOP.capture(frm, "sales"),
			__("Configurador")
		);
	},
});
frappe.ui.form.on("Purchase Order", {
	refresh(frm) {
		if (frm.doc.docstatus !== 0) return;
		frm.add_custom_button(
			__("Agregar producto"),
			() => SOP.capture(frm, "purchase"),
			__("Configurador")
		);
	},
});

SOP.capture = function (frm, mode) {
	const is_sales = mode === "sales";
	const lines = [];
	const fields = [
		{
			fieldtype: "Link",
			fieldname: "item_group",
			label: __("Familia comercial"),
			options: "Item Group",
		},
		{
			fieldtype: "Link",
			fieldname: "item_code",
			label: __("Producto"),
			options: "Item",
			reqd: 1,
			get_query: () => {
				const f = { disabled: 0 };
				f[is_sales ? "is_sales_item" : "is_purchase_item"] = 1;
				if (d.get_value("item_group")) f.item_group = d.get_value("item_group");
				return { filters: f };
			},
		},
		{ fieldtype: "Float", fieldname: "qty", label: __("Cantidad"), default: 1 },
		{
			fieldtype: "Currency",
			fieldname: "cost",
			label: is_sales ? __("Costo unitario") : __("Costo de compra"),
		},
	];
	if (is_sales) {
		fields.push({ fieldtype: "Float", fieldname: "margin", label: __("Margen %") });
		fields.push({
			fieldtype: "Currency",
			fieldname: "rate",
			label: __("Precio directo (opcional)"),
		});
	} else {
		fields.push({
			fieldtype: "Link",
			fieldname: "cost_center",
			label: __("Centro de costo"),
			options: "Cost Center",
		});
	}
	fields.push({ fieldtype: "Column Break" });
	fields.push({
		fieldtype: "Link",
		fieldname: "manufacturer",
		label: __("Fabricante"),
		options: "Manufacturer",
	});
	fields.push({
		fieldtype: "Data",
		fieldname: "part_no",
		label: __("No. de parte del fabricante"),
	});
	fields.push({
		fieldtype: "Small Text",
		fieldname: "description",
		label: __("Descripción particular"),
	});
	fields.push({ fieldtype: "HTML", fieldname: "preview" });
	fields.push({ fieldtype: "Section Break", label: __("Productos a agregar") });
	fields.push({ fieldtype: "HTML", fieldname: "list" });

	const d = new frappe.ui.Dialog({
		title: is_sales
			? __("Configurador — Orden de Venta")
			: __("Configurador — Orden de Compra"),
		size: "large",
		fields,
		primary_action_label: __("Agregar a la lista"),
		primary_action: () => {
			const row = SOP._row(d, is_sales);
			if (!row) return;
			lines.push(row);
			SOP._render(d, lines, is_sales);
			[
				"item_code",
				"cost",
				"margin",
				"rate",
				"manufacturer",
				"part_no",
				"description",
			].forEach((f) => d.set_value(f, f === "margin" ? 0 : ""));
			d.set_value("qty", 1);
		},
	});

	["cost", "margin", "rate"].forEach(
		(f) => d.fields_dict[f] && (d.fields_dict[f].df.onchange = () => SOP._preview(d, is_sales))
	);
	d.set_secondary_action_label(__("Finalizar"));
	d.set_secondary_action(() => {
		const pend = SOP._row(d, is_sales, true);
		if (pend) lines.push(pend);
		if (!lines.length) {
			frappe.msgprint(__("No hay productos capturados."));
			return;
		}
		const method = is_sales ? M + ".add_to_sales_order" : M + ".add_to_purchase_order";
		const args = is_sales
			? { sales_order: frm.doc.name, lines: JSON.stringify(lines) }
			: { purchase_order: frm.doc.name, lines: JSON.stringify(lines) };
		frappe.call({
			method,
			args,
			freeze: true,
			freeze_message: __("Agregando productos…"),
			callback: () => {
				d.hide();
				frm.reload_doc().then(() =>
					frappe.show_alert({
						message: __("{0} producto(s) agregado(s).", [lines.length]),
						indicator: "green",
					})
				);
			},
		});
	});
	SOP._preview(d, is_sales);
	SOP._render(d, lines, is_sales);
	d.show();
};

SOP._row = function (d, is_sales, silent) {
	const item_code = d.get_value("item_code");
	if (!item_code) {
		if (!silent) frappe.msgprint(__("Seleccione un producto."));
		return null;
	}
	const base = {
		item_code,
		qty: flt(d.get_value("qty")) || 1,
		cost: flt(d.get_value("cost")) || undefined,
		manufacturer: d.get_value("manufacturer") || undefined,
		part_no: d.get_value("part_no") || undefined,
		description: d.get_value("description") || undefined,
	};
	if (is_sales) {
		base.margin_pct = flt(d.get_value("margin")) || undefined;
		base.rate = flt(d.get_value("rate")) || undefined;
	} else {
		base.cost_center = d.get_value("cost_center") || undefined;
	}
	return base;
};

SOP._preview = function (d, is_sales) {
	const cost = flt(d.get_value("cost"));
	let msg;
	if (!is_sales) {
		msg =
			cost > 0
				? __("Compra al costo {0} (sin margen comercial)", [format_currency(cost)])
				: "";
	} else {
		const rate = flt(d.get_value("rate"));
		if (rate > 0) msg = __("Precio directo {0}", [format_currency(rate)]);
		else if (cost > 0)
			msg = __("Precio por margen: {0}", [
				format_currency(SOP.price(cost, flt(d.get_value("margin")))),
			]);
		else msg = __("Capture costo y margen, o un precio directo.");
	}
	d.fields_dict.preview.$wrapper.html(
		`<div class="text-muted small">${frappe.utils.escape_html(msg || "")}</div>`
	);
};

SOP._render = function (d, lines, is_sales) {
	if (!lines.length) {
		d.fields_dict.list.$wrapper.html(
			`<div class="text-muted small">${__("Sin productos aún.")}</div>`
		);
		return;
	}
	const rows = lines
		.map((l, i) => {
			const price = is_sales
				? l.rate || (l.cost ? SOP.price(l.cost, l.margin_pct || 0) : 0)
				: l.cost || 0;
			return (
				`<tr><td>${i + 1}</td><td>${frappe.utils.escape_html(l.item_code)}</td>` +
				`<td class="text-right">${l.qty}</td><td class="text-right">${format_currency(
					price
				)}</td>` +
				`<td>${frappe.utils.escape_html(l.manufacturer || "")}</td>` +
				`<td><button class="btn btn-xs btn-default" data-rm="${i}">${__(
					"Quitar"
				)}</button></td></tr>`
			);
		})
		.join("");
	d.fields_dict.list.$wrapper.html(
		`<table class="table table-bordered table-sm"><thead><tr><th>#</th><th>${__(
			"Producto"
		)}</th>` +
			`<th class="text-right">${__("Cant.")}</th><th class="text-right">${
				is_sales ? __("Precio") : __("Costo")
			}</th>` +
			`<th>${__("Fabricante")}</th><th></th></tr></thead><tbody>${rows}</tbody></table>`
	);
	d.fields_dict.list.$wrapper.find("[data-rm]").on("click", function () {
		lines.splice(cint($(this).attr("data-rm")), 1);
		SOP._render(d, lines, is_sales);
	});
};

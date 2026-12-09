"""Continuidad de identidad hacia la compra (ADR-0038).

La identidad particular del producto (fabricante y número de parte) se captura en la propuesta
(``Quotation Item.proposal_manufacturer`` / ``proposal_manufacturer_part_no``), viaja nativamente a la
Orden de Venta (mismo fieldname en ``Sales Order Item``) y aquí se propaga a los campos **NATIVOS** del
renglón de compra (``manufacturer`` / ``manufacturer_part_no``) cuando la OC se crea desde una OV
(drop-ship / contra OV). Así la identidad se preserva Quotation → OV → OC sin proceso paralelo.

Fill-if-empty: no sobrescribe un valor capturado explícitamente en la OC.
"""

import frappe

# (CF en Sales Order Item  →  campo NATIVO en Purchase Order Item)
_IDENTITY_MAP = (
	("proposal_manufacturer", "manufacturer"),
	("proposal_manufacturer_part_no", "manufacturer_part_no"),
)


def map_identity_from_sales_order(doc, method=None):
	"""Propaga la identidad particular del producto desde el renglón de OV de origen a los campos nativos
	del renglón de compra. Solo para renglones vinculados a una OV (``sales_order_item``); fill-if-empty."""
	if not frappe.get_meta("Sales Order Item").has_field("proposal_manufacturer"):
		return  # metadata no migrada aún → sin identidad que propagar
	for item in doc.get("items") or []:
		so_item = item.get("sales_order_item")
		if not so_item:
			continue
		src = frappe.db.get_value(
			"Sales Order Item",
			so_item,
			["proposal_manufacturer", "proposal_manufacturer_part_no"],
			as_dict=True,
		)
		if not src:
			continue
		for src_field, native_field in _IDENTITY_MAP:
			if not item.get(native_field) and src.get(src_field):
				item.set(native_field, src.get(src_field))

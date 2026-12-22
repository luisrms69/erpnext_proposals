import frappe
from frappe import _
from frappe.model.document import Document

from erpnext_proposals.erpnext_proposals.utils.print_format import assert_assignable_print_format


class ProposalTemplate(Document):
	def validate(self):
		self._auto_assign_sequence()
		self._validate_template_items()
		# Misma validación de servidor compartida con Quotation.proposal_print_format: impide ADOPTAR un
		# Print Format no elegible por API/import/script; no invalida una referencia previa no modificada.
		assert_assignable_print_format(self, "print_format")

	def _validate_template_items(self):
		# Inc-05: cada fila de `template_items` asigna la plantilla a UN Item o a UN Item Group (que hereda a sus
		# descendientes), nunca a ambos ni a ninguno. Conserva las filas existentes (solo `item`) sin cambios.
		for row in self.template_items or []:
			if bool(row.item) == bool(row.item_group):
				frappe.throw(
					_(
						"Fila {0} de «Productos por defecto»: indica un Item o un Grupo de artículos (uno solo)."
					).format(row.idx)
				)

	def _auto_assign_sequence(self):
		# Rows with a sequence already set
		assigned = sorted(row.sequence for row in self.sections if row.sequence)
		next_seq = (max(assigned) + 10) if assigned else 10

		for row in self.sections:
			if not row.sequence:
				row.sequence = next_seq
				next_seq += 10

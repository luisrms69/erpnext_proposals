# Copyright (c) 2026, Consultoria en Negocios y Aplicaciones and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint


class ProposalSettings(Document):
	def validate(self) -> None:
		self._assert_unique_per_company()
		self._assert_economic_rules_coherent()

	def _assert_economic_rules_coherent(self) -> None:
		"""Impide GUARDAR reglas de comportamiento económico contradictorias (configuración), complementando
		—sin debilitar— el gate de formalización.

		Criterios (coherentes con el motor): un cargo que NO es recurrente (``one_time`` / ``infrastructure``)
		NO admite periodicidad ni intervalo de facturación (``interval`` / ``interval_count``); un recurrente
		SÍ requiere periodicidad. La distribución en el plazo (``distribute_over_term``) es VÁLIDA para
		``one_time`` —distribuir el importe durante la duración NO lo vuelve recurrente— y NO se restringe."""
		for r in self.get("economic_behavior_rules") or []:
			beh = r.get("economic_behavior")
			label = r.get("source") or r.get("source_type") or _("fila {0}").format(r.idx)
			if beh and beh != "recurring" and (r.get("interval") or cint(r.get("interval_count"))):
				frappe.throw(
					_(
						"Regla económica «{0}» ({1}): un cargo NO recurrente no admite periodicidad ni "
						"intervalo de facturación. Deje la periodicidad y el intervalo vacíos. "
						"(La distribución en el plazo sí es válida para un cargo único.)"
					).format(label, beh),
					title=_("Regla económica contradictoria"),
				)
			if beh == "recurring" and not r.get("interval"):
				frappe.throw(
					_(
						"Regla económica «{0}»: un cargo recurrente requiere una periodicidad de facturación."
					).format(label),
					title=_("Regla económica incompleta"),
				)

	def _assert_unique_per_company(self) -> None:
		"""Como máximo un Proposal Settings por Company (ADR-0017, Fase 1 bis). Genérico y robusto: además
		del autoname `field:company` (unicidad a nivel de nombre/DB), validamos explícitamente para dar un
		mensaje claro en cualquier sitio multi-company."""
		if not self.company:
			return
		filters = {"company": self.company}
		if not self.is_new():
			# En una edición, excluir el propio registro (el autoname `field:company` hace name == company).
			filters["name"] = ["!=", self.name]
		if frappe.db.exists("Proposal Settings", filters):
			frappe.throw(
				_("Ya existe una configuración de propuestas para la compañía {0}.").format(self.company),
				title=_("Configuración duplicada"),
			)

"""Pruebas de la captura obligatoria del motivo de rechazo (ADR-0037).

Cubre los guards de `reject_proposal` (motivo obligatorio, acción válida). El flujo end-to-end
(prompt → transición atómica → Notification) se valida en GUI; la transición de workflow con el guard
server-side se ejercita además en la suite de versionado/workflow.
"""

import unittest

import frappe

from erpnext_proposals.erpnext_proposals.utils.proposal_rejection import reject_proposal


class TestProposalRejection(unittest.TestCase):
	def test_motivo_obligatorio(self):
		# Motivo vacío → ValidationError ANTES de tocar la BD o la transición (fail-closed).
		with self.assertRaises(frappe.ValidationError):
			reject_proposal("CUALQUIER-QTN", reason="", action="Rechazar")

	def test_motivo_solo_espacios_obligatorio(self):
		with self.assertRaises(frappe.ValidationError):
			reject_proposal("CUALQUIER-QTN", reason="   ", action="Rechazar")

	def test_accion_invalida(self):
		# Con motivo válido pero acción no reconocida → ValidationError (no es una transición de rechazo).
		with self.assertRaises(frappe.ValidationError):
			reject_proposal("CUALQUIER-QTN", reason="motivo válido", action="Aprobar")

	def test_acciones_de_rechazo_reconocidas(self):
		from erpnext_proposals.erpnext_proposals.utils import proposal_rejection as pr

		self.assertIn("Rechazar", pr._REJECT_ACTIONS)
		self.assertIn("Rechazar por Cliente", pr._REJECT_ACTIONS)

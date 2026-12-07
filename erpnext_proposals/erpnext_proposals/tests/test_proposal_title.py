"""Pruebas del mecanismo GENÉRICO de sugerencia de título comercial (ADR-0035).

erpnext_proposals NO define taxonomía: orquesta clasificadores de otras apps (hook) y aplica la regla
agregada + fallback. Aquí se prueba esa lógica pura parchando `_run_title_classifiers` (la taxonomía real
vive y se prueba en acti_customs). También el seeder set-if-empty y el wrapper whitelisted del formulario.
"""

import unittest
from unittest.mock import patch

import frappe

from erpnext_proposals.erpnext_proposals.utils import quotation as qmod
from erpnext_proposals.erpnext_proposals.utils.quotation import (
	PROPOSAL_TITLE_FALLBACK,
	_seed_proposal_title,
	suggest_proposal_title,
	suggest_proposal_title_for_form,
)

_PATCH = "erpnext_proposals.erpnext_proposals.utils.quotation._run_title_classifiers"


def _doc(item_groups=None, template=None, title=None):
	items = [frappe._dict(item_code=f"IT{i}", item_group=g) for i, g in enumerate(item_groups or [])]
	return frappe._dict(items=items, proposal_template=template, proposal_title=title)


class TestProposalTitleSuggester(unittest.TestCase):
	# ── Regla agregada sobre lo que devuelven los clasificadores ────────────────

	def test_una_categoria_por_articulos(self):
		with patch(_PATCH, return_value=({"Propuesta de consultoría"}, None)):
			self.assertEqual(suggest_proposal_title(_doc(["G1"], "T")), "Propuesta de consultoría")

	def test_mixto_usa_fallback_sin_prioridad(self):
		# Varias categorías por artículos → "Propuesta comercial" (sin prioridad especial para ninguna).
		with patch(
			_PATCH, return_value=({"Propuesta de licenciamiento Microsoft", "Propuesta de consultoría"}, None)
		):
			self.assertEqual(suggest_proposal_title(_doc(["G1", "G2"], "T")), PROPOSAL_TITLE_FALLBACK)

	def test_articulos_sin_clasificar_fallback(self):
		# Hay artículos pero ninguno clasifica → fallback (hay señal).
		with patch(_PATCH, return_value=(set(), None)):
			self.assertEqual(suggest_proposal_title(_doc(["Grupo X"], None)), PROPOSAL_TITLE_FALLBACK)

	def test_sin_articulos_respaldo_plantilla(self):
		# Sin artículos: la plantilla clasifica → ese título (respaldo por plantilla).
		with patch(_PATCH, return_value=(set(), "Propuesta de bolsa de horas")):
			self.assertEqual(suggest_proposal_title(_doc([], "Bolsa...")), "Propuesta de bolsa de horas")

	def test_sin_articulos_plantilla_sin_clasificar_fallback(self):
		with patch(_PATCH, return_value=(set(), None)):
			self.assertEqual(suggest_proposal_title(_doc([], "T")), PROPOSAL_TITLE_FALLBACK)

	def test_sin_senal_devuelve_none(self):
		# Sin artículos NI plantilla → None (no se prellena; evita el genérico prematuro).
		with patch(_PATCH, return_value=(set(), None)):
			self.assertIsNone(suggest_proposal_title(_doc([], None)))

	# ── Seeder set-if-empty ─────────────────────────────────────────────────────

	def test_seed_solo_si_vacio(self):
		with patch.object(qmod, "suggest_proposal_title", return_value="Propuesta de consultoría"):
			d = _doc(["G1"], "T", title=None)
			_seed_proposal_title(d)
			self.assertEqual(d.proposal_title, "Propuesta de consultoría")

	def test_seed_no_sobrescribe_capturado(self):
		with patch.object(qmod, "suggest_proposal_title", return_value="Propuesta comercial"):
			d = _doc(["G1"], "T", title="Título del usuario")
			_seed_proposal_title(d)
			self.assertEqual(d.proposal_title, "Título del usuario")

	def test_seed_no_asigna_si_sugerencia_none(self):
		with patch.object(qmod, "suggest_proposal_title", return_value=None):
			d = _doc([], None, title=None)
			_seed_proposal_title(d)
			self.assertFalse(d.get("proposal_title"))

	# ── Wrapper whitelisted del formulario ──────────────────────────────────────

	def test_api_parsea_item_codes_y_devuelve_titulo(self):
		with patch.object(
			qmod, "suggest_proposal_title", return_value="Propuesta de infraestructura tecnológica"
		):
			self.assertEqual(
				suggest_proposal_title_for_form(item_codes='["A","B"]', proposal_template="T"),
				"Propuesta de infraestructura tecnológica",
			)

	def test_api_devuelve_cadena_vacia_si_none(self):
		with patch.object(qmod, "suggest_proposal_title", return_value=None):
			self.assertEqual(suggest_proposal_title_for_form(item_codes="[]", proposal_template=None), "")

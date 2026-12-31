# Copyright (c) 2026, Consultoria en Negocios y Aplicaciones and contributors
# For license information, please see license.txt

"""Identidad de los documentos PDF de la propuesta por CONTEXTO de generación (no solo por docstatus/estado):

- Descargas manuales desde los botones de Propuestas (`download_*_draft_pdf`) → SIEMPRE «Borrador»
  (marcan `frappe.flags.proposal_draft_pdf` durante el render y lo limpian después).
- Generación OFICIAL al formalizar (`on_quotation_on_submit` → `attach_proposal_pdfs`) → documento
  FORMALIZADO; corre solo en la transición a «En Revision» y NO usa el contexto de borrador.
- El Print Format «Rentabilidad Estimada» decide su leyenda por el contexto (`is_proposal_draft_pdf()`),
  con `ev.is_frozen` como respaldo.

Pruebas HERMÉTICAS: no requieren renderer PDF ni el Print Format sincronizado en BD (parchean
`render_proposal_pdf`/`attach_proposal_pdfs` y leen la plantilla del archivo versionado). Datos ``_OD …``.
"""

import json
import os
import unittest

import frappe

from erpnext_proposals.erpnext_proposals.tests.company import (
	get_test_company,
	get_test_cost_center,
	get_test_item_group,
	get_test_price_list,
	get_test_uom,
)
from erpnext_proposals.erpnext_proposals.tests.fiscal_year import (
	cleanup_fiscal_year,
	ensure_current_fiscal_year,
)
from erpnext_proposals.erpnext_proposals.utils import print_format as pfmod
from erpnext_proposals.erpnext_proposals.utils import quotation as qmod
from erpnext_proposals.erpnext_proposals.utils.print_format import is_proposal_draft_pdf

UOM = "_OD UOM"
TMPL = "_OD Template"
CUST = "_OD Cliente"
ITEM = "_OD Item"

_RENTABILIDAD_PF_JSON = os.path.join(
	os.path.dirname(frappe.get_app_path("erpnext_proposals")),
	"erpnext_proposals",
	"erpnext_proposals",
	"print_format",
	"rentabilidad_estimada",
	"rentabilidad_estimada.json",
)


class TestOfficialDocumentIdentity(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls._docs = []
		cls.company = get_test_company()
		if not cls.company:
			raise unittest.SkipTest("No Company on test site.")
		cls._fy = ensure_current_fiscal_year()
		cls.uom = get_test_uom(UOM)
		cls.cc = get_test_cost_center(cls.company)
		cls.pl = get_test_price_list()
		cls.group = get_test_item_group()
		cls.base = frappe.get_cached_value("Company", cls.company, "default_currency")
		cg = frappe.db.get_value("Customer Group", {"is_group": 0}, "name")
		terr = frappe.db.get_value("Territory", {}, "name")
		if not frappe.db.exists("Customer", CUST):
			frappe.get_doc(
				{"doctype": "Customer", "customer_name": CUST, "customer_group": cg, "territory": terr}
			).insert(ignore_permissions=True)
		if not frappe.db.exists("Proposal Template", TMPL):
			frappe.get_doc(
				{"doctype": "Proposal Template", "template_name": TMPL, "description": "t"}
			).insert(ignore_permissions=True)
		if not frappe.db.exists("Item", ITEM):
			frappe.get_doc(
				{
					"doctype": "Item",
					"item_code": ITEM,
					"item_name": ITEM,
					"item_group": cls.group,
					"stock_uom": cls.uom,
					"is_stock_item": 0,
					"is_sales_item": 1,
				}
			).insert(ignore_permissions=True)
		doc = frappe.get_doc(
			{
				"doctype": "Quotation",
				"quotation_to": "Customer",
				"party_name": CUST,
				"proposal_group": "OD-" + frappe.generate_hash(length=8),
				"company": cls.company,
				"currency": cls.base,
				"conversion_rate": 1.0,
				"selling_price_list": cls.pl,
				"plc_conversion_rate": 1.0,
				"transaction_date": frappe.utils.today(),
				"workflow_state": "Borrador",
				"proposal_cost_center": cls.cc,
				"proposal_template": TMPL,
				"items": [{"item_code": ITEM, "item_name": ITEM, "qty": 1, "rate": 1000, "uom": cls.uom}],
			}
		)
		doc.insert(ignore_permissions=True, ignore_mandatory=True)
		cls._docs.append(("Quotation", doc.name))
		cls.q = doc.name
		frappe.db.commit()  # nosemgrep -- fixtures de test

	@classmethod
	def tearDownClass(cls):
		frappe.flags.proposal_draft_pdf = False
		for dt, name in reversed(cls._docs):
			if frappe.db.exists(dt, name):
				frappe.delete_doc(dt, name, force=True, ignore_permissions=True)
		cleanup_fiscal_year(getattr(cls, "_fy", None))
		frappe.db.commit()  # nosemgrep -- limpieza de fixtures de test
		super().tearDownClass()

	def tearDown(self):
		frappe.flags.proposal_draft_pdf = False

	# --- flag de contexto ---------------------------------------------------------------------------------
	def test_is_proposal_draft_pdf_reflects_flag(self):
		frappe.flags.proposal_draft_pdf = False
		self.assertFalse(is_proposal_draft_pdf())
		frappe.flags.proposal_draft_pdf = True
		self.assertTrue(is_proposal_draft_pdf())

	# --- descargas manuales → SIEMPRE borrador ------------------------------------------------------------
	def _assert_endpoint_marks_draft(self, fn, *args):
		seen = {}
		orig = pfmod.render_proposal_pdf
		pfmod.render_proposal_pdf = lambda doc, pf: (
			seen.__setitem__("flag", bool(frappe.flags.get("proposal_draft_pdf"))),
			b"%PDF-1.4",
		)[1]
		try:
			fn(*args)
		finally:
			pfmod.render_proposal_pdf = orig
		self.assertTrue(
			seen.get("flag"), "la descarga manual debe marcar el contexto de borrador en el render"
		)
		self.assertFalse(
			frappe.flags.get("proposal_draft_pdf"), "el contexto de borrador se limpia tras el render"
		)

	def test_commercial_draft_download_marks_draft_context(self):
		self._assert_endpoint_marks_draft(pfmod.download_commercial_draft_pdf, self.q)

	def test_rentabilidad_draft_download_marks_draft_context(self):
		self._assert_endpoint_marks_draft(pfmod.download_rentabilidad_draft_pdf, self.q)

	def test_draft_endpoint_filename_is_borrador(self):
		orig = pfmod.render_proposal_pdf
		pfmod.render_proposal_pdf = lambda doc, pf: b"%PDF-1.4"
		try:
			pfmod.download_rentabilidad_draft_pdf(self.q)
		finally:
			pfmod.render_proposal_pdf = orig
		self.assertTrue(frappe.local.response.filename.startswith("BORRADOR - "))

	# --- generación oficial → formalizada (no usa contexto de borrador) -----------------------------------
	def test_on_submit_attaches_only_on_formalization(self):
		calls = []
		orig = qmod.attach_proposal_pdfs
		qmod.attach_proposal_pdfs = lambda doc: calls.append(doc.get("workflow_state"))
		try:
			qmod.on_quotation_on_submit(frappe._dict(workflow_state="En Revision"))
			qmod.on_quotation_on_submit(frappe._dict(workflow_state="Ganada"))
			qmod.on_quotation_on_submit(frappe._dict(workflow_state="Borrador"))
		finally:
			qmod.attach_proposal_pdfs = orig
		self.assertEqual(calls, ["En Revision"], "solo adjunta en la formalización (En Revision)")

	def test_official_generation_is_not_draft_context(self):
		seen = {}
		orig = qmod.attach_proposal_pdfs
		qmod.attach_proposal_pdfs = lambda doc: seen.__setitem__(
			"flag", bool(frappe.flags.get("proposal_draft_pdf"))
		)
		try:
			frappe.flags.proposal_draft_pdf = False
			qmod.on_quotation_on_submit(frappe._dict(workflow_state="En Revision"))
		finally:
			qmod.attach_proposal_pdfs = orig
		self.assertFalse(seen.get("flag"), "la generación oficial NO usa el contexto de borrador")

	# --- leyenda del Print Format: decisión por contexto --------------------------------------------------
	def test_pf_legend_is_context_driven(self):
		html = json.load(open(_RENTABILIDAD_PF_JSON))["html"]
		# La plantilla real decide por contexto de generación, con is_frozen como respaldo.
		self.assertIn("{% if is_proposal_draft_pdf() %}Proyección (Borrador)", html)
		self.assertIn("{% elif ev.is_frozen %}Versión congelada", html)

	def test_legend_decision_logic(self):
		# Misma expresión Jinja que el encabezado del PF, probada en aislamiento (sin renderer ni economía).
		tpl = (
			"{% if is_proposal_draft_pdf() %}BORRADOR"
			"{% elif ev.is_frozen %}FORMAL"
			"{% else %}BORRADOR{% endif %}"
		)
		# Documento congelado, contexto OFICIAL/normal → FORMAL.
		frappe.flags.proposal_draft_pdf = False
		self.assertEqual(frappe.render_template(tpl, {"ev": {"is_frozen": True}}), "FORMAL")
		# Documento congelado, contexto DESCARGA BORRADOR → BORRADOR (independiente del estado).
		frappe.flags.proposal_draft_pdf = True
		self.assertEqual(frappe.render_template(tpl, {"ev": {"is_frozen": True}}), "BORRADOR")
		# Borrador real, contexto normal → BORRADOR.
		frappe.flags.proposal_draft_pdf = False
		self.assertEqual(frappe.render_template(tpl, {"ev": {"is_frozen": False}}), "BORRADOR")

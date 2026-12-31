# Copyright (c) 2026, Consultoria en Negocios y Aplicaciones and contributors
# For license information, please see license.txt

"""Overhaul económico NCE: resolución por precedencia (Item → regla Company → default Company), ORIGEN de
las condiciones, excepción manual en Borrador, limpieza al sustituir Item, plazo contractual automático vs
excepción, herencia por versionado (sin re-derivar), y bloqueo de formalización por incoherencia. SIN
one_time implícito y SIN estado «Pendiente». Datos ficticios; Company base MXN; motor independiente de
Microsoft/acti_customs.
"""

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
from erpnext_proposals.erpnext_proposals.utils.economic_calendar import (
	get_economic_calendar,
	get_economic_evaluation,
)
from erpnext_proposals.erpnext_proposals.utils.quotation import (
	_resolve_economic,
	assert_economic_snapshot_complete,
)

UOM = "_Test UOM"
TMPL = "_NCE Template"
GROUP = "_NCE Group"
IT_EXPLICIT = "_NCE Explicit"  # condiciones en el propio Item (recurring/Month/1, commitment 12)
IT_BARE = "_NCE Bare"  # sin condiciones en el Item → resuelve por regla/default
IT_BARE2 = "_NCE Bare 2"
COMPANY_B = "_NCE Co B"


def _item(code, group=None):
	if not frappe.db.exists("Item", code):
		frappe.get_doc(
			{
				"doctype": "Item",
				"item_code": code,
				"item_name": code,
				"item_group": group or get_test_item_group(),
				"stock_uom": UOM,
				"is_stock_item": 0,
				"is_sales_item": 1,
			}
		).insert(ignore_permissions=True)


class TestEconomicOverhaul(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls._quotations = []
		cls.company = get_test_company()
		if not cls.company:
			raise unittest.SkipTest("No Company on test site.")
		get_test_uom(UOM)
		cls._fy = ensure_current_fiscal_year()
		cls.cc = get_test_cost_center(cls.company)
		cls.pl = get_test_price_list()
		cls.company_b = cls._ensure_company_b()
		cls.cc_b = get_test_cost_center(cls.company_b)
		cls.cg = frappe.db.get_value("Customer Group", {"is_group": 0}, "name")
		cls.terr = frappe.db.get_value("Territory", {}, "name")
		if not frappe.db.exists("Customer", "_NCE Customer"):
			frappe.get_doc(
				{
					"doctype": "Customer",
					"customer_name": "_NCE Customer",
					"customer_group": cls.cg,
					"territory": cls.terr,
				}
			).insert(ignore_permissions=True)
		cls.customer = "_NCE Customer"
		if not frappe.db.exists("Item Group", GROUP):
			parent = frappe.db.get_value("Item Group", {"is_group": 1}, "name")
			frappe.get_doc(
				{
					"doctype": "Item Group",
					"item_group_name": GROUP,
					"is_group": 0,
					"parent_item_group": parent,
				}
			).insert(ignore_permissions=True)
		if not frappe.db.exists("Proposal Template", TMPL):
			frappe.get_doc(
				{"doctype": "Proposal Template", "template_name": TMPL, "description": "t"}
			).insert(ignore_permissions=True)
		_item(IT_BARE, group=GROUP)
		_item(IT_BARE2, group=GROUP)
		_item(IT_EXPLICIT, group=GROUP)
		# Condiciones EXPLÍCITAS en el propio Item (las puebla el adaptador de cualquier proveedor).
		frappe.db.set_value(
			"Item",
			IT_EXPLICIT,
			{
				"proposal_economic_behavior": "recurring",
				"proposal_billing_interval": "Month",
				"proposal_billing_interval_count": 1,
				"proposal_commitment_months": 12,
			},
		)
		frappe.db.commit()  # nosemgrep — fixtures de test

	@classmethod
	def _ensure_company_b(cls):
		if not frappe.db.exists("Company", COMPANY_B):
			frappe.get_doc(
				{
					"doctype": "Company",
					"company_name": COMPANY_B,
					"abbr": "_NCEB",
					"default_currency": "MXN",
					"country": "Mexico",
				}
			).insert(ignore_permissions=True)
		return COMPANY_B

	@classmethod
	def tearDownClass(cls):
		for n in cls._quotations:
			if frappe.db.exists("Quotation", n):
				try:
					d = frappe.get_doc("Quotation", n)
					if d.docstatus == 1:
						d.flags.ignore_linked_doctypes = True
						d.cancel()
					frappe.delete_doc("Quotation", n, force=True, ignore_permissions=True)
				except Exception:
					pass
		cleanup_fiscal_year(getattr(cls, "_fy", None))
		frappe.db.commit()  # nosemgrep — limpieza de test
		super().tearDownClass()

	# ── helpers ──
	def _set_econ(
		self,
		company,
		rules=None,
		default_behavior="",
		d_interval=None,
		d_count=None,
		d_commit=None,
		d_distribute=0,
	):
		name = frappe.db.get_value("Proposal Settings", {"company": company}, "name")
		s = frappe.get_doc("Proposal Settings", name) if name else frappe.new_doc("Proposal Settings")
		s.company = company
		s.set("economic_behavior_rules", [])
		for st, src, beh, iv, ct, cm in rules or []:
			s.append(
				"economic_behavior_rules",
				{
					"source_type": st,
					"source": src,
					"economic_behavior": beh,
					"interval": iv,
					"interval_count": ct,
					"commitment_months": cm,
				},
			)
		s.default_economic_behavior = default_behavior or ""
		s.default_billing_interval = d_interval or ""
		s.default_billing_interval_count = int(d_count or 0)
		s.default_commitment_months = int(d_commit or 0)
		s.default_distribute_over_term = int(d_distribute or 0)
		s.flags.ignore_permissions = True
		s.save(ignore_permissions=True)

	def _draft(self, items, company=None, term=None):
		company = company or self.company
		cc = self.cc if company == self.company else self.cc_b
		doc = frappe.get_doc(
			{
				"doctype": "Quotation",
				"quotation_to": "Customer",
				"party_name": self.customer,
				"proposal_group": "NCE-" + frappe.generate_hash(length=8),
				"company": company,
				"currency": "MXN",
				"transaction_date": frappe.utils.today(),
				"workflow_state": "Borrador",
				"proposal_template": TMPL,
				"proposal_cost_center": cc,
				"selling_price_list": self.pl,
				"items": [
					{"item_code": c, "item_name": c, "qty": 1, "rate": 1000, "uom": UOM} for c in items
				],
			}
		)
		# ADR-0041: el plazo general es DERIVADO/read-only; `term=X` se traslada al compromiso por defecto de
		# la Company (`default_commitment_months`), que la materialización aplica a cada línea; de ahí el motor
		# deriva el plazo general (= max de compromisos). Preserva la economía por componente.
		if term is not None:
			_sname = frappe.db.get_value("Proposal Settings", {"company": doc.company}, "name")
			if _sname:
				frappe.db.set_value("Proposal Settings", _sname, "default_commitment_months", term)
		doc.insert(ignore_permissions=True, ignore_mandatory=True)
		self.__class__._quotations.append(doc.name)
		return frappe.get_doc("Quotation", doc.name)

	def _row(self, doc, item_code):
		return next(r for r in doc.items if r.item_code == item_code)

	# ── resolución + origen ──
	def test_source_item(self):
		self._set_econ(self.company, default_behavior="one_time")
		self.assertEqual(
			_resolve_economic(IT_EXPLICIT, self.company), ("recurring", "Month", 1, "item", False)
		)
		doc = self._draft([IT_EXPLICIT])
		r = self._row(doc, IT_EXPLICIT)
		self.assertEqual(r.proposal_economic_behavior, "recurring")
		self.assertEqual(r.proposal_economic_state, "derived")

	def test_source_company_rule_item(self):
		self._set_econ(
			self.company,
			rules=[("Item", IT_BARE, "recurring", "Month", 1, 6)],
			default_behavior="one_time",
		)
		self.assertEqual(
			_resolve_economic(IT_BARE, self.company), ("recurring", "Month", 1, "company_rule", False)
		)
		doc = self._draft([IT_BARE])
		self.assertEqual(self._row(doc, IT_BARE).proposal_economic_state, "derived")

	def test_source_company_rule_group(self):
		self._set_econ(
			self.company,
			rules=[("Item Group", GROUP, "recurring", "Year", 1, 12)],
			default_behavior="one_time",
		)
		b, i, _c, src, _d = _resolve_economic(IT_BARE2, self.company)
		self.assertEqual((b, i, src), ("recurring", "Year", "company_rule"))

	def test_source_company_default(self):
		self._set_econ(self.company, default_behavior="recurring", d_interval="Month", d_count=1, d_commit=12)
		self.assertEqual(
			_resolve_economic(IT_BARE, self.company), ("recurring", "Month", 1, "company_default", False)
		)
		doc = self._draft([IT_BARE])
		r = self._row(doc, IT_BARE)
		self.assertEqual(r.proposal_economic_state, "derived")
		self.assertEqual(r.proposal_commitment_months, 12)

	def test_precedence_item_beats_rule_beats_default(self):
		# Item explícito gana a regla y a default; regla gana a default.
		self._set_econ(
			self.company,
			rules=[
				("Item", IT_EXPLICIT, "one_time", None, None, 0),
				("Item", IT_BARE, "recurring", "Month", 2, 3),
			],
			default_behavior="infrastructure",
		)
		self.assertEqual(_resolve_economic(IT_EXPLICIT, self.company)[3], "item")
		self.assertEqual(_resolve_economic(IT_BARE, self.company)[3], "company_rule")
		self.assertEqual(_resolve_economic(IT_BARE2, self.company)[3], "company_default")

	def test_company_change_applies_its_conditions(self):
		self._set_econ(self.company, default_behavior="one_time")
		self._set_econ(
			self.company_b, default_behavior="recurring", d_interval="Month", d_count=1, d_commit=6
		)
		self.assertEqual(_resolve_economic(IT_BARE, self.company)[0], "one_time")
		self.assertEqual(
			_resolve_economic(IT_BARE, self.company_b), ("recurring", "Month", 1, "company_default", False)
		)

	def test_unresolved_no_implicit_one_time(self):
		# Company sin default ni regla → no resuelto (sin one_time implícito).
		self._set_econ(self.company, default_behavior="")
		self.assertEqual(_resolve_economic(IT_BARE, self.company), (None, None, None, None, False))

	# ── excepción manual + staleness + swap ──
	def test_manual_exception_preserved_across_saves(self):
		self._set_econ(self.company, default_behavior="recurring", d_interval="Month", d_count=1, d_commit=12)
		doc = self._draft([IT_BARE])
		self.assertEqual(self._row(doc, IT_BARE).proposal_economic_state, "derived")
		# La preventa modifica la condición en Borrador (excepción comercial).
		self._row(doc, IT_BARE).proposal_economic_behavior = "one_time"
		self._row(doc, IT_BARE).proposal_billing_interval = ""
		self._row(doc, IT_BARE).proposal_billing_interval_count = 0
		doc.save(ignore_permissions=True)
		doc.reload()
		r = self._row(doc, IT_BARE)
		self.assertEqual(r.proposal_economic_state, "exception", "la edición manual marca excepción")
		self.assertEqual(r.proposal_economic_behavior, "one_time")
		# Un guardado posterior (recalcular) NO revierte la excepción.
		doc.save(ignore_permissions=True)
		doc.reload()
		self.assertEqual(self._row(doc, IT_BARE).proposal_economic_behavior, "one_time")

	def test_item_swap_clears_override_and_stale(self):
		self._set_econ(self.company, default_behavior="one_time")
		doc = self._draft([IT_EXPLICIT])  # recurring por Item
		r = self._row(doc, IT_EXPLICIT)
		# excepción manual sobre la línea
		r.proposal_commitment_months = 99
		doc.save(ignore_permissions=True)
		doc.reload()
		self.assertEqual(self._row(doc, IT_EXPLICIT).proposal_economic_state, "exception")
		# Sustituir el Item de la MISMA fila por uno bare (resuelve default one_time).
		swap_row = self._row(doc, IT_EXPLICIT)
		swap_row.item_code = IT_BARE
		swap_row.item_name = IT_BARE
		doc.save(ignore_permissions=True)
		doc.reload()
		r = next(x for x in doc.items if x.item_code == IT_BARE)
		self.assertNotEqual(r.proposal_economic_state, "exception", "el swap limpia la excepción anterior")
		self.assertEqual(r.proposal_economic_behavior, "one_time", "condiciones nuevas desde cero")
		self.assertEqual(r.proposal_commitment_months, 0, "no arrastra el 99 del producto anterior")
		self.assertEqual(r.proposal_economic_state, "derived")

	def test_staleness_fixed_on_item_master_change(self):
		self._set_econ(self.company, default_behavior="recurring", d_interval="Month", d_count=1, d_commit=6)
		doc = self._draft([IT_BARE])
		self.assertEqual(self._row(doc, IT_BARE).proposal_commitment_months, 6)
		# cambia el default de la Company; un guardado normal (auto) re-deriva.
		self._set_econ(self.company, default_behavior="recurring", d_interval="Month", d_count=1, d_commit=18)
		doc.save(ignore_permissions=True)
		doc.reload()
		self.assertEqual(
			self._row(doc, IT_BARE).proposal_commitment_months, 18, "auto re-deriva, no queda stale"
		)

	# ── plazo contractual automático vs excepción ──
	def test_auto_contract_term_from_lines(self):
		self._set_econ(
			self.company,
			rules=[
				("Item", IT_BARE, "recurring", "Month", 1, 6),
				("Item", IT_BARE2, "recurring", "Month", 1, 12),
			],
			default_behavior="one_time",
		)
		doc = self._draft([IT_BARE, IT_BARE2])
		self.assertEqual(doc.proposal_contract_term_months, 12, "plazo inicial = max compromiso de líneas")

	def test_term_derived_from_component_not_manual(self):
		# ADR-0041 (supersede Alt 4): el plazo general es DERIVADO/read-only. Un valor «manual» se IGNORA; el
		# plazo resulta del compromiso contractual EFECTIVO del componente (regla recurrente = 6). Un guardado
		# posterior lo recalcula de forma IDEMPOTENTE (no crece ni se arrastra un valor histórico).
		self._set_econ(
			self.company,
			rules=[("Item", IT_BARE, "recurring", "Month", 1, 6)],
			default_behavior="one_time",
		)
		doc = self._draft([IT_BARE], term=24)  # intento de plazo a mano → ignorado
		doc.reload()
		self.assertEqual(doc.proposal_contract_term_months, 6, "plazo = compromiso derivado, no el manual")
		doc.save(ignore_permissions=True)  # guardado posterior
		doc.reload()
		self.assertEqual(
			doc.proposal_contract_term_months, 6, "idempotente: re-guardar no cambia el derivado"
		)

	def test_derived_term_always_covers_commitment_no_incoherence(self):
		# ADR-0041 (supersede Alt 4): el plazo general DERIVADO es el MÁXIMO de los compromisos, de modo que la
		# incoherencia «plazo < compromiso» NO puede ocurrir en Borrador. Con un compromiso de 24, el plazo
		# deriva a 24 (ignora cualquier intento de 12) y NO se emite el aviso `contract_term_below_commitment`
		# (que queda solo como defensa de documentos formalizados/legacy). La formalización NO se bloquea.
		self._set_econ(
			self.company,
			rules=[("Item", IT_BARE, "recurring", "Month", 1, 24)],
			default_behavior="one_time",
		)
		doc = self._draft([IT_BARE], term=12)  # intento de plazo 12 → ignorado; deriva a 24
		doc.reload()
		self.assertEqual(doc.proposal_contract_term_months, 24, "plazo derivado = mayor compromiso")
		ev = get_economic_evaluation(doc.name)
		self.assertNotIn("contract_term_below_commitment", {w["code"] for w in ev.get("warnings", [])})
		# No bloquea la formalización (coherencia por línea OK) — control de validación conservado.
		assert_economic_snapshot_complete(frappe.get_doc("Quotation", doc.name))

	# ── versionado: preserva lo negociado, no re-deriva ──
	def test_versioning_preserves_conditions_after_catalog_change(self):
		from erpnext_proposals.erpnext_proposals.utils.proposal_versioning import create_new_proposal_version

		self._set_econ(self.company, default_behavior="recurring", d_interval="Month", d_count=1, d_commit=12)
		doc = self._draft([IT_BARE])
		doc.flags.ignore_mandatory = True
		doc.submit()
		frappe.db.set_value("Quotation", doc.name, "workflow_state", "Rechazada", update_modified=False)
		# Cambia el catálogo DESPUÉS: el default de la Company pasa a one_time.
		self._set_econ(self.company, default_behavior="one_time")
		vname = create_new_proposal_version(doc.name, reason="test", summary="s")
		self.__class__._quotations.append(vname)
		v = frappe.get_doc("Quotation", vname)
		r = self._row(v, IT_BARE)
		self.assertEqual(r.proposal_economic_state, "inherited", "marcada como heredada por versionado")
		self.assertNotEqual(r.proposal_economic_state, "exception", "no es una excepción manual artificial")
		self.assertEqual(
			r.proposal_economic_behavior, "recurring", "conserva lo negociado pese al cambio de default"
		)
		self.assertEqual(r.proposal_commitment_months, 12)

	def test_manual_edit_of_inherited_row_is_preserved(self):
		# Requisito 3: una fila HEREDADA (state=inherited) editada a mano en Borrador conserva su edición y
		# NO se re-deriva. Mantiene la etiqueta "inherited" (no se promueve a "exception"): un renglón heredado
		# es "no tocar", igual que antes de la consolidación.
		from erpnext_proposals.erpnext_proposals.utils.proposal_versioning import create_new_proposal_version

		self._set_econ(self.company, default_behavior="recurring", d_interval="Month", d_count=1, d_commit=12)
		doc = self._draft([IT_BARE])
		doc.flags.ignore_mandatory = True
		doc.submit()
		frappe.db.set_value("Quotation", doc.name, "workflow_state", "Rechazada", update_modified=False)
		vname = create_new_proposal_version(doc.name, reason="test", summary="s")
		self.__class__._quotations.append(vname)
		v = frappe.get_doc("Quotation", vname)
		self.assertEqual(self._row(v, IT_BARE).proposal_economic_state, "inherited")
		# La preventa edita a mano la condición de la fila heredada.
		self._row(v, IT_BARE).proposal_commitment_months = 36
		v.save(ignore_permissions=True)
		v.reload()
		r = self._row(v, IT_BARE)
		self.assertEqual(
			r.proposal_commitment_months, 36, "la edición manual de la fila heredada se preserva"
		)
		self.assertEqual(r.proposal_economic_behavior, "recurring", "no se re-deriva")
		self.assertEqual(
			r.proposal_economic_state, "inherited", "sigue heredada (no se re-deriva ni se pisa)"
		)

	# ── formalización: incoherencia / incompletitud bloquean ──
	def test_unresolved_blocks_formalization(self):
		self._set_econ(self.company, default_behavior="")  # nada resuelve IT_BARE
		doc = self._draft([IT_BARE])
		with self.assertRaises(frappe.ValidationError):
			assert_economic_snapshot_complete(doc)

	def test_contradictory_recurring_without_horizon_blocks(self):
		self._set_econ(self.company, default_behavior="one_time")
		doc = self._draft([IT_BARE])
		# fuerza recurrente sin compromiso ni plazo (excepción manual incoherente)
		r = self._row(doc, IT_BARE)
		r.proposal_economic_behavior = "recurring"
		r.proposal_billing_interval = "Month"
		r.proposal_billing_interval_count = 1
		r.proposal_commitment_months = 0
		doc.proposal_contract_term_months = 0
		doc.save(ignore_permissions=True)
		doc.reload()
		with self.assertRaises(frappe.ValidationError):
			assert_economic_snapshot_complete(frappe.get_doc("Quotation", doc.name))

	def test_contradictory_one_time_with_periodicity_blocks(self):
		self._set_econ(self.company, default_behavior="one_time")
		doc = self._draft([IT_BARE])
		r = self._row(doc, IT_BARE)
		r.proposal_economic_behavior = "one_time"
		r.proposal_billing_interval = "Month"
		r.proposal_billing_interval_count = 3
		doc.save(ignore_permissions=True)
		doc.reload()
		with self.assertRaises(frappe.ValidationError):
			assert_economic_snapshot_complete(frappe.get_doc("Quotation", doc.name))

	# ── distribución de total fijo sobre el plazo (overhaul §2) ──
	def _draft_qty(self, item_code, qty, rate, term=None):
		doc = frappe.get_doc(
			{
				"doctype": "Quotation",
				"quotation_to": "Customer",
				"party_name": self.customer,
				"proposal_group": "NCE-" + frappe.generate_hash(length=8),
				"company": self.company,
				"currency": "MXN",
				"transaction_date": frappe.utils.today(),
				"workflow_state": "Borrador",
				"proposal_template": TMPL,
				"proposal_cost_center": self.cc,
				"selling_price_list": self.pl,
				"items": [
					{"item_code": item_code, "item_name": item_code, "qty": qty, "rate": rate, "uom": UOM}
				],
			}
		)
		# ADR-0041: el plazo general es DERIVADO/read-only; `term=X` se traslada al compromiso por defecto de
		# la Company (`default_commitment_months`), que la materialización aplica a cada línea; de ahí el motor
		# deriva el plazo general (= max de compromisos). Preserva la economía por componente.
		if term is not None:
			_sname = frappe.db.get_value("Proposal Settings", {"company": doc.company}, "name")
			if _sname:
				frappe.db.set_value("Proposal Settings", _sname, "default_commitment_months", term)
		doc.insert(ignore_permissions=True, ignore_mandatory=True)
		self.__class__._quotations.append(doc.name)
		return frappe.get_doc("Quotation", doc.name)

	def test_distribute_bolsa_fixed_total_tcv_preserved(self):
		# Bolsa 120h x $1,000, one_time DISTRIBUIDO, compromiso 6 → 6 periodos de $20,000; TCV=$120,000 (no x6).
		self._set_econ(
			self.company,
			rules=[("Item", IT_BARE, "one_time", None, None, 6)],
			default_behavior="one_time",
		)
		frappe.db.set_value("Item", IT_BARE, "proposal_economic_behavior", "")  # bare → regla manda
		doc = self._draft_qty(IT_BARE, 120, 1000)
		# El Item ya no define distribute (CF retirado): se marca como excepción de línea (equivale a
		# resolución por fuente con distribute=1).
		r = self._row(doc, IT_BARE)
		r.proposal_distribute_over_term = 1
		r.proposal_commitment_months = 6
		doc.save(ignore_permissions=True)
		doc.reload()
		ev = get_economic_evaluation(doc.name)
		self.assertEqual(round(ev["totals"]["revenue"], 2), 120000.00, "TCV = total, no multiplicado")
		cal = get_economic_calendar(doc.name)
		con_ingreso = [p for p in cal["periods"] if p.get("revenue")]
		self.assertEqual(len(con_ingreso), 6, "distribuido en 6 periodos")
		self.assertAlmostEqual(con_ingreso[0]["revenue"], 20000.0, places=2)
		# suma de periodos == TCV (control de redondeo)
		self.assertAlmostEqual(sum(p["revenue"] for p in con_ingreso), 120000.0, places=2)

	def test_distribute_without_horizon_blocks(self):
		# one_time distribuido SIN compromiso ni plazo → no puede distribuirse → bloquea formalización.
		self._set_econ(self.company, default_behavior="one_time")
		doc = self._draft_qty(IT_BARE, 10, 100)
		r = self._row(doc, IT_BARE)
		r.proposal_economic_behavior = "one_time"
		r.proposal_distribute_over_term = 1
		r.proposal_commitment_months = 0
		doc.proposal_contract_term_months = 0
		doc.save(ignore_permissions=True)
		doc.reload()
		with self.assertRaises(frappe.ValidationError):
			assert_economic_snapshot_complete(frappe.get_doc("Quotation", doc.name))

	def test_distribute_resolved_from_company_default(self):
		# El indicador se hereda por precedencia: default de Company distribute=1 → línea bare lo recibe.
		self._set_econ(
			self.company,
			default_behavior="one_time",
			d_commit=6,
			d_distribute=1,
		)
		frappe.db.set_value("Item", IT_BARE, "proposal_economic_behavior", "")  # bare → default manda
		b, _i, _c, src, dist = _resolve_economic(IT_BARE, self.company)
		self.assertEqual((b, src, dist), ("one_time", "company_default", True))
		doc = self._draft_qty(IT_BARE, 60, 1000)
		r = self._row(doc, IT_BARE)
		self.assertEqual(r.proposal_distribute_over_term, 1, "distribución heredada del default")
		ev = get_economic_evaluation(doc.name)
		self.assertEqual(round(ev["totals"]["revenue"], 2), 60000.00, "TCV preservado al distribuir")

	# ── Punto 18: precio unitario en el PF «Rentabilidad Estimada» (capa de presentación) ──────────
	# El PF debe mostrar como «Precio unitario» el PRECIO COMERCIAL del artículo (= revenue/qty = item.rate),
	# NO el importe por periodo (revenue_per_period) que surge de distribuir el total en el plazo. La
	# distribución mensual se conserva en la línea explicativa. No se toca el motor (unit_price del modelo
	# sigue siendo descriptivo); la corrección vive en el Jinja del PF.
	def _nrc_line(self, name):
		from erpnext_proposals.erpnext_proposals.utils.economic_calendar import (
			get_economic_evaluation_presented,
		)

		ev = get_economic_evaluation_presented(name)
		for l in ev["groups"]["NRC"]["lines"]:
			if l.get("revenue"):
				return ev["currency"], l
		self.fail("sin línea NRC con ingreso")

	def _assert_unit_price_pf(self, name):
		from frappe.utils import flt, fmt_money

		# Asegura que el PF renderizado use la versión vigente del JSON del repo.
		frappe.reload_doc("ERPNext Proposals", "Print Format", "Rentabilidad Estimada", force=True)
		cur, l = self._nrc_line(name)
		qty = flt(l["qty"])
		expected_unit = (l["revenue"] / qty) if qty else l["revenue"]
		per_period = l["revenue_per_period"]
		# El escenario debe ser DISCRIMINANTE: unitario comercial ≠ importe por periodo.
		self.assertNotAlmostEqual(
			expected_unit, per_period, places=2, msg="escenario no distingue unit vs mensual"
		)

		html = frappe.get_print("Quotation", name, print_format="Rentabilidad Estimada", no_letterhead=1)
		import re

		m = re.search(r"Precio unitario\s*(.*?)\s*·\s*Ingreso", html)
		self.assertIsNotNone(m, "no se encontró la línea «Precio unitario … · Ingreso» del bloque NRC")
		shown = m.group(1)
		self.assertIn(
			fmt_money(expected_unit, currency=cur),
			shown,
			"el precio unitario debe ser el comercial (revenue/qty)",
		)
		self.assertNotIn(
			fmt_money(per_period, currency=cur), shown, "no debe mostrar el importe por periodo como unitario"
		)
		# La distribución mensual se conserva en la línea explicativa.
		self.assertIn(
			fmt_money(per_period, currency=cur) + "/mes", html, "se conserva la distribución mensual"
		)

	def test_p18_consultoria_unit_price_is_commercial_rate(self):
		# Consultoría: qty 1, rate 480,000 distribuido en 6 → unitario 480,000, mensual 80,000.
		self._set_econ(self.company, default_behavior="one_time", d_distribute=1)
		frappe.db.set_value("Item", IT_BARE, "proposal_economic_behavior", "")
		doc = self._draft_qty(IT_BARE, 1, 480000, term=6)
		self._assert_unit_price_pf(doc.name)

	def test_p18_bolsa_horas_unit_price_is_commercial_rate(self):
		# Bolsa de horas: qty 500, rate 1,200 distribuido en 12 → unitario 1,200, mensual 50,000.
		self._set_econ(self.company, default_behavior="one_time", d_distribute=1)
		frappe.db.set_value("Item", IT_BARE, "proposal_economic_behavior", "")
		doc = self._draft_qty(IT_BARE, 500, 1200, term=12)
		self._assert_unit_price_pf(doc.name)


if __name__ == "__main__":
	unittest.main()

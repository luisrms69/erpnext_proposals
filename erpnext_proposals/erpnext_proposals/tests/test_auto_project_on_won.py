"""Tests — issue #39 Fase 1: auto-creación de Project al pasar una Quotation a `Ganada`.

Cubre: toggle OFF no dispara; toggle ON encola (post-commit) reutilizando `create_project_from_quotation`;
idempotencia (no duplica Project); fallo de preflight deja la Quotation `Ganada` sin Project parcial;
save normal sin transición no dispara; transición a otro estado no dispara; resolución estricta por Company.

El disparo real usa `frappe.enqueue(..., enqueue_after_commit=True)`; en los tests de gating se intercepta
`frappe.enqueue` para verificar SI/NO se encola y con qué argumentos. La lógica del job se prueba llamando
`auto_create_project_on_won` directamente.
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
from erpnext_proposals.erpnext_proposals.tests.phases import (
	cleanup_test_phases,
	ensure_test_phases,
)
from erpnext_proposals.erpnext_proposals.utils.project import auto_create_project_on_won

TEMPLATE = "_AW Template"
ITEM_OK = "_AW Item OK"  # scope con fase → Project válido
ITEM_NOPHASE = "_AW Item NoPhase"  # scope sin fase → preflight bloquea
ITEM_BUY = "_AW Item Buy"  # comprable (is_purchase_item=1) SIN scope → Task operativa, sin bloqueo sin_compra
CO_B = "_AW Co B"
CO_B_ABBR = "_AWB"
CUST = "_AW Cust"
JOB_PATH = "erpnext_proposals.erpnext_proposals.utils.project.auto_create_project_on_won"


class TestAutoProjectOnWon(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls._q = []
		cls._p = []
		cls.company = get_test_company()
		if not cls.company:
			raise unittest.SkipTest("No Company on test site.")
		cls._phases = ensure_test_phases()  # DISC(10), IMPL(20), GOLIVE(30)
		cls._fy = ensure_current_fiscal_year()
		cls.price_list = get_test_price_list()
		cls.cc = get_test_cost_center(cls.company)
		ig = get_test_item_group()
		cg = frappe.db.get_value("Customer Group", {"is_group": 0}, "name")
		terr = frappe.db.get_value("Territory", {}, "name")
		if not cg:
			raise unittest.SkipTest("No Customer Group on test site.")
		if not frappe.db.exists("Customer", CUST):
			frappe.get_doc(
				{"doctype": "Customer", "customer_name": CUST, "customer_group": cg, "territory": terr}
			).insert(ignore_permissions=True)
		get_test_uom("Nos")  # garantiza la UOM HABILITADA (autocontenido; no depende del orden de la suite)
		for code in (ITEM_OK, ITEM_NOPHASE):
			if not frappe.db.exists("Item", code):
				frappe.get_doc(
					{
						"doctype": "Item",
						"item_code": code,
						"item_name": code,
						"item_group": ig,
						"stock_uom": "Nos",
						"is_stock_item": 0,
						"is_sales_item": 1,
						"is_purchase_item": 0,
					}
				).insert(ignore_permissions=True)
			# No comprable: este módulo prueba la creación de Project, no abastecimiento (fuerza aunque exista).
			# Overhaul NCE: behavior one_time a nivel Item → resuelve sin depender del Proposal Settings.
			frappe.db.set_value(
				"Item", code, {"is_purchase_item": 0, "proposal_economic_behavior": "one_time"}
			)
		# Item COMPRABLE sin Scope propio (licencia/hardware): valida que llega a Ganada sin configurar nada
		# de abastecimiento (ADR-0026: el bloqueo `sin_compra` fue eliminado).
		if not frappe.db.exists("Item", ITEM_BUY):
			frappe.get_doc(
				{
					"doctype": "Item",
					"item_code": ITEM_BUY,
					"item_name": ITEM_BUY,
					"item_group": ig,
					"stock_uom": "Nos",
					"is_stock_item": 0,
					"is_sales_item": 1,
					"is_purchase_item": 1,
				}
			).insert(ignore_permissions=True)
		frappe.db.set_value(
			"Item", ITEM_BUY, {"is_purchase_item": 1, "proposal_economic_behavior": "one_time"}
		)
		if not frappe.db.exists("Proposal Template", TEMPLATE):
			frappe.get_doc(
				{"doctype": "Proposal Template", "template_name": TEMPLATE, "description": "t"}
			).insert(ignore_permissions=True)
		# ITEM_OK: 2 scope con fase; ITEM_NOPHASE: 1 scope SIN fase (visible → ejecutable → bloquea preflight).
		for i, (code, item, phase) in enumerate(
			[("_AW_S1", ITEM_OK, "DISC"), ("_AW_S2", ITEM_OK, "IMPL"), ("_AW_SNP", ITEM_NOPHASE, None)],
			start=1,
		):
			if not frappe.db.exists("Scope Item", code):
				d = {
					"doctype": "Scope Item",
					"code": code,
					"title": code,
					"sequence": i,
					"erpnext_item": item,
					"estimated_hours": 4,
					"enabled": 1,
					"visible_in_proposal": 1,
				}
				if phase:
					d["phase"] = phase
				frappe.get_doc(d).insert(ignore_permissions=True)
		cls.company_b = cls._ensure_company_b()

	@classmethod
	def _ensure_company_b(cls):
		if not frappe.db.exists("Company", CO_B):
			frappe.get_doc(
				{
					"doctype": "Company",
					"company_name": CO_B,
					"abbr": CO_B_ABBR,
					"default_currency": "MXN",
					"country": "Mexico",
				}
			).insert(ignore_permissions=True)
		return CO_B

	@classmethod
	def tearDownClass(cls):
		# Sales Orders ligadas a las Quotations de prueba → borrar ANTES que Quotations/Projects (enlaces).
		for q in cls._q:
			for so in frappe.get_all(
				"Sales Order Item", filters={"prevdoc_docname": q}, pluck="parent", distinct=True
			):
				if frappe.db.exists("Sales Order", so):
					try:
						d = frappe.get_doc("Sales Order", so)
						if d.docstatus == 1:
							d.flags.ignore_linked_doctypes = True
							d.cancel()
						frappe.delete_doc("Sales Order", so, force=True, ignore_permissions=True)
					except Exception:
						pass
		for p in cls._p:
			for t in frappe.get_all("Task", filters={"project": p}, pluck="name"):
				try:
					frappe.delete_doc("Task", t, force=True, ignore_permissions=True)
				except Exception:
					pass
			if frappe.db.exists("Project", p):
				try:
					frappe.delete_doc("Project", p, force=True, ignore_permissions=True)
				except Exception:
					pass
		for n in cls._q:
			if frappe.db.exists("Quotation", n):
				try:
					d = frappe.get_doc("Quotation", n)
					if d.docstatus == 1:
						d.flags.ignore_linked_doctypes = True
						d.cancel()
					frappe.delete_doc("Quotation", n, force=True, ignore_permissions=True)
				except Exception:
					pass
		for company in (cls.company, CO_B):
			name = frappe.db.get_value("Proposal Settings", {"company": company}, "name")
			if name:
				frappe.delete_doc("Proposal Settings", name, force=True, ignore_permissions=True)
		for code in frappe.get_all("Scope Item", filters={"code": ["like", "_AW_%"]}, pluck="name"):
			frappe.delete_doc("Scope Item", code, force=True, ignore_permissions=True)
		if frappe.db.exists("Proposal Template", TEMPLATE):
			frappe.delete_doc("Proposal Template", TEMPLATE, force=True, ignore_permissions=True)
		cleanup_test_phases(getattr(cls, "_phases", None))
		cleanup_fiscal_year(getattr(cls, "_fy", None))
		super().tearDownClass()

	def tearDown(self):
		# Aislar el toggle por test.
		for company in (self.company, CO_B):
			name = frappe.db.get_value("Proposal Settings", {"company": company}, "name")
			if name:
				frappe.delete_doc("Proposal Settings", name, force=True, ignore_permissions=True)

	# ── Helpers ──────────────────────────────────────────────────────────────

	def _set_toggle(self, company, on):
		name = frappe.db.get_value("Proposal Settings", {"company": company}, "name")
		s = frappe.get_doc("Proposal Settings", name) if name else frappe.new_doc("Proposal Settings")
		s.company = company
		s.auto_create_project_on_won = 1 if on else 0
		s.flags.ignore_permissions = True
		s.save(ignore_permissions=True)

	def _quotation(self, company, cc, item=ITEM_OK, submit=True):
		doc = frappe.get_doc(
			{
				"doctype": "Quotation",
				"quotation_to": "Customer",
				"party_name": CUST,
				"proposal_group": "AW-" + frappe.generate_hash(length=6),
				"company": company,
				"currency": "MXN",
				"selling_price_list": self.price_list,
				"transaction_date": frappe.utils.today(),
				"proposal_template": TEMPLATE,
				"proposal_cost_center": cc,
				"proposal_title": "AW " + frappe.generate_hash(length=4),
				"items": [{"item_code": item, "item_name": item, "qty": 1, "rate": 1000, "uom": "Nos"}],
			}
		)
		doc.insert(ignore_permissions=True, ignore_mandatory=True)
		self.__class__._q.append(doc.name)
		if submit:
			doc.reload()
			doc.flags.ignore_mandatory = True
			doc.flags.ignore_links = True
			doc.submit()
		return doc.name

	def _transition(self, quotation_name, new_state, from_state="Enviada al Cliente"):
		"""Fuerza el estado previo persistido y guarda con el nuevo estado → dispara el detector de
		transición en `validate`. Devuelve la lista de llamadas capturadas de `frappe.enqueue`."""
		frappe.db.set_value("Quotation", quotation_name, "workflow_state", from_state, update_modified=False)
		captured = []
		orig = frappe.enqueue

		def _spy(*a, **k):
			captured.append((a, k))

		frappe.enqueue = _spy
		try:
			doc = frappe.get_doc("Quotation", quotation_name)
			doc.workflow_state = new_state
			doc.save(ignore_permissions=True)
		finally:
			frappe.enqueue = orig
		return captured

	def _enqueued_job(self, captured, quotation_name):
		for a, k in captured:
			if a and a[0] == JOB_PATH and k.get("quotation_name") == quotation_name:
				return k
		return None

	def _track_project(self, quotation_name):
		p = frappe.db.get_value("Quotation", quotation_name, "proposal_project")
		if p:
			self.__class__._p.append(p)
		return p

	# ── Tests ────────────────────────────────────────────────────────────────

	def test_1_project_enqueued_unconditionally(self):
		# Invariante nueva (opción A): toda Ganada crea Project. El toggle `auto_create_project_on_won` quedó
		# DEPRECADO → la creación se encola SIEMPRE, incluso con el toggle (ignorado) en OFF.
		self._set_toggle(self.company, on=False)
		q = self._quotation(self.company, self.cc)
		captured = self._transition(q, "Ganada")
		self.assertIsNotNone(
			self._enqueued_job(captured, q), "creación incondicional: debe encolar aunque el toggle esté OFF"
		)

	def test_2_enqueues_after_commit(self):
		q = self._quotation(self.company, self.cc)
		captured = self._transition(q, "Ganada")
		job = self._enqueued_job(captured, q)
		self.assertIsNotNone(job, "debe encolar el job de creación del Project")
		self.assertTrue(job.get("enqueue_after_commit"), "debe ser enqueue_after_commit=True (post-commit)")

	def test_2b_job_creates_project(self):
		self._set_toggle(self.company, on=True)
		q = self._quotation(self.company, self.cc)
		frappe.db.set_value("Quotation", q, "workflow_state", "Ganada", update_modified=False)
		auto_create_project_on_won(q)
		proj = self._track_project(q)
		self.assertTrue(proj and frappe.db.exists("Project", proj), "el job crea el Project")

	def test_3_existing_project_not_duplicated(self):
		self._set_toggle(self.company, on=True)
		q = self._quotation(self.company, self.cc)
		frappe.db.set_value("Quotation", q, "workflow_state", "Ganada", update_modified=False)
		auto_create_project_on_won(q)
		proj = self._track_project(q)
		n_projects = frappe.db.count("Project")
		auto_create_project_on_won(q)  # 2ª ejecución
		self.assertEqual(frappe.db.get_value("Quotation", q, "proposal_project"), proj)
		self.assertEqual(frappe.db.count("Project"), n_projects, "no duplica Project")

	def test_4_sin_fase_builds_project(self):
		# La fase dejó de ser obligatoria: un scope ejecutable SIN fase YA no bloquea; el job crea el Project
		# (su hija cuelga del padre-Item, sin fase).
		self._set_toggle(self.company, on=True)
		q = self._quotation(self.company, self.cc, item=ITEM_NOPHASE)  # scope sin fase
		frappe.db.set_value("Quotation", q, "workflow_state", "Ganada", update_modified=False)
		auto_create_project_on_won(q)  # ya no bloquea por falta de fase
		proj = frappe.db.get_value("Quotation", q, "proposal_project")
		self.assertTrue(proj, "debe crear el Project (scope sin fase es construible)")
		self.assertTrue(frappe.db.exists("Task", {"project": proj, "is_group": 0}))

	def test_4b_transition_to_ganada_builds_sin_fase(self):
		# Un programa con scope sin fase SÍ se construye: la TRANSICIÓN a Ganada procede (fase opcional) en
		# vez de bloquear. El fail-closed vivo se conserva para template ausente o Project Type ambiguo; el
		# abastecimiento ya NO impone prerrequisito (ADR-0026).
		self._set_toggle(self.company, on=True)
		q = self._quotation(self.company, self.cc, item=ITEM_NOPHASE)
		self._transition(q, "Ganada")  # no debe lanzar
		self.assertEqual(
			frappe.db.get_value("Quotation", q, "workflow_state"),
			"Ganada",
			"la transición a Ganada procede con scope sin fase",
		)

	def test_4c_purchasable_without_config_reaches_ganada_and_builds(self):
		# Regresión ADR-0026 (criterio SAL-QTN-2026-00024): un Item COMPRABLE sin Scope propio y SIN ninguna
		# configuración de abastecimiento llega a «Ganada» sin bloqueo `sin_compra` (eliminado) y construye su
		# Project con la Task operativa «Entregar — <item>» (no una Task de compra).
		q = self._quotation(self.company, self.cc, item=ITEM_BUY)
		self._transition(q, "Ganada")  # no debe lanzar (antes: bloqueo sin_compra)
		self.assertEqual(
			frappe.db.get_value("Quotation", q, "workflow_state"),
			"Ganada",
			"un comprable sin config llega a Ganada (sin_compra eliminado)",
		)
		frappe.db.set_value("Quotation", q, "workflow_state", "Ganada", update_modified=False)
		auto_create_project_on_won(q)
		proj = self._track_project(q)
		self.assertTrue(proj, "debe crear el Project")
		subs = frappe.get_all("Task", filters={"project": proj, "is_group": 0}, pluck="subject")
		self.assertTrue(any(s.startswith("Entregar — ") for s in subs), subs)
		self.assertFalse(any(s.startswith("Comprar") for s in subs), subs)

	def test_4d_publishes_realtime_on_create(self):
		# Punto 1 (feedback async): el job post-commit emite `erpnext_proposals_project_created` al usuario
		# con el project y su NOMBRE descriptivo, para que el cliente muestre el aviso con enlace.
		q = self._quotation(self.company, self.cc, item=ITEM_BUY)
		frappe.db.set_value("Quotation", q, "workflow_state", "Ganada", update_modified=False)
		captured = []

		def _spy(*a, **k):
			event = a[0] if a else k.get("event")
			msg = a[1] if len(a) > 1 else k.get("message")
			captured.append((event, msg))

		orig = frappe.publish_realtime
		frappe.publish_realtime = _spy
		try:
			auto_create_project_on_won(q)
		finally:
			frappe.publish_realtime = orig
		self._track_project(q)
		evs = [m for (e, m) in captured if e == "erpnext_proposals_project_created"]
		self.assertTrue(evs, "debe emitir el evento de creación del Project")
		self.assertEqual(evs[0]["quotation"], q)
		self.assertTrue(evs[0].get("project"))
		self.assertTrue(evs[0].get("project_name"), "el evento incluye el nombre descriptivo")

	def test_5_normal_save_without_transition_does_not_enqueue(self):
		# Borrador (no submitted): un re-guardado sin cambio de estado (old == new == Borrador) no es
		# transición → no encola. (Un Borrador evita el guard de inmutabilidad de propuestas submitted.)
		self._set_toggle(self.company, on=True)
		q = self._quotation(self.company, self.cc, submit=False)
		captured = []
		orig = frappe.enqueue
		frappe.enqueue = lambda *a, **k: captured.append((a, k))
		try:
			doc = frappe.get_doc("Quotation", q)
			doc.save(ignore_permissions=True)
		finally:
			frappe.enqueue = orig
		self.assertIsNone(self._enqueued_job(captured, q), "un save sin transición no debe encolar")

	def test_6_transition_to_other_state_does_not_enqueue(self):
		self._set_toggle(self.company, on=True)
		q = self._quotation(self.company, self.cc)
		captured = self._transition(q, "Enviada al Cliente", from_state="Aprobada")
		self.assertIsNone(self._enqueued_job(captured, q), "transición a otro estado no debe encolar")

	def test_7_unconditional_across_companies(self):
		# El gating per-company del toggle quedó DEPRECADO: ambas Companies crean Project (incondicional),
		# independientemente del valor (ignorado) del toggle.
		self._set_toggle(self.company, on=True)
		self._set_toggle(CO_B, on=False)
		qa = self._quotation(self.company, self.cc)
		cc_b = get_test_cost_center(CO_B)
		qb = self._quotation(CO_B, cc_b)
		ca = self._transition(qa, "Ganada")
		cb = self._transition(qb, "Ganada")
		self.assertIsNotNone(self._enqueued_job(ca, qa), "Company A encola (incondicional)")
		self.assertIsNotNone(self._enqueued_job(cb, qb), "Company B también encola (incondicional)")

	# ── Handoff de Sales Order (issue #39, extensión) ─────────────────────────
	def _set_so_toggles(self, company, create=True, submit=False):
		name = frappe.db.get_value("Proposal Settings", {"company": company}, "name")
		s = frappe.get_doc("Proposal Settings", name) if name else frappe.new_doc("Proposal Settings")
		s.company = company
		s.auto_create_sales_order_on_won = 1 if create else 0
		s.auto_submit_sales_order_on_won = 1 if submit else 0
		s.flags.ignore_permissions = True
		s.save(ignore_permissions=True)

	def _so_for(self, q):
		return frappe.db.get_value(
			"Sales Order Item", {"prevdoc_docname": q, "docstatus": ["<", 2]}, "parent"
		)

	def _won(self, item=ITEM_OK):
		q = self._quotation(self.company, self.cc, item=item)
		frappe.db.set_value("Quotation", q, "workflow_state", "Ganada", update_modified=False)
		return q

	def test_so_mode_off_no_sales_order(self):
		self._set_so_toggles(self.company, create=False)
		q = self._won()
		auto_create_project_on_won(q)
		self._track_project(q)
		self.assertIsNone(self._so_for(q), "generación automática OFF → OV manual (no se crea)")

	def test_so_mode_draft(self):
		self._set_so_toggles(self.company, create=True, submit=False)
		q = self._won()
		auto_create_project_on_won(q)
		proj = self._track_project(q)
		so = self._so_for(q)
		self.assertTrue(so, "se crea la OV")
		so_doc = frappe.get_doc("Sales Order", so)
		self.assertEqual(so_doc.docstatus, 0, "OV en borrador")
		self.assertEqual(so_doc.project, proj, "OV.project = Project")
		self.assertEqual(so_doc.cost_center, self.cc, "centro de costo en cabecera")
		self.assertTrue(all(it.cost_center == self.cc for it in so_doc.items), "centro de costo en renglones")
		self.assertEqual(frappe.db.get_value("Project", proj, "sales_order"), so, "Project↔OV enlazado")

	def test_so_mode_submit(self):
		self._set_so_toggles(self.company, create=True, submit=True)
		q = self._won()
		auto_create_project_on_won(q)
		self._track_project(q)
		so = self._so_for(q)
		self.assertTrue(so)
		self.assertEqual(frappe.get_doc("Sales Order", so).docstatus, 1, "OV formalizada")

	def test_so_cost_center_authoritative_over_company_default(self):
		"""Regresión (fallo de CI): si la Company declara un centro de costo por defecto DISTINTO al de la
		propuesta, el mapeo nativo pre-asigna ESE default a los renglones de la OV y el hook (fill-if-empty)
		no lo corrige. La OV creada automáticamente debe IMPONER el CC de la propuesta en cabecera y renglones.
		Reproduce el escenario del sitio fresco de CI (Company.cost_center seteado por create_default_cost_center,
		distinto al leaf que devuelve get_test_cost_center)."""
		abbr = frappe.get_cached_value("Company", self.company, "abbr")
		root = frappe.db.get_value("Cost Center", {"company": self.company, "is_group": 1}, "name")
		alt = f"_AW Default CC - {abbr}"
		created = False
		if not frappe.db.exists("Cost Center", alt):
			frappe.get_doc(
				{
					"doctype": "Cost Center",
					"cost_center_name": "_AW Default CC",
					"parent_cost_center": root,
					"company": self.company,
					"is_group": 0,
				}
			).insert(ignore_permissions=True)
			created = True
		self.assertNotEqual(alt, self.cc)  # precondición: el default difiere del CC de la propuesta
		prev_default = frappe.db.get_value("Company", self.company, "cost_center")
		frappe.db.set_value("Company", self.company, "cost_center", alt)
		try:
			self._set_so_toggles(self.company, create=True, submit=False)
			q = self._won()
			auto_create_project_on_won(q)
			self._track_project(q)
			so_doc = frappe.get_doc("Sales Order", self._so_for(q))
			self.assertEqual(so_doc.cost_center, self.cc, "cabecera = CC de la propuesta")
			self.assertTrue(
				all(it.cost_center == self.cc for it in so_doc.items),
				"renglones = CC de la propuesta (no el default de Company)",
			)
		finally:
			frappe.db.set_value("Company", self.company, "cost_center", prev_default or "")
			if created:
				try:
					frappe.delete_doc("Cost Center", alt, force=True, ignore_permissions=True)
				except Exception:
					pass

	def test_so_idempotent_retry(self):
		self._set_so_toggles(self.company, create=True)
		q = self._won()
		auto_create_project_on_won(q)
		self._track_project(q)
		so1 = self._so_for(q)
		auto_create_project_on_won(q)  # reintento
		n = len(
			frappe.get_all("Sales Order Item", filters={"prevdoc_docname": q}, pluck="parent", distinct=True)
		)
		self.assertEqual(n, 1, "no duplica OV en reintentos")
		self.assertEqual(self._so_for(q), so1)

	def test_so_existing_manual_not_duplicated(self):
		from erpnext.selling.doctype.quotation.quotation import make_sales_order

		self._set_so_toggles(self.company, create=True)
		q = self._won()
		so = make_sales_order(q)
		so.delivery_date = so.transaction_date  # lo captura el usuario en la GUI
		so.flags.ignore_permissions = True
		so.insert(ignore_permissions=True)  # OV manual previa
		auto_create_project_on_won(q)
		self._track_project(q)
		n = len(
			frappe.get_all("Sales Order Item", filters={"prevdoc_docname": q}, pluck="parent", distinct=True)
		)
		self.assertEqual(n, 1, "respeta la OV manual previa, no duplica")

	def test_so_email_independent_of_doc_failures(self):
		import erpnext_proposals.erpnext_proposals.utils.project as projmod
		import erpnext_proposals.erpnext_proposals.utils.workflow_validations as wfmod

		self._set_so_toggles(self.company, create=True)
		q = self._won()
		calls = {"email": 0}

		def _boom(*a, **k):
			raise RuntimeError("fallo simulado de documento")

		def _spy_mail(doc):
			calls["email"] += 1

		o_proj, o_so, o_mail = (
			projmod._create_project_on_won,
			projmod._maybe_create_sales_order_on_won,
			wfmod._maybe_enqueue_won_notification,
		)
		projmod._create_project_on_won = _boom
		projmod._maybe_create_sales_order_on_won = _boom
		wfmod._maybe_enqueue_won_notification = _spy_mail
		try:
			auto_create_project_on_won(q)  # NO debe propagar
		finally:
			projmod._create_project_on_won = o_proj
			projmod._maybe_create_sales_order_on_won = o_so
			wfmod._maybe_enqueue_won_notification = o_mail
		self.assertEqual(calls["email"], 1, "el correo se encola pese a fallos de Project y OV")

	def test_so_submit_failure_keeps_draft(self):
		from erpnext.selling.doctype.sales_order.sales_order import SalesOrder

		self._set_so_toggles(self.company, create=True, submit=True)
		q = self._won()
		orig = SalesOrder.on_submit

		def _boom(self):
			raise frappe.ValidationError("submit simulado falla")

		SalesOrder.on_submit = _boom
		try:
			auto_create_project_on_won(q)  # NO debe propagar
		finally:
			SalesOrder.on_submit = orig
		self._track_project(q)
		so = self._so_for(q)
		self.assertTrue(so, "la OV existe")
		self.assertEqual(
			frappe.get_doc("Sales Order", so).docstatus, 0, "se conserva en borrador tras fallo de submit"
		)

	def test_email_render_with_and_without_docs(self):
		from erpnext_proposals.erpnext_proposals.utils.won_notification import _render_won_email

		self._set_so_toggles(self.company, create=True)
		q = self._won()
		auto_create_project_on_won(q)
		proj = self._track_project(q)
		so = self._so_for(q)
		qdoc = frappe.get_doc("Quotation", q)
		pdoc = frappe.get_doc("Project", proj)
		sodoc = frappe.get_doc("Sales Order", so)
		# Con Project y OV: ambos bloques presentes.
		_s, m = _render_won_email(qdoc, pdoc, sodoc, None)
		self.assertIn(q, m)
		self.assertIn(proj, m)
		self.assertIn(so, m)
		self.assertIn("Orden de Venta", m)
		# Sin Project ni OV: solo la Quotation; sin esos bloques.
		_s2, m2 = _render_won_email(qdoc, None, None, None)
		self.assertIn(q, m2)
		self.assertNotIn(proj, m2)
		self.assertNotIn(so, m2)
		self.assertNotIn("Orden de Venta", m2)
		# NUNCA información de fallos técnicos en el correo.
		for bad in ("Traceback", "traceback", "excepci", "fallo", "falló"):
			self.assertNotIn(bad, m)
			self.assertNotIn(bad, m2)


if __name__ == "__main__":
	unittest.main()

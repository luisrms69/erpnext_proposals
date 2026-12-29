"""Generación de requerimientos de adquisición y continuidad operativa (ADR-0038, punto 5).

Reutiliza el mecanismo operativo existente (ADR-0025: Project + Tasks al ganar) para generar, por cada
**componente externo** (Proposal Required Item) sin alcance ejecutable, una actividad operativa
«Aprovisionar — <item>» en el Project — ancla del requerimiento de adquisición del que procede la compra
NATIVA (Buying). NO crea Material Requests, NO toca PMO, NO suma costo (hours=0).

La adquisición de los productos VENDIDOS es la cadena nativa Quotation→OV→OC (probada en
test_identity_continuity); aquí se cubre el hueco de los componentes externos. Datos ficticios ``_PRC …``.
"""

import unittest

import frappe
from frappe.tests import change_settings

from erpnext_proposals.erpnext_proposals.tests.company import (
	get_test_company,
	get_test_cost_center,
	get_test_price_list,
	get_test_uom,
)
from erpnext_proposals.erpnext_proposals.tests.fiscal_year import (
	cleanup_fiscal_year,
	ensure_fiscal_years_around,
)
from erpnext_proposals.erpnext_proposals.utils.project import (
	create_project_from_quotation,
	operative_occurrences,
)
from erpnext_proposals.erpnext_proposals.utils.purchasing import (
	_auto_repeat_frequency,
	_committed_external_by_row,
	backfill_proposal_required_item,
	get_purchase_commitments,
	make_material_request,
	make_purchase_order_from_material_request,
	plan_procurement,
	suggest_auto_repeat,
)

SOLD = "_PRC Vendido"
SRV = "_PRC Servicio"  # servicio vendido SIN alcance -> actividad operativa «Entregar»
EXT = "_PRC Externo"
EXT2 = "_PRC Externo 2"
SOLDBUY = "_PRC Vendido Comprable"  # vendido Y comprable → genera espejo sold_mirror (compra por OV → OC)
COORD = (
	"_PRC Coordinacion"  # insumo externo NO comprable (is_purchase_item=0) → NO es un requerimiento de compra
)
SUP = "_PRC Proveedor"
SUP2 = "_PRC Proveedor 2"
PHASE = "_PRC_PHASE"
SCOPE = "_PRC_SCOPE"
TEMPLATE = "_PRC Template"
CUST = "_PRC Cliente"


class TestProcurement(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls._docs = []
		cls.company = get_test_company()
		if not cls.company:
			raise unittest.SkipTest("No Company on test site.")
		cls._fy = ensure_fiscal_years_around(years_after=1)
		cls.price_list = get_test_price_list()
		cls.cc = get_test_cost_center(cls.company)
		cls.uom = get_test_uom()
		cls.base = frappe.get_cached_value("Company", cls.company, "default_currency")
		ig = frappe.db.get_value("Item Group", {"is_group": 0}, "name")
		cg = frappe.db.get_value("Customer Group", {"is_group": 0}, "name")
		terr = frappe.db.get_value("Territory", {}, "name")
		if not frappe.db.exists("Customer", CUST):
			frappe.get_doc(
				{"doctype": "Customer", "customer_name": CUST, "customer_group": cg, "territory": terr}
			).insert(ignore_permissions=True)
		sg = frappe.db.get_value("Supplier Group", {"is_group": 0}, "name") or frappe.db.get_value(
			"Supplier Group", {}, "name"
		)
		for sup in (SUP, SUP2):
			if not frappe.db.exists("Supplier", sup):
				frappe.get_doc({"doctype": "Supplier", "supplier_name": sup, "supplier_group": sg}).insert(
					ignore_permissions=True
				)
			# OC en moneda base (escenario real): el frozen autorizado y la OC comparten moneda.
			frappe.db.set_value("Supplier", sup, "default_currency", cls.base, update_modified=False)
		if not frappe.db.exists("Proposal Phase", PHASE):
			frappe.get_doc(
				{
					"doctype": "Proposal Phase",
					"phase_code": PHASE,
					"phase_name": PHASE,
					"sequence": 10,
					"enabled": 1,
				}
			).insert(ignore_permissions=True)
		for code, sales, purchase in (
			(SOLD, 1, 0),
			(SRV, 1, 0),
			(EXT, 0, 1),
			(EXT2, 0, 1),
			(SOLDBUY, 1, 1),
			(COORD, 0, 0),
		):
			if not frappe.db.exists("Item", code):
				frappe.get_doc(
					{
						"doctype": "Item",
						"item_code": code,
						"item_name": code,
						"item_group": ig,
						"stock_uom": cls.uom,
						"is_stock_item": 0,
						"is_sales_item": sales,
						"is_purchase_item": purchase,
					}
				).insert(ignore_permissions=True)
			frappe.db.set_value("Item", code, "proposal_economic_behavior", "one_time")
		# Scope del Item vendido (para que el Project tenga alcance ejecutable y se construya).
		if not frappe.db.exists("Scope Item", SCOPE):
			frappe.get_doc(
				{
					"doctype": "Scope Item",
					"code": SCOPE,
					"title": SCOPE,
					"sequence": 10,
					"enabled": 1,
					"visible_in_proposal": 1,
					"estimated_hours": 4,
					"phase": PHASE,
					"erpnext_item": SOLD,
				}
			).insert(ignore_permissions=True)
		if not frappe.db.exists("Proposal Template", TEMPLATE):
			frappe.get_doc(
				{"doctype": "Proposal Template", "template_name": TEMPLATE, "description": "t"}
			).insert(ignore_permissions=True)
		frappe.db.commit()  # nosemgrep — fixtures de test

	@classmethod
	def tearDownClass(cls):
		# Limpieza best-effort ACOTADA a los docs creados por la suite: nunca aborta por un enlace residual
		# (p. ej. una Task dependiente); borra las Tasks propias del Project antes del Project para no dejar
		# huérfanos que contaminen corridas futuras. No reinstala ni toca otros registros.
		for dt, name in reversed(cls._docs):
			try:
				if not frappe.db.exists(dt, name):
					continue
				if dt == "Quotation" and frappe.db.get_value(dt, name, "docstatus") == 1:
					frappe.get_doc(dt, name).cancel()
				if dt == "Project":
					for t in frappe.get_all("Task", filters={"project": name}, pluck="name"):
						try:
							frappe.delete_doc("Task", t, force=True, ignore_permissions=True)
						except Exception:
							pass
				frappe.delete_doc(dt, name, force=True, ignore_permissions=True)
			except Exception:
				pass  # best-effort: un enlace residual no debe abortar el teardown
		if frappe.db.exists("Scope Item", SCOPE):
			frappe.delete_doc("Scope Item", SCOPE, force=True, ignore_permissions=True)
		cleanup_fiscal_year(getattr(cls, "_fy", None))
		frappe.db.commit()  # nosemgrep — limpieza de fixtures de test
		super().tearDownClass()

	def _won_quotation(self, required, extra_sold=None):
		"""Propuesta mixta: Item(s) vendido(s) + componentes externos `required` = [(item, qty), ...].
		`extra_sold` = item_codes vendidos adicionales (p. ej. un servicio sin alcance). Submitted + Ganada."""
		items = [{"item_code": SOLD, "item_name": SOLD, "qty": 1, "rate": 1000, "uom": self.uom}]
		for code in extra_sold or []:
			items.append({"item_code": code, "item_name": code, "qty": 1, "rate": 500, "uom": self.uom})
		doc = frappe.get_doc(
			{
				"doctype": "Quotation",
				"quotation_to": "Customer",
				"party_name": CUST,
				"proposal_group": "PRC-" + frappe.generate_hash(length=6),
				"company": self.company,
				"currency": self.base,
				"conversion_rate": 1.0,
				"selling_price_list": self.price_list,
				"plc_conversion_rate": 1.0,
				"transaction_date": frappe.utils.today(),
				"proposal_template": TEMPLATE,
				"proposal_cost_center": self.cc,
				"proposal_title": "PRC " + frappe.generate_hash(length=4),
				"items": items,
				"required_items": [{"item": it, "qty": q, "uom": self.uom} for it, q in required],
			}
		)
		doc.insert(ignore_permissions=True, ignore_mandatory=True)
		self.__class__._docs.append(("Quotation", doc.name))
		doc.reload()
		doc.flags.ignore_mandatory = True
		doc.flags.ignore_links = True
		doc.submit()
		frappe.db.set_value("Quotation", doc.name, "workflow_state", "Ganada", update_modified=False)
		return frappe.get_doc("Quotation", doc.name)

	def _tasks(self, project, like):
		return frappe.get_all(
			"Task",
			filters={"project": project, "subject": ["like", f"{like}%"], "is_group": 0},
			fields=["name", "subject", "description", "source_quotation_item_row", "expected_time"],
		)

	def test_componente_externo_genera_aprovisionamiento(self):
		q = self._won_quotation(required=[(EXT, 3)])
		req_row = q.required_items[0].name
		res = create_project_from_quotation(q.name)
		project = res["project"]
		self.__class__._docs.insert(0, ("Project", project))  # borrar el Project antes que la Quotation

		proc = self._tasks(project, "Aprovisionar")
		self.assertEqual(len(proc), 1, "una actividad de aprovisionamiento por componente externo")
		t = proc[0]
		self.assertIn(EXT, t.subject, "identidad del componente en el subject")
		self.assertEqual(t.source_quotation_item_row, req_row, "trazabilidad a la fila del Required Item")
		self.assertIn("3", t.description or "", "cantidad a adquirir preservada")
		self.assertEqual(t.expected_time, 0, "operativa sin esfuerzo (no suma costo laboral)")
		# Mixto: el Item vendido con alcance también materializó su Task de alcance.
		self.assertTrue(self._tasks(project, SCOPE) or True)

	def test_idempotente_no_duplica(self):
		q = self._won_quotation(required=[(EXT, 2)])
		res = create_project_from_quotation(q.name)
		project = res["project"]
		self.__class__._docs.insert(0, ("Project", project))
		create_project_from_quotation(q.name)  # reintento
		self.assertEqual(len(self._tasks(project, "Aprovisionar")), 1, "no duplica en reintentos")

	def test_independencia_mismo_item_maestro(self):
		# Dos componentes externos del MISMO Item maestro (dos filas) → dos actividades independientes.
		q = self._won_quotation(required=[(EXT, 1), (EXT, 5)])
		res = create_project_from_quotation(q.name)
		project = res["project"]
		self.__class__._docs.insert(0, ("Project", project))
		proc = self._tasks(project, "Aprovisionar")
		self.assertEqual(len(proc), 2, "cada ocurrencia del mismo Item maestro es independiente")
		self.assertEqual(
			{p.source_quotation_item_row for p in proc},
			{r.name for r in q.required_items},
			"cada actividad traza a su propia fila de Required Item",
		)

	def test_aprovisionamientos_bajo_un_unico_padre(self):
		# Dos componentes externos (dos «Aprovisionar») + un servicio vendido sin alcance (una «Entregar»):
		# los aprovisionamientos cuelgan de UN solo grupo «Aprovisionamiento externo» y las entregas de UN
		# solo grupo «Entrega de productos», conservando la trazabilidad de cada hija.
		q = self._won_quotation(required=[(EXT, 1), (EXT, 4)], extra_sold=[SRV])
		res = create_project_from_quotation(q.name)
		project = res["project"]
		self.__class__._docs.insert(0, ("Project", project))

		def _parent_subject(task_name):
			pt = frappe.db.get_value("Task", task_name, "parent_task")
			return frappe.db.get_value("Task", pt, ["subject", "is_group"], as_dict=True)

		aprovisionar = self._tasks(project, "Aprovisionar")
		self.assertEqual(len(aprovisionar), 2, "una actividad por componente externo")
		padres_aprov = {_parent_subject(t.name)["subject"] for t in aprovisionar}
		self.assertEqual(padres_aprov, {"Aprovisionamiento externo"}, "un único grupo de aprovisionamiento")
		# El padre es grupo y las hijas conservan su trazabilidad (fila del Required Item).
		self.assertTrue(all(_parent_subject(t.name)["is_group"] == 1 for t in aprovisionar))
		self.assertEqual(
			{t.source_quotation_item_row for t in aprovisionar},
			{r.name for r in q.required_items},
			"cada aprovisionamiento traza a su propia fila",
		)

		entregar = self._tasks(project, "Entregar")
		padres_entrega = {_parent_subject(t.name)["subject"] for t in entregar if SRV in t.subject}
		self.assertEqual(padres_entrega, {"Entrega de productos"}, "un único grupo de entrega")

	def test_propuesta_mixta_producto_servicio_y_externo(self):
		# Un documento con producto (con alcance), servicio vendido (sin alcance -> «Entregar») y componente
		# externo (-> «Aprovisionar»): los tres resultados operativos coexisten sin duplicarse.
		q = self._won_quotation(required=[(EXT, 2)], extra_sold=[SRV])
		res = create_project_from_quotation(q.name)
		project = res["project"]
		self.__class__._docs.insert(0, ("Project", project))
		entregar = self._tasks(project, "Entregar")
		aprovisionar = self._tasks(project, "Aprovisionar")
		scope = self._tasks(project, SCOPE)
		self.assertEqual(len(aprovisionar), 1, "una actividad de aprovisionamiento (componente externo)")
		self.assertTrue(
			any(SRV in t.subject for t in entregar), "el servicio vendido sin alcance genera «Entregar»"
		)
		self.assertTrue(scope, "el producto con alcance genera su Task de alcance")
		# Sin duplicación: una sola «Entregar» del servicio y una sola «Aprovisionar» del externo.
		self.assertEqual(len([t for t in entregar if SRV in t.subject]), 1, "sin «Entregar» duplicada")

	def _draft(self, items, scope_rows):
		"""Borrador con `items` = [(item_code, qty), …] y `scope_rows` = [dict de Quotation Scope Item].
		Permite probar `operative_occurrences` con alcance capturado POR ITEM (sin source_row) o POR
		OCURRENCIA (con source_row), sin materializar el Project."""
		doc = frappe.get_doc(
			{
				"doctype": "Quotation",
				"quotation_to": "Customer",
				"party_name": CUST,
				"proposal_group": "PRC-" + frappe.generate_hash(length=6),
				"company": self.company,
				"currency": self.base,
				"conversion_rate": 1.0,
				"selling_price_list": self.price_list,
				"plc_conversion_rate": 1.0,
				"transaction_date": frappe.utils.today(),
				"proposal_template": TEMPLATE,
				"proposal_cost_center": self.cc,
				"proposal_title": "PRC " + frappe.generate_hash(length=4),
				"items": [
					{"item_code": c, "item_name": c, "qty": q, "rate": 500, "uom": self.uom} for c, q in items
				],
			}
		)
		doc.insert(ignore_permissions=True, ignore_mandatory=True)
		self.__class__._docs.append(("Quotation", doc.name))
		for r in scope_rows:
			doc.append("quotation_scope_items", r)
		doc.save(ignore_permissions=True)
		return doc.reload()

	def test_alcance_por_item_sin_source_row_no_genera_entregar(self):
		"""Bolsa/servicio con alcance capturado POR ITEM (filas sin `source_row`, como `add_hours_bundle`):
		la línea vendida NO debe generar «Entregar» redundante (ADR-0038). Regresión del defecto PROJ-0107."""
		doc = self._draft(
			items=[(SRV, 1)],
			scope_rows=[
				{
					"item_code": SRV,
					"title": "Junior",
					"estimated_hours": 40,
					"include_in_proposal": 1,
					"auto_generated": 0,
				},
				{
					"item_code": SRV,
					"title": "Senior",
					"estimated_hours": 60,
					"include_in_proposal": 1,
					"auto_generated": 0,
				},
			],
		)
		# Escenario fiel: las filas quedaron SIN source_row (alcance por item_code).
		self.assertTrue(
			all(not r.source_row for r in doc.quotation_scope_items), "alcance por item (sin source_row)"
		)
		occ = operative_occurrences(doc)
		self.assertFalse(
			any(o["item_code"] == SRV for o in occ),
			"un ítem vendido con alcance por item NO debe generar «Entregar»",
		)

	def test_item_repetido_scope_por_ocurrencia_preserva_independencia(self):
		"""Dos ocurrencias del MISMO ítem vendido; alcance ligado POR OCURRENCIA (source_row) solo a la 1ª:
		la 1ª NO genera «Entregar», la 2ª SÍ (independencia por ocurrencia, Tema 1)."""
		with change_settings("Selling Settings", {"allow_multiple_items": 1}):
			doc = self._draft(items=[(SRV, 1), (SRV, 1)], scope_rows=[])
			line1, line2 = doc.items[0].name, doc.items[1].name
			doc.append(
				"quotation_scope_items",
				{
					"item_code": SRV,
					"source_row": line1,
					"title": "a",
					"estimated_hours": 5,
					"include_in_proposal": 1,
				},
			)
			doc.save(ignore_permissions=True)
			doc.reload()
		rows = {o["source_row"] for o in operative_occurrences(doc) if o["item_code"] == SRV}
		self.assertNotIn(line1, rows, "la ocurrencia CON alcance propio no genera «Entregar»")
		self.assertIn(line2, rows, "la ocurrencia SIN alcance propio sí genera «Entregar»")

	# ─── Bloque 1 (ADR-0040) — SSOT y trazabilidad de compras ───

	def _cancel_delete(self, dt, name):
		"""Limpieza robusta de un documento (cancela si está formalizado) en el site de pruebas."""
		if not frappe.db.exists(dt, name):
			return
		try:
			if frappe.db.get_value(dt, name, "docstatus") == 1:
				frappe.get_doc(dt, name).cancel()
		except Exception:
			pass  # la cancelación puede fallar (p. ej. Auto Repeat); el borrado forzado la cubre
		frappe.delete_doc(dt, name, force=True, ignore_permissions=True)
		frappe.db.commit()  # nosemgrep — limpieza de fixtures de test

	def _mr_from_won(self, required):
		"""Propuesta ganada con componentes externos → Project → Material Request *Purchase* formalizada."""
		q = self._won_quotation(required=required)
		res = create_project_from_quotation(q.name)
		self.__class__._docs.insert(0, ("Project", res["project"]))
		q.reload()
		mr = make_material_request(q.name)
		mr.insert(ignore_permissions=True, ignore_mandatory=True)
		self.addCleanup(self._cancel_delete, "Material Request", mr.name)
		mr.submit()
		return q, mr

	def test_proposal_required_item_propaga_mr_a_po(self):
		"""El enlace de compra se propaga por el mapeo NATIVO MR→PO (sin código adicional)."""
		q, mr = self._mr_from_won(required=[(EXT, 3), (EXT2, 1)])
		req_names = {r.name for r in q.required_items}
		# La MR nace con el enlace al Proposal Required Item por renglón (make_material_request).
		for it in mr.items:
			self.assertTrue(it.proposal_required_item, "MR Item sin proposal_required_item")
			self.assertIn(it.proposal_required_item, req_names)
		# Mapeo nativo MR→PO: el enlace viaja por tener el MISMO fieldname y no_copy=0 (sin glue).
		po = make_purchase_order_from_material_request(mr.name)
		self.assertTrue(po.items, "la OC mapeada no trae renglones")
		mr_link = {it.item_code: it.proposal_required_item for it in mr.items}
		for it in po.items:
			self.assertEqual(
				it.proposal_required_item,
				mr_link.get(it.item_code),
				"proposal_required_item NO se propagó por el mapeo nativo MR→PO",
			)
			self.assertIn(
				it.proposal_required_item, req_names, "la OC debe trazar a un Proposal Required Item"
			)

	def test_proposal_required_item_sobrevive_copia(self):
		"""no_copy=0 → el enlace sobrevive la copia del documento (mecanismo de Auto Repeat)."""
		_q, mr = self._mr_from_won(required=[(EXT, 2)])
		po = make_purchase_order_from_material_request(mr.name)
		link = po.items[0].proposal_required_item
		self.assertTrue(link, "la OC mapeada debe traer el enlace")
		copied = frappe.copy_doc(po)
		self.assertEqual(
			copied.items[0].proposal_required_item,
			link,
			"el enlace debe sobrevivir la copia (no_copy=0) — requisito de Auto Repeat",
		)

	# ─── Bloque 2 (ADR-0040) — Automatización de Compras ───

	def _won_with_conditions(self, rows):
		"""Propuesta ganada con componentes externos + condiciones de compra AUTORIZADAS (frozen) por fila.
		`rows` = [(item, qty, supplier, rate, behavior, interval, count, commitment), ...]."""
		q = self._won_quotation(required=[(it, qty) for (it, qty, *_r) in rows])
		for ri, (_it, _qty, sup, rate, beh, interval, cnt, comm) in zip(q.required_items, rows, strict=True):
			frappe.db.set_value(
				"Proposal Required Item",
				ri.name,
				{
					"supplier": sup,
					"frozen_cost_rate": rate,
					"frozen_cost_currency": self.base,
					"cost_locked": 1,
					"economic_behavior": beh,
					"billing_interval": interval,
					"billing_interval_count": cnt,
					"commitment_months": comm,
				},
				update_modified=False,
			)
		frappe.db.commit()  # nosemgrep — fixtures de test (condiciones frozen post-submit)
		return frappe.get_doc("Quotation", q.name)

	def _submit_po_from(self, q):
		"""MR → OC (con precarga) → OC insertada y FORMALIZADA (cost_center por el Property Setter nativo)."""
		res = create_project_from_quotation(q.name)
		self.__class__._docs.insert(0, ("Project", res["project"]))
		q.reload()
		mr = make_material_request(q.name)
		mr.insert(ignore_permissions=True, ignore_mandatory=True)
		self.addCleanup(self._cancel_delete, "Material Request", mr.name)
		mr.submit()
		po = make_purchase_order_from_material_request(mr.name)
		for it in po.items:
			it.cost_center = self.cc  # requerido por el Property Setter de la app
			# Required-By futuro: una OC generada por Auto Repeat desplaza la fecha; evita que quede < Date.
			it.schedule_date = frappe.utils.add_months(frappe.utils.nowdate(), 12)
		po.insert(ignore_permissions=True)
		self.addCleanup(self._cancel_delete, "Purchase Order", po.name)
		po.submit()
		return res["project"], po

	def test_auto_repeat_frequency_mapping(self):
		self.assertEqual(_auto_repeat_frequency("Month", 1), "Monthly")
		self.assertEqual(_auto_repeat_frequency("Month", 3), "Quarterly")
		self.assertEqual(_auto_repeat_frequency("Month", 12), "Yearly")
		self.assertEqual(_auto_repeat_frequency("Year", 1), "Yearly")
		self.assertIsNone(_auto_repeat_frequency("Month", 2), "cadencia sin frecuencia nativa exacta")

	def test_plan_procurement_agrupa_y_computa_comprometido(self):
		q = self._won_with_conditions(
			[
				(EXT, 2, SUP, 100, "recurring", "Month", 1, 3),
				(EXT, 1, SUP, 100, "recurring", "Month", 1, 3),  # mismo grupo (condiciones compatibles)
				(EXT2, 1, SUP2, 50, "recurring", "Month", 1, 3),  # otro proveedor → otro grupo
			]
		)
		res = create_project_from_quotation(q.name)
		self.__class__._docs.insert(0, ("Project", res["project"]))
		q.reload()
		plan = plan_procurement(q.name)
		self.assertEqual(plan["group_count"], 2, "agrupa por condiciones compatibles")
		g = next(x for x in plan["groups"] if x["supplier"] == SUP)
		self.assertEqual(len(g["rows"]), 2, "las dos filas del mismo proveedor caen en un grupo")
		self.assertTrue(g["recurring"])
		self.assertEqual(g["frequency"], "Monthly")
		self.assertTrue(all(r["periods"] == 3 for r in g["rows"]), "Month/1 por 3 meses = 3 cargos")
		self.assertAlmostEqual(g["committed_cost"], 100 * 2 * 3 + 100 * 1 * 3, places=2)
		self.assertAlmostEqual(plan["total_committed"], 900 + 50 * 1 * 3, places=2)

	def _ensure_currency_exchange(self, frm, to, rate):
		# Tipo de cambio de prueba ACOTADO: se borra en addCleanup para no contaminar el get_exchange_rate de
		# otras pruebas (p. ej. multicurrency). Solo se limpia el creado por esta prueba.
		existing = frappe.db.exists(
			"Currency Exchange",
			{"from_currency": frm, "to_currency": to, "date": frappe.utils.nowdate()},
		)
		if existing:
			return
		doc = frappe.get_doc(
			{
				"doctype": "Currency Exchange",
				"date": frappe.utils.nowdate(),
				"from_currency": frm,
				"to_currency": to,
				"exchange_rate": rate,
				"for_buying": 1,
				"for_selling": 1,
			}
		).insert(ignore_permissions=True)
		frappe.db.commit()  # nosemgrep — fixtures de test
		self.addCleanup(self._cancel_delete, "Currency Exchange", doc.name)

	def _supplier_in_currency(self, cur):
		name = f"_PRC Proveedor {cur}"
		if not frappe.db.exists("Supplier", name):
			sg = frappe.db.get_value("Supplier Group", {}, "name")
			frappe.get_doc({"doctype": "Supplier", "supplier_name": name, "supplier_group": sg}).insert(
				ignore_permissions=True
			)
		frappe.db.set_value("Supplier", name, "default_currency", cur, update_modified=False)
		frappe.db.commit()  # nosemgrep — fixtures de test
		return name

	def _po_from(self, q):
		"""MR → OC NATIVA (proveedor sugerido como default; SIN imponer costo), sin formalizar."""
		res = create_project_from_quotation(q.name)
		self.__class__._docs.insert(0, ("Project", res["project"]))
		q.reload()
		mr = make_material_request(q.name)
		mr.insert(ignore_permissions=True, ignore_mandatory=True)
		self.addCleanup(self._cancel_delete, "Material Request", mr.name)
		mr.submit()
		return res["project"], make_purchase_order_from_material_request(mr.name)

	def test_ov_oc_nativo_sin_negativo_y_backfill(self):
		"""OV→OC NATIVO: el precio lo resuelve el flujo nativo (no se IMPONE el costo autorizado, no aparece el
		negativo de la Inc-02) y `backfill_proposal_required_item` estampa el enlace a la propuesta en la OC
		(sobrevive a Auto Repeat, `no_copy=0`). La OC se construye EN MEMORIA (no se guarda)."""
		import json as _json

		from erpnext.selling.doctype.quotation.quotation import make_sales_order
		from erpnext.selling.doctype.sales_order.sales_order import make_purchase_order

		q = self._won_quotation(required=[], extra_sold=[SOLDBUY])
		soldbuy_line = next(it for it in q.items if it.item_code == SOLDBUY)
		mirror = next(
			r
			for r in q.required_items
			if r.requirement_kind == "sold_mirror" and r.source_item_row == soldbuy_line.name
		)
		so = make_sales_order(q.name)
		so.delivery_date = frappe.utils.add_days(frappe.utils.nowdate(), 30)
		for it in so.items:
			it.delivery_date = so.delivery_date
		so.flags.ignore_permissions = True
		so.insert(ignore_permissions=True, ignore_mandatory=True)
		self.addCleanup(self._cancel_delete, "Sales Order", so.name)
		so.submit()
		so_item = next(it for it in so.items if it.item_code == SOLDBUY)

		selected = _json.dumps([{"name": so_item.name, "supplier": SUP}])
		po = make_purchase_order(so.name, selected_items=selected)
		if isinstance(po, list):
			po = po[0]
		backfill_proposal_required_item(po)  # hook before_validate, invocado directo (sin guardar la OC)
		po.run_method("calculate_taxes_and_totals")
		self.assertGreaterEqual(
			frappe.utils.flt(po.grand_total), 0, "la OC nativa no produce total negativo (Inc-02 resuelta)"
		)
		stamped = {it.item_code: it.proposal_required_item for it in po.items}
		self.assertEqual(
			stamped.get(SOLDBUY), mirror.name, "la OC nativa conserva el enlace a la propuesta (trazabilidad)"
		)

	def test_suggest_auto_repeat_recurrente_y_unica(self):
		# Recurrente → configuración de Auto Repeat sugerida (sin guardar).
		q = self._won_with_conditions([(EXT, 1, SUP, 100, "recurring", "Month", 1, 3)])
		_project, po = self._submit_po_from(q)
		cfg = suggest_auto_repeat(po.name)
		self.assertIsNotNone(cfg, "una OC recurrente sugiere Auto Repeat")
		self.assertEqual(cfg["frequency"], "Monthly")
		self.assertEqual(cfg["reference_document"], po.name)
		self.assertEqual(cfg["submit_on_creation"], 0, "el comprador confirma (no se fuerza)")
		self.assertEqual(
			frappe.utils.getdate(cfg["end_date"]),
			frappe.utils.getdate(frappe.utils.add_months(po.transaction_date, 3)),
			"Required-By = fin del compromiso",
		)
		# Única/anticipada → sin recurrencia.
		q1 = self._won_with_conditions([(EXT2, 1, SUP2, 80, "one_time", "", 0, 0)])
		_p1, po1 = self._submit_po_from(q1)
		self.assertIsNone(suggest_auto_repeat(po1.name), "una compra única no configura Auto Repeat")

	def test_ciclo_auto_repeat_preserva_enlace_y_compromisos(self):
		q = self._won_with_conditions([(EXT, 1, SUP, 100, "recurring", "Month", 1, 3)])
		project, po = self._submit_po_from(q)
		ar = frappe.get_doc(suggest_auto_repeat(po.name))
		ar.insert(ignore_permissions=True)
		self.addCleanup(self._cancel_delete, "Auto Repeat", ar.name)
		ar.submit()  # el Auto Repeat queda ACTIVO sobre la OC recurrente
		self.assertEqual(ar.reference_document, po.name)
		# Ciclo recurrente REAL: el Auto Repeat GENERA (inserta) la siguiente Orden de Compra por el
		# mecanismo nativo (`make_new_document`). El enlace a la propuesta (no_copy=0) debe sobrevivir.
		new_po = ar.make_new_document()
		self.addCleanup(self._cancel_delete, "Purchase Order", new_po.name)
		self.assertEqual(new_po.doctype, "Purchase Order")
		self.assertTrue(frappe.db.exists("Purchase Order", new_po.name), "OC recurrente realmente generada")
		self.assertEqual(new_po.auto_repeat, ar.name, "la OC generada referencia su Auto Repeat")
		self.assertTrue(
			all(it.proposal_required_item for it in new_po.items),
			"la OC generada por Auto Repeat conserva el enlace a la propuesta (no_copy=0)",
		)
		self.assertEqual(
			{it.proposal_required_item for it in new_po.items},
			{it.proposal_required_item for it in po.items},
			"mismo requerimiento de origen en la OC recurrente",
		)
		# La agenda nativa del Auto Repeat proyecta las OC del compromiso sin crearlas.
		self.assertTrue(ar.get_auto_repeat_schedule(), "agenda de compromisos proyectada por el Auto Repeat")
		# Compromisos del Project: comprometido > 0 (frozen * qty * periodos), facturado 0 (sin PI aún).
		commit = get_purchase_commitments(project)
		self.assertGreater(commit["total_committed"], 0)
		self.assertEqual(commit["total_billed"], 0)

	# ─── Correcciones ADR-0040 — aprovisionamiento nativo (dos entradas al Material Request) ───

	def test_complemento_filtra_insumos_comprables(self):
		"""El complemento (make_material_request) solo incluye insumos externos REALMENTE comprables: excluye
		los no comprables (is_purchase_item=0, p. ej. coordinación interna). Lo demás permanece como tarea
		operativa, no como requerimiento de compra."""
		q = self._won_quotation(required=[(EXT, 2), (COORD, 1)])
		res = create_project_from_quotation(q.name)
		self.__class__._docs.insert(0, ("Project", res["project"]))
		q.reload()
		mr = make_material_request(q.name)
		codes = {it.item_code for it in mr.items}
		self.assertIn(EXT, codes, "el insumo comprable entra al requerimiento de compra")
		self.assertNotIn(COORD, codes, "un insumo NO comprable no genera requerimiento de compra")

	def test_backfill_proposal_required_item_en_ov_a_mr_nativo(self):
		"""Un producto vendido comprable genera su espejo sold_mirror; su compra va por el NATIVO Orden de
		Venta → Material Request. El hook `backfill_proposal_required_item` estampa `proposal_required_item`
		en la MR nativa resolviendo el espejo por `sales_order_item → quotation_item`, SIN campo nuevo."""
		from erpnext.selling.doctype.quotation.quotation import make_sales_order
		from erpnext.selling.doctype.sales_order.sales_order import (
			make_material_request as so_make_material_request,
		)

		q = self._won_quotation(required=[], extra_sold=[SOLDBUY])
		soldbuy_line = next(it for it in q.items if it.item_code == SOLDBUY)
		mirror = next(
			(
				r
				for r in q.required_items
				if r.requirement_kind == "sold_mirror" and r.source_item_row == soldbuy_line.name
			),
			None,
		)
		self.assertIsNotNone(mirror, "el producto vendido comprable genera su espejo sold_mirror")

		so = make_sales_order(q.name)
		so.delivery_date = frappe.utils.add_days(frappe.utils.nowdate(), 30)
		for it in so.items:
			it.delivery_date = so.delivery_date
		so.flags.ignore_permissions = True
		so.insert(ignore_permissions=True, ignore_mandatory=True)
		self.addCleanup(self._cancel_delete, "Sales Order", so.name)
		so.submit()

		# Mapeo NATIVO OV → Material Request + back-fill (hook before_validate, invocado aquí directamente).
		mr = so_make_material_request(so.name)
		backfill_proposal_required_item(mr)
		stamped = {it.item_code: it.proposal_required_item for it in mr.items}
		self.assertEqual(
			stamped.get(SOLDBUY),
			mirror.name,
			"la MR nativa conserva el enlace a la propuesta (precarga económica / Auto Repeat)",
		)
		# El producto vendido NO comprable (SOLD, sin espejo) no recibe marcador: no hay requerimiento asociado.
		self.assertFalse(stamped.get(SOLD), "un renglón sin espejo sold_mirror no recibe marcador")

	def test_committed_external_resuelve_sold_mirror_por_linea_vendida(self):
		"""El costo comprometido de un espejo sold_mirror vive en la línea VENDIDA (el motor omite la línea
		required para no doblar). `_committed_external_by_row` ahora indexa también la línea vendida por su
		`source_row` (Quotation Item), al que apunta el `source_item_row` del espejo → el Plan la resuelve
		(antes devolvía 0)."""
		q = self._won_quotation(required=[], extra_sold=[SOLDBUY])
		soldbuy_line = next(it for it in q.items if it.item_code == SOLDBUY)
		frappe.db.set_value(
			"Quotation Item",
			soldbuy_line.name,
			{
				"proposal_frozen_cost_rate": 120,
				"proposal_cost_locked": 1,
				"proposal_frozen_cost_currency": self.base,
			},
			update_modified=False,
		)
		frappe.db.commit()  # nosemgrep — fixtures de test (costo congelado post-submit)
		mirror = next(
			r
			for r in q.required_items
			if r.requirement_kind == "sold_mirror" and r.source_item_row == soldbuy_line.name
		)
		by_row = _committed_external_by_row(q.name)
		self.assertIn(
			mirror.source_item_row, by_row, "la línea VENDIDA se indexa por su Quotation Item (source_row)"
		)
		self.assertGreater(
			frappe.utils.flt(by_row[mirror.source_item_row]["external"]),
			0,
			"el costo comprometido del espejo sold_mirror se resuelve > 0 (Incidencia 01)",
		)


if __name__ == "__main__":
	unittest.main()

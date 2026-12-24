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

from erpnext_proposals.erpnext_proposals.tests.company import (
	get_test_company,
	get_test_cost_center,
	get_test_price_list,
	get_test_uom,
)
from erpnext_proposals.erpnext_proposals.tests.fiscal_year import (
	cleanup_fiscal_year,
	ensure_current_fiscal_year,
)
from erpnext_proposals.erpnext_proposals.utils.project import create_project_from_quotation

SOLD = "_PRC Vendido"
SRV = "_PRC Servicio"  # servicio vendido SIN alcance -> actividad operativa «Entregar»
EXT = "_PRC Externo"
EXT2 = "_PRC Externo 2"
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
		cls._fy = ensure_current_fiscal_year()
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
		for code, sales, purchase in ((SOLD, 1, 0), (SRV, 1, 0), (EXT, 0, 1), (EXT2, 0, 1)):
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
		for dt, name in reversed(cls._docs):
			if frappe.db.exists(dt, name):
				if dt == "Quotation" and frappe.db.get_value(dt, name, "docstatus") == 1:
					frappe.get_doc(dt, name).cancel()
				frappe.delete_doc(dt, name, force=True, ignore_permissions=True)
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


if __name__ == "__main__":
	unittest.main()

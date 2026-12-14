"""Continuidad efectiva propuesta → adquisición → compra → facturación, y bolsa → Timesheets (ADR-0038 p.5).

Comprueba, mediante pruebas, que:
- La identidad particular del componente externo (fabricante / No. de parte / proveedor / descripción) y la
  trazabilidad (renglón de origen) se conservan en la actividad de aprovisionamiento.
- El requerimiento se convierte en una **Material Request NATIVA** (operador-triggered) preservando identidad
  y trazabilidad (Project) — sin auto-MR ni proceso paralelo.
- La venta continúa a la **factura nativa** (Sales Order → Sales Invoice) preservando cantidad, importe,
  descripción y referencia.
- Una **bolsa de horas** configurada continúa a Tasks del proyecto y permite **registrar horas por Timesheet**
  contra esas Tasks (continuidad nativa, sin mecanismo paralelo).

Datos ficticios ``_PCO …``.
"""

import unittest

import frappe
from frappe.tests.utils import change_settings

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
from erpnext_proposals.erpnext_proposals.utils import capture
from erpnext_proposals.erpnext_proposals.utils.project import create_project_from_quotation
from erpnext_proposals.erpnext_proposals.utils.purchasing import make_material_request

SOLD = "_PCO Vendido"
EXT = "_PCO Externo"
BUNDLE = "_PCO Bolsa"
PHASE = "_PCO_PHASE"
SCOPE = "_PCO_SCOPE"
TEMPLATE = "_PCO Template"
CUST = "_PCO Cliente"
MFR = "_PCO Fabricante"
SUP = "_PCO Proveedor"
ACT = "_PCO Actividad"


class TestProcurementContinuity(unittest.TestCase):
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
		cls.warehouse = frappe.db.get_value("Warehouse", {"company": cls.company, "is_group": 0}, "name")
		ig = frappe.db.get_value("Item Group", {"is_group": 0}, "name")
		cg = frappe.db.get_value("Customer Group", {"is_group": 0}, "name")
		terr = frappe.db.get_value("Territory", {}, "name")
		sg = frappe.db.get_value("Supplier Group", {"is_group": 0}, "name")
		if not frappe.db.exists("Customer", CUST):
			frappe.get_doc(
				{"doctype": "Customer", "customer_name": CUST, "customer_group": cg, "territory": terr}
			).insert(ignore_permissions=True)
		if not frappe.db.exists("Manufacturer", MFR):
			frappe.get_doc({"doctype": "Manufacturer", "short_name": MFR}).insert(ignore_permissions=True)
		if not frappe.db.exists("Supplier", SUP):
			frappe.get_doc({"doctype": "Supplier", "supplier_name": SUP, "supplier_group": sg}).insert(
				ignore_permissions=True
			)
		if not frappe.db.exists("Activity Type", ACT):
			frappe.get_doc({"doctype": "Activity Type", "activity_type": ACT}).insert(ignore_permissions=True)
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
		for code, sales, purchase in ((SOLD, 1, 0), (EXT, 0, 1), (BUNDLE, 1, 0)):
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
		# Descripción comercial del Item vendido → debe fluir Quotation → OV → Factura.
		frappe.db.set_value("Item", SOLD, "description", "Servicio de instalación y configuración")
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
		# Limpia Timesheets de prueba sin empleado (artefactos de corridas previas) para evitar OverlapError.
		for ts in frappe.get_all("Timesheet", filters={"employee": ["in", ["", None]]}, pluck="name"):
			if frappe.db.get_value("Timesheet", ts, "docstatus") == 1:
				frappe.get_doc("Timesheet", ts).cancel()
			frappe.delete_doc("Timesheet", ts, force=True, ignore_permissions=True)
		frappe.db.commit()  # nosemgrep — fixtures de test

	@classmethod
	def tearDownClass(cls):
		def _safe(fn):
			# La limpieza de artefactos de prueba no debe tumbar la suite por un borde de revalidación de
			# vínculos; cada operación se confirma si tiene éxito y solo se revierte a sí misma si falla.
			try:
				fn()
				frappe.db.commit()  # nosemgrep — limpieza de fixtures de test
			except Exception:
				frappe.db.rollback()

		def _cancel_delete(dt, name):
			if not frappe.db.exists(dt, name):
				return
			if frappe.db.get_value(dt, name, "docstatus") == 1:
				frappe.get_doc(dt, name).cancel()
			frappe.delete_doc(dt, name, force=True, ignore_permissions=True)

		def _by_type(t):
			return [n for (d, n) in cls._docs if d == t]

		# Orden por dependencias: dependientes primero.
		for t in ("Timesheet", "Sales Invoice", "Material Request", "Sales Order"):
			for n in _by_type(t):
				_safe(lambda t=t, n=n: _cancel_delete(t, n))
		for n in _by_type("Project"):
			if not frappe.db.exists("Project", n):
				continue
			# Las Tasks ligan al Project y a la Quotation (source_quotation) → borrarlas antes.
			for task in frappe.get_all("Task", filters={"project": n}, pluck="name"):
				_safe(lambda task=task: frappe.delete_doc("Task", task, force=True, ignore_permissions=True))
			# Soltar el vínculo Quotation.proposal_project para poder borrar el Project.
			for qn in _by_type("Quotation"):
				if (
					frappe.db.exists("Quotation", qn)
					and frappe.db.get_value("Quotation", qn, "proposal_project") == n
				):
					frappe.db.set_value("Quotation", qn, "proposal_project", None, update_modified=False)
			_safe(lambda n=n: frappe.delete_doc("Project", n, force=True, ignore_permissions=True))
		for n in _by_type("Quotation"):
			_safe(lambda n=n: _cancel_delete("Quotation", n))
		if frappe.db.exists("Scope Item", SCOPE):
			_safe(lambda: frappe.delete_doc("Scope Item", SCOPE, force=True, ignore_permissions=True))
		for n in _by_type("User"):
			_safe(lambda n=n: frappe.delete_doc("User", n, force=True, ignore_permissions=True))
		cleanup_fiscal_year(getattr(cls, "_fy", None))
		frappe.db.commit()  # nosemgrep — limpieza de fixtures de test
		super().tearDownClass()

	def _base_quotation(self, items, required=None):
		doc = frappe.get_doc(
			{
				"doctype": "Quotation",
				"quotation_to": "Customer",
				"party_name": CUST,
				"proposal_group": "PCO-" + frappe.generate_hash(length=6),
				"company": self.company,
				"currency": self.base,
				"conversion_rate": 1.0,
				"selling_price_list": self.price_list,
				"plc_conversion_rate": 1.0,
				"transaction_date": frappe.utils.today(),
				"proposal_template": TEMPLATE,
				"proposal_cost_center": self.cc,
				"proposal_title": "PCO " + frappe.generate_hash(length=4),
				"items": items,
				"required_items": required or [],
			}
		)
		doc.insert(ignore_permissions=True, ignore_mandatory=True)
		self.__class__._docs.append(("Quotation", doc.name))
		return doc

	def _win(self, doc):
		doc.reload()
		doc.flags.ignore_mandatory = True
		doc.flags.ignore_links = True
		doc.submit()
		frappe.db.set_value("Quotation", doc.name, "workflow_state", "Ganada", update_modified=False)
		return frappe.get_doc("Quotation", doc.name)

	# ── 1. Identidad y trazabilidad del componente externo en el aprovisionamiento ──
	def test_identidad_y_trazabilidad_en_aprovisionamiento(self):
		q = self._base_quotation(
			items=[{"item_code": SOLD, "item_name": SOLD, "qty": 1, "rate": 1000, "uom": self.uom}],
			required=[{"item": EXT, "qty": 2, "uom": self.uom}],
		)
		ri = q.required_items[0]
		frappe.db.set_value(
			"Proposal Required Item",
			ri.name,
			{
				"manufacturer": MFR,
				"manufacturer_part_no": "EP-9",
				"supplier": SUP,
				"description": "Switch gestionado 24p",
			},
		)
		q = self._win(q)
		res = create_project_from_quotation(q.name)
		self.__class__._docs.insert(0, ("Project", res["project"]))
		task = frappe.get_all(
			"Task",
			filters={"project": res["project"], "subject": ["like", "Aprovisionar%"], "is_group": 0},
			fields=["name", "description", "source_quotation_item_row"],
		)[0]
		self.assertEqual(task.source_quotation_item_row, ri.name, "trazabilidad al renglón de origen")
		for token in (MFR, "EP-9", SUP, "Switch gestionado 24p", "2"):
			self.assertIn(token, task.description or "", f"identidad/cantidad preservada: {token}")

	# ── 2. Continuidad a compra NATIVA: Material Request con identidad + trazabilidad ──
	def test_material_request_nativa_preserva_identidad(self):
		if not self.warehouse:
			raise unittest.SkipTest("Sin Warehouse en el site para la Material Request.")
		q = self._base_quotation(
			items=[{"item_code": SOLD, "item_name": SOLD, "qty": 1, "rate": 1000, "uom": self.uom}],
			required=[{"item": EXT, "qty": 5, "uom": self.uom}],
		)
		ri = q.required_items[0]
		frappe.db.set_value(
			"Proposal Required Item",
			ri.name,
			{"manufacturer": MFR, "manufacturer_part_no": "EP-7", "supplier": SUP},
		)
		q = self._win(q)
		res = create_project_from_quotation(q.name)
		self.__class__._docs.insert(0, ("Project", res["project"]))
		mr = make_material_request(q.name)  # mecanismo operativo (no automático)
		for it in mr.items:
			it.warehouse = self.warehouse
		mr.insert(ignore_permissions=True)  # el operador formaliza
		self.__class__._docs.insert(0, ("Material Request", mr.name))
		mr.reload()
		self.assertEqual(mr.material_request_type, "Purchase")
		self.assertEqual(mr.project, res["project"], "trazabilidad: MR ligada al Project de la propuesta")
		line = next(i for i in mr.items if i.item_code == EXT)
		self.assertEqual(line.qty, 5, "cantidad preservada")
		self.assertEqual(line.manufacturer, MFR, "fabricante preservado en la MR nativa")
		self.assertEqual(line.manufacturer_part_no, "EP-7", "No. de parte preservado")

	# ── 3. Continuidad a facturación NATIVA: Sales Order → Sales Invoice ──
	def test_facturacion_so_a_sales_invoice(self):
		from erpnext.selling.doctype.quotation.quotation import make_sales_order
		from erpnext.selling.doctype.sales_order.sales_order import make_sales_invoice

		q = self._base_quotation(
			items=[{"item_code": SOLD, "item_name": SOLD, "qty": 2, "rate": 1000, "uom": self.uom}],
		)
		q = self._win(q)
		so = make_sales_order(q.name)
		so.delivery_date = so.transaction_date
		so.flags.ignore_permissions = True
		so.insert(ignore_permissions=True)
		self.__class__._docs.insert(0, ("Sales Order", so.name))
		so.submit()
		si = make_sales_invoice(so.name)
		si.flags.ignore_permissions = True
		si.insert(ignore_permissions=True)
		self.__class__._docs.insert(0, ("Sales Invoice", si.name))
		line = next(i for i in si.items if i.item_code == SOLD)
		self.assertEqual(line.qty, 2, "cantidad preservada a factura")
		self.assertEqual(line.amount, 2000, "importe preservado a factura")
		self.assertEqual(line.so_detail, so.items[0].name, "referencia al renglón de la OV")
		self.assertTrue((line.description or "").strip(), "descripción comercial presente en la factura")

	# ── 4. Continuidad bolsa de horas → Tasks → registro por Timesheet ──
	def test_bolsa_de_horas_a_timesheet(self):
		q = self._base_quotation(
			items=[{"item_code": SOLD, "item_name": SOLD, "qty": 1, "rate": 1000, "uom": self.uom}],
		)
		# Configura la bolsa sobre el mismo documento (su actividad de ejecución se vuelve Task al ganar).
		capture.add_hours_bundle(
			q.name,
			item_code=BUNDLE,
			commercialized_hours=40,
			rate=600,
			economic={"behavior": "one_time"},
			profiles=[{"activity_type": ACT, "estimated_hours": 35, "title": "Ejecución bolsa"}],
		)
		q = self._win(frappe.get_doc("Quotation", q.name))
		res = create_project_from_quotation(q.name)
		project = res["project"]
		self.__class__._docs.insert(0, ("Project", project))
		# La actividad de la bolsa es una Task del proyecto.
		task = frappe.db.get_value(
			"Task", {"project": project, "subject": ["like", "%Ejecución bolsa%"]}, "name"
		)
		self.assertTrue(task, "la actividad de la bolsa se materializa como Task del proyecto")
		# Registro de horas NATIVO: un Timesheet contra esa Task.
		ts = frappe.get_doc(
			{
				"doctype": "Timesheet",
				"company": self.company,
				"time_logs": [
					{
						"activity_type": ACT,
						"hours": 6,
						"project": project,
						"task": task,
						"from_time": frappe.utils.now_datetime(),
					}
				],
			}
		)
		ts.insert(ignore_permissions=True)
		self.__class__._docs.insert(0, ("Timesheet", ts.name))
		self.assertEqual(ts.time_logs[0].task, task, "el Timesheet registra horas contra la Task de la bolsa")
		self.assertEqual(ts.total_hours, 6, "horas registradas en el Timesheet")

	# ── 5. Continuidad Material Request → Purchase Order (identidad, proveedor, trazabilidad) ──
	def _mr_submitted(self, required_rows):
		"""Propuesta ganada con componentes externos (required_rows = [(item, qty, mfr, part, sup), ...]);
		crea Project, genera e inserta+formaliza la Material Request. Devuelve (quotation, mr)."""
		if not self.warehouse:
			raise unittest.SkipTest("Sin Warehouse en el site.")
		q = self._base_quotation(
			items=[{"item_code": SOLD, "item_name": SOLD, "qty": 1, "rate": 1000, "uom": self.uom}],
			required=[{"item": it, "qty": qn, "uom": self.uom} for (it, qn, *_r) in required_rows],
		)
		for row, (_it, _qn, mfr, part, sup) in zip(q.required_items, required_rows, strict=True):
			frappe.db.set_value(
				"Proposal Required Item",
				row.name,
				{"manufacturer": mfr, "manufacturer_part_no": part, "supplier": sup},
			)
		q = self._win(q)
		res = create_project_from_quotation(q.name)
		self.__class__._docs.insert(0, ("Project", res["project"]))
		mr = make_material_request(q.name)
		for it in mr.items:
			it.warehouse = self.warehouse
		mr.insert(ignore_permissions=True)
		self.__class__._docs.insert(0, ("Material Request", mr.name))
		mr.submit()
		return q, mr

	def test_material_request_a_purchase_order(self):
		from erpnext_proposals.erpnext_proposals.utils.purchasing import (
			make_purchase_order_from_material_request,
		)

		q, mr = self._mr_submitted([(EXT, 4, MFR, "EP-4", SUP)])
		req_row = q.required_items[0].name
		po = make_purchase_order_from_material_request(mr.name)  # proveedor sugerido resuelto
		for it in po.items:
			it.cost_center = self.cc
		po.schedule_date = frappe.utils.today()
		po.insert(ignore_permissions=True)
		self.__class__._docs.insert(0, ("Purchase Order", po.name))
		self.assertEqual(po.supplier, SUP, "proveedor sugerido aplicado a la OC")
		line = next(i for i in po.items if i.item_code == EXT)
		self.assertEqual(line.qty, 4, "cantidad conservada a la OC")
		self.assertEqual(line.uom, self.uom, "unidad conservada")
		self.assertEqual(line.manufacturer, MFR, "fabricante conservado MR → OC")
		self.assertEqual(line.manufacturer_part_no, "EP-4", "No. de parte conservado")
		self.assertTrue(line.material_request_item, "enlace nativo OC → renglón de MR")
		self.assertIn(f"[PRI:{req_row}]", line.description or "", "trazabilidad por renglón hasta la OC")

	def test_independencia_mismo_item_maestro_en_compra(self):
		from erpnext_proposals.erpnext_proposals.utils.purchasing import (
			make_purchase_order_from_material_request,
		)

		mfr2 = MFR + " 2"
		if not frappe.db.exists("Manufacturer", mfr2):
			frappe.get_doc({"doctype": "Manufacturer", "short_name": mfr2}).insert(ignore_permissions=True)
		# Dos renglones del MISMO maestro externo (identidad distinta) en Material Request y en la OC derivada.
		# ERPNext lo bloquea salvo Buying Settings.allow_multiple_items=1 (default 0). Se habilita SOLO mientras
		# se insertan MR y OC (change_settings auto-restaura). Ver inventario Punto 26.
		with change_settings("Buying Settings", {"allow_multiple_items": 1}):
			q, mr = self._mr_submitted([(EXT, 1, MFR, "EP-A", SUP), (EXT, 2, mfr2, "EP-B", SUP)])
			rows = {r.name for r in q.required_items}
			po = make_purchase_order_from_material_request(mr.name)
			for it in po.items:
				it.cost_center = self.cc
			po.schedule_date = frappe.utils.today()
			po.insert(ignore_permissions=True)
		self.__class__._docs.insert(0, ("Purchase Order", po.name))
		self.assertEqual(len(po.items), 2, "dos renglones de compra independientes del mismo Item maestro")
		ident = {(i.manufacturer, i.manufacturer_part_no) for i in po.items}
		self.assertEqual(ident, {(MFR, "EP-A"), (mfr2, "EP-B")}, "identidad particular distinta por renglón")
		traced = set()
		for i in po.items:
			traced.update(re_pri(i.description))
		self.assertEqual(traced, rows, "cada renglón de compra traza a su propia fila de Required Item")

	# ── 6. Seguridad / consistencia de make_material_request ──
	def test_make_mr_valida_estado_y_proyecto(self):
		# Propuesta en Borrador (sin formalizar ni Project) → no genera requerimiento.
		q = self._base_quotation(
			items=[{"item_code": SOLD, "item_name": SOLD, "qty": 1, "rate": 1000, "uom": self.uom}],
			required=[{"item": EXT, "qty": 1, "uom": self.uom}],
		)
		with self.assertRaises(frappe.ValidationError):
			make_material_request(q.name)

	def test_make_mr_idempotente_sin_duplicar(self):
		if not self.warehouse:
			raise unittest.SkipTest("Sin Warehouse en el site.")
		q, _mr = self._mr_submitted([(EXT, 3, MFR, "EP-3", SUP)])
		# Segunda ejecución: el componente ya tiene MR vigente → no duplica.
		with self.assertRaises(frappe.ValidationError):
			make_material_request(q.name)

	def test_make_mr_respeta_permisos_nativos(self):
		# Un usuario sin permisos sobre los documentos no puede generar el requerimiento (control nativo,
		# sin bypass): check_permission / has_permission lanzan PermissionError.
		q = self._base_quotation(
			items=[{"item_code": SOLD, "item_name": SOLD, "qty": 1, "rate": 1000, "uom": self.uom}],
			required=[{"item": EXT, "qty": 1, "uom": self.uom}],
		)
		q = self._win(q)
		res = create_project_from_quotation(q.name)
		self.__class__._docs.insert(0, ("Project", res["project"]))
		email = "_sop_sin_permisos@example.com"
		if not frappe.db.exists("User", email):
			frappe.get_doc({"doctype": "User", "email": email, "first_name": "SOP", "roles": []}).insert(
				ignore_permissions=True
			)
		self.__class__._docs.append(("User", email))
		frappe.set_user(email)
		try:
			with self.assertRaises(frappe.PermissionError):
				make_material_request(q.name)
		finally:
			frappe.set_user("Administrator")


def re_pri(text):
	import re

	return set(re.findall(r"\[PRI:([^\]]+)\]", text or ""))


if __name__ == "__main__":
	unittest.main()

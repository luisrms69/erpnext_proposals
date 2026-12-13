# Copyright (c) 2026, Consultoria en Negocios y Aplicaciones and contributors
# For license information, please see license.txt

"""Propagación Employee.ctc → Activity Cost (ADR-0039, Etapa 3). Datos de prueba aislados."""

import unittest

import frappe
from frappe.utils import flt

from erpnext_proposals.erpnext_proposals.tests.company import get_test_company

ATA = "_Test LC Activity A"
ATB = "_Test LC Activity B"


class TestLaborCostPropagation(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.company = get_test_company()
		cls.base = frappe.db.get_value("Company", cls.company, "default_currency")
		cls.gender = frappe.db.get_value("Gender", {}, "name") or _ensure_gender()
		cls._emps = []
		cls._ats = []
		for at in (ATA, ATB):
			if not frappe.db.exists("Activity Type", at):
				frappe.get_doc({"doctype": "Activity Type", "activity_type": at}).insert(
					ignore_permissions=True
				)
			cls._ats.append(at)
		frappe.db.commit()

	@classmethod
	def tearDownClass(cls):
		for e in cls._emps:
			frappe.db.delete("Activity Cost", {"employee": e})
			frappe.db.delete(
				"Timesheet Detail",
				{
					"from_time": ["is", "set"],
					"parent": ["in", frappe.get_all("Timesheet", {"employee": e}, pluck="name") or [""]],
				},
			)
			for ts in frappe.get_all("Timesheet", {"employee": e}, pluck="name"):
				d = frappe.get_doc("Timesheet", ts)
				if d.docstatus == 1:
					d.cancel()
				frappe.delete_doc("Timesheet", ts, force=True, ignore_permissions=True)
			for pr in frappe.get_all("Employee Promotion", {"employee": e}, pluck="name"):
				d = frappe.get_doc("Employee Promotion", pr)
				if d.docstatus == 1:
					d.cancel()
				frappe.delete_doc("Employee Promotion", pr, force=True, ignore_permissions=True)
			if frappe.db.exists("Employee", e):
				frappe.delete_doc("Employee", e, force=True, ignore_permissions=True)
		for at in [*cls._ats, "_Test LC Activity C", "_Test LC Activity D"]:
			frappe.db.delete("Activity Cost", {"activity_type": at})
			if frappe.db.exists("Activity Type", at):
				frappe.delete_doc("Activity Type", at, force=True, ignore_permissions=True)
		frappe.db.commit()
		super().tearDownClass()

	# ── helpers ──
	def _mk_emp(self, ctc=0.0, status="Active", salary_currency=None):
		doc = frappe.get_doc(
			{
				"doctype": "Employee",
				"first_name": "_LC " + frappe.generate_hash(length=6),
				"company": self.company,
				"status": status,
				"gender": self.gender,
				"date_of_birth": "1990-01-01",
				"date_of_joining": "2020-01-01",
				"ctc": ctc,
			}
		)
		if salary_currency:
			doc.salary_currency = salary_currency
		doc.insert(ignore_permissions=True)
		self.__class__._emps.append(doc.name)
		return doc.name

	def _ac(self, emp, at):
		return frappe.db.get_value(
			"Activity Cost",
			{"employee": emp, "activity_type": at},
			["costing_rate", "billing_rate"],
			as_dict=True,
		)

	# ── 1: alta con ctc → AC en todas las actividades, billing 0 ──
	def test_01_create_propagates(self):
		emp = self._mk_emp(ctc=500)
		for at in (ATA, ATB):
			ac = self._ac(emp, at)
			self.assertIsNotNone(ac, f"AC creado para {at}")
			self.assertEqual(flt(ac.costing_rate), 500.0)
			self.assertEqual(flt(ac.billing_rate), 0.0, "billing_rate inicia en 0")

	# ── 2: actualizar ctc preserva billing_rate ──
	def test_02_update_preserves_billing(self):
		emp = self._mk_emp(ctc=500)
		# fijar una tarifa de venta en ATA (se conserva el costing por el guard)
		ac_name = frappe.db.get_value("Activity Cost", {"employee": emp, "activity_type": ATA}, "name")
		acd = frappe.get_doc("Activity Cost", ac_name)
		acd.billing_rate = 1200
		acd.save(ignore_permissions=True)
		# subir ctc
		d = frappe.get_doc("Employee", emp)
		d.ctc = 700
		d.save(ignore_permissions=True)
		ac = self._ac(emp, ATA)
		self.assertEqual(flt(ac.costing_rate), 700.0, "costing sigue a ctc")
		self.assertEqual(flt(ac.billing_rate), 1200.0, "billing_rate se conserva")

	# ── 3: nuevo Activity Type → AC para empleados con ctc ──
	def test_03_new_activity_type(self):
		emp = self._mk_emp(ctc=400)
		frappe.get_doc({"doctype": "Activity Type", "activity_type": "_Test LC Activity C"}).insert(
			ignore_permissions=True
		)
		ac = self._ac(emp, "_Test LC Activity C")
		self.assertIsNotNone(ac)
		self.assertEqual(flt(ac.costing_rate), 400.0)

	# ── 4: idempotencia (sin duplicados) ──
	def test_04_idempotent(self):
		emp = self._mk_emp(ctc=500)
		before = frappe.db.count("Activity Cost", {"employee": emp})
		frappe.get_doc("Employee", emp).save(ignore_permissions=True)
		after = frappe.db.count("Activity Cost", {"employee": emp})
		self.assertEqual(before, after, "re-guardar no duplica Activity Cost")

	# ── 5: ctc=0 → costing 0 en lo existente (costo indeterminado explícito) ──
	def test_05_ctc_zero(self):
		emp = self._mk_emp(ctc=500)
		d = frappe.get_doc("Employee", emp)
		d.ctc = 0
		d.save(ignore_permissions=True)
		ac = self._ac(emp, ATA)
		self.assertEqual(flt(ac.costing_rate), 0.0, "ctc=0 → costing 0")

	# ── 6: moneda inconsistente → no propaga ──
	def test_06_currency_mismatch(self):
		other = "USD" if self.base != "USD" else "INR"
		emp = self._mk_emp(ctc=500, salary_currency=other)
		self.assertIsNone(self._ac(emp, ATA), "moneda != base → no se crea Activity Cost")

	# ── 7: guard anti-deriva manual ──
	def test_07_manual_edit_guard(self):
		emp = self._mk_emp(ctc=500)
		ac_name = frappe.db.get_value("Activity Cost", {"employee": emp, "activity_type": ATA}, "name")
		acd = frappe.get_doc("Activity Cost", ac_name)
		acd.costing_rate = 999  # edición manual
		acd.billing_rate = 1500
		acd.save(ignore_permissions=True)
		ac = self._ac(emp, ATA)
		self.assertEqual(flt(ac.costing_rate), 500.0, "guard fuerza costing = ctc")
		self.assertEqual(flt(ac.billing_rate), 1500.0, "billing manual se conserva")

	# ── 8: empleado no activo → costing 0 ──
	def test_08_inactive_zeroes(self):
		emp = self._mk_emp(ctc=500)
		d = frappe.get_doc("Employee", emp)
		d.status = "Inactive"
		d.save(ignore_permissions=True)
		ac = self._ac(emp, ATA)
		self.assertEqual(flt(ac.costing_rate), 0.0, "no activo → costing 0")

	# ── 9: Employee Promotion submit/cancel propaga ──
	def test_09_promotion_submit_cancel(self):
		emp = self._mk_emp(ctc=500)
		pr = frappe.get_doc(
			{
				"doctype": "Employee Promotion",
				"employee": emp,
				"promotion_date": "2026-01-01",
				"current_ctc": 500,
				"revised_ctc": 900,
			}
		)
		pr.insert(ignore_permissions=True)
		pr.submit()
		self.assertEqual(flt(self._ac(emp, ATA).costing_rate), 900.0, "promoción propaga ctc revisado")
		pr.cancel()
		self.assertEqual(flt(self._ac(emp, ATA).costing_rate), 500.0, "cancelación revierte")

	# ── 10: Timesheet formalizado NO se altera al cambiar ctc ──
	def test_10_submitted_timesheet_frozen(self):
		emp = self._mk_emp(ctc=500)
		ts = frappe.get_doc(
			{
				"doctype": "Timesheet",
				"company": self.company,
				"employee": emp,
				"time_logs": [{"activity_type": ATA, "from_time": "2026-01-02 09:00:00", "hours": 1}],
			}
		)
		ts.insert(ignore_permissions=True)
		ts.submit()
		self.assertEqual(flt(ts.time_logs[0].costing_rate), 500.0, "TS toma el costo de Activity Cost")
		# cambiar ctc tras formalizar
		d = frappe.get_doc("Employee", emp)
		d.ctc = 800
		d.save(ignore_permissions=True)
		ts.reload()
		self.assertEqual(flt(ts.time_logs[0].costing_rate), 500.0, "TS formalizado permanece congelado")

	# ── helper Timesheet ──
	def _mk_ts(self, emp, at, hours, at2=None, submit=True, start="2026-02-02 09:00:00"):
		logs = [{"activity_type": at, "from_time": start, "hours": hours}]
		if at2:
			logs.append({"activity_type": at2, "from_time": "2026-02-10 09:00:00", "hours": hours})
		ts = frappe.get_doc(
			{"doctype": "Timesheet", "company": self.company, "employee": emp, "time_logs": logs}
		)
		ts.insert(ignore_permissions=True)
		if submit:
			ts.submit()
		return ts

	# ── 11: costo total = horas x costo individual ──
	def test_11_total_cost_hours_x_rate(self):
		emp = self._mk_emp(ctc=600)
		ts = self._mk_ts(emp, ATA, 3)
		self.assertEqual(flt(ts.time_logs[0].costing_rate), 600.0)
		self.assertEqual(flt(ts.time_logs[0].costing_amount), 1800.0, "3h x 600 = 1800")
		self.assertEqual(flt(ts.total_costing_amount), 1800.0)

	# ── 12: mismo empleado, distintas actividades → mismo costo/hora ──
	def test_12_same_employee_same_rate_across_activities(self):
		emp = self._mk_emp(ctc=550)
		ts = self._mk_ts(emp, ATA, 2, at2=ATB)
		self.assertEqual(flt(ts.time_logs[0].costing_rate), 550.0)
		self.assertEqual(flt(ts.time_logs[1].costing_rate), 550.0, "mismo costo en ambas actividades")

	# ── 13: empleados con costo distinto → costos de ejecución distintos ──
	def test_13_different_employees_different_costs(self):
		e1 = self._mk_emp(ctc=400)
		e2 = self._mk_emp(ctc=700)
		t1 = self._mk_ts(e1, ATA, 2)
		t2 = self._mk_ts(e2, ATA, 2)
		self.assertEqual(flt(t1.total_costing_amount), 800.0)
		self.assertEqual(flt(t2.total_costing_amount), 1400.0)

	# ── 14: cambio posterior de CTC → nuevo Timesheet toma el nuevo costo; el formalizado previo no ──
	def test_14_ctc_change_affects_only_new_timesheets(self):
		emp = self._mk_emp(ctc=500)
		old = self._mk_ts(emp, ATA, 1, start="2026-03-01 09:00:00")  # submitted a 500
		d = frappe.get_doc("Employee", emp)
		d.ctc = 900
		d.save(ignore_permissions=True)
		new = self._mk_ts(emp, ATA, 1, start="2026-03-02 09:00:00")  # nuevo → 900
		old.reload()
		self.assertEqual(flt(old.time_logs[0].costing_rate), 500.0, "formalizado previo congelado")
		self.assertEqual(flt(new.time_logs[0].costing_rate), 900.0, "nuevo toma el ctc actualizado")

	# ── 15: DEFICIENCIA documentada — sin CTC válido / moneda incompatible → el Timesheet NATIVO
	# asigna costo 0 SIN advertir (no hay guard de ejecución). Requiere decisión (ver reporte). ──
	def test_15_missing_or_incompatible_cost_is_zero_silently(self):
		no_ctc = self._mk_emp(ctc=0)
		ts0 = self._mk_ts(no_ctc, ATA, 4, submit=False)  # sin submit (evita 0-amount en submit)
		self.assertEqual(flt(ts0.time_logs[0].costing_rate), 0.0, "sin ctc → costo 0 (nativo, silencioso)")
		other = "USD" if self.base != "USD" else "INR"
		mism = self._mk_emp(ctc=500, salary_currency=other)
		tsm = self._mk_ts(mism, ATA, 4, submit=False)
		self.assertEqual(
			flt(tsm.time_logs[0].costing_rate), 0.0, "moneda incompatible → costo 0 (silencioso)"
		)

	# ── 16: borrador se guarda sin ctc, con advertencia ──
	def test_16_draft_saves_with_warning(self):
		emp = self._mk_emp(ctc=0)
		frappe.clear_messages()
		ts = self._mk_ts(emp, ATA, 2, submit=False)
		self.assertTrue(ts.name, "el borrador se guarda")
		msgs = " ".join(
			(m.get("message") if isinstance(m, dict) else str(m)) for m in (frappe.local.message_log or [])
		)
		self.assertIn("pendiente", msgs.lower(), "advierte costo laboral pendiente")

	# ── 17: bloqueo de formalización sin costo válido ──
	def test_17_block_submit_without_cost(self):
		emp = self._mk_emp(ctc=0)
		ts = self._mk_ts(emp, ATA, 2, submit=False)
		with self.assertRaises(frappe.ValidationError):
			ts.submit()

	# ── 18: bloqueo por moneda incompatible ──
	def test_18_block_submit_currency(self):
		other = "USD" if self.base != "USD" else "INR"
		emp = self._mk_emp(ctc=500, salary_currency=other)
		ts = self._mk_ts(emp, ATA, 2, submit=False)
		with self.assertRaises(frappe.ValidationError):
			ts.submit()

	# ── 19: una tarifa genérica de Activity Type NO oculta la ausencia de costo individual ──
	def test_19_generic_rate_does_not_mask(self):
		frappe.get_doc(
			{"doctype": "Activity Type", "activity_type": "_Test LC Activity D", "costing_rate": 999}
		).insert(ignore_permissions=True)
		emp = self._mk_emp(ctc=0)
		ts = self._mk_ts(emp, "_Test LC Activity D", 2, submit=False)
		self.assertEqual(flt(ts.time_logs[0].costing_rate), 999.0, "nativo rellena con la tarifa genérica")
		with self.assertRaises(frappe.ValidationError):
			ts.submit()

	# ── 20: corregir ctc y formalizar sin recapturar horas ──
	def test_20_fix_ctc_then_submit_same_timesheet(self):
		emp = self._mk_emp(ctc=0)
		ts = self._mk_ts(emp, ATA, 2, submit=False)
		name = ts.name
		d = frappe.get_doc("Employee", emp)
		d.ctc = 600
		d.save(ignore_permissions=True)
		ts.reload()
		ts.save(ignore_permissions=True)
		self.assertEqual(flt(ts.time_logs[0].costing_rate), 600.0, "recupera el costo tras corregir ctc")
		ts.submit()
		self.assertEqual(ts.name, name, "mismo Timesheet, sin recaptura")
		self.assertEqual(ts.docstatus, 1, "formaliza correctamente")

	# ── 21: confidencialidad — la advertencia no expone importes ──
	def test_21_warning_has_no_cost_amount(self):
		emp = self._mk_emp(ctc=0)
		frappe.clear_messages()
		self._mk_ts(emp, ATA, 2, submit=False)
		msgs = " ".join(
			(m.get("message") if isinstance(m, dict) else str(m)) for m in (frappe.local.message_log or [])
		)
		self.assertNotRegex(msgs, r"\d[\d,]*\.\d{2}", "sin importes")
		self.assertNotRegex(msgs, r"[$€]\s?\d", "sin montos con símbolo")


def _ensure_gender():
	if not frappe.db.exists("Gender", "Other"):
		frappe.get_doc({"doctype": "Gender", "gender": "Other"}).insert(ignore_permissions=True)
	return "Other"

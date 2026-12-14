import random
import string

import frappe
from frappe import _
from frappe.utils import flt, now_datetime

from erpnext_proposals.erpnext_proposals.utils.permissions import assert_can_manage_proposals

# ADR-0039: Proposal Cost Matrix es un DERIVADO de Employee.ctc, clavado por (Company, Employee Grade).
# El costo representativo de categoría = promedio aritmético del ctc (costo/hora) de los empleados ACTIVOS
# de esa (company, grade), cada empleado una vez. NO usa Activity Cost, salario ni Timesheets. No mezcla
# empresas ni monedas (ctc en moneda ≠ base de la Company se excluye). Estados: ok / warning (1 empleado) /
# incompleta (algún activo sin costo válido; el promedio parcial NO es definitivo) / sin_datos.


def _base_currency(company: str | None) -> str | None:
	return frappe.db.get_value("Company", company, "default_currency") if company else None


def _groups_from_employees() -> dict:
	"""{(company, grade): {"rates":[ctc...], "total":N}} de empleados ACTIVOS con company y grade.
	Excluye del promedio a los de moneda inconsistente o ctc<=0, pero cuentan en ``total`` (→ incompleta)."""
	groups: dict = {}
	for e in frappe.get_all(
		"Employee",
		filters={"status": "Active"},
		fields=["name", "company", "grade", "ctc", "salary_currency"],
	):
		if not e.grade or not e.company:
			continue
		g = groups.setdefault((e.company, e.grade), {"rates": [], "total": 0})
		g["total"] += 1
		base = _base_currency(e.company)
		if e.salary_currency and base and e.salary_currency != base:
			continue  # moneda inconsistente → no entra al promedio
		if flt(e.ctc) > 0:
			g["rates"].append(flt(e.ctc))
	return groups


@frappe.whitelist()
def rebuild_cost_matrix() -> dict:
	"""Reconstruye la matriz desde ``Employee.ctc`` por (Company, Employee Grade). Idempotente; conserva
	``avg_billing_rate`` (venta) y el log histórico. No borra información comercial: las categorías que
	quedaron sin empleados activos se marcan ``sin_datos`` (no se eliminan)."""
	assert_can_manage_proposals()
	run_id = _generate_run_id()
	created = updated = 0
	groups = _groups_from_employees()
	seen = set()
	for (company, grade), g in groups.items():
		valid = g["rates"]
		total = g["total"]
		if valid:
			rate = sum(valid) / len(valid)
			if len(valid) == total:
				status = "warning" if len(valid) == 1 else "ok"
				notes = _single_employee_note(len(valid))
			else:
				status = "incompleta"
				notes = _("Categoría incompleta: {0} de {1} empleados activos sin costo válido").format(
					total - len(valid), total
				)
		else:
			rate, status = 0.0, "sin_datos"
			notes = _("Sin costos válidos para la categoría")
		c, u = _upsert_grade(company, grade, flt(rate), len(valid), status, notes)
		created += c
		updated += u
		seen.add((company, grade))
	# Categorías con fila pero sin empleados activos ahora → sin_datos (conservar fila y billing; no borrar).
	for row in frappe.get_all(
		"Proposal Cost Matrix",
		filters={"grade": ["is", "set"]},
		fields=["name", "company", "grade", "status"],
	):
		if (row.company, row.grade) not in seen and row.status != "sin_datos":
			frappe.db.set_value(
				"Proposal Cost Matrix",
				row.name,
				{
					"avg_costing_rate": 0.0,
					"employee_count": 0,
					"status": "sin_datos",
					"last_updated": now_datetime(),
					"notes": _("Sin empleados activos en la categoría"),
				},
				update_modified=False,
			)
			updated += 1
	frappe.db.commit()  # nosemgrep — reconstrucción explícita del derivado
	return {"created": created, "updated": updated, "groups": len(groups), "run_id": run_id}


def rebuild_cost_matrix_for(company: str, grade: str) -> None:
	"""Recalcula SOLO la fila (company, grade) desde los empleados activos. Usado por los eventos
	(Employee.on_update) para actualización automática sin reconstrucción total. Idempotente."""
	if not company or not grade:
		return
	g = _groups_from_employees().get((company, grade))
	if not g:
		# ya no hay empleados activos en esa categoría → sin_datos si existe la fila (conserva billing/log)
		name = frappe.db.get_value("Proposal Cost Matrix", {"company": company, "grade": grade}, "name")
		if name and frappe.db.get_value("Proposal Cost Matrix", name, "status") != "sin_datos":
			frappe.db.set_value(
				"Proposal Cost Matrix",
				name,
				{
					"avg_costing_rate": 0.0,
					"employee_count": 0,
					"status": "sin_datos",
					"last_updated": now_datetime(),
					"notes": _("Sin empleados activos en la categoría"),
				},
				update_modified=False,
			)
		return
	valid, total = g["rates"], g["total"]
	if valid:
		rate = sum(valid) / len(valid)
		if len(valid) == total:
			status = "warning" if len(valid) == 1 else "ok"
			notes = _single_employee_note(len(valid))
		else:
			status = "incompleta"
			notes = _("Categoría incompleta: {0} de {1} empleados activos sin costo válido").format(
				total - len(valid), total
			)
	else:
		rate, status, notes = 0.0, "sin_datos", _("Sin costos válidos para la categoría")
	_upsert_grade(company, grade, flt(rate), len(valid), status, notes)


def get_category_cost(company: str, grade: str) -> tuple:
	"""(costing_rate, source) para el costeo laboral por categoría. Usable solo si la fila (company, grade)
	está ``ok``/``warning``. ``incompleta``/``sin_datos`` → (0, estado): el promedio parcial NO es definitivo."""
	if company and grade:
		row = frappe.db.get_value(
			"Proposal Cost Matrix",
			{"company": company, "grade": grade, "status": ["in", ["ok", "warning"]]},
			"avg_costing_rate",
		)
		if row:
			return flt(row), "matrix"
		st = frappe.db.get_value("Proposal Cost Matrix", {"company": company, "grade": grade}, "status")
		if st:
			return 0.0, st
	return 0.0, "sin_datos"


def is_matrix_populated() -> bool:
	return bool(frappe.db.count("Proposal Cost Matrix", {"status": ["in", ["ok", "warning"]]}))


def get_matrix_last_updated():
	return frappe.db.get_value("Proposal Cost Matrix", {}, "last_updated", order_by="last_updated asc")


# ── Private helpers ──────────────────────────────────────────────────────────


def _generate_run_id() -> str:
	ts = now_datetime().strftime("%Y%m%d-%H%M%S")
	suffix = "".join(random.choices(string.ascii_uppercase + string.digits, k=4))
	return f"REBUILD-{ts}-{suffix}"


def _upsert_grade(
	company: str, grade: str, avg_costing_rate: float, employee_count: int, status: str, notes: str
) -> tuple:
	"""Create/update la fila por (company, grade). **Conserva ``avg_billing_rate``** (venta). Idempotente.
	Returns (created, updated)."""
	existing = frappe.db.get_value(
		"Proposal Cost Matrix",
		{"company": company, "grade": grade},
		["name", "avg_costing_rate"],
		as_dict=True,
	)
	now = now_datetime()
	if existing:
		changed = abs(flt(existing.avg_costing_rate) - avg_costing_rate) > 0.01
		vals = {
			"avg_costing_rate": avg_costing_rate,
			"employee_count": employee_count,
			"status": status,
			"last_updated": now,
			"notes": notes,
		}
		if changed:
			vals["rate_changed_on"] = now
		frappe.db.set_value("Proposal Cost Matrix", existing.name, vals, update_modified=False)
		return 0, 1
	frappe.get_doc(
		{
			"doctype": "Proposal Cost Matrix",
			"company": company,
			"grade": grade,
			"avg_costing_rate": avg_costing_rate,
			"avg_billing_rate": 0.0,
			"employee_count": employee_count,
			"status": status,
			"last_updated": now,
			"rate_changed_on": now,
			"notes": notes,
		}
	).insert(ignore_permissions=True)
	return 1, 0


def _single_employee_note(count: int) -> str:
	if int(count or 0) == 1:
		return _("Solo 1 empleado con datos — tasa puede no ser representativa")
	return ""

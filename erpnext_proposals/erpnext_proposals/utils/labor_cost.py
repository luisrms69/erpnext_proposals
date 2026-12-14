# Copyright (c) 2026, Consultoria en Negocios y Aplicaciones and contributors
# For license information, please see license.txt

"""Propagación del costo laboral individual (ADR-0039).

SSOT = ``Employee.ctc`` (costo integral POR HORA). Este módulo lo **deriva** automáticamente hacia dos
destinos independientes: (a) ``Activity Cost`` (una fila por ``(employee, activity_type)`` con el **mismo**
costo/hora para todas las actividades del empleado), para que **Timesheets** lo resuelva de forma 100%
nativa; y (b) ``Proposal Cost Matrix`` (costo representativo por ``(Company, Employee Grade)``, promedio
aritmético del ``ctc`` de los activos — ver ``cost_matrix.py``). Mecanismo: ``doc_events`` (extensión
nativa; NO se overridea código nativo). No crea Custom Fields, DocTypes ni Activity Types.

- Idempotente y sin duplicados (upsert por ``(employee, activity_type)``; ``Activity Cost`` no tiene clave
  única, por eso se busca antes de crear).
- **Conserva ``billing_rate``** (tarifa de venta): solo administra ``costing_rate``.
- **Moneda:** si ``Employee.salary_currency`` difiere de la moneda base de la Company, NO propaga (evita un
  costo en moneda incorrecta); vacío = base.
- **Costo inexistente/0/empleado no activo:** no crea filas; las existentes de ese empleado se ponen en
  ``costing_rate=0`` (costo indeterminado explícito), conservando ``billing_rate``.
- **Anti-deriva manual:** ``enforce_activity_cost_rate`` fuerza en cada guardado de ``Activity Cost`` el
  ``costing_rate`` desde el ``ctc`` del empleado gestionado (ctc>0), conservando ``billing_rate``.

NO toca configurador, PMO ni HRMS México. No re-resuelve Timesheets formalizados (documentos submitted
no se vuelven a guardar).
"""

import frappe
from frappe import _
from frappe.utils import flt


def _base_currency(company: str | None) -> str | None:
	if not company:
		company = frappe.defaults.get_global_default("company")
	return frappe.db.get_value("Company", company, "default_currency") if company else None


def _activity_types() -> list[str]:
	"""Activity Types vigentes. Respeta ``disabled`` si el campo existe en la versión instalada."""
	if frappe.get_meta("Activity Type").has_field("disabled"):
		return frappe.get_all("Activity Type", filters={"disabled": 0}, pluck="name")
	return frappe.get_all("Activity Type", pluck="name")


def _currency_consistent(doc) -> bool:
	sal = doc.get("salary_currency")
	base = _base_currency(doc.get("company"))
	return not sal or not base or sal == base


def _set_ac_costing(employee: str, activity_type: str, costing_rate: float, create_if_missing: bool) -> None:
	"""Upsert de ``costing_rate`` en ``Activity Cost(employee, activity_type)``; conserva ``billing_rate``.

	Idempotente: no escribe si no cambia. ``create_if_missing=False`` solo actualiza filas existentes
	(usado para poner 0 cuando el costo es indeterminado, sin crear filas nuevas)."""
	name = frappe.db.get_value(
		"Activity Cost", {"employee": employee, "activity_type": activity_type}, "name"
	)
	if name:
		if flt(frappe.db.get_value("Activity Cost", name, "costing_rate")) != flt(costing_rate):
			ac = frappe.get_doc("Activity Cost", name)
			ac.costing_rate = flt(costing_rate)  # billing_rate intacto
			ac.save(ignore_permissions=True)
	elif create_if_missing:
		frappe.get_doc(
			{
				"doctype": "Activity Cost",
				"employee": employee,
				"activity_type": activity_type,
				"costing_rate": flt(costing_rate),
			}
		).insert(ignore_permissions=True)


def propagate_employee_cost(doc, method=None) -> None:
	"""doc_event ``Employee.on_update`` (cubre alta, edición de ctc, cambio de grade/status, y los
	``employee.save()`` de Employee Promotion submit/cancel). Propaga a ``Activity Cost`` (por actividad) y
	recalcula ``Proposal Cost Matrix`` del/los ``(Company, Grade)`` afectado(s). No guarda Employee (sin
	recursión)."""
	if frappe.flags.in_install or frappe.flags.in_migrate:
		return
	employee = doc.name
	ctc = flt(doc.get("ctc"))
	usable = ctc > 0 and doc.get("status") == "Active" and _currency_consistent(doc)
	for at in _activity_types():
		if usable:
			_set_ac_costing(employee, at, ctc, create_if_missing=True)
		else:
			# ctc 0/indeterminado, no activo o moneda inconsistente → no crear; poner 0 en lo existente.
			_set_ac_costing(employee, at, 0.0, create_if_missing=False)
	_recalc_matrix_for_employee(doc)


def _recalc_matrix_for_employee(doc) -> None:
	"""Recalcula la fila de Proposal Cost Matrix del ``(company, grade)`` actual del empleado y, si cambió
	respecto al valor previo guardado, también la del ``(company, grade)`` anterior (p. ej. promoción que
	mueve de categoría, o cambio de empresa). Cada recálculo es idempotente."""
	from erpnext_proposals.erpnext_proposals.utils.cost_matrix import rebuild_cost_matrix_for

	targets = {(doc.get("company"), doc.get("grade"))}
	before = doc.get_doc_before_save() if hasattr(doc, "get_doc_before_save") else None
	if before:
		targets.add((before.get("company"), before.get("grade")))
	for company, grade in targets:
		if company and grade:
			rebuild_cost_matrix_for(company, grade)


def propagate_new_activity_type(doc, method=None) -> None:
	"""doc_event ``Activity Type.after_insert``: crea la fila para los empleados activos con ctc>0."""
	if frappe.flags.in_install or frappe.flags.in_migrate:
		return
	at = doc.name
	for emp in frappe.get_all(
		"Employee",
		filters={"status": "Active", "ctc": [">", 0]},
		fields=["name", "ctc", "company", "salary_currency"],
	):
		if _currency_consistent(frappe._dict(emp)):
			_set_ac_costing(emp["name"], at, flt(emp["ctc"]), create_if_missing=True)


def enforce_activity_cost_rate(doc, method=None) -> None:
	"""doc_event ``Activity Cost.validate``: evita la deriva por edición manual. Si el empleado es
	gestionado (``ctc``>0 y moneda consistente), fuerza ``costing_rate = ctc`` (conserva ``billing_rate``)."""
	if frappe.flags.in_install or frappe.flags.in_migrate or not doc.get("employee"):
		return
	emp = frappe.db.get_value(
		"Employee", doc.employee, ["ctc", "status", "company", "salary_currency"], as_dict=True
	)
	if not emp or flt(emp.ctc) <= 0 or emp.status != "Active" or not _currency_consistent(frappe._dict(emp)):
		return
	if flt(doc.costing_rate) != flt(emp.ctc):
		doc.costing_rate = flt(emp.ctc)  # billing_rate intacto


# ─────────────────────────────────────────────────────────────────────────────
# Guard de Timesheet (ADR-0039): el costo de ejecución NO puede quedar indeterminado.
# Comprueba la disponibilidad EFECTIVA del costo individual (fila Activity Cost del empleado),
# no solo que costing_rate>0 (una tarifa genérica de Activity Type podría enmascararlo).
# Borrador: recupera/fuerza el costo individual + advierte. Submit: bloquea. Sin tocar formalizados.
# ─────────────────────────────────────────────────────────────────────────────


def _individual_cost_rate(employee: str, activity_type: str):
	"""costing_rate de la fila INDIVIDUAL Activity Cost(employee, activity_type) si existe y es > 0; si no,
	None. Deliberadamente NO cae a Activity Type (eso enmascararía la falta de costo individual)."""
	if not employee or not activity_type:
		return None
	rate = frappe.db.get_value(
		"Activity Cost", {"employee": employee, "activity_type": activity_type}, "costing_rate"
	)
	return flt(rate) if rate and flt(rate) > 0 else None


def _timesheet_cost_issues(doc) -> list[str]:
	"""Mensajes (sin importes) por línea cuyo costo individual no esté disponible/válido. Confidencial:
	no incluye tarifas. Solo líneas con empleado y actividad."""
	emp = doc.get("employee")
	if not emp:
		return []
	empd = (
		frappe.db.get_value("Employee", emp, ["salary_currency", "company"], as_dict=True) or frappe._dict()
	)
	currency_bad = not _currency_consistent(empd)
	issues = []
	for row in doc.get("time_logs") or []:
		at = row.get("activity_type")
		if not at:
			continue
		if currency_bad:
			issues.append(
				_("Fila {0}: moneda del empleado incompatible con la base — costo laboral inválido").format(
					row.idx
				)
			)
		elif _individual_cost_rate(emp, at) is None:
			issues.append(
				_(
					"Fila {0}: costo laboral individual pendiente de configuración para la actividad '{1}'"
				).format(row.idx, at)
			)
	return issues


def timesheet_recover_costs(doc, method=None) -> None:
	"""doc_event ``Timesheet.before_validate`` (solo borrador): fija ``costing_rate`` de cada línea de un
	empleado gestionado al costo INDIVIDUAL (Activity Cost). Recupera el costo tras corregir ``ctc`` sin
	recapturar horas y evita el enmascaramiento por tarifa genérica. No toca líneas sin costo individual
	(se bloquean al formalizar) ni documentos formalizados."""
	if frappe.flags.in_install or frappe.flags.in_migrate or doc.get("docstatus"):
		return
	emp = doc.get("employee")
	if not emp:
		return
	for row in doc.get("time_logs") or []:
		rate = _individual_cost_rate(emp, row.get("activity_type"))
		if rate is not None and flt(row.costing_rate) != rate:
			row.costing_rate = rate  # native update_cost (validate) recalcula el importe desde esta tarifa


def timesheet_warn_pending_cost(doc, method=None) -> None:
	"""doc_event ``Timesheet.validate`` (solo borrador): advierte, sin exponer importes, que hay costo
	laboral pendiente de configuración. No bloquea el guardado del borrador."""
	if frappe.flags.in_install or frappe.flags.in_migrate or doc.get("docstatus"):
		return
	issues = _timesheet_cost_issues(doc)
	if issues:
		frappe.msgprint(
			_("Costo laboral pendiente de configuración (no impide guardar el borrador):")
			+ "\n"
			+ "\n".join(issues),
			title=_("Costo laboral pendiente"),
			indicator="orange",
		)


def timesheet_block_submit_without_cost(doc, method=None) -> None:
	"""doc_event ``Timesheet.before_submit``: impide formalizar si alguna línea carece de costo individual
	válido o hay moneda incompatible. No traslada al empleado la responsabilidad del costo (es de Finanzas),
	pero evita formalizar un costo de ejecución inexistente/0/erróneo."""
	issues = _timesheet_cost_issues(doc)
	if issues:
		frappe.throw(
			_(
				"No se puede formalizar: hay costo laboral sin determinar. Finanzas debe configurar el costo "
				"del empleado (Employee.ctc) antes de formalizar:"
			)
			+ "\n"
			+ "\n".join(issues),
			title=_("Costo laboral requerido"),
		)


@frappe.whitelist()
def feed_activity_cost_from_employees() -> dict:
	"""Alimentación inicial de ``Activity Cost`` para TODOS los empleados activos existentes, SIN exigir
	re-guardado manual. Reutiliza ``propagate_employee_cost``. Idempotente. Escribe BD → ejecutar solo con
	autorización expresa (ver inventario). Devuelve un resumen."""
	from erpnext_proposals.erpnext_proposals.utils.permissions import assert_can_manage_proposals

	assert_can_manage_proposals()
	n = 0
	for name in frappe.get_all("Employee", filters={"status": "Active"}, pluck="name"):
		propagate_employee_cost(frappe.get_doc("Employee", name))
		n += 1
	frappe.db.commit()  # nosemgrep — operación de mantenimiento explícita, autorizada
	return {"employees_processed": n, "activity_types": len(_activity_types())}

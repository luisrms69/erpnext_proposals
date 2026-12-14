import frappe
from frappe import _

# ADR-0039: la Proposal Cost Matrix se clava por (Company, Employee Grade). Este reporte (nombre histórico
# "…por Designation") muestra ahora el costo representativo por **categoría** (Employee Grade) y Company.


def execute(filters=None):
	return _get_columns(), _get_data(filters or {})


def _get_columns():
	return [
		{
			"label": _("Company"),
			"fieldname": "company",
			"fieldtype": "Link",
			"options": "Company",
			"width": 160,
		},
		{
			"label": _("Categoría (Employee Grade)"),
			"fieldname": "grade",
			"fieldtype": "Link",
			"options": "Employee Grade",
			"width": 180,
		},
		{
			"label": _("Costo/hora"),
			"fieldname": "avg_costing_rate",
			"fieldtype": "Currency",
			"width": 120,
		},
		{
			"label": _("Precio/hora"),
			"fieldname": "avg_billing_rate",
			"fieldtype": "Currency",
			"width": 120,
		},
		{
			"label": _("Empleados"),
			"fieldname": "employee_count",
			"fieldtype": "Int",
			"width": 80,
		},
		{
			"label": _("Estado"),
			"fieldname": "status",
			"fieldtype": "Data",
			"width": 90,
		},
		{
			"label": _("Última Actualización"),
			"fieldname": "last_updated",
			"fieldtype": "Datetime",
			"width": 130,
		},
		{
			"label": _("Última Variación"),
			"fieldname": "rate_changed_on",
			"fieldtype": "Datetime",
			"width": 130,
		},
		{
			"label": _("Notas"),
			"fieldname": "notes",
			"fieldtype": "Data",
			"width": 220,
		},
	]


def _get_data(filters: dict) -> list:
	conditions = []
	values = {}

	if filters.get("company"):
		conditions.append("company = %(company)s")
		values["company"] = filters["company"]

	if filters.get("grade"):
		conditions.append("grade = %(grade)s")
		values["grade"] = filters["grade"]

	if filters.get("status"):
		conditions.append("status = %(status)s")
		values["status"] = filters["status"]

	query = """
		SELECT
			company, grade,
			avg_costing_rate, avg_billing_rate, employee_count,
			status, last_updated, rate_changed_on, notes
		FROM `tabProposal Cost Matrix`
	"""
	if conditions:
		query += " WHERE " + " AND ".join(conditions)
	query += " ORDER BY company, grade"

	rows = frappe.db.sql(query, values=values, as_dict=True)

	if not rows:
		frappe.msgprint(
			_("La Proposal Cost Matrix está vacía. Ejecuta 'Recalcular Costos' para poblarla."),
			alert=True,
			indicator="orange",
		)

	return rows

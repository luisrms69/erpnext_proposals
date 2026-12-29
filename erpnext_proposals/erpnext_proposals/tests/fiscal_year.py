# Copyright (c) 2026, Consultoria en Negocios y Aplicaciones and contributors
# For license information, please see license.txt

"""Helper común de pruebas: aislamiento del Fiscal Year.

Los módulos que crean y someten Quotations requieren un Fiscal Year activo. Para que
cada módulo sea autosuficiente y aislado:

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        ...resolver cls.company / masters...
        cls._created_fy = ensure_current_fiscal_year()
        ...crear/someter quotation...

    @classmethod
    def tearDownClass(cls):
        ...limpiar quotation...
        cleanup_fiscal_year(getattr(cls, "_created_fy", None))
        super().tearDownClass()

Regla: un módulo solo elimina el Fiscal Year que ÉL creó. Si ya existía uno, no lo
toca. Así ninguna prueba prepara silenciosamente el entorno de otras.
"""

import frappe


def ensure_current_fiscal_year():
	"""Garantiza un Fiscal Year que cubra la fecha de hoy.

	Devuelve el `name` del Fiscal Year si ESTA llamada lo creó, o `None` si ya
	existía uno. Pasar ese valor a `cleanup_fiscal_year` en el tearDownClass.
	"""
	today = frappe.utils.getdate()
	if frappe.get_all(
		"Fiscal Year",
		filters={"year_start_date": ["<=", today], "year_end_date": [">=", today]},
		limit=1,
	):
		return None

	year = today.year
	fy = frappe.get_doc(
		{
			"doctype": "Fiscal Year",
			"year": str(year),
			"year_start_date": f"{year}-01-01",
			"year_end_date": f"{year}-12-31",
		}
	).insert(ignore_permissions=True, ignore_if_duplicate=True)
	return fy.name


def _ensure_fiscal_year_for_year(year: int):
	"""Garantiza el Fiscal Year del año calendario `year`. Devuelve su `name` si ESTA llamada lo creó, o
	`None` si ya existía."""
	start, end = f"{year}-01-01", f"{year}-12-31"
	if frappe.db.exists("Fiscal Year", {"year_start_date": start, "year_end_date": end}):
		return None
	fy = frappe.get_doc(
		{"doctype": "Fiscal Year", "year": str(year), "year_start_date": start, "year_end_date": end}
	).insert(ignore_permissions=True, ignore_if_duplicate=True)
	return fy.name


def ensure_fiscal_years_around(years_before: int = 1, years_after: int = 1) -> list:
	"""Garantiza los Fiscal Year del rango [año_actual - `years_before` .. año_actual + `years_after`].

	Necesario para pruebas que generan documentos con fechas FUTURAS (p. ej. periodos de Auto Repeat que
	caen en el año siguiente): en un site fresco solo existe el FY del año actual y un posting en el año
	siguiente fallaría con `FiscalYearError`. Devuelve la lista de `name` que ESTA llamada creó (para
	`cleanup_fiscal_year`); un año ya existente no se incluye ni se toca.
	"""
	base = frappe.utils.getdate().year
	created = []
	for year in range(base - years_before, base + years_after + 1):
		name = _ensure_fiscal_year_for_year(year)
		if name:
			created.append(name)
	return created


def cleanup_fiscal_year(created):
	"""Elimina el/los Fiscal Year que la prueba creó. Acepta un `name` (str), una lista de names, o `None`.
	Solo elimina lo que la prueba creó (nunca un FY preexistente)."""
	names = [created] if isinstance(created, str) else (created or [])
	for name in names:
		if name and frappe.db.exists("Fiscal Year", name):
			try:
				frappe.delete_doc("Fiscal Year", name, force=True, ignore_permissions=True)
			except Exception:
				pass

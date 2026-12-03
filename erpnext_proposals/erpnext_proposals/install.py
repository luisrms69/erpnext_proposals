"""
after_install hook for erpnext_proposals.

Syncs the app Desktop Icon so it appears without a manual sync-desktop-icons step.

IMPORTANT — no demo/commercial data on install:
This hook does NOT seed any Proposal Section or Proposal Template. Demo/placeholder content
must never be created on install or migrate (it would pollute production and every new install).

All commercial content (Proposal Templates, Sections, Items, Scope Items, Phases and Print
Formats) is delivered EXCLUSIVELY and EXPLICITLY through the private corporate catalog loader
(``catalog_loader.run`` with an external catalog path), never by ``after_install``/``migrate``.

Only technical structure ships with the app itself: DocTypes, Custom Fields, Property Setters,
public Print Formats (file-based, e.g. ``Propuesta Comercial`` / ``Rentabilidad Estimada``),
Roles/Workflow (fixtures) and the Desktop Icon synced here.
"""

import os

import frappe


def after_install():
	_sync_desktop_icons()


def before_tests():
	"""Garantiza, en un ÚNICO punto previo a toda la suite, que las UOM compartidas por los tests estén
	HABILITADAS — independiente del orden de ejecución y del estado persistente del site de pruebas.

	Causa raíz del flaky recurrente «Unit of Measure Nos is disabled»: varios módulos crean Quotations/
	Scope con UOM "Nos" y solo comprueban su EXISTENCIA (no que esté habilitada). Si "Nos" quedó
	deshabilitada en el estado del site, esas clases fallan en setUp. Rehabilitarla aquí (idempotente)
	corrige la causa, no el síntoma, y cubre módulos actuales y futuros sin duplicar lógica en cada uno.
	Solo se ejecuta durante `bench run-tests`; nunca en install/migrate ni en operación normal."""
	for uom_name in ("Nos", "_Test UOM"):
		if not frappe.db.exists("UOM", uom_name):
			frappe.get_doc({"doctype": "UOM", "uom_name": uom_name, "enabled": 1}).insert(
				ignore_permissions=True
			)
		elif not frappe.db.get_value("UOM", uom_name, "enabled"):
			frappe.db.set_value("UOM", uom_name, "enabled", 1)
	frappe.db.commit()  # nosemgrep — before_tests: persist enabled UOMs for the whole suite


def _sync_desktop_icons():
	"""Import the app's Desktop Icon on install.

	Replicates the core ``sync-desktop-icons`` command for this app only, so a fresh
	install shows the workspace icon without requiring a separate manual command.
	"""
	from frappe.model.sync import import_file_by_path
	from frappe.modules.utils import get_app_level_directory_path

	directory_path = get_app_level_directory_path("desktop_icon", "erpnext_proposals")
	if not os.path.exists(directory_path):
		return

	for filename in os.listdir(directory_path):
		import_file_by_path(os.path.join(directory_path, filename), force=True, ignore_version=True)

	frappe.db.commit()  # nosemgrep — install hook: persist desktop icon

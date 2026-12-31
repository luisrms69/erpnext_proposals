app_name = "erpnext_proposals"
app_title = "ERPNext Proposals"
app_publisher = "Consultoria en Negocios y Aplicaciones"
app_description = "Propuestas comerciales profesionales sobre ERPNext Quotation"
app_email = "it@buzola.mx"
app_license = "mit"

# Apps
# ------------------

# facturacion_mexico es requerida: aporta los maestros fiscales (UOM SAT, Item Groups) que los
# Items de propuestas referencian. Frappe impide instalar erpnext_proposals si no está presente.
required_apps = ["erpnext", "hrms", "facturacion_mexico"]

# Jinja
# ------------------

jinja = {
	"methods": [
		"erpnext_proposals.erpnext_proposals.report.profitability_estimate.profitability_estimate.get_profitability_data",
		"erpnext_proposals.erpnext_proposals.utils.economic_calendar.get_economic_evaluation",
		"erpnext_proposals.erpnext_proposals.utils.economic_calendar.get_economic_evaluation_presented",
		"erpnext_proposals.erpnext_proposals.utils.economic_calendar.get_duration_sensitivity",
		"erpnext_proposals.erpnext_proposals.utils.print_format.is_proposal_draft_pdf",
		"erpnext_proposals.erpnext_proposals.utils.printing.render_section_content",
		"erpnext_proposals.erpnext_proposals.utils.printing.keep_headings_with_next",
		"erpnext_proposals.erpnext_proposals.utils.printing.parse_json",
		"erpnext_proposals.erpnext_proposals.utils.printing.get_sections_snapshot",
		"erpnext_proposals.erpnext_proposals.utils.printing.service_item",
		"erpnext_proposals.erpnext_proposals.utils.printing.section_number",
		"erpnext_proposals.erpnext_proposals.utils.printing.get_logo_url",
		"erpnext_proposals.erpnext_proposals.utils.printing.get_logo_data_uri",
		"erpnext_proposals.erpnext_proposals.utils.phase.phase_label",
		"erpnext_proposals.erpnext_proposals.utils.phase.order_phases",
	]
}

# Fixtures
# ------------------

fixtures = [
	{
		"doctype": "Custom Field",
		"filters": [
			[
				"dt",
				"in",
				[
					"Quotation",
					"Task",
					"Item",
					"Item Group",
					"Quotation Item",
					"Sales Order Item",
					"Material Request Item",
					"Purchase Order Item",
					"File",
					"Print Format",
					"Subscription",
				],
			],
			[
				"fieldname",
				"in",
				[
					"proposal_phase",
					"source_quotation",
					"source_quotation_scope_item",
					"source_quotation_item_row",
					"proposal_details_section",
					"proposal_template",
					"proposal_title",
					"quotation_scope_items",
					"proposal_optional_sections",
					"proposal_project",
					"proposal_cost_center",
					"proposal_reviewed_by",
					"proposal_reviewed_on",
					"proposal_approved_by",
					"proposal_approved_on",
					"proposal_section_row1",
					"proposal_col_break_1",
					"proposal_section_row2",
					"proposal_col_break_2",
					"proposal_section_row3",
					"proposal_col_break_3",
					"proposal_sections_snapshot",
					"proposal_group",
					"proposal_version",
					"previous_proposal",
					"superseded_by_proposal",
					"proposal_revision_reason",
					"proposal_revision_summary",
					"proposal_versioning_section",
					"proposal_versioning_col1",
					"proposal_versioning_row2",
					"proposal_versioning_col2",
					"proposal_revision_section",
					"proposal_print_format",
					"proposal_effective_print_format",
					"proposal_content_section",
					"proposal_methodology",
					"proposal_expected_result",
					"proposal_scope_limit",
					"proposal_service_validity",
					"proposal_min_unit",
					"proposal_service_hours",
					"proposal_specific_scope",
					"is_proposal_official_document",
					"proposal_renderer_profile",
					"required_items",
					"proposal_frozen_cost_rate",
					"proposal_frozen_cost_source",
					"proposal_frozen_cost_currency",
					"proposal_frozen_cost_source_amount",
					"proposal_frozen_cost_source_currency",
					"proposal_frozen_cost_exchange_rate",
					"proposal_cost_locked",
					"proposal_project_type",
					"proposal_contract_term_months",
					"proposal_economic_behavior",
					"proposal_billing_interval",
					"proposal_billing_interval_count",
					"proposal_financing_section",
					"proposal_financing_enabled",
					"proposal_financed_amount",
					"proposal_financing_annual_cost_rate",
					"proposal_financing_fees_amount",
					"proposal_scope_section",
					"proposal_sections",
					"proposal_content_tab",
					"proposal_preview_tab",
					"proposal_preview_html",
					"proposal_sow_print_format",
					"proposal_commitment_months",
					"proposal_economic_state",
					"proposal_distribute_over_term",
					"proposal_data_section",
					"proposal_data_col",
					"proposal_quotation",
					"proposal_capture_profile",
					"proposal_group_hint",
					"proposal_manufacturer",
					"proposal_manufacturer_part_no",
					"proposal_supplier",
					"proposal_required_item",
				],
			],
		],
	},
	{
		"doctype": "Role",
		"filters": [["name", "in", ["Proposals Manager", "Proposals User"]]],
	},
	{
		"doctype": "Workflow",
		"filters": [["name", "=", "Propuesta Comercial"]],
	},
	{
		"doctype": "Workflow State",
		"filters": [
			[
				"workflow_state_name",
				"in",
				["Borrador", "En Revision", "Aprobada", "Rechazada", "Enviada al Cliente", "Ganada"],
			]
		],
	},
	{
		# Guard de centro de costos: cost_center obligatorio en renglones de SO/PO/PI (Sales Invoice Item
		# ya es reqd nativo). Evita renglones sin CC cuando no hay default de Company/Item/Project.
		"doctype": "Property Setter",
		"filters": [
			[
				"name",
				"in",
				[
					"Sales Order Item-cost_center-reqd",
					"Purchase Order Item-cost_center-reqd",
					"Purchase Invoice Item-cost_center-reqd",
					# Descripción general del producto en el alta rápida de Item (ADR captura de insumos):
					# habilita el campo nativo `description` en el Quick Entry de Item (se reetiqueta solo en
					# nuestro configurador). Opcional; no modifica esquema ni datos.
					"Item-description-allow_in_quick_entry",
				],
			]
		],
	},
	# Notification nativa del rechazo (ADR-0037): avisa al autor (owner) + usuarios asignados
	# (Send to All Assignees) por Email + System Notification. Dispara solo al pasar a Rechazada
	# (condition_type = Python). El mensaje vive inline en la propia Notification (sin Email Template).
	{
		"doctype": "Notification",
		"filters": [["name", "in", ["Propuesta Rechazada - Autor"]]],
	},
]

# Each item in the list will be shown as an app in the apps page
# add_to_apps_screen = [
# 	{
# 		"name": "erpnext_proposals",
# 		"logo": "/assets/erpnext_proposals/logo.png",
# 		"title": "ERPNext Proposals",
# 		"route": "/erpnext_proposals",
# 		"has_permission": "erpnext_proposals.api.permission.has_app_permission"
# 	}
# ]

# Includes in <head>
# ------------------

# include js, css files in header of desk.html
# app_include_css = "/assets/erpnext_proposals/css/erpnext_proposals.css"
# Helper central de selección de Print Format de propuestas (compartido por Quotation y Proposal
# Template). Se incluye globalmente en desk para que ambos formularios usen la MISMA query/warning.
app_include_js = ["/assets/erpnext_proposals/js/proposal_print_format.js"]

# include js, css files in header of web template
# web_include_css = "/assets/erpnext_proposals/css/erpnext_proposals.css"
# web_include_js = "/assets/erpnext_proposals/js/erpnext_proposals.js"

# include custom scss in every website theme (without file extension ".scss")
# website_theme_scss = "erpnext_proposals/public/scss/website"

# include js, css files in header of web form
# webform_include_js = {"doctype": "public/js/doctype.js"}
# webform_include_css = {"doctype": "public/css/doctype.css"}

# include js in page
# page_js = {"page" : "public/js/file.js"}

# include js in doctype views
doctype_js = {
	"Quotation": ["public/js/quotation.js", "public/js/quotation_configurator.js"],
	"Sales Order": ["public/js/sales_order.js", "public/js/sop_configurator.js"],
	"Purchase Order": ["public/js/sop_configurator.js"],
	"Item": "public/js/item.js",
}
# doctype_list_js = {"doctype" : "public/js/doctype_list.js"}
# doctype_tree_js = {"doctype" : "public/js/doctype_tree.js"}
# doctype_calendar_js = {"doctype" : "public/js/doctype_calendar.js"}

# Svg Icons
# ------------------
# include app icons in desk
# app_include_icons = "erpnext_proposals/public/icons.svg"

# Home Pages
# ----------

# application home page (will override Website Settings)
# home_page = "login"

# website user home page (by Role)
# role_home_page = {
# 	"Role": "home_page"
# }

# Generators
# ----------

# automatically create page for each record of this doctype
# website_generators = ["Web Page"]

# automatically load and sync documents of this doctype from downstream apps
# importable_doctypes = [doctype_1]

# Jinja
# ----------

# add methods and filters to jinja environment
# jinja = {
# 	"methods": "erpnext_proposals.utils.jinja_methods",
# 	"filters": "erpnext_proposals.utils.jinja_filters"
# }

# Installation
# ------------

# before_install = "erpnext_proposals.install.before_install"
after_install = "erpnext_proposals.erpnext_proposals.install.after_install"

# Uninstallation
# ------------

# before_uninstall = "erpnext_proposals.uninstall.before_uninstall"
# after_uninstall = "erpnext_proposals.uninstall.after_uninstall"

# Integration Setup
# ------------------
# To set up dependencies/integrations with other apps
# Name of the app being installed is passed as an argument

# before_app_install = "erpnext_proposals.utils.before_app_install"
# after_app_install = "erpnext_proposals.utils.after_app_install"

# Integration Cleanup
# -------------------
# To clean up dependencies/integrations with other apps
# Name of the app being uninstalled is passed as an argument

# before_app_uninstall = "erpnext_proposals.utils.before_app_uninstall"
# after_app_uninstall = "erpnext_proposals.utils.after_app_uninstall"

# Build
# ------------------
# To hook into the build process

# after_build = "erpnext_proposals.build.after_build"

# Desk Notifications
# ------------------
# See frappe.core.notifications.get_notification_config

# notification_config = "erpnext_proposals.notifications.get_notification_config"

# Permissions
# -----------
# Permissions evaluated in scripted ways

# permission_query_conditions = {
# 	"Event": "frappe.desk.doctype.event.event.get_permission_query_conditions",
# }
#
# has_permission = {
# 	"Event": "frappe.desk.doctype.event.event.has_permission",
# }

# Document Events
# ---------------
# Hook on document methods and events

doc_events = {
	"Quotation": {
		"before_insert": [
			"erpnext_proposals.erpnext_proposals.utils.quotation.on_quotation_before_insert",
			"erpnext_proposals.erpnext_proposals.utils.quotation_contact.set_proposal_contact",
		],
		"before_validate": [
			"erpnext_proposals.erpnext_proposals.utils.cost_center.autofill_proposal_cost_center",
			"erpnext_proposals.erpnext_proposals.utils.quotation_tax.apply_fiscal_taxes",
		],
		"validate": [
			"erpnext_proposals.erpnext_proposals.utils.quotation.on_quotation_validate",
			"erpnext_proposals.erpnext_proposals.utils.workflow_validations.on_quotation_validate_workflow",
			"erpnext_proposals.erpnext_proposals.utils.quotation_contact.autocorrect_missing_contact",
		],
		"before_submit": "erpnext_proposals.erpnext_proposals.utils.quotation.on_quotation_before_submit",
		"on_submit": "erpnext_proposals.erpnext_proposals.utils.quotation.on_quotation_on_submit",
		"before_update_after_submit": [
			"erpnext_proposals.erpnext_proposals.utils.workflow_validations.on_quotation_validate_workflow",
			"erpnext_proposals.erpnext_proposals.utils.quotation.on_quotation_before_update_after_submit",
		],
	},
	"Sales Order": {
		"validate": "erpnext_proposals.erpnext_proposals.utils.sales_order.on_sales_order_validate",
		"on_submit": "erpnext_proposals.erpnext_proposals.utils.sales_order.on_sales_order_submit",
	},
	# ADR-0040: en la MR creada por el NATIVO Orden de Venta → Material Request, estampa
	# `proposal_required_item` desde el espejo sold_mirror (sales_order_item → quotation_item), para que la
	# trazabilidad / precarga económica / Auto Repeat fluyan igual que por el complemento. Sin campo nuevo.
	"Material Request": {
		"before_validate": "erpnext_proposals.erpnext_proposals.utils.purchasing.backfill_proposal_required_item",
	},
	# Nomenclatura definitiva: genera el `item_code` (prefijo del Item Group + consecutivo nativo) al guardar
	# un producto creado SIN código desde el configurador de insumos externos. Solo actúa con item_code vacío
	# (no toca NCE ni productos existentes). Ver utils/configurator.item_before_insert_autoname.
	"Item": {
		"before_insert": "erpnext_proposals.erpnext_proposals.utils.configurator.item_before_insert_autoname",
	},
	# Continuidad de identidad del producto hacia la compra (ADR-0038): propaga fabricante / No. de parte
	# desde el renglón de Orden de Venta de origen a los campos nativos del renglón de Orden de Compra
	# (fill-if-empty). Ver utils/purchase_order.py.
	"Purchase Order": {
		# ADR-0040: estampa `proposal_required_item` en la OC desde el espejo sold_mirror (vía
		# `sales_order_item → quotation_item`), para preservar la trazabilidad a la propuesta en la OC NATIVA
		# (OV→OC) y que SOBREVIVA a la regeneración por Auto Repeat (`no_copy=0`). NO impone costo: el precio lo
		# fija el comprador/proveedor por el flujo nativo (ver retiro de `preload_authorized_conditions`).
		"before_validate": "erpnext_proposals.erpnext_proposals.utils.purchasing.backfill_proposal_required_item",
		"validate": "erpnext_proposals.erpnext_proposals.utils.purchase_order.map_identity_from_sales_order",
	},
	# Candado de Print Formats históricos: una vez que un formato quedó guardado en
	# `proposal_effective_print_format` de una propuesta congelada, se protege contra cambios de
	# presentación / disabled / rename / delete (preserva la reimpresión histórica). Genérico e
	# idempotente con el loader del pack. Ver utils/print_format_protection.py.
	"Print Format": {
		"validate": "erpnext_proposals.erpnext_proposals.utils.print_format_protection.protect_historical_print_format_on_save",
		"on_trash": "erpnext_proposals.erpnext_proposals.utils.print_format_protection.protect_historical_print_format_on_trash",
		"before_rename": "erpnext_proposals.erpnext_proposals.utils.print_format_protection.protect_historical_print_format_on_rename",
	},
	# Protección contra eliminación accidental de los PDFs oficiales de la propuesta. Un File marcado
	# con `is_proposal_official_document=1` (solo lo fija el flujo interno de generación) no puede
	# borrarse por el flujo normal (ni usuario ordinario ni System Manager); solo Administrator, y el
	# propio flujo interno de reemplazo (flag explícito). No afecta otros adjuntos.
	# Ver utils/official_document_protection.py.
	"File": {
		"on_trash": "erpnext_proposals.erpnext_proposals.utils.official_document_protection.protect_official_document_on_trash",
	},
	# Trazabilidad recurrente (ADR-0029): las Sales Invoice generadas por una Subscription no reciben
	# `project` de forma nativa. Este hook propaga el Project del Subscription (CF proposal_project; o
	# derivado de proposal_quotation→proposal_project) a la factura y sus renglones, para que la
	# rentabilidad nativa del Project (Project.total_billed_amount) reconozca el ingreso recurrente.
	# Conserva el cost_center nativo (no lo sobrescribe). Ver utils/subscription.py.
	"Sales Invoice": {
		"validate": "erpnext_proposals.erpnext_proposals.utils.subscription.propagate_project_from_subscription",
		# ADR-0040 (Alternativa B): en una SI regenerada por Auto Repeat NATIVO, repone sales_order/so_detail
		# (que ERPNext vacía por no_copy=1) desde la factura base, SOLO en facturas recurrentes contractuales de
		# Proposals (renglón de OV con Quotation Item recurring). Preserva per_billed y trazabilidad; no toca
		# código nativo ni validaciones. Ver utils/sales_recurring.restore_proposal_so_links_on_recurring.
		"on_recurring": "erpnext_proposals.erpnext_proposals.utils.sales_recurring.restore_proposal_so_links_on_recurring",
	},
	# Trazabilidad recurrente (ADR-0029): valida la coherencia entre los dos vínculos propios de Subscription
	# (proposal_project ↔ proposal_quotation) cuando ambos están presentes; admite adendas; conserva la
	# independencia funcional de cada vínculo. Ver utils/subscription.py.
	"Subscription": {
		"validate": "erpnext_proposals.erpnext_proposals.utils.subscription.validate_subscription_proposal_links",
		"before_update_after_submit": "erpnext_proposals.erpnext_proposals.utils.subscription.validate_subscription_proposal_links",
	},
	# Propagación del costo laboral (ADR-0039): Employee.ctc (SSOT, costo/hora) → Activity Cost (derivado)
	# para que Timesheets lo resuelva nativo. on_update cubre alta, edición de ctc, cambio de grade/status y
	# los employee.save() de Employee Promotion (submit/cancel). Ver utils/labor_cost.py.
	"Employee": {
		"on_update": "erpnext_proposals.erpnext_proposals.utils.labor_cost.propagate_employee_cost",
	},
	# Nuevo Activity Type → crear su Activity Cost para los empleados activos con ctc>0 (mismo costo/hora).
	"Activity Type": {
		"after_insert": "erpnext_proposals.erpnext_proposals.utils.labor_cost.propagate_new_activity_type",
	},
	# Anti-deriva: fuerza costing_rate=Employee.ctc para empleados gestionados en cada guardado de Activity
	# Cost (conserva billing_rate). Mantiene Activity Cost consistente con el SSOT ante edición manual.
	"Activity Cost": {
		"validate": "erpnext_proposals.erpnext_proposals.utils.labor_cost.enforce_activity_cost_rate",
	},
	# Guard de costo de ejecución (ADR-0039): el borrador se guarda aunque falte el costo (advertencia), pero
	# NO se formaliza con costo laboral indeterminado/0 o moneda incompatible. before_validate recupera/forza
	# el costo individual (anti-enmascaramiento de tarifa genérica; recupera tras corregir ctc sin recapturar);
	# before_submit bloquea. Solo borrador; no toca formalizados. Ver utils/labor_cost.py.
	"Timesheet": {
		"before_validate": "erpnext_proposals.erpnext_proposals.utils.labor_cost.timesheet_recover_costs",
		"validate": "erpnext_proposals.erpnext_proposals.utils.labor_cost.timesheet_warn_pending_cost",
		"before_submit": "erpnext_proposals.erpnext_proposals.utils.labor_cost.timesheet_block_submit_without_cost",
	},
}

# Scheduled Tasks
# ---------------

scheduler_events = {
	"daily": [
		"erpnext_proposals.erpnext_proposals.utils.cost_matrix.rebuild_cost_matrix",
		# ADR-0040 (Alternativa B): la recurrencia de ventas la lleva el Auto Repeat NATIVO de ERPNext (su
		# propio scheduler genera los periodos vencidos). Proposals NO tiene generador propio ni job diario.
	],
}

# Testing
# -------

before_tests = "erpnext_proposals.erpnext_proposals.install.before_tests"

# Extend DocType Class
# ------------------------------

extend_doctype_class = {
	"Quotation": "erpnext_proposals.erpnext_proposals.overrides.quotation_override.QuotationProposalMixin"
}

# Overriding Methods
# ------------------------------
#
# override_whitelisted_methods = {
# 	"frappe.desk.doctype.event.event.get_events": "erpnext_proposals.event.get_events"
# }
#
# each overriding function accepts a `data` argument;
# generated from the base implementation of the doctype dashboard,
# along with any modifications made in other Frappe apps
# override_doctype_dashboards = {
# 	"Task": "erpnext_proposals.task.get_dashboard_data"
# }

# exempt linked doctypes from being automatically cancelled
#
# auto_cancel_exempted_doctypes = ["Auto Repeat"]

# Ignore links to specified DocTypes when deleting documents
# -----------------------------------------------------------

# ignore_links_on_delete = ["Communication", "ToDo"]

# Request Events
# ----------------
# before_request = ["erpnext_proposals.utils.before_request"]
# after_request = ["erpnext_proposals.utils.after_request"]

# Job Events
# ----------
# before_job = ["erpnext_proposals.utils.before_job"]
# after_job = ["erpnext_proposals.utils.after_job"]

# User Data Protection
# --------------------

# user_data_fields = [
# 	{
# 		"doctype": "{doctype_1}",
# 		"filter_by": "{filter_by}",
# 		"redact_fields": ["{field_1}", "{field_2}"],
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_2}",
# 		"filter_by": "{filter_by}",
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_3}",
# 		"strict": False,
# 	},
# 	{
# 		"doctype": "{doctype_4}"
# 	}
# ]

# Authentication and authorization
# --------------------------------

# auth_hooks = [
# 	"erpnext_proposals.auth.validate"
# ]

# Automatically update python controller files with type annotations for this app.
# export_python_type_annotations = True

# default_log_clearing_doctypes = {
# 	"Logging DocType Name": 30  # days to retain logs
# }

# Translation
# ------------
# List of apps whose translatable strings should be excluded from this app's translations.
# ignore_translatable_strings_from = []

# Hook EXTENSIBLE — sugeridor de título comercial de la propuesta (ADR-0035). Otras apps registran aquí
# dotted-paths de clasificadores que mapean la clasificación EXISTENTE (Item Group / Proposal Template) a un
# título natural; cada uno recibe (item_groups:list, template:str|None) y devuelve
# {"item_titles": [str,...], "template_title": str|None}. erpnext_proposals NO define taxonomía: solo
# orquesta y aporta el fallback "Propuesta comercial" (ver utils.quotation.suggest_proposal_title).
proposal_title_classifiers = []

# Hook EXTENSIBLE — perfiles de captura del configurador comercial (ADR-0038). Otras apps registran aquí
# dotted-paths de callables que devuelven handlers declarativos para capturar líneas de un catálogo
# especializado (perfil "externo"), p. ej. un catálogo externo con su propio diálogo. Cada handler:
# {"profile": <clave>, "item_group": <Item Group del catálogo>, "label": str, "dialog": <ruta whitelisted>}.
# El núcleo NO conoce catálogos concretos: solo agrega y expone (ver utils.configurator.get_capture_profile_handlers).
proposal_capture_profiles = []

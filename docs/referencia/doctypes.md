<!--
  ARCHIVO GENERADO AUTOMÁTICAMENTE. NO EDITAR MANUALMENTE.
  Regenerar con: python3 scripts/generate_reference.py
  Fecha generación: 2026-12-24 14:26
-->


# Referencia — DocTypes

DocTypes del app organizados por módulo. Incluye campos activos (excluye Section Break, Column Break, HTML).


## ERPNext Proposals


### Proposal Commercial Grade _Child table_

Fuente: `erpnext_proposals/erpnext_proposals/doctype/proposal_commercial_grade/proposal_commercial_grade.json`


| Campo | Label | Tipo | Requerido | Opciones |
|---|---|---|---|---|
| `grade` | Categoría (Employee Grade) | Link | ✅ | Employee Grade |


### Proposal Cost Matrix

Fuente: `erpnext_proposals/erpnext_proposals/doctype/proposal_cost_matrix/proposal_cost_matrix.json`


| Campo | Label | Tipo | Requerido | Opciones |
|---|---|---|---|---|
| `company` | Company | Link | ✅ | Company |
| `grade` | Categoría (Employee Grade) | Link | ✅ | Employee Grade |
| `designation` | Designation (histórico) | Link |  | Designation |
| `avg_costing_rate` | Costo/hora Promedio | Currency |  |  |
| `avg_billing_rate` | Precio/hora Promedio | Currency |  |  |
| `employee_count` | Empleados | Int |  |  |
| `source` | Fuente | Select |  | … |
| `status` | Estado | Select |  | … |
| `last_updated` | Última Actualización | Datetime |  |  |
| `rate_changed_on` | Última Variación | Datetime |  |  |
| `notes` | Notas | Small Text |  |  |


### Proposal Cost Matrix Log

Fuente: `erpnext_proposals/erpnext_proposals/doctype/proposal_cost_matrix_log/proposal_cost_matrix_log.json`


| Campo | Label | Tipo | Requerido | Opciones |
|---|---|---|---|---|
| `designation` | Designation | Link | ✅ | Designation |
| `activity_type` | Tipo de Actividad | Link |  | Activity Type |
| `is_general_rate` | Es Tasa General | Check |  |  |
| `old_rate` | Tasa Anterior | Currency |  |  |
| `new_rate` | Tasa Nueva | Currency |  |  |
| `source` | Fuente | Data |  |  |
| `employee_count` | Empleados | Int |  |  |
| `changed_on` | Fecha del cambio | Datetime |  |  |
| `rebuild_run_id` | Rebuild Run ID | Data |  |  |
| `notes` | Notas | Small Text |  |  |


### Proposal Economic Behavior Rule _Child table_

Fuente: `erpnext_proposals/erpnext_proposals/doctype/proposal_economic_behavior_rule/proposal_economic_behavior_rule.json`


| Campo | Label | Tipo | Requerido | Opciones |
|---|---|---|---|---|
| `source_type` | Aplicar a | Select | ✅ | Item… |
| `source` | Item / Item Group | Dynamic Link | ✅ | source_type |
| `economic_behavior` | Comportamiento económico | Select | ✅ | one_time… |
| `interval` | Intervalo | Select |  | … |
| `interval_count` | Cada N intervalos | Int |  |  |
| `commitment_months` | Compromiso (meses) | Int |  |  |
| `distribute_over_term` | Distribuir importe en el plazo | Check |  |  |


### Proposal Operative Assignee Rule _Child table_

Fuente: `erpnext_proposals/erpnext_proposals/doctype/proposal_operative_assignee_rule/proposal_operative_assignee_rule.json`


| Campo | Label | Tipo | Requerido | Opciones |
|---|---|---|---|---|
| `item_group` | Item Group | Link | ✅ | Item Group |
| `assignee` | Responsable | Link | ✅ | User |


### Proposal Optional Section _Child table_

Fuente: `erpnext_proposals/erpnext_proposals/doctype/proposal_optional_section/proposal_optional_section.json`


| Campo | Label | Tipo | Requerido | Opciones |
|---|---|---|---|---|
| `proposal_section` | Proposal Section | Link | ✅ | Proposal Section |


### Proposal Phase

Fuente: `erpnext_proposals/erpnext_proposals/doctype/proposal_phase/proposal_phase.json`


| Campo | Label | Tipo | Requerido | Opciones |
|---|---|---|---|---|
| `phase_code` | Phase Code | Data | ✅ |  |
| `phase_name` | Phase Name | Data | ✅ |  |
| `sequence` | Sequence | Int | ✅ |  |
| `color` | Color | Color |  |  |
| `enabled` | Enabled | Check |  |  |


### Proposal Quotation Section _Child table_

Fuente: `erpnext_proposals/erpnext_proposals/doctype/proposal_quotation_section/proposal_quotation_section.json`


| Campo | Label | Tipo | Requerido | Opciones |
|---|---|---|---|---|
| `title` | Título | Data |  |  |
| `hide_title` | Ocultar título | Check |  |  |
| `page_break_before` | Salto de página antes | Check |  |  |
| `content` | Contenido | Text Editor |  |  |
| `sequence` | Sequence | Int |  |  |
| `proposal_section` | Proposal Section | Link |  | Proposal Section |
| `is_executive_summary` | Is Executive Summary | Check |  |  |


### Proposal Required Item _Child table_

Fuente: `erpnext_proposals/erpnext_proposals/doctype/proposal_required_item/proposal_required_item.json`


| Campo | Label | Tipo | Requerido | Opciones |
|---|---|---|---|---|
| `item` | Item | Link | ✅ | Item |
| `qty` | Qty | Float | ✅ |  |
| `uom` | Unidad | Link |  | UOM |
| `manufacturer` | Fabricante | Link |  | Manufacturer |
| `manufacturer_part_no` | No. de parte del fabricante | Data |  |  |
| `supplier` | Proveedor | Link |  | Supplier |
| `description` | Descripción particular | Small Text |  |  |
| `source_item_row` | Renglón de origen | Data |  |  |
| `requirement_kind` | Tipo de requerimiento | Select |  | external_input… |
| `provisioning_channel` | Canal de aprovisionamiento | Select |  | material_request… |
| `auto_generated` | Auto Generated | Check |  |  |
| `frozen_cost_rate` | Costo de compra (guardado) | Currency |  |  |
| `frozen_cost_source` | Origen del costo | Data |  |  |
| `frozen_cost_currency` | Moneda base del costo | Link |  | Currency |
| `frozen_cost_source_amount` | Importe original del costo | Float |  |  |
| `frozen_cost_source_currency` | Moneda origen del costo | Link |  | Currency |
| `frozen_cost_exchange_rate` | Tipo de cambio aplicado | Float |  |  |
| `cost_locked` | Costo ya guardado | Check |  |  |
| `economic_behavior` | Comportamiento económico (congelado) | Data |  |  |
| `billing_interval` | Intervalo de recurrencia (congelado) | Data |  |  |
| `billing_interval_count` | Conteo de intervalo (congelado) | Int |  |  |
| `commitment_months` | Compromiso en meses (congelado) | Int |  |  |
| `economic_source` | Origen de condiciones económicas | Select |  | … |
| `economic_override` | Condición económica modificada (excepción) | Check |  |  |
| `distribute_over_term` | Distribuir importe en el plazo | Check |  |  |


### Proposal Required Item Rule _Child table_

Fuente: `erpnext_proposals/erpnext_proposals/doctype/proposal_required_item_rule/proposal_required_item_rule.json`


| Campo | Label | Tipo | Requerido | Opciones |
|---|---|---|---|---|
| `source_type` | Aplicar a | Select | ✅ | Item… |
| `source` | Item / Item Group | Dynamic Link | ✅ | source_type |
| `required_item` | Item requerido | Link | ✅ | Item |
| `quantity_mode` | Modo de cantidad | Select |  | fijo… |
| `base_qty` | Cantidad base | Float |  |  |


### Proposal Section

Fuente: `erpnext_proposals/erpnext_proposals/doctype/proposal_section/proposal_section.json`


| Campo | Label | Tipo | Requerido | Opciones |
|---|---|---|---|---|
| `section_name` | Section Name | Data | ✅ |  |
| `is_executive_summary` | Es Resumen Ejecutivo | Check |  |  |
| `title` | Display Title | Data |  |  |
| `enabled` | Enabled | Check |  |  |
| `content` | Content | Text Editor |  |  |


### Proposal Settings

Fuente: `erpnext_proposals/erpnext_proposals/doctype/proposal_settings/proposal_settings.json`


| Campo | Label | Tipo | Requerido | Opciones |
|---|---|---|---|---|
| `company` | Compañía | Link | ✅ | Company |
| `commercial_root_item_group` | Grupo raíz del catálogo de venta | Link |  | Item Group |
| `external_classification_root_item_group` | Grupo raíz de insumos externos | Link |  | Item Group |
| `required_item_rules` | Reglas: al vender un Item, qué Items se precargan | Table |  | Proposal Required Item Rule |
| `operative_assignee_rules` | Reglas: grupo de artículos → responsable de «Entregar» | Table |  | Proposal Operative Assignee Rule |
| `economic_behavior_rules` | Comportamiento económico por Item o grupo | Table |  | Proposal Economic Behavior Rule |
| `default_contract_term_months` | Plazo contractual por defecto (meses) | Int |  |  |
| `default_economic_behavior` | Comportamiento económico por defecto | Select |  | … |
| `default_billing_interval` | Periodicidad por defecto (si es recurrente) | Select |  | … |
| `default_billing_interval_count` | Intervalos por periodo (por defecto) | Int |  |  |
| `default_commitment_months` | Compromiso por defecto (meses) | Int |  |  |
| `default_distribute_over_term` | Distribuir importe en el plazo (por defecto) | Check |  |  |
| `default_financing_cost_rate` | Costo anual de financiamiento por defecto (%) | Percent |  |  |
| `duration_sensitivity_down_percent` | Sensibilidad inferior (%) | Percent |  |  |
| `duration_sensitivity_up_percent` | Sensibilidad superior (%) | Percent |  |  |
| `auto_create_project_on_won` | Crear Proyecto automáticamente (en desuso) | Check |  |  |
| `auto_create_sales_order_on_won` | Generar la Orden de Venta automáticamente | Check |  |  |
| `auto_submit_sales_order_on_won` | Confirmar la Orden de Venta automáticamente | Check |  |  |
| `send_won_notification_email` | Enviar correo de aviso al ganar | Check |  |  |
| `won_notification_email` | Correo de aviso | Data |  | Email |
| `won_notification_email_template` | Plantilla de correo | Link |  | Email Template |
| `commercial_grades` | Categorías comercializables | Table |  | Proposal Commercial Grade |


### Proposal Template

Fuente: `erpnext_proposals/erpnext_proposals/doctype/proposal_template/proposal_template.json`


| Campo | Label | Tipo | Requerido | Opciones |
|---|---|---|---|---|
| `template_name` | Template Name | Data | ✅ |  |
| `enabled` | Habilitado | Check |  |  |
| `description` | Description | Small Text |  |  |
| `print_format` | Print Format | Link |  | Print Format |
| `sow_print_format` | SOW Print Format | Link |  | Print Format |
| `letter_head` | Letter Head | Link |  | Letter Head |
| `separate_cover_page` | Portada separada (2 renders + merge) | Check |  |  |
| `sections` | Sections | Table |  | Proposal Template Section |
| `template_items` | Default Products | Table |  | Proposal Template Item |


### Proposal Template Item _Child table_

Fuente: `erpnext_proposals/erpnext_proposals/doctype/proposal_template_item/proposal_template_item.json`


| Campo | Label | Tipo | Requerido | Opciones |
|---|---|---|---|---|
| `item` | Item | Link |  | Item |
| `item_name` | Item Name | Data |  |  |
| `item_group` | Item Group | Link |  | Item Group |


### Proposal Template Section _Child table_

Fuente: `erpnext_proposals/erpnext_proposals/doctype/proposal_template_section/proposal_template_section.json`


| Campo | Label | Tipo | Requerido | Opciones |
|---|---|---|---|---|
| `sequence` | Sequence | Int |  |  |
| `proposal_section` | Proposal Section | Link | ✅ | Proposal Section |
| `custom_title` | Custom Title | Data |  |  |
| `hide_title` | Hide Title | Check |  |  |
| `page_break_before` | Page Break Before | Check |  |  |
| `include_by_default` | Include by Default | Check |  |  |
| `use_custom_content` | Use Custom Content | Check |  |  |
| `custom_content` | Custom Content | Text Editor |  |  |


### Quotation Scope Item _Child table_

Fuente: `erpnext_proposals/erpnext_proposals/doctype/quotation_scope_item/quotation_scope_item.json`


| Campo | Label | Tipo | Requerido | Opciones |
|---|---|---|---|---|
| `scope_item` | Scope Item | Link |  | Scope Item |
| `item_code` | Item Code | Data |  |  |
| `source_type` | Origen (tipo) | Data |  |  |
| `source_row` | Fila origen | Data |  |  |
| `sequence` | Seq | Int |  |  |
| `auto_generated` | Auto Generated | Check |  |  |
| `code` | Code | Data |  |  |
| `title` | Title | Data |  |  |
| `include_in_proposal` | Include in Proposal | Check |  |  |
| `is_internal_cost_task` | Tarea interna de costo | Check |  |  |
| `description` | Description | Text Editor |  |  |
| `deliverable` | Deliverable | Text Editor |  |  |
| `phase` | Phase | Link |  | Proposal Phase |
| `erpnext_item` | ERPNext Item (deprecated) | Link |  | Item |
| `estimated_hours` | Estimated Hours | Float |  |  |
| `activity_type` | Activity Type | Link |  | Activity Type |
| `designation` | Designation (histórico) | Link |  | Designation |
| `grade` | Categoría (Employee Grade) | Link |  | Employee Grade |
| `project_task` | Project Task | Link |  | Task |
| `planned_start_offset_days` | Planned Start Offset (days) | Data |  |  |
| `moment` | Moment | Data |  |  |
| `planned_duration_days` | Planned Duration (days) | Int |  |  |
| `is_milestone` | Is Milestone | Check |  |  |
| `dependency_scope_item_codes` | Dependency Scope Item Codes | Small Text |  |  |
| `costing_rate` | Tasa de costo | Currency |  |  |
| `rate_source` | Fuente de tasa | Data |  |  |
| `rate_locked` | Costo congelado | Check |  |  |


### Scope Item

Fuente: `erpnext_proposals/erpnext_proposals/doctype/scope_item/scope_item.json`


| Campo | Label | Tipo | Requerido | Opciones |
|---|---|---|---|---|
| `code` | Code | Data | ✅ |  |
| `title` | Title | Data | ✅ |  |
| `phase` | Phase | Link |  | Proposal Phase |
| `estimated_hours` | Estimated Hours | Float |  |  |
| `quantity_mode` | Modo de cantidad | Select |  | fijo… |
| `default_designation` | Default Designation (histórico) | Link |  | Designation |
| `default_grade` | Categoría por defecto (Employee Grade) | Link |  | Employee Grade |
| `default_assignee` | Responsable de ejecución | Link |  | User |
| `erpnext_items` | ERPNext Items | Table |  | Scope Item ERPNext Item |
| `erpnext_item` | ERPNext Item | Link |  | Item |
| `description` | Description | Text Editor |  |  |
| `deliverable` | Deliverable | Text Editor |  |  |
| `visible_in_proposal` | Visible in Proposal | Check |  |  |
| `enabled` | Enabled | Check |  |  |
| `sequence` | Sequence | Int |  |  |
| `is_internal_cost_task` | Tarea interna de costo | Check |  |  |
| `planned_start_offset_days` | Planned Start Offset (days) | Data |  |  |
| `planned_duration_days` | Planned Duration (days) | Int |  |  |
| `is_milestone` | Is Milestone | Check |  |  |
| `depends_on_scope_items` | Depends On (Scope Items) | Table |  | Scope Item Dependency |
| `moment` | Moment | Data |  |  |


### Scope Item Dependency _Child table_

Fuente: `erpnext_proposals/erpnext_proposals/doctype/scope_item_dependency/scope_item_dependency.json`


| Campo | Label | Tipo | Requerido | Opciones |
|---|---|---|---|---|
| `depends_on` | Depends On | Link | ✅ | Scope Item |


### Scope Item ERPNext Item _Child table_

Fuente: `erpnext_proposals/erpnext_proposals/doctype/scope_item_erpnext_item/scope_item_erpnext_item.json`


| Campo | Label | Tipo | Requerido | Opciones |
|---|---|---|---|---|
| `item` | Item | Link | ✅ | Item |

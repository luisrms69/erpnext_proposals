<!--
  ARCHIVO GENERADO AUTOMÁTICAMENTE. NO EDITAR MANUALMENTE.
  Regenerar con: python3 scripts/generate_reference.py
  Fecha generación: 2026-12-19 21:01
-->


# Referencia — Hooks

Hooks activos en el app. Fuente: `hooks.py`.


## doc_events

| DocType | Evento | Handler |
|---|---|---|
| `Activity Cost` | `validate` | `enforce_activity_cost_rate` |
|  |  | `erpnext_proposals.erpnext_proposals.utils.labor_cost.enforce_activity_cost_rate` |
| `Activity Type` | `after_insert` | `propagate_new_activity_type` |
|  |  | `erpnext_proposals.erpnext_proposals.utils.labor_cost.propagate_new_activity_type` |
| `Employee` | `on_update` | `propagate_employee_cost` |
|  |  | `erpnext_proposals.erpnext_proposals.utils.labor_cost.propagate_employee_cost` |
| `File` | `on_trash` | `protect_official_document_on_trash` |
|  |  | `erpnext_proposals.erpnext_proposals.utils.official_document_protection.protect_official_document_on_trash` |
| `Item` | `before_insert` | `item_before_insert_autoname` |
|  |  | `erpnext_proposals.erpnext_proposals.utils.configurator.item_before_insert_autoname` |
| `Print Format` | `validate` | `protect_historical_print_format_on_save` |
|  |  | `erpnext_proposals.erpnext_proposals.utils.print_format_protection.protect_historical_print_format_on_save` |
| `Print Format` | `on_trash` | `protect_historical_print_format_on_trash` |
|  |  | `erpnext_proposals.erpnext_proposals.utils.print_format_protection.protect_historical_print_format_on_trash` |
| `Print Format` | `before_rename` | `protect_historical_print_format_on_rename` |
|  |  | `erpnext_proposals.erpnext_proposals.utils.print_format_protection.protect_historical_print_format_on_rename` |
| `Purchase Order` | `validate` | `map_identity_from_sales_order` |
|  |  | `erpnext_proposals.erpnext_proposals.utils.purchase_order.map_identity_from_sales_order` |
| `Quotation` | `before_insert` | `on_quotation_before_insert` |
|  |  | `erpnext_proposals.erpnext_proposals.utils.quotation.on_quotation_before_insert` |
| `Quotation` | `before_insert` | `set_proposal_contact` |
|  |  | `erpnext_proposals.erpnext_proposals.utils.quotation_contact.set_proposal_contact` |
| `Quotation` | `before_validate` | `autofill_proposal_cost_center` |
|  |  | `erpnext_proposals.erpnext_proposals.utils.cost_center.autofill_proposal_cost_center` |
| `Quotation` | `before_validate` | `apply_fiscal_taxes` |
|  |  | `erpnext_proposals.erpnext_proposals.utils.quotation_tax.apply_fiscal_taxes` |
| `Quotation` | `validate` | `on_quotation_validate` |
|  |  | `erpnext_proposals.erpnext_proposals.utils.quotation.on_quotation_validate` |
| `Quotation` | `validate` | `on_quotation_validate_workflow` |
|  |  | `erpnext_proposals.erpnext_proposals.utils.workflow_validations.on_quotation_validate_workflow` |
| `Quotation` | `validate` | `autocorrect_missing_contact` |
|  |  | `erpnext_proposals.erpnext_proposals.utils.quotation_contact.autocorrect_missing_contact` |
| `Quotation` | `before_submit` | `on_quotation_before_submit` |
|  |  | `erpnext_proposals.erpnext_proposals.utils.quotation.on_quotation_before_submit` |
| `Quotation` | `before_update_after_submit` | `on_quotation_validate_workflow` |
|  |  | `erpnext_proposals.erpnext_proposals.utils.workflow_validations.on_quotation_validate_workflow` |
| `Quotation` | `before_update_after_submit` | `on_quotation_before_update_after_submit` |
|  |  | `erpnext_proposals.erpnext_proposals.utils.quotation.on_quotation_before_update_after_submit` |
| `Sales Invoice` | `validate` | `propagate_project_from_subscription` |
|  |  | `erpnext_proposals.erpnext_proposals.utils.subscription.propagate_project_from_subscription` |
| `Sales Order` | `validate` | `on_sales_order_validate` |
|  |  | `erpnext_proposals.erpnext_proposals.utils.sales_order.on_sales_order_validate` |
| `Sales Order` | `on_submit` | `on_sales_order_submit` |
|  |  | `erpnext_proposals.erpnext_proposals.utils.sales_order.on_sales_order_submit` |
| `Subscription` | `validate` | `validate_subscription_proposal_links` |
|  |  | `erpnext_proposals.erpnext_proposals.utils.subscription.validate_subscription_proposal_links` |
| `Subscription` | `before_update_after_submit` | `validate_subscription_proposal_links` |
|  |  | `erpnext_proposals.erpnext_proposals.utils.subscription.validate_subscription_proposal_links` |
| `Timesheet` | `before_validate` | `timesheet_recover_costs` |
|  |  | `erpnext_proposals.erpnext_proposals.utils.labor_cost.timesheet_recover_costs` |
| `Timesheet` | `validate` | `timesheet_warn_pending_cost` |
|  |  | `erpnext_proposals.erpnext_proposals.utils.labor_cost.timesheet_warn_pending_cost` |
| `Timesheet` | `before_submit` | `timesheet_block_submit_without_cost` |
|  |  | `erpnext_proposals.erpnext_proposals.utils.labor_cost.timesheet_block_submit_without_cost` |


## fixtures

Fixtures exportados con `bench export-fixtures`:

- `{'doctype': 'Custom Field'}`
- `{'doctype': 'Role'}`
- `{'doctype': 'Workflow'}`
- `{'doctype': 'Workflow State'}`
- `{'doctype': 'Property Setter'}`
- `{'doctype': 'Notification'}`

<!--
  ARCHIVO GENERADO AUTOMÁTICAMENTE. NO EDITAR MANUALMENTE.
  Regenerar con: python3 scripts/generate_reference.py
  Fecha generación: 2026-12-24 14:26
-->


# Referencia — API

Funciones expuestas como endpoints HTTP via `@frappe.whitelist()`.
Accesibles desde el cliente JS con `frappe.call({method: '...'})` o desde Python con `frappe.get_attr('...')`.


## Índice

- **erpnext_proposals/erpnext_proposals/utils/capture.py**
  - [`compute_price`](#compute-price)
  - [`compute_margin`](#compute-margin)
  - [`commercial_tree`](#commercial-tree)
  - [`items_in_group`](#items-in-group)
  - [`resolve_profile`](#resolve-profile)
  - [`add_products`](#add-products)
  - [`add_to_sales_order`](#add-to-sales-order)
  - [`add_to_purchase_order`](#add-to-purchase-order)
  - [`add_service`](#add-service)
  - [`add_hours_bundle`](#add-hours-bundle)
- **erpnext_proposals/erpnext_proposals/utils/configurator.py**
  - [`commercial_grade_options`](#commercial-grade-options)
  - [`estimate_service_cost`](#estimate-service-cost)
  - [`commercial_grade_query`](#commercial-grade-query)
  - [`commercial_sales_item_query`](#commercial-sales-item-query)
  - [`commercial_families`](#commercial-families)
  - [`templates_for_item`](#templates-for-item)
  - [`suggest_template_for_items`](#suggest-template-for-items)
  - [`external_cost_preview`](#external-cost-preview)
  - [`external_classification_root`](#external-classification-root)
  - [`item_group_children`](#item-group-children)
  - [`recommended_item_groups`](#recommended-item-groups)
- **erpnext_proposals/erpnext_proposals/utils/cost_center.py**
  - [`resolve_cost_center_for_items`](#resolve-cost-center-for-items)
- **erpnext_proposals/erpnext_proposals/utils/cost_matrix.py**
  - [`rebuild_cost_matrix`](#rebuild-cost-matrix)
- **erpnext_proposals/erpnext_proposals/utils/economic_calendar.py**
  - [`get_economic_evaluation`](#get-economic-evaluation)
  - [`get_duration_sensitivity`](#get-duration-sensitivity)
- **erpnext_proposals/erpnext_proposals/utils/economic_summary.py**
  - [`get_economic_summary`](#get-economic-summary)
- **erpnext_proposals/erpnext_proposals/utils/labor_cost.py**
  - [`feed_activity_cost_from_employees`](#feed-activity-cost-from-employees)
- **erpnext_proposals/erpnext_proposals/utils/legacy_repair.py**
  - [`repair_legacy_economic_snapshot`](#repair-legacy-economic-snapshot)
- **erpnext_proposals/erpnext_proposals/utils/print_format.py**
  - [`get_proposal_print_formats`](#get-proposal-print-formats)
  - [`get_print_format_status`](#get-print-format-status)
  - [`get_effective_commercial_print_format`](#get-effective-commercial-print-format)
  - [`download_commercial_draft_pdf`](#download-commercial-draft-pdf)
  - [`get_effective_sow_print_format`](#get-effective-sow-print-format)
  - [`download_sow_draft_pdf`](#download-sow-draft-pdf)
  - [`download_rentabilidad_draft_pdf`](#download-rentabilidad-draft-pdf)
- **erpnext_proposals/erpnext_proposals/utils/project.py**
  - [`create_project_from_quotation`](#create-project-from-quotation)
- **erpnext_proposals/erpnext_proposals/utils/proposal_rejection.py**
  - [`reject_proposal`](#reject-proposal)
- **erpnext_proposals/erpnext_proposals/utils/proposal_versioning.py**
  - [`create_new_proposal_version`](#create-new-proposal-version)
- **erpnext_proposals/erpnext_proposals/utils/purchasing.py**
  - [`make_material_request`](#make-material-request)
  - [`make_purchase_order_from_material_request`](#make-purchase-order-from-material-request)
- **erpnext_proposals/erpnext_proposals/utils/quotation.py**
  - [`suggest_proposal_title_for_form`](#suggest-proposal-title-for-form)
  - [`resync_scope_from_catalog`](#resync-scope-from-catalog)
  - [`add_missing_scope_items_from_items`](#add-missing-scope-items-from-items)
  - [`regenerate_sections_from_template`](#regenerate-sections-from-template)
  - [`get_template_optional_sections`](#get-template-optional-sections)
  - [`get_proposal_documents_status`](#get-proposal-documents-status)
- **erpnext_proposals/erpnext_proposals/utils/scope_item_links.py**
  - [`get_scope_items_for_item`](#get-scope-items-for-item)
  - [`set_scope_items_for_item`](#set-scope-items-for-item)
  - [`scope_package_query`](#scope-package-query)
  - [`get_scope_package_scope_items`](#get-scope-package-scope-items)


---


## `erpnext_proposals/erpnext_proposals/utils/capture.py`


### `compute_price(cost, margin_pct)`

**Módulo:** `erpnext_proposals.erpnext_proposals.utils.capture`

Precio de venta a partir de costo y **margen bruto** (%). Reutiliza el motor económico genérico.


### `compute_margin(cost, price)`

**Módulo:** `erpnext_proposals.erpnext_proposals.utils.capture`

Margen bruto (%) implícito en un precio dado — permite **modificar el precio y actualizar el margen**.


### `commercial_tree(company, parent)`

**Módulo:** `erpnext_proposals.erpnext_proposals.utils.capture`

Hijos (Item Groups) de un nodo para navegar la jerarquía comercial. Sin ``parent`` arranca en la


### `items_in_group(item_group, txt)`

**Módulo:** `erpnext_proposals.erpnext_proposals.utils.capture`

Items vendibles de un Item Group (para filtrar la familia). Incluye el perfil de captura resuelto.


### `resolve_profile(item_code, item_group, company)`

**Módulo:** `erpnext_proposals.erpnext_proposals.utils.capture`

Perfil de captura de un Item (o Item Group) + handler externo si el perfil es «catálogo externo».


### `add_products(quotation, lines, common)`

**Módulo:** `erpnext_proposals.erpnext_proposals.utils.capture`

Captura múltiple de productos en una **propuesta** (Quotation) en Borrador (ADR-0038): precio por


### `add_to_sales_order(sales_order, lines, common)`

**Módulo:** `erpnext_proposals.erpnext_proposals.utils.capture`

Captura múltiple de productos directamente en una **Orden de Venta** en Borrador, **sin Quotation


### `add_to_purchase_order(purchase_order, lines)`

**Módulo:** `erpnext_proposals.erpnext_proposals.utils.capture`

Captura múltiple de productos en una **Orden de Compra** en Borrador, **sin Quotation previa**


### `add_service(quotation, item_code, price, cost, margin_pct, economic, activities, externals)`

**Módulo:** `erpnext_proposals.erpnext_proposals.utils.capture`

Captura de un **servicio profesional** (ADR-0038): una línea de servicio + sus actividades (alcance


### `add_hours_bundle(quotation, item_code, commercialized_hours, rate, cost_per_hour, margin_pct, economic, profiles)`

**Módulo:** `erpnext_proposals.erpnext_proposals.utils.capture`

Captura de una **bolsa de horas** (ADR-0038): línea con ``qty = horas comercializadas`` y ``rate =


## `erpnext_proposals/erpnext_proposals/utils/configurator.py`


### `commercial_grade_options(company)`

**Módulo:** `erpnext_proposals.erpnext_proposals.utils.configurator`

Opciones de categoría para el configurador: cada categoría comercializable con su estado de costo


### `estimate_service_cost(company, activities, conversion_rate)`

**Módulo:** `erpnext_proposals.erpnext_proposals.utils.configurator`

Estimación AGREGADA (solo presentación) del costo laboral de un servicio profesional, para el panel


### `commercial_grade_query(doctype, txt, searchfield, start, page_len, filters)`

**Módulo:** `erpnext_proposals.erpnext_proposals.utils.configurator`

Link-query para el configurador: restringe ``Employee Grade`` a las categorías COMERCIALIZABLES de la


### `commercial_sales_item_query(doctype, txt, searchfield, start, page_len, filters)`

**Módulo:** `erpnext_proposals.erpnext_proposals.utils.configurator`

Link-query del selector «Producto o servicio» del configurador (ADR-0038): Items **vendibles y


### `commercial_families(company)`

**Módulo:** `erpnext_proposals.erpnext_proposals.utils.configurator`

Familias comerciales del asistente (Inc-01): Item Groups **inmediatamente inferiores** a la raíz


### `templates_for_item(item_code)`

**Módulo:** `erpnext_proposals.erpnext_proposals.utils.configurator`

Proposal Templates sugeridas para un Item, por PRECEDENCIA de nivel (Inc-05), sobre la única tabla de


### `suggest_template_for_items(item_codes)`

**Módulo:** `erpnext_proposals.erpnext_proposals.utils.configurator`

Plantilla ÚNICA e inequívoca para un CONJUNTO de artículos, aplicando a la plantilla el MISMO criterio


### `external_cost_preview(item_code, qty, company, transaction_date, uom)`

**Módulo:** `erpnext_proposals.erpnext_proposals.utils.configurator`

Costo externo de REFERENCIA (solo lectura) para el configurador comercial (insumos externos).


### `external_classification_root(company)`

**Módulo:** `erpnext_proposals.erpnext_proposals.utils.configurator`

Raíz del selector de insumos externos: Proposal Settings.external_classification_root_item_group de la


### `item_group_children(parent, company)`

**Módulo:** `erpnext_proposals.erpnext_proposals.utils.configurator`

Hijos de un Item Group para el selector gráfico (jerarquía NATIVA, sin nombres/niveles hardcodeados).


### `recommended_item_groups(company)`

**Módulo:** `erpnext_proposals.erpnext_proposals.utils.configurator`

Grupos FINALES (is_group=0) recomendados: dentro del subárbol de la raíz configurada y etiquetados con


## `erpnext_proposals/erpnext_proposals/utils/cost_center.py`


### `resolve_cost_center_for_items(company, item_codes)`

**Módulo:** `erpnext_proposals.erpnext_proposals.utils.cost_center`

Resuelve, EN VIVO y antes de guardar, el centro de costos único para un conjunto de artículos.


## `erpnext_proposals/erpnext_proposals/utils/cost_matrix.py`


### `rebuild_cost_matrix()`

**Módulo:** `erpnext_proposals.erpnext_proposals.utils.cost_matrix`

Reconstruye la matriz desde ``Employee.ctc`` por (Company, Employee Grade). Idempotente; conserva


## `erpnext_proposals/erpnext_proposals/utils/economic_calendar.py`


### `get_economic_evaluation(quotation_name)`

**Módulo:** `erpnext_proposals.erpnext_proposals.utils.economic_calendar`

Modelo RICO de la Evaluación Económica para presentación (ADR-0018 Fase 2A): resumen, composición por


### `get_duration_sensitivity(quotation_name, down_months, up_months)`

**Módulo:** `erpnext_proposals.erpnext_proposals.utils.economic_calendar`

Sensibilidad de la **duración del proyecto** (ADR-0018 Fase 2C). Evalúa la MISMA propuesta a plazos


## `erpnext_proposals/erpnext_proposals/utils/economic_summary.py`


### `get_economic_summary(quotation)`

**Módulo:** `erpnext_proposals.erpnext_proposals.utils.economic_summary`

Endpoint para el panel del formulario. Gatea por permiso de rentabilidad (no lanza: devuelve


## `erpnext_proposals/erpnext_proposals/utils/labor_cost.py`


### `feed_activity_cost_from_employees()`

**Módulo:** `erpnext_proposals.erpnext_proposals.utils.labor_cost`

Alimentación inicial de ``Activity Cost`` para TODOS los empleados activos existentes, SIN exigir


## `erpnext_proposals/erpnext_proposals/utils/legacy_repair.py`


### `repair_legacy_economic_snapshot(quotation_name, dry_run)`

**Módulo:** `erpnext_proposals.erpnext_proposals.utils.legacy_repair`

Repara el snapshot económico legacy de UNA Quotation histórica (por nombre). fail-closed.


## `erpnext_proposals/erpnext_proposals/utils/print_format.py`


### `get_proposal_print_formats(doctype, txt, searchfield, start, page_len, filters)`

**Módulo:** `erpnext_proposals.erpnext_proposals.utils.print_format`

Query central del campo Link para elegir el Print Format de una propuesta.


### `get_print_format_status(pf_name)`

**Módulo:** `erpnext_proposals.erpnext_proposals.utils.print_format`

Estado de elegibilidad de un Print Format referenciado (para el warning del cliente).


### `get_effective_commercial_print_format(quotation)`

**Módulo:** `erpnext_proposals.erpnext_proposals.utils.print_format`

Formato comercial efectivo de una Quotation (usado por el botón de impresión en JS).


### `download_commercial_draft_pdf(quotation)`

**Módulo:** `erpnext_proposals.erpnext_proposals.utils.print_format`

Descarga un PDF **BORRADOR** (no oficial) de la Propuesta Comercial, para revisión externa


### `get_effective_sow_print_format(quotation)`

**Módulo:** `erpnext_proposals.erpnext_proposals.utils.print_format`

Print Format SOW efectivo de una Quotation (o vacío si la plantilla no define SOW). Lo usa el JS


### `download_sow_draft_pdf(quotation)`

**Módulo:** `erpnext_proposals.erpnext_proposals.utils.print_format`

Descarga un PDF **BORRADOR** del SOW mientras la Quotation sigue editable. Mismo mecanismo que


### `download_rentabilidad_draft_pdf(quotation)`

**Módulo:** `erpnext_proposals.erpnext_proposals.utils.print_format`

Descarga un PDF **BORRADOR** de la Rentabilidad Estimada mientras la Quotation sigue editable.


## `erpnext_proposals/erpnext_proposals/utils/project.py`


### `create_project_from_quotation(quotation_name)`

**Módulo:** `erpnext_proposals.erpnext_proposals.utils.project`


## `erpnext_proposals/erpnext_proposals/utils/proposal_rejection.py`


### `reject_proposal(quotation, reason, action)`

**Módulo:** `erpnext_proposals.erpnext_proposals.utils.proposal_rejection`

Rechaza la propuesta `quotation` aplicando `action` y registrando `reason` (obligatorio) de forma


## `erpnext_proposals/erpnext_proposals/utils/proposal_versioning.py`


### `create_new_proposal_version(quotation_name, summary, reason)`

**Módulo:** `erpnext_proposals.erpnext_proposals.utils.proposal_versioning`

Create a new proposal version from a Rejected submitted Quotation.


## `erpnext_proposals/erpnext_proposals/utils/purchasing.py`


### `make_material_request(quotation)`

**Módulo:** `erpnext_proposals.erpnext_proposals.utils.purchasing`

Construye (sin guardar) una **Material Request** *Purchase* nativa con los componentes externos de la


### `make_purchase_order_from_material_request(material_request, supplier)`

**Módulo:** `erpnext_proposals.erpnext_proposals.utils.purchasing`

Genera (sin guardar) la **Orden de Compra NATIVA** desde una Material Request *Purchase*, aplicando el


## `erpnext_proposals/erpnext_proposals/utils/quotation.py`


### `suggest_proposal_title_for_form(item_codes, proposal_template)`

**Módulo:** `erpnext_proposals.erpnext_proposals.utils.quotation`

Sugerencia para el PRELLENADO en el formulario (incl. Quotation NUEVA/sin guardar). Recibe la lista


### `resync_scope_from_catalog(quotation_name, dimensions)`

**Módulo:** `erpnext_proposals.erpnext_proposals.utils.quotation`

Sincroniza explícitamente la propuesta con el catálogo, por DIMENSIONES seleccionables (ADR-0034).


### `add_missing_scope_items_from_items(quotation_name)`

**Módulo:** `erpnext_proposals.erpnext_proposals.utils.quotation`

Acción MANUAL explícita: revisa TODOS los Items actuales de la Quotation y agrega únicamente las


### `regenerate_sections_from_template(quotation)`

**Módulo:** `erpnext_proposals.erpnext_proposals.utils.quotation`

Regeneración EXPLÍCITA del contenido narrativo desde el Proposal Template vigente.


### `get_template_optional_sections(template)`

**Módulo:** `erpnext_proposals.erpnext_proposals.utils.quotation`

Secciones OPCIONALES de un Proposal Template para el selector `proposal_optional_sections`.


### `get_proposal_documents_status(quotation)`

**Módulo:** `erpnext_proposals.erpnext_proposals.utils.quotation`

Comprobación REAL de que los documentos oficiales de la propuesta ya fueron generados/adjuntados.


## `erpnext_proposals/erpnext_proposals/utils/scope_item_links.py`


### `get_scope_items_for_item(item)`

**Módulo:** `erpnext_proposals.erpnext_proposals.utils.scope_item_links`

Scope Items asociados a un Item (child + legacy) para el diálogo desde el formulario Item.


### `set_scope_items_for_item(item, scope_items)`

**Módulo:** `erpnext_proposals.erpnext_proposals.utils.scope_item_links`

Guarda la selección de Scope Items para UN Item (edición explícita del usuario, no migración):


### `scope_package_query(doctype, txt, searchfield, start, page_len, filters)`

**Módulo:** `erpnext_proposals.erpnext_proposals.utils.scope_item_links`

Link-query del picker "Agregar paquete de alcance" (issue #55). Un **paquete de alcance** es un Item


### `get_scope_package_scope_items(item)`

**Módulo:** `erpnext_proposals.erpnext_proposals.utils.scope_item_links`

Preview (code + title) de los Scope Items habilitados de un Item-paquete, para el diálogo de #55.

# CONTINUITY.md — erpnext_proposals

**Fecha:** 2027-01-01
**Rama activa:** `feat/configurator-edit-row` (base `upstream/version-16` = v0.50.0 → objetivo **v0.51.0**, MINOR)
**Tarea actual:** entrega del configurador comercial único + economía (ADR-0041), identidad de documentos oficial/borrador, aprovisionamiento nativo OV→OC (ADR-0040) y actualización automática del menú Crear→Ver Proyecto (182.35).

---

## PR actual — v0.51.0 (`feat/configurator-edit-row`)

Commits:
- `354c170` — **fix(configurador):** espera la asignación de Proposal Template (carrera asíncrona).
- `b33e6e1` — **feat(configurador+economía):** configurador comercial único + trazabilidad nativa + atribución APU + **plazo general derivado (ADR-0041)**.
- `a360c71` — **fix(documentos):** identifica el PDF oficial vs borrador por contexto de generación (no solo por estado); jinja `is_proposal_draft_pdf` + `on_quotation_on_submit`.
- `314498f` — **feat(aprovisionamiento):** OC **nativa** desde la OV (OV→OC **sin Material Request**) + precarga nativa de campos + **trazabilidad nativa OV↔OC** por `Purchase Order Item.sales_order` (Conexiones nativas en ambos sentidos; `sales_order_item` solo en sold_mirror; externos sin asociación falsa ni efecto en `ordered_qty`). Retiro operativo de MR.
- `ec035e2` — **fix(quotation):** el menú «Propuesta» pasa a «Ver Proyecto» solo al ganar (sondeo acotado en cliente: 1 s / 7 s + aviso no bloqueante; reutiliza `reload_doc`; sin tocar la generación async).
- bump `0.50.0 → 0.51.0` (MINOR) + CONTINUITY (este commit).

**Validación:** suite completa en `test-erpnext_proposals.localhost --lightmode` (ver reporte del PR); `ruff` + `prettier` + `mkdocs build --strict` OK. Aprovisionamiento y 182.35 validados en GUI (proposals-acti.dev).

**Homologación staging/producción:** `bench --site <site> migrate` (sincroniza Number Cards/Charts standard, fixtures, Print Formats standard) + `bench build --app erpnext_proposals`. **Print Formats — reload forzado** tras merge (control de cambios del app): `frappe.reload_doc('ERPNext Proposals','Print Format','Propuesta Comercial',force=True)` y `…'Rentabilidad Estimada',force=True)` (este PR **sincroniza el html del PF interno Rentabilidad Estimada**). Sin Custom Fields nuevos adicionales ni patches.

**Pendientes (fuera de esta entrega):** merge/tag/release por autorización; **inmutabilidad documental (182.32)** queda pendiente explícito.

> El contexto previo (v0.50.0 y anteriores) se conserva abajo como historial.

---

## PR previo — v0.50.0 (`feat/ssot-proposal-traceability`, mergeado)

Commits:
- `1e5ea64` — **feat(recurrencia): ADR-0040** — aprovisionamiento y facturación recurrente por Auto Repeat
  nativo. Compras por OV→OC nativo (+MR opcional de insumos no vendidos; sin imponer costo; trazabilidad por
  `Purchase Order Item.proposal_required_item`). Ventas: factura inicial por frecuencia
  (`prepare_initial_recurring_invoices`, reutiliza el botón «Generar facturas recurrentes»; importe/moneda del
  documento sobre ocurrencias del motor) + hook `on_recurring` que conserva `sales_order`/`so_detail` (→
  `per_billed`) + último periodo absorbe el remanente (reconciliación exacta, multimoneda correcto). Addenda
  con OV propia. Retirado el generador propio (único mecanismo = Auto Repeat nativo) y el botón «Compromisos de
  compra». Único Custom Field nuevo: `Purchase Order Item.proposal_required_item` (prefijo `proposal_`).
- bump `0.49.0 → 0.50.0` + CONTINUITY (este commit).

**Validación:** suite completa **1087 OK**; ruff + prettier + `mkdocs build --strict` OK. Verificación
funcional en vivo (proposals-acti.dev): Auto Repeat nativo + hook conservan enlaces y `per_billed`; multimoneda
USD (2,400/12 = 200 USD/mes, moneda del documento); remanente exacto. Despliegue estándar (`migrate`/`build`),
sin Custom Fields nuevos adicionales ni patches.

**Pendientes:** merge/tag/release por autorización; Bloque 4 (conciliación CFDI en `facturacion_mexico`).

> El contexto previo (v0.49.0 y anteriores) se conserva abajo como historial.

---

## PR previo — v0.49.0 (`feat/workspace-dashboard`, PR #101 mergeado)

Commits:
- `a564c5b` — **feat(workspace):** tablero comercial nativo (7 Number Cards: total + 6 estados; 2 Dashboard
  Charts: por estado [Group By] y por mes [Count time-series]). 100% nativo (sin HTML/JS, sin DocTypes/endpoints,
  sin fixtures): metadata standard de módulo sincronizada por `bench migrate`. Indicadores YTD auto
  (`frappe.datetime.year_start()`..`get_today()`), empresa por defecto del site
  (`frappe.defaults.get_user_default("Company")`), solo propuestas vigentes sin duplicidad
  (`superseded_by_proposal` vacío + `proposal_group!=""` + `docstatus<2`). Docs: CLAUDE.md +
  `docs/tecnico/despliegue-produccion.md`.
- `d98f1af` — **fix(project):** `operative_occurrences` evita «Entregar» redundante cuando el alcance se captura
  POR ITEM (filas sin `source_row`, p. ej. bolsa de horas vía `add_hours_bundle`); reusa el fallback de
  `item_code` del materializador y preserva la independencia por ocurrencia (Tema 1). Forward-only (no
  re-materializa proyectos existentes). + 2 tests de regresión.
- bump `0.48.0 → 0.49.0` + CONTINUITY (este commit).

**Validación dev:** `bench migrate` limpio en el site; tablero verificado contra datos reales (site de pruebas, YTD):
Total 89 = Borrador 47 + Ganada 32 + Rechazada 7 (dedup) + En Revisión 3. Tests por impacto del fix de bolsa:
test_procurement (7, incl. 2 nuevos), date_hierarchy (8), operative_assignee (5), auto_project (20),
procurement_continuity (9), economic_calendar (135), scope_fallbacks (10), apply_addendum (18),
versioned_project_on_won (4) → TODOS OK. ruff + mkdocs --strict OK.

**Pendientes documentados (inventario privado):** pack privado **v2.6.0** (bolsa: Vigencia=plazo contractual,
campos editoriales en BOLSAHR-001, «(2:1)» corregido) aplicado a dev y pendiente de despliegue a staging/prod;
seguimiento de horas de bolsa (saldo consolidado) y display de vigencia = PMO; responsables de bolsa = config.
acti_customs se coordina en su propia sesión.

> El contexto previo (v0.48.0 y anteriores) se conserva abajo como historial.

---

## PR previo — v0.48.0 (`fix/autofill-template-cost-center`)

Commits:
- `cc359fb` — autofill único-o-manual de Proposal Template y Cost Center en el configurador (reconciliador
  genérico que respeta el valor manual y revoca la sugerencia automática obsoleta al cambiar los ítems);
  distinción compromiso-SKU vs duración contractual en la Rentabilidad Estimada; `suggest_template_for_items`.
- `d48df67` — Rentabilidad Estimada: renovaciones explícitas (número + meses contractuales).
- `3d71564` — **Proposal Settings** (DocType propio): reorg de secciones/columnas (catálogo comercial en 2
  columnas; reglas económicas a ancho completo + "Valores por defecto" en 2 columnas; automatización OV |
  correo) y labels/descripciones orientadas al usuario, sin ADR/código ni ocultar campos visibles.
  **Precarga de Items requeridos**: resolución por Item Group que sube por la cadena de ancestros
  (Item → grupo inmediato → ancestro más cercano), reutilizando `_item_group_chain_nearest_first`.
  **Materialización de Project**: grupo único «Aprovisionamiento externo» para aprovisionamientos y único
  «Entrega de productos» para las «Entregar» (los Ítems con alcance conservan su grupo por Ítem); el grupo
  compartido no fija `source_quotation` (agregador de proyecto). Tests y docs actualizados + referencia regenerada.
- bump `0.47.0 → 0.48.0` + CONTINUITY (este commit).

**Validación dev:** `bench migrate` limpio en el site de desarrollo; layout de Proposal Settings verificado en
meta (22 campos de datos, 21 visibles, sin perder ninguno). Suite completa en el site de pruebas:
**1066 tests OK** tras corregir el defecto del grupo compartido (sin `source_quotation`). Email Queue de
dos cotizaciones de prueba auditada (avisos correctos; `Not Sent` por entorno dev, no por lógica).

**Nota P4 (sin código):** los Items de costo interno (`is_sales_item=0 ∧ is_purchase_item=0`) ya quedan fuera
de los selectores nativos de OV/OC; única salvedad nativa aceptada: el flujo de OC subcontratada filtra por
`is_stock_item=0`. **P5:** skill `form-presentation` documentado en frappe-infrastructure (repo aparte).

**Dependencia cross-repo (fuera de este PR):** la Incidencia 02 del Cotizador Microsoft y el pack privado
v2.5.0 viven en acti_customs / pack privado; se integran por separado, después de este PR.

> El contexto previo (v0.47.0 y anteriores) se conserva abajo como historial.

---

## PR previo — v0.47.0 (`feat/inc09-panel-horas`)

Commits:
- `e89fdbb` — Inc-01 (familias = hijos de la raíz comercial + item query por subárbol), Inc-02 (tarjeta «Cotizador
  Microsoft» en el asistente + exclusión de Microsoft del selector convencional + mockup «Crear nuevo producto»
  deshabilitado), Inc-05 (plantilla por Item Group con precedencia Item>grupo directo>ancestro; campo `item_group` en
  Proposal Template Item; disparador único `Quotation Item.item_code`), Inc-09 (panel de horas).
- `4637f6d` — Inc-13 (duración individual por línea dirige ingreso/costo/mano de obra; captura por línea sin pisar el
  plazo general; `_scope_effort` por componente con fallback), Inc-03 (renovaciones NCE en `procurement_occurrences`,
  canal `nce`, Tasks de control sin OC automática), fix regresión de perfil de captura (`_wizDispatch` por grupo real),
  guard de conciliación (ítem repetido con labor → aviso claro), `apply_line_commitment_exception`, docs.
- bump `0.46.0 → 0.47.0` + CONTINUITY (este commit).

**Validación GUI (usuario, SAL-QTN real):** motor económico, excepciones comerciales e independencia de plazos por
componente (60/36/18/48) VALIDADOS. Tests por impacto verdes (economic_calendar 135, procurement_continuity 9,
auto_project 20, capture 10, configurator 15).

**Dependencia cross-repo:** Inc-02/03/05 dependen de **acti_customs** (hook opcional `proposal_capture_profiles` +
cambios del Cotizador Microsoft). Orden de integración: **erpnext_proposals primero**, luego acti_customs (que invoca
`apply_line_commitment_exception` y degrada sin error si erpnext_proposals no está). Ver PR de acti_customs (v0.8.0).

**Pendiente de contenido (no de motor):** Print Format comercial (comunicar duraciones, ocultar códigos internos,
Microsoft en inglés, limpiar texto de prueba) — vive en el pack privado, fuera del repo.

> El contexto previo (v0.46.0 y anteriores) se conserva abajo como historial.

---

## PR actual — v0.46.0 (`feature/print-universal`)

Commit:
- `b0cb1f7` — `enabled` en Proposal Template (inhabilitar una plantilla sin borrarla ni afectar las
  propuestas históricas; reactivable); el configurador (`templates_for_item`) excluye las deshabilitadas de
  sus sugerencias; `link_filters` nativos en `proposal_template` (enabled=1) y `proposal_print_format`
  (doc_type=Quotation, disabled=0) retirando el `set_query` JS redundante (se conserva la validación de
  servidor y el aviso de referencia obsoleta); botón «Agregar desde biblioteca» en la tabla de secciones
  (snapshot editable e independiente del maestro); doc de usuario actualizada; bump 0.45.0 → 0.46.0.

Suite completa **1063 OK** (site de pruebas migrado). Motor de render/PDF y formatos existentes intactos.

**Fuera de este PR (decisión del usuario):** el Print Format «Propuesta Universal» **no** se incluye en el
app — un app no distribuye Print Formats; van en el **pack privado de cada empresa**. Su JSON independiente
se conserva en `/home/erpnext/Descargas/Propuesta_Universal.print_format.json` y su instalación se documenta
en el procedimiento privado de despliegue. Validación de logos (Company/Customer) y DFP External Storage:
pendiente para staging.

> El contexto previo (v0.45.0 y anteriores) se conserva abajo como historial.

---

## PR actual — v0.45.0 (`feat/configurador-asistente-inicial`) — historial

Commits:
- `fec452e` — asistente comercial visual, UX de configuradores y presentación de la Evaluación Económica.
- `64d30a2` — configurador de insumos externos reutilizable, alta simplificada de productos y registro
  nativo de precio de compra.
- `37631a1` — UX del modal de insumos externos (producto existente como sección principal; alta de producto
  nuevo como tarjetas horizontales compactas al final; descripción junto a la captura; el selector no
  auto-despliega su lista); **costo**: el alta de Item Price fija `valid_from = transaction_date` de la
  cotización (corrige costo $0 por precio aún no vigente a la fecha de la propuesta); el materializador
  re-resuelve costos no determinados **solo en Borrador** (economía aprobada inmutable); «Descripción general
  del producto» vía Property Setter `Item.description.allow_in_quick_entry=1` (reetiquetada solo en nuestro
  diálogo); **retiro completo del mecanismo provisional** (generador `PEND-`, `provisional_item_group`,
  precarga, avisos y bloqueos won/emisión); `docs/referencia` regenerada.
- (+ bump `__version__` a **0.45.0** y esta actualización de CONTINUITY.)

Suite completa **1063 OK** (site de pruebas migrado). Resolutor/fórmulas económicas intactos.

**Config por-sitio (GUI, no viaja en fixtures):** ver el procedimiento privado de despliegue (§B) —
Proposal Settings (por Company), `Stock Settings.stock_uom`, `Buying Settings.buying_price_list`,
`item_naming_by="Item Code"`, descripciones de Item Groups (`proposal_group_hint`), Tags
`Recomendado-Propuestas`. El Property Setter de descripción se aplica por `bench migrate`.

**Regularización del site de desarrollo (GUI, pendiente de autorización):** producto de prueba de alta en
el grupo «Pendientes de clasificación» + valor huérfano `provisional_item_group` en Proposal Settings.

> El contexto previo (ADR-0038/0039, v0.44.0) se conserva abajo como historial.

---

## Recuperación rápida

Un único PR sobre `upstream/version-16` con el ADR-0038 **y** su implementación (decisión del usuario:
no hay release solo-documental; el ADR y su implementación son el mismo desarrollo). Bump **MINOR**
(nuevas capacidades compatibles hacia atrás). Los 3 commits documentales previos se conservan.

Implementación (tests en el site de pruebas dedicado, suite completa **944 OK**):

- `utils/configurator.py` — núcleo genérico: margen bruto (`price_from_cost_and_margin`), resolución de
  perfil de captura por herencia Item→Item Group→raíz comercial→Convencional, registro extensible
  (`get_capture_profile_handlers`).
- `utils/capture.py` — capa del despachador: navegación comercial, `resolve_profile` (+ handler externo),
  `compute_price`/`compute_margin` y `add_products` (captura múltiple, común+excepción+precio directo,
  identidad, costo congelado multimoneda).
- `public/js/quotation_configurator.js` — botón «Agregar producto o servicio»: navega la familia, resuelve
  el perfil, captura múltiple de productos y despacha al handler de catálogo externo registrado.
- `utils/quotation.py` — modos de cantidad del Item requerido (`fijo`/`proporcional`/`particular` + `base_qty`).
- `utils/purchase_order.py` + doc_event `Purchase Order.validate` — continuidad de identidad OV→OC
  (fill-if-empty a `manufacturer`/`manufacturer_part_no` nativos).
- `fixtures/custom_field.json` (+ allowlist `hooks.py`) — 7 Custom Fields autorizados:
  `proposal_capture_profile` (Item, Item Group), `proposal_manufacturer` / `proposal_manufacturer_part_no`
  (Quotation Item, Sales Order Item), `proposal_supplier` (Quotation Item).
- Proposal Settings `commercial_root_item_group`; Proposal Required Item Rule `quantity_mode` + `base_qty`.
- `acti_customs` (rama `feat/commercial-configurator-integration`) — registra su catálogo externo en el
  hook `proposal_capture_profiles` y delega el margen al motor genérico; sin tocar su UI.

Tests nuevos: `test_configurator.py` (11), `test_capture.py` (6), continuidad `test_identity_continuity.py`
(3), modos de cantidad en `test_required_items_autoload.py` (4).

---

## Estado actual

### Ya cerrado (implementado + probado)
- Núcleo económico (margen bruto), resolución de perfiles, registro extensible, continuidad de identidad
  Quotation→OV→OC — **probada por tests**.
- Despachador general + captura múltiple de productos + **configuradores de servicio profesional y bolsa de
  horas** (`add_service`/`add_hours_bundle`, server probado + JS funcional, sin «en construcción») + despacho
  a catálogo externo. Integración del catálogo externo; margen reutilizado.
- **Escalamiento de cantidades** `fijo/proporcional/particular` para costos externos **y** actividades/alcance
  (Scope Item `quantity_mode`), al sembrar y en resync — probado.
- **Punto 5 — continuidad operativa a adquisición/compra/facturación (COMPLETO, probado):** actividades de
  aprovisionamiento «Aprovisionar» por componente externo (hours=0, sin duplicar costo); identidad particular
  en Proposal Required Item (DocType propio: manufacturer/part_no/supplier/description/source_item_row);
  `utils/purchasing.py` → Material Request nativa → Orden de Compra nativa (operador-triggered, proveedor
  sugerido aplicado, trazabilidad por renglón, permisos nativos, idempotente); facturación OV→Factura; bolsa
  de horas → Tasks → Timesheet.
- Pruebas: mismo Item maestro independiente, versionamiento preserva identidad, multimoneda, MR→OC, seguridad.
- **Punto 6 — reutilización desde OV/OC sin Quotation previa (COMPLETO, probado):** captura
  document-agnostic — `add_to_sales_order` (venta: margen bruto + identidad en CF del Sales Order Item) y
  `add_to_purchase_order` (compra: costo sin margen + identidad en campos nativos). Navegación/perfiles/motor
  económico reutilizados solo donde aplican; sin dependencias de Quotation. Botones del configurador en los
  formularios de OV y OC (`sop_configurator.js`).
- Migrate en site de pruebas y de referencia funcional; `bench build`. Suite completa **966 OK**.

### ADR-0038 — implementación integral COMPLETA (pendiente solo QA por GUI y entrega)
Todos los puntos del ADR-0038 implementados y probados. Resta: QA funcional por GUI (usuario) y el ciclo de
entrega (versionamiento final + publicación), ambos fuera del alcance de esta etapa.

### Pendiente de entrega (no resolver aún, por indicación del usuario)
- Versionamiento final y operaciones de publicación (push/PR/merge/release). Bump provisional v0.42.0.
- Validaciones no ejecutadas: **Semgrep** (no instalado local) y **suite propia de acti_customs** (destructiva;
  no correr en el site de referencia).

---

## Riesgos / cuidados
- La arquitectura de `erpnext_proposals` permanece **genérica** (sin datos de cliente). Los catálogos
  concretos se conectan por extensión desde apps privadas.
- Mantener el control estricto de los **7 Custom Fields** autorizados: no agregar campos nativos ni
  Property Setters adicionales sin autorización específica.

---

## Archivos relevantes ahora

### Leer primero
- `docs/adr/0038-configurador-comercial-integral.md`
- `erpnext_proposals/erpnext_proposals/utils/configurator.py`

### No tocar
- `version-16` (protegida).

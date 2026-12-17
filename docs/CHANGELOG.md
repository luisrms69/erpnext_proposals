# Changelog — erpnext_proposals

## [No liberado]

### Fixed — Captura comercial (configurador) y layout de Quotation

- **Selector «Agregar producto o servicio»:** la familia se restringe a familias **terminales**
  (`is_group=0`) del subárbol de la raíz comercial; el producto se resuelve con una link-query de
  servidor (`commercial_sales_item_query`) acotada a la familia terminal elegida o, si no hay, al
  subárbol de la raíz comercial — nunca a todo el sistema ni a ítems administrativos.
- **Fila vacía inicial:** las tres rutas de captura (producto, servicio, bolsa de horas) reutilizan la
  fila vacía inicial que ERPNext deja en un documento nuevo (helper `CFG._claim_item_row`, mismo
  mecanismo del cotizador Microsoft) en vez de dejarla huérfana — resuelve el bloqueo de guardado.
- **Layout de Quotation:** se corrige la referencia rota del Custom Field `proposal_financing_section`
  (`insert_after` apuntaba a `proposal_contract_term_override`, inexistente) → `proposal_contract_term_months`.
  Reconecta la cadena de secciones (financiamiento → alcance → artículos requeridos), que en un `migrate`
  fresco (staging) quedaban mal ubicadas.

### Added — Registro centralizado de adquisiciones (espejo de abastecimiento)

Centraliza TODOS los requerimientos de abastecimiento en `Proposal Required Item` (DocType propio),
sin motor paralelo ni DocType nuevo, y sin alterar el motor económico ni los flujos nativos.

- **Esquema (`Proposal Required Item`, aplicado por `migrate`):** `requirement_kind`
  (`external_input` | `sold_mirror`) y `provisioning_channel` (`material_request` | `sales_order` |
  `nce` | `none`), ambos `read_only`.
- **Espejo de abastecimiento (`sold_mirror`):** por cada línea VENDIDA comprable (`is_purchase_item=1`)
  se registra —solo en Borrador, idempotente— un espejo con qty/identidad/presupuesto. **No aporta
  costo económico** (su costo ya vive en la línea vendida → sin doble conteo) y **no genera Material
  Request** (su compra va por la cadena nativa Orden de Venta → Orden de Compra). La mano de obra propia
  y las actividades internas (PMO) no generan espejo (`is_purchase_item=0`).
- **Canal de aprovisionamiento derivado:** `nce` para Items del catálogo Microsoft (discriminador
  `ms_product_id`), `sales_order` para el producto vendido, `material_request` para el insumo externo.
- **Trazabilidad:** nuevo Custom Field `Material Request Item.proposal_required_item` (Data, read-only)
  poblado al generar el MR; fluye por `material_request_item` → `purchase_order_item`.
- **Consumidores de costo (`economic_calendar`, reporte `profitability_estimate`):** ambos omiten
  `sold_mirror` (evita doble conteo). Addendas: el espejo queda fuera del fingerprint económico y
  dentro de uno nuevo de `procurement`.

### Fixed — Discriminador NCE por `ms_product_id`

`_item_is_nce` ahora clasifica el canal NCE por `ms_product_id` (identificador real de producto
Microsoft), no por `ms_catalog_active` (cuyo default antiguo marcaba a TODO Item). Sin este cambio, un
equipo ordinario se enrutaba por el canal `nce` en lugar de `sales_order`.

### Added — Configurador comercial integral (ADR-0038)

Implementación del configurador comercial descrito en el ADR-0038, **genérico e independiente de cualquier
organización** y con **máxima reutilización** de las capacidades existentes. Núcleo probado por tests:

- **Núcleo económico «un costo, un origen»** (`utils/configurator.py`): precio por **margen BRUTO**
  (`precio = ROUNDUP(costo / (1 − margen), 2)` → 100 con 25 % = 133.34), **distinto** del markup nativo de
  ERPNext; escribe el campo nativo `rate` y el margen lo deriva el motor económico existente.
- **Perfiles de captura** (Producto / Servicio profesional / Bolsa de horas / Catálogo externo /
  Convencional) resueltos por herencia **Item → Item Group → raíz comercial de la Company → Convencional**;
  nuevos Custom Fields `proposal_capture_profile` (Item, Item Group) y `commercial_root_item_group` en
  Proposal Settings. El perfil es independiente del comportamiento económico (recurrencia).
- **Registro extensible** de catálogos externos por el hook `proposal_capture_profiles` (mismo patrón que
  `proposal_title_classifiers`): el núcleo no conoce catálogos concretos.
- **Modos de cantidad** `fijo` / `proporcional` / `particular` para costos externos (Item requerido, con
  `base_qty` en la regla) **y** para actividades/alcance (`quantity_mode` en Scope Item: escala las horas
  por la cantidad de la línea al sembrar y en el resync — recálculo proporcional desde el valor base;
  particular conservado). Default `fijo` = comportamiento histórico.
- **Configuradores de servicio profesional y bolsa de horas** (`add_service` / `add_hours_bundle`,
  probados): línea + actividades (perfil = Designation + horas, costo de mano de obra por matriz de
  costos) + costos externos (required items) + condiciones económicas por línea (excepción); la bolsa usa
  `qty = horas comercializadas` y su alcance se vuelve Tasks al ganar (seguimiento por Timesheets).
- **Continuidad de identidad del producto Quotation → OV → OC** (**probada por tests**): fabricante y
  No. de parte (`proposal_manufacturer`, `proposal_manufacturer_part_no` en Quotation Item / Sales Order
  Item, `proposal_supplier` en Quotation Item) viajan nativamente a la OV y se propagan (fill-if-empty) a
  los campos **nativos** `manufacturer` / `manufacturer_part_no` del renglón de compra.
- **Captura del despachador** (`utils/capture.py`, probado): navegación de la jerarquía comercial
  (`commercial_tree` / `items_in_group`), resolución de perfil + handler externo (`resolve_profile`),
  precio/margen (`compute_price` / `compute_margin`) y **captura múltiple de productos** (`add_products`)
  con valores comunes + excepción por línea + precio directo, identidad particular y congelamiento de
  costo **multimoneda** (ADR-0024), sin duplicar el costo.
- **Despachador general en el formulario** (`public/js/quotation_configurator.js`): botón «Agregar
  producto o servicio» que navega la familia, resuelve el perfil y presenta el mecanismo de captura;
  para productos abre la captura múltiple; para un catálogo externo **despacha al handler registrado**
  (sin duplicar su botón propio).
- Integra un catálogo externo (apps privadas) por el nuevo mecanismo de extensión y reutiliza el motor
  de margen genérico (fuente única del redondeo comercial). Regulariza la navegación de ADR-0027..0038 en mkdocs.
- **Continuidad operativa a adquisición y compra** (ADR-0038 punto 5, **probada**): al ganar, cada
  componente externo (`Proposal Required Item` sin alcance) genera una actividad operativa
  «Aprovisionar — <item>» en el Project (ancla del requerimiento; `hours=0`, sin duplicar costo). La
  identidad particular del componente vive en Proposal Required Item (DocType propio): `manufacturer`,
  `manufacturer_part_no`, `supplier`, `description`, `source_item_row` (renglón de origen). `utils/purchasing.py`
  convierte el requerimiento en **Material Request nativa (Purchase)** y de ahí en **Orden de Compra nativa**
  (operador-triggered, sin auto-MR ni proceso paralelo), preservando identidad, **proveedor sugerido** y
  **trazabilidad por renglón** (Project + enlace nativo `material_request_item` + marcador `[PRI:<fila>]`).
  Respeta permisos nativos, valida estado/Project e **impide duplicados**. Continuidad a **facturación nativa**
  (OV → Factura: cantidad/importe/descripción/referencia) y **bolsa de horas → Tasks → Timesheet**, probadas.
- **Reutilización desde Orden de Venta y Orden de Compra sin Quotation previa** (ADR-0038 punto 6,
  **probado**): la captura es document-agnostic. `add_to_sales_order` aplica la semántica de **venta**
  (precio por margen bruto + identidad particular en los CF `proposal_manufacturer`/`proposal_manufacturer_part_no`
  del Sales Order Item); `add_to_purchase_order` aplica la semántica de **compra** (precio = costo, **sin
  margen comercial** — concepto de venta que no corresponde a compra; identidad en los campos **nativos**
  `manufacturer`/`manufacturer_part_no`). Reutiliza navegación/perfiles y el motor económico solo donde
  aplica, sin dependencias de Quotation ni duplicar su motor económico/alcance. Botones del configurador en
  los formularios de OV y OC (`public/js/sop_configurator.js`).
- Requiere `bench migrate` (7 Custom Fields nativos + campos de Proposal Settings / reglas / Scope Item /
  Proposal Required Item) y `bench build` (JS).

### Added — Motivo de rechazo obligatorio + notificación al autor (ADR-0037)

Al **Rechazar** una propuesta (y «Rechazar por Cliente») el aprobador **captura el motivo de forma
obligatoria** en ese momento; motivo y transición son **atómicos**; el motivo queda **inmutable**.

- Reutiliza el campo existente `proposal_revision_reason` como «motivo de rechazo de ESTA versión»
  (capturado al rechazar, en el doc rechazado; `read_only=1`). **No** se relabela ni se migran valores
  legacy (sin re-atribuir significado). Cada versión conserva su motivo → historial por la cadena.
- `reject_proposal` (whitelisted): escribe el motivo (`db.set_value`, bypass de submitted) y aplica la
  transición en la misma transacción. JS `before_workflow_action` pide el motivo; guard server-side exige
  motivo en toda transición `→ Rechazada` (fail-closed).
- `create_new_proposal_version` ya no pide el motivo: la versión nueva nace con el motivo vacío; el autor
  consulta el motivo del rechazo anterior (read-only) y documenta en `proposal_revision_summary`.
- Notification nativa `Propuesta Rechazada - Autor` (**`condition_type=Python`** — obligatorio para que
  dispare solo al pasar a Rechazada): Value Change de `workflow_state == "Rechazada"`, al **autor (owner) +
  asignados** (`send_to_all_assignees`), **Email + System Notification**, con motivo y enlace; **un aviso
  por destinatario** (dedup nativo con `set()`). Mensaje inline (sin Email Template).
- Requiere `bench migrate` (read_only del campo + Notification) y `bench build` (JS).


### Added — Resumen económico compacto en el formulario de Quotation (ADR-0036)

Panel `<details>` **colapsado por defecto**, sobre la tabla de productos (primera pestaña), con tres bloques:
**Resumen económico** (venta contractual, costo integrado, utilidad, margen %), **Composición del costo**
(mano de obra y compras externas con importe y % de participación) e **Indicadores de servicios** (horas
estimadas, costo prom./hora, precio prom./hora).

- **Reutiliza** el motor económico (`get_profitability_data`, fuente única); no duplica cálculo ni crea
  campos persistentes.
- **Precio prom./hora** por criterio A con **anti-distorsión**: solo ingreso/horas de líneas donde la mano
  de obra domina el costo externo (excluye licencias, equipos y productos con mano de obra accesoria).
- Sin horas → indicadores por hora **«No aplicable»**. Respeta el **permiso de rentabilidad** (no se muestra
  sin rol). Se re-renderiza al cambiar artículos; avisa si hay cambios sin guardar.
- Requiere `bench build` (JS). No requiere `bench migrate` (sin cambios de esquema).


### Added — Sugerencia de título comercial de la propuesta (ADR-0035)

`proposal_title` pasa a **obligatorio, prellenado y editable**, con una **sugerencia** en lenguaje natural
según la clasificación existente (Item Group de los artículos, con respaldo en el Proposal Template).

- Mecanismo **genérico** en erpnext_proposals (hook `proposal_title_classifiers`, resolutor
  `suggest_proposal_title`, seeder set-if-empty en `validate`, prellenado visible en `quotation.js`); la
  **taxonomía** Item Group→título la aporta cada app cliente vía el hook (Opción II). Sin campos nuevos
  (solo `reqd=1` en el campo existente), sin DocTypes, sin clasificación nueva.
- Regla: una categoría → su título; **mixto → «Propuesta comercial»** (sin prioridad especial); sin
  artículos → respaldo por plantilla; sin señal → no se prellena (evita el genérico prematuro). Nunca
  sobrescribe un título capturado/editado.
- Requiere `bench migrate` (obligatoriedad del campo) y `bench build` (JS).

### Changed — Sincronización SELECTIVA desde catálogo (ADR-0034) — v0.40.0

«Sincronizar alcance desde catálogo» pasa de reaplicar todo en bloque a dejar que el usuario **elija por
casilla** qué dimensiones reemplazar con el catálogo vigente; lo no seleccionado se **preserva**.

- Dimensiones independientes: **Alcance/actividades**, **Tarifas laborales**, **Condiciones económicas** y
  **Costos externos**. **Costos externos viene DESMARCADO por defecto**: un resync ya no sobrescribe costos
  ya materializados salvo decisión explícita del usuario (= resetear al costo del catálogo).
- `resync_scope_from_catalog(quotation_name, dimensions=None)` acepta banderas por dimensión;
  `_materialize_economics` se refresca por dimensión (retrocompatible: el `validate` sigue preservando todo).
- **Mensaje de confirmación corregido**: diálogo con una casilla por dimensión que describe con exactitud
  qué reemplaza cada opción. Se elimina la afirmación falsa de que «tarifas y costos se conservan».
- Inmutabilidad intacta: el resync sigue solo en Borrador; ninguna ruta automática (guardado, versión,
  submit, workflow, PDF, reporte, scheduler) sobrescribe costos materializados (contrato cubierto por pruebas).
- Habilita (Fase 2, acti_customs) el ajuste de costo por proveedor alternativo sin Custom Fields nuevos.

### Changed — Fuente única de contenido de propuesta y salto de página por sección (ADR-0032) — v0.39.0

Todos los Print Formats obtienen la narrativa de `get_sections_snapshot(doc)` (filas materializadas en
`proposal_sections`) y **nunca** releen el Proposal Template vivo en render: Preview, PDF borrador y PDF
oficial usan la misma fuente, y el documento oficial es realmente inmutable.

- Nuevo `page_break_before` (Check, "Salto de página antes") por sección en `Proposal Quotation Section`,
  materializado desde `Proposal Template Section` y expuesto por `get_sections_snapshot` (default 0 para
  snapshots legacy).
- Cambiar el Proposal Template con contenido existente **pide confirmación**: aceptar regenera el contenido
  desde la plantilla (`regenerate_sections_from_template`, solo Borrador); cancelar revierte el Template y
  conserva el contenido.
- La inicialización automática de secciones ocurre solo cuando el Template es nuevo/cambió y la tabla está
  vacía; un guardado normal **nunca** repuebla → se respeta la eliminación de secciones (incluida la total).

### Fixed — Las pruebas usan UOM del catálogo SAT; la suite deja de depender de `Nos` (v0.39.0)

Las pruebas usan claves SAT válidas y habilitadas (`E48 - Servicio`; `H87 - Pieza`/`HUR - Hora` según la
naturaleza del ítem en el calendario económico) en lugar de `Nos`, que `facturacion_mexico` deshabilita en
cada migrate vía su política SAT. Se retira la rehabilitación de `Nos` en `install.before_tests`. Cobertura
y aserciones preservadas; suite completa 895/895 en el sitio de pruebas.

### Changed — Plazo contractual como decisión comercial; se elimina el Custom Field `proposal_contract_term_override`

El plazo contractual (`proposal_contract_term_months`, Int preexistente) pasa a tratarse como **decisión
comercial**, no como consecuencia matemática de los compromisos de línea. Se **retira** el Custom Field
`proposal_contract_term_override` (Quotation):

- Se **siembra** como **valor inicial** una sola vez (al crear y si está vacío), **después** de materializar
  las condiciones: = **máximo compromiso** por línea, o el **default de Company** si no hay compromisos
  (`_seed_contract_term`, reemplaza a `_detect_term_override` + `_default_contract_term` + `_compute_contract_term`).
- La preventa lo **modifica libremente**; un guardado posterior **nunca** lo sobrescribe.
- Si un compromiso de línea **supera** el plazo contractual → **aviso NO bloqueante**
  (`contract_term_below_commitment`) en la evaluación económica; **no** se auto-ajusta ni se bloquea la
  formalización. El motor factura el compromiso completo (horizonte = max(term, max_commitment, …)).
- Versionado: el plazo se hereda como valor (`no_copy=0`); no se re-siembra ni recalcula → preservado.
  Formalización: congelado por docstatus. Integridad de cálculos intacta.

Sin migración de datos (el valor del plazo se conserva; el flag retirado queda huérfano inerte en dev,
nunca estuvo en producción). Reduce la superficie de Custom Fields nativos. Pruebas:
`test_term_manual_not_overwritten`, `test_term_below_commitment_warns_not_blocks`. Suite 885 OK.

### Removed — Custom Field `proposal_distribute_over_term` a nivel **Item**

Se retira el Custom Field `proposal_distribute_over_term` de **Item** (nativo): la distribución a nivel Item
no era necesaria y no tenía uso real. La distribución se configura ahora por **Proposal Economic Behavior
Rule** / **Proposal Settings** (DocTypes propios, que ya la soportan) o como **excepción por renglón** en
`Quotation Item`. `_resolve_economic` deja de leer el campo del Item (su rama devuelve `distribute=False`;
la resolución por regla/Settings y la excepción por línea se conservan). **Se mantiene** el Custom Field de
`Quotation Item` (snapshot por renglón: congelamiento, versionado y excepción). Sin migración de datos
(0 Items lo usaban). Reduce la superficie de Custom Fields nativos. Required Items y demás atributos
económicos de Item **sin cambios**.

### Changed — Consolidación del estado económico por renglón en un único Custom Field

Los dos Custom Fields de `Quotation Item` `proposal_economic_source` (Select) y `proposal_economic_override`
(Check) se **sustituyen por uno solo**, `proposal_economic_state` (Select: `derived` / `inherited` /
`exception`), bajo la nueva política global de Custom Fields (autorización previa expresa). Motivos: reducir
la superficie de Custom Fields sobre DocTypes nativos (2 → 1) y simplificar el modelo, conservando el
comportamiento funcional:

- **derived**: condiciones resueltas automáticamente (Item → regla Company → default Company). Se elimina
  la **trazabilidad de origen fino** (item/regla/default) por no tener función operativa.
- **inherited**: condiciones heredadas por versionado — la materialización **no las re-deriva** (preserva lo
  negociado aunque cambien Item/reglas/default).
- **exception**: excepción comercial capturada en Borrador — **no se re-deriva** (se respeta la edición
  manual). El único indicador que se conserva en la Rentabilidad es el **badge de excepción** (operativo).

La resolución automática (`_resolve_economic`), la detección de excepción manual, la limpieza al sustituir
el Item, el plazo contractual y la herencia por versionado se preservan íntegros. Los **Required Items**
(`Proposal Required Item`, DocType **propio**) **no** se consolidan: conservan `economic_source` +
`economic_override`. Documentos históricos (estado vacío) se tratan como no-excepción y no se re-derivan si
están formalizados. Pruebas: edición de fila heredada, excepción manual, swap de Item, herencia por versión,
genérico multi-tipo. Suite completa 884 OK.

**Sustitución de los campos anteriores:** `proposal_economic_source` y `proposal_economic_override` dejan de
usarse y se retiran del fixture/allowlist; en sites existentes quedan como Custom Fields **huérfanos inertes**
(ninguna lógica los lee). Su eliminación de la BD y la migración de datos históricos (`source`/`override` →
`state`) es un **patch idempotente**, **responsabilidad del desarrollador** y **no destructivo-automático**
(requiere autorización explícita); no se ejecuta como parte de este cambio.

### Added — El esfuerzo de las tareas operativas entra en la evaluación económica (ADR-0027)

Toda actividad ejecutable que Proposals determina generar en el Project ahora tiene su **contraparte en la
Rentabilidad Estimada**, de forma **genérica** (licencias, hardware, consultoría, bolsas de horas, servicios
recurrentes y propuestas mixtas), **sin** condiciones por producto, fabricante o Item Group.

- La lógica que decide las **actividades operativas** (ocurrencia de Item **vendido sin alcance ejecutable** →
  una «Entregar — <item>», ADR-0025) se **extrajo** a una función pura de solo lectura
  `operative_occurrences(quotation)` (`utils/project.py`), **consumida por igual** por el materializador de
  Project (crea la Task, **mismo output**) y por la evaluación económica (`_scope_effort` añade la fila de
  esfuerzo). **Una sola definición**, sin mecanismo paralelo.
- Las operativas aparecen en el listado de **Mano de obra** con **horas y costo 0** (`rate_source="operativa"`
  = 0 legítimo, no DESCONOCIDO → el QC `effort_without_rate` no las marca). Como son 0 h / 0 costo, **no**
  alteran TCV, costo de labor, calendario ni la reconciliación (cambio de **visibilidad**).
- **Sin doble conteo:** una ocurrencia con alcance ejecutable no genera operativa; las Task contenedoras
  (`is_group=1`) siguen sin esfuerzo.
- Fuera de alcance (posterior): parametrizar horas/perfil de la operativa y su congelamiento (snapshot).

Sin nuevos Scope Items, Items, DocTypes, campos personalizados ni configuraciones. Pruebas de regresión
multi-tipo y de paridad generación↔evaluación en `tests/test_economic_calendar.py`. Suite 883 OK.

### Added — Overhaul del ciclo económico NCE: condiciones por Company, periodicidad y compromiso por línea

Rediseño del modelo de condiciones económicas de la propuesta (ADR-0018 ampliado):

- Las condiciones de cada línea (**comportamiento** one_time/recurring/infrastructure, **periodicidad**,
  **conteo**, **compromiso**) se resuelven por **precedencia**: atributos del **Item** → **regla por Company**
  (Item/Item Group, `Proposal Economic Behavior Rule`) → **default de la Company** (`Proposal Settings`).
  **Sin `one_time` implícito**: una línea sin resolución queda sin comportamiento y el gate de formalización
  la bloquea.
- Se **materializan por línea** en Borrador (congelables por docstatus) y se **heredan** en el versionado
  (sin re-derivar).
- **Plazo contractual** del documento como valor inicial derivado de los compromisos (tratado como decisión
  comercial; ver entrada de plazo contractual).
- **Distribución** de un importe `one_time` total a lo largo del plazo (bolsas/consultoría), con **TCV intacto**
  (proyección de rentabilidad, no calendario de facturación).
- **Validación de coherencia** económica por línea antes de formalizar.
- Configuración por Company en `Proposal Settings` (defaults) + reglas por Item/Item Group.

(Base del ciclo económico sobre el que se apoyan las correcciones de Rentabilidad, el QC y la integración
del esfuerzo operativo. Commit `c4ad0a9`. Los Custom Fields nativos introducidos aquí fueron auditados
después bajo la política global — ver nota de auditoría.)

### Changed — Auditoría de Custom Fields nativos bajo la política global de autorización previa

Revisión **campo por campo** de los Custom Fields sobre DocTypes **nativos** introducidos por esta iniciativa,
bajo la política «CUSTOM FIELDS SOBRE DOCTYPES NATIVOS — AUTORIZACIÓN PREVIA OBLIGATORIA»
(`frappe-infrastructure`). De **7 campos nuevos**:

- **Conservados (4):** `proposal_economic_state` (Quotation Item), `proposal_distribute_over_term`
  (Quotation Item), `proposal_data_section`, `proposal_data_col` (Quotation).
- **Eliminados/consolidados (4):** `proposal_economic_source` + `proposal_economic_override` → consolidados
  en `proposal_economic_state`; `proposal_contract_term_override` → eliminado (plazo = decisión comercial);
  `proposal_distribute_over_term` de **Item** → eliminado (se resuelve por regla/Settings).

**Reducción neta: −3 Custom Fields nativos.** Cada decisión fue autorizada expresamente por el usuario. Los
campos retirados quedan como **huérfanos inertes** en sites de desarrollo (nunca estuvieron en producción);
su limpieza en BD es una operación posterior con autorización, sin patch versionado.

### Fixed — Rentabilidad Estimada: sensibilidad de duración y QC del esfuerzo

Correcciones a la **Rentabilidad Estimada** y a la **sensibilidad de duración** (`economic_calendar.py`),
sin bloques de workflow nuevos ni nuevos Scope Items/Items:

- **Sensibilidad en moneda de la cotización.** Los importes de la sensibilidad de duración
  (`get_duration_sensitivity`) se presentan en la **moneda de la cotización** con el mismo factor que el
  resto del reporte (`present_in_quote_currency`: dividir por el tipo de cambio nativo). Antes se calculaban
  y mostraban en moneda **base** aunque el documento estuviera en otra moneda (p. ej. USD), produciendo
  cifras inconsistentes con el resto de la Rentabilidad. Porcentajes, horas, duraciones y conteos no se
  convierten. Extraído a `_present_sensitivity_in_quote_currency` (helper con regresión directa).
- **Compromiso comercial fijo vs. duración de ejecución.** La sensibilidad ahora **respeta el compromiso
  contractual fijo de cada línea**: un recurrente con compromiso de N cargos conserva **sus N cargos y su
  importe por periodo** en todos los escenarios (no se diluye a más cargos más baratos al extender la
  ejecución, ni se infla al comprimirla). `_scenario_commitment` dejó de reescalar el compromiso por
  `term/base_term`; solo varían con la duración de ejecución el **esfuerzo** (reescalado temporal, horas y
  costo totales intactos) y las líneas distribuidas **sin** compromiso explícito (que siguen el horizonte
  del proyecto). TCV, ingreso total, NRC, CAPEX, costo externo total, horas totales y costo de labor quedan
  **invariantes** cuando solo cambia la distribución temporal. Validado para licenciamiento (recurrente),
  bolsas/consultoría (one_time distribuido) y modelos mixtos.
- **QC informativo — esfuerzo sin tarifa.** Nueva advertencia **no bloqueante** `effort_without_rate`:
  actividades con **horas estimadas pero sin perfil/tarifa determinada** (`rate_source == "sin_datos"`),
  distinguiendo el costo **DESCONOCIDO** de un **0 legítimo** (perfil con tarifa 0). Las actividades siguen
  apareciendo en el listado de Mano de obra; la advertencia explica por qué su costo es 0.
- **Print Format (`Rentabilidad Estimada`).** Encabezado corregido: la tabla de **costos** contratados por
  periodo deja de rotularse «Ingreso contratado total» y pasa a «Costo contratado total». La tabla de
  **Mano de obra** repite su encabezado al paginar (`thead` como grupo de encabezado) y evita el corte de
  filas a media altura.

Cobertura nueva en `tests/test_economic_calendar.py`: `test_sens_fixed_commitment_not_rescaled`,
`test_sens_amounts_in_quote_currency`, `test_sens_quote_currency_noop_when_base`,
`test_effort_without_rate_warning`. Suite completa 879 OK.

### Changed — Costo externo respeta la lista de compra predeterminada del Item (por Company)

`resolve_external_cost` ahora honra `Item Default.default_price_list` (por Company) **con prioridad** sobre
el default global de `Buying Settings`, de forma **genérica** (sin conocimiento de Microsoft). Si el Item
tiene una lista de compra predeterminada válida pero **sin precio aplicable/vigente** en ella, **no** se
cae a otra lista: se marca irresoluble (`ambiguo_price_list`) y el gate de snapshot **bloquea** la
formalización (bloqueo por costo faltante). Si el Item **no** tiene lista predeterminada aplicable, se
conserva la resolución previa (global → única → ambigüedad). Se respeta Company, moneda, UOM y vigencia; el
costo legítimo de valor **cero** sigue siendo válido. Efecto: los productos cuyo adaptador (p. ej. el
sincronizador de catálogo de `acti_customs`) fija `default_price_list` al crearlos resuelven su costo desde
esa lista **por diseño**, sin correcciones manuales ni borrado de Item Prices. Pruebas de regresión en
`tests/test_item_cost_default_pl.py` (prioridad del default; sin default; lista predeterminada sin precio
vigente/vencido → bloqueo; costo $0 válido; multi-Company).

### Changed — Renombre de etiqueta: «Grupo de propuesta» → «Folio de control CRM»

Solo cambia el **texto visible** del campo `proposal_group` (label) y los mensajes/documentación
asociados. El `fieldname` `proposal_group`, el modelo de datos, las relaciones y la lógica de versionado
**no cambian**. El campo sigue autocompletándose desde Frappe CRM (`crm_deal`).

### Added — Asistencia de captura en la pestaña Propuesta

Los tres campos obligatorios (`proposal_template`, **Folio de control CRM** `proposal_group`,
`proposal_cost_center`) se reagrupan al inicio de la pestaña **Propuesta**, en una sección **«Datos de la
propuesta»**. Un **aviso no bloqueante** (solo en Borrador) lista los obligatorios que faltan y ofrece un
botón para saltar a ellos; se actualiza al completarlos y desaparece cuando están todos. Las cotizaciones
creadas desde el CRM con los campos ya poblados **no** muestran aviso ni pasos adicionales. Sin ventanas
emergentes, sin pasos obligatorios nuevos y sin cambios de workflow; los campos permanecen en la pestaña
Propuesta.

### Fixed — Propagación de fechas a la Task padre-Item en el handoff (v0.36.2)

La Task padre (`is_group=1`) de un Item vendido **sin Scope Items** quedaba **sin fecha de inicio** aunque
su Task operativa «Entregar» sí la tenía (defecto observado en staging, PROJ-0091). Causa: las Task
operativas no se incluían en `_rollup_parent_dates` (no están en `contracted`), y el rollup acoplaba
inicio y fin (`if starts and ends`), de modo que un padre sin ninguna hija con fin no recibía siquiera el
inicio.

`_rollup_parent_dates` se reescribe para: (1) recibir **todos** los padres-Item materializados (de scope
**y** de operativa); (2) leer las **hijas persistidas en BD** (`is_group=0`), por lo que incluye las
operativas y es **idempotente** ante corridas previas o fechas editadas manualmente; (3) fijar **inicio y
fin de forma independiente** — el padre hereda el inicio más temprano de sus hijas aunque ninguna tenga
fin; refleja el fin más tardío solo cuando exista (no se inventa). No se toca `Project.expected_start_date`
(ancla). Forward-only; sin patch, sin migración de datos; no modifica proyectos históricos. Cobertura nueva:
`test_project_date_hierarchy` (8 casos de integración que verifican padre **y** hoja en BD). Suite 823 OK.

### Fixed — Handoff Quotation→Project: feedback, navegación y fecha de inicio de Tasks operativas (v0.36.1)

Corrige los detalles detectados en staging al generar el Project desde una propuesta de puro
licenciamiento (0 Scope Items) tras ADR-0026:

- **Aviso de creación (async):** el job post-commit `auto_create_project_on_won` emite
  `publish_realtime("erpnext_proposals_project_created", …, user=…)` **solo** tras crear realmente el
  Project; el form lo escucha (binding único por sesión, filtrado por `cur_frm`, sin acumular handlers) y
  muestra un aviso con el nombre del Project + enlace.
- **Navegación (regresión v0.36.0):** el botón «Ver Proyecto» ya **no** se gatea por `quotation_scope_items > 0`;
  se muestra siempre que exista `proposal_project`, incluso con 0 Scope Items. «Crear Proyecto» aplica con
  Ganada + template + (≥1 QSI ejecutable **o** ≥1 Item vendido).
- **Nombre descriptivo:** `create_project_from_quotation` retorna `project_name`; el aviso, el botón y un
  indicador del form muestran el nombre del Project, no solo el id `PROJ-####`.
- **Fecha de inicio de Tasks operativas:** la Task «Entregar» hereda `Project.expected_start_date` como
  inicio (sin fecha de fin; el PMO la define al planear). Idempotente: nunca sobrescribe una fecha existente.
  La fecha del Project no cambia de origen. PMO v0.23.0 ya reporta la ausencia de fin en Project Control →
  Estado («Falta fecha de fin.»); no se duplica el aviso.

Forward-only; sin cambios de esquema/fixtures. Suite 815 OK.

### Removed — El abastecimiento deja de modelarse en la propuesta (se gestiona en Buying nativo) (v0.36.0)

Se eliminan los **tres mecanismos de compra** superpuestos sobre `Proposal Settings`: el **paquete de
Gestión de Compras** (`default_procurement_package_item`, #55) con su autoload, el **Scope de compra por
obligación** (`default_purchase_scope_item`, #79) con su generación de Task «Comprar — …» por ocurrencia, y
el **bloqueo `sin_compra`** (`assert_program_prerequisites`) de la transición a «Ganada». También se retira
el Custom Field `Item.proposal_skip_procurement` («Omitir tarea de abastecimiento»), ya sin lógica. El
alcance de cada ocurrencia pasa a ser **solo su Scope propio** (N:M): un Item comprable vendido sin Scope se
comporta igual que cualquier Item sin alcance → su **Task operativa «Entregar — <item>»** (ADR-0025), no una
Task de compra. **Desbloquea ganar propuestas de puro licenciamiento** (caso SAL-QTN-2026-00024) sin
configurar nada. La compra se ejecuta con el **flujo nativo de Buying de ERPNext**; el **costo de compra** en
la Rentabilidad Estimada (pricing nativo por `is_purchase_item`, ADR-0017/0024) **no cambia**. Forward-only:
`bench migrate` estándar, sin patch, sin SQL, sin pérdida de datos (columnas/campo retirados quedan huérfanos
e inertes); propuestas/Proyectos históricos intactos. Ver
[ADR-0026](adr/0026-eliminacion-abastecimiento-en-propuesta.md).

### Changed — Generación Project/Tasks por Item; Proposal Phase deja de ser obligatoria

La materialización Quotation Ganada → Project pasa a **una Task padre (`is_group=1`) por Item vendido**,
con los Scope Items como hijas o, si el Item no tiene alcance ejecutable, una **Task operativa inicial**
(`"Entregar — <item>"`). **Proposal Phase deja de ser obligatoria y de generar Tasks padre** (sobrevive
como etiqueta/orden de presentación). Se **retira `default_commitment_scope_item`** (DocType + lógica +
prerrequisito): la Task operativa lo reemplaza; sin patch, sin SQL, sin pérdida de datos (columna huérfana
NULL). Idempotencia por nuevo Custom Field `Task.source_quotation_item_row`. **Addendas**: mismo criterio
(trabajo nuevo → Tasks; económica-only → 0 Tasks). **PDF y Rentabilidad** agrupan por fase cuando todas
las filas tienen fase, por Item cuando falta alguna. **Compras y Control de Cambios sin cambios.** Ver
[ADR-0025](adr/0025-generacion-project-tasks-por-item.md). Desbloquea ganar propuestas de solo
licenciamiento. Se retira la lógica obsoleta de color/Tags de fase en Tasks padre.

### Changed — Activity Type retirado del modelo de costeo

El costo laboral depende **únicamente de la Designation**: `labor = horas × tarifa(Designation)`. Activity
Type deja de ser dimensión de costeo. Cambios: `get_designation_cost(designation)` (sin `activity_type`, sin
match exacto, sin fallback a `Activity Type.costing_rate`); **Proposal Cost Matrix** queda con una tarifa por
Designation (se retiran `activity_type` e `is_general_rate` y el `rebuild` agrega por Designation);
`Scope Item.default_activity_type` eliminado; `Quotation Scope Item.activity_type` se oculta y deja de
poblarse (se conserva por compatibilidad de snapshots históricos); reportes, Print Format comercial, Task y
Workspace dejan de mostrar/usar Activity Type. Forward-only; no se modifican propuestas históricas.

### Changed — Depuración de fuentes de verdad: el loader del pack deja de sembrar maestros funcionales (v0.28.0)

El loader de catálogos (`catalog_data/catalog_loader.py`, **caps v12**) se depura para conservar **solo la
capa editorial/de presentación** y dejar de ser una segunda fuente de verdad. Se **retiran** los seeders de
Proposal Phases (+Tags), Scope Items (+relaciones/dependencias), Proposal Templates (+estructura), Payment
Terms / Payment Terms Templates, Designations, Skills, `economic_behavior_rules` y el registro/flags
funcionales de Item (`item_name`, `item_group`, `stock_uom`, `is_stock_item`, `is_sales_item`,
`is_purchase_item`) — todos se administran ahora **EXCLUSIVAMENTE en Desk**. El loader **ya no crea Items**:
solo actualiza el **contenido editorial** de Items que ya existen (si no existe → `pending`). Conserva
Sections, contenido editorial de Item, Letter Heads, Print Formats + versionamiento (sin repuntar
Templates) y `clear_fields` (solo sections/items/letter_heads). `capabilities()` añade
`no_functional_master_writes` y retira `designations_skills`/`phase_tags`/`payment_terms`/
`economic_behavior_rules`/`scope_pmo_planning`. **No se borra ningún dato de BD.** Los packs privados suben a
`2.0.0` (catálogo editorial) y el instalador exige `MIN_CAPS_VERSION=12`. Ver **ADR-0023**. Tests: loader
re-basado en la capa editorial + regresión de ausencia de seeders (`test_catalog_loader`,
`test_catalog_clear_fields`, `test_item_proposal_fields`); suite completa 787 OK / 1 skip.

### Changed — Versionado de propuesta: herencia por defecto del estado comercial (v0.26.0)

`create_new_proposal_version()` pasa de un diccionario manual (que descartaba silenciosamente avance
comercial) a un **constructor metadata-driven**: la nueva versión hereda por defecto TODO el contenido
comercial de la anterior, respetando `no_copy`, con `EXCLUDE`/`FORCE_INCLUDE`/`TRANSFORM` explícitos y
un test de cobertura que impide pérdidas silenciosas futuras. Ahora se conservan `crm_deal`,
`contact_person`, `valid_till` (literal si vigente; en blanco si venció, sin inventar fecha),
`taxes_and_charges` y filas de impuesto, `tc_name`/`terms`, direcciones, `proposal_contract_term_months`,
`proposal_financing_*`, `proposal_optional_sections` y el Payment Schedule manual (sin `throw`). Se
excluyen solo identidad/workflow/cadena/downstream/snapshots-frozen/derivados. `set_proposal_contact`
no re-decide el contacto durante el versionado. Ver ADR-0021. Sin cambio de esquema ni del contrato
externo de la API. Tests: `test_versioning_inherit_fields` (13 casos, todos los orígenes + flagship).

### Fixed — Reparación canónica de snapshots económicos LEGACY (v0.25.2)

Nuevo helper administrativo `utils/legacy_repair.repair_legacy_economic_snapshot(quotation_name, dry_run=True)`
para desbloquear Quotations históricas formalizadas ANTES del modelo económico (ADR-0017/ADR-0018) que hoy
fallan el guard `assert_economic_snapshot_complete` al avanzar el workflow (Enviada al Cliente → Ganada) o
al crear Project. Escribe el snapshot con la semántica **equivalente al pasado** (costo externo
`legacy_pre_economic_model` con rate 0 y locked + `economic_behavior=one_time` sin recurrencia); **no**
reconstruye desde datos vivos (Item Price / last_purchase / Proposal Settings actuales). **Fail-closed:**
exige `docstatus=1` + `proposal_template`, **no sobrescribe** snapshots existentes, **aborta** ante estados
parciales/ambiguos o Scope Items costables sin `rate_locked` (no inventa costo laboral), **re-valida con el
guard canónico antes de persistir**, persiste atómicamente (ORM, submitted-safe) y deja un **Comment** de
trazabilidad. `dry_run=True` por defecto; **idempotente**; **solo por `quotation_name`** (sin backfill
masivo). No modifica el flujo normal ni desactiva el guard. Tests: 7 casos. Tras la reparación, la
transición Enviada→Ganada y `project_economics` (Project) pasan el guard compartido.

## v0.25.1

### Fixed — Resolver del Print Format comercial tolerante a overrides *stale* en Borrador (v0.25.1)

`dynamic_commercial_print_format` ahora usa `Quotation.proposal_print_format` **solo si es elegible**
(existe · `doc_type='Quotation'` · `disabled=0`). Si el override quedó inelegible —p. ej. un formato
*superseded* por una nueva versión que lo dejó `disabled`— se ignora y se continúa con
`Proposal Template.print_format` y luego el DEFAULT elegible; si ninguno es elegible, error claro (no el
`DoesNotExistError`/404 opaco de `get_print`). `sync_proposal_print_format_from_template` además repuebla
el campo guardado cuando quedó inelegible, sin pisar una selección **manual válida**. Elegibilidad
centralizada en un único helper `is_eligible_print_format` (mismo criterio que la query del campo Link y la
validación de servidor). Propuestas **congeladas intactas**: `proposal_effective_print_format` conserva
prioridad absoluta (ADR-0011); el freeze congela el PF elegible resuelto, nunca uno deshabilitado. *Vista
previa comercial* y *Descargar PDF Borrador* resuelven el **mismo** PF efectivo. Solo código de app; sin
cambios de pack, Print Format HTML, Sections, Template, fiscal ni Gotenberg.

## v0.25.0

### Added — Loader: `is_purchase_item` y `economic_behavior_rules` declarativos (v0.25.0)

Amplía la capacidad del catálogo/loader (`catalog_data/catalog_loader.py`) para reproducir la configuración
canónica de productos como servicios recurrentes no-comprables (p. ej. `Legal Officer as a Service`). Sin
rediseño de arquitectura; consume el modelo de comportamiento económico ya existente (ADR-0018).

- **`_seed_items` administra `is_purchase_item`:** cuando el catálogo lo declara, fija el valor (clave
  ausente = no tocar, default de ERPNext). Idempotente y respeta `dry_run`/`update_content`. Permite declarar
  un servicio propio como no-comprable (`is_purchase_item=0`), evitando además el autoload del paquete de Compras.
- **Nuevo `_seed_economic_behavior_rules`:** siembra declarativa e idempotente de las reglas
  `economic_behavior_rules` del child de `Proposal Settings`, **por Company**. Identidad `(company, source_type,
  source)`. No duplica, no borra reglas no declaradas, no toca otros campos de Proposal Settings; `update_content`
  actualiza `economic_behavior`/`interval`/`interval_count` si difieren; `dry_run` reporta create/update/unchanged.
  Registrada en `capabilities()`; se ejecuta tras `_seed_items` (la regla referencia el Item por Dynamic Link).
- Sin cambios de schema/fixtures. No toca Print Format, Proposal Template, Sections ni `facturacion_mexico`.

## v0.24.0

### Change Control v2 — gate de venta neta, apply-split, versionado de Required Items y huella de delta

Bloques B1–B3 + huella canónica del delta de addenda (ADR-0019 §7.1/§7.2/§7.4). Preparan el guard de
re-aprobación de `pmo` **sin** tocar `pmo`. Objetivo: **v0.24.0**.

- **B1 — Gate de venta neta (`utils/workflow_validations.py`):** en la transición Borrador→En Revisión el
  gate `net_total>0` aplica **solo** a propuestas root (grupo normal). Una addenda canónica `ROOT-ADD-NN`
  puede formalizarse con `net_total==0` (cambio de costo/plan/absorción o puramente contractual). Reutiliza
  `is_addendum_group()`; `proposal_template`/`proposal_cost_center` siguen obligatorios para ambas.
- **B2 — Apply-split (`utils/project.py`, `apply_addendum_to_project`):** **Fase 1 SIEMPRE** asocia
  `proposal_project` y sincroniza la economía autorizada; **Fase 2 SOLO si hay scope ejecutable**
  (`include_in_proposal OR is_internal_cost_task`) valida y materializa Tasks. Una addenda económica-only /
  solo Required / delta $0 / contractual se aplica con 0 Tasks. Sin commit interno (atómico por rollback
  externo). No cambia su firma pública.
- **B3 — Versionado de Required Items (`utils/proposal_versioning.py`):** `create_new_proposal_version`
  ahora copia `required_items` con `_copy_required_item` — **solo** `item`/`qty`/`uom`/`auto_generated`, nunca
  los snapshots congelados (los repuebla el freeze al re-formalizar). Corrige que se perdieran al versionar.
- **Huella canónica del delta (`utils/addendum.py`):** `get_addendum_delta_fingerprint(quotation) -> str`
  (read-only, server-side, **no** whitelisted). SHA-256 de un payload canónico (revenue/labor/external) del
  delta **semántico congelado**, incluidos los campos de materialización (`item_code`, `phase`,
  `include_in_proposal`, `is_internal_cost_task`) y la porción económica congelada de líneas vendidas (vía
  ADR-0020). Fail-closed: addenda canónica + `docstatus>=1` + `assert_economic_snapshot_complete`; dependencias
  con serialización inválida **lanzan** (no se degradan a `[]`) y se canonicalizan como conjunto. Preserva
  multiplicidad; ignora identificadores técnicos (una nueva versión con el mismo delta produce la misma huella).
- Sin cambios de schema/fixtures/DocType. No requiere `bench migrate`. `pmo` no se toca en este bloque.

## v0.23.0

### Added — Contrato económico canónico Project ↔ Quotations (ADR-0020)
- **`utils/project_economics.py`**: `get_project_authorized_economics(project)` responde el **autorizado
  vigente** del Project = **Original (root) + Σ(addendas aplicadas)** por magnitud independiente (revenue,
  cost, margin, labor, external); `authorized_margin_pct` **derivado** (nunca sumado). `financing_excluded`.
  Fuente única = motor de Evaluación Económica (`totals`, sin financiamiento); no reimplementa fórmulas.
- **`sync_project_authorized_cost(project)`** espeja `Project.estimated_costing = authorized_cost`
  (`set_value(update_modified=False)`, sin `save()`/`update_costing`): idempotente, desde cero, sin flag; una
  edición manual se corrige al siguiente sync. Integrado en `create_project_from_quotation` (post-materialize,
  pre-commit) y `apply_addendum_to_project` (post-asociación, sin commit interno → rollback atómico externo).
- **Raíz canónica** resuelta por `proposal_project` (Ganada+submitted+no superseded+grupo normal, **exactamente
  una**; 0 o >1 → fail-closed); addendas aplicadas por `proposal_project==project`. No usa `pmo` ni
  `PMO Change Request.impact_amount`.
- **Cambio de #59 (contrato):** `apply_addendum_to_project` ahora acepta **solo addendas `ROOT-ADD-NN`**; una
  Quotation de grupo normal ya no puede aplicarse a un Project existente (`1 Project = 1 raíz + N addendas`).
  `pmo` no se ve afectado. Tests heredados migrados al flujo canónico.
- **Invariante de congelamiento validado (defensa en profundidad):** validación canónica única
  `assert_economic_snapshot_complete` reutilizada por `before_submit`, transiciones de workflow y el contrato
  económico — una propuesta formal nunca opera con datos vivos ni con snapshot incompleto (fail-closed).
- **Fix (motor):** `rate_locked=1` con `costing_rate=0` es congelamiento **válido** (0 legítimo) y ya no
  reconsulta la Cost Matrix; alineado en `economic_calendar._labor_rate_source` **y** `profitability_estimate`.
- **Moneda v1:** solo moneda base con `conversion_rate≈1`; moneda incompatible bloquea la sync (sin FX).
  Sin migración/backfill/patches. Sin tocar `pmo`. Versión: **0.23.0**.

## v0.22.1

### Fixed — Warning de costeo alineado con `get_designation_cost` (Activity Type opcional)
- `_warn_non_blocking` (transición a «En Revisión») ya no marca «costo laboral incompleto» por la sola
  ausencia de `Activity Type` cuando la Designation tiene una **tarifa general válida** en Proposal Cost
  Matrix. El warning ahora consulta el **mismo motor de costeo** (`get_designation_cost`: tarifa específica
  Designation+Activity Type → tarifa **general** por Designation `is_general_rate=1` → Activity Type) y solo
  advierte cuando **ninguna** fuente resuelve una tarifa (`sin_datos`). Evalúa las filas costables reales
  (vendibles **o** internas de costo). **No** modifica el motor de costeo ni `get_designation_cost`.
  Versión: **0.22.1**.

## v0.22.0

### Added — Contrato canónico de addendas `<ROOT>-ADD-<NN>` (ADR-0019 §5–§6)
- **Identidad de addenda por `proposal_group`:** una addenda es una Quotation cuyo grupo casa el patrón
  reservado `ROOT-ADD-NN`. La propuesta original conserva su grupo (ROOT); cada addenda usa un grupo **nuevo**
  y sus revisiones lo conservan (cadena de versionado independiente). Sin campos `addendum_of` nuevos; para el
  resto de la app `proposal_group` sigue **opaco**. Toda la semántica en un módulo único `utils/addendum.py`.
- **Creación atómica** `create_addendum_quotation(root_quotation) -> str`: resuelve el ROOT canónico, adquiere
  un lock `SELECT ... FOR UPDATE` **por el ROOT** (serializa creaciones concurrentes del mismo root aunque los
  callers pasen versiones/addendas distintas), calcula la secuencia y crea la Quotation-addenda en la **misma
  transacción** (`proposal_group = ROOT-ADD-NN`, `proposal_version = 1`), **sin commit manual**. La addenda nace
  como **delta**: hereda solo contexto comercial seguro (Company, Customer, moneda, lista de precios, centro de
  costo); **no** copia items, Scope Items, `proposal_project`, snapshot ni template originales.
- **Namespace `-ADD-NN` reservado (fail-closed):** una Quotation normal no puede introducir manualmente un grupo
  que case el patrón; solo lo permiten la creación de addenda y el versionado legítimo (flags transitorios).
- **Addenda al Ganar:** mismo workflow y transición `→ Ganada`; la addenda ejecuta las acciones comunes (correo)
  pero **NUNCA crea Project** (exclusión **estructural** del auto-Project en 3 capas: gate de encolado, job, y
  `create_project_from_quotation` fail-closed). `auto_create_project_on_won` aplica solo a propuestas normales.
- **`apply_addendum_to_project` reforzado para addendas:** deriva el ROOT, **resuelve el Project raíz** desde la
  propuesta Ganada vigente del ROOT (nunca por `Project.project_name`) y **exige** que el `project` recibido
  coincida exactamente; materializa solo el alcance de esa addenda, idempotente, sin crear Project ni commitear.
- **Contrato consumible por `pmo`** documentado (firmas, retorno, excepciones, condición transaccional, versión
  mínima) en ADR-0019 §6. Sin cambios en `pmo`, sin nuevos DocTypes/campos, sin esquema. Versión: **0.22.0**.

## v0.21.0

### Added — Automatización al ganar la propuesta: crear Project + notificar por correo (issue #39, Fase 1)
- **Crear Project:** al transicionar una Quotation a **`Ganada`**, si su Company lo habilita, se **crea
  automáticamente el Proyecto** reutilizando el flujo existente `create_project_from_quotation` (idempotente:
  reusa el Project si ya existe, no duplica Tasks). El disparo se detecta en la transición de workflow y la
  creación se **encola después del commit** (`enqueue_after_commit=True`) — nunca dentro de `validate`; el job
  corre como el usuario que marca Ganada (sin elevar privilegios) y es **fail-soft** (si un preflight bloquea,
  la Quotation sigue `Ganada` sin Project parcial y el fallo queda visible en los mecanismos estándar de
  Frappe; el botón manual sigue como respaldo).
- **Notificar por correo:** al transicionar a **`Ganada`**, si su Company lo habilita, se **envía un correo**
  al destino configurado, en un job **post-commit** independiente del Project (un fallo de uno no impide el
  otro). Usa la **API nativa `Email Template`** (`get_formatted_email`) cuando hay plantilla configurada
  (subject/cuerpo renderizados con la Quotation como contexto, sin reproducir esa lógica) y un **fallback**
  simple del app cuando no la hay. Envío por `frappe.sendmail` + Email Queue nativo, enlazado a la Quotation
  (`reference_doctype`/`reference_name`). Idempotencia nativa: gating por transición + `enqueue(job_id=...,
  deduplicate=True)`, sin DocType/log/retry propios. Sin CC/BCC/adjuntos.
- **Configuración por Company** en `Proposal Settings`, sección **«Automatización al ganar la propuesta»**
  (acciones **independientes**, sin switch maestro): `auto_create_project_on_won` (Check), y para el correo
  `send_won_notification_email` (Check), `won_notification_email` (destino, **obligatorio** cuando el envío
  está ON) y `won_notification_email_template` (Link → `Email Template`, opcional). **Todos default OFF/vacío.**
  Requiere `bench migrate`. Sin fixtures ni JS. Versión: **0.21.0**.

## v0.20.0

### Added — Aplicar una Quotation/Addendum ganada a un Project existente (issue #59)
- Nueva operación soportada, propiedad de `erpnext_proposals`, para **incorporar el alcance de una Quotation
  Ganada a un Project que ya existe** sin crear un Project nuevo: materializa sus Scope Items como Tasks
  (reutilizando la Task de fase y deduplicando por ocurrencia). Habilita que el *Integrated Change Control* de
  `pmo` gobierne cambios de alcance **sin** duplicar la lógica comercial y **sin** que `pmo` escriba
  `proposal_project`. "Addendum" es simplemente una Quotation usada como cambio comercial (otra versión o de otro
  grupo); **no** es un DocType nuevo.
- **Autorización separada:** la Quotation `Ganada` aporta la autoridad **comercial** (se reutilizan los guards de
  versión/single-live existentes); el permiso `write` sobre el Project destino aporta la autoridad
  **operacional**. **No** exige Proposals Manager (con `pmo` instalado, el `write` queda owner-only por P4, sin
  que `erpnext_proposals` dependa de `pmo`).
- **Idempotente:** reaplicar la misma Quotation al mismo Project no duplica Tasks y conserva las originales; el
  camino de addendum **nunca** crea un segundo Project.
- **Atómico** con la operación externa: no hace `commit` propio en ese camino (un fallo revierte alcance y
  asociación juntos). `create_project_from_quotation` conserva su comportamiento actual (crear/reutilizar Project
  + commit).
- **Project Type:** aplicar un Addendum **no** cambia ni valida `Project.project_type`; el Project conserva el
  tipo con el que fue creado (asimetría deliberada respecto a la creación — ver ADR-0019).
- Llegar a `Ganada` **no** dispara la aplicación automáticamente (eso es #39, fuera de alcance).
- Sin cambios de esquema, sin fixtures ni JS: **no** requiere `bench migrate` ni `bench build`. Ver
  [ADR-0019](adr/0019-aplicar-addendum-a-project-existente.md). Versión: **0.20.0**.

## v0.19.0

### Changed — Gestión de Compras como paquete (issue #55, commit 3)
- Se **retira** `Proposal Settings.default_procurement_scope_item` y se sustituye por
  **`default_procurement_package_item`** (Link → Item): un paquete de Gestión de Compras que se agrega **una
  sola vez** a `required_items` cuando la propuesta contiene ≥1 Item comprable aplicable (vendido o requerido,
  `is_purchase_item=1`, sin `proposal_skip_procurement`), en lugar de inyectar un Scope Item de compra por
  **cada** línea comprable. Disparo por diff (comprable nuevo), **sin auto-remove**, respetando la soberanía
  del usuario. Se elimina la rama de abastecimiento por-ocurrencia de `_applicable_scope_items`. Enmienda a
  ADR-0017. Tests de procurement reescritos en `test_required_items_autoload.py`.
- **Migración (obligatoria por sitio):** el valor de `default_procurement_scope_item` deja de soportarse y
  **no** se automigra; cada Company que lo usaba debe configurar `default_procurement_package_item`. Requiere
  `bench migrate`. Versión: **0.19.0**.

### Added — Inferencia de Project Type desde paquetes (issue #55, commit 2)
- Nuevo Custom Field opcional **`Item.proposal_project_type`** (Link → Project Type) — metadata del paquete de
  alcance. Al crear el Proyecto desde la propuesta, `create_project_from_quotation` infiere
  `Project.project_type` a partir de los **paquetes presentes en `required_items`** (nunca desde
  `Quotation.items`): 0 tipos → sin tipo; 1 tipo distinto → se asigna; **≥2 tipos distintos → se bloquea** la
  creación (fail-closed, identificando paquetes/tipos en conflicto, sin dejar Project a medias). Lector
  defensivo (`has_field`) para sitios aún sin `migrate`. Allowlist de `hooks.py` actualizado; tests en
  `test_scope_packages.py`. Requiere `bench migrate` para aplicar el campo.

### Added — Paquetes de alcance sobre Required Items (issue #55, núcleo)
- Un **paquete de alcance** es un `Item` organizativo (`is_sales_item=0`, normalmente `is_purchase_item=0`) que
  agrupa Scope Items por la relación N:M y se incorpora a la propuesta como **Required Item**: materializa su
  alcance en `quotation_scope_items` (`source_type="required"`) por el flujo normal, sin DocType ni motor
  nuevo. La automatización "Item/Item Group vendido → paquete(s)" es el `required_item_rules` ya existente.
- **Picker por inferencia (solo UX):** `scope_item_links.scope_package_query` (Items no vendibles, no
  comprables, con ≥1 Scope Item habilitado) + `get_scope_package_scope_items` (preview). El grid
  `required_items` conserva su doble propósito (hardware, licencias, partners): **no** se filtra.
- **UX:** acción **«Agregar paquete de alcance»** en la pestaña Propuesta (solo Borrador) — diálogo que agrega
  paquetes a `required_items` con dedup contra los presentes y preview de sus Scope Items; la materialización
  la hace `_generate_scope_items` al guardar. Sin nuevos DocTypes, sin Custom Fields, sin cambios de esquema.
- Solapamiento entre paquetes = **dos ocurrencias** por `(source_row, scope_item)` (sin dedup global). Enmienda
  a ADR-0017. Tests: `test_scope_packages.py` (9). *(Commits siguientes del mismo PR: inferencia de Project
  Type; sustitución del procurement simple por paquete Gestión de Compras + bump 0.19.0.)*

## v0.18.0

### Added — Sensibilidad de duración del proyecto + resumen financiero (Evaluación Económica, Fase 2C parcial)
- Nuevo método whitelisted `economic_calendar.get_duration_sensitivity(quotation_name, down_months, up_months)`:
  evalúa la **misma propuesta** a plazos alternativos `base - X` / `base` / `base + Y` **en memoria**, sin
  mutar ni persistir la Quotation ni los Scope Items y sin crear una segunda Quotation. El plazo base es
  `proposal_contract_term_months`. La ventana (`down_months`/`up_months`) la captura el usuario — **no hay
  valores por defecto** en la lógica. Ver ADR-0018 §16.
- **Semántica (se sensibiliza el MISMO proyecto, no las ventas).** `D` cambia **cuándo** se ejecuta el mismo
  alcance, no cuánto se vende. Constantes entre escenarios: **TCV, ingreso total, NRC, ingreso y adquisición
  CAPEX, costo externo total, horas totales, tarifa, costo total de labor** y el **margen operativo**. Para
  recurrentes, el **total contractual se ancla al plazo base y se redistribuye** (`rec_scale =
  ocurrencias(base)/ocurrencias(D)`): MRC $10 000/mes × 36 = $360 000 → a 24 meses, $15 000/mes × 24 =
  **$360 000** (mismo total). Solo cambian la **distribución temporal**, el **pico h/mes** y —si hay
  financiamiento— el **costo financiero** (único costo dependiente del tiempo, único driver del margen final).
  *(Corrige la primera implementación, que usaba `term=D` en las ocurrencias e inflaba ingreso/TCV/margen al
  alargar — «vender más meses de MRC», que es otro análisis.)*
- **Esfuerzo.** `scope_scale = D / base_D` redistribuye el calendario del Scope conservando horas, tarifa y
  costo total (guardas: milestones solo se reposicionan, piso de **1 día**, redondeo determinista `_round_days`).
- **Financiamiento CAPEX.** Por ADR-0018 §15 no hay plazo financiero independiente: se ancla al plazo
  contractual (la duración sensibilizada) → re-amortizar sobre `D` es correcto; el interés crece con `D`.
- **Refactor sin regresión.** `get_economic_evaluation` = wrapper + núcleo `_evaluate_doc(doc, *, term,
  scope_scale, base_term)` (`term = base_term` en base → idéntico). `_scope_effort` añade `hours_by_month`; el
  modelo expone `hours_by_month`/`peak_hours_per_month` (aditivos). `_effective_financing` recibe el plazo por
  parámetro.
- **Integración en el reporte (entregable), no un botón.** El Print Format `Rentabilidad Estimada` gana **dos
  secciones finales** (sin quitar ni reorganizar lo existente): «Resumen financiero de la propuesta» (tabla
  compacta NRC/MRC/CAPEX/Total + KPIs ejecutivos; CAPEX distingue ingreso / adquisición / costo financiero) y
  «Análisis de sensibilidad de duración» (tres corridas, fila BASE marcada). Se genera **automáticamente** al
  ver el reporte; `get_duration_sensitivity` se registra como método jinja (`hooks.py`). El **botón
  «Sensibilidad de duración» se retiró** de `quotation.js` junto con su Dialog (código muerto), sin tocar otros
  botones.
- **Columna «MRC equiv./mes».** Métrica de presentación = MRC contractual total / D (p. ej. $96 000 → 12 000 /
  8 000 / 6 000 a 8/12/16 meses). No es un precio nuevo ni multiplica MRC por meses.
- **Nomenclatura financiera.** En la tabla de sensibilidad `Costo total` → **`Costo operativo`** (el valor no
  cambia; el costo total con financiamiento se muestra en el reporte principal). En NRC/MRC/CAPEX,
  `Margen`/`Margen %` → **`Margen operativo`/`Margen operativo %`** (son pre-financiamiento). KPI
  `TCV / Valor total del proyecto` → **`… del contrato`**.
- **Defaults configurables (Proposal Settings).** Dos campos nuevos en `Proposal Settings`
  (`duration_sensitivity_down_percent` / `duration_sensitivity_up_percent`, default **33.33 % / 33.33 %** del
  plazo base). El reporte deriva la ventana automáticamente (`base ± %`, redondeo determinista, plazo corto
  siempre `> 0`); el lector es defensivo (`has_field`) y usa el default si el sitio aún no aplicó los campos
  (`bench migrate`). **Sin overrides por Quotation, sin config por Company nueva** (Proposal Settings ya es por
  compañía). Contingencia sigue fuera.
- Tests: 20 casos en `test_economic_calendar.py` (invariancia de TCV/ingreso/MRC contractual/costo externo,
  horas/costo de labor, margen operativo constante; compresión/expansión del pico; solo-financiamiento-varía;
  MRC equiv./mes; ventana por defecto 33.33 % y helper; lectura de Proposal Settings con fallback; botón
  retirado; milestones, piso de duración, redondeo determinista, escenarios `D<=0`, tarifas heterogéneas,
  no-regresión).

### Added — `clear_fields`: vaciado explícito de campos en `catalog_loader` (v0.18.0)
- Un objeto del catálogo puede declarar **`"clear_fields": ["<campo>", ...]`** para que esos campos de un
  registro **existente** queden vacíos al cargar. **Opt-in:** la **ausencia** de un campo en el JSON
  **nunca** vacía nada (seguro para upgrades y catálogos parciales); solo se vacía lo declarado.
- **Genérico** para los tipos soportados (Proposal Templates, Sections, Scope Items, Items, Proposal
  Phases, Letter Heads), **idempotente** (si el campo ya está vacío no hay cambio), respeta
  **`update_content`** (sin él, un vaciado pendiente se reporta como **conflicto**) y **`dry_run`** (no
  escribe pero reporta el documento como `updated` si hay algo que limpiar).
- **Validación:** el campo debe existir, no ser obligatorio y no ser de sistema/estructura (`name`,
  `owner`, `lft`, `parent`, `is_group`, …) ni tabla hija; en otro caso se reporta como conflicto y no se
  toca nada.
- Resuelve el hueco: `update_content` no podía **anular** un campo que **desaparece** del catálogo (caso
  `Proposal Template.sow_print_format`). Nuevo `_seed_clear_fields`; `LOADER_CAPS_VERSION` → 11
  (capacidad `clear_fields`). Tests: `test_catalog_clear_fields.py` (7).

## v0.17.0

### Added — Color de Proposal Phase + rango de fase/Project autocalculado (Tema 3)
- **`Proposal Phase.color`** (Color, Color Picker nativo): al generar el Project se **congela** en el campo
  **nativo** `Task.color` de la Task padre de fase (`is_group`) — snapshot operativo: cambiar el catálogo
  después **no** altera Projects ya creados; sin sincronización retroactiva ni backfill. Las Tasks hijas **no**
  heredan el color. Sin color → sin cambio visual. No se crean Custom Fields en Task.
- **La duración de fase NO se captura** (se descartó `planned_duration_days`): el rango de cada fase se
  **autocalcula** como el **envelope real de sus Tasks hijas** — `inicio = min(inicio de hijas fechadas)`,
  `fin = max(fin de hijas fechadas)`. Una fase sin hijas fechadas queda **sin fechas** (no se inventan). No se
  usa `Task.duration` como segunda fuente de verdad ni se introduce un segundo scheduler; la auto-expansión al
  editar Tasks después es responsabilidad del app `pmo`, no de proposals.
- **`Project.expected_end_date`** ahora se fija = **fin más tardío del plan** (envelope de las Tasks generadas),
  para que el rango del Project contenga todas las fases; `expected_start_date` se mantiene como el ancla del
  Project (fecha de la Cotización, base de los offsets). Las fechas de las hijas (offset/dependencias) y la
  idempotencia de `create_project_from_quotation` no cambian. Tests: `test_phase_color_range.py` (12).

### Fixed — El nombre del Project incluye el Proposal Group al final (Tema 2)
- `create_project_from_quotation` construye el `project_name` con el **Grupo de propuesta al final**
  (`_build_project_name`): base = `proposal_title` (o `<cliente> — <grupo>` si no hay título) **+ separador +
  Grupo**. Si la base **ya termina** con el grupo como sufijo inequívoco (precedido de espacio/guion) **no se
  duplica** (sin recortar palabras legítimas). **Sin** Proposal Group se conserva la base tal cual (sin guiones
  vacíos, `None` ni espacios sobrantes). Respeta el límite del campo (`Project.project_name` es Data 140): si
  excede, se trunca **solo la base** de forma determinista y se conserva el Grupo completo al final. La
  **idempotencia no cambia** (se basa en `quotation.proposal_project`, no en el nombre). Tests:
  `test_project_name.py` (unitarios de todos los casos + integración nombre+idempotencia).

### Fixed — Identidad de Scope Items por fila origen (Tema 1)
- **Un Item repetido en varias filas de la Quotation ya no colapsa su alcance.** La identidad de cada
  `Quotation Scope Item` pasa de `(item_code, scope_item)` a **`(source_row, scope_item)`**: se materializa
  **por FILA ORIGEN** (cada `Quotation Item`/`Proposal Required Item`), no por `item_code`. Dos filas del
  mismo Item → dos materializaciones independientes (`S1@A1`, `S1@A2`); un Item **compartido** entre dos
  Items distintos → una materialización por Item; **`qty` NO multiplica** (una fila comercial → una
  materialización de cada Scope Item). Se añaden a `Quotation Scope Item` los campos read-only `source_type`
  (`sold`/`required`) y `source_row` (name de la child row origen). Frappe asigna el `name` de las child rows
  **antes** de `validate`, así que es un identificador estable en la generación.
- **Generación / add-missing / resync respetan la identidad por fila origen.** Un guardado normal no
  repuebla ocurrencias ya materializadas; *Agregar Scope Items desde Items* repone solo la ocurrencia
  faltante; el resync elimina el snapshot cuando su **fila origen ya no existe** (además de las reglas de
  catálogo). Sin backfill: los snapshots **legacy** sin `source_row` conservan la semántica anterior por
  `item_code`.
- **Dependencias por ocurrencia (Tasks del Project).** `create_project_from_quotation` resuelve
  `dependency_scope_item_codes` **dentro de la misma fila origen** (elimina el *last-wins* por `scope_code`):
  con un Item repetido, `S1@A1→S2@A1` y `S1@A2→S2@A2`, nunca cruzado. Predecesor único → se usa; predecesor
  con varias materializaciones y ninguna en la ocurrencia (cross-ocurrencia ambigua) → no se inventa regla
  cross-item, se omite y se reporta (`dependencies_ambiguous`). Task sigue siendo **1 por Quotation Scope
  Item** (idempotencia por la fila snapshot). Prerequisito para repetir un Item: `Selling Settings ·
  Allow Item to Be Added Multiple Times`. Tests: `test_scope_item_row_identity.py` (10 casos A–E + generator/
  add-missing/delete/resync + 1 QSI→1 Task + dependencias por ocurrencia).

### Changed — Reporte de Evaluación Económica: rediseño narrativo + retiro de la pestaña (v0.17.0, ADR-0018)
- **Rediseño del Print Format `Rentabilidad Estimada` desde cero** (mismo flujo: «Vista previa/Descargar
  rentabilidad» + adjunto oficial; **sin** nuevo PF ni flujo). Estructura orientada a **lectura humana** con
  **paginación por contenido** (ya no una página forzada por sección): banda de título → **Resumen** (frase
  narrativa «vendemos → cuesta → financiamos → margen» + tira compacta de KPIs) → **Composición económica**
  (NRC, MRC, CAPEX en secuencia; cada categoría siempre presente, vacía = `Sin componentes …` en línea) →
  **Esfuerzo y PMO** (agrupado por perfil con subtotales) → **Financiamiento CAPEX** (bloque compacto) →
  **Evolución económica** (calendario Mes 0…N, columnas esenciales) → **Anexo** (amortización + composición por
  periodo + controles de reconciliación). Nomenclatura de cliente NRC/MRC/CAPEX.
- **Se retira la pestaña «Evaluación Económica»** de la Quotation (custom fields `proposal_economic_tab` +
  `proposal_economic_evaluation_html` eliminados del fixture, del allowlist de `hooks.py` y de los sites dev;
  eran solo-UI, sin datos). Se elimina el render HTML del cliente (`build_economic_html` y ayudantes). En
  `quotation.js` **solo permanece** la UX de financiamiento (disclosure de la sección según haya CAPEX +
  precarga del monto financiado). El reporte de lectura/aprobación es el PDF; no hay dos superficies para lo
  mismo. `get_economic_evaluation` sigue siendo la **fuente única** (PF y Script Report lo consumen; sin
  cálculos duplicados). El Script Report `Evaluacion Economica` se conserva.
- **Composición como análisis de integración (APU) por componente vendido:** cada Item vendido muestra
  precio → **insumos** (costo externo, con `unit × qty` reconstruible en CAPEX) → **esfuerzo** (cada actividad
  con perfil · horas · tarifa · importe · temporalidad real; en MRC el esfuerzo puntual NO se vuelve
  recurrente) → **costo integrado** → **margen**. Los **Required Items** dejan de presentarse como productos
  con ingreso 0 y margen negativo: se muestran como **costos requeridos**; si los datos NO los ligan de forma
  inequívoca a un componente vendido (los `Proposal Required Item` no guardan el Item que los originó), van a
  un bloque **«Costos requeridos / indirectos no asignados»**. **Sin prorrateo ni atribución artificial.** El
  financiamiento sigue separado del costo operativo integrado.
- **Motor:** campos **descriptivos** por línea (`unit_price`, `impact_label`, `financeable`, `integrated_cost`,
  `margin_pct`, `effort` = detalle de esfuerzo atribuible por `item_code`, `effort_by_profile` = resumen por
  perfil) + `effort_totals` y un bloque `apu` (puente: `sold_margin`, `unassigned_external/labor/cost`) — **sin**
  tocar totales ni el cálculo financiero. El esfuerzo se re-agrupa por el vínculo **demostrable** Scope Item →
  `item_code`; Σ del detalle por línea = esfuerzo de la línea = total. Invariante nuevo:
  `sold_margin − unassigned_cost = margen operativo`.
- **Lectura del reporte (pase de presentación):** se elimina el párrafo narrativo del resumen (ahora
  **data-driven**, solo KPIs + warnings del motor); cada APU con esfuerzo añade un **resumen por perfil**
  (perfil · horas · costo); el título de la sección consolidada pasa a **«Costo de esfuerzo»** (PMO deja de ser
  categoría de primer nivel); el anexo sustituye la composición por periodo **en prosa** por una **tabla
  Detalle por periodo** (Tipo · Componente/actividad · Perfil/fuente · Importe, agrupada por mes); se añade el
  **puente de márgenes** «Resultado integrado» (margen directo de vendidos − no asignados = operativo −
  financiero = final) que explica por qué Σ márgenes de componentes ≠ margen operativo; y reglas CSS de
  paginación (`page-break-inside/after`) para no separar títulos de sus tablas.
- **Cierre de presentación:** el anexo sustituye la tabla «Detalle por periodo» (repetía las mismas líneas
  cada mes) por una **matriz de trazabilidad temporal** compacta —una fila por patrón/componente: `Tipo ·
  Componente · Desde · Hasta · Frecuencia/distribución · Importe`— que colapsa lo recurrente en un rango
  (`M0–M11`, `/ mes`), marca el esfuerzo `Único`/`Distribuido` con su rango real y resume el financiamiento
  (comisión puntual + intereses `M1–M12 · según amortización`; el detalle mes a mes sigue en la amortización).
  Motor: proyección descriptiva `temporal` (`_temporal_rows`), sin recalcular nada. Se retiran textos técnicos
  del reporte (explicaciones de modelo/arquitectura); las tablas explican el resultado. Documento de la
  propuesta canónica: **8 páginas**, PDF Gotenberg limpio (sin URLs locales ni cromo del navegador).
- **Render robusto:** KPIs en **tablas** (no flexbox) y se oculta la barra de acciones del print-view
  (`.action-banner`, con su enlace local) → PDF limpio en wkhtmltopdf y Gotenberg. Validado con una **Quotation canónica** (NRC/MRC/CAPEX + Required MRC + PMO automático + financiamiento parcial):
  PDF de 5 páginas. Tests de reconciliación por hoja y de estructura (solo-NRC/MRC/CAPEX/mixta): 8.

### Added — Costo de financiamiento del CAPEX (v0.17.0, ADR-0018 Fase 2B)
- **Capa aditiva, 2A intacto:** se conservan `total_cost` y `margin` de Fase 2A y se añaden `financial_cost`,
  `total_cost_with_financing = total_cost + financial_cost` y `margin_after_financing = margin − financial_cost`
  (+ su %). Es **nuestro costo de fondeo** de la adquisición del CAPEX (interés + comisiones), **no** una tasa
  al cliente: el precio de la propuesta no cambia. El **principal no es costo** (se recupera).
- **Plazo ÚNICO = plazo contractual:** el financiamiento NO tiene un plazo propio; usa
  `proposal_contract_term_months` (el mismo plazo de la propuesta que rige el MRC). No hay doble captura ni dos
  duraciones que puedan contradecirse. **Configuración por Company:** `Proposal Settings.default_financing_cost_rate`
  (mantenida por Finanzas, precargada al activar). Custom fields en Quotation: `proposal_financing_enabled`,
  `proposal_financed_amount`, `proposal_financing_annual_cost_rate`, `proposal_financing_fees_amount`
  (+ Section Break `proposal_financing_section`).
- **Amortización PMT (vencido, mensual)** en `utils/economic_calendar.py` (`_amortize`/`_effective_financing`):
  cuota fija (`P·r/(1−(1+r)⁻ⁿ)`, o `P/n` si tasa 0); la última cuota cierra el saldo en 0; comisiones como costo
  en `Mes 0`. **Correspondencia cuota → periodo:** la cuota `k` (1-based, pago vencido) cae en el bucket
  `Mes k-1` (0-based) del calendario; con plazo `T`, las cuotas `1..T` ocupan `Mes 0..T-1` (la cuota 1 en el
  Mes 0 junto con las comisiones). No es annuity-due: el PMT sigue siendo vencido; es solo el mapeo de índice al
  bucket accrual. `financed_amount` por defecto = costo de adquisición del CAPEX; **financiar más que ese costo
  es error**.
- **El financiamiento NUNCA extiende el horizonte:** al anclarse al plazo contractual, sus cuotas quedan en
  `Mes 0..T-1`, contenidas en `0..horizonte-1` (`horizonte ≥ plazo`). Se retiró el aviso `financing_extends_horizon`.
  El horizonte solo puede crecer por **ejecución** (esfuerzo posterior al plazo → aviso `labor_beyond_term`),
  nunca por financiamiento; los ingresos MRC no se extienden.
- **Fail-closed:** con financiamiento activo, `financed_amount ≤ 0`/`> CAPEX`, **plazo contractual `≤ 0`** (el
  financiamiento exige un plazo contractual `> 0`), tasa `< 0` o comisiones `< 0`, y activar financiamiento
  **sin** CAPEX → `EconomicEvaluationError`. **Invariantes 2B** en
  `_assert_reconciled` (Σ capital = financiado; Σ pago = financiado + Σ interés; saldo final = 0;
  `financial_cost_total` = interés + comisiones; sumas del calendario).
- **Default de Company = solo precarga; Quotation autoritativa:** la **tasa** default (`default_financing_cost_rate`)
  se precarga al **activar** el financiamiento (`_default_financing`) y no vuelve a aplicarse; el **plazo** no se
  precarga aquí (lo aporta `proposal_contract_term_months`, precargado por `_default_contract_term`). El motor lee
  la tasa **del documento tal cual** — una **tasa 0% explícita es válida** y no se reemplaza por la de la Company
  (sin fallback silencioso). **Freeze por inmutabilidad:** los campos financieros y `proposal_contract_term_months`
  son `allow_on_submit=0`, así que al pasar a En Revisión quedan fijos y la evaluación histórica es estable;
  cambiar `Proposal Settings` después no la altera.
- **UX (revelación progresiva):** la sección de financiamiento **solo aparece si hay CAPEX**; al activarla,
  `financed_amount` se precarga con el costo de adquisición. **No hay input de plazo financiero**: la sección
  muestra el plazo **derivado** read-only (`Plazo: N meses (plazo contractual)`) tomado de
  `proposal_contract_term_months`. Alertas **por excepción**. La pestaña añade
  indicadores financieros, **memoria de financiamiento** (tabla de amortización mes a mes) y dos columnas en el
  calendario. El Print Format `Rentabilidad Estimada` añade —solo si hay financiamiento— el KPI de costo
  financiero / margen tras financiar y una línea de resumen.
- **Fuera de 2B** (diferido a 2C): flujo de caja, VPN, TIR, payback, y capital propio vs. tercero.
- Docs: `usuario/evaluacion-economica.md` (sección financiamiento), **ADR-0018 §7 ter**, arquitectura. Tests en
  `test_economic_calendar.py` (amortización, tasa 0/>0, fees, financiado parcial/= /> CAPEX, errores, mapeo
  cuota→periodo con plazo 6/12, financiamiento nunca extiende horizonte, labor sí lo extiende, CAPEX-only,
  freeze de plazo/tasa, ausencia de plazo financiero independiente, determinismo, invariantes 2A+2B).

### Added — Evaluación Económica por periodos (v0.17.0, ADR-0018 Fase 2A)
- **Comportamiento económico en catálogo, por Company:** nueva child **`Proposal Economic Behavior Rule`** en
  `Proposal Settings` (*Item/Item Group → `one_time`/`recurring`/`infrastructure` + intervalo/conteo*), con
  precedencia Item > Item Group > `one_time`. La preventa **no** clasifica líneas ni captura cadencias; el
  importe sale de la propuesta (precio de línea / costo externo), sin re-captura.
- **Plazo contractual:** `Proposal Settings.default_contract_term_months` + custom field
  `Quotation.proposal_contract_term_months` (único campo visible nuevo), **precargado y editable**; no se
  reescribe tras cambiarlo.
- **Reporte `Evaluacion Economica`** (Script Report, on-demand, no persiste): calendario relativo `Mes 0…N`
  con Ingreso / Costo externo / Costo laboral / Costo total / Margen + resumen contractual y margen %. Motor
  `utils/economic_calendar.py` **iterativo por periodo** (preparado para FX/escalamiento de Fase 2C sin
  snapshots hoy); costo laboral distribuido por la temporalidad de Scope (`floor(offset/30)` + reparto
  proporcional; milestone/duración 0 = puntual).
- **Freeze:** en Borrador → En Revisión se congela el comportamiento efectivo por línea
  (`proposal_economic_behavior/_billing_interval/_billing_interval_count` en Quotation Item;
  `economic_behavior/billing_interval/billing_interval_count` en Required Item); en submitted la evaluación usa
  **solo** el snapshot → cambios posteriores de configuración no alteran la propuesta histórica.
- **Fuera de 2A** (diferido a 2B/2C): cobros/cash flow, CAPEX financiero, FX, escalamiento, VAN/TIR/payback,
  sensibilidad; y la configuración de handoff operativo.
- **Presentación (UX):** terminología del cliente **NRC/MRC/CAPEX** (mapeo `one_time`→NRC, `recurring`→MRC,
  `infrastructure`→CAPEX; solo capa visible). Modelo enriquecido `get_economic_evaluation` (whitelisted +
  jinja method): resumen, composición por NRC/MRC/CAPEX por línea (MRC con cadencia y acumulado contractual),
  tabla de esfuerzo (Scope Items) y calendario con **trazabilidad** por componente.
- **Integración en la Quotation:** nueva pestaña **«Evaluación Económica»** (custom fields
  `proposal_economic_tab` + HTML `proposal_economic_evaluation_html`) renderizada por `quotation.js` (sin
  botones; consume el método, no duplica lógica). El campo **`Plazo contractual (meses)`** se reubicó alto en
  la pestaña Propuesta (visible).
- **Reporte ejecutivo profesional = sustitución del Print Format `Rentabilidad Estimada`:** su HTML pasa a ser
  el diseño profesional de Evaluación Económica (KPI cards, NRC/MRC/CAPEX, fuentes de costo, calendario con
  **gráfico de barras en CSS**, trazabilidad por segmentos `Mes 0`/`Mes 1`/`Meses 2-11`), consumiendo
  `get_economic_evaluation` (ya no `get_profitability_data`). **Se reutiliza** el mismo botón «Vista previa /
  Descargar rentabilidad», `render_proposal_pdf` y el adjunto oficial — **sin** crear Print Format, vista,
  preview, botón ni flujo nuevos. Diseño **agnóstico del renderer** (hex literal, sin `var()`/gradientes/JS;
  barras en CSS): valida por **wkhtmltopdf** y **Gotenberg/Chromium**. `get_economic_calendar` se vuelve
  proyección del modelo único `get_economic_evaluation`; Script Reports `Evaluacion Economica` y
  `Profitability Estimate` se conservan.
- **Hardening del motor (base para 2B/2C):** fuente **única** (`get_economic_evaluation`; `get_economic_calendar`
  la proyecta); distribución temporal en **una** función (`_distribute_over_months`). **Invariantes**
  (`_assert_reconciled` en cada evaluación): grupos/calendario/trazabilidad reconcilian a los totales o
  `EconomicEvaluationError` (nunca números inconsistentes en silencio). **Determinismo** (estructura completa
  idéntica). **Sin pérdida silenciosa de costo**: el horizonte se expande y se emite `warnings`
  (`labor_beyond_term`/esfuerzo no atribuible). Esfuerzo con datos **humanos** (actividad + **perfil**
  `designation` + horas/tarifa/fuente); costo externo con **origen** y **fuente congelada**. **Nada derivado
  se persiste** (ingreso/margen/calendario on-demand). Calendario **económico/devengado ≠ flujo de caja**
  (VPN/TIR sobre cash flow en 2C). **Estética del Print Format: pendiente.**
- Docs: `usuario/evaluacion-economica.md`, **ADR-0018** (§6 bis/6 ter/**7 bis hardening**), arquitectura y
  referencia. Tests: **56** (`test_economic_calendar.py`: agrupación NRC/MRC/CAPEX, trazabilidad,
  consistencia resumen↔calendario, invariantes, determinismo, bordes A-G/timeline, precisión, freeze).

### Added — Items requeridos y modelo económico aditivo (v0.17.0)
- **`Proposal Required Item`** (child de Quotation, campo `required_items`): Items **no vendidos** necesarios
  para cumplir la propuesta (PMO, licencias internas, hardware, partner). Campos: `item`, `qty`, `uom` +
  snapshot de costo interno. No generan ingreso ni línea comercial.
- **Alcance desde ambas fuentes:** la generación / *Agregar Scope Items desde Items* / resync iteran
  **Items vendidos ∪ Items requeridos** por el mismo resolver N:M; se conserva la clave de dedup
  `(item_code, scope_item)`.
- **Costo externo aditivo (ADR-0017):** independiente del costo laboral (se elimina el `covered_by_scope`
  que anulaba el costo de items con Scope). Gate `Item.is_purchase_item`; resolución con pricing **nativo**
  (`utils/item_cost.resolve_external_cost`: `get_item_price` de compra → `last_purchase_rate` →
  `valuation_rate`). Supplier Quotation automática queda fuera.
- **Freeze del costo externo** al pasar Borrador → En Revisión (`proposal_frozen_cost_rate/_source` +
  `proposal_cost_locked` en Quotation Item; `frozen_cost_rate/_source` + `cost_locked` en Required Item);
  el reporte lee el snapshot en documentos submitted → la rentabilidad histórica no cambia con pricing vivo.
- **Rentabilidad:** ingresos − costo de compra (vendidos/requeridos comprables) − costo de esfuerzo.
- **Precarga por configuración, por Company (Fase 1 bis):** nuevo DocType **`Proposal Settings` — uno por
  `Company`** (no Single; editable por `System Manager` / `Proposals Manager`; máximo uno por Company) con
  reglas **`Proposal Required Item Rule`** (*Item/Item Group vendido → Item requerido*, con precedencia de
  Item sobre Item Group) y **`default_procurement_scope_item`**. La Quotation resuelve la configuración de
  forma **estricta por `quotation.company`**: sin settings para esa Company no hay precarga ni abastecimiento
  y **no hay fallback global**. Al agregar Items vendidos **nuevos**, se precargan los Items requeridos
  configurados (`auto_generated=1`) y sus Scope Items; todo Item **comprable** (vendido o requerido) suma el
  Scope Item de **abastecimiento**, con opt-out por Item (**custom field `Item.proposal_skip_procurement`**).
  Es solo precarga: no duplica, no repone borrados y se preserva en el resync.
- Docs: `usuario/items-requeridos.md`, **ADR-0017** (supersede parcial de ADR-0002; sección Fase 1 bis),
  arquitectura y referencia regeneradas.

### Added — SOW como tercer documento oficial (v0.16.0)
- **`Proposal Template.sow_print_format`** (Link → Print Format, opcional): define el Print Format del
  **SOW** (Statement of Work) de esa familia de propuesta. Vacío = no se genera SOW.
- **Resolver genérico** `resolve_sow_print_format` + `get_effective_sow_print_format` (whitelisted): el
  SOW es **otra representación del mismo contenido congelado** de la Quotation — mismo `render_proposal_pdf`,
  mismo snapshot/freeze, misma protección histórica; solo cambia el Print Format.
- **SOW como tercer documento oficial:** `attach_proposal_pdfs` adjunta, al pasar **Borrador → En Revisión**,
  propuesta comercial + rentabilidad + **SOW** (privados e inmutables), cuando la plantilla define `sow_print_format`.
- **Portada separada generalizada:** `_uses_separate_cover` deja de reconocer solo el Print Format comercial;
  ahora aplica a **cualquier documento oficial designado por la plantilla** (comercial o SOW) cuando el flag
  existente **`separate_cover_page`** está activo — sin ramas por tipo ni nombres hardcodeados.
- **Acciones de borrador** (whitelisted): `download_sow_draft_pdf` y `download_rentabilidad_draft_pdf`
  (espejo de `download_commercial_draft_pdf`).
- **Botones (grupo Propuesta), nomenclatura inequívoca:** `Vista previa comercial`, `Descargar PDF comercial`,
  `Vista previa rentabilidad`, `Descargar PDF rentabilidad`, `Vista previa SOW`, `Descargar PDF SOW`.
- El loader de catálogos carga `sow_print_format` en el Proposal Template.

### Added — Relación N:M Item ↔ Scope Item (v0.15.0)
- Relación **N:M** entre `Item` y `Scope Item`: child table `Scope Item.erpnext_items` (DocType
  `Scope Item ERPNext Item`) + resolver central `resolve_scope_items_for_item` que une child y el Link
  legacy `erpnext_item` (sin backfill ni patch, compatible en lectura). Un Scope Item puede aplicar a
  varios Items y un Item tener varios Scope Items — ver ADR-0016.
- Administración desde el formulario **Item** (botón *Scope Items* → `get/set_scope_items_for_item`):
  solo selecciona Scope Items habilitados; aislamiento por Item al quitar.
- El **loader de catálogos** carga la relación por set con `"erpnext_items": [...]` por Scope Item
  (ausente=no toca, presente=sincroniza, vacía=limpia; valida duplicados; Items inexistentes → `pending`).
- Generación de alcance en Quotation **solo para líneas de Item nuevas**; un guardado normal no repuebla;
  acción manual *Agregar Scope Items desde Items* para recuperar faltantes; el resync ya **no** agrega.

### Docs — N:M (v0.15.0)
- `usuario/scope-items-reutilizables.md` (nueva), `usuario/crear-propuesta.md`, `tecnico/arquitectura.md`,
  referencia autogenerada (`doctypes`, `api`, `hooks`), y **ADR-0016** (relación N:M lectura-compatible).

### Added
- Impuesto automático en Quotation reutilizando **por import** (read-only) la resolución fiscal de
  `facturacion_mexico` (Centro de Costos → Branch → zona → STCT). Adapter exclusivo en
  `erpnext_proposals` (`utils/quotation_tax.py`, hook `Quotation.before_validate`); `facturacion_mexico`
  **no se modifica**. Solo aplica con `quotation_to == "Customer"`; no-op suave si falta configuración;
  respeta selección manual de `taxes_and_charges`; sin la validación SAT estricta de Sales Invoice —
  ver ADR-0008.
- Resolución del Print Format comercial (override → Proposal Template → default) con congelamiento
  del formato efectivo — ver ADR-0005.
- Loader genérico de catálogos por ruta externa y separación app-genérica vs personalización privada
  por cliente — ver ADR-0006.

### Docs
- `tecnico/print-formats.md`: sección de resolución y congelamiento del formato comercial; `hide_title`
  y estructura del snapshot de secciones; convención del umbral `sequence >= 500` sin referirse a
  templates "instalados".
- `tecnico/arquitectura.md`: loader de catálogos (incluye Items, Print Formats y Payment Terms /
  Payment Terms Templates); modelo de contenido editorial en `Item` y su copia congelada en
  `Quotation Item`; `hide_title` en `Proposal Template Section`; los Templates/Sections se cargan por
  catálogo, **no** por `install.py`.
- `tecnico/setup.md`, `tecnico/despliegue-produccion.md`, `usuario/flujo-operativo.md`: corregido que
  `after_install` **no** siembra contenido comercial (solo Desktop Icon); el contenido se carga con el
  loader del catálogo. `facturacion_mexico` agregado como `required_app`.
- ADR-0005 y ADR-0006.

## [0.10.0] — 2026-08-26

### Added
- **Letter Head explícito por plantilla:** `Proposal Template.letter_head` (Link → `Letter Head`,
  opcional) selecciona el encabezado de marca por **nombre**; `sync_letter_head_from_template`
  (`utils/print_format.py`, en `on_quotation_validate`) lo copia al campo nativo `Quotation.letter_head`
  al aplicar/cambiar la plantilla o si está vacío, sin pisar una selección manual — independiente del
  default del sitio.
- **Portada separada opcional + merge determinista:** `Proposal Template.separate_cover_page` (Check,
  default `0`). Cuando está activo y se renderiza el Print Format comercial, `render_proposal_pdf`
  (`utils/print_format.py`, cableado en `utils/quotation.py::_attach_pdf`) produce el PDF en **dos
  renders unidos con pypdf** (portada `no_letterhead`, 1 página; cuerpo con Letter Head repetido +
  footer). El modo se pasa por `doc.proposal_render_part` (`'cover'`|`'body'`) que solo consume el
  Print Format; **sin** monkey-patch a `get_pdf`, **sin** tocar Frappe core, **sin** afectar otros
  Print Formats. Fallback backward-compatible a un solo render sin la marca u otro formato — ver
  ADR-0014.
- **Paginación por sección:** `Proposal Template Section.page_break_before` (Check, default `0`;
  `1` = la sección inicia página nueva; independiente de `is_executive_summary`).
- **Helpers Jinja genéricos de impresión/numeración** (`utils/printing.py`, registrados en `hooks.py`):
  `keep_headings_with_next` (evita headings huérfanos vía `page-break-inside:avoid`),
  `section_number` (número de capítulo dinámico por nombre, para referencias cruzadas) y `service_item`
  (resuelve el Quotation Item "de servicio" sin hardcodear `item_code`).
- **Metadata de servicio en `Item`** (3 Custom Fields, Data, opcionales, genéricos, SSOT):
  `proposal_service_validity`, `proposal_min_unit`, `proposal_service_hours`.
- **Loader del catálogo — capacidad v9** (`catalog_data/catalog_loader.py`): nueva clave `letter_heads`
  (siembra idempotente por `letter_head_name`; nunca `is_default=1`, el catálogo es dueño de
  `is_default=0` para selección explícita por nombre); soporte de los campos nuevos del Template
  (`letter_head`, `separate_cover_page`) en crear/diff/update y de los 3 campos de servicio del Item.
  `LOADER_CAPS_VERSION` sube 8 → 9; `capabilities()` expone `letter_heads`.

### Docs
- Nueva **ADR-0014** (render de portada separada + merge con pypdf; relacionada con ADR-0005 y
  ADR-0006).
- `tecnico/print-formats.md`: sección de render de portada separada (`render_proposal_pdf`,
  `separate_cover_page`, `doc.proposal_render_part`, merge pypdf, fallback), selección de Letter Head
  (`Proposal Template.letter_head` → `Quotation.letter_head`), helpers
  `keep_headings_with_next`/`section_number`/`service_item` y `page_break_before`.
- `tecnico/arquitectura.md`: campos nuevos de `Proposal Template` (`letter_head`, `separate_cover_page`),
  `Proposal Template Section.page_break_before`, metadata de servicio en `Item` y capacidad v9 del
  loader (`letter_heads`).
- `usuario/campos-principales.md`: campos de usuario "Letter Head", "Portada separada" y
  "Page Break Before".

## [0.0.1] — 2026-05-18

### Added
- Scaffold inicial del app
- Estructura de documentación (docs/adr/)
- Configuración Claude Code (.claude/)
- Site de desarrollo: el site de desarrollo
- Site de tests: test-erpnext_proposals.localhost

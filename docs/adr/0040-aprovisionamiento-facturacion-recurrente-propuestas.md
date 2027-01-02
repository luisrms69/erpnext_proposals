# ADR-0040 — Aprovisionamiento y facturación recurrente a partir de propuestas autorizadas

## Estado

**Aceptada e IMPLEMENTADA — consolidada 2026-12-28.** **Auto Repeat NATIVO es el único mecanismo de
recurrencia en compras y ventas**; el generador propio de ventas fue **retirado** (ver §4). Compras: **OV→OC
nativo desde el menú «Aprovisionamiento» de la OV** (corrección 2026-12; **Material Request retirado** del
flujo operativo, conservado como mecanismo histórico — ver §2 ter), sin imponer costo. Ventas: factura
inicial preparada por Proposals + Auto Repeat nativo
+ hook de trazabilidad + ajuste de remanente (multimoneda correcto). Define cómo una
**propuesta autorizada** (Quotation ganada + addendas) origina el
**aprovisionamiento** (compras) y la **facturación recurrente** sin fraccionar licencias ni crear sistemas
paralelos. Arquitectura **genérica**, aplicable a cualquier instalación.

Relaciones: **supersede ADR-0029** (Subscription deja de ser el motor de facturación recurrente, **sin
retirar** sus artefactos ya implementados); **enmienda ADR-0028** (los escenarios recurrentes sí generan
Orden de Venta — una por propuesta **con ingreso**: raíz y cada addenda con ingreso, todas sobre el mismo
Project; ver §2 quater); **extiende/complementa ADR-0031** (Buying nativo: Auto Repeat sobre
Purchase Order + Purchase Invoice real) y **ADR-0030** (bolsas/blanket); **confirma ADR-0026** (sin
abastecimiento dentro de la propuesta); **reutiliza** ADR-0017/0018/0020/0024/0019; **integración fiscal**
por ADR-0008. Respeta ADR-0002 (cadena única de costo) y ADR-0011 (inmutabilidad de históricos).

## Contexto

Las propuestas autorizadas deben disparar dos flujos operativos posteriores sin recapturar datos ni
fraccionar el alcance contratado:

1. **Aprovisionamiento** de los componentes externos (licencias, equipo) ante proveedores.
2. **Facturación recurrente** de contratos plurianuales (facturación parcial por periodo, sin fraccionar la
   licencia vendida).

Hechos verificados en el sitio de desarrollo secundario (puerto 8410) durante la investigación (cerrada; no
se reabre):

- **Compras recurrentes = nativas:** ERPNext resuelve la recurrencia de compra con **Auto Repeat sobre
  Purchase Order** (frecuencia, fin de vigencia, Required-By), demostrado end-to-end hasta Purchase Invoice.
- **Ventas recurrentes = sin motor nativo:** no existe un generador nativo de ventas periódicas; se requiere
  un **generador propio** que produzca `Sales Invoice` **nativas** consumiendo las condiciones autorizadas.
- **Trazabilidad frágil:** el enlace nativo `Purchase Order Item.material_request_item` es `no_copy=1` → se
  **pierde** en las OC generadas por Auto Repeat; el marcador textual `[PRI:<fila>]` en la descripción no es
  consultable de forma robusta. Se necesita un enlace **durable** compra→propuesta que sobreviva Auto Repeat.

## Decisión

### 1. SSOT — la propuesta autorizada es la fuente única
La **Quotation ganada** (grupo `ROOT`) y sus **addendas** (`ROOT-ADD-NN`) son la fuente autorizada de
condiciones (periodicidad, importe, vigencia, compromiso). Los documentos operativos (OV/OC/MR, facturas)
**leen** de ahí; **no recapturan** condiciones. El generador de ventas consume esas condiciones a través de
una **interfaz abstracta** (fuente = propuesta/addenda), sin acoplarse a internals de Quotation.

### 2. Trazabilidad por enlaces de fila (SSOT de trazabilidad)
La fila fuente inequívoca por flujo:

| Flujo | Enlace | Apunta a | Naturaleza |
|---|---|---|---|
| Venta | `Sales Order Item.quotation_item` (**nativo**, `no_copy=1`) | Quotation Item | Reutilizado — no requiere campo nuevo |
| Compra | `Purchase Order Item.proposal_required_item` (**ÚNICO campo nuevo**) | Proposal Required Item | Espejo del de Material Request Item |
| Facturas | `so_detail` / `po_detail` (**nativos**) | SO Item / PO Item | Reutilizados — derivan la fila |

**Único Custom Field nuevo autorizado:** `Purchase Order Item.proposal_required_item` (Data, `read_only=1`,
`no_copy=0`, `in_list_view=0`), **espejo** del campo homónimo ya existente en `Material Request Item`. Por
tener el **mismo fieldname** y `no_copy=0`, el **mapeo nativo** `get_mapped_doc` (`make_purchase_order`
MR→PO) lo **propaga automáticamente**, y `no_copy=0` hace que **sobreviva a las OC generadas por Auto
Repeat**. El origen (original / addenda / renovación) se resuelve porque la fila pertenece a una Quotation
cuyo `proposal_group` es `ROOT` o `ROOT-ADD-NN`.

### 2 bis. Ampliaciones y renovaciones = addenda (preserva el histórico contractual)
Una **ampliación autorizada** del alcance/compromiso se gestiona como **addenda** (grupo `ROOT-ADD-NN`,
ADR-0019): genera nuevas filas `Proposal Required Item` que fluyen por el **mismo** flujo **nativo**
(OV→OC para lo vendido; MR→OC para insumos no vendidos), con idempotencia por los requerimientos ya
solicitados. **No** se emplea «Update Items» sobre una OC como mecanismo de ampliación contractual (eso es
una corrección operativa puntual, ajena a la autorización). Las **renovaciones** se adquieren por el mismo
flujo nativo; la recurrencia es el **Auto Repeat nativo opcional** (el comprador lo configura). El enlace
`proposal_required_item` + el `proposal_group` de origen conservan la trazabilidad y el histórico contractual
(ROOT vs addenda vs renovación).

### 2 ter. Compras opera desde la ORDEN DE VENTA — Material Request RETIRADO (corrección 2026-12)

> **Corrección 2026-12 (supera la versión previa basada en Material Request).** El aprovisionamiento de
> Proposals **ya no usa Material Request** como entrada operativa. **Toda** la compra —productos vendidos
> comprables e insumos externos comprables— se genera como **Orden de Compra NATIVA desde el menú
> «Aprovisionamiento» de la Orden de Venta** del proyecto. `make_material_request` se **conserva como
> mecanismo histórico** (no se cablea en la GUI); el mapeo nativo MR→OC de ERPNext no se toca.

El aprovisionamiento **no** se traslada al Project ni se rediseña el flujo nativo, y Proposals **no impone el
costo estimado en la OC**: el comprador decide proveedor, precio, plazo y periodicidad por el flujo nativo de
ERPNext. **Una sola entrada operativa (OV → OC)**, que recupera los requerimientos AUTORIZADOS de la
propuesta (`get_procurement_lines` / `make_purchase_order_from_requirements`):

- **Productos vendidos comprables (`sold_mirror`, `is_purchase_item=1`)** e **insumos externos comprables
  (`external_input`, `is_purchase_item=1`)** de las propuestas ligadas al Project (raíz + addendas; los
  insumos de una addenda **sin ingreso** se adquieren desde la OV del proyecto **raíz**). El comprador elige
  proveedor y las **partidas PENDIENTES** (con cantidad); se genera una **OC nativa** (no guardada) con
  identidad/cantidad/uom preservadas, `proposal_required_item` + marcador `[PRI:<fila>]` + Project, y **sin
  precio impuesto**. La cantidad es la de **una ocurrencia** (no el total contractual); la recurrencia la
  configura **Auto Repeat** (`suggest_auto_repeat`).
- **Control de pendientes (sin MR):** pendiente = qty requerida − Σ `Purchase Order Item.qty` con
  `proposal_required_item` (OC **no canceladas**, `docstatus<2`). Las compras **parciales** acumulan, una OC
  **cancelada** libera su cantidad, y una OC en **Borrador** la reserva (evita duplicar ante solicitudes
  simultáneas). Revalidado **en servidor** al generar la OC (nunca sobre-ordena).
- **Exclusiones:** los **servicios vendidos no comprables** (p. ej. consultoría) no tienen Required Item y no
  se compran; la **coordinación interna** (`is_purchase_item=0`, p. ej. PMO) **no** es compra: permanece como
  tarea operativa «Aprovisionar».
- **Trazabilidad:** el hook `before_validate` en Purchase Order (`backfill_proposal_required_item`) sigue
  estampando `proposal_required_item` cuando una OC se crea por el mapeo nativo OV→OC (resolviendo el espejo
  `sold_mirror`) y eleva el Project al encabezado; el camino desde el menú de la OV ya estampa el enlace
  directamente. Por `no_copy=0`, el enlace **sobrevive a Auto Repeat** y alimenta la comparación
  estimado/real. **Sin campo nuevo** en Sales Order Item. (La ruta OV→OC **no** reproduce el precio negativo
  de la Incidencia 02: ese artefacto venía de la precarga que imponía costo, ya retirada.)

**Comunicación a Compras:** **notificaciones nativas** de la Orden de Compra (y de Auto Repeat); no se
construye mecanismo de comunicaciones propio. **Trazabilidad y comparación estimado vs real sin imponer costo:** la OC conserva el
enlace a la propuesta (`proposal_required_item`) y `get_purchase_commitments` compara el **estimado** (motor,
resolviendo el espejo `sold_mirror` por `source_item_row` hacia la línea económica **vendida**) contra el
**real** (OC/PI). El **Plan de compras** es **consulta informativa** (no genera documentos). La **facturación
parcial de subcontratación** usa el PI parcial **nativo** contra la OC.

### 2 quater. OV por addenda con ingreso (puerta comercial = Ganada, no PMO)

La **autorización comercial** ocurre al marcar la propuesta o addenda como **Ganada** (no en la aplicación
por PMO). Una **addenda con ingreso adicional real** (renglones vendidos con importe > 0) genera su **propia
OV** al ganar, por el mismo handoff post-commit (`_ensure_project_on_won` → `auto_create_project_on_won` →
`_maybe_create_sales_order_on_won`), respetando las **mismas Proposal Settings** (auto crear/formalizar) que
la raíz y ligándose al **Project raíz** (resuelto por el grupo raíz, no por PMO). **No** crea otro Project
(ese paso excluye addendas). Las addendas de **solo costo/cronograma** (sin ingreso) **no** generan OV. El
generador recurrente de ventas (§4) opera **por OV**, con ancla propia por addenda, sin cambios. Enmienda
operativa de ADR-0028 (una OV por propuesta **con ingreso**, todas sobre el mismo Project; valor contractual
= Σ de sus OV, agregado nativamente por `SO.project`) y extiende ADR-0019.

### 3. Recurrencia de Compras = Auto Repeat nativo OPCIONAL (lo decide el comprador)
La compra recurrente usa **Auto Repeat sobre Purchase Order** (nativo), como **herramienta opcional que el
comprador configura a su criterio** (frecuencia, fin, Required-By): **no** se autoconfigura ni se impone desde
las condiciones de venta. Proposals puede ofrecer una **sugerencia pasiva** (`suggest_auto_repeat`, consulta)
derivada de las condiciones autorizadas, que el comprador acepta o ignora. La trazabilidad a la propuesta
(`proposal_required_item`, `no_copy=0`) **sobrevive** a las OC regeneradas por Auto Repeat. Un cambio de
proveedor/costo frente a la propuesta es una **desviación** (OC = real vs propuesta = autorizado; comparables
por `get_purchase_commitments`). Los escenarios no recurrentes (única, entrega, Timesheet, milestones, bolsas
de horas) usan disparadores nativos.

### 4. Recurrencia de Ventas = Auto Repeat nativo + extensión mínima de Proposals (Alternativa B)
La recurrencia de ventas usa el **Auto Repeat NATIVO sobre Sales Invoice**, único mecanismo. Proposals se
limita a:
1. **Preparar la(s) factura(s) inicial(es)** (periodo 0) por el **mapeo nativo OV→SI** (`make_sales_invoice`
   con `skip_item_mapping`), con el **importe por periodo del motor económico** (`revenue` / N) — hereda
   impuestos, condiciones fiscales y dimensiones contables; `prepare_initial_recurring_invoices` (reutiliza el
   botón existente «Generar facturas recurrentes», **sin interfaces nuevas**). Genera **una inicial por cada
   frecuencia** (el Auto Repeat nativo tiene una sola cadencia), sin agrupación manual, e **idempotente**
   (omite las cadencias cuya inicial ya existe). El operador formaliza cada inicial y le crea su Auto Repeat.
2. **Conservar `sales_order`/`so_detail`** en cada periodo regenerado por Auto Repeat, vía el hook
   `on_recurring` (`restore_proposal_so_links_on_recurring`), que ERPNext vacía por `no_copy=1`. Gated a
   facturas recurrentes **contractuales de Proposals** (renglón de OV con Quotation Item `recurring`); fuera
   de ese caso no actúa (preserva el comportamiento genérico de ERPNext). Así `per_billed` avanza y la
   trazabilidad contractual se mantiene.
3. **Ajustar el remanente de redondeo en el último periodo** (`total - suma(ya facturado)`) para
   **reconciliar exactamente** el subtotal contractual (el Auto Repeat copia importes idénticos, sin
   reparto). No recalcula impuestos (los recalcula el nativo).

**Moneda e importe (multimoneda):** el **importe por periodo** está en la **moneda del documento** y es el
**importe contractual AUTORIZADO del renglón de la OV** (`amount`) repartido sobre las **ocurrencias del
motor**. **No** se usa el `revenue` del motor (que está en **moneda base**) como importe del documento —eso
aplicaría un tipo de cambio ajeno a la OV— ni se convierte por fluctuaciones cambiarias: se respeta la moneda
y los importes autorizados de la cotización/OV. El motor se reutiliza para el **calendario (paso y
ocurrencias)**; el importe y la moneda son los del documento.

**Periodos vencidos:** los genera el **scheduler nativo** de Auto Repeat (bucle `create_repeated_entries`
mientras `next_schedule_date <= hoy`) — no se construye catch-up propio. Addendas con su **propia OV**
(§2 quater) usan el mismo mecanismo (el hook/gate operan sobre OV + Quotation Item recurrente, con
independencia de raíz/addenda).

> **Generador propio RETIRADO (2026-12-28).** Validada la Alternativa B, se retiró el generador redundante:
> `generate_sales_invoices` + el `scheduler_events` diario + `_generate_for_so` + `_already_invoiced` +
> `_eligible_sales_orders` + `_has_sales_auto_repeat` + `_fiscal_preview`/`dry_run`. **Único mecanismo de
> recurrencia (compras y ventas) = Auto Repeat NATIVO.** Se **conservan** las tres extensiones mínimas:
> `prepare_initial_recurring_invoices` (reutiliza el botón «Generar facturas recurrentes»),
> `restore_proposal_so_links_on_recurring` (hook `on_recurring`) y `_absorb_rounding_remainder`, más los
> auxiliares `_build_invoice` / `_period_amounts` / `_period_dates` / `_doc_term_for_so` / `_engine_sold_line`
> / `_recurring_conditions` / `_initial_already_prepared`.

### 5. Conciliación CFDI ↔ OC/PI
Contrato definido en `facturacion_mexico` (no en `erpnext_proposals` ni `acti_customs`). La ausencia de match
**no** crea un PI independiente de forma automática: primero verifica OC/compromiso pendiente; los ambiguos →
**revisión del usuario**. Interino = enlace manual (`CFDI Recibido.purchase_invoice`).

### 6. Límites (no-objetivos)
- **Contabilidad diferida:** OFF por defecto, **fuera de alcance**, sin lógica propia; si se requiere, se
  resuelve por configuración nativa de ERPNext como funcionalidad adicional.
- **Motor económico:** se **consume/distribuye** conforme a la base económica original (ADR-0017/0018/0028);
  **no** se reinterpreta `frozen_cost_rate` como mensual/por periodo ni se recalcula.
- **Compatibilidad ADR-0029:** superar su decisión arquitectónica **no** autoriza eliminar/desactivar/
  modificar los artefactos Subscription ya implementados (los 2 Custom Fields `proposal_quotation` /
  `proposal_project` + su hook); su tratamiento/sustitución se evalúa en desarrollo preservando instalaciones.

## Plan de implementación (bloques; una sola rama progresiva)

1. **SSOT y trazabilidad** — el único Custom Field nuevo + verificación del mapeo nativo MR→PO. **Base.**
2. **Automatización de Compras** — precarga (proveedor/costo/params de Auto Repeat desde la fila fuente) +
   vista de compromisos (`get_auto_repeat_schedule`). Depende de 1.
3. **Generador recurrente de Ventas** — job programado (selección por periodicidad, consolidación,
   idempotencia, catch-up, SIs borrador) que consume lo autorizado. Depende de 1. Trata los artefactos
   Subscription **sin** retirarlos automáticamente.
4. **Conciliación CFDI ↔ OC/PI** — contrato en `facturacion_mexico`. Depende de 2. Interino = enlace manual.

## Consecuencias

- **Campos EXISTENTES reutilizados** (sin campo nuevo): `Sales Order Item.quotation_item`,
  `Material Request Item.proposal_required_item`, `so_detail`, `po_detail`, y los 2 Custom Fields de
  Subscription (ADR-0029).
- **ÚNICO campo NUEVO:** `Purchase Order Item.proposal_required_item` (espejo de MR Item).
- Los componentes nuevos son **aditivos**: leen lo autorizado y generan documentos nativos, sin alterar
  ADR-0002 ni las validaciones nativas de Buying/Selling. El enlace es `read_only` y no participa en cálculos.
- La recurrencia es **opt-in**: los flujos no recurrentes conservan sus disparadores nativos.

## Alternativas descartadas

- **Reutilizar `material_request_item` nativo** para trazar la compra: descartada — es `no_copy=1` y se pierde
  en las OC de Auto Repeat.
- **Marcador textual `[PRI:<fila>]`** en la descripción como única trazabilidad: descartada — frágil y no
  consultable de forma robusta (se conserva solo como apoyo del proveedor sugerido).
- **Subscription como motor de facturación recurrente** (ADR-0029): descartada para contratos plurianuales
  con facturación parcial — no cubre el calendario contractual ni la consolidación requerida; se supera sin
  retirar sus artefactos.
- **Motor nativo de ventas recurrentes:** inexistente en ERPNext → se adopta un generador propio que produce
  SIs nativas.

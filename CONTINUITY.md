# CONTINUITY.md — erpnext_proposals

**Fecha:** 2026-12-17
**Rama activa:** `feat/procurement-requirements-registry` (base `upstream/version-16` = v0.43.0 → objetivo **v0.44.0**, MINOR)
**Tarea actual:** Registro centralizado de adquisiciones (espejo de abastecimiento) + correcciones del configurador comercial.

---

## PR actual — v0.44.0 (`feat/procurement-requirements-registry`)

Commits:
- `d4c229c` — registro centralizado de adquisiciones (espejo de abastecimiento) en `Proposal Required Item`
  (`requirement_kind`/`provisioning_channel`); costo contado una vez (sin doble conteo); fix `_item_is_nce`
  (discrimina NCE por `ms_product_id`, no por `ms_catalog_active`).
- `0c1e915` — configurador: selector acotado a la **raíz comercial** (familias terminales + link-query
  `commercial_sales_item_query`) y **reutilización de la fila inicial** en las 3 rutas de captura
  (producto/servicio/bolsa de horas), eliminando la fila vacía que bloqueaba el guardado.
- `8767a14` — corrige `insert_after` roto de `proposal_financing_section` (→ `proposal_contract_term_months`)
  que rompía el layout de Quotation en `migrate` fresco (staging): alcance y artículos requeridos no aparecían.

Suite completa **1059 OK** (site de pruebas migrado).

**Config por-sitio para staging (GUI, no viaja en fixtures):** setear `proposal_capture_profile` en
`Bolsas de Horas` = `bolsa_horas` y `Consultoría y Asesoría` = `servicio_profesional`.

> El contexto previo (ADR-0038/0039) se conserva abajo como historial.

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

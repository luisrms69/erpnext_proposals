# CONTINUITY.md — erpnext_proposals

**Fecha:** 2026-12-06
**Rama activa:** `feat/selective-catalog-resync` (base `upstream/version-16` = v0.39.0 → objetivo **v0.40.0**, MINOR)
**Tarea actual:** Fase 1 — Sincronización SELECTIVA desde catálogo (ADR-0034): el usuario elige por casilla
qué dimensiones del catálogo reaplicar (alcance / tarifas / condiciones económicas / costos), preservando lo
no seleccionado; **costos desmarcado por defecto**. Corrección del mensaje de confirmación. Habilita (Fase 2,
acti_customs) el ajuste de costo por proveedor alternativo sin Custom Fields.

---

## Recuperación rápida

`resync_scope_from_catalog(quotation_name, dimensions=None)` reaplica el catálogo **por dimensión**:
`scope` (filas de alcance + contenido editorial de Items), `rates` (tarifas), `costs`
(`proposal_frozen_cost_*`) y `behavior` (condiciones económicas). Las dimensiones no seleccionadas se
**preservan** con el mismo mecanismo idempotente del guardado normal. `costs` viene **OFF** por defecto: un
resync nunca sobrescribe costos materializados salvo decisión explícita (= resetear al catálogo).
`_materialize_economics(doc, *, rates, costs, behavior)` enruta cada bandera al `force` de su
sub-materializador; sin banderas cae a `force` → el `validate` sigue preservando todo (retrocompatible).

El diálogo de la UI (`quotation.js`) reemplaza el aviso fijo por **una casilla por dimensión** (costos
desmarcada) con texto veraz; se elimina la afirmación falsa de que «tarifas y costos se conservan».
Inmutabilidad intacta: resync solo en Borrador; ninguna ruta automática sobrescribe costos (verificado +
pruebas).

## Estado actual

### Hecho (en dev, rama `feat/selective-catalog-resync`)
- `quotation.py` — `_materialize_economics` por dimensión; `resync_scope_from_catalog(dimensions=None)` +
  `_resolve_resync_dimensions` + `_RESYNC_DIMENSION_DEFAULTS` (costs OFF); bloque de alcance gateado por `scope`.
- `quotation.js` — diálogo selectivo (4 casillas, costos OFF) y corrección del mensaje; envía `dimensions`.
- `docs/adr/0034-sincronizacion-selectiva-catalogo.md` — enmienda resync de ADR-0022, reconcilia ADR-0003.
- `test_scope_catalog_resync.py` — `test_30`–`test_35`: preserva costos por defecto; `costs=1` refresca;
  `scope=0` preserva filas; guard de "al menos una dimensión"; parsing de `dimensions`; guardado normal preserva.
- CHANGELOG v0.40.0; este CONTINUITY. Bump `0.39.0 → 0.40.0` (MINOR).

### Pendiente inmediato
1. Linters (ruff check/format + prettier) y `migrate` del sitio de pruebas + **suite completa**.
2. `/doc-review` + `mkdocs build --strict` antes del PR.
3. `/ship pr` → push + PR a `version-16` (v0.40.0) — **cuando el usuario lo autorice**.
4. **El merge lo hace el usuario** tras CI verde.
5. Tras merge: `/sync-check` + `/ship release` (tag/Release v0.40.0).
6. **Fase 2 (acti_customs) — NO iniciar aún** (por instrucción): check+% por licencia, default % en
   acti_customs, asignación del costo ajustado a `proposal_frozen_cost_*` reutilizando el mecanismo existente.

## Decisiones vigentes
- **Resync selectivo** (ADR-0034): reemplaza el principio "reemplazo total sin preservación selectiva" de
  ADR-0022; el resto de ADR-0022 (materialización en Borrador, narrativa fuera del resync, inmutabilidad por
  `docstatus`) sigue vigente.
- **Sin Custom Fields en Quotation Item ni DocTypes nuevos**; el default del % de incremento irá en
  **acti_customs** (no en Proposal Settings), por decisión del usuario.
- El Print Format privado del cliente (`print_format/licenciamiento_microsoft/`) sigue **untracked**.
- **ADR-0033** sigue untracked y fuera del repo por decisión previa.

## Información faltante / riesgos
- Diálogo JS validado solo por lectura de código; falta QA en GUI (abrir el selector y confirmar dimensiones).
- Trade-off aceptado (ADR-0034): el resync no persiste el % de incremento → "sincronizar costos" resetea al
  catálogo; re-aplicar = re-cotizar.
- La deuda histórica del CHANGELOG (`[No liberado]` arrastra contenido ya liberado) no se regulariza aquí.

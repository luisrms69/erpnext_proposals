# CONTINUITY.md — erpnext_proposals

**Fecha:** 2026-12-06
**Rama activa:** `feat/content-presentation-unification` (base `upstream/version-16` = v0.38.0 → objetivo **v0.39.0**, MINOR)
**Tarea actual:** Paquete v0.39.0 — fuente única de contenido de propuesta y separación de presentación
(ADR-0032): `get_sections_snapshot` como resolutor canónico, `page_break_before` por sección, confirmación
al cambiar el Proposal Template; y corrección de las UOM de las pruebas al catálogo SAT (la suite deja de
depender de `Nos`).

---

## Recuperación rápida

`get_sections_snapshot(doc)` es la **fuente única** del contenido narrativo: todos los Print Formats leen
las **filas materializadas** (`proposal_sections`) y **nunca** releen el Proposal Template vivo en render →
Preview, PDF borrador y PDF oficial coinciden; las ediciones y eliminaciones del usuario se respetan; el PDF
oficial es realmente inmutable. Se añade `page_break_before` por sección (materializado desde el Template y
expuesto por el snapshot). Cambiar el Template con contenido existente **confirma** (aceptar regenera vía
`regenerate_sections_from_template`; cancelar revierte y conserva); un guardado normal nunca repuebla.

En paralelo, las pruebas usan **UOM del catálogo SAT** (`E48 - Servicio`; `H87 - Pieza`/`HUR - Hora` por
naturaleza del ítem en el calendario económico) en lugar de `Nos`, que `facturacion_mexico` deshabilita en
cada migrate; `install.before_tests` deja de rehabilitar `Nos`.

## Estado actual

### Hecho (en dev)
- `feat(propuestas)` (`8b704bd`) — fuente única de contenido + `page_break_before` + confirmación de cambio
  de Template + `regenerate_sections_from_template` + inicialización acotada de secciones (ADR-0032).
- `test(uom)` (`032a747`) — 47 archivos de prueba migrados a UOM SAT; remoción de siembra de `Nos` y de
  `get_test_uom("Nos")`; `install.before_tests` ya no rehabilita `Nos`.
- `docs` — ADR-0032; CHANGELOG v0.39.0; este CONTINUITY.
- **Suite completa 895/895 OK** en el sitio de pruebas reinicializado + migrado; ruff check/format limpio;
  `mkdocs build --strict` OK; gate de datos de cliente OK.
- **Validación GUI (usuario)** de C1–C4 satisfactoria (incluida la reconciliación de metadata de
  `page_break_before` en un sitio de desarrollo tras `migrate`).
- Bump `0.38.0 → 0.39.0` (MINOR) ya en `8b704bd`.

### Pendiente inmediato
1. `/ship pr` → push + PR a `version-16` (v0.39.0) — autorizado.
2. **CI** valida (Semgrep corre en CI; no disponible localmente).
3. **El merge lo hace el usuario** tras CI verde (nunca Claude).
4. Tras merge: `/sync-check` + `/ship release` (tag/Release v0.39.0) + limpieza de rama.

## Decisiones vigentes
- **Fuente única de contenido** (`get_sections_snapshot`): ningún PF relee el Template vivo; el PF solo
  controla presentación; inmutabilidad histórica preservada (ADR-0011/0032).
- El Print Format privado del cliente (`print_format/licenciamiento_microsoft/`) queda **untracked**: no se
  publica en el repo ni entra al PR.
- **ADR-0033 (investigación del piloto de aislamiento de pruebas + corrección UOM) queda untracked y
  excluido de este PR** por decisión del usuario; la corrección de UOM va sin ADR en el PR.
- **Regularización de la arquitectura de pruebas (aislamiento transaccional) SUSPENDIDA**; solo se aplicó la
  corrección de UOM al catálogo SAT.

## Información faltante / riesgos
- `page_break_before` **sin prueba automatizada** (validado solo en GUI); candidato a cubrir en un PR futuro.
- La deuda histórica del CHANGELOG (`[No liberado]` arrastra contenido de v0.38.0 ya liberado) no se
  regulariza en este PR.

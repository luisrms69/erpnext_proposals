# CONTINUITY.md — erpnext_proposals

**Fecha:** 2026-12-03
**Rama activa:** `feat/nce-saas-lifecycle` (base `upstream/version-16` = v0.37.0 → objetivo **v0.38.0**, MINOR)
**Tarea actual:** Paquete v0.38.0 — overhaul del ciclo económico NCE (modelo contractual), trazabilidad de
facturación recurrente con Subscription, handoff de Sales Order al ganar, integración del esfuerzo operativo
en la evaluación económica y correcciones de presentación de los Print Formats.

---

## Recuperación rápida

La rama consolida el **overhaul del modelo contractual** (ADR-0028–0031): la Quotation representa el valor
contractual completo por renglón y el **motor económico DISTRIBUYE** ese importe en las ocurrencias del
compromiso (antes multiplicaba el importe por-periodo → TCV inflado). El cotizador Microsoft (app
`acti_customs`) carga el precio unitario contractual (precio por periodo × ciclos). La Rentabilidad Estimada
(reporte y Print Format) consume el mismo motor como fuente única → ingresos/costos/márgenes reconcilian.

## Estado actual

### Hecho (en dev)
- `feat(economic)` — overhaul NCE: condiciones por Company, periodicidad y compromiso por línea, distribución
  en el plazo; refactors que **eliminan** los Custom Fields `proposal_contract_term_override` y
  `proposal_distribute_over_term`, y consolidan `proposal_economic_source`+`proposal_economic_override` en
  `proposal_economic_state`.
- `feat(subscription)` — trazabilidad recurrente (ADR-0028/0029): CFs `Subscription.proposal_project` y
  `proposal_quotation`, hook de propagación de `project` a la Sales Invoice de Subscription, y suspensión de
  la generación automática de Sales Order para lo recurrente (default deshabilitada).
- `feat(handoff)` — generación automática de Sales Order al ganar + correo con la OV (no recurrente).
- `feat(economic)` — integración del esfuerzo de tareas operativas en la evaluación económica (ADR-0027).
- `feat(ux)` — Folio de control CRM + asistencia de captura en la pestaña Propuesta; prefill de project y
  cost_center en la Sales Order creada desde la propuesta.
- `fix(economic)` — el motor DISTRIBUYE el importe contractual (ADR-0028); `fix(profitability)` — la
  Rentabilidad consume `get_economic_evaluation` como fuente común (reconcilia con el motor);
  `fix(print)` — Rentabilidad Estimada: periodicidad real, moneda homologada y layout de sensibilidad;
  `fix(cost)` — el costo externo honra la lista de compra predeterminada del Item por Company.
- **ADRs 0027–0031** incluidos en la rama.
- **Suite completa verde (894, 1 skip)** en el sitio de pruebas; ruff limpio; gate de datos de cliente OK.
- Bump `0.37.0 → 0.38.0` (MINOR) + CONTINUITY.

### Pendiente inmediato
1. `/ship pr` → push + PR a `version-16` con el bump 0.38.0 (autorizado).
2. **CI** valida.
3. **El merge lo hace el usuario** tras CI verde (nunca Claude).
4. Tras merge: `/sync-check` + `/ship release` (tag/Release v0.38.0) + limpieza de rama.

## Decisiones vigentes
- **Un solo motor económico**, sin versiones v1/v2: la Quotation lleva el valor contractual completo y el
  motor lo distribuye (no multiplica). No se autorizan Custom Fields nuevos para este modelo.
- El Print Format privado del cliente (`print_format/licenciamiento_microsoft/`) queda **untracked**: no se
  publica en el repo.
- **Sanitización del historial público de GitHub (nombre de cliente en commits históricos) POSPUESTA** como
  actividad independiente; no forma parte de este PR. Los 16 commits nuevos están limpios (gate verde) y sus
  mensajes se reescribieron localmente para no citar hostnames internos.

## Información faltante / riesgos
- La periodicidad económica depende de metadata del Item (`proposal_economic_behavior`), que puebla el
  adaptador Microsoft de `acti_customs`; SKUs sin esa metadata se evalúan como `one_time` (dato de catálogo,
  no defecto de esta rama).
- Pendiente (fuera de este PR): sanitización del historial público, y evaluación de propuestas históricas/de
  producción afectadas por el cambio de modelo contractual.

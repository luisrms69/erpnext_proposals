# ADR-0027: El esfuerzo de las tareas operativas entra en la evaluación económica (lógica compartida)

**Fecha:** 2026-12-01
**Status:** Cerrado — vigente. Extiende [ADR-0025](0025-generacion-project-tasks-por-item.md) (no lo revierte).
**Rama:** feat/nce-saas-lifecycle → version-16

---

## Contexto

Por ADR-0025, cada ocurrencia de Item **vendido sin alcance ejecutable propio** genera, al crear el Project,
**una** Task operativa «Entregar — <item>». Esa decisión vivía **solo dentro** del materializador
(`_materialize_scope_into_project`, `project.py`): la actividad se **sintetizaba e insertaba** en el mismo
bucle. La **evaluación económica** (`economic_calendar.py`) solo leía `quotation_scope_items`, por lo que
**ese trabajo operativo no aparecía en la Rentabilidad Estimada** (defecto estructural: Project generaba
actividades ejecutables que la evaluación no contemplaba).

El requisito del negocio: **toda actividad ejecutable que el mecanismo determine generar en Project debe
tener su contraparte en la evaluación económica**, de forma **genérica** (licencias, hardware, consultoría,
bolsas de horas, servicios recurrentes, propuestas mixtas), **sin** condiciones por producto, fabricante o
Item Group, **sin omisiones ni duplicidades**.

## Decisión

Se **extrae** la lógica que determina las actividades operativas a una función **pura de solo lectura**,
`operative_occurrences(quotation)` (en `project.py`), **consumida por igual** por:

- la **generación de Project** (`_materialize_scope_into_project` itera la función y crea las Tasks — **mismo
  output que antes**: subject, padre, 0 h, idempotencia); y
- la **evaluación económica** (`_scope_effort` añade una fila de esfuerzo por cada actividad operativa).

Es **una sola definición** para ambos fines (no un mecanismo paralelo). El criterio es **estructural y
genérico**: ocurrencia `source_type == "sold"` cuyo `source_row` **no** tiene ninguna fila de alcance
ejecutable (`include_in_proposal` o `is_internal_cost_task`). No se consulta producto, fabricante ni grupo.

**Alcance de esta decisión (acotado):**

- Las actividades operativas se presentan con **horas y costo 0** (`rate_source="operativa"` → **0 legítimo**,
  no un costo DESCONOCIDO: el QC `effort_without_rate` no las marca). Su **parametrización** (horas/perfil) y
  su **congelamiento** (snapshot) quedan **fuera de este ADR** (trabajo posterior).
- Al ser 0 h / 0 costo, **no alteran** TCV, costo de labor, calendario ni la reconciliación: es un cambio de
  **visibilidad** en el listado de Mano de obra.
- **No** se crean Scope Items, Items, DocTypes, campos personalizados, tablas de configuración ni registros.
- **Contenedor vs. ejecutable:** las Task padre-Item (`is_group=1`) siguen sin esfuerzo; solo las ejecutables
  (hijas de scope y operativas) lo tienen. Sin doble conteo: una ocurrencia con alcance ejecutable **no**
  genera operativa.

## Consecuencias

- La Rentabilidad Estimada lista **todo** el trabajo operativo que el Project materializará, con costo 0
  mientras no se parametrice — con la **misma fuente** que genera las Tasks (consistencia garantizada por
  construcción: ambos consumen `operative_occurrences`).
- **Genérico y verificado** para one_time (consultoría/licencia), recurring (servicio/bolsa) e
  infrastructure (hardware/CAPEX), y propuestas mixtas (ver pruebas).
- Dependencia de `source_row`: una fila de alcance se asocia a su ocurrencia por `source_row` (lo fija el
  guardado, igual que hoy); una ocurrencia vendida sin alcance ejecutable asociado genera su operativa.

## Pruebas

`tests/test_economic_calendar.py`: `test_operative_occurrences_sold_without_scope_in_evaluation`,
`test_operative_not_duplicated_when_item_has_scope`,
`test_operative_generic_across_product_and_service_types` (one_time/recurring/infrastructure + mixta),
`test_operative_parity_evaluation_matches_project_generation`. Materialización sin regresión
(`test_project_task_integration`, `test_scope_fallbacks`). Suite completa 883 OK.

## Alternativas descartadas

- **Llamar la función de generación desde la evaluación:** imposible — escribe Project/Tasks y hace commit,
  exige un Project ya creado y solo corre al Ganar; la evaluación es de solo lectura, en Borrador/Revisión,
  antes del Project.
- **Snapshot del esfuerzo operativo ahora:** diferido. Exigiría persistir horas/perfil por ocurrencia; con
  0 h no hay dependencia de Proposal Settings que congelar, así que no se requiere por ahora.

## Referencias

- Extiende: [ADR-0025](0025-generacion-project-tasks-por-item.md). Relacionados:
  [ADR-0026](0026-eliminacion-abastecimiento-en-propuesta.md), [ADR-0018](0018-evaluacion-economica-por-periodos.md).

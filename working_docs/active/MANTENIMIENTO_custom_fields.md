# Mantenimiento de Custom Fields — erpnext_proposals

**Fecha:** 2026-12-02 · **Prefijo de app (Regla 6 política global):** **`proposal_`**
Todo Custom Field/Property Setter **nuevo** sobre DocType nativo/compartido DEBE llevar `proposal_`.
Este documento registra la **deuda histórica** y su **regularización futura** (no se renombra/elimina aún).

## A. Custom Fields existentes SIN prefijo `proposal_` (deuda documentada — no renombrar aún)

| DocType.fieldname | Tipo | Función | Riesgo de colisión |
|---|---|---|---|
| `Quotation.quotation_scope_items` | Table → Quotation Scope Item | tabla de alcance contratado | Medio (nombre semigenérico; 44 archivos lo usan → renombrado muy costoso) |
| `Quotation.required_items` | Table → Proposal Required Item | items requeridos (fuente de costo) | **Alto** (genérico; ERPNext podría introducirlo) |
| `Quotation.previous_proposal` | Link → Quotation | versionado: propuesta anterior | Bajo-medio |
| `Quotation.superseded_by_proposal` | Link → Quotation | versionado: reemplazada por | Bajo-medio |
| `Task.source_quotation` | Link → Quotation | trazar Task → Quotation origen | **Alto** (genérico; Task compartido con pmo/hrms) |
| `Task.source_quotation_item_row` | Data | trazar Task → fila de Item | Medio |
| `Task.source_quotation_scope_item` | Data | trazar Task → Scope Item | Medio |
| `File.is_proposal_official_document` | Check | marca PDF oficial de propuesta | Bajo (lleva "proposal") |

Todos están **en uso** (sin campos muertos). No se renombran por el alto costo (patch de renombrado +
migración de datos + actualización masiva de código + fixtures + tests). **Regla:** campos **nuevos**
deben cumplir `proposal_`.

## B. Custom Fields huérfanos (instalados, YA NO declarados en fixtures)

| Campo | Origen | Datos residuales | Código actual |
|---|---|---|---|
| `Item.proposal_skip_procurement` | Creado **fuera de fixtures** (dev, era issue #79 procurement); su lógica se **eliminó en ADR-0026** (#84). Nunca estuvo en `custom_field.json`. | **2 registros con dato en sitio de desarrollo primario**; 0 en sitio de desarrollo secundario | 0 (sin lógica que lo lea) |
| `Quotation.proposal_financing_term_months` | Fue campo; **retirado deliberadamente** de fixtures (con test guardián `test_economic_calendar.py:1973` `assertNotIn`). | **1 registro con dato en sitio de desarrollo primario**; ausente en sitio de desarrollo secundario | solo el test que verifica su ausencia en fixtures |

Los fixtures **no borran** campos retirados → quedan instalados con datos.

## C. Regularización futura (requiere autorización explícita, patch idempotente)

1. **Huérfanos:** eliminar `Item.proposal_skip_procurement` y `Quotation.proposal_financing_term_months` con un patch idempotente que, **antes** de borrar el Custom Field, decida el destino del **dato residual** (2 y 1 registros respectivamente en sitio de desarrollo primario): migrar o descartar con registro. No borrar sin resolver el dato.
2. **Naming de alto riesgo:** evaluar renombrar `Quotation.required_items` y `Task.source_quotation*` a `proposal_*` (patch de rename + migración de datos + actualización de código/tests). Postergado por costo; mitigado mientras tanto por ser deuda conocida.
3. **Drift de despliegue:** mantener los sitios alineados con `bench migrate` tras cambios de fixtures (sitio de desarrollo primario se alineó 2026-12-02; los 9 campos pendientes quedaron instalados).

## D. Campos nuevos de este ciclo (cumplen la Regla 6)

- `Subscription.proposal_project` (Link → Project) y `Subscription.proposal_quotation` (Link → Quotation) — prefijo correcto, sin colisión con DocFields estándar de Subscription (verificado). Trazabilidad recurrente (ADR-0029).

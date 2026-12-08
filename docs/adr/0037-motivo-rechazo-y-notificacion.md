# ADR-0037 — Motivo de rechazo obligatorio y notificación al autor

## Estado
Aceptada — 2026-12-07.

## Contexto

Al rechazar una propuesta (workflow «Propuesta Comercial»: `Rechazar` desde *En Revisión* y `Rechazar por
Cliente` desde *Enviada al Cliente*) se requiere: capturar el **motivo obligatorio** en ese momento;
**inmutabilidad** del motivo tras el rechazo; que el autor de la nueva versión **consulte** el motivo y
documente los cambios; **historial** de todos los rechazos; **atomicidad** motivo↔transición; y **notificar
al autor (owner)** por Email + notificación nativa. Sin campos nuevos, reutilizando mecanismos nativos.

## Decisión

### Reutilización del campo (sin perder ni re-significar historia)
Se reutiliza el campo existente **`proposal_revision_reason`** como **«motivo de rechazo de ESTA versión»**,
capturado **al Rechazar** en el doc rechazado. Está en `_EXCLUDE` del versionado → **cada versión conserva
su propio motivo**; la cadena `previous_proposal`/`superseded_by_proposal` enlaza el historial. **No se
relabela** (se mantiene «Motivo de revisión») ni se migran valores legacy → no se re-atribuye significado a
registros existentes (los legacy conservaron su valor puesto al crear). Se pone `read_only=1` (captura solo
programática). `proposal_revision_summary` sigue editable para que el autor documente los cambios.

### Captura obligatoria y atómica
- **`reject_proposal(quotation, reason, action)`** (whitelisted): valida `reason` (obligatorio) y `action`
  (`Rechazar`/`Rechazar por Cliente`); escribe el motivo con `frappe.db.set_value(update_modified=False)`
  (sortea la restricción de documento *submitted*, mismo patrón que `_fill_traceability`) y **aplica la
  transición** (`apply_workflow`) en la **misma transacción** → si la transición falla, el motivo se revierte.
- **JS `before_workflow_action`** (JS-only en v16): intercepta las acciones de rechazo, descongela la
  pantalla (Frappe congela antes del trigger y solo descongela al aplicar la transición nativa), pide el
  motivo (`frappe.prompt`, obligatorio) y llama a `reject_proposal`; devuelve una promesa pendiente para
  **no** disparar además la transición nativa.
- **Guard server-side** en `on_quotation_validate_workflow`: toda transición `→ Rechazada` exige
  `proposal_revision_reason` no vacío → `frappe.throw` (fail-closed, cubre API u otras vías).

### Inmutabilidad (desde servidor)
El doc rechazado queda *submitted* (`docstatus=1`) + `allow_on_submit=0` + `read_only=1`, y el motivo se
escribe **una sola vez**. Frappe bloquea server-side cualquier cambio posterior de un campo no
`allow_on_submit` en documento submitted.

### Nueva versión
`create_new_proposal_version` **ya no pide/fija** el motivo: la versión nueva nace con
`proposal_revision_reason` **vacío** (se llenará solo si ESTA versión se rechaza). El autor **consulta** el
motivo del rechazo anterior (display read-only de `previous_proposal.proposal_revision_reason`) y documenta
en `proposal_revision_summary`.

### Notificación nativa (al autor y a los asignados)
**Notification** (fixture) `Propuesta Rechazada - Autor`: `document_type=Quotation`, **event = Value Change**
de `workflow_state`, **`condition_type = "Python"`** con **condition** `doc.workflow_state == "Rechazada"`.
Destinatarios **nativos**: Recipient **Document Field `owner`** (autor) **+ `send_to_all_assignees = 1`**
(usuarios asignados, vía ToDo abiertos). Frappe deduplica los destinatarios con `set()`, así que quien sea
autor **y** asignado recibe **un solo** aviso. **channel Email + `send_system_notification=1`** (correo +
notificación en la campana). El asunto y el cuerpo (motivo `{{ doc.proposal_revision_reason }}` + enlace)
viven **inline en la propia Notification** (se evaluó un Email Template nativo independiente y se descartó
para no fragmentar la plantilla). Cada rechazo genera **un correo por destinatario** y **una System
Notification por usuario**, y **solo** al pasar a Rechazada.

> ⚠️ **`condition_type` es OBLIGATORIO en el fixture.** En `evaluate_alert` la condición solo se evalúa si
> `condition_type ∈ {Python, Filters}`; un fixture que define `condition` pero **omite `condition_type`**
> queda con `condition_type = null` y la condición **nunca** se aplica → la notificación dispara en CADA
> cambio de `workflow_state` (Borrador→En Revisión, →Rechazada, …). Defecto detectado y corregido (producía
> 2 correos por rechazo); la cura es fijar `condition_type: "Python"` en el fixture + `migrate` + `clear-cache`.

## Consecuencias
- Motivo obligatorio, inmutable y atómico con la transición; historial por versión; notificación al autor.
- Cero campos/DocTypes nuevos; se reutiliza `proposal_revision_reason`, el workflow y Notification nativos.

## Intervalo de correo (confirmado) y minimización
- El correo se encola en **Email Queue** y se envía con `frappe.email.queue.flush`, en el evento **`all`**
  del scheduler → **cada ~4 min** por defecto (`DEFAULT_SCHEDULER_TICK = 240s`, `frappe/utils/scheduler.py`).
- Para minimizar **sin tocar la config del bench**: la Notification incluye **System Notification**
  (instantánea, no pasa por la cola) → el autor ve el aviso al momento; el correo llega en el siguiente flush.

## Alternativas descartadas
- Campo nuevo para el motivo de rechazo: innecesario (el campo existe) y re-significaría o duplicaría.
- `frappe.sendmail(now=True)` para correo inmediato: deja de ser la Notification nativa (sender propio).
- Bajar `scheduler_tick_interval`: afecta a todo el bench (excluido por requerimiento).

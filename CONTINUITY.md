# CONTINUITY.md — erpnext_proposals

**Fecha:** 2026-12-08
**Rama activa:** `fix/proposal-group-label-hubspot` (base `upstream/version-16` = v0.40.0 → objetivo **v0.41.0**, MINOR)
**Tarea actual:** Cerrar el ciclo de desarrollo con PR a `version-16` (v0.41.0), antes de iniciar el «cotizador comercial integral».

---

## Recuperación rápida

Estoy cerrando un PR que agrupa 4 acuerdos funcionales + 2 docs sobre `upstream/version-16`:

- `87f89e7` fix — etiqueta del folio → «Folio de control HUBSPOT/CRM».
- `edd406e` feat (ADR-0035) — título comercial obligatorio, prellenado y editable (mecanismo genérico
  `proposal_title_classifiers`; la taxonomía la aporta acti_customs ADR-0007).
- `d39fd83` feat (ADR-0036) — resumen económico compacto en el formulario de Quotation.
- `eac8c7a` feat (ADR-0037) — motivo de rechazo obligatorio/atómico/inmutable + Notification nativa al
  autor (owner) **+ asignados** (`send_to_all_assignees`), Email + System Notification.
- `031415b` docs — ADR-0033 (investigación flaky UOM; regularización SUSPENDIDA).
- `6528e58` docs(usuario) — flujo de rechazo con motivo y aviso. `74db423` chore — bump v0.41.0.

Objetivo inmediato: autorizar en el gate `pr-ready` el **push + creación del PR** de erpnext_proposals,
y luego hacer lo mismo con **acti_customs** (v0.7.0).

Criterio de avance: PR abierto a `version-16` con CI en verde.

---

## Estado actual

### Ya cerrado
- Los 4 acuerdos implementados, validados en GUI (site de desarrollo) y commiteados.
- Suite completa en site de tests: **920 OK (1 skip)**. Linters OK. `mkdocs build --strict` OK.
- Notification de rechazo corregida: `condition_type=Python` (dispara solo al pasar a Rechazada) +
  owner + `send_to_all_assignees`, un aviso por destinatario/canal. Sin Email Template (mensaje inline).

### En progreso
- `/ship pr` erpnext_proposals: preparado hasta el gate `pr-ready` (sin push todavía).

### Pendiente inmediato
1. Autorizar push + PR de erpnext_proposals en el gate.
2. `/ship pr` de **acti_customs** (v0.7.0) — DESPUÉS de erpnext_proposals (ver orden de merge).
3. Merge (por `/ship merge`, lo hace el usuario): **erpnext_proposals ANTES que acti_customs**.

### No repetir
- No volver a usar Email Template para la notificación de rechazo (se evaluó y descartó).
- No asignar el mismo usuario como autor y asignado al validar (no distingue dedup de duplicado).
- No reintroducir el Print Format de Licenciamiento Microsoft en este PR (resguardado fuera del repo).

---

## Decisiones vigentes
- **Orden de merge:** erpnext_proposals (provee el consumidor `proposal_title_classifiers`, ADR-0035)
  debe mergearse **antes** que acti_customs (que registra un clasificador). Integración blanda: no rompe
  install/migrate; solo el efecto del título de Microsoft depende del orden.
- Notification distribuida por **fixture** (`condition_type` obligatorio o la condición se ignora).

---

## Archivos relevantes ahora

### Leer primero
- `docs/adr/0037-motivo-rechazo-y-notificacion.md`
- `erpnext_proposals/fixtures/notification.json`

### Probablemente editar
- (ninguno en este ciclo; el siguiente trabajo es el cotizador comercial integral)

### No tocar
- `version-16` (protegida). `erpnext_proposals/__init__.py` (versión ya en 0.41.0).

---

## Riesgos / cuidados
- El scheduler del site de desarrollo de validación quedó **deshabilitado** durante las pruebas de notificación (para no
  enviar correos); los correos de prueba quedaron `Not Sent`. Registros de prueba `SAL-QTN-2026-00092/93/94/95`
  y usuarios `qa-reject@example.com` / `qa-asignado@example.com` conservados.
- Print Format de Licenciamiento Microsoft **resguardado** en `/home/erpnext/resguardo/` (fuera del repo).

---

## Información faltante
- Definir si el Print Format de Licenciamiento Microsoft entra en su propio PR más adelante.

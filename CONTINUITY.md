# CONTINUITY.md — erpnext_proposals

**Fecha:** 2026-12-08
**Rama activa:** `docs/arquitectura-configurador-comercial` (base `upstream/version-16` = v0.41.0 → objetivo **v0.41.1**, PATCH)
**Tarea actual:** Cerrar el ciclo **documental** del ADR-0038 (arquitectura funcional del configurador comercial), antes de iniciar el diseño técnico.

---

## Recuperación rápida

PR **solo documental** sobre `upstream/version-16`:

- `docs/adr/0038-configurador-comercial-integral.md` — ADR **Aceptada** con la arquitectura **funcional**
  del configurador comercial (genérica, independiente de cualquier organización).
- `mkdocs.yml` — navegación: ADR-0038 + regularización de entradas faltantes ADR-0027..0037 (solo nav).
- `docs/CHANGELOG.md` — entrada del ADR-0038.
- `erpnext_proposals/__init__.py` — bump `0.41.0 → 0.41.1` (PATCH, docs).

Objetivo inmediato: autorizar en el gate `pr-ready` el **push + creación del PR**; el merge lo hace el
usuario (`/ship merge`); luego release v0.41.1.

Criterio de avance: PR abierto a `version-16` con CI en verde.

---

## Estado actual

### Ya cerrado
- Arquitectura **funcional** del configurador comercial consolidada y **aprobada** como ADR-0038.
- Correcciones aprobadas aplicadas: bolsas con seguimiento por **Timesheets** (sin Blanket Order como
  mecanismo); se retiró la estimación «90 %»; nav de ADR regularizado; estado **Aceptada**.
- `client-data-gate` **limpio** en todos los archivos versionables; `mkdocs build --strict` OK.

### En progreso
- `/ship pr` documental: preparado hasta el gate `pr-ready` (sin push).

### Pendiente inmediato
1. Autorizar push + PR del ADR-0038 (v0.41.1).
2. Merge (usuario, `/ship merge`) → sync + release v0.41.1.
3. **Después del cierre documental:** iniciar el **diseño técnico** del configurador (perfiles, columnas,
   resolución, escalamiento de cantidades, continuidad a OV/OC) — **aún no iniciado**.

### No repetir
- **No** incluir información de ninguna organización/cliente en documentación versionada (arquitectura
  genérica). Aplicar `client-data-gate` antes de versionar.

---

## Decisiones vigentes
- La arquitectura del configurador es **genérica**; las integraciones especializadas se conectan por un
  **mecanismo de extensión** (sin acoplar a apps privadas ni organizaciones).
- La continuidad a **OV/OC** (compras, inventarios, series, fiscal) es **requisito pendiente de diseño**,
  no una solución resuelta por tener Buying nativo.

---

## Archivos relevantes ahora

### Leer primero
- `docs/adr/0038-configurador-comercial-integral.md`

### No tocar
- `version-16` (protegida). Código operativo / DocTypes / fixtures (el diseño técnico es posterior).

---

## Riesgos / cuidados
- Mantener la arquitectura **independiente de cliente** en toda la documentación.
- El escalamiento de cantidades (fijo/proporcional/particular) es el único elemento conceptual nuevo a
  diseñar con cuidado en la etapa técnica.

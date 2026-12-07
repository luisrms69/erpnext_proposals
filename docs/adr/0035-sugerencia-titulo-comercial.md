# ADR-0035 — Sugerencia de título comercial de la propuesta

## Estado
Aceptada — 2026-12-07.

## Contexto

`proposal_title` (Data, Custom Field propio en Quotation) era opcional y sin lógica. Se requiere que el
título sea **obligatorio, prellenado y completamente editable**, con una **sugerencia comercial en lenguaje
natural** derivada de los productos/servicios o la plantilla, **sin crear campos nuevos, DocTypes ni un
mecanismo de clasificación nuevo** — aprovechando la clasificación existente (Item Group / Proposal Template).

Los títulos objetivo (del cliente): licenciamiento Microsoft, licenciamiento de software, consultoría,
servicios profesionales, bolsa de horas, infraestructura tecnológica, suministro de equipos, y el genérico
«Propuesta comercial». Pero la **taxonomía** que mapea Item Groups → título es **específica del cliente**;
`erpnext_proposals` es genérico y no debe conocerla.

## Decisión

**Mecanismo genérico en `erpnext_proposals` + taxonomía en la app cliente (Opción II).**

1. **Campo:** `proposal_title` pasa a `reqd=1` (su propio Custom Field; obligatoriedad expresamente
   autorizada). Como se prellena, la obligatoriedad no estorba. Data → totalmente editable.

2. **Hook extensible `proposal_title_classifiers`** (lista de dotted-paths, declarada en `hooks.py`). Cada
   clasificador recibe `(item_groups: list, template: str | None)` y devuelve
   `{"item_titles": [str, ...], "template_title": str | None}`. `erpnext_proposals` **no** aporta taxonomía;
   otras apps (p. ej. `acti_customs`) registran la suya.

3. **Resolutor `suggest_proposal_title(doc)`** (lógica pura) agrega el resultado de los clasificadores:
   - artículos que clasifican a **una** categoría → ese título;
   - artículos que clasifican a **varias** (mixto) → `PROPOSAL_TITLE_FALLBACK = "Propuesta comercial"`
     (**sin prioridad especial** para ninguna categoría);
   - hay artículos pero **ninguno** clasifica → fallback;
   - **sin artículos**: la **plantilla** como respaldo (si clasifica → su título; si no, fallback);
   - **sin artículos ni plantilla** → `None` (no se prellena; evita el genérico prematuro).

4. **Prellenado visible (JS) + respaldo server-side.** `quotation.js` prellena `proposal_title` durante la
   captura (al cambiar plantilla / artículos) con **set-if-empty-o-auto**: nunca pisa un título
   capturado/editado por el usuario (se rastrea el último valor auto-sugerido). `_seed_proposal_title(doc)`
   en `validate` es el respaldo (cubre alta por API/integraciones), también set-if-empty. Wrapper
   whitelisted `suggest_proposal_title_for_form` para la Quotation nueva/sin guardar.

## Consecuencias
- Títulos comerciales consistentes y en lenguaje natural, sin tecnicismos.
- `erpnext_proposals` permanece **agnóstico del catálogo**; la taxonomía vive en la app cliente.
- Sin campos nuevos (solo `reqd` en el campo existente), sin DocTypes, sin clasificación nueva (reutiliza
  Item Group + Proposal Template).

## Alternativas descartadas
- Tabla de mapeo embebida en `erpnext_proposals`: acoplaría la app genérica a la taxonomía del cliente.
- Campo/DocType de "tipo de propuesta": prohibido por alcance (sin campos/DocTypes nuevos).

## Nota de implementación
La taxonomía concreta (Item Groups del cliente → los 8 títulos, con resolución por ancestros del árbol de
Item Groups) se implementa en `acti_customs` como clasificador registrado en el hook.

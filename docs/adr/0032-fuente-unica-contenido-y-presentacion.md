# ADR-0032 — Fuente única de contenido y separación de presentación

## Estado
Aceptada — 2026-12-03.

## Contexto

El contenido narrativo de una propuesta se **materializa** desde el Proposal Template a la child table
`Quotation.proposal_sections` (DocType `Proposal Quotation Section`) y se edita en la pestaña **"Contenido
de propuesta"**. El helper `get_sections_snapshot(doc)` (expuesto como método Jinja) es el resolutor
canónico: lee las filas materializadas y, solo para documentos históricos sin filas, cae al JSON legacy
`proposal_sections_snapshot`.

Se detectó una **inconsistencia de arquitectura**: la pestaña "Vista previa" (JS) leía `proposal_sections`,
pero varios Print Formats leían el campo legacy `proposal_sections_snapshot` (que el flujo nuevo ya **no
escribe**) y, al estar vacío, caían a **consultar el Proposal Template vivo**. Resultado: las ediciones y
eliminaciones del usuario no aparecían en el PDF, el Preview y el PDF divergían, y el PDF "oficial" no era
realmente inmutable (releía el Template vivo).

## Decisión

1. **Fuente única de contenido.** `proposal_sections` es la fuente del contenido particular de cada
   propuesta. **Todos** los Print Formats de propuesta obtienen la narrativa de `get_sections_snapshot(doc)`
   y **nunca** consultan el Proposal Template vivo en render. El Template solo **inicializa/regenera** las
   filas. Preview, PDF borrador y PDF oficial usan la **misma** fuente.

2. **`page_break_before` por sección.** Se añade `page_break_before` (Check) al DocType propio
   `Proposal Quotation Section` (no es Custom Field sobre DocType nativo). Se materializa desde
   `Proposal Template Section.page_break_before`, es editable por propuesta, y `get_sections_snapshot` lo
   expone. El Print Format respeta el salto de página sin releer el Template.

3. **Cambio de Proposal Template (no silencioso).** Inicialización automática solo cuando no hay contenido
   que perder (documento nuevo o primera asignación con tabla vacía). Si el Template **cambia** y ya hay
   contenido, la UI **confirma**: aceptar → `regenerate_sections_from_template` (reemplazo total, `force`);
   cancelar → se revierte el Template anterior y se conserva el contenido. Un guardado normal **nunca**
   repuebla.

4. **Eliminación respetada (incluida total).** Al no repoblar en guardados normales, eliminar secciones
   —incluso todas— se respeta; con tabla vacía `get_sections_snapshot` es fail-closed y el PF muestra la
   advertencia, sin regenerar.

5. **El Print Format solo controla la presentación.** Cambiar el Print Format no altera `proposal_sections`.

6. **Inmutabilidad histórica.** Un Print Format usado por una propuesta **formalizada** es inmutable
   (`print_format_protection`, ADR-0011). Para evolucionarlo se crea un PF **nuevo**, se reapunta el
   Proposal Template y se **deshabilita** el anterior. El documento oficial histórico se conserva como
   **PDF adjunto congelado** (`is_proposal_official_document`); su reimpresión sirve ese adjunto y **no**
   re-renderiza el PF deshabilitado. Deshabilitar el PF anterior **no** impide la reimpresión.

7. **`proposal_sections_snapshot`** queda exclusivamente como **compatibilidad histórica** dentro de
   `get_sections_snapshot` (fallback para documentos sin filas). Ningún Print Format lo lee directamente.

## Aplicación a formatos privados de cliente

Los Print Formats privados se gestionan **fuera de este repo público**, en el pack versionado del cliente
(se actualiza su fuente y su versión). El procedimiento es genérico:

- **PF no histórico:** se migra **en sitio** a `get_sections_snapshot` (los que iteran las secciones de
  forma dinámica honran edición, eliminación y orden, y respetan `page_break_before`).
- **PF histórico** (usado por propuestas formalizadas): **no se modifica** (guard `print_format_protection`).
  Se crea una **versión nueva** con el mismo diseño + la nueva arquitectura, se **reapunta** el Proposal
  Template a la versión nueva y se **deshabilita** la anterior. Las propuestas formalizadas conservan el PF
  anterior y su PDF oficial adjunto (reimpresión = adjunto congelado).

## Limitación conocida

Un Print Format puede replicar un documento de referencia con un layout **indexado por título** y
encabezados **fijos** (p. ej. `sbt[title]`). En ese caso la **edición** del contenido sí se refleja (viene
del snapshot), pero la **eliminación/reordenamiento** de secciones no se refleja por completo (el encabezado
fijo permanece). Un Print Format que itera las secciones de forma **dinámica** honra eliminación y orden.
Homogeneizar un formato de layout fijo a uno dinámico es trabajo futuro, fuera del alcance de "conservar el
diseño del formato previo".

## Consecuencias

- Preview, PDF borrador y PDF oficial coherentes y deterministas; el oficial depende de las filas congeladas
  por `docstatus`, no del Template vivo.
- Sin nuevos Custom Fields sobre DocTypes nativos; sin cambios al motor económico.
- La evolución de formatos históricos sigue el patrón nuevo-PF + reapuntar + deshabilitar, preservando los
  documentos oficiales ya emitidos.

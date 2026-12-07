# ADR-0034 — Sincronización selectiva desde catálogo

## Estado
Aceptada — 2026-12-06. Enmienda la parte de resync de [ADR-0022](0022-materializacion-secciones-quotation.md)
y reconcilia [ADR-0003](0003-sincronizacion-alcance-catalogo.md).

## Contexto

La acción explícita **"Sincronizar alcance desde catálogo"** (`resync_scope_from_catalog`, solo en Borrador)
reaplicaba el catálogo **en bloque** con `force=True`: refrescaba a la vez alcance/actividades, tarifas
laborales, **costos externos** y comportamiento económico, en TODAS las filas. ADR-0022 lo definió así
explícitamente ("reemplaza por completo … sin merge, diff ni preservación selectiva").

Esto produjo dos problemas verificados:

1. **El mensaje de confirmación mentía.** Listaba «Tarifas y costos propios de la cotización» bajo *"Se
   conservará"*, cuando el resync los **sobrescribía**; y no mencionaba las condiciones económicas. El texto
   reflejaba el comportamiento original de ADR-0003 (que sí preservaba costos) y quedó obsoleto cuando
   ADR-0022 cambió el resync a reemplazar también la economía.

2. **No había forma de refrescar el alcance sin pisar los costos.** El resync era la única vía de
   sobrescritura de costos materializados (ninguna ruta automática —guardado, versión, submit, workflow,
   PDF, reporte, scheduler— los toca; verificado). Pero refrescar actividades obligaba a resetear también
   los costos. Esto bloqueaba el patrón de **costo ajustado por proveedor alternativo** del cotizador
   Microsoft, que necesita asignar un costo propio sin que un resync de alcance lo borre silenciosamente.

## Decisión

1. **Resync por dimensiones seleccionables.** `resync_scope_from_catalog(quotation_name, dimensions=None)`
   acepta cuatro banderas booleanas independientes; las dimensiones **no seleccionadas se PRESERVAN**
   (mismo mecanismo idempotente del guardado normal):

   | Dimensión | Materializa | Default |
   |---|---|---|
   | `scope` | filas de alcance (update/remove, **no add**) + contenido editorial de Items (`_copy_item_proposal_fields`) | ✅ |
   | `rates` | tarifas laborales (`_materialize_costing_rates`) | ✅ |
   | `costs` | costos externos `proposal_frozen_cost_*` (`_materialize_item_costs`) | **☐ OFF** |
   | `behavior` | condiciones económicas (`_materialize_economic_behavior`) | ✅ |

   `costs` viene **desmarcado por defecto**: un resync nunca sobrescribe costos ya materializados salvo que
   el usuario lo elija explícitamente. Marcar `costs` = **"resetear al costo vigente del catálogo"**.

2. **Mecanismo reutilizado.** `_materialize_economics` pasa a aceptar banderas por dimensión
   (`rates`/`costs`/`behavior`), cada una enrutada al `force` de su sub-materializador existente. Cuando una
   bandera es `None` cae a `force` → **retrocompatibilidad total**: el `validate` sigue llamando
   `_materialize_economics(doc)` (todo preserva) sin cambios de comportamiento. No se crean DocTypes ni
   Custom Fields.

3. **Mensaje de confirmación corregido.** El aviso fijo se reemplaza por un diálogo con **una casilla por
   dimensión** (costos desmarcada), que declara con exactitud qué reemplaza cada opción y advierte que
   marcar "Costos externos" descarta los ajustes de costo propios. Se elimina la afirmación falsa de que
   tarifas y costos "se conservan".

4. **Inmutabilidad intacta.** El resync sigue siendo **solo Borrador** (`docstatus=0` + estado "Borrador" +
   template + `check_permission("write")`). La inmutabilidad de documentos formalizados (`docstatus=1`) no
   cambia. Ninguna ruta automática sobrescribe costos (contrato reforzado por pruebas).

## Consecuencias

- **Reconciliación con ADR-0003:** el resync vuelve a preservar costos por defecto (intención original de
  ADR-0003), ahora de forma explícita y bajo control del usuario.
- **Enmienda a ADR-0022:** el principio "reemplazo total sin preservación selectiva" queda sustituido por
  "reaplicación selectiva por dimensión". El resto de ADR-0022 (materialización en Borrador, narrativa fuera
  del resync, inmutabilidad por `docstatus`) sigue vigente.
- **Habilita el ajuste de costo del cotizador (Fase 2, acti_customs)** sin Custom Fields: el costo ajustado
  se asigna a los campos `proposal_frozen_cost_*` existentes y sobrevive al resync mientras el usuario no
  marque "Costos externos".

## Trade-off aceptado

El resync **no persiste** una regla de incremento: no hay porcentaje almacenado por línea. Por tanto, si el
usuario marca "Costos externos", el costo se resetea al catálogo y un eventual ajuste debe **re-aplicarse
re-cotizando**. Es la semántica deseada ("sincronizar costos = traer el costo del catálogo"); registrar la
regla de incremento exigiría campos nuevos y queda fuera de alcance por decisión.

## Alternativas descartadas

- **Mantener el resync en bloque y solo corregir el mensaje:** honesto, pero seguía obligando a elegir entre
  refrescar alcance o conservar costos; no habilita el ajuste del cotizador.
- **Campo declarativo (check + %) en Quotation Item:** permitiría re-aplicar el incremento incluso tras
  sincronizar costos, pero introduce Custom Fields sobre un DocType nativo (política de autorización previa)
  y fue descartado por decisión de diseño (reuso y simplicidad).

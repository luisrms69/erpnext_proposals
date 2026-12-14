# ADR-0038 — Configurador comercial integral

## Estado

**Aceptada — 2026-12-08.** Consolida la arquitectura **funcional** del configurador comercial y orienta el
diseño técnico posterior. Arquitectura **genérica e independiente de cualquier organización**; aplicable a
cualquier instalación de erpnext_proposals. **No** diseña campos, DocTypes ni APIs.

## Contexto

En instalaciones con portafolio comercial heterogéneo (productos de terceros, licenciamiento,
suscripciones, infraestructura, consultoría, servicios profesionales y bolsas de horas), **configurar una
propuesta resulta hoy demasiado complejo** para el perfil comercial, aun cuando el motor económico,
financiero y operativo de Proposals es potente. La prioridad es la **experiencia de usuario** y el
**mínimo desarrollo**, reutilizando lo existente.

**Referencia de UX** (patrón habitual de "cotizadores rápidos", sin dependencia de ninguna herramienta ni
organización): captura **tabular** de productos (fabricante · descripción · SKU/número de parte · cantidad
· costo · margen % · precio · importe), **margen global con override por renglón**, **indicadores
económicos internos**, y una sección narrativa de servicios. Costo/margen son internos; el documento al
cliente muestra solo precio de venta.

## Decisión

### 1. Navegación y catálogo
- **Navegación comercial = jerarquía nativa de Item Groups** (sin catálogos ni clasificaciones paralelas),
  con **raíz comercial configurable por Company**; se presentan solo Items **activos y de venta**.
- **Items maestros existentes como identidad** comercial/contable/fiscal. **No** se crean Items por
  producto particular ni se modifican los maestros compartidos.
- **Scope Items maestros = biblioteca reutilizable**; la **configuración particular** vive como **snapshot
  por documento** (filas hijas), no como registros maestros nuevos. *(Reúsa la relación N:M Item↔Scope,
  ADR-0016.)*

### 2. Perfiles de captura (conjunto acotado)
Cinco perfiles, **resueltos automáticamente** por herencia **Item → Item Group → Company** (el vendedor no
elige modalidad, plantilla ni estructura):

| Perfil | Cubre | Mecanismo |
|---|---|---|
| **Producto** | equipos, componentes/refacciones, licenciamiento de terceros, suscripciones | **tabla nativa** |
| **Servicio profesional** | consultoría, implementación, servicios administrados con actividades, capacitación | **diálogo** |
| **Bolsa de horas** | bolsas de soporte/horas; staffing (tratamiento operativo propio) | **diálogo** |
| **Integración de catálogo externo** | catálogos especializados de fabricantes (p. ej. suscripciones con catálogo propio) | **componente de integración por mecanismo de extensión genérico** |
| **Convencional** | artículos sin configuración particular | **línea simple** |

- **Perfil ≠ comportamiento económico:** un mismo perfil atiende artículos `one_time` y `recurring`; la
  recurrencia/compromiso/distribución la resuelven las **reglas económicas** por Item/Item Group, no el
  perfil.
- **Integraciones especializadas** se conectan por un **mecanismo de extensión genérico** (hook de
  perfil/clasificador), **sin acoplar erpnext_proposals a ninguna app específica ni organización**
  (coherente con la separación app-genérica / personalización-privada, **ADR-0006**).

### 3. Mecanismos de captura
- **Producto (alternativa preferente, sujeta a validación visual/ergonómica — NO irreversible):** captura
  **directa en la tabla nativa de Items**, con **sesión** (familia + proveedor + moneda + margen global
  fijados una vez; selector de Item pre-filtrado por familia) y **override por fila**; **columnas
  primarias inline** y **secundarias en el detalle de fila**; captura **múltiple e incremental** con
  **rentabilidad en vivo** (reúsa el resumen económico, **ADR-0036**). Si la validación lo exige, se
  evaluarán alternativas de bajo esfuerzo antes de una interfaz personalizada.
- **Servicio / Bolsa:** diálogos que escriben el renglón + sus hijas.
- **Integración de catálogo externo:** componente conectado por el mecanismo de extensión.
- **Propuestas mixtas:** N renglones con perfiles distintos conviven en las mismas tablas; la economía se
  agrega.

### 4. Configuración particular por documento, edición y resync
- La **tabla y el configurador operan sobre los mismos renglones e hijas** — **una sola fuente de verdad**
  (coherente con **ADR-0032**). **Acción por artículo** para editar su configuración (en productos, la
  propia tabla).
- **Editar la configuración particular ≠ resincronizar desde catálogo** (operaciones distintas): editar
  cambia valores **propios** de la operación (se preservan); **resync** adopta valores del catálogo/reglas
  y **puede pisar** lo particular en las dimensiones elegidas — **explícito, por dimensión, en Borrador,
  con costos desmarcados por defecto** (reúsa **ADR-0034**).
- **Independencia y versionamiento:** snapshot congelado por documento + cadena de versiones (**ADR-0021**).

### 5. Comportamiento de cantidades
Cada componente se clasifica en **fijo**, **proporcional** o **particular (requiere revisión)**:
- **Fijo:** independiente de la cantidad (p. ej. coordinación/PMO, setup único).
- **Proporcional:** se calcula **siempre a partir de su cantidad u horas base** — **sin multiplicaciones
  acumulativas** (se recalcula desde la base).
- **Particular:** estimación de criterio del vendedor; **se conserva** y se **señala para revisión** al
  cambiar la cantidad comercializada (no se auto-escala ni se pisa).
- **Compatibilidad:** el comportamiento actual (alcance **fijo por fila**; la cantidad **no** multiplica)
  se conserva como **predeterminado**. Es una extensión del modelo económico (atributo de componente +
  regla de recálculo), **no** un motor de cálculo nuevo.

### 6. Orígenes de costo (un costo, un origen)
Tres orígenes, **cada componente en uno solo**:
1. **Costo externo directo del artículo vendido** → costo congelado del renglón (`proposal_frozen_cost_*`).
2. **Costos externos adicionales estimados** (servicios externos, equipos de terceros, licencias y otros
   componentes del servicio, que **no** corresponden al Item vendido) → **Required Items** (**ADR-0017**).
3. **Costos de ejecución / mano de obra** → **Quotation Scope Items** (perfiles/horas × Cost Matrix).

El motor de rentabilidad ya **suma los tres sin solaparse**; el configurador debe **enrutar cada costo a
un solo portador**. **Estimación ≠ adquisición efectiva:** Required Items es estimación en la propuesta; la
compra efectiva es **Buying nativo** (**ADR-0026**, **ADR-0031**) — no se reconstruye en la propuesta.

- **Bolsas de horas:** se distinguen **horas comercializadas** (lo vendido: cantidad y tarifa → valor
  contractual, base comercial/facturable) de **horas estimadas de ejecución** (composición de perfiles,
  base de costo). No tienen por qué coincidir; mezclarlas distorsiona rentabilidad y seguimiento. El
  **seguimiento del consumo** se realiza mediante **Timesheets**.

### 7. Reutilización futura (requisito arquitectónico)
El configurador deberá reutilizarse desde **Órdenes de Venta y de Compra**, **incluso sin Quotation
previa** (orquestación *document-agnostic*; la resolución perfil+reglas depende de Item/Item Group, no de
Quotation). El diseño de ese desacoplamiento es posterior.

## Consecuencias

**Ventajas:** **máximo aprovechamiento de las capacidades existentes** (perfiles vía reglas, N:M alcance,
Required Items, Cost Matrix, resumen económico, versionamiento); UX de captura simple (productos sin
diálogo); independencia nativa por snapshot; propuesta mixta sin estructuras paralelas; continuidad
comercial por el Item nativo.

**Limitaciones / compromisos:**
- El perfil de captura debe mantenerse **acotado** (un enum + pistas); la riqueza viene de las **reglas de
  datos**, no de la UI — para no derivar en un motor de formularios.
- La **tabla nativa** impone límites de columnas → split primarias/secundarias y validación visual
  pendiente; la decisión es **reversible**.
- El **escalamiento de cantidades** (fijo/proporcional/particular) es el único elemento conceptual que la
  arquitectura actual no cubre y debe diseñarse con cuidado.
- La **continuidad a compras/OC** es un **requisito, no una solución** (ver sección siguiente).

## Alternativas descartadas

- **Crear Items particulares por producto:** multiplica registros maestros nativos con impacto contable/
  fiscal/operativo; obligaría a Finanzas a gestionar maestros por operación. Descartada: la identidad
  particular vive en el renglón + hijas, no en nuevos Items.
- **Crear Scope Items maestros por operación:** reintroduce el problema del **registro compartido mutable**
  (afecta otras operaciones/borradores) y **prolifera** el catálogo. Descartada: lo particular = filas
  hijas por documento; los maestros son solo **biblioteca** reutilizable.
- **Catálogo comercial paralelo:** duplica y desincroniza respecto a Item Groups/Items nativos. Descartada:
  navegación por la jerarquía nativa.
- **Motor genérico de formularios (UI data-definida):** configuración y mantenimiento más complejos que el
  problema. Descartada en favor de un **conjunto acotado de perfiles** + reglas de datos existentes.
- **Configuradores independientes por familia comercial:** más código y mantenimiento (N interfaces).
  Descartada en favor de un configurador común con perfiles; integraciones especializadas por extensión.
- **Acoplamiento exclusivo a Quotation:** impediría reutilizar el configurador en OV/OC. Descartada: la
  resolución perfil+reglas es *document-agnostic* por diseño (desacoplamiento posterior).

## Continuidad hacia proyectos y compras (requisito — NO resuelto)

> ⚠️ Requiere **diseño y validación técnica posterior**. Que ERPNext tenga Buying nativo **no** implica que
> la integración esté resuelta.

Caso de referencia (**ejemplo ficticio**, identidad particular sobre un Item maestro común):

| Item maestro (categoría) | Configuración particular (ficticia) | Cantidad |
|---|---|---|
| Equipos de cómputo | Fabricante A — Modelo X1 | 3 |
| Equipos de cómputo | Fabricante B — Modelo Y2 | 2 |
| Equipos de cómputo | Fabricante C — Modelo Z3 | 5 |

**Requisitos obligatorios:** conservar fabricante/modelo/SKU/descripción/cantidades de **cada** artículo;
**identificación independiente** por artículo (no fundir líneas por compartir Item maestro); continuidad a
**Orden de Venta**; generación e identificación de **requerimientos de adquisición** en el proyecto;
continuidad a **aprovisionamiento** y materialización en **Órdenes de Compra nativas**; **trazabilidad**
propuesta → proyecto → requerimiento → OC; continuidad a **facturación**. Sin crear Items automáticamente
ni modificar maestros. *(Base de generación Project/Tasks: ADR-0025.)*

**Pendiente de validación/diseño (crítico):** requerimientos de compra, **inventarios**, **números de
serie** y **compatibilidad fiscal**. No se da por resuelto aquí.

## Workflow funcional (experiencia del vendedor — ejemplos ficticios)

1. **Crear la propuesta** (Borrador): encabezado (cliente, folio, moneda/TC); el sistema sugiere título y
   precarga defaults económicos por Company.
2. **Equipos (familia A):** "Agregar producto o servicio" → familia → captura **tabular** de varias
   unidades (distinto fabricante/modelo) con SKU/cantidad/costo; margen común con override; instalación
   autosembrable según configuración.
3. **Equipos (familia B):** misma mecánica.
4. **Integración de catálogo externo:** familia conectada por el mecanismo de extensión → artículo(s).
5. **Licenciamiento de terceros:** perfil *Producto* (tabla); comportamiento **recurring** por regla.
6. **Consultoría / implementación:** perfil *Servicio* → diálogo (actividades + perfiles/horas); costos
   externos como **Required Items**; alcance → tareas.
7. **Bolsa de horas:** perfil *Bolsa* → diálogo (horas comercializadas, composición de perfiles/costo,
   tarifa, vigencia).
8. **Revisar economía consolidada** (panel): costo/venta/margen/rentabilidad; ajustar margen.
9. **Formalizar:** se prevé materializar proyecto y tareas al ganar. **La generación de requerimientos de
   adquisición y su continuidad hacia las OC todavía requieren diseño/validación** (ver arriba) — **no** se
   asume resuelta.
10. **Editar después:** productos en la tabla; servicios/bolsa/integración por su acción de configuración;
    alcance por su tabla; resync solo si se adopta un cambio de catálogo.

Aperturas de diálogo: productos **0** (tabla); integración según oferta; servicio 1; bolsa 1.

## Fuera de alcance

- **Formatos de presentación / PDF particulares** (los Print Formats pueden servir de base; **no** se
  asumen resueltos). — Escenarios/comparativos/opcionales **no** se introducen. — **No** se modifica
  `proposal_group`. — No se reconstruye **Buying** en la propuesta. — Integraciones especializadas: fuera
  del núcleo genérico (por extensión).

## Pendientes de validación y diseño técnico (no son soluciones aprobadas)

1. Viabilidad **visual/ergonómica** de la tabla nativa (columnas cómodas, Configure Columns, detalle).
2. Distribución de columnas (primarias/secundarias) y campos de línea (fabricante/modelo/SKU/proveedor).
3. Valores comunes de captura (encabezado de sesión + override).
4. Resolución de perfiles (precedencia Item → Item Group → Company) y dónde vive el perfil.
5. Identidad y vinculación de componentes por artículo (línea ↔ hijas) con Item maestro común.
6. Escalamiento de cantidades (fijo/proporcional/particular + recálculo + UX de revisión).
7. Prevención de duplicidad de costos (enrutamiento costo→origen).
8. **Materialización de requerimientos de adquisición y continuidad a OC** (inventarios, números de serie,
   fiscal) — validación obligatoria.
9. Desacoplamiento y reutilización desde **OV y OC** (orquestación *document-agnostic*).
10. Independencia entre configuraciones y versiones al pasar de un documento a otro.
11. **Mecanismo de extensión** para integraciones de catálogo externo (punto de enganche genérico).
12. **Formato de presentación/PDF** (fuera de esta arquitectura; diseño separado).

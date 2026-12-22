# Cómo crear una propuesta

## Prerequisitos

Antes de crear la primera propuesta, verificar que existan:

- Al menos un **Template de propuesta** configurado
- El **Centro de costo** del proyecto disponible en ERPNext
- Opcionalmente, el catálogo de **Alcances** con actividades vinculadas a ítems

Si el catálogo no está configurado, la propuesta se puede crear igualmente, pero la tabla de alcance quedará vacía y deberá llenarse manualmente.

---

## Paso 1 — Crear la Cotización base

1. Ir a **ERPNext Proposals** en el menú principal (ícono en el Desk) o navegar a Cotizaciones
2. Crear una nueva **Cotización**
3. Completar los campos estándar de la cotización:
   - Cliente
   - Fecha de vigencia
   - Ítems/servicios cotizados con cantidades y precios
   - Condiciones comerciales si aplica

No guardar todavía.

---

## Paso 2 — Completar la pestaña Propuesta

Con la Cotización abierta, hacer clic en la pestaña **"Propuesta"**.

### Campos a completar

**Template de propuesta** *(requerido para workflow)*

Seleccionar el template que corresponde al tipo de proyecto. Determina qué secciones narrativas aparecerán en el PDF.

- Implementacion ERPNext — para proyectos de configuración o implementación
- Integracion API — para desarrollos de integración o conectores
- Bolsa de Horas Soporte — para contratos de soporte o asesoría
- O cualquier template personalizado que se haya creado

El selector solo ofrece plantillas **habilitadas**. Una plantilla puede marcarse como inhabilitada (campo
**Habilitado** en Proposal Template) para retirarla de nuevas propuestas sin borrarla; esto **no** afecta a
las propuestas históricas que ya la usaron (su contenido quedó copiado) y puede reactivarse en cualquier momento.

**Secciones opcionales** *(opcional)*

Algunos templates incluyen **secciones opcionales** que **no** aparecen por defecto y se activan solo
cuando corresponde a esa propuesta (por ejemplo, una cláusula que indica que la nueva propuesta
sustituye acuerdos o contratos anteriores). El campo **Secciones opcionales** deja elegir cuáles de
esas secciones incluir en **esta** cotización:

- Solo tienen efecto las secciones que el template define como opcionales; elegir otra no la agrega.
- Las secciones normales del template siempre aparecen — este selector **no** las quita.
- Se puede ajustar solo en **Borrador**. Al pasar la propuesta a **En Revisión**, la selección queda
  **congelada** dentro de la cotización: cambiarla después ya no afecta el PDF emitido.
- Si ya iniciaste el Borrador y cambias la selección, usa **"Sincronizar alcance desde catálogo"** para
  que se refleje en el contenido congelado.

**Título de la propuesta** *(obligatorio, prellenado y editable)*

Texto que aparece en la portada del PDF como título principal de la propuesta.

- **Prellenado automático (sugerencia):** mientras capturas, el sistema **sugiere** un título comercial
  en lenguaje natural según la **clasificación de los artículos** agregados y la **plantilla** elegida
  (p. ej. *«Propuesta de licenciamiento Microsoft»*, *«Propuesta de consultoría»*, *«Propuesta de
  servicios profesionales»*, *«Propuesta de bolsa de horas»*, *«Propuesta de infraestructura
  tecnológica»*, *«Propuesta de suministro de equipos»*, *«Propuesta de licenciamiento de software»*).
  Cuando la propuesta combina categorías distintas, sugiere *«Propuesta comercial»*.
- **No se asigna nada** hasta que haya artículos o plantilla (no aparece un título genérico prematuro).
- **Editable:** puedes reescribirlo libremente; una vez que lo capturas o lo modificas, **no se
  sobrescribe** con la sugerencia.
- Es **obligatorio**: una propuesta no se guarda sin título (normalmente ya viene prellenado).

**Centro de costo** *(requerido para workflow)*

Seleccionar el centro de costo al que se asignará el proyecto. Este dato se propaga automáticamente al Proyecto y a la Sales Order.

**Folio de control HUBSPOT/CRM** *(requerido)*

Número de control proveniente del CRM que agrupa las versiones de una misma propuesta (normalmente el ID del deal en tu CRM). *(Campo interno: `proposal_group`; su función y el versionado no cambian — solo se renombró la etiqueta visible, antes «Grupo de propuesta».)*

- **Autocompletado desde Frappe CRM:** cuando la Cotización se crea desde **Frappe CRM** y el campo **Frappe CRM Deal** tiene valor, **Folio de control HUBSPOT/CRM** se completa **automáticamente** con ese mismo valor al crear la Cotización.
- Si ya capturaste un **Folio de control HUBSPOT/CRM** manualmente, **no se sobrescribe**.
- La automatización aplica al **crear** la Cotización. Un respaldo del lado servidor cubre además la creación por **API e integraciones** (no solo desde el formulario).

> **Captura asistida:** al crear una cotización nueva, los tres campos obligatorios (**Plantilla**, **Folio de control HUBSPOT/CRM** y **Centro de costo**) aparecen juntos al inicio de la pestaña **Propuesta**, en la sección **«Datos de la propuesta»**. Si falta alguno, un **aviso no bloqueante** lo indica y ofrece un botón para ir directo a él; el aviso se actualiza al completarlos y desaparece cuando están todos. Cuando la cotización llega **desde el CRM** con los datos ya poblados, no aparece ningún aviso ni paso adicional.

> **Duración por servicio (configurador):** al incorporar un **servicio profesional** o una **bolsa de horas** con **«Agregar producto o servicio»**, el diálogo incluye **«Duración de este componente (meses)»**. Captura ahí la duración **individual** de ese servicio/bolsa (p. ej. 36 o 18): sus **ingresos y costos (incluida la mano de obra) se distribuyen durante esos meses**, independientemente de los demás. Si lo dejas vacío, usa el **plazo general** del proyecto. El plazo general del documento **no** se altera al agregar un servicio: se deriva del **máximo** de las duraciones por componente. Para fijar o cambiar la duración de un servicio ya incorporado, edítala en el campo **«Compromiso (meses)»** del renglón.

---

## Paso 3 — Guardar

Hacer clic en **Guardar**.

Al guardar, el sistema:

1. Busca en el catálogo de alcances las actividades vinculadas a los ítems cotizados (relación Item ↔
   Scope Item; ver [Scope Items reutilizables](scope-items-reutilizables.md))
2. Agrega las filas encontradas a la tabla de alcance **solo para los ítems nuevos** (los que no
   estaban en el guardado anterior)
3. Marca cada fila como "generada automáticamente"

**Importante:** un guardado normal **no repuebla** el alcance. Si eliminas una fila y guardas, **no
reaparece**; editar precio/cantidad tampoco vuelve a agregar filas. Solo una **fila de ítem nueva** genera su
alcance al guardar. Para recuperar faltantes existe una acción manual explícita (ver abajo).

**Ítems repetidos:** el alcance se genera **por cada fila** de la cotización, no por código de ítem. Si el
mismo ítem aparece en **dos filas** distintas, cada fila genera sus propias actividades de alcance (y, al
crear el Proyecto, sus propias Tasks); las dependencias entre actividades se mantienen dentro de cada
ocurrencia. La **cantidad** de una fila **no** multiplica el alcance (una fila con `qty=5` genera una
actividad de cada tipo, no cinco). Repetir el mismo ítem en varias filas requiere habilitar en ERPNext
*Configuración de ventas → Permitir agregar el ítem varias veces en una transacción*.

Si no hay coincidencias en el catálogo (porque los ítems no tienen alcances vinculados), la tabla queda vacía. Esto es normal si el catálogo no está configurado todavía.

---

## Paso 4 — Revisar y ajustar el alcance

Después de guardar, revisar la tabla **Alcance** en la pestaña Propuesta.

### Qué revisar

- **Filas generadas:** Confirmar que corresponden al trabajo real de la propuesta
- **Incluir en propuesta:** Marcar o desmarcar según qué actividades deben aparecer en el PDF
- **Fase y secuencia:** Ajustar el orden y agrupación si es necesario
- **Horas estimadas:** Verificar o ajustar las horas por actividad para el cálculo de rentabilidad

### Cómo agregar actividades manualmente

Si la tabla quedó vacía o falta alguna actividad:

1. En la tabla de Alcance, hacer clic en **Agregar fila**
2. En el campo **Alcance**, buscar y seleccionar una actividad del catálogo
3. El sistema copia automáticamente todos los datos de esa actividad
4. Ajustar los campos que difieran para esta propuesta específica

### Cómo editar una fila existente

Hacer clic en la fila para expandirla. Todos los campos son editables directamente en la tabla.

Los cambios hechos aquí son propios de esta propuesta y no modifican el catálogo maestro.

### Botones de alcance (grupo Propuesta, solo en Borrador)

En la Cotización guardada, en la barra de botones superior (grupo **Propuesta**), hay dos acciones
distintas que operan sobre el alcance. Ambas solo están disponibles en estado **Borrador**.

**Agregar Scope Items desde Items** — recupera faltantes:
- Revisa todos los Items de la Cotización y agrega a la tabla de alcance las combinaciones que falten
- No duplica filas existentes ni elimina nada
- Útil cuando se agregaron ítems después del primer guardado, o para reponer filas eliminadas por error

**Sincronizar alcance desde catálogo** — refresca contenido:
- Actualiza el contenido de las filas existentes contra el catálogo maestro (título, horas, etc.)
- Elimina filas cuyo Scope Item ya no tiene respaldo en el catálogo
- **No vuelve a agregar** filas eliminadas — reponer faltantes es exclusivamente *Agregar Scope Items
  desde Items*

Ver [Scope Items reutilizables](scope-items-reutilizables.md) para el detalle de la relación Item ↔
Scope Item que alimenta estas acciones.

## Paso 5 — Editar el contenido narrativo y previsualizar

Al aplicar el Proposal Template, las secciones narrativas se copian a esta propuesta. A partir de ahí se
trabajan desde dos pestañas de la Cotización, sin salir a los maestros:

### Pestaña «Contenido de propuesta»

Muestra las secciones de ESTA propuesta en una tabla simple (**Título** · **Ocultar título**). Mientras
la Cotización está en **Borrador**:

- **Editar**: hacer clic en una fila para abrir su formulario y editar **Título** y **Contenido**
  (editor de texto enriquecido). *Ocultar título* quita el encabezado de esa sección en el PDF.
- **Reordenar**: arrastrar las filas por el controlador de orden. No hay que escribir números: el orden
  se guarda automáticamente y es el que usan la Vista previa y el PDF. En el PDF, la tabla de
  **Inversión** (con los conceptos cotizados) ocupa un lugar fijo entre las secciones; al arrastrar una
  sección puedes colocarla **antes o después** de esa tabla según dónde la sueltes.
- **Agregar / eliminar**: usar los botones estándar de la tabla. Una sección agregada a mano (sin vínculo
  a una Sección maestra) es válida y también se incluye.
- **Agregar desde biblioteca**: el botón **«Agregar desde biblioteca»** (sobre la tabla, solo en Borrador)
  permite elegir una **Sección** del catálogo (solo las habilitadas) e incorporarla como una **copia
  editable** a esta propuesta. La copia es independiente del maestro: editarla aquí no modifica el catálogo,
  y cambios posteriores en la Sección maestra no se propagan a esta propuesta. Tras agregarla, ajusta su
  **Título**, **Contenido**, posición (reordenando) y salto de página como cualquier otra fila.

Los cambios son propios de esta propuesta y no modifican el catálogo maestro. Ni la **Vista previa** ni
el **PDF** re-generan las secciones desde la plantilla: son de solo lectura sobre lo que editaste. Al
pasar a **En Revisión** las secciones quedan inmutables.

### Pestaña «Vista previa»

Muestra la propuesta completa (título + contenido de cada sección, en orden) para lectura cómoda. Se
actualiza con el estado actual del formulario: al editar una sección o **reordenar** y entrar a la
pestaña, refleja el cambio de inmediato **aunque no se haya guardado**. Es una ayuda editorial; la
comprobación final de presentación sigue siendo **Imprimir / PDF**.

---

## Validaciones que puede encontrar

### Al avanzar el workflow (no al guardar)

Los siguientes errores aparecen al intentar cambiar el estado del workflow, no al guardar la cotización:

| Error | Causa | Solución |
|---|---|---|
| "No se puede avanzar: falta template de propuesta" | El campo Template de propuesta está vacío | Asignar un template en la pestaña Propuesta |
| "No se puede avanzar: falta centro de costo" | El campo Centro de costo está vacío | Asignar un centro de costo en la pestaña Propuesta |
| "No se puede avanzar: total neto es cero" | La cotización no tiene ítems o tienen precio 0 | Revisar y completar los ítems cotizados |

### Advertencias (no bloquean)

Al avanzar el workflow también pueden aparecer advertencias que no bloquean el avance:

| Advertencia | Qué significa |
|---|---|
| Actividades sin Perfil | Algunas filas de alcance no tienen "Perfil" (Designation) asignado. El cálculo de rentabilidad estará incompleto. |
| Perfiles sin tarifa de costo | Los perfiles usados no tienen tarifa configurada en la Proposal Cost Matrix. |
| Moneda diferente a moneda base | La cotización está en una moneda distinta a la configurada en la empresa. El cálculo de rentabilidad puede tener inconsistencias. |

---

## Qué verificar antes de enviar a revisión

- [ ] Template de propuesta asignado
- [ ] Título de propuesta (obligatorio; se prellena automáticamente y es editable)
- [ ] Centro de costo asignado
- [ ] Total neto mayor a cero
- [ ] Tabla de alcance revisada y ajustada
- [ ] Actividades marcadas como "Incluir en propuesta" correctamente
- [ ] Horas estimadas completas (para rentabilidad)
- [ ] Tipos de actividad asignados a cada fila de alcance (para rentabilidad)

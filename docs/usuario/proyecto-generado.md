# Proyecto generado desde la propuesta

## Cómo se crea el proyecto

El proyecto de ejecución se crea usando el botón **"Crear Proyecto desde Propuesta"** que aparece en la Cotización en estado **Ganada**.

El botón está disponible en la barra superior de la Cotización, en el grupo "Propuesta".

**Condiciones para que el botón aparezca:**
- La Cotización debe estar en estado **Ganada** (workflow)
- La Cotización debe estar en docstatus Submitted (ocurre automáticamente al pasar a En Revisión)
- La Cotización debe tener un Template de propuesta asignado
- Debe haber al menos un alcance marcado como "Incluir en propuesta"

Si ya existe un proyecto vinculado, el botón cambia de label a **"Ver / Actualizar Proyecto"**.

Al presionar el botón, el sistema crea el proyecto y las tareas automáticamente y muestra un mensaje con el nombre del proyecto y un enlace para abrirlo.

### Creación automática al ganar

Al pasar una Cotización a **Ganada**, el proyecto se crea **siempre y automáticamente** (comportamiento
obligatorio; el antiguo check «Crear Proyecto automáticamente» quedó **en desuso** y ya no se muestra). La
creación es idempotente (si ya existe, no lo duplica) y ocurre en segundo plano justo después de guardar la
transición. Si falta algún requisito (p. ej. una actividad sin fase), la Cotización **permanece Ganada** y el
proyecto **no** se crea a medias: el usuario completa lo que falte y usa el botón manual como respaldo.

En **Proposal Settings** de cada Company, sección **«Automatización al ganar la propuesta»**, hay una acción
independiente: **«Enviar correo de aviso al ganar»**
(`send_won_notification_email`, desactivado por defecto). Si se activa, hay que indicar un **correo de aviso**
de destino (obligatorio; puede ser una lista de distribución) y, opcionalmente, una **plantilla de correo**
(`Email Template`). Al pasar la Cotización a **Ganada** se envía el correo en segundo plano
(independiente de la creación del proyecto: si una falla, la otra sí se ejecuta). Con plantilla, el asunto y el
cuerpo se toman de ella con los datos de la Cotización; sin plantilla, se usa un texto simple por defecto con un
enlace a la Cotización.

---

## Qué datos pasan de la propuesta al proyecto

### Datos del Proyecto

| Dato en el Proyecto | Origen en la propuesta |
|---|---|
| Nombre del proyecto | Título de la propuesta **con el Folio de control HUBSPOT/CRM al final** (`Título — Folio`); si el título ya termina con el folio, no se duplica. Si no hay título, usa `{nombre del cliente} — {Folio de control HUBSPOT/CRM}`. Se respeta el límite del campo (140): si excede, se recorta solo la parte base y se conserva el folio al final. *(Campo interno `proposal_group`; sin cambios funcionales.)* |
| Cliente | Cliente de la Cotización |
| Centro de costo | Campo "Centro de costo" de la pestaña Propuesta |
| Fecha de inicio esperada | Ancla del proyecto (fecha de la Cotización) |
| Fecha de fin esperada | Fecha de fin más tardía del plan (envelope de las tareas generadas); vacía si ninguna actividad tiene fecha |
| Estado | Se crea en estado "Abierto" (Open) |
| Tipo de proyecto | **Inferido de los paquetes de alcance** de la propuesta (ver [Items requeridos](items-requeridos.md#paquetes-de-alcance)): si un paquete tiene *Tipo de proyecto* configurado, se copia al Proyecto. Si ningún paquete lo define, queda vacío |

> **Tipos de proyecto en conflicto.** Si dos paquetes de la propuesta implican **tipos de proyecto distintos**
> (p. ej. uno *Agile* y otro *Cascada*), la creación del Proyecto se **bloquea** con un mensaje que identifica
> los paquetes y tipos en conflicto. Deja un solo tipo entre los paquetes y vuelve a intentar. (El sistema
> nunca elige uno en silencio.)

### Tareas creadas

El proyecto se organiza así:

- **Ítem contratado con alcance propio** → genera su **tarea de grupo** (padre) con sus actividades como **subtareas** (una por cada fila de alcance marcada como **"Incluir en propuesta"** o interna de costo). Son los servicios profesionales.
- **Ítem vendido sin alcance propio** (p. ej. una licencia) → genera una **tarea operativa inicial** (`"Entregar — {ítem}"`), y **todas** esas tareas cuelgan de una **única** tarea de grupo **«Entrega de productos»** (no una por producto), para que el PMO las amplíe después.
- **Componente externo que se adquiere a terceros** (Item requerido) → genera una tarea `"Aprovisionar — {ítem}"` (y `"Renovar — …"` para suscripciones), y **todas** cuelgan de una **única** tarea de grupo **«Aprovisionamiento externo»**.

Así se evita la proliferación de una tarea de grupo por producto: solo los Ítems **con alcance** mantienen su grupo propio.

| Campo de la subtarea | Origen |
|---|---|
| Asunto | "{Título de la actividad} — {ítem}"; "Entregar — {ítem}" (operativa sin alcance); "Aprovisionar — {ítem}" (componente externo) |
| Descripción | Descripción de la actividad + Entregable + Perfil (combinados) |
| Tiempo esperado | Horas estimadas de la actividad (0 en las tareas operativas y de aprovisionamiento) |
| Estado | Open |

Las actividades con alcance se agrupan por **Ítem contratado**, luego por secuencia y posición; las entregas y los aprovisionamientos, bajo su grupo compartido respectivo. La **fase** ya **no** agrupa tareas: es solo etiqueta y orden de presentación en el PDF/Rentabilidad. Cada tarea conserva su **responsable** y su **trazabilidad** a la fila de origen de la cotización.

### Tarea de grupo por Ítem y rango de fechas

Cada **tarea de grupo** (la de un Ítem con alcance, o los grupos compartidos «Entrega de productos» y
«Aprovisionamiento externo») contiene sus subtareas. Al crear el proyecto, su rango de fechas se **calcula
automáticamente** como el rango real de sus subtareas (inicio = la fecha de inicio más temprana; fin = la
fecha de fin más tardía). Un grupo cuyas subtareas no tengan fecha queda **sin fechas** (no se inventan). La
Proposal Phase ya **no** genera tareas de grupo ni congela color en el proyecto.

El **proyecto** recibe además una **fecha de fin esperada** = la fecha de fin más tardía del plan, de modo que
el rango del proyecto contenga todo el trabajo. La fecha de inicio del proyecto es su ancla (la fecha de la
cotización).

---

## Qué NO pasa al proyecto

| Dato | Por qué no pasa |
|---|---|
| Precios e importes de la cotización | El proyecto no es un documento comercial |
| Ítems de la cotización | Los ítems son de la cotización, no del plan de trabajo |
| Condiciones comerciales | Son parte del acuerdo comercial, no de la ejecución |
| Secciones narrativas del template | Son para el PDF comercial, no para la ejecución |
| Estado del workflow (Aprobada, etc.) | El workflow es de revisión interna, no de ejecución |
| Asignación de personas a tareas | Debe hacerse manualmente después de crear el proyecto |
| Fechas de inicio/fin de tareas | Deben asignarse manualmente según la planificación |
| Presupuesto del proyecto | Debe configurarse manualmente en el proyecto si aplica |

---

## Qué debe completar PMO/Operaciones después de crear el proyecto

El proyecto queda con la estructura base lista, pero antes de que el equipo comience a trabajar, Operaciones o el PM debe:

- [ ] Asignar fechas de inicio y fin al proyecto
- [ ] Asignar fechas por tarea
- [ ] Asignar responsables a cada tarea
- [ ] Revisar y ajustar las horas estimadas si difieren de las negociadas
- [ ] Configurar el presupuesto del proyecto si el negocio lo requiere
- [ ] Verificar que el centro de costo sea el correcto
- [ ] Activar el seguimiento de tiempo si el equipo registrará horas

---

## Comportamiento cuando se ejecuta dos veces

Si el botón "Crear Proyecto desde Propuesta" se presiona cuando ya existe un proyecto:

- El sistema **reutiliza el proyecto existente** — no crea uno nuevo
- Solo agrega tareas que no existan todavía (combinaciones nuevas de ítem + actividad)
- No modifica ni elimina tareas existentes

Esto permite usar el botón más de una vez si se agregan actividades a la propuesta después de crear el proyecto inicial.

---

## Vínculo entre propuesta y proyecto

Después de crear el proyecto:

- El campo **"Proyecto de propuesta"** en la Cotización se llena automáticamente con el nombre del proyecto
- Desde ese campo se puede abrir el proyecto directamente con un clic
- Si se crea una Sales Order desde la Cotización, hereda automáticamente el proyecto y el centro de costo

---

## Sales Order y el proyecto

El proyecto se crea siempre desde la **Cotización** — no desde la Sales Order.

Cuando se crea una Sales Order a partir de la Cotización, ERPNext propaga automáticamente
el proyecto y el centro de costo al nuevo documento. El campo `Proyecto` de la Sales Order
queda vinculado al mismo proyecto creado desde la propuesta.

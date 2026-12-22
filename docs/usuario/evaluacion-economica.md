# Evaluación Económica (recurrencia y calendario)

La **Evaluación Económica** proyecta, mes a mes, los ingresos, costos y margen de una propuesta. **No pides
nada nuevo a la preventa**: se calcula sola a partir de lo que ya capturas (Items, cantidades, precios,
Required Items, Scope Items) y de una configuración administrativa por compañía.

## Qué captura la preventa

Lo de siempre, más la **duración de cada componente**:

- **Duración de este componente (meses)** — al agregar un **servicio profesional** o una **bolsa de horas**
  por el configurador, el diálogo tiene el campo *«Duración de este componente (meses)»*. Es la duración
  **individual** de ese servicio/bolsa: sus **ingresos y costos (incluida la mano de obra) se distribuyen
  durante esos meses**, con independencia de los demás componentes. Si lo dejas vacío, ese componente usa el
  **plazo general del proyecto**.
- **Plazo contractual (meses)** del documento — es el **plazo general del proyecto** (horizonte). **No lo
  sobrescribe** agregar un servicio: el sistema lo **deriva del máximo** de las duraciones por componente
  (o del valor por defecto de la compañía) y puedes ajustarlo. Un componente con duración propia **no**
  queda limitado por este plazo general.

Así, en una misma propuesta pueden convivir, por ejemplo, un servicio de 36 meses, una bolsa de 18 y un
licenciamiento anual a 48, cada uno con **su propio calendario económico**; el plazo general (p. ej. 60) es
solo el envolvente.

No marcas líneas como "recurrente" ni "único", ni capturas periodicidades: eso vive en la configuración.

## Cómo sabe el sistema qué es recurrente

En **Proposal Settings** (por compañía) se define el **comportamiento económico** por Item o Item Group. Cada
comportamiento se presenta con la terminología del cliente **NRC / MRC / CAPEX**:

- **NRC** (Non Recurring Charges) — pago único (licencia perpetua, implementación, hardware puntual). Es el
  valor por defecto si no hay regla.
- **MRC** (Monthly Recurring Charges) — se repite; se indica el **intervalo** (p. ej. mensual, anual) y **cada
  cuántos** (1 = cada intervalo, 3 = trimestral si el intervalo es mes).
- **CAPEX** — infraestructura/inversión; en Fase 2A se evalúa como pago único (el financiamiento —mensualidad,
  tasa— llega en Fase 2B).

**Precedencia** (igual que el resto de reglas): primero la regla específica del **Item**; si no hay, la de su
**Item Group**; si ninguna, **NRC**. La configuración es **por compañía**: una propuesta usa solo la de su
compañía.

El **importe siempre sale de la propuesta**: el precio de la línea (ingreso) y el costo de compra resuelto
(costo). La configuración **nunca** vuelve a pedir precios. Internamente el sistema usa
`one_time`/`recurring`/`infrastructure`; en pantalla y PDF siempre verás **NRC/MRC/CAPEX**.

## Qué significa cada caso

| Lo que capturas | Grupo | Resultado en la evaluación |
|---|---|---|
| Item vendido NRC | NRC | Ingreso una vez; costo de compra una vez si es comprable |
| Item vendido MRC | MRC | Ingreso cada periodo durante el plazo; si es comprable, también su costo cada periodo (misma línea, no se duplica) |
| Item requerido MRC | MRC | Solo costo, cada periodo (sin ingreso) |
| Item CAPEX | CAPEX | Ingreso una vez (pago único). Su adquisición puede financiarse — ver «Financiamiento del CAPEX» |

El **costo de esfuerzo** (laboral) se reparte en el tiempo usando lo que ya tienen los Scope Items (inicio y
duración): una actividad de 60 días que empieza al inicio reparte su costo entre los meses que cubre; un hito
(o duración 0) carga su costo en un solo mes. Una actividad **sin cronograma propio** se distribuye sobre la
**duración individual de su componente** (la del servicio/bolsa que la originó) y, solo si ese componente no
tiene duración propia, sobre el **plazo general** del proyecto. El total de horas y costo no cambia: solo
cambia **cuándo** se reconocen.

## Dónde revisar la evaluación

La evaluación económica se lee en el **PDF de Rentabilidad** de la propuesta — el único documento de lectura y
aprobación. Se obtiene con los botones que ya existen en la Quotation: **«Vista previa rentabilidad»** (abre el
PDF) y **«Descargar PDF rentabilidad»**; es el mismo documento que se adjunta a la propuesta al pasar a **En
Revisión**.

El reporte sigue una narrativa de lectura rápida (**vendemos → cuesta → financiamos → margen**):

1. **Resumen** — una frase que resume el caso + indicadores clave (ingreso, costos, costo financiero, margen
   operativo, margen final y %, plazo, horizonte).
2. **Composición económica** — **NRC**, **MRC** y **CAPEX** por componente (con cadencia, periodos y acumulado
   en MRC). Cada categoría aparece siempre; si está vacía se indica «Sin componentes …».
3. **Esfuerzo y PMO** — actividades agrupadas por **perfil** con horas, tarifa y costo (subtotales por perfil).
4. **Financiamiento CAPEX** — qué se financia, a qué costo y el margen antes/después (si no hay, se indica).
5. **Evolución económica** — `Mes 0…N` con ingreso/costos/costo financiero/margen final por periodo.
6. **Anexo** — amortización, composición por periodo y controles de reconciliación.

El calendario es **relativo** (`Mes 0` = inicio de la propuesta); las fechas reales llegan con el proyecto. Se
calcula al momento, no se guarda.

> La antigua pestaña «Evaluación Económica» dentro de la Quotation fue **retirada**: no se mantienen dos
> superficies para lo mismo. El documento de referencia es el PDF de Rentabilidad.

**Reporte analítico:** también queda el reporte **Evaluacion Economica** (menú Reportes) para análisis,
filtros y soporte.

## Financiamiento del CAPEX (nuestro costo, no una tasa al cliente)

Cuando la propuesta incluye **CAPEX** (una adquisición de infraestructura), a veces **nosotros** financiamos
esa compra. Ese financiamiento tiene un costo para nosotros —intereses y comisiones— que **reduce el margen**.
La Evaluación Económica lo calcula para que veas el margen **real** después de financiar.

Puntos clave:

- **Es NUESTRO costo de fondeo, no una tasa cobrada al cliente.** El precio de la propuesta no cambia; el CAPEX
  se le cobra al cliente igual que antes (una vez). Lo que se calcula aquí es cuánto nos cuesta a nosotros
  poner ese dinero por adelantado.
- **El capital prestado no es costo** (se recupera al cobrarlo). **Solo el interés y las comisiones** cuentan
  como costo financiero.
- La sección **solo aparece si la propuesta tiene CAPEX**. Se activa con **«¿Requiere financiamiento?»**.

Al activarlo verás tres datos (con valores por defecto que Finanzas mantiene por compañía) más el plazo, que es
**derivado**:

| Campo | Qué es |
|---|---|
| **Monto financiado** | Cuánto financiamos. Por defecto = costo de adquisición del CAPEX. **No puede ser mayor** que ese costo (financiar de más es un error). |
| **Costo anual (%)** | Lo que nos cuesta el dinero al año. |
| **Comisiones** | Cargo de apertura del financiador (se cuenta como costo en el Mes 0). |
| **Plazo** (derivado, solo lectura) | No se captura: el financiamiento se paga en el **plazo contractual** de la propuesta (el mismo que rige el servicio recurrente). La sección lo muestra como «Plazo: N meses (plazo contractual)». Por eso, para financiar, la propuesta necesita un plazo contractual mayor que 0. |

En la pestaña, cuando hay financiamiento, se agregan:

- **Indicadores nuevos:** costo financiero, costo total con financiamiento, **margen tras financiar** y su %.
- **Memoria de financiamiento:** monto, % del CAPEX, plazo, costo anual, mensualidad, interés total, comisiones,
  y una **tabla de amortización** mes a mes (saldo, interés, capital, pago, saldo final).
- **Calendario:** dos columnas más (costo financiero y margen tras financiar por mes).

El financiamiento se paga dentro del **plazo contractual** (las mensualidades ocupan del Mes 0 al último mes del
plazo), así que **no** alarga el calendario económico. El calendario solo puede extenderse cuando hay **trabajo**
(esfuerzo) posterior al plazo — con su propio aviso —, nunca por el financiamiento. Los ingresos recurrentes solo
existen durante el plazo contractual.

## Sensibilidad de duración

Responde una pregunta comercial concreta: **¿cómo cambia la economía de este mismo proyecto si se ejecuta en
menos o más meses?** Es el **mismo alcance y el mismo precio contratado**, solo con otra duración. No crea una
segunda cotización ni cambia nada guardado: es un cálculo **en memoria**.

Aparece **automáticamente dentro del reporte «Rentabilidad Estimada»**, al final, en la sección *Análisis de
sensibilidad de duración* (tres corridas: una duración menor, la duración base marcada, y una mayor). No hay
que presionar ningún botón: se genera al ver el reporte. La ventana por defecto es **± 33.33 % del plazo base**
(p. ej. base 12 → 8/12/16; base 36 → 24/36/48) y es **configurable en `Proposal Settings`** (campos
*Sensibilidad inferior/superior (%)*).

Lo que **NO cambia** entre escenarios, porque es el mismo proyecto vendido al mismo precio: el **TCV / valor
total**, el **ingreso** (NRC, MRC y CAPEX), el **costo externo**, las **horas totales** y el **costo total de
esfuerzo**. Lo que la sensibilidad varía es la **duración de EJECUCIÓN**, no el **compromiso contractual**:
el ingreso recurrente (MRC) conserva su **compromiso comercial fijo** —**el mismo número de cargos y el mismo
importe por periodo** en todos los escenarios—. Un compromiso de 36 cargos de $10 000/mes **sigue siendo 36
cargos de $10 000**, tanto si el proyecto se ejecuta en 24, 36 o 48 meses: alargar o acortar la ejecución **no
diluye ni infla** el cargo recurrente contratado.

Lo que **sí cambia**:

- la **distribución temporal** del esfuerzo y, con ella, el **pico de horas por mes** —acortar concentra
  (más h/mes), alargar diluye (menos h/mes)—; las **horas totales** y el **costo de esfuerzo** no cambian,
  solo **cuándo** se reconocen;
- el **MRC equivalente por mes** (columna del reporte): el total contractual MRC dividido entre los meses de
  **ejecución** del escenario. Es una lectura de **intensidad** del gasto a lo largo del proyecto, **no** el
  cargo recurrente real (que se mantiene fijo en su compromiso). Sirve para comparar carga temporal entre
  escenarios, no es un precio nuevo;
- el **costo financiero** del CAPEX, porque el crédito se amortiza en más o menos meses; es el **único** costo
  que depende del tiempo, y por eso es lo único que mueve el **margen final** (el **margen operativo** se
  mantiene). Sin financiamiento, el margen final también es constante.

> Los importes de la sensibilidad se muestran en la **misma moneda de la cotización** que el resto de la
> Rentabilidad (si la cotización está en otra moneda, se convierten con el tipo de cambio del documento).

Así se evita la lectura engañosa de «más duración = más margen»: alargar el proyecto no vende más; a lo sumo
sube ligeramente el costo financiero y baja un poco el margen final.

> El pico de horas por mes es un indicador de **intensidad**, no una verificación de disponibilidad de
> recursos: dice cuánto esfuerzo mensual exigiría el escenario, no si el equipo puede absorberlo.

## Cómo leer la rentabilidad y la fuente de cada costo

La Rentabilidad Estimada separa claramente de dónde sale cada número:

- **Ingreso:** de los Quotation Items (lo que se cotiza al cliente).
- **Costos externos:** el costo de compra de los Items comprables (licencias, hardware, servicios de
  terceros) y de los Required Items. Cada línea muestra **la fuente** del costo:
    - **precio de compra** — hay un *Buying Item Price* vigente;
    - **última compra** — se tomó `last_purchase_rate`;
    - **valuación** — se tomó `valuation_rate`;
    - **sin costo (no encontrado)** — el Item es comprable pero **no** hay ninguna fuente de costo;
    - **sin tipo de cambio** / **lista de compra ambigua** — el costo no pudo determinarse.
- **Mano de obra interna:** las horas de los Scope Items por su tarifa (perfil/designation).

### Costo `$0` válido vs. costo no encontrado

No es lo mismo un costo de **$0 legítimo** que un costo **no encontrado**:

- Si el Buying Item Price resuelve a **$0**, se muestra `$0` con la fuente **precio de compra** — es un
  costo válido de cero, **no** un problema.
- Si el Item es comprable pero **no** tiene ninguna fuente, se muestra **sin costo (no encontrado)** y
  aparece un **aviso** al inicio del documento que lista **qué líneas** tienen costo externo no
  determinado. Revísalas antes de confiar en el margen (un costo faltante infla el margen).

Las líneas **no comprables** (servicios propios ejecutados con mano de obra) no muestran costo externo:
su costo es el esfuerzo interno.

### Esfuerzo con horas pero sin perfil/tarifa (costo desconocido vs. $0 legítimo)

El mismo criterio aplica a la **mano de obra**: una actividad con **horas estimadas pero sin perfil
(Designation) o sin tarifa determinada** tiene un costo **DESCONOCIDO**, que **no** es lo mismo que un $0
legítimo (un perfil con tarifa 0 configurada). La actividad **sí aparece** en el listado de Mano de obra con
costo 0, y además surge un **aviso no bloqueante** que indica **cuántas horas y en qué actividades** hay
esfuerzo sin costear. Asigna el perfil/tarifa para que ese esfuerzo se refleje en el costo; mientras tanto, el
margen puede verse mejor de lo real.

### Actividades operativas en el listado

Cuando un Item **vendido no tiene alcance propio** (p. ej. una licencia, un equipo o un servicio que no
define actividades), el sistema genera para él una **actividad operativa** «Entregar — <item>» en el
Proyecto (ver [Proyecto generado](proyecto-generado.md)). Esa misma actividad **aparece ahora en el listado
de Mano de obra** de la Rentabilidad, con **horas y costo en 0** por ahora (su esfuerzo todavía no se
parametriza). Así la evaluación refleja **todo** el trabajo operativo que el Proyecto materializará, sin
omisiones. Es un comportamiento **general** (aplica a cualquier producto o servicio), no exclusivo de un
tipo de Item. Un Item que **sí** tiene alcance propio no genera esta actividad (no se duplica el esfuerzo).

### Costos requeridos (incl. subcontratación)

Los **Required Items** aparecen en su propio bloque, con su concepto, costo y fuente. Un servicio
subcontratado se representa como un Required Item comprable (Service Item); se reconoce por su
descripción y costo — el sistema **no** lo etiqueta automáticamente como «subcontratación».

## Congelamiento

Mientras la propuesta está en **Borrador**, la evaluación es una proyección viva: si cambias la configuración
o los precios, se recalcula. Al pasar a **En Revisión** se **congela** el comportamiento efectivo (recurrente
o no, intervalo, conteo) junto con el plazo, los costos y los **parámetros de financiamiento** (monto, plazo,
tasa, comisiones). Después, cambiar la configuración de la compañía **no** altera la evaluación histórica de
esa propuesta.

## Qué no incluye todavía (fases siguientes)

Cobros/pagos (condiciones de pago y flujo de caja) y los indicadores VAN/TIR/payback llegan en fases
posteriores, sobre este mismo calendario. El financiamiento del CAPEX (costo de fondeo, amortización) y la
**sensibilidad de duración** ya están incluidos; lo que falta es el **flujo de caja** y esos indicadores.

> Nota de arquitectura: modelo definido en
> [ADR-0018](../adr/0018-evaluacion-economica-por-periodos.md), continuación de
> [ADR-0017](../adr/0017-required-items-modelo-economico-aditivo.md).

# ADR-0039 — Costos laborales: `Employee.ctc` por hora como SSOT y categoría por `Employee Grade`

## Estado

**Aceptada — 2026-12-13. Etapas 1–7 implementadas** (ver "Estado de implementación"; pendiente etapa 8 +
`/ship`). Define la arquitectura de **costos de mano de obra** compartida entre ERPNext
(Timesheets), `erpnext_proposals` (cotización) y PMO (ejecución). Arquitectura **genérica e independiente de
cualquier organización**; aplicable a cualquier instalación. Complementa y respeta ADR-0002 (cadena única de
costo, `billing_rate` no es costo), ADR-0024 (moneda base del análisis), ADR-0011 (inmutabilidad de
históricos) y ADR-0038 (configurador comercial). No sustituye a Proposal Cost Matrix: redefine **su fuente**.

## Contexto

El costeo laboral se resuelve hoy por `Designation` vía Proposal Cost Matrix (`costo = horas × tarifa`). Se
requiere: (a) un **único** costo integral por hora por empleado (salario + prestaciones + equipamiento +
demás, con factor de utilización), calculado **fuera del ERP** (Excel), sin módulo de Nómina; (b) **categoría
de cotización** que agrupe varios puestos; (c) que Timesheets siga nativo; (d) sin mantener manualmente
tablas de costo; (e) sin alterar documentos formalizados. Las alternativas se agotaron en la discusión de
diseño previa (no se reabre).

## Decisión

### 1. SSOT del costo — `Employee.ctc` como **costo integral POR HORA**
`Employee.ctc` (campo nativo Currency) almacena el **costo integral por hora** del empleado, capturado
manualmente por GUI. **Decisión consciente:** `ctc` es nominalmente “Cost to Company (anual)”; en esta
instalación se **reinterpreta como costo/hora**. Excel calcula el valor (incluido el factor de utilización);
el ERP recibe el **valor horario final**, sin conversiones ni factores internos. No se usa Nómina.

### 2. Categoría de cotización — `Employee Grade`
La categoría profesional para cotizar es `Employee Grade` (nativo), vía `Employee.grade`. Agrupa empleados de
distintos puestos. **Proposal Settings** declara explícitamente, **por Company**, las **categorías
comercializables** (child table de Links a `Employee Grade`, en el DocType propio de la app — no es Custom
Field sobre nativo ni maestro nuevo). El configurador ofrece **solo** esas categorías.

### 3. Registros derivados (nunca manuales)
- **`Activity Cost`** se **deriva automáticamente** de `Employee.ctc`: una fila por `(empleado, Activity
  Type)` con `costing_rate = Employee.ctc` (mismo costo para todas las actividades). Es la vía nativa por la
  que **Timesheets** obtiene el costo. El propagador escribe **solo `costing_rate`**; **nunca** toca
  `billing_rate` (preserva tarifas de venta existentes).
- **`Proposal Cost Matrix`** se **deriva automáticamente** de `Employee.ctc`, **promediando por `Company` +
  `Employee Grade`**, contando **cada empleado activo una sola vez** (`status=Active`, `grade` definido,
  `ctc>0`). Es el **costo representativo de categoría** para Proposals (a nivel propuesta no se conoce el
  ejecutor). Conserva su rol y contratos (ADR-0002, ADR-0020).
- Ambos derivados provienen del **mismo SSOT** (`ctc`); son independientes entre sí. **No** se mantienen a
  mano ni requieren reconstrucción periódica.

### 4. Timesheets / PMO / venta
Timesheets conserva su funcionamiento **100% nativo** (resuelve `costing_rate` desde Activity Cost). PMO
consume los costos de los Timesheets. Las **tarifas de venta** permanecen **independientes** del costo
(Item Price / cotización; `billing_rate` no es costo — ADR-0002) y **no** se sobrescriben.

### 5. Guard de costo de ejecución en Timesheet (decisión funcional, Etapa 4)
El costo de ejecución **no** puede quedar indeterminado al formalizar. Mediante `doc_events` (sin override
del controlador nativo):
- **Borrador:** se **permite guardar** aunque Finanzas no haya configurado el costo; se muestra una
  **advertencia** (sin exponer importes) de costo laboral pendiente. `before_validate` **recupera/forza** en
  las líneas el costo **individual** (Activity Cost del empleado) — así, tras corregir `Employee.ctc`, al
  **re‑guardar** el borrador se recupera el costo **sin recapturar** horas, y una **tarifa genérica** de
  Activity Type **no enmascara** la falta de costo individual.
- **Formalización (`before_submit`):** se **bloquea** si alguna línea carece de **costo individual válido**
  (verifica la fila `Activity Cost(employee, activity_type)`, no solo `costing_rate>0`) o hay **moneda
  incompatible**. La responsabilidad del costo es de **Finanzas** (no del empleado).
- **Históricos:** solo actúa en borrador; los Timesheets **formalizados** no se alteran.

## Responsabilidades y flujo de información

- **HRMS (nativo):** provee `Employee`, `Employee.grade`, `Employee Grade`, `Employee.ctc`.
- **`erpnext_proposals`:** **responsable** de la propagación y gestión de los derivados (Employee → Activity
  Cost; Employee → Proposal Cost Matrix), de las categorías comercializables (Proposal Settings) y de la
  resolución de costo por categoría en la cotización.
- **PMO:** consume Timesheets nativos. **Sin cambios.**
- **HRMS México:** maneja asistencia/incidencias/compliance MX; **no** participa en el costeo. **Sin cambios.**
- Cualquier incompatibilidad de PMO/HRMS México detectada en pruebas se **reporta** (no se asume cambio).

Flujo: `Excel → Employee.ctc (SSOT) → [evento] → Activity Cost (→ Timesheets → PMO)  y  Proposal Cost Matrix
por Company+Grade (→ configurador/evaluación económica)`.

## Eventos y propagación (idempotente, event-driven)

- **`Employee.on_update`** (doc_event) es el disparador principal. Cubre, sin hook adicional: edición directa
  de `ctc`, **promociones y cancelaciones de promoción** (ambas ejecutan `employee.save()`), cambio de
  `grade` y cambio de `status` (altas efectivas / bajas). **`Employee.after_insert`** cubre altas.
- **`Activity Type.after_insert`**: crea la fila `Activity Cost` para los empleados con costo (nuevos tipos).
- El propagador: (a) hace **upsert** de `Activity Cost` buscando por `(empleado, Activity Type)` —`Activity
  Cost` no tiene clave única— para **evitar duplicados**; (b) recalcula la fila de Proposal Cost Matrix del
  `(Company, Grade)` afectado; (c) es **idempotente** (no reescribe si no cambió) y **no guarda `Employee`**
  (evita recursión); (d) **preserva `billing_rate`**.

## Costos faltantes, cero y moneda

- Un empleado con `ctc` vacío/`0` se **excluye** del promedio (no deprime el costo). Una categoría con
  empleados activos pero **sin costo válido** se marca **incompleta** (`sin_datos`), reutilizando los
  mecanismos **existentes** de advertencia/validación económica. **No** se acepta un promedio parcial como
  costo definitivo y **no** se permite **formalizar** una propuesta con costo laboral requerido sin
  determinar.
- **No mezclar empresas:** el promedio agrupa por `Company`. Los costos se expresan en la **moneda base**
  correspondiente (ADR-0024); si `ctc` estuviera en otra moneda, se normaliza a base.

## Confidencialidad

El costo **individual** (`Employee.ctc`, `Activity Cost.costing_rate`) es sensible. Mediante **permisos
nativos (perm levels / roles)**, el perfil comercial puede ver el **costo representativo de categoría** pero
**no** los costos individuales, salvo permiso expreso.

## Históricos

**No** se desarrolla migración ni compatibilidad especial para propuestas históricas basadas en
`Designation`, ni inferencia automática `Designation → Employee Grade`. Los **documentos formalizados**
(cotizaciones/Timesheets/Projects submitted) **permanecen intactos** (congelan costo/tarifa; ADR-0002/0017/
0011). La nueva captura opera por categoría; lo histórico se conserva como está.

## Restricciones (no negociables)

Sin Custom Fields nuevos sobre DocTypes nativos · sin nuevos maestros · sin Activity Types artificiales/
reservados · sin limitar los Activity Types usados en Timesheets · sin modificar u overridear código nativo ·
sin Nómina · sin mantenimiento manual de tablas derivadas · sin reconstrucciones periódicas manuales · sin
SQL de escritura ni cambios directos en BD · sin sobrediseño.

## Orden de implementación

1. ADR (este documento). 2. Configurar `Employee Grade`, `ctc` y **permisos de confidencialidad**.
3. Automatizar `Employee → Activity Cost` (incluida normalización de moneda). 4. Validar Timesheets y costos
de Project/PMO. 5. Automatizar `Employee → Proposal Cost Matrix` (promedio por Company+Grade, cada empleado
una vez). 6. Categorías comercializables en Proposal Settings. 7. Adaptar configurador y componentes
requeridos para operar **por categoría**. 8. Pruebas funcionales/económicas/regresión/integridad histórica.
9. Consolidar inventario de configuración y procedimiento de despliegue (staging/producción). 10. `/ship`
(con autorización expresa). **Cada etapa se valida antes de avanzar.**

## Estado de implementación (2026-12-13)

Etapas 1–7 **implementadas** en `erpnext_proposals` (rama `docs/arquitectura-configurador-comercial`,
sobre el commit `39bca45` que cerró las etapas 1–4). Pendiente solo etapa 8 (consolidación final) y
`/ship`. Resumen por etapa:

- **1–4 (commit 39bca45):** propagación `Employee.ctc → Activity Cost` + eventos (`Employee.on_update`,
  `Activity Type.after_insert`, `Activity Cost.validate`) + guard de costo en Timesheet. `utils/labor_cost.py`,
  `tests/test_labor_cost.py` (21).
- **5a (esquema):** `Proposal Cost Matrix` re-clavada a `(Company, Employee Grade)` (campos `company`/`grade`,
  estado `incompleta`, `designation` deprecado); `Quotation Scope Item` + `grade`; `Scope Item` +
  `default_grade`; `Proposal Settings` + tabla `commercial_grades` (child DocType propio `Proposal Commercial
  Grade`).
- **5b (derivación):** `utils/cost_matrix.py` reescrito — `rebuild_cost_matrix()` y `rebuild_cost_matrix_for()`
  desde `Employee.ctc` por `(Company, Grade)`, promedio aritmético (cada empleado una vez), estados
  `ok`/`warning`/`incompleta`/`sin_datos`, conserva `avg_billing_rate`; `get_category_cost(company, grade)`;
  recálculo event-driven en `Employee.on_update` (incluye categoría previa vía `get_doc_before_save`).
  `tests/test_cost_matrix_grade.py` (13).
- **6 (comercializables):** `Proposal Settings.commercial_grades` + helpers en `utils/configurator.py`
  (`get_commercial_grades`, `commercial_grade_options`, `commercial_grade_cost_issues`,
  `assert_commercial_grades_resolvable`, link-query `commercial_grade_query`). Disponibilidad ≠ costo; la
  formalización se bloquea si una categoría comercializable en uso no tiene costo determinado.
  `tests/test_commercial_grades.py` (8).
- **7a (motor económico y consumidores):** materialización (`utils/quotation.py`), resolución y APU
  (`utils/economic_calendar.py` — agregación por `grade`), reporte `profitability_estimate` (columna/QC por
  categoría), `workflow_validations` (warning + bloqueo de formalización), `addendum` (fingerprint incluye
  `grade`), `capture`, `project` (perfil de Task), `catalog_loader` (`default_grade`), reporte
  `costos_estimados_por_designation` (ahora por Company+Grade). **Stub `get_designation_cost` eliminado.**
- **7b (configurador):** `public/js/quotation_configurator.js` captura por `Employee Grade`, ofrece solo las
  categorías comercializables (link-query) y anota las de costo incompleto/inexistente.
- **7c (pruebas):** 15 módulos migrados a categoría; **suite completa 1015 tests en verde**.

## Criterios de aceptación

- **Propagación:** editar `ctc` → `Activity Cost` de todas las actividades con el mismo `costing_rate`;
  `billing_rate` intacto; re-ejecución idempotente (sin duplicados).
- **Eventos:** promoción (submit) propaga el nuevo costo; **cancelación** revierte; alta crea; baja
  (`status`≠Active) excluye del promedio; cambio de `grade` recalcula ambos grades; nuevo `Activity Type`
  genera su `Activity Cost`.
- **Matriz:** promedio por `Company+Grade` con **cada empleado una vez**; `ctc=0`/vacío excluido; categoría
  sin costo válido → `sin_datos` (no un 0 que infle margen); **bloqueo de formalización** sin costo requerido.
- **Timesheets:** borrador con `costing_rate` ya asignado **no** se re-resuelve (comportamiento nativo);
  formalizado **congelado**. PMO consume correctamente.
- **Venta:** `billing_rate`/tarifas de venta inalteradas.
- **Confidencialidad:** el rol comercial no ve costo individual; sí el representativo de categoría.
- **Históricos:** cotizaciones/Timesheets/Projects formalizados **idénticos** tras todos los cambios; sin
  migración de `Designation`.
- **Regresión:** suite económica completa en verde; sin descuadre del puente APU; reproducción documentada
  para staging/producción.

## Consecuencias

- La fuente del costo pasa de `Designation` a `Employee.ctc` (individual) agregada por `Employee Grade`
  (categoría). Proposal Cost Matrix subsiste como **capa de representación por categoría + auditoría**,
  ahora alimentada desde `ctc`.
- Se asume el costo semántico de reutilizar `ctc` como valor horario (documentado) y que procesos nativos de
  HR/Payroll que escriben `ctc` deben integrarse por el mismo evento de propagación (ya contemplado).

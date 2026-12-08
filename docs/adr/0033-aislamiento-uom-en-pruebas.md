# ADR-0033 — UOM del catálogo SAT en pruebas; regularización arquitectónica SUSPENDIDA

## Estado

- **Corrección de UOM en pruebas: Aceptada — 2026-12-05.**
- **Regularización de la arquitectura de pruebas (aislamiento transaccional): SUSPENDIDA — 2026-12-05.**
  Este ADR se conserva como **registro de la investigación y sus hallazgos**. Las piezas de aislamiento
  descritas en "Investigación" se **pilotearon y luego se retiraron**; **no** están implementadas.

## Contexto

Flaky recurrente **«Unit of Measure Nos is disabled»** en la suite de `erpnext_proposals`. Causa raíz
concreta (no "entorno" difuso):

- `facturacion_mexico` está instalada tanto en el **CI** de este app (vía `install-app`) como en el
  **bench compartido** de desarrollo. Su política SAT `enforce_sat_uom_policy` (hook `after_migrate`)
  **deshabilita toda UOM que no pertenezca al catálogo SAT**; `Nos` **no** es UOM SAT → queda
  `enabled=0` **en cada `bench migrate`**. Esta política es **correcta** para el CFDI y **no** se modifica.
- Múltiples archivos de prueba fijaban `uom`/`stock_uom = "Nos"` y solo comprobaban su **existencia**, no
  que estuviera habilitada → sus `setUp` fallaban tras cualquier migrate.
- El CI no lo detectaba de forma estable: instala `facturacion_mexico` (cuyo `after_install` crea las UOM
  SAT y `Nos`) pero el estado de `Nos` dependía de si se había corrido `migrate`.
- Correcciones previas insuficientes: un hook `install.before_tests` que rehabilitaba `Nos`/`_Test UOM`
  **no se ejecutaba** (todas las clases son `unittest.TestCase`, categoría "unspecified", para la que el
  runner de Frappe no corre `before_tests`); y rehabilitar `Nos` **contradecía** la política SAT.

## Decisión (lo que SÍ se implementó en esta intervención)

1. **Las pruebas usan UOM válidas y habilitadas del catálogo SAT**, acordes a la naturaleza de servicio
   de los ítems (literal `"E48 - Servicio"`). Estas UOM las siembra `facturacion_mexico` y la política SAT
   las **mantiene habilitadas**, por lo que la UOM de las pruebas deja de depender del estado de `Nos`.
   La UOM es incidental: **ninguna aserción** la referencia, de modo que la cobertura funcional, económica
   y fiscal se preserva sin cambios.
2. **Se retiró el hook muerto `install.before_tests`** que rehabilitaba `Nos`. `Nos` permanece
   **deshabilitada** conforme a la política SAT; **no** se rehabilita por ningún medio.

`facturacion_mexico`, su política SAT y sus pruebas **permanecen intactas**. No se desinstala ninguna app,
no se crean sitios ni Companies, y no se modifican registros existentes.

## Investigación (hallazgos preservados — piloto SUSPENDIDO, NO implementado)

Durante el piloto se exploró una regularización más amplia del aislamiento de las pruebas. Se decidió
**suspenderla**; se dejan registrados los hallazgos por su valor para una decisión futura:

- **`before_tests` es código muerto** para clases `unittest.TestCase`: el runner de Frappe solo ejecuta
  los hooks `before_tests` para la categoría "integration" (`IntegrationTestCase`).
- **Un `commit` real no se revierte con un `rollback` posterior.** Migrar la clase base no basta por sí
  solo: las clases que crean maestros y confirman transacción **persisten** registros. El aislamiento
  efectivo exigiría prevención explícita de commits inesperados (fallo *antes* de ejecutarse), no una
  advertencia posterior ni la comparación de hashes como sustituto.
- **Contradicción estructural de dos Companies**: `test_economic_calendar` necesita, por diseño, una
  segunda Company **sin** `Proposal Settings` (para las aserciones de "no resuelto"/separación por
  Company), lo que choca con la restricción de **no crear Companies** y no es determinista en un site
  fresco. Esto bloquea una migración uniforme "por construcción" de esa clase.

Las piezas piloteadas para lo anterior —una clase base propia de aislamiento, identificadores únicos por
ejecución, un control preventivo anti-`Nos`, y un paso de CI de doble `migrate`— **se retiraron** y **no**
forman parte del código. La **regularización de la arquitectura de pruebas queda suspendida**; cualquier
retomarla requiere su propio diseño y autorización.

## Consecuencias

- La suite deja de depender de `Nos`: usa UOM SAT habilitadas por `facturacion_mexico`, con `Nos`
  deshabilitada.
- Se conserva íntegra la cobertura (ninguna aserción referencia la UOM).
- Permanece **deuda conocida y aceptada**: las clases siguen siendo `unittest.TestCase` sin aislamiento
  transaccional; los maestros que crean persisten en el site de pruebas. Esto **no** se resolvió en esta
  intervención por decisión explícita (ver "Investigación").

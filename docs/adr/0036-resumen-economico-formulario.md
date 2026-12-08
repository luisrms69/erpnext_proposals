# ADR-0036 — Resumen económico compacto en el formulario de Quotation

## Estado
Aceptada — 2026-12-07.

## Contexto

Se requiere un resumen económico compacto **dentro del formulario** de Quotation (primera pestaña, sobre la
tabla de productos), en tres bloques: resumen económico, composición del costo e indicadores de servicios.
Debe **reutilizar el motor económico**, respetar los **permisos de rentabilidad**, **no** crear campos
persistentes ni **duplicar** cálculos, y no mostrar información desactualizada.

## Decisión

1. **Fuente única reutilizada.** `utils.economic_summary.build_economic_summary` consume
   `report.profitability_estimate.get_profitability_data` (la función central del motor, que ya aplica
   `check_permission("read")` y presenta en la moneda de la Quotation). Solo **deriva** participaciones e
   indicadores por hora; no recalcula costo/ingreso.

2. **Bloques** (sin «Otros costos» — el motor solo tiene mano de obra + compras externas):
   - *Resumen:* venta contractual (`net_total`), costo integrado (`total_cost`), utilidad (`margin`), margen %.
   - *Composición:* mano de obra y compras externas, con importe y **% de participación** sobre el costo total.
   - *Servicios:* horas estimadas, **costo prom./hora** = `labor_cost / horas`, **precio prom./hora**.

3. **Precio prom./hora — criterio A con anti-distorsión.** Ingreso y horas de servicios se restringen a las
   líneas vendidas donde **la mano de obra domina su costo externo** (`labor_cost_línea > external_línea`).
   Así licencias/equipos —y productos con mano de obra **accesoria** (donde el externo domina)— quedan
   excluidos y no distorsionan el indicador. `precio_hora = ingreso_servicios / horas_servicios`.

4. **Sin horas → N/A.** `costo_prom/hora` es `None` si no hay horas; `precio_prom/hora` es `None` si no hay
   horas de servicios. El formulario los muestra como «No aplicable».

5. **Permiso de rentabilidad.** `get_economic_summary` (whitelisted) devuelve `{"permitted": false}` si el
   usuario no tiene rol de gestión de propuestas (System Manager / Proposals Manager); el panel no se muestra.

6. **Presentación sin persistencia.** Panel `<details>` **colapsado por defecto** insertado por JS **arriba de
   la tabla de productos**. No hay campo nuevo. Se re-renderiza en `refresh` y ante cambios de artículos; el
   motor lee el estado **guardado**, por lo que con cambios sin guardar se muestra un aviso para no presentar
   cifras desactualizadas.

## Consecuencias
- Resumen inmediato en el formulario, consistente con el reporte «Rentabilidad Estimada» (misma fuente).
- Cero duplicación de cálculo, cero campos persistentes, permisos respetados.

## Alternativas descartadas
- Recalcular en un endpoint propio (duplicaría la lógica del motor).
- Campo HTML persistente en el DocType (innecesario; se inyecta por JS).
- Incluir «Otros costos» (no existe tal bucket en el motor; se omite por decisión).

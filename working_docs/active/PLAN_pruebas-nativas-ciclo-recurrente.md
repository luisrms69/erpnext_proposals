# Plan de pruebas funcionales NATIVAS — ciclo comercial recurrente/contractual

**Fecha:** 2026-12-02 · **Marco:** ADR-0028/0029/0030/0031 · **Sitio de prueba:** un sitio de desarrollo aislado
**Principio:** validar la viabilidad **con documentos nativos de ERPNext 16.60.0 creados a mano**, ANTES de construir integración/código. Cada prueba confirma una capacidad o **comprueba una limitación**. No se ejecutan todavía (pendiente de autorización).

> Regla: estas pruebas se hacen en la UI nativa (o `bench console` de solo lectura para verificar). No tocan el código de la app. No usan la cotización de pruebas anteriores.

---

## Prueba 1 — Licenciamiento recurrente (PRIORITARIA)

**Objetivo:** demostrar SO (valor contractual completo) + Subscription Plan (tarifa fija negociada) + Subscription (vigencia) + facturación periódica vinculada a la SO.

**Escenario base:** 100 licencias, 8 USD/mes, compromiso 12 m. SO: 100 × **96** = 9,600 USD.

**Pasos (nativos):**
1. Crear Sales Order: qty=100, rate=96 (contractual), net=9,600, impuestos nativos.
2. Crear Subscription Plan `Fixed Rate`, cost=8 USD/mes, billing_interval=Month/1, moneda USD.
3. Crear Subscription: party=cliente, plan anterior (qty=100), start/end = 12 m.
4. Procesar ciclos → generar Sales Invoices.
5. Estampar en cada SI generada `so_detail`/`project` (manual en la prueba) y observar `SO.per_billed`.

**Sub-casos:** (1a) compromiso anual / factura mensual (plan Month/1 → 12×800); (1b) compromiso anual / factura anual (plan Year/1, cost=96 → 1×9,600); (1c) **precio negociado ≠ catálogo** (cost del plan = tarifa negociada); (1d) moneda distinta de base; (1e) impuestos vía plantilla fiscal.

**Criterios de aceptación:**
- [ ] La SO registra el valor contractual completo (9,600), qty=100 reales.
- [ ] La Subscription genera el número correcto de facturas (12×800 o 1×9,600) por la **periodicidad del plan**, independiente del compromiso.
- [ ] Cada SI factura **exactamente la tarifa negociada** (no catálogo).
- [ ] Con `so_detail` poblado, `SO.per_billed` avanza por importe y **llega a 100 %** al completar el plazo, **sin alterar qty ni amount** de la SO.
- [ ] No hay doble compromiso ni doble facturación (la SO es la fuente única de cumplimiento).
- [ ] `Subscription.end_date`/`status` reflejan vigencia/vencimiento.
- [ ] Moneda e impuestos correctos en la SI.

**Limitaciones a comprobar:** (L1) sin override de precio en Plan Detail → ¿basta `cost` fijo del plan? (L2) la SI nativa **no** trae `so_detail`/`project` sola → confirmar que estampándolos avanza `per_billed`.

---

## Prueba 2 — Bolsas de horas

- **2a Prepagada:** SO (horas × tarifa) → SI total; Timesheet (consumo no facturable).
- **2b Por consumo:** SO (tope) → Timesheet facturable → SI; verificar `per_billed`.
- **2c Contrato marco:** Blanket Order (qty horas, from/to) → 2+ SO `against_blanket_order` → `ordered_qty`.

**Criterios:** [ ] SO/BO reflejan horas contratadas y vigencia · [ ] Timesheet registra consumo real y costo · [ ] facturación anticipada y por consumo correctas · [ ] en 2c, `ordered_qty` del BO se descuenta por cada SO.
**Limitación a comprobar:** [ ] "saldo disponible" (qty − Timesheets) es solo consulta; Timesheet **no** decrementa `ordered_qty`.

---

## Prueba 3 — Subcontratación / costo externo

**Pasos:** PO con Item de servicio (`is_stock_item=0`) → PI real contra el PO, con `project`/`cost_center`; Timesheet interno costeado aparte.
**Criterios:** [ ] el costo externo entra al Project **solo** por la PI · [ ] Timesheet interno aporta su costo sin duplicar · [ ] horas de subcontratado (si se registran) van en Timesheet **no costeado** · [ ] estimado (motor) vs real (PI+Timesheet) comparables en el Project.

---

## Prueba 4 — Vencimientos y renovaciones (nativo)

**Pasos:** lista de Subscription filtrada por `status`/`end_date`; Blanket Order por `to_date`; configurar una Notification/Auto Email Report nativa.
**Criterios:** [ ] "por vencer"/"vencida" se obtienen con filtros nativos sin reporte nuevo · [ ] renovación = nueva SO→Subscription (o extensión) queda clara · [ ] no se requiere desarrollo salvo deficiencia concreta identificada.

---

## Prueba 5 — Propuesta mixta

**Pasos:** una SO con líneas `recurring` + `one_time` + `infrastructure`; derivar Subscription (recurrente) y mantener SO/SI (único/infra).
**Criterios:** [ ] cada tipo se factura por su mecanismo · [ ] el Project consolida compromiso y ejecución · [ ] el motor **distribuye** (no incrementa) los importes.

---

## Integraciones pendientes (evaluar DESPUÉS de las pruebas)

1. **Handoff SO→Subscription/Plans** al ganar (no existe conversión nativa).
2. **Puente SI↔SO/Project** (estampar `so_detail`/`project` + tope al 100 %) — integración mínima indispensable.
3. **Materialización del Plan `Fixed Rate` = tarifa negociada** desde la SO (sin Price Lists).
4. **Cotizador Microsoft:** precio unitario **contractual** (periodo × `commitment_months`).
5. **Motor económico:** invertir a **distribución**; alinear base del costo externo.
6. **Print Formats comerciales:** importes contractuales + condiciones de facturación.
7. **Profitability Estimate:** consolidar con el motor único (sin divergencia de horizonte).

**Exclusión:** ingresos diferidos — NO se prueban ni activan (decisión de alcance pendiente de validación del modelo contable).

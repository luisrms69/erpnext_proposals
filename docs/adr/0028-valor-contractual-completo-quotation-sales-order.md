# ADR-0028: Valor contractual completo en Quotation/Sales Order y distribución económica

**Fecha:** 2026-12-02
**Status:** Aceptado (marco conceptual aprobado 2026-12-02). **Implementación pendiente** de pruebas funcionales nativas.
**Rama:** feat/nce-saas-lifecycle → version-16
**Relacionado:** **supersede parcialmente** [ADR-0018 §3](0018-evaluacion-economica-por-periodos.md) (Quotation por periodo); **enmienda** [ADR-0020](0020-contrato-economico-project.md) (base de distribución); alinea [ADR-0017](0017-required-items-modelo-economico-aditivo.md)/[ADR-0024](0024-costo-externo-multimoneda.md) (base del costo). Continúa en [ADR-0029](0029-facturacion-recurrente-subscription.md).

> **⚠️ Enmienda 2026-12-02 (tras prueba funcional + ADR-0029):** la **Quotation** conserva el valor contractual completo de **todos** los renglones (recurrentes y no recurrentes). La **Sales Order** representa el valor contractual completo **solo de los renglones NO recurrentes**; los renglones **recurrentes NO generan Sales Order** — su contrato/facturación vive en **Subscription** (ADR-0029), y el Project consolida la rentabilidad. Una propuesta exclusivamente recurrente **no crea OV**.

---

## Contexto

ADR-0018 §3 fijó que el Quotation Item representaba **una ocurrencia** (p. ej. una mensualidad) y que la cadencia vivía solo en el catálogo; el valor contractual completo (TCV) existía **únicamente** en el motor de Evaluación Económica. En una revisión comercial (caso testigo: 100 licencias × 8 USD/mes × 12 m) se identificó que esto es **comercialmente incorrecto**: Quotation y Sales Order mostraban 2,400 USD (una mensualidad) cuando el compromiso contractual es 28,800 USD, y el PDF entregado al cliente presentaba el importe mensual como total.

## Decisión

1. **Quotation y Sales Order representan el VALOR CONTRACTUAL COMPLETO** mediante campos nativos: `qty` = número real de licencias/unidades; `rate` = **precio unitario contractual** (precio por periodo × plazo comprometido); `amount`/`net_total`/`grand_total` = valor del contrato. Ejemplo: 100 × **96** = 9,600 (no 100 × 8).
2. **El Cotizador Microsoft carga el precio unitario contractual**, no el de un periodo. El catálogo MS ya materializa `commitment_months` (P1Y→12) e intervalo; la tarifa contractual = tarifa por periodo × `commitment_months`.
3. **El motor económico DISTRIBUYE** los importes contratados en el calendario `Mes 0…N` (ingreso y costo), **nunca los incrementa**. Invierte la semántica de ADR-0018 (de "periodo × plazo = TCV" a "TCV ÷ plazo = calendario").
4. **La base del costo externo se alinea con la del ingreso** (contractual por unidad): el congelado (`is_purchase_item` + pricing nativo) se materializa en la misma base para que el margen sea coherente.
5. **La propuesta comercial (PDF)** presenta los importes nativos correctos (TCV) **y explica las condiciones de facturación** (periodicidad, p. ej. "12 facturas de 800/mes").

## Qué queda sustituido

- **ADR-0018 §3** (Quotation por una ocurrencia): **sustituido**. La cadencia sigue infiriéndose del catálogo, pero el **importe** en Quotation/SO ya es contractual.
- **ADR-0018 §6bis** (presentación): el PDF deja de mostrar un importe por periodo como total.
- **ADR-0020**: `Project.estimated_costing` sigue siendo espejo del `total_cost` del motor; cambia la **base** (distribución, no proyección). Sin cambio de contrato de magnitudes.
- **ADR-0017/0024**: intactos en el modelo aditivo; se precisa que ingreso y costo comparten base contractual.

## Consecuencias

- Quotation/SO quedan como **compromiso de registro** único; la facturación recurrente se subordina a ellos ([ADR-0029](0029-facturacion-recurrente-subscription.md)).
- Componentes a corregir (en implementación posterior, no en este ADR): Cotizador Microsoft (`acti_customs/.../microsoft`), resolución/congelado de costo externo, motor `economic_calendar`, Profitability Estimate, Print Formats comerciales, handoff al ganar.
- **Riesgo documentado:** propuestas históricas ya materializadas con la base anterior (por periodo) no se recalculan retroactivamente; su lectura queda bajo la base vigente al congelarse.

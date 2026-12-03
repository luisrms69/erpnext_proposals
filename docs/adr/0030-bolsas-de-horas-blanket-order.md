# ADR-0030: Bolsas de horas y contratos marco (Sales Order + Timesheet; Blanket Order solo liberaciones parciales)

**Fecha:** 2026-12-02
**Status:** Aceptado (marco conceptual aprobado 2026-12-02). **Implementación pendiente** de pruebas funcionales nativas.
**Rama:** feat/nce-saas-lifecycle → version-16
**Relacionado:** complementa [ADR-0028](0028-valor-contractual-completo-quotation-sales-order.md); costo real por [ADR-0031](0031-subcontratacion-costo-externo-buying.md).

---

## Contexto

Las bolsas de horas (consultoría/servicios) requieren controlar horas contratadas, vigencia, consumo real y facturación. Verificado en ERPNext 16.60.0: **Blanket Order (Selling)** aporta `qty` (contratado), `from_date`/`to_date` (vigencia), `rate` (pactado) y `ordered_qty` (consumo por liberaciones), con múltiples SO `against_blanket_order`. **Timesheet** registra el consumo real (`billing_rate`/`costing_rate`, ligado a Project y facturable a Sales Invoice).

## Decisión

1. **Bolsa de horas estándar = Sales Order + Timesheet.** La SO (ADR-0028) representa las horas contratadas (compromiso y tope); el **Timesheet** registra el consumo real.
2. **Blanket Order SOLO para contratos marco con liberaciones parciales** (varias SO en el tiempo contra un mismo compromiso). Es la única función que la SO no cubre nativamente.
3. **Timesheet permanece como mecanismo nativo del consumo real** en todos los casos (no se construye un control paralelo de saldos).

| Caso | Documentos | Blanket Order |
|---|---|---|
| **Prepagada** (factura al inicio) | SO + Timesheet | redundante |
| **Por consumo** (un tramo) | SO (tope) + Timesheet→SI | redundante |
| **Contrato marco, liberaciones múltiples** | **Blanket Order** + N×SO `against_blanket_order` + Timesheet | **aporta** |

## Facturación

- **Anticipada (prepagada):** SO→SI por el total; Timesheet no facturable (control de consumo).
- **Por consumo:** Timesheet facturable → Sales Invoice (`per_billed`).

## Limitación comprobada (a validar en pruebas, no resolver con desarrollo)

- **Timesheet NO decrementa `ordered_qty` de Blanket Order.** "Saldo disponible" = `qty` contratada − horas de Timesheets del Project = **consulta/cálculo nativo**, no enlace automático. Se acepta como consulta; no se construye un contador paralelo.

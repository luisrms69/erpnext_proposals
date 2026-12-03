# ADR-0031: Subcontratación de servicios y costo externo real por Buying nativo (sin duplicidad PI ↔ Timesheet)

**Fecha:** 2026-12-02
**Status:** Aceptado (marco conceptual aprobado 2026-12-02). **Implementación pendiente** de pruebas funcionales nativas.
**Rama:** feat/nce-saas-lifecycle → version-16
**Relacionado:** **extiende** [ADR-0026](0026-eliminacion-abastecimiento-en-propuesta.md) (compra = Buying nativo); costo estimado por [ADR-0017](0017-required-items-modelo-economico-aditivo.md)/[ADR-0024](0024-costo-externo-multimoneda.md).

---

## Contexto

La subcontratación de servicios profesionales externos (consultores, especialistas) y el costo externo real del Project deben manejarse sin reconstruir un ciclo de compras en la propuesta (ADR-0026) y **sin duplicar** el costo entre Purchase Invoice y Timesheet. Verificado en 16.60.0: el módulo **Subcontracting** es de **manufactura** (BOM, suministro de materiales, receipt) — **no** aplica a servicios profesionales.

## Decisión

1. **Subcontratación de servicios = Buying nativo** (Purchase Order con Item de servicio `is_stock_item=0` → Purchase Invoice), **no** el módulo Subcontracting. Confirma y extiende ADR-0026.
2. **Purchase Invoice = fuente ÚNICA del costo externo real**, validada (documento de tercero), contra el PO (compromiso), con `project`/`cost_center` → costo real del Project.
3. **Timesheet costeado = solo esfuerzo INTERNO** (`costing_rate` desde nómina).
4. **No-duplicidad (regla):** el trabajo subcontratado **nunca** carga costo por dos vías. Si se desean registrar horas de un subcontratado para control, se capturan en **Timesheet NO costeado** (`costing_rate=0`); el costo lo aporta exclusivamente la PI.
5. **Cadena:** PO (compromiso: hora/alcance/recurrente) → servicio prestado → **PI real validada** contra el PO (`per_received`/`per_billed`) → costo al Project. **Estimado** (motor, `is_purchase_item`) vs **real** (PI) = rentabilidad real del Project.
6. **Compra recurrente:** la periodicidad del proveedor se maneja con PO (compromiso del plazo) + PIs reales a medida que llegan. **Subscription de compra NO se utiliza** (auto-emitiría PIs que no corresponden a la factura real del tercero).

## Qué queda sustituido

- **Nada se supersede.** Extiende ADR-0026 (que sigue vigente) con la distinción servicios-vs-manufactura y la regla de no-duplicidad PI/Timesheet. Descarta explícitamente Subscription de compra.

## Consecuencias

- La rentabilidad real del Project contrasta costo estimado (propuesta) vs costo real (PI + Timesheet interno), sin doble conteo.

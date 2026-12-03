# ADR-0029: Facturación recurrente con Subscription subordinada a la Sales Order

**Fecha:** 2026-12-02
**Status:** Aceptado (marco conceptual aprobado 2026-12-02). **Implementación pendiente** de pruebas funcionales nativas.
**Rama:** feat/nce-saas-lifecycle → version-16
**Relacionado:** continúa [ADR-0028](0028-valor-contractual-completo-quotation-sales-order.md); **reactiva** el handoff diferido de [ADR-0018 §6](0018-evaluacion-economica-por-periodos.md); modificaciones por [ADR-0019](0019-aplicar-addendum-a-project-existente.md)/[ADR-0020](0020-contrato-economico-project.md).

---

## Contexto

Con el compromiso contractual completo en la SO (ADR-0028), falta el mecanismo de **facturación periódica**. Verificado en ERPNext 16.60.0: **Subscription** es el único generador nativo de facturas recurrentes (`Sales Invoice.allow_auto_repeat` = None → Auto Repeat descartado con evidencia). Subscription, sin embargo, **no se liga nativamente a Sales Order ni a Project** y **factura el `cost` del Subscription Plan** (su `Plan Detail` solo tiene `qty`+`plan`, sin override de precio).

## Decisión

1. **Subscription es el mecanismo de facturación recurrente, SUBORDINADO a la SO.** No es un segundo compromiso: la SO es el contrato de registro; la Subscription es un **planificador de facturación** creado en el handoff, con `start/end` = plazo de la SO y moneda = SO.
2. **Subscription Plan con `price_determination = Fixed Rate` y `cost` = tarifa negociada por periodo**, copiada desde la SO. **No se crean Price Lists por cliente ni por propuesta.**
3. **Reutilización de planes por (Item + punto de precio):** nombre determinista; tarifas repetidas reutilizan plan; una tarifa única crea un registro de plan (ligero) — nunca una Price List.
4. **Puente SI↔SO/Project (integración mínima indispensable):** las Sales Invoice que genera la Subscription se estampan con `so_detail`/`sales_order`/`project` (campos nativos existentes). Efecto: `SO.per_billed` **avanza por importe** y **topa al 100 %**.
5. **Cumplimiento contractual y no-duplicidad:** la **SO** es la fuente única de "cuánto se ha facturado"; al 100 % de `per_billed` no se factura más. Evita que SO y Subscription representen compromisos independientes.
6. **Periodicidad independiente del compromiso:** `Plan.billing_interval` define la frecuencia (mensual, anual, etc.); el compromiso lo fija la ventana de la Subscription = plazo de la SO. Una Subscription por **(cliente, moneda, periodicidad)**; periodicidades distintas → Subscriptions separadas.
7. **Vencimientos/renovaciones por mecanismos nativos:** `Subscription.status` (Trialing/Active/Grace Period/Cancelled/Unpaid/Completed) + `end_date`/`current_invoice_end` + lista filtrable + Notification/Auto Email Report nativos. **No hay auto-renovación**: renovar = nueva Quotation→SO→Subscription o extensión de `end_date`.
8. **Modificaciones contractuales:** mediante el **modelo de adendas existente** (ADR-0019/0020): nueva SO + Subscription ajustada, consolidada en el Project.
9. **Terminación anticipada:** cancelación de la Subscription (`cancel_at_period_end`/Cancelled) + **cierre del compromiso pendiente en la SO** (la SO queda con `per_billed < 100 %` cerrada), sin dejar compromisos abiertos.
10. **Impuestos:** la SI generada aplica la **plantilla fiscal** por compañía/cliente (configuración, no desarrollo).

## Exclusión expresa

**Ingresos diferidos (deferred revenue) NO se implementan ni activan.** Es una **decisión de alcance pendiente** de validación del modelo contable real; los campos nativos (`enable_deferred_revenue`/`service_start/end`) quedan **inactivos** hasta confirmar su operación contable.

## Qué queda sustituido / reactivado

- **Reactiva ADR-0018 §6** (handoff por comportamiento, antes diferido): al ganar, `recurring` → Subscription(+SO compromiso); `one_time`/`infrastructure` permanecen en SO/SI.
- No supersede ADR previos adicionales; es decisión nueva (no existía ADR de Subscription).

## Consecuencias / limitaciones a resolver con pruebas nativas

- **(L1)** Subscription Plan sin override de precio → el precio negociado se materializa como `cost` del plan (decisión 2–3).
- **(L2)** SI de Subscription sin enlace nativo a SO/Project → puente de campos (decisión 4).
- **(L3)** Sin conversión nativa SO→Subscription → el handoff la instancia.
- **(L4)** Sin auto-renovación nativa (decisión 7).

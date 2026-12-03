# ADR-0029: Facturación recurrente con Subscription AUTÓNOMA (sin Sales Order para lo recurrente)

**Fecha:** 2026-12-02 (enmendado el mismo día tras prueba funcional nativa)
**Status:** Aceptado — **implementado y validado** 2026-12-02 (CFs + hook de propagación).
**Rama:** feat/nce-saas-lifecycle → version-16
**Relacionado:** ajusta [ADR-0028](0028-valor-contractual-completo-quotation-sales-order.md); **reactiva** el handoff diferido de [ADR-0018 §6](0018-evaluacion-economica-por-periodos.md); trazabilidad de origen por [ADR-0019](0019-aplicar-addendum-a-project-existente.md)/[ADR-0020](0020-contrato-economico-project.md).

---

## Contexto y corrección del modelo previo

La versión inicial de este ADR proponía **Subscription subordinada a la Sales Order** con un puente `so_detail` para avanzar `per_billed` al 100 %. La **prueba funcional nativa (16.60.0) descartó ese modelo**:

- `Subscription.get_items_from_plans`/`create_invoice` **no referencian Sales Order** (no hay `so_detail`); Subscription es un **facturador recurrente autónomo** por diseño.
- Facturar sucesivamente una línea de OV con cantidad completa **bloquea** (`make_sales_invoice` agota la qty; `over_billing_allowance=0`). Forzar la OV reproducía artificialmente ese problema.
- `Sales Invoice.allow_auto_repeat = None` → Auto Repeat descartado.

**Conclusión:** para operaciones recurrentes **no se genera Sales Order**; la Subscription es el contrato de facturación, y el **Project** (no `per_billed` de una OV) consolida ingreso y rentabilidad.

## Decisión (validada)

1. **Subscription autónoma.** Los renglones recurrentes de la propuesta generan **Subscription + Subscription Plan**; **no** generan Sales Order. Los renglones NO recurrentes generan Sales Order (ADR-0028). Una propuesta exclusivamente recurrente no crea OV.
2. **Subscription Plan `Fixed Rate`** con `cost` = tarifa negociada por periodo; **sin Price Lists** por cliente/propuesta; reutilización por (Item + punto de precio).
3. **Trazabilidad por 2 Custom Fields propios en Subscription** (prefijo `proposal_`, Regla 6 de la política global; autorizados expresamente):
   - `proposal_quotation` (Link → Quotation): la cotización **raíz o addenda** que originó la suscripción — **identidad exacta del origen** (un `Subscription→Project` solo no la identifica: `_resolve_root_quotation` devuelve solo la raíz, nunca la addenda).
   - `proposal_project` (Link → Project): destino de propagación. Derivable de `Quotation.proposal_project`, pero se persiste para propagación directa y robustez.
4. **Propagación del Project a la factura recurrente** — hook `doc_events`/`validate` de Sales Invoice (`utils/subscription.propagate_project_from_subscription`): si la SI proviene de una Subscription con Project resoluble (`proposal_project`, o derivado de `proposal_quotation→proposal_project`), estampa `project` en **cabecera y renglones** (idempotente, solo si vacío) y **conserva el `cost_center` nativo**.
5. **Rentabilidad y cumplimiento por el Project, NO por `per_billed` de una OV:** `Project.total_billed_amount` agrega `Sales Invoice Item.project` (nativo) → reconoce el ingreso recurrente. El cumplimiento del compromiso se sigue por `Subscription.status`/`start/end` y las facturas emitidas.
6. **Periodicidad independiente del compromiso:** `Plan.billing_interval` (frecuencia de factura) vs `Subscription.start/end` (vigencia/compromiso). Una Subscription por **(cliente, moneda, periodicidad)**; periodicidades distintas → Subscriptions separadas.
7. **Vencimientos/renovaciones nativos:** `Subscription.status` + `end_date`/`current_invoice_end` + lista filtrable + Notification/Auto Email Report. **Sin auto-renovación**: renovar = nueva Quotation→Subscription o extender `end_date`.
8. **Modificaciones contractuales** por el modelo de adendas (ADR-0019/0020); la addenda que origina una suscripción queda identificada por `proposal_quotation`.
9. **Impuestos:** la SI recurrente aplica la plantilla fiscal nativa (validado: IVA 16 % sobre 800).

## Exclusión expresa

**Ingresos diferidos (deferred revenue) NO se implementan ni activan** — decisión de alcance pendiente de validación del modelo contable real; campos nativos (`enable_deferred_revenue`/`service_start/end`) **inactivos**.

## Qué queda descartado / reactivado

- **DESCARTADO (por evidencia funcional):** el modelo "Subscription subordinada a la OV + puente `so_detail` + `per_billed` al 100 %" de la versión previa de este ADR.
- **Reactiva ADR-0018 §6** (handoff por comportamiento): `recurring` → Subscription; `one_time`/`infrastructure` → Sales Order/SI; propuesta mixta → varios documentos consolidados en el Project.

## Validación (2026-12-02, sitio de desarrollo secundario, documentos de prueba)

- CFs `Subscription.proposal_project` y `Subscription.proposal_quotation` instalados (fixtures + migrate).
- SI generada por el camino nativo de Subscription (`ACC-SINV-2026-00008`): el hook estampó `project` en **cabecera y renglón** (PROJ-0089), **conservó** `cost_center` (nativo), impuestos 16 %.
- **`Project.total_billed_amount` 0 → 800** → rentabilidad nativa reconoce el ingreso recurrente **sin Sales Order**.
- Consistencia nativa `project↔customer` verificada (ERPNext rechaza Project de otro cliente).

## Integración indispensable (única)

El **hook de propagación de `project`** a la SI de Subscription (decisión 4). Todo lo demás es nativo. Los 2 CFs son metadata propia prefijada; no hay puente `so_detail` ni dependencia de `per_billed`.

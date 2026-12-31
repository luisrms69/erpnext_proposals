# ADR-0041 — Plazo general DERIVADO y de solo lectura (sustituye «Alt 4»)

## Estado

**Aceptada e IMPLEMENTADA — 2026-12-30.** El **plazo general** de la propuesta
(`Quotation.proposal_contract_term_months`) deja de ser una **entrada** (decisión comercial editable) y pasa
a ser un **resultado CALCULADO**, de **solo lectura**, derivado del **mayor compromiso contractual efectivo
de los componentes**. Se recalcula en **cada guardado en Borrador**.

Relaciones: **SUSTITUYE la decisión «Alt 4»** (plazo contractual = decisión comercial sembrada una vez y
editable; ver CHANGELOG «Plazo contractual como decisión comercial»). **Reutiliza** ADR-0018 (precedencia
Item→regla→default), ADR-0028/0029 (distribución/recurrencia), ADR-0039 (matriz de costos / compromiso de
línea) y ADR-0040 (aprovisionamiento/renovación). **No crea campos, tablas ni mecanismos nuevos.**

## Contexto

El modelo «Alt 4» exigía capturar **independientemente** el plazo general del documento y las duraciones
individuales de los componentes, generando **contradicciones** (p. ej. una propuesta con un servicio de 12
meses y plazo general 0, como se observó en SAL-QTN-2026-00148: horizonte económico 12 pero plazo almacenado
0). Como aún **no hay cotizaciones operativas en producción**, es preferible corregir la arquitectura ahora
que conservar una dependencia inadecuada por compatibilidad histórica.

Principios adoptados:

1. Cada **componente** declara sus propias condiciones contractuales y económicas (duración, facturación,
   comportamiento).
2. El **plazo general** es una **consecuencia** de esas condiciones, no un insumo del motor.
3. Agregar, modificar o eliminar **otros** componentes no debe alterar compromisos, facturación ni
   financiamientos ya establecidos de un componente.
4. Los componentes de **entrega única** no adquieren una duración artificial.

## Decisión

### 1. Derivación (no circular)

`proposal_contract_term_months = max(compromiso contractual EFECTIVO de los componentes)`, calculado en
`on_quotation_validate` (`_derive_contract_term`) **después** de materializar las condiciones y **solo en
Borrador** (`docstatus == 0`); en documentos **formalizados** NO se toca (preserva lo materializado).

El compromiso efectivo por línea (`_line_contract_commitment`, **no circular** — no consulta el plazo
general) se decide primero por si la línea **necesita horizonte**:

- **Aportan** horizonte: `recurring` (MRC), `infrastructure` (CAPEX; su duración = amortización) y
  `one_time` **DISTRIBUIDO** (servicio/bolsa que reparte su importe).
- **Entrega única** (`one_time` no distribuido) → **0**, aunque tenga un compromiso materializado desde
  defaults: un producto no adquiere duración artificial.

Para las líneas que aportan horizonte, el valor es: compromiso **explícito** de la línea → término de
**SKU/regla/`default_commitment_months`** (`_commitment_for_item`) → **`default_contract_term_months`** de la
Company (horizonte de un contrato recurrente de plazo uniforme sin compromiso por línea).

Contribuyen los Quotation Items y los Proposal Required Items que **no** sean `sold_mirror` ni paquetes
internos (`auto_generated`, p. ej. PMO): su costo/plazo ya vive en la línea vendida o es interno.

Ciclo de vida: al **agregar/editar/eliminar** componentes (incluido **reducir** o **eliminar** el de mayor
compromiso) el valor se recalcula de cero → siempre refleja el mayor compromiso vigente. **Idempotente**.

### 2. Solo lectura

El campo es de solo lectura en la GUI (`quotation.js`, `set_df_property(..., "read_only", 1)`); el servidor
es la fuente de verdad. **Sin** Property Setter ni cambio de metadata (no se toca el fixture).

### 3. CAPEX: amortización inmune a servicios ajenos (campos existentes)

La amortización del financiamiento usa la **duración PROPIA del CAPEX** = `max(compromiso de las líneas
CAPEX)` (campo existente `proposal_commitment_months`), **no** el plazo general. Así, agregar o quitar un
servicio ajeno —que sí cambia el plazo general— **no** altera las cuotas. En un escenario de **sensibilidad
de duración** (`term != base_term`) se usa el plazo del escenario (variable del análisis). No hay plazo
financiero independiente ni campo nuevo.

### 4. Cinco duraciones distinguidas

Contractual (`proposal_commitment_months` por línea · general derivado) · **facturación**
(`proposal_billing_interval` + count) · **renovación/aprovisionamiento** (término de SKU → offsets de
renovación, ADR-0040) · **horizonte económico** (`economic_horizon_months` = `max(term, labor, …)`) ·
**operativa del proyecto** (`expected_start/end_date` del plan). La renovación del SKU y la periodicidad de
facturación son independientes del compromiso contractual (caso Microsoft NCE preservado).

### 5. Configurador

`_apply_term_default` deja de heredar del plazo general; precarga la duración individual desde el término
propio del Item (SKU recurrente) o la deja vacía (entrega única) → sin dependencia circular ni duración
artificial.

## Consecuencias

- **Se elimina la contradicción** plazo general vs. duraciones individuales: el plazo refleja siempre el
  mayor compromiso.
- El aviso `contract_term_below_commitment` queda **inalcanzable en Borrador** (el plazo cubre por
  construcción el mayor compromiso); permanece solo como defensa de documentos formalizados/legacy.
- Un contrato recurrente/CAPEX **debe** declarar su duración en los componentes (compromiso de línea, término
  de SKU/regla, o `default_commitment_months`/`default_contract_term_months` de la Company); ya **no** se
  captura un plazo por documento.
- **Pruebas:** se trasladó la captura del plazo a los componentes; suite completa **1107/1107** verde,
  incluido un módulo nuevo de ciclo de vida (`test_contract_term_derivation.py`).

## Homologación (staging / producción)

- **Código** (Python/JS) y **assets**: por `bench build` + despliegue estándar; el auto-reload toma el código
  en dev. No hay patch de datos ni de esquema (no se tocan campos/fixtures).
- **Backfill:** al **guardar** cualquier propuesta en Borrador, el plazo se recalcula solo. Las propuestas en
  Borrador existentes que tengan un plazo manual incoherente se **corrigen al primer guardado**. Las
  **formalizadas** no se tocan (se preserva su valor materializado).
- **No requiere** `migrate` para datos ni `export-fixtures`. El PF interno «Rentabilidad Estimada» (ver
  inventario privado) tiene su propia sincronización pendiente, independiente de este ADR.
- **Verificación post-despliegue:** abrir una propuesta en Borrador con un servicio de duración conocida y
  confirmar que «Plazo contractual (meses)» es de solo lectura y refleja el mayor compromiso; comprobar que
  agregar un servicio de mayor duración lo actualiza al guardar y que la amortización de un CAPEX no cambia.

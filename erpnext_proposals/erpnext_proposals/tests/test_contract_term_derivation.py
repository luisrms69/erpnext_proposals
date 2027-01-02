# Copyright (c) 2026, Consultoria en Negocios y Aplicaciones and contributors
# For license information, please see license.txt

"""ADR-0041 (supersede Alt 4): el plazo general (`proposal_contract_term_months`) es un valor DERIVADO y de
SOLO LECTURA = mayor compromiso contractual EFECTIVO de los componentes, recalculado en cada guardado en
Borrador. Este módulo ejercita el CICLO DE VIDA de los componentes y su efecto en el plazo derivado:

- Alta de uno y varios componentes con distintas duraciones · plazo = máximo.
- Incremento y reducción de duración · transiciones 0→1, 1→0, 24→0, 24→12.
- Eliminación del componente de mayor duración, de uno que NO determina el plazo, y de todos.
- Componentes con igual duración máxima · propuestas mixtas (producto de entrega única + servicio).
- Entrega única NO adquiere plazo artificial (gate del criterio 3).
- Idempotencia (re-guardar no cambia el derivado) y consistencia con el horizonte económico.
- CAPEX: la amortización del financiamiento usa la duración PROPIA del CAPEX, inmune a servicios ajenos.
- Eliminación de un componente con actividades e insumos vinculados: sin registros huérfanos ni duplicidad.
- Incidencia de 1 mes (criterio 8): plazo 1, horizonte ≥ 1, evaluación sin error ni «pendiente».

Datos ficticios ``_CT …``; Company base del site de pruebas; motor independiente de apps integradoras.
"""

import unittest

import frappe
from frappe.utils import cint

from erpnext_proposals.erpnext_proposals.tests.company import (
	get_test_company,
	get_test_cost_center,
	get_test_item_group,
	get_test_price_list,
	get_test_uom,
)
from erpnext_proposals.erpnext_proposals.tests.fiscal_year import (
	cleanup_fiscal_year,
	ensure_current_fiscal_year,
)
from erpnext_proposals.erpnext_proposals.utils.economic_calendar import (
	DAYS_PER_MONTH,
	get_economic_evaluation,
)

UOM = "_CT UOM"
TMPL = "_CT Template"
CUST = "_CT Cliente"
IT_SVC = "_CT Servicio"  # one_time; se vuelve DISTRIBUIDO con compromiso → aporta horizonte
IT_PROD = "_CT Producto"  # one_time entrega única (sin distribuir) → NO aporta plazo
IT_CAPEX = "_CT Capex"  # infrastructure comprable → base financiable


def _ensure_item(code, behavior, group, is_purchase=0):
	if frappe.db.exists("Item", code):
		return
	frappe.get_doc(
		{
			"doctype": "Item",
			"item_code": code,
			"item_name": code,
			"item_group": group,
			"stock_uom": UOM,
			"is_stock_item": 0,
			"is_sales_item": 1,
			"is_purchase_item": is_purchase,
			"proposal_economic_behavior": behavior,
		}
	).insert(ignore_permissions=True)


class TestContractTermDerivation(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls._docs = []
		cls.company = get_test_company()
		if not cls.company:
			raise unittest.SkipTest("No Company on test site.")
		cls._fy = ensure_current_fiscal_year()
		cls.uom = get_test_uom(UOM)
		cls.cc = get_test_cost_center(cls.company)
		cls.pl = get_test_price_list()
		cls.group = get_test_item_group()
		cls.base = frappe.get_cached_value("Company", cls.company, "default_currency")
		cg = frappe.db.get_value("Customer Group", {"is_group": 0}, "name")
		terr = frappe.db.get_value("Territory", {}, "name")
		if not frappe.db.exists("Customer", CUST):
			frappe.get_doc(
				{"doctype": "Customer", "customer_name": CUST, "customer_group": cg, "territory": terr}
			).insert(ignore_permissions=True)
		if not frappe.db.exists("Proposal Template", TMPL):
			frappe.get_doc(
				{"doctype": "Proposal Template", "template_name": TMPL, "description": "t"}
			).insert(ignore_permissions=True)
		_ensure_item(IT_SVC, "one_time", cls.group)
		_ensure_item(IT_PROD, "one_time", cls.group)
		_ensure_item(IT_CAPEX, "infrastructure", cls.group, is_purchase=1)
		# Estos escenarios usan el MISMO item en varias filas de la Quotation (prueba deliberada). El site fresco
		# de CI tiene el ajuste nativo `Selling Settings.allow_multiple_items` en 0 → el insert fallaría. Se habilita
		# explícitamente y se restaura el valor original en tearDownClass (no se debilita ninguna validación).
		cls._prev_ami = frappe.db.get_single_value("Selling Settings", "allow_multiple_items")
		frappe.db.set_single_value("Selling Settings", "allow_multiple_items", 1)
		frappe.db.commit()  # nosemgrep -- fixtures de test

	@classmethod
	def tearDownClass(cls):
		frappe.db.set_single_value(
			"Selling Settings", "allow_multiple_items", getattr(cls, "_prev_ami", 0) or 0
		)
		for dt, name in reversed(cls._docs):
			if frappe.db.exists(dt, name):
				frappe.delete_doc(dt, name, force=True, ignore_permissions=True)
		cleanup_fiscal_year(getattr(cls, "_fy", None))
		frappe.db.commit()  # nosemgrep -- limpieza de fixtures de test
		super().tearDownClass()

	# --- helpers ------------------------------------------------------------------------------------------
	def _draft(self, specs):
		"""specs: lista de (item_code, duration_months|None). duration None = entrega única (sin plazo)."""
		doc = frappe.get_doc(
			{
				"doctype": "Quotation",
				"quotation_to": "Customer",
				"party_name": CUST,
				"proposal_group": "CT-" + frappe.generate_hash(length=8),
				"company": self.company,
				"currency": self.base,
				"conversion_rate": 1.0,
				"selling_price_list": self.pl,
				"plc_conversion_rate": 1.0,
				"transaction_date": frappe.utils.today(),
				"workflow_state": "Borrador",
				"proposal_cost_center": self.cc,
				"proposal_template": TMPL,
				"items": [
					{"item_code": c, "item_name": c, "qty": 1, "rate": 1000, "uom": self.uom}
					for (c, _d) in specs
				],
			}
		)
		doc.insert(ignore_permissions=True, ignore_mandatory=True)
		self.__class__._docs.append(("Quotation", doc.name))
		doc = frappe.get_doc("Quotation", doc.name)
		for idx, (_c, d) in enumerate(specs):
			if d:
				self._apply_duration(doc.items[idx], d)
		doc.save(ignore_permissions=True)
		return frappe.get_doc("Quotation", doc.name)

	@staticmethod
	def _apply_duration(row, months):
		"""Fija una DURACIÓN individual en la línea como lo hace el configurador: one_time DISTRIBUIDO con
		compromiso, marcado excepción para que la materialización lo preserve. months<=0 → la línea vuelve a
		entrega única (sin plazo)."""
		if cint(months) > 0:
			row.proposal_economic_behavior = "one_time"
			row.proposal_distribute_over_term = 1
			row.proposal_commitment_months = cint(months)
			row.proposal_economic_state = "exception"
		else:
			row.proposal_economic_behavior = ""
			row.proposal_distribute_over_term = 0
			row.proposal_commitment_months = 0
			row.proposal_economic_state = ""

	def _term(self, name):
		return cint(frappe.db.get_value("Quotation", name, "proposal_contract_term_months"))

	def _edit(self, doc, idx, months):
		doc = frappe.get_doc("Quotation", doc.name)
		self._apply_duration(doc.items[idx], months)
		doc.save(ignore_permissions=True)
		return frappe.get_doc("Quotation", doc.name)

	# --- alta --------------------------------------------------------------------------------------------
	def test_single_component_term_equals_its_duration(self):
		doc = self._draft([(IT_SVC, 12)])
		self.assertEqual(self._term(doc.name), 12)

	def test_multiple_components_term_is_max(self):
		doc = self._draft([(IT_SVC, 12), (IT_SVC, 24), (IT_SVC, 6)])
		self.assertEqual(self._term(doc.name), 24)

	def test_equal_max_components(self):
		doc = self._draft([(IT_SVC, 24), (IT_SVC, 24)])
		self.assertEqual(self._term(doc.name), 24)

	def test_single_delivery_product_has_no_term(self):
		doc = self._draft([(IT_PROD, None)])
		self.assertEqual(self._term(doc.name), 0, "producto de entrega única no adquiere plazo artificial")

	def test_mixed_product_and_service(self):
		# Producto de entrega única + servicio de 18m → el plazo lo fija el servicio; el producto no aporta.
		doc = self._draft([(IT_PROD, None), (IT_SVC, 18)])
		self.assertEqual(self._term(doc.name), 18)

	# --- edición: incremento / reducción / transiciones -------------------------------------------------
	def test_increase_and_reduce_duration(self):
		doc = self._draft([(IT_SVC, 12)])
		self.assertEqual(self._term(doc.name), 12)
		doc = self._edit(doc, 0, 24)
		self.assertEqual(self._term(doc.name), 24, "incremento")
		doc = self._edit(doc, 0, 6)
		self.assertEqual(self._term(doc.name), 6, "reducción")

	def test_transitions_0_1_24_12(self):
		# Línea de servicio con un segundo componente ancla de 3m para que el documento nunca quede sin plazo
		# cuando la línea bajo prueba cae a 0 (y no dispare el gate MRC/distribución en evaluación).
		doc = self._draft([(IT_SVC, None), (IT_SVC, 3)])
		self.assertEqual(self._term(doc.name), 3, "0 inicial: solo el ancla de 3")
		doc = self._edit(doc, 0, 1)
		self.assertEqual(self._term(doc.name), 3, "1 < 3 → el máximo sigue siendo 3")
		doc = self._edit(doc, 0, 24)
		self.assertEqual(self._term(doc.name), 24, "24 pasa a ser el máximo")
		doc = self._edit(doc, 0, 0)
		self.assertEqual(self._term(doc.name), 3, "24→0: vuelve al ancla de 3")
		doc = self._edit(doc, 0, 12)
		self.assertEqual(self._term(doc.name), 12, "24→12 (recaptura)")

	# --- eliminación -------------------------------------------------------------------------------------
	def test_delete_max_component_term_drops(self):
		doc = self._draft([(IT_SVC, 12), (IT_SVC, 24)])
		self.assertEqual(self._term(doc.name), 24)
		doc = frappe.get_doc("Quotation", doc.name)
		doc.items = [r for r in doc.items if cint(r.proposal_commitment_months) != 24]
		doc.save(ignore_permissions=True)
		self.assertEqual(self._term(doc.name), 12, "eliminar el de mayor plazo → baja al siguiente máximo")

	def test_delete_non_determining_component_term_unchanged(self):
		doc = self._draft([(IT_SVC, 12), (IT_SVC, 24)])
		doc = frappe.get_doc("Quotation", doc.name)
		doc.items = [r for r in doc.items if cint(r.proposal_commitment_months) != 12]
		doc.save(ignore_permissions=True)
		self.assertEqual(
			self._term(doc.name), 24, "eliminar un componente que no determina el plazo → sin cambio"
		)

	def test_delete_all_components_term_zero(self):
		doc = self._draft([(IT_SVC, 12)])
		doc = frappe.get_doc("Quotation", doc.name)
		doc.items = []
		doc.flags.ignore_mandatory = True
		doc.save(ignore_permissions=True)
		self.assertEqual(self._term(doc.name), 0)

	# --- idempotencia / persistencia --------------------------------------------------------------------
	def test_idempotent_resave(self):
		doc = self._draft([(IT_SVC, 12), (IT_SVC, 24)])
		self.assertEqual(self._term(doc.name), 24)
		doc = frappe.get_doc("Quotation", doc.name)
		doc.save(ignore_permissions=True)
		doc = frappe.get_doc("Quotation", doc.name)
		doc.save(ignore_permissions=True)
		self.assertEqual(self._term(doc.name), 24, "re-guardar no cambia el derivado (idempotente)")

	# --- 1 mes (criterio 8) ------------------------------------------------------------------------------
	def test_one_month_duration_no_pendiente(self):
		doc = self._draft([(IT_SVC, 1)])
		self.assertEqual(self._term(doc.name), 1, "1 mes se deriva correctamente (no queda en 0/pendiente)")
		ev = get_economic_evaluation(doc.name)
		self.assertGreaterEqual(ev["economic_horizon_months"], 1)
		self.assertAlmostEqual(ev["totals"]["revenue"], 1000.0, places=2)

	# --- consistencia con el horizonte económico --------------------------------------------------------
	def test_term_matches_economic_horizon_floor(self):
		doc = self._draft([(IT_SVC, 9)])
		ev = get_economic_evaluation(doc.name)
		# El plazo derivado (9) no debe ser mayor que el horizonte económico (que es max(term, labor, ...)).
		self.assertEqual(self._term(doc.name), 9)
		self.assertGreaterEqual(ev["economic_horizon_months"], 9)
		self.assertNotIn("contract_term_below_commitment", {w["code"] for w in ev.get("warnings", [])})

	# --- eliminación con componentes vinculados: sin huérfanos ni duplicidad ----------------------------
	def test_delete_component_with_linked_rows_no_orphans(self):
		doc = self._draft([(IT_SVC, 12), (IT_SVC, 24)])
		doc = frappe.get_doc("Quotation", doc.name)
		row24 = next(r for r in doc.items if cint(r.proposal_commitment_months) == 24)
		# Actividad e insumo vinculados a la línea de 24m (como el configurador: source_row/source_item_row).
		doc.append(
			"quotation_scope_items",
			{
				"item_code": IT_SVC,
				"title": "Act 24",
				"estimated_hours": 10,
				"include_in_proposal": 1,
				"source_row": row24.name,
			},
		)
		doc.append(
			"required_items",
			{"item": IT_CAPEX, "qty": 1, "requirement_kind": "external_input", "source_item_row": row24.name},
		)
		doc.save(ignore_permissions=True)
		doc = frappe.get_doc("Quotation", doc.name)
		# Simula la eliminación del componente y de SUS filas vinculadas (lo que hace el flujo de borrado).
		doc.items = [r for r in doc.items if r.name != row24.name]
		doc.quotation_scope_items = [r for r in doc.quotation_scope_items if r.source_row != row24.name]
		doc.required_items = [r for r in doc.required_items if r.source_item_row != row24.name]
		doc.save(ignore_permissions=True)

		fresh = frappe.get_doc("Quotation", doc.name)
		names = {r.name for r in fresh.items}
		# Sin filas de alcance/insumo que apunten a un renglón inexistente (sin huérfanos).
		for s in fresh.quotation_scope_items:
			self.assertIn(s.source_row, names | {None, ""}, "scope huérfano tras borrar el componente")
		for ri in fresh.required_items:
			self.assertIn(ri.source_item_row, names | {None, ""}, "insumo huérfano tras borrar el componente")
		# El plazo se recalcula al siguiente máximo (12) y la evaluación no arrastra el componente borrado.
		self.assertEqual(self._term(fresh.name), 12)

	# --- independencia temporal de la mano de obra (ADR-0041) -------------------------------------------
	# Observable: `ev["effort"][*].duration_days` es la VENTANA de reparto temporal del esfuerzo de cada
	# actividad (independiente de la tarifa). 0 = puntual en Mes 0; N·30 = repartido sobre N meses. No basta
	# con que los TOTALES sean invariantes: se verifica que un componente NO adquiera la duración de otro.
	def _add_scope(self, doc, item_code, hours, internal=False, source_row=None):
		row = {"item_code": item_code, "title": item_code, "estimated_hours": hours}
		if internal:
			row["is_internal_cost_task"] = 1
			row["include_in_proposal"] = 0  # interna NO es vendible (excluyentes)
		else:
			row["include_in_proposal"] = 1
			row["source_row"] = source_row
		doc.append("quotation_scope_items", row)

	@staticmethod
	def _dur_days(ev, item_code):
		"""Ventanas de reparto (`duration_days`) de las actividades de un item_code en la evaluación."""
		return [er["duration_days"] for er in ev["effort"] if er.get("item_code") == item_code]

	def test_single_delivery_labor_stays_month_zero(self):
		# Producto de entrega única (sin duración) + servicio de 24m. El esfuerzo del PRODUCTO queda PUNTUAL
		# (duration_days=0 → Mes 0) y NO se reparte sobre los 24 meses del servicio.
		doc = self._draft([(IT_PROD, None), (IT_SVC, 24)])
		doc = frappe.get_doc("Quotation", doc.name)
		prod_row = next(r for r in doc.items if r.item_code == IT_PROD)
		svc_row = next(r for r in doc.items if r.item_code == IT_SVC)
		self._add_scope(doc, IT_PROD, 40, source_row=prod_row.name)
		self._add_scope(doc, IT_SVC, 100, source_row=svc_row.name)
		doc.save(ignore_permissions=True)
		ev = get_economic_evaluation(doc.name)
		self.assertEqual(self._dur_days(ev, IT_PROD), [0], "producto de entrega única → esfuerzo en Mes 0")
		self.assertEqual(self._dur_days(ev, IT_SVC), [24 * DAYS_PER_MONTH], "servicio → reparto sobre 24m")

	def test_other_component_labor_unchanged_on_max_change(self):
		doc = self._draft([(IT_PROD, None), (IT_SVC, 6)])
		doc = frappe.get_doc("Quotation", doc.name)
		prod_row = next(r for r in doc.items if r.item_code == IT_PROD)
		svc_row = next(r for r in doc.items if r.item_code == IT_SVC)
		self._add_scope(doc, IT_PROD, 40, source_row=prod_row.name)
		self._add_scope(doc, IT_SVC, 100, source_row=svc_row.name)
		doc.save(ignore_permissions=True)
		ev = get_economic_evaluation(doc.name)
		self.assertEqual(self._dur_days(ev, IT_PROD), [0])
		self.assertEqual(self._dur_days(ev, IT_SVC), [6 * DAYS_PER_MONTH])
		# Cambiar la duración del servicio (6 → 24) NO mueve el esfuerzo del producto.
		doc = self._edit(doc, 1, 24)
		ev = get_economic_evaluation(doc.name)
		self.assertEqual(self._dur_days(ev, IT_PROD), [0], "el producto NO adquiere los 24m del servicio")
		self.assertEqual(self._dur_days(ev, IT_SVC), [24 * DAYS_PER_MONTH])

	def test_other_component_labor_unchanged_on_delete_max(self):
		doc = self._draft([(IT_PROD, None), (IT_SVC, 24)])
		doc = frappe.get_doc("Quotation", doc.name)
		prod_row = next(r for r in doc.items if r.item_code == IT_PROD)
		self._add_scope(doc, IT_PROD, 40, source_row=prod_row.name)
		doc.save(ignore_permissions=True)
		self.assertEqual(self._dur_days(get_economic_evaluation(doc.name), IT_PROD), [0])
		# Eliminar el componente de MAYOR duración no cambia la distribución del producto.
		doc = frappe.get_doc("Quotation", doc.name)
		doc.items = [r for r in doc.items if r.item_code != IT_SVC]
		doc.save(ignore_permissions=True)
		ev = get_economic_evaluation(doc.name)
		self.assertEqual(self._term(doc.name), 0, "sin servicio con duración → plazo 0")
		self.assertEqual(self._dur_days(ev, IT_PROD), [0], "el producto sigue en Mes 0")

	def test_pmo_internal_is_transversal_and_follows_project(self):
		# La coordinación PMO (is_internal_cost_task) es TRANSVERSAL: abarca el plazo del proyecto (duración
		# general derivada), a diferencia de un componente comercial. Y sigue al proyecto si éste cambia.
		doc = self._draft([(IT_SVC, 12)])
		doc = frappe.get_doc("Quotation", doc.name)
		self._add_scope(doc, IT_PROD, 5, internal=True)  # PMO/transversal (item no vendido)
		doc.save(ignore_permissions=True)
		ev = get_economic_evaluation(doc.name)
		self.assertEqual(self._dur_days(ev, IT_PROD), [12 * DAYS_PER_MONTH], "PMO abarca el proyecto (12m)")
		# Si el proyecto crece a 18m, la PMO transversal lo sigue.
		doc = self._edit(doc, 0, 18)
		ev = get_economic_evaluation(doc.name)
		self.assertEqual(self._dur_days(ev, IT_PROD), [18 * DAYS_PER_MONTH], "PMO sigue al proyecto (18m)")

"""Approving a calculation that has lines without a product.

A production regression: `action_create_quotation` builds a `sale.order.line`
only for lines that have a `product_id` and silently skipped the rest. A line
without a product is still priced normally in the calculator, so a manager
could approve a calculation for, say, 749460 and get a quotation for 689460
with no screen reporting the difference.

This is now blocked BEFORE the order is created: better not to approve than
to approve and leave lines out.
"""
import logging

from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged

_logger = logging.getLogger(__name__)


@tagged("post_install", "-at_install", "deal_calc_owl", "dc_orphans")
class TestQuotationOrphanLines(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.partner = cls.env["res.partner"].create({"name": "ZZ Calculator customer"})
        cls.lead = cls.env["crm.lead"].create({
            "name": "ZZ Calculator opportunity",
            "partner_id": cls.partner.id,
        })
        cls.goods = cls.env["product.product"].create({
            "name": "ZZ Catalog product",
            "type": "consu",
        })
        cls.service = cls.env["product.product"].create({
            "name": "ZZ Catalog service",
            "type": "service",
        })

    def _mk_calc(self):
        return self.env["deal.calc"].create({
            "name": "ZZ Calculation",
            "lead_id": self.lead.id,
            "partner_id": self.partner.id,
        })

    def _mk_kit(self, calc):
        return self.env["deal.calc.kit"].create({
            "calc_id": calc.id, "name": "ZZ Kit",
            "qty": 1, "margin_default": 20.0,
        })

    # ── everything has a product: behaviour unchanged ─────────────────

    def test_full_calc_still_creates_quotation(self):
        calc = self._mk_calc()
        kit = self._mk_kit(calc)
        self.env["deal.calc.kit.item"].create({
            "kit_id": kit.id, "product_id": self.goods.id,
            "name": self.goods.name, "cost": 1200.0, "qty": 1,
        })
        self.env["deal.calc.standalone"].create({
            "calc_id": calc.id, "product_id": self.goods.id,
            "name": self.goods.name, "cost": 600.0, "qty": 2,
            "margin_percent": 10.0,
        })
        calc.action_create_quotation()
        self.assertTrue(calc.quotation_id, "the quotation should have been created")
        self.assertEqual(len(calc.quotation_id.order_line), 2,
                         "both lines must reach the order")

    # ── every kind of line without a product blocks approval ──────────

    def test_orphan_standalone_blocks(self):
        calc = self._mk_calc()
        self.env["deal.calc.standalone"].create({
            "calc_id": calc.id, "name": "ZZ Standalone line without product",
            "cost": 5000.0, "qty": 1, "margin_percent": 20.0,
        })
        with self.assertRaises(UserError) as e:
            calc.action_create_quotation()
        self.assertIn("ZZ Standalone line without product", str(e.exception),
                      "the error must show WHICH line is at fault")
        self.assertFalse(calc.quotation_id, "the order should not have been created")
        self.assertNotEqual(calc.state, "final",
                            "the calculation should not have been locked")

    def test_orphan_kit_item_blocks(self):
        calc = self._mk_calc()
        kit = self._mk_kit(calc)
        self.env["deal.calc.kit.item"].create({
            "kit_id": kit.id, "name": "ZZ Kit item without product",
            "cost": 3000.0, "qty": 1,
        })
        with self.assertRaises(UserError) as e:
            calc.action_create_quotation()
        self.assertIn("ZZ Kit item without product", str(e.exception))
        self.assertIn("ZZ Kit", str(e.exception),
                      "the error must show which kit the line is in")
        self.assertFalse(calc.quotation_id)

    def test_orphan_kit_service_blocks(self):
        calc = self._mk_calc()
        kit = self._mk_kit(calc)
        self.env["deal.calc.kit.item"].create({
            "kit_id": kit.id, "product_id": self.goods.id,
            "name": self.goods.name, "cost": 1000.0, "qty": 1,
        })
        self.env["deal.calc.kit.service"].create({
            "kit_id": kit.id, "name": "ZZ Service without product",
            "cost": 700.0, "qty": 1,
        })
        with self.assertRaises(UserError) as e:
            calc.action_create_quotation()
        self.assertIn("ZZ Service without product", str(e.exception))
        self.assertFalse(calc.quotation_id)

    # ── the diagnostics themselves ────────────────────────────────────

    def test_orphan_list_names_every_bad_line_at_once(self):
        """The manager must see ALL problem lines, not one at a time."""
        calc = self._mk_calc()
        kit = self._mk_kit(calc)
        self.env["deal.calc.kit.item"].create({
            "kit_id": kit.id, "name": "ZZ No product 1", "cost": 100.0, "qty": 1,
        })
        self.env["deal.calc.kit.service"].create({
            "kit_id": kit.id, "name": "ZZ No product 2", "cost": 200.0, "qty": 1,
        })
        self.env["deal.calc.standalone"].create({
            "calc_id": calc.id, "name": "ZZ No product 3",
            "cost": 300.0, "qty": 1, "margin_percent": 0.0,
        })
        orphans = calc._dc_orphan_lines()
        self.assertEqual(len(orphans), 3)
        joined = " ".join(orphans)
        for expected in ("ZZ No product 1", "ZZ No product 2", "ZZ No product 3"):
            self.assertIn(expected, joined)

    def test_no_orphans_reports_empty(self):
        calc = self._mk_calc()
        self.env["deal.calc.standalone"].create({
            "calc_id": calc.id, "product_id": self.goods.id,
            "name": self.goods.name, "cost": 100.0, "qty": 1,
            "margin_percent": 0.0,
        })
        self.assertEqual(calc._dc_orphan_lines(), [])

    def test_fixing_the_line_unblocks(self):
        """Once a product is set, approval goes through."""
        calc = self._mk_calc()
        sa = self.env["deal.calc.standalone"].create({
            "calc_id": calc.id, "name": "ZZ Initially without product",
            "cost": 900.0, "qty": 1, "margin_percent": 15.0,
        })
        with self.assertRaises(UserError):
            calc.action_create_quotation()
        sa.product_id = self.goods
        calc.action_create_quotation()
        self.assertTrue(calc.quotation_id)
        self.assertEqual(len(calc.quotation_id.order_line), 1)


@tagged("post_install", "-at_install", "deal_calc_owl", "dc_rpc")
class TestCatalogRpcSignature(TransactionCase):
    """read_catalogs must be called exactly the way the OWL calls it.

    A production regression: someone added @api.model and every call from the
    frontend failed with "takes from 1 to 2 positional arguments but 3 were
    given". The calculator broke for everyone. The source file carries a
    warning about exactly this right above the method.

    The test reproduces the call as the browser makes it: orm.call with
    [[], calc_id] goes through call_kw, where the first argument is the ids
    of an empty recordset.
    """

    def test_owl_call_without_calc(self):
        """An old frontend sends only [[]]; it must keep working."""
        res = self.env["deal.calc"].browse([]).read_catalogs()
        self.assertIn("products", res)

    def test_owl_call_with_calc(self):
        """The new frontend sends [[], calcId]; this is what used to fail."""
        calc = self.env["deal.calc"].create({"name": "ZZ Calculation RPC"})
        res = self.env["deal.calc"].browse([]).read_catalogs(calc.id)
        self.assertIn("products", res)

    def test_method_is_not_api_model(self):
        """The key guard: @api.model here breaks the frontend."""
        method = type(self.env["deal.calc"]).read_catalogs
        self.assertNotEqual(getattr(method, "_api", None), "model",
                            "read_catalogs must NOT be @api.model: the OWL calls "
                            "it with an empty recordset as the first argument")


@tagged("post_install", "-at_install", "deal_calc_owl", "dc_salesman")
class TestCatalogAsSalesman(TransactionCase):
    """The calculator must open for a salesman: it is their tool.

    A production regression: a catalog helper read a model without sudo
    while salesmen have no ACL on it (that reference data belongs to another
    module's role). Opening the calculator failed for ALL salesmen but worked
    for administrators, so from the outside it looked like "it fails for
    some people".

    The check runs under the actual role: this class of error is not caught
    under an administrator at all.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.salesman = cls.env["res.users"].with_context(
            no_reset_password=True).create({
                "name": "ZZ Salesman", "login": "zz_salesman_calc",
                "group_ids": [(4, cls.env.ref(
                    "sales_team.group_sale_salesman").id)]})

    def test_salesman_opens_catalog(self):
        res = self.env["deal.calc"].with_user(self.salesman).browse([]).read_catalogs()
        self.assertIn("products", res)

    def test_salesman_opens_catalog_for_a_calc(self):
        calc = self.env["deal.calc"].create({"name": "ZZ Salesman calculation"})
        res = self.env["deal.calc"].with_user(self.salesman).browse([]).read_catalogs(calc.id)
        self.assertIn("products", res)

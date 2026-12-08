"""The price of an existing line on a confirmed order is not reset to the product card.

In a production regression, fixing a line quantity from 18 to 6 dropped the
line price from 2540 to a placeholder 1. Odoo 19 core treats a price as manual
only when technical_price_unit differs from price_unit, and `create` with
price_unit makes them equal. The calculator creates quotation lines exactly
that way, so every change of quantity or product recomputed the price from
the product card, which held a placeholder price of 1.

A product change is not tested separately: core does not let a confirmed line
change its product (`product_updatable`: `sale_project` for services,
`sale_stock` when there are moves), and the recomputation path is the same as
for quantity.
"""
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "deal_calc_owl", "dc_keep_price")
class TestConfirmedPriceKept(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.partner = cls.env["res.partner"].create({"name": "ZZ Quotation price customer"})
        Product = cls.env["product.product"]
        # A card with a placeholder price of 1, as in a live database.
        cls.licence = Product.create({
            "name": "ZZ Licence", "type": "service", "list_price": 1.0,
        })
        cls.carded = Product.create({
            "name": "ZZ Service with card price", "type": "service",
            "list_price": 1500.0,
        })

    def _confirmed_line(self):
        """A line as the calculator builds it: create with an explicit price,
        then confirm the order."""
        order = self.env["sale.order"].create({"partner_id": self.partner.id})
        line = self.env["sale.order.line"].create({
            "order_id": order.id,
            "product_id": self.licence.id,
            "product_uom_qty": 18.0,
            "price_unit": 2540.0,
        })
        order.action_confirm()
        self.assertEqual(order.state, "sale")
        self.assertEqual(
            line.technical_price_unit, line.price_unit,
            "precondition: for core the calculator price is not manual")
        return line

    def test_01_qty_change_keeps_price(self):
        line = self._confirmed_line()
        line.product_uom_qty = 6.0
        self.assertEqual(line.price_unit, 2540.0,
                         "fixing the quantity must not reset the price")
        self.assertEqual(line.price_subtotal, 6 * 2540.0)

    def test_02_qty_change_in_form_keeps_price(self):
        """Form path: onchange computes on a copy of the line that has `_origin`."""
        line = self._confirmed_line()
        res = line.onchange(
            {"product_uom_qty": 6.0}, ["product_uom_qty"],
            {"product_uom_qty": {}, "price_unit": {}},
        )
        self.assertEqual(
            res.get("value", {}).get("price_unit", line.price_unit), 2540.0,
            "the form must not fill in the card price")

    def test_03_new_line_takes_card_price(self):
        line = self._confirmed_line()
        new = self.env["sale.order.line"].create({
            "order_id": line.order_id.id,
            "product_id": self.carded.id,
            "product_uom_qty": 1.0,
        })
        self.assertTrue(new.price_unit,
                        "a new line still takes the card price, not 0")

    def test_04_explicit_update_prices_still_works(self):
        line = self._confirmed_line()
        line.order_id.action_update_prices()
        self.assertNotEqual(line.price_unit, 2540.0,
                            "an explicit “Update prices” stays under the user's control")

"""Extension on sale.order.line to carry the manager-to-buyer note.

The note travels from `deal.calc.kit.item` / `kit.service` / `standalone`
(written by the sales manager in the OWL calculator) into the SO line at
quotation creation. From there a downstream purchasing module can read
`dc_manager_note` (for example via `stock.move.sale_line_id`) and show it
to the buyer.

`copy=False` so duplicating the SO does not carry the note over — notes
are tied to the original deal context.
"""
from odoo import fields, models


class SaleOrderLine(models.Model):
    _inherit = "sale.order.line"

    dc_manager_note = fields.Text(
        string="Manager comment",
        copy=False,
        help=(
            "Note from the sales manager to the purchasing team (for example: "
            "'no substitutes', 'supplier X only'). Filled in when the quotation "
            "is created from the deal calculator and passed on to purchasing."
        ),
    )

    def _compute_price_unit(self):
        """Keep the price of an existing line on a confirmed order.

        Odoo 19 core treats a price as manual only when technical_price_unit
        differs from price_unit, and `create` with price_unit makes them equal.
        The calculator (`deal.calc.action_create_quotation`) creates quotation
        lines exactly that way, so core sees its price as coming from the
        pricelist: every change of quantity, product or unit recomputes it from
        the product card, where a database may hold a placeholder price. In a
        production regression, fixing a quantity dropped a line price to the
        placeholder.

        On a confirmed order the price is agreed, so an existing line keeps it.
        A new line (no `_origin`) takes the product-card price as before; an
        explicit "Update prices" (`force_price_recomputation`) behaves as in
        core. Core collects the `@api.depends` of all implementations along
        the MRO, so they need not be repeated here.
        """
        if self.env.context.get("force_price_recomputation"):
            return super()._compute_price_unit()
        kept = self.filtered(
            lambda line: line._origin.id and line.order_id.state == "sale")
        return super(SaleOrderLine, self - kept)._compute_price_unit()

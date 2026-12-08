from odoo import _, api, exceptions, fields, models

from .deal_calc_kit_item import VAT_RATE, compute_sell_vat


class DealCalcKitService(models.Model):
    _name = "deal.calc.kit.service"
    _description = "Deal Calculator — Service in Kit (0% Margin)"
    _inherit = ["deal.calc.lock.mixin"]
    _order = "kit_id, sequence, id"

    kit_id = fields.Many2one(
        "deal.calc.kit", string="Kit", required=True, ondelete="cascade"
    )
    calc_id = fields.Many2one(
        "deal.calc", related="kit_id.calc_id", store=True, index=True
    )
    kit_qty = fields.Integer(related="kit_id.qty", string="Kit count")
    sequence = fields.Integer(default=10)
    product_id = fields.Many2one(
        "product.product",
        string="Catalog item",
        domain=[("type", "=", "service")],
    )
    name = fields.Char(string="Name", required=True)
    cost = fields.Float(string="Purchase incl. VAT", digits=(16, 2))
    qty = fields.Integer(string="Qty in kit", default=1)

    # Manager-to-buyer comment — flows through action_create_quotation.
    manager_note = fields.Text(string="Comment for purchaser")

    sell_vat_unit = fields.Float(
        string="Price incl. VAT per pc",
        compute="_compute_totals",
        digits=(16, 2),
        store=True,
    )
    sell_novat_unit = fields.Float(
        string="Price excl. VAT per pc",
        compute="_compute_totals",
        digits=(16, 2),
        store=True,
    )
    subtotal_qty = fields.Integer(
        string="Total pcs", compute="_compute_totals", store=True
    )
    total_sell_vat = fields.Float(
        string="Amount incl. VAT",
        compute="_compute_totals",
        digits=(16, 2),
        store=True,
    )
    total_cost = fields.Float(
        string="Procurement amount",
        compute="_compute_totals",
        digits=(16, 2),
        store=True,
    )

    @api.constrains("qty")
    def _check_qty(self):
        for rec in self:
            if rec.qty < 1:
                raise exceptions.ValidationError(_("Quantity must be ≥ 1"))

    @api.onchange("product_id")
    def _onchange_product_id(self):
        if self.product_id:
            self.name = self.product_id.display_name
            self.cost = self.product_id.product_tmpl_id.dc_cost_vat or 0.0

    @api.depends("cost", "qty", "kit_id.qty", "kit_id.calc_id.final_price_override")
    def _compute_totals(self):
        for rec in self:
            # Services get CEIL6 rounding too: 0 margin, but the VAT-inclusive price is
            # rounded up to the nearest 6, like goods (matches the original Excel
            # calculator). compute_sell_vat(cost, 0) == ceil6(cost).
            # Exception: a calculation with a manual final price has the
            # multiple-of-6 rule switched off, and the service goes at exactly its cost.
            round6 = not rec.kit_id.calc_id.final_price_override
            sell_vat = compute_sell_vat(rec.cost or 0.0, 0.0, round6=round6)
            rec.sell_vat_unit = sell_vat
            rec.sell_novat_unit = sell_vat / VAT_RATE if sell_vat else 0.0
            rec.subtotal_qty = (rec.qty or 0) * (rec.kit_id.qty or 0)
            rec.total_sell_vat = sell_vat * rec.subtotal_qty
            rec.total_cost = (rec.cost or 0.0) * rec.subtotal_qty

    def write(self, vals):
        res = super().write(vals)
        if {"qty", "cost"} & vals.keys():
            kits = self.mapped("kit_id")
            if kits:
                kits.with_context(deal_calc_skip_reset=True).write({"target_price_novat": 0.0})
        return res

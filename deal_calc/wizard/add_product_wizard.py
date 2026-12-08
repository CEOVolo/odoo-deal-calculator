from odoo import api, fields, models


class AddProductWizard(models.TransientModel):
    _name = "deal.calc.add.product.wizard"
    _description = "Deal Calculator — Add Standalone Product"

    calc_id = fields.Many2one("deal.calc", required=True)
    product_id = fields.Many2one(
        "product.product",
        string="Product",
        required=True,
        domain="[('type', '!=', 'service'), ('active', '=', True)]",
    )
    qty = fields.Integer(string="Quantity", default=1)
    margin_percent = fields.Float(string="Margin %", digits=(5, 2), default=0.0)
    cost_preview = fields.Float(
        related="product_id.product_tmpl_id.dc_cost_vat",
        string="Purchase incl. VAT",
        readonly=True,
    )

    def action_confirm(self):
        self.ensure_one()
        cost = self.product_id.product_tmpl_id.dc_cost_vat or 0.0
        self.env["deal.calc.standalone"].create({
            "calc_id": self.calc_id.id,
            "product_id": self.product_id.id,
            "name": self.product_id.display_name,
            "cost": cost,
            "qty": max(1, self.qty),
            "margin_percent": self.margin_percent or 0.0,
        })
        return {"type": "ir.actions.act_window_close"}

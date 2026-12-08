from odoo import api, fields, models


class AddServiceWizard(models.TransientModel):
    _name = "deal.calc.add.service.wizard"
    _description = "Deal Calculator — Add Service to Kit"

    kit_id = fields.Many2one("deal.calc.kit", required=True)
    product_id = fields.Many2one(
        "product.product",
        string="Service",
        required=True,
        domain="[('type', '=', 'service'), ('active', '=', True)]",
    )
    qty = fields.Integer(string="Qty in kit", default=1)
    cost_preview = fields.Float(
        related="product_id.product_tmpl_id.dc_cost_vat",
        string="Purchase incl. VAT",
        readonly=True,
    )

    def action_confirm(self):
        self.ensure_one()
        cost = self.product_id.product_tmpl_id.dc_cost_vat or 0.0
        self.env["deal.calc.kit.service"].create({
            "kit_id": self.kit_id.id,
            "product_id": self.product_id.id,
            "name": self.product_id.display_name,
            "cost": cost,
            "qty": max(1, self.qty),
        })
        return {"type": "ir.actions.act_window_close"}

from odoo import _, api, fields, models


class AddKitWizard(models.TransientModel):
    _name = "deal.calc.add.kit.wizard"
    _description = "Deal Calculator — Add Kit from Template"

    calc_id = fields.Many2one("deal.calc", required=True)
    kit_type_filter = fields.Selection(
        [("all", "All"), ("standard", "Standard"), ("premium", "Premium")],
        string="Type",
        default="all",
    )
    product_tmpl_id = fields.Many2one(
        "product.template",
        string="Template",
        required=True,
        domain="[('sale_ok', '=', True), ('bom_ids.type', '=', 'phantom'), ('active', '=', True), "
               "('dc_kit_type', '=', kit_type_filter) if kit_type_filter != 'all' else ('id', '!=', False)]",
    )
    qty = fields.Integer(string="Kit count", default=1)
    margin_default = fields.Float(string="Margin %", digits=(5, 2), default=0.0)

    preview_ids = fields.Many2many(
        "mrp.bom.line",
        compute="_compute_preview_ids",
        string="Template composition",
    )

    @api.onchange("kit_type_filter")
    def _onchange_kit_type_filter(self):
        if (
            self.product_tmpl_id
            and self.kit_type_filter != "all"
            and self.product_tmpl_id.dc_kit_type != self.kit_type_filter
        ):
            self.product_tmpl_id = False

    @api.depends("product_tmpl_id")
    def _compute_preview_ids(self):
        for rec in self:
            bom = rec.product_tmpl_id.bom_ids.filtered(lambda b: b.type == "phantom")[:1]
            rec.preview_ids = bom.bom_line_ids if bom else False

    def action_confirm(self):
        self.ensure_one()
        if not self.product_tmpl_id:
            return False

        bom = self.product_tmpl_id.bom_ids.filtered(lambda b: b.type == "phantom")[:1]
        if not bom:
            return False

        KitItem = self.env["deal.calc.kit.item"]
        Kit = self.env["deal.calc.kit"]

        kit = Kit.create({
            "calc_id": self.calc_id.id,
            "name": self.product_tmpl_id.name,
            "product_tmpl_id": self.product_tmpl_id.id,
            "qty": max(1, self.qty),
            "margin_default": self.margin_default or 0.0,
        })

        for seq, line in enumerate(bom.bom_line_ids, start=1):
            product = line.product_id
            KitItem.create({
                "kit_id": kit.id,
                "sequence": seq * 10,
                "product_id": product.id,
                "name": product.display_name,
                "cost": product.product_tmpl_id.dc_cost_vat or 0.0,
                "qty": int(line.product_qty or 1),
            })

        return {
            "type": "ir.actions.act_window",
            "res_model": "deal.calc",
            "res_id": self.calc_id.id,
            "view_mode": "form",
            "target": "current",
        }

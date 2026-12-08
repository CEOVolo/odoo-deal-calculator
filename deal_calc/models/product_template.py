from odoo import fields, models


class ProductTemplate(models.Model):
    _inherit = "product.template"

    dc_cost_vat = fields.Float(
        string="Indicative Cost (incl. VAT)",
        digits="Product Price",
        help="Purchase cost per unit including VAT. The deal calculator uses it "
             "as the cost basis when a product, service or kit is added.",
    )
    dc_kit_type = fields.Selection(
        [
            ("standard", "Standard"),
            ("premium", "Premium"),
            ("other", "Other"),
        ],
        string="Kit Type",
        default="other",
        help="Groups kit templates in the deal calculator pickers.",
    )

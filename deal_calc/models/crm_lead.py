from odoo import _, api, fields, models


class CrmLead(models.Model):
    _inherit = "crm.lead"

    deal_calc_ids = fields.One2many(
        "deal.calc", "lead_id", string="Deal Calculations"
    )
    deal_calc_count = fields.Integer(
        string="Calculations", compute="_compute_deal_calc_count"
    )
    quotation_id = fields.Many2one(
        "sale.order",
        string="Quotation",
        readonly=True,
        copy=False,
        index=True,
        help="Sales quotation created when the main calculation was approved.",
    )

    @api.depends("deal_calc_ids")
    def _compute_deal_calc_count(self):
        for rec in self:
            rec.deal_calc_count = len(rec.deal_calc_ids)

    def _deal_calc_default_tender_amount(self):
        """Suggested customer budget for a new calculation: the expected
        revenue of the opportunity, or 0.0."""
        self.ensure_one()
        return self.expected_revenue or 0.0

    def _deal_calc_default_tender_vat_included(self):
        """Whether the customer budget already includes VAT.

        Opportunities carry no such flag, so a new calculation assumes the
        budget is net of VAT; the user can switch it in the calculation.
        """
        self.ensure_one()
        return False

    def action_open_deal_calc(self):
        self.ensure_one()
        action = {
            "type": "ir.actions.act_window",
            "name": _("Deal Calculator"),
            "res_model": "deal.calc",
            "domain": [("lead_id", "=", self.id)],
            "context": {
                "default_lead_id": self.id,
                "default_name": self.name or _("Calculation"),
                "default_tender_amount": self._deal_calc_default_tender_amount(),
            },
        }
        if self.deal_calc_count == 0:
            action["view_mode"] = "form"
            action["target"] = "current"
        elif self.deal_calc_count == 1:
            action["res_id"] = self.deal_calc_ids[0].id
            action["view_mode"] = "form"
            action["target"] = "current"
        else:
            action["view_mode"] = "list,form"
            action["target"] = "current"
        return action

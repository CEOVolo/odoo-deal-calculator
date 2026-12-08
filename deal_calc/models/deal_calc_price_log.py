"""Log of manual changes to the final (auction) price.

The final price is the only number in the calculator that the manager enters
bypassing the calculation, and even on an approved calculation. So every such
action leaves a trace: who, when, the previous value and the new one.

Records are created by the system only (sudo from
deal.calc._log_final_price). Nobody has create or write access and only an
administrator can read, so the log cannot be forged from the UI.
"""
from odoo import api, fields, models


class DealCalcPriceLog(models.Model):
    _name = "deal.calc.price.log"
    _description = "Calculation Actual Price Log"
    _order = "id desc"
    _rec_name = "calc_name"

    calc_id = fields.Many2one(
        "deal.calc",
        string="Calculation",
        # set null, not cascade: deleting a calculation must not erase the
        # history of who changed its price and how.
        ondelete="set null",
        index=True,
    )
    calc_name = fields.Char(
        string="Calculation (name)",
        help="Snapshot of the name at the time of the change; stays readable "
             "even after the calculation is renamed or deleted.",
    )
    lead_id = fields.Many2one(
        "crm.lead", string="Opportunity", related="calc_id.lead_id", store=True,
    )
    calc_state = fields.Selection(
        [("draft", "Draft"), ("final", "Final"), ("archived", "Archive")],
        string="Calculation state",
        help="State at the time of the change; shows whether an already "
             "approved calculation was edited.",
    )
    user_id = fields.Many2one("res.users", string="Who changed", index=True)
    action = fields.Selection(
        [("set", "Set"), ("clear", "Canceled")],
        string="Action",
        required=True,
    )
    edited_field = fields.Selection(
        [("novat", "Without VAT"), ("vat", "With VAT")],
        string="Entered field",
        help="Which of the two amounts was typed in by hand; the other is "
             "computed from it.",
    )

    old_novat = fields.Float(string="Was excl. VAT", digits=(16, 2))
    old_vat = fields.Float(string="Was incl. VAT", digits=(16, 2))
    new_novat = fields.Float(string="Now excl. VAT", digits=(16, 2))
    new_vat = fields.Float(string="Now incl. VAT", digits=(16, 2))
    lines_novat = fields.Float(
        string="Lines total excl. VAT", digits=(16, 2),
        help="Calculated total at the time of the change: what the entered "
             "price differs from.",
    )
    applied_margin = fields.Float(
        string="Selected margin %", digits=(16, 8),
        help="Margin that the auto-fit applied to kits and standalone lines "
             "without an individual margin.",
    )
    diff_novat = fields.Float(
        string="Change excl. VAT", compute="_compute_diff", store=True,
        digits=(16, 2),
    )

    @api.depends("new_novat", "old_novat")
    def _compute_diff(self):
        for rec in self:
            rec.diff_novat = (rec.new_novat or 0.0) - (rec.old_novat or 0.0)

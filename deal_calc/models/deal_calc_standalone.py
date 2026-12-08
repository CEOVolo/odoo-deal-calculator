from odoo import _, api, exceptions, fields, models

from .deal_calc_kit_item import VAT_RATE, compute_sell_vat


class DealCalcStandalone(models.Model):
    _name = "deal.calc.standalone"
    _description = "Deal Calculator — Standalone Product"
    _inherit = ["deal.calc.lock.mixin"]
    _order = "calc_id, sequence, id"

    calc_id = fields.Many2one(
        "deal.calc", string="Calculator", required=True, ondelete="cascade", index=True
    )
    sequence = fields.Integer(default=10)
    product_id = fields.Many2one("product.product", string="Catalog item")
    name = fields.Char(string="Name", required=True)
    cost = fields.Float(string="Purchase incl. VAT", digits=(16, 2))
    qty = fields.Integer(string="Quantity", default=1)
    # 8 decimals, not 4. The price is computed FROM the margin and rounded up
    # to a multiple of 6, so a truncated margin costs a whole 6 units per piece.
    # Example from a data migration (a laptop line):
    #   margin 23.09588316 -> 43600.02 / (1-0.2309588316) = 56694.00 -> 56694
    #   truncated to 23.0959 -> 56694.01 -> ceil6 -> 56700  (+6 x 20 pcs = 120)
    # The rounding is not the culprit: all original prices are multiples of 6
    # already; it just picks up the cent that appears above the exact value
    # because of the lost digits.
    margin_percent = fields.Float(
        string="Margin %", digits=(16, 8), default=0.0
    )
    is_service = fields.Boolean(
        string="Service", compute="_compute_is_service", store=True
    )

    # Manager-to-buyer comment — flows through action_create_quotation.
    manager_note = fields.Text(string="Comment for purchaser")

    # Trace of a replacement made by the purchaser - see deal.calc.kit.item.
    substituted_from_product_id = fields.Many2one(
        "product.product", string="Replaced from", readonly=True, copy=False,
        help="The product that was in the calculation before the purchaser replaced it.",
    )
    substitution_note = fields.Char(
        string="Replacement", readonly=True, copy=False,
        help="Who replaced the product, when and why.",
    )

    # "Add to order" from a downstream purchasing module. The calculation is
    # already approved and locked and is not reopened for the manager, yet it
    # may lack a line the kit cannot work without (for example the main unit
    # of a kit was missing from the calculation). The purchaser adds it
    # themselves; the row is written by the system under `dc_allow_final_write`.
    #
    # WARNING: the sell price of such a line is ALWAYS 0. The contract amount
    # is a tender commitment and the customer has already paid for the kit;
    # the purchase price stays real and honestly reduces the profit.
    procurement_added = fields.Boolean(
        string="Added by procurement", readonly=True, copy=False,
        help="The line was added by procurement to an already approved "
             "calculation. Sell price is 0, the contract amount does not change.",
    )
    procurement_note = fields.Char(
        string="Why added", readonly=True, copy=False,
        help="Who added the line, when and why.",
    )

    @api.depends("product_id", "product_id.product_tmpl_id.type")
    def _compute_is_service(self):
        for rec in self:
            rec.is_service = (
                rec.product_id.product_tmpl_id.type == "service"
                if rec.product_id else False
            )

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

    @api.constrains("margin_percent")
    def _check_margin_range(self):
        for rec in self:
            if rec.margin_percent < 0 or rec.margin_percent > 99.9999:
                raise exceptions.ValidationError(
                    _("Margin must be between 0 and 99.9999 %")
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
            if self.product_id.product_tmpl_id.type == "service":
                self.margin_percent = 0.0

    @api.depends(
        "cost", "qty", "margin_percent", "is_service", "procurement_added",
        "calc_id.final_price_override",
    )
    def _compute_totals(self):
        for rec in self:
            if rec.procurement_added:
                # Added by procurement to an approved calculation: sell at 0
                # (the contract amount does not change), the purchase is real.
                rec.sell_vat_unit = 0.0
                rec.sell_novat_unit = 0.0
                rec.total_sell_vat = 0.0
                rec.total_cost = (rec.cost or 0.0) * (rec.qty or 0)
                continue
            margin = 0.0 if rec.is_service else (rec.margin_percent or 0.0)
            # Services keep 0 margin but STILL pass through CEIL6 rounding — the
            # VAT-inclusive price is rounded up to the nearest 6, exactly like goods. This
            # matches the original Excel calculator: a 0-margin service price is
            # nudged up to a "round" value (no cents). compute_sell_vat(cost, 0)
            # == ceil6(cost).
            # A calculation with a manual final price skips the multiple-of-6 rule.
            round6 = not rec.calc_id.final_price_override
            sell_vat = compute_sell_vat(rec.cost, margin, round6=round6)
            rec.sell_vat_unit = sell_vat
            rec.sell_novat_unit = (sell_vat or 0.0) / VAT_RATE
            rec.total_sell_vat = sell_vat * (rec.qty or 0)
            rec.total_cost = (rec.cost or 0.0) * (rec.qty or 0)

    @api.onchange("cost", "qty", "margin_percent")
    def _onchange_recompute(self):
        """Live-recompute on inline editing + push parent calc totals."""
        if not self:
            return
        self._compute_totals()
        calcs = self.mapped("calc_id")
        if calcs:
            calcs._compute_totals()

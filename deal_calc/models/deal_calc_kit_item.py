import math

from odoo import _, api, exceptions, fields, models


VAT_RATE = 1.2  # VAT 20 %


def ceil6(value):
    """Round up to the nearest multiple of 6 — in the price's own scale.

    The tolerance is mandatory. The price is computed as cost/(1-margin), and
    when the result is mathematically an exact multiple of 6, the float comes
    out a hair above it: 62642.58/(1-0.0000545925) = 62646.000000000007.
    Without a tolerance math.ceil saw "greater than 10441" and raised the
    price by a whole 6 units per piece. A data migration that restored exact
    margins made 157 rows exactly 6 more expensive than the originals
    because of this.

    So the PRICE is rounded to cents first and only then raised to a multiple
    of 6. A price is money and has no values below one cent, so any "tail"
    there is computation noise. On real migration data the overshoots ranged
    from 0.0000044 to 0.005 - all strictly sub-cent.

    The step is "a multiple of 6" at the scale of the price itself: from 60
    the step is 6, from 6 to 60 it is 0.60, below 6 it is 0.06. A VAT-inclusive
    price that is a multiple of 6 / 0.6 / 0.06 divides by 1.2 with no cent
    remainder, and a cheap item does not get several times more expensive:
    a medical mask at 2.20 incl. VAT used to become 6 (+170 %), shoe covers
    at 0.53 also became 6 (+1000 %). Now they are 2.22 and 0.54. Prices from
    60 up are unchanged.
    """
    if value <= 0:
        return 0.0
    price = round(value, 2)
    step = 6 if price >= 60 else (0.6 if price >= 6 else 0.06)
    # dividing by a fractional step leaves a float tail (2.22 / 0.06 = 37.000000000000004); round it off before ceil
    return round(math.ceil(round(price / step, 6)) * step, 2)


def compute_sell_vat(cost, margin_percent, round6=True):
    """Selling price with VAT based on cost + margin (in percents).

    CEIL6 rounding is applied for every margin (including 0), as in the
    pricing sheet the calculator replaced. At margin=0 this gives ceil6(cost) so a cost
    of 1000 becomes 1002, etc.

    ``round6=False`` is the final (auction) price mode. In bidding the price
    drops to a figure the "multiple of 6" grid simply does not contain, so
    it cannot be reached by adjusting the margin. In this mode plain
    rounding to the cent is kept, and the sum of the lines matches the
    final price. It is switched off per calculation only, where the manager
    typed the price by hand (deal.calc.final_price_override); every other
    calculation stays on multiples of 6.
    """
    if not cost or cost <= 0:
        return 0.0
    m = margin_percent or 0.0
    # Max allowed margin 99.99% keeps denom ≥ 0.0001; safeguard for edge.
    denom = 1 - (m / 100.0)
    if denom <= 0:
        return cost
    if not round6:
        return round(cost / denom, 2)
    return ceil6(cost / denom)


class DealCalcKitItem(models.Model):
    _name = "deal.calc.kit.item"
    _description = "Deal Calculator — Product in Kit"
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
    product_id = fields.Many2one("product.product", string="Catalog item")
    name = fields.Char(string="Name", required=True)
    cost = fields.Float(string="Purchase incl. VAT", digits=(16, 2))
    qty = fields.Integer(string="Qty in kit", default=1)

    has_own_margin = fields.Boolean(string="Custom margin", default=False)
    # 8 decimals - see the note at deal_calc_standalone.margin_percent:
    # a truncated margin shifts the price by a whole 6 units per piece.
    own_margin_percent = fields.Float(
        string="Custom margin %", digits=(16, 8), default=0.0
    )

    # Manager-to-buyer comment (e.g. "no substitutions", "only supplier X").
    # Flows through action_create_quotation → SOL.dc_manager_note → demand_line.
    manager_note = fields.Text(string="Comment for purchaser")

    # Trace of a replacement made by the purchaser. A downstream purchasing
    # module swaps the product in the order, stock moves and delivery lines,
    # while the calculation used to keep the old one. Now `product_id` is
    # changed in sync, and where it came from is recorded here.
    substituted_from_product_id = fields.Many2one(
        "product.product", string="Replaced from", readonly=True, copy=False,
        help="The product that was in the calculation before the purchaser replaced it.",
    )
    substitution_note = fields.Char(
        string="Replacement", readonly=True, copy=False,
        help="Who replaced the product, when and why.",
    )

    margin_effective = fields.Float(
        string="Margin %",
        compute="_compute_totals",
        digits=(16, 8),
        store=True,
    )
    is_inherited = fields.Boolean(
        string="Inherited", compute="_compute_totals", store=True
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

    @api.constrains("own_margin_percent")
    def _check_margin_range(self):
        for rec in self:
            if rec.own_margin_percent < 0 or rec.own_margin_percent > 99.9999:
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

    @api.depends(
        "cost",
        "qty",
        "has_own_margin",
        "own_margin_percent",
        "kit_id.margin_default",
        "kit_id.qty",
        # A manual final price switches off the multiple-of-6 rule in ALL lines
        # of this calculation; without this dependency prices would stay on
        # the old grid.
        "kit_id.calc_id.final_price_override",
    )
    def _compute_totals(self):
        for rec in self:
            if rec.has_own_margin:
                margin = rec.own_margin_percent
                inherited = False
            else:
                margin = rec.kit_id.margin_default or 0.0
                inherited = True
            round6 = not rec.kit_id.calc_id.final_price_override
            sell_vat = compute_sell_vat(rec.cost, margin, round6=round6)
            rec.margin_effective = margin
            rec.is_inherited = inherited
            rec.sell_vat_unit = sell_vat
            rec.sell_novat_unit = sell_vat / VAT_RATE if sell_vat else 0.0
            rec.subtotal_qty = (rec.qty or 0) * (rec.kit_id.qty or 0)
            rec.total_sell_vat = sell_vat * rec.subtotal_qty
            rec.total_cost = (rec.cost or 0.0) * rec.subtotal_qty

    @api.onchange("own_margin_percent")
    def _onchange_own_margin_flags_individual(self):
        """Entering a margin value inline must flip `has_own_margin=True`
        immediately — otherwise the row stays in inherited mode until Save
        and the user's edit is silently discarded on the next kit-margin
        change."""
        for rec in self:
            if rec.own_margin_percent and rec.own_margin_percent > 0 and not rec.has_own_margin:
                rec.has_own_margin = True

    @api.onchange("cost", "qty", "has_own_margin", "own_margin_percent")
    def _onchange_recompute(self):
        """Directly recompute all dependent fields so inline-list edits
        show fresh numbers before Save.

        Calling ``_compute_*`` writes new values onto the records, which the
        web client then ships back to the UI as the onchange response —
        unlike ``invalidate_recordset`` which only clears cache and leaves
        stale values in the editable row.
        """
        if not self:
            return
        # 1. This item's own totals (CEIL6, sell_vat, subtotal…)
        self._compute_totals()
        # 2. Parent kit aggregates (sum of items, has_individual_margin, …)
        kits = self.mapped("kit_id")
        if kits:
            kits._compute_has_individual_margin()
            kits._compute_totals()
            # 3. Top-level calc KPIs
            calcs = kits.mapped("calc_id")
            if calcs:
                calcs._compute_totals()

    def action_reset_margin(self):
        # Single atomic write so the own_margin_percent handler in write()
        # sees has_own_margin explicitly in vals and does NOT flip it back on.
        if self:
            self.with_context(deal_calc_skip_reset=True).write({
                "has_own_margin": False,
                "own_margin_percent": 0.0,
            })
            kits = self.mapped("kit_id")
            if kits:
                kits.with_context(deal_calc_skip_reset=True).write({"target_price_novat": 0.0})
        return True

    def write(self, vals):
        # A manual margin edit (margin widget / inline input) decides the
        # individual-margin flag from the value itself: a positive % is an
        # override, while 0 means "no override — inherit the kit margin".
        # Entering 0 must therefore land in the exact same state as the
        # “Reset to kit margin” button (has_own_margin=False), instead
        # of leaving a phantom individual margin that blocks target autofit.
        if "own_margin_percent" in vals and "has_own_margin" not in vals:
            vals = dict(vals, has_own_margin=bool(vals.get("own_margin_percent")))
        res = super().write(vals)
        # Manual changes inside items clear the kit's target price
        reset_fields = {"own_margin_percent", "has_own_margin", "qty", "cost"}
        if reset_fields & vals.keys():
            kits = self.mapped("kit_id")
            if kits:
                kits.with_context(deal_calc_skip_reset=True).write({"target_price_novat": 0.0})
        return res

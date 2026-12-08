from odoo import _, api, exceptions, fields, models

from .deal_calc_kit_item import VAT_RATE, compute_sell_vat


MAX_MARGIN = 99.9999


class DealCalcKit(models.Model):
    _name = "deal.calc.kit"
    _description = "Deal Calculator — Kit in Calculation"
    _inherit = ["deal.calc.lock.mixin"]
    _order = "calc_id, sequence, id"

    calc_id = fields.Many2one(
        "deal.calc", string="Calculator", required=True, ondelete="cascade", index=True
    )
    sequence = fields.Integer(default=10)
    name = fields.Char(string="Kit name", required=True)
    product_tmpl_id = fields.Many2one(
        "product.template",
        string="Template from catalog",
        # ('active', '=', True) keeps archived kits from being offered in the
        # backend form. The OWL calculator already had this filter; the backend did not.
        domain="[('sale_ok', '=', True), ('bom_ids.type', '=', 'phantom'), ('active', '=', True)]",
    )
    kit_type = fields.Selection(
        [("standard", "Standard"), ("premium", "Premium"), ("other", "Other")],
        string="Type",
        compute="_compute_kit_type",
        store=True,
    )

    @api.depends("product_tmpl_id", "product_tmpl_id.dc_kit_type")
    def _compute_kit_type(self):
        for rec in self:
            rec.kit_type = rec.product_tmpl_id.dc_kit_type if rec.product_tmpl_id else False
    qty = fields.Integer(string="Kit count", default=1)
    # 8 decimals: the kit margin is inherited by its lines, so truncation here
    # shifts the price the same way (see deal_calc_standalone.margin_percent).
    margin_default = fields.Float(
        string="Kit margin %", digits=(16, 8), default=0.0
    )
    target_price_novat = fields.Float(
        string="Target price excl. VAT per 1 pc.",
        digits=(16, 2),
        default=0.0,
        help=(
            "If > 0 and there are no own margins, margin_default is fitted "
            "automatically so that the actual price of 1 pc excl. VAT <= target."
        ),
    )

    item_ids = fields.One2many("deal.calc.kit.item", "kit_id", string="Products")
    service_ids = fields.One2many(
        "deal.calc.kit.service", "kit_id", string="Services"
    )

    has_individual_margin = fields.Boolean(
        string="Has custom margins", compute="_compute_has_individual_margin", store=True
    )
    cost_vat = fields.Float(
        string="Purchase price incl. VAT",
        compute="_compute_totals",
        digits=(16, 2),
        store=True,
    )
    sell_vat = fields.Float(
        string="Sale incl. VAT",
        compute="_compute_totals",
        digits=(16, 2),
        store=True,
    )
    sell_novat = fields.Float(
        string="Sale excl. VAT",
        compute="_compute_totals",
        digits=(16, 2),
        store=True,
    )
    unit_price_novat = fields.Float(
        string="Price per 1 pc excl. VAT (actual)",
        compute="_compute_totals",
        digits=(16, 2),
        store=True,
        help="Total for 1 kit, not multiplied by the number of kits",
    )
    unit_price_vat = fields.Float(
        string="Price per 1 pc incl. VAT (actual)",
        compute="_compute_totals",
        digits=(16, 2),
        store=True,
        help="Total for 1 kit incl. VAT, not multiplied by the number of kits",
    )
    target_delta_novat = fields.Float(
        string="Buffer to target",
        compute="_compute_totals",
        digits=(16, 2),
        store=True,
        help="target_price_novat − unit_price_novat. Negative means the price is above target.",
    )
    implied_margin_percent = fields.Float(
        string="Margin at target %",
        compute="_compute_totals",
        digits=(5, 2),
        store=True,
        help=(
            "Actual margin of 1 kit when sold at the target price. "
            "Negative means selling below cost."
        ),
    )

    @api.constrains("margin_default")
    def _check_margin_range(self):
        for rec in self:
            if rec.margin_default < 0 or rec.margin_default > MAX_MARGIN:
                raise exceptions.ValidationError(_("Margin must be between 0 and 99.9999 %"))

    @api.constrains("qty")
    def _check_qty(self):
        for rec in self:
            if rec.qty < 1:
                raise exceptions.ValidationError(_("Number of kits must be ≥ 1"))

    @api.depends("item_ids.has_own_margin")
    def _compute_has_individual_margin(self):
        for rec in self:
            rec.has_individual_margin = any(i.has_own_margin for i in rec.item_ids)

    @api.depends(
        "qty",
        "target_price_novat",
        "item_ids.total_cost",
        "item_ids.total_sell_vat",
        "item_ids.sell_vat_unit",
        "item_ids.sell_novat_unit",
        "item_ids.qty",
        "service_ids.total_cost",
        "service_ids.total_sell_vat",
        "service_ids.cost",
        "service_ids.sell_vat_unit",
        "service_ids.qty",
    )
    def _compute_totals(self):
        for rec in self:
            cost = sum(rec.item_ids.mapped("total_cost")) + sum(
                rec.service_ids.mapped("total_cost")
            )
            sell_vat = sum(rec.item_ids.mapped("total_sell_vat")) + sum(
                rec.service_ids.mapped("total_sell_vat")
            )
            # Price of 1 kit excl. VAT (not multiplied by the number of kits).
            # Services use their CEIL6-rounded sell price (sell_vat_unit), not raw
            # cost - consistent with the "rounding for services" rule.
            # Price of 1 kit INCL. VAT (per single kit, no x kit count) -
            # same sum as unit_novat but without stripping VAT.
            unit_vat = sum(
                ((i.sell_vat_unit or 0.0) * (i.qty or 0)) for i in rec.item_ids
            ) + sum(
                ((s.sell_vat_unit or 0.0) * (s.qty or 0)) for s in rec.service_ids
            )
            unit_novat = unit_vat / VAT_RATE if unit_vat else 0.0
            rec.cost_vat = cost
            rec.sell_vat = sell_vat
            rec.sell_novat = sell_vat / VAT_RATE if sell_vat else 0.0
            rec.unit_price_novat = unit_novat
            rec.unit_price_vat = unit_vat

            # Target-related KPIs
            if rec.target_price_novat and rec.target_price_novat > 0:
                rec.target_delta_novat = rec.target_price_novat - unit_novat
                target_vat = rec.target_price_novat * VAT_RATE
                cost_per_kit = (cost / rec.qty) if rec.qty else 0.0
                if target_vat > 0:
                    rec.implied_margin_percent = (
                        (target_vat - cost_per_kit) / target_vat * 100
                    )
                else:
                    rec.implied_margin_percent = 0.0
            else:
                rec.target_delta_novat = 0.0
                rec.implied_margin_percent = 0.0

    # ---- Target price autofit --------------------------------------
    def _calc_unit_novat(self, margin):
        """Simulate unit_price_novat for a given kit.margin_default (without writing).

        Used by binary-search algorithm. Only applicable when
        has_individual_margin == False (all items inherit).
        """
        self.ensure_one()
        # The simulation must use the same rounding rule as the real lines,
        # otherwise the fit aims at the wrong price grid.
        round6 = not self.calc_id.final_price_override
        total_novat = 0.0
        for item in self.item_ids:
            # With no individual margin, every item uses `margin`
            sell_vat = compute_sell_vat(item.cost, margin, round6=round6)
            total_novat += (sell_vat or 0.0) * (item.qty or 0) / VAT_RATE
        for svc in self.service_ids:
            # Services: CEIL6-rounded (0 margin), like the real sell price.
            svc_sell_vat = compute_sell_vat(svc.cost or 0.0, 0.0, round6=round6)
            total_novat += (svc_sell_vat or 0.0) * (svc.qty or 0) / VAT_RATE
        return total_novat

    def _find_margin_for_target(self, target):
        self.ensure_one()
        lo, hi, best = 0.0, MAX_MARGIN, 0.0
        for _ in range(200):
            mid = round((lo + hi) * 50) / 100  # step 0.01
            if self._calc_unit_novat(mid) <= target:
                best = mid
                lo = mid + 0.01
            else:
                hi = mid - 0.01
            if hi < lo:
                break
        return round(best * 100) / 100

    def action_apply_target(self):
        for rec in self:
            if rec.has_individual_margin:
                continue
            if not rec.target_price_novat or rec.target_price_novat <= 0:
                continue
            margin = rec._find_margin_for_target(rec.target_price_novat)
            rec.with_context(deal_calc_skip_reset=True).write({"margin_default": margin})
        return True

    def action_clear_target(self):
        # "Reset target" has to UNDO the autofit, not just drop the target
        # flag — otherwise the margin the autofit computed stays as the kit
        # margin. Reset both the target and margin_default back to 0.
        for rec in self:
            rec.with_context(deal_calc_skip_reset=True).write({
                "target_price_novat": 0.0,
                "margin_default": 0.0,
            })
        return True

    def action_add_service(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "res_model": "deal.calc.add.service.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {"default_kit_id": self.id},
        }

    def action_open_form(self):
        """Open this kit as a modal form (used from the deal.calc list)."""
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "res_model": "deal.calc.kit",
            "res_id": self.id,
            "view_mode": "form",
            # Explicit `views` is required when this action is dispatched
            # through `actionService.doAction(result)` from JS (button
            # type="object" goes through a server-side codepath that
            # auto-fills it; direct orm.call does not).
            "views": [(False, "form")],
            "target": "new",
        }

    @api.onchange("qty", "margin_default", "target_price_novat",
                  "item_ids", "service_ids")
    def _onchange_recompute(self):
        """Live-recompute when the user edits qty/margin inline on the
        deal.calc form. Children depend on kit.qty and kit.margin_default,
        so we compute them first, then aggregate on the kit, then push up
        to the parent deal.calc totals.
        """
        if not self:
            return
        # 1. Children first — their values depend on kit.qty / margin_default
        if self.item_ids:
            self.item_ids._compute_totals()
        if self.service_ids:
            self.service_ids._compute_totals()
        # 2. This kit's aggregates
        self._compute_has_individual_margin()
        self._compute_totals()
        # 3. Parent deal.calc KPIs
        calcs = self.mapped("calc_id")
        if calcs:
            calcs._compute_totals()

    def write(self, vals):
        # Manual changes clear the target price unless flagged
        skip = self.env.context.get("deal_calc_skip_reset")
        if not skip and {"margin_default", "qty"} & vals.keys():
            vals = dict(vals)
            if "target_price_novat" not in vals:
                vals["target_price_novat"] = 0.0
        res = super().write(vals)
        # A MANUAL kit-margin change applies to EVERY position — including ones
        # that had an individual margin: clear their has_own_margin so all
        # items inherit the new kit margin (the kit margin is the margin of
        # all its lines, zero included). This also re-enables the target autofit
        # (no more individual margins). skip=True paths — autofit
        # action_apply_target / action_clear_target — leave positions untouched.
        if not skip and "margin_default" in vals:
            indiv = self.mapped("item_ids").filtered("has_own_margin")
            if indiv:
                indiv.with_context(deal_calc_skip_reset=True).write({
                    "has_own_margin": False,
                    "own_margin_percent": 0.0,
                })
        # Odoo 19 quirk: setting a Float compute-dep to 0.0 sometimes skips the
        # client-side invalidation. Explicitly invalidate/recompute items that
        # inherit the kit's margin so the UI shows fresh values.
        if "margin_default" in vals or "qty" in vals:
            items = self.mapped("item_ids")
            if items:
                items.invalidate_recordset([
                    "margin_effective", "is_inherited",
                    "sell_vat_unit", "sell_novat_unit",
                    "subtotal_qty", "total_sell_vat", "total_cost",
                ])
        if "target_price_novat" in vals and vals["target_price_novat"] and not skip:
            self.action_apply_target()
        return res

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        for rec in records:
            if rec.target_price_novat and not rec.has_individual_margin:
                rec.action_apply_target()
        return records

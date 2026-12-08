import re

from markupsafe import Markup

from odoo import SUPERUSER_ID, _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import format_date

from .deal_calc_kit_item import VAT_RATE, compute_sell_vat


MAX_MARGIN = 99.9999


class DealCalc(models.Model):
    _name = "deal.calc"
    _description = "Deal Calculator — Bid for Deal"
    _order = "create_date desc, id desc"
    # deal.calc.lock.mixin: an approved calculation cannot be changed.
    _inherit = ["mail.thread", "mail.activity.mixin", "deal.calc.lock.mixin"]

    name = fields.Char(string="Variant name", required=True, tracking=True)
    lead_id = fields.Many2one(
        "crm.lead",
        string="CRM opportunity",
        ondelete="set null",
        tracking=True,
        index=True,
    )
    partner_id = fields.Many2one(
        "res.partner",
        string="Client",
        compute="_compute_partner_id",
        store=True,
        readonly=False,
        help=(
            "The customer is taken from the linked opportunity by default "
            "but can be changed manually (e.g. if the opportunity has no "
            "customer yet)."
        ),
    )

    @api.depends("lead_id.partner_id")
    def _compute_partner_id(self):
        for rec in self:
            # Inherit the lead's partner when:
            #   • the calc has no partner yet, OR
            #   • the lead changed and its partner_id differs from the current one.
            if rec.lead_id and rec.lead_id.partner_id:
                rec.partner_id = rec.lead_id.partner_id
            # When the lead is removed we KEEP the previously-set partner —
            # user might want to quote to the same customer via a different lead.
    user_id = fields.Many2one(
        "res.users",
        string="Responsible",
        default=lambda self: self.env.user,
        tracking=True,
    )
    currency_id = fields.Many2one(
        "res.currency",
        string="Currency",
        default=lambda self: self.env.company.currency_id,
        required=True,
    )
    # The announced budget is taken from the tender linked to the opportunity
    # (_fill_tender_amount_from_lead) and can be corrected by hand if the
    # tender platform shows a different figure. Platforms differ on whether
    # the announced amount includes VAT, so a flag says how to read the
    # entered value and the other amount is derived from it, so that "Delta"
    # compares like with like.
    tender_amount = fields.Float(
        string="Declared procurement value",
        digits=(16, 2),
        tracking=True,
        help="Filled in from the tender linked to the opportunity. "
             "Can be corrected by hand; a manually entered value is not "
             "overwritten.",
    )
    tender_amount_vat_included = fields.Boolean(
        string="Declared amount incl. VAT",
        default=False,
        tracking=True,
        help="Off by default because the announced amount is usually shown "
             "without VAT. Turn it on if the amount of this tender includes "
             "VAT.",
    )
    tender_amount_novat = fields.Float(
        string="Declared excl. VAT",
        digits=(16, 2), compute="_compute_tender_amount_split", store=True,
    )
    tender_amount_vat = fields.Float(
        string="Declared incl. VAT",
        digits=(16, 2), compute="_compute_tender_amount_split", store=True,
    )

    @api.depends("tender_amount", "tender_amount_vat_included")
    def _compute_tender_amount_split(self):
        for rec in self:
            amt = rec.tender_amount or 0.0
            if not amt:
                rec.tender_amount_novat = rec.tender_amount_vat = 0.0
            elif rec.tender_amount_vat_included:
                rec.tender_amount_vat = amt
                rec.tender_amount_novat = amt / VAT_RATE
            else:
                rec.tender_amount_novat = amt
                rec.tender_amount_vat = amt * VAT_RATE

    def _fill_tender_amount_from_lead(self):
        """Pull the announced amount from the tender linked to the opportunity.

        Only an EMPTY value is filled: a figure typed in by the manager takes
        precedence over the tender platform. The "incl. VAT" flag is carried
        over with the amount, otherwise the second amount would be computed
        with the default instead of this tender's setting.

        sudo on the opportunity: a salesperson may not have the right to read
        the tender record, and the announced amount is public information,
        not a secret.

        dc_allow_final_write: this is not an edit of the calculation but the
        transfer of an external fact; prices, margins and kits stay untouched.
        """
        for rec in self:
            if rec.tender_amount or not rec.lead_id:
                continue
            lead = rec.lead_id.sudo()
            amount = lead._deal_calc_default_tender_amount()
            if not amount:
                continue
            rec.with_context(dc_allow_final_write=True).write({
                "tender_amount": amount,
                "tender_amount_vat_included":
                    lead._deal_calc_default_tender_vat_included(),
            })

    @api.model_create_multi
    def create(self, vals_list):
        calcs = super().create(vals_list)
        for calc, vals in zip(calcs, vals_list):
            # The amount was passed but the "incl. VAT" flag was not. The flag
            # would stay at its default (excl. VAT) and the second amount on
            # the card would not match this tender. Pull the flag along with
            # the amount, whatever the source of create: OWL, import or an
            # external call.
            if (
                vals.get("tender_amount")
                and "tender_amount_vat_included" not in vals
                and calc.lead_id
            ):
                calc.tender_amount_vat_included = (
                    calc.lead_id.sudo()._deal_calc_default_tender_vat_included()
                )
        calcs._fill_tender_amount_from_lead()
        return calcs

    def write(self, vals):
        res = super().write(vals)
        # The opportunity was set or changed, so the announced amount may now
        # be known. Inside we write only tender_amount*, so there is no
        # re-entry.
        if "lead_id" in vals:
            self._fill_tender_amount_from_lead()
        return res

    target_total_novat = fields.Float(
        string="Target purchase price excl. VAT",
        digits=(16, 2),
        default=0.0,
        tracking=True,
        help=(
            "Desired total price of the whole purchase excl. VAT. "
            "The “Apply target to the whole purchase” button finds one margin "
            "for all kits and products without an individual margin."
        ),
    )
    total_target_delta_novat = fields.Float(
        string="Buffer to target",
        compute="_compute_totals",
        digits=(16, 2),
        store=True,
        help="target_total_novat − total_sell_novat. Negative → actual is above the target.",
    )
    implied_total_margin_percent = fields.Float(
        string="Margin at target %",
        compute="_compute_totals",
        digits=(5, 2),
        store=True,
        help=(
            "Actual margin of the whole purchase when sold at the target "
            "price. Negative means the target is below the total cost."
        ),
    )
    state = fields.Selection(
        [("draft", "Draft"), ("final", "Final"), ("archived", "Archive")],
        string="Status",
        default="draft",
        tracking=True,
    )
    is_active_for_lead = fields.Boolean(
        string="Active variant for the opportunity",
        default=False,
        help="The variant shown as the main one on the opportunity card.",
    )
    quotation_id = fields.Many2one(
        "sale.order",
        string="Quotation",
        readonly=True,
        copy=False,
        help="Created by the “Create quotation” button in the OWL calculator.",
    )

    kit_ids = fields.One2many("deal.calc.kit", "calc_id", string="Kits")
    standalone_ids = fields.One2many(
        "deal.calc.standalone", "calc_id", string="Separate products"
    )

    kit_count = fields.Integer(compute="_compute_counts")
    standalone_count = fields.Integer(compute="_compute_counts")

    # ---- Totals -----------------------------------------------------
    total_cost_vat = fields.Float(
        string="Total purchase price incl. VAT",
        compute="_compute_totals",
        digits=(16, 2),
        store=True,
    )
    total_sell_vat = fields.Float(
        string="Total with margin incl. VAT",
        compute="_compute_totals",
        digits=(16, 2),
        store=True,
    )
    total_sell_novat = fields.Float(
        string="Total with margin excl. VAT",
        compute="_compute_totals",
        digits=(16, 2),
        store=True,
    )
    total_profit = fields.Float(
        string="Total profit",
        compute="_compute_totals",
        digits=(16, 2),
        store=True,
    )
    avg_margin_percent = fields.Float(
        string="Average margin (weighted) %",
        compute="_compute_totals",
        digits=(5, 2),
        store=True,
    )
    avg_margin_no_services_percent = fields.Float(
        string="Average margin excl. services (weighted) %",
        compute="_compute_totals",
        digits=(5, 2),
        store=True,
        help=(
            "Weighted margin computed without services (kit.service_ids and "
            "standalone lines with is_service=True). Service lines are added "
            "at 0% margin and pull the main figure down; this card shows the "
            "margin of the goods only."
        ),
    )
    delta_to_tender = fields.Float(
        string="Delta to declared",
        compute="_compute_totals",
        digits=(16, 2),
        store=True,
    )

    # ---- Final (auction) price (manual override) ---------------------
    # Open tenders: the manager enters the tender with a calculated price X
    # but wins the auction at Y, a figure that does not exist on the "multiple
    # of 6" grid, so it cannot be reached by margin. Y is therefore typed in
    # by hand and takes precedence over the calculated total: profit, margins
    # and delta are computed from it, and the line margins are fitted to it
    # (already without the multiple-of-6 rule).
    final_price_override = fields.Boolean(
        string="Actual price (auction)",
        default=False,
        copy=False,
        tracking=True,
        help="When on, the total is taken from the auction, not calculated.",
    )
    final_price_novat = fields.Float(
        string="Actual price excl. VAT",
        digits=(16, 2), copy=False, tracking=True,
    )
    final_price_vat = fields.Float(
        string="Actual price incl. VAT",
        digits=(16, 2), copy=False, tracking=True,
    )
    final_price_edited_field = fields.Selection(
        [("novat", "Without VAT"), ("vat", "With VAT")],
        string="Field entered",
        copy=False,
        help="Which of the two amounts the manager entered; the other is computed from it.",
    )
    # Snapshot of the margins BEFORE the first override: "Reset final price"
    # returns the calculation to how it was before the auction instead of
    # leaving the auto-fitted figures in place.
    final_price_margin_backup = fields.Json(
        string="Margins before override", copy=False,
    )

    # The total the manager sees: the override if there is one, otherwise the
    # calculated amount. All KPIs below are computed from it.
    final_sell_novat = fields.Float(
        string="Total excl. VAT",
        compute="_compute_totals", digits=(16, 2), store=True,
    )
    final_sell_vat = fields.Float(
        string="Total incl. VAT",
        compute="_compute_totals", digits=(16, 2), store=True,
    )
    total_vat_amount = fields.Float(
        string="VAT",
        compute="_compute_totals", digits=(16, 2), store=True,
        help="Difference between the total incl. VAT and excl. VAT.",
    )
    final_price_residual_novat = fields.Float(
        string="Discrepancy with lines",
        compute="_compute_totals", digits=(16, 2), store=True,
        help="Final price minus the sum of the lines (excl. VAT). A non-zero "
             "value means the lines were edited by hand after the margin "
             "was fitted.",
    )

    @api.depends("kit_ids", "standalone_ids")
    def _compute_counts(self):
        for rec in self:
            rec.kit_count = len(rec.kit_ids)
            rec.standalone_count = len(rec.standalone_ids)

    @api.onchange("kit_ids", "standalone_ids", "tender_amount", "target_total_novat")
    def _onchange_recompute_totals(self):
        """Push an inline edit all the way from a nested row up to the
        top-level KPIs by explicitly computing each layer.

        Using _compute_* (not invalidate_recordset) is essential: in Odoo
        19 the web client uses the values returned by the onchange RPC to
        refresh the UI. invalidate alone leaves empty cache + old UI.
        """
        if not self:
            return
        # 1. Leaves first — items/services/standalones depend on parent.qty
        if self.kit_ids:
            items = self.kit_ids.mapped("item_ids")
            if items:
                items._compute_totals()
            services = self.kit_ids.mapped("service_ids")
            if services:
                services._compute_totals()
            # 2. Kits' aggregates
            self.kit_ids._compute_has_individual_margin()
            self.kit_ids._compute_totals()
        if self.standalone_ids:
            self.standalone_ids._compute_totals()
        # 3. Top-level calc KPIs
        self._compute_totals()

    @api.depends(
        "tender_amount",
        "tender_amount_vat_included",
        "target_total_novat",
        "final_price_override",
        "final_price_novat",
        "final_price_vat",
        "kit_ids.cost_vat",
        "kit_ids.sell_vat",
        "kit_ids.sell_novat",
        "kit_ids.qty",
        "kit_ids.service_ids.cost",
        "kit_ids.service_ids.qty",
        "kit_ids.service_ids.sell_novat_unit",
        "standalone_ids.total_cost",
        "standalone_ids.total_sell_vat",
        "standalone_ids.sell_novat_unit",
        "standalone_ids.qty",
        "standalone_ids.is_service",
        "standalone_ids.cost",
    )
    def _compute_totals(self):
        for rec in self:
            # Kit totals are already computed per kit × kit.qty
            cost = sum(k.cost_vat for k in rec.kit_ids) + sum(
                s.total_cost for s in rec.standalone_ids
            )
            sell_vat = sum(k.sell_vat for k in rec.kit_ids) + sum(
                s.total_sell_vat for s in rec.standalone_ids
            )
            sell_novat = sum(k.sell_novat for k in rec.kit_ids) + sum(
                ((s.sell_novat_unit or 0.0) * (s.qty or 0)) for s in rec.standalone_ids
            )
            rec.total_cost_vat = cost
            rec.total_sell_vat = sell_vat
            rec.total_sell_novat = sell_novat

            # Total for the manager: the auction price takes precedence over the calculated one.
            if rec.final_price_override:
                final_novat = rec.final_price_novat or 0.0
                final_vat = rec.final_price_vat or 0.0
            else:
                final_novat = sell_novat
                final_vat = sell_vat
            rec.final_sell_novat = final_novat
            rec.final_sell_vat = final_vat
            rec.total_vat_amount = final_vat - final_novat
            rec.final_price_residual_novat = (
                (final_novat - sell_novat) if rec.final_price_override else 0.0
            )

            # Real profit = sell - cost both BEFORE VAT. VAT is a pass-through
            # tax; the buffer between collected and paid VAT is not income.
            # Use the final sell amount: after the auction the profit is
            # computed from the price actually won at, not from the original
            # calculation.
            cost_novat = cost / VAT_RATE if cost else 0.0
            rec.total_profit = final_novat - cost_novat
            rec.avg_margin_percent = (
                (rec.total_profit / final_novat * 100) if final_novat else 0.0
            )
            # Margin excluding services (POSLUGA — kit.service_ids + standalone.is_service).
            # Services have 0% margin by design, so they pull the headline margin
            # toward 0; this view reflects the "real" margin on goods.
            svc_cost_vat = 0.0
            svc_sell_novat = 0.0
            for kit in rec.kit_ids:
                kit_qty = kit.qty or 0
                for svc in kit.service_ids:
                    svc_qty = (svc.qty or 0) * kit_qty
                    svc_cost_vat += (svc.cost or 0.0) * svc_qty
                    svc_sell_novat += (svc.sell_novat_unit or 0.0) * svc_qty
            for sa in rec.standalone_ids:
                if sa.is_service:
                    svc_cost_vat += (sa.cost or 0.0) * (sa.qty or 0)
                    svc_sell_novat += (sa.sell_novat_unit or 0.0) * (sa.qty or 0)
            cost_ns = cost - svc_cost_vat
            # Services keep their own price even with an override: the goods
            # get the final total minus the services.
            sell_novat_ns = final_novat - svc_sell_novat
            cost_ns_novat = cost_ns / VAT_RATE if cost_ns else 0.0
            profit_ns = sell_novat_ns - cost_ns_novat
            rec.avg_margin_no_services_percent = (
                (profit_ns / sell_novat_ns * 100) if sell_novat_ns else 0.0
            )
            # Delta compares like with like: announced WITH VAT against our
            # total WITH VAT. It used to take the raw tender_amount, and when
            # the platform gave an amount WITHOUT VAT the two sides had
            # different bases and the delta was off by 20%.
            amt = rec.tender_amount or 0.0
            tender_vat = amt if rec.tender_amount_vat_included else amt * VAT_RATE
            rec.delta_to_tender = tender_vat - final_vat

            # Global target KPIs
            if rec.target_total_novat and rec.target_total_novat > 0:
                rec.total_target_delta_novat = rec.target_total_novat - sell_novat
                target_vat = rec.target_total_novat * VAT_RATE
                if target_vat > 0:
                    rec.implied_total_margin_percent = (
                        (target_vat - cost) / target_vat * 100
                    )
                else:
                    rec.implied_total_margin_percent = 0.0
            else:
                rec.total_target_delta_novat = 0.0
                rec.implied_total_margin_percent = 0.0

    # ---- Actions ----------------------------------------------------
    def action_open_lead(self):
        self.ensure_one()
        if not self.lead_id:
            return False
        return {
            "type": "ir.actions.act_window",
            "res_model": "crm.lead",
            "res_id": self.lead_id.id,
            "view_mode": "form",
            "target": "current",
        }

    def _dc_related_calcs(self):
        """For a calculation itself, the related calculation is the record itself."""
        return self

    def action_mark_final(self):
        for rec in self:
            rec.state = "final"
            # exclusive active variant per lead
            if rec.lead_id:
                siblings = self.search([
                    ("lead_id", "=", rec.lead_id.id),
                    ("id", "!=", rec.id),
                ])
                # sudo: a sibling may belong to another salesperson, whom the
                # current user can't write to under the own-records rule.
                # De-activating it is a system-consistency op, not user editing.
                siblings.sudo().write({"is_active_for_lead": False})
            rec.is_active_for_lead = True
        return True

    # ---- Approval rollback ------------------------------------------
    def _dc_unmark_final_blocker(self):
        """Why the rollback is unavailable. An empty string means it is available.

        Returns ready-made text rather than a flag: the same reason is shown
        by the calculator button (as a hint) and by the server exception.
        """
        self.ensure_one()
        if self.state != "final":
            return _("The costing is not approved — nothing to roll back.")
        if not (
            self.user_id.id == self.env.user.id
            or self.env.user.has_group("sales_team.group_sale_manager")
        ):
            return _("Only the author of the calculation or a sales manager "
                     "can cancel the approval.")
        # A quotation that already has something built on it cannot be rolled
        # back: cancelling it would leave transfers and purchases without a
        # basis.
        order = self.quotation_id.sudo()
        if order:
            if order.state not in ("draft", "sent", "cancel"):
                return _(
                    "Quotation %s is already confirmed (%s) — cancel the order first."
                ) % (order.name, order.state)
            if order.picking_ids:
                return _(
                    "Quotation %s already has stock transfers — rollback is not allowed."
                ) % order.name
            if order.invoice_ids:
                return _(
                    "Quotation %s already has invoices — rollback is not allowed."
                ) % order.name
            if order.locked:
                return _(
                    "Quotation %s is locked — unlock it first."
                ) % order.name
        return ""

    def action_unmark_final(self):
        """Cancel the approval: return the calculation to draft.

        The quotation is removed along with the status, otherwise the rollback
        is pointless: `action_create_quotation` refuses while the opportunity
        has a quotation_id, so approving another variant would still not work.
        The quotation is CANCELLED, not deleted: the history stays, and
        "Set to draft" brings it back.
        """
        self.ensure_one()
        blocker = self._dc_unmark_final_blocker()
        if blocker:
            raise UserError(blocker)
        return self._dc_unmark_final_do()

    def _dc_unmark_final_do(self, extra_note=""):
        """The rollback itself, without checks. Shared core for the calculator
        button (`action_unmark_final`, with the blocker check) and for a
        rollback triggered from another module (where that module replaces
        the blocker check).

        `extra_note` is appended to the message in the calculation's chatter.
        """
        self.ensure_one()
        order = self.quotation_id.sudo()
        ctx = {"dc_allow_final_write": True}
        if order:
            if order.state != "cancel":
                # In Odoo 19 sale.order.action_cancel does not open a wizard:
                # it cancels draft invoices and writes state='cancel'. Its only
                # exception is a locked order, which _dc_unmark_final_blocker
                # catches.
                order.action_cancel()
            # sudo on the opportunity: a salesperson may not be allowed to
            # write to someone else's lead, and the "opportunity → quotation"
            # link is technical, not an edit of the procurement.
            if self.lead_id and self.lead_id.sudo().quotation_id == order:
                self.lead_id.sudo().write({"quotation_id": False})
            self.with_context(**ctx).write({"quotation_id": False})

        self.with_context(**ctx).write({"state": "draft"})

        note = _(
            "Approval cancelled by %s. The calculation is editable again."
        ) % self.env.user.name
        if order:
            note += _(" Quotation %s was unlinked from the opportunity and canceled.") % order.name
        if extra_note:
            note += " " + extra_note
        self.message_post(body=note)
        if self.lead_id:
            self.lead_id.sudo().message_post(body=_(
                "Approval of calculation “%s” cancelled.%s"
            ) % (
                self.display_name,
                _(" Quotation %s canceled.") % order.name if order else "",
            ))
        return True

    # ---- Sync with the purchasing board ---------------------------------
    def _dc_lines_with_product(self, product):
        """Calculation lines (kit items + standalone lines) that sell this
        product. A kit as a whole (`kit.product_tmpl_id`) is not included: its
        components are already in item_ids."""
        self.ensure_one()
        items = self.kit_ids.item_ids.filtered(
            lambda i: i.product_id == product)
        standalones = self.standalone_ids.filtered(
            lambda s: s.product_id == product)
        return items, standalones

    def _dc_apply_board_substitution(self, old, new, reason):
        """A purchasing board replaced a product; the calculation must show the same.

        The buyer swaps the OLD product for the NEW one in the customer order,
        stock moves and delivery lines. The calculation used to keep the old
        product, so everyone looking at it (the manager, analytics, the next
        rollback) saw something other than what is physically shipped.

        What changes: `product_id` and the line name. What does NOT change:
        the purchase price and the margin. The sell price is a tender
        commitment, and recomputing it from the new product would shift it.
        The origin is kept in `substituted_from_product_id` (the previous
        product, as on the board) and in the note.

        The calculation is approved, so we write under `dc_allow_final_write`:
        this is not a human edit of the calculation but a mirror of a fact
        from the board. Returns the (items, standalones) that were changed;
        both empty means nothing matched (for example, a component of an
        expanded kit was replaced that has no line of its own in the
        calculation).
        """
        self.ensure_one()
        items, standalones = self._dc_lines_with_product(old)
        if not items and not standalones:
            return items, standalones
        note = _("%(who)s, %(when)s: %(old)s → %(new)s. %(reason)s") % {
            "who": self.env.user.name,
            "when": format_date(self.env, fields.Date.context_today(self)),
            "old": old.display_name, "new": new.display_name,
            "reason": reason or "",
        }
        ctx = {"dc_allow_final_write": True}
        for rec in list(items) + list(standalones):
            # "Replaced from" = the PREVIOUS product, as on the board. Keeping
            # the first product of the chain is wrong: replacing back
            # (A → B → A) would show "A, was: A".
            rec.sudo().with_context(**ctx).write({
                "product_id": new.id,
                "name": new.display_name,
                "substituted_from_product_id": old.id,
                "substitution_note": note,
            })
        self.sudo().message_post(body=Markup(_(
            "⇄ The buyer replaced a product: <b>%(new)s</b> instead of "
            "<b>%(old)s</b> (%(count)s lines). Reason: %(reason)s. "
            "Prices and margins of the calculation are unchanged."
        )) % {"new": new.display_name, "old": old.display_name,
             "count": len(items) + len(standalones),
             "reason": reason or "—"})
        return items, standalones

    def _dc_apply_board_addition(self, product, qty, cost_vat, note):
        """The purchasing board added a line that was missing from the calculation.

        Counterpart of `_dc_apply_board_substitution`, but for ADDING. In a
        production case the calculation of a kit lacked its main module,
        without which the kit does not work. The calculation was already
        approved and locked (the manager is not meant to reopen it), so the
        buyer adds the line with an "Add to order" button and the system
        writes the row.

        The row is a STANDALONE line, not part of a kit: a standalone line
        always produces its own quotation line, so the next "Change
        calculation" rebuilds the same order, and a phantom kit does not fall
        apart into components because its composition differs from the BoM.

        The sell price is 0 (see `deal.calc.standalone.procurement_added`).
        Returns the created row.
        """
        self.ensure_one()
        qty = int(qty or 0)
        seq = max(self.standalone_ids.mapped("sequence") or [0]) + 10
        rec = self.env["deal.calc.standalone"].sudo().with_context(
            dc_allow_final_write=True).create({
                "calc_id": self.id,
                "sequence": seq,
                "product_id": product.id,
                "name": product.display_name,
                "qty": qty,
                "cost": cost_vat or 0.0,
                "margin_percent": 0.0,
                "procurement_added": True,
                "procurement_note": note or False,
            })
        self.sudo().message_post(body=_(
            "➕ The buyer added a missing line to the calculation: "
            "%(prod)s × %(qty)s. Sell price is 0, so the contract amount is "
            "unchanged; the purchase cost of %(cost).2f incl. VAT reduces "
            "the profit. %(note)s"
        ) % {"prod": product.display_name, "qty": qty,
             "cost": (cost_vat or 0.0) * qty, "note": note or ""})
        return rec

    def _dc_revert_board_addition(self, row, reason):
        """The manager rejected a line added by purchasing: remove it from the calculation.

        Counterpart of `_dc_apply_board_addition`. The row is DELETED, not
        flagged: the calculation is the source of the quotation, and the next
        "Change calculation" must not bring back into the order what the
        manager turned down. A trace stays in the calculation's chatter.

        A row of another calculation, or one not "added by purchasing", is
        left alone, so this method cannot become a way to delete anything
        from an approved calculation.
        """
        self.ensure_one()
        row = row.sudo().exists()
        if not row or row.calc_id != self.sudo() or not row.procurement_added:
            return False
        label = "%s × %s" % (row.name, row.qty)
        row.with_context(dc_allow_final_write=True).unlink()
        self.sudo().message_post(body=_(
            "↩️ The manager rejected a line added by purchasing: %(what)s. "
            "The row was removed from the calculation. Reason: %(reason)s"
        ) % {"what": label, "reason": reason or "—"})
        return True

    def action_set_active_for_lead(self):
        """Mark this calc as the lead's primary/active variant, exclusively.

        Backs the "Main" button in the variants table on the crm.lead
        "Proposal calculator" tab. Unlike action_mark_final it does NOT touch
        state: a draft variant can be the main one.
        Anything that needs the lead's current calculation should read the
        variant with is_active_for_lead set.
        """
        self.ensure_one()
        if self.lead_id:
            siblings = self.search([
                ("lead_id", "=", self.lead_id.id),
                ("id", "!=", self.id),
                ("is_active_for_lead", "=", True),
            ])
            if siblings:
                # sudo — see action_mark_final (sibling may be another user's).
                siblings.sudo().write({"is_active_for_lead": False})
        self.is_active_for_lead = True
        return True

    def mark_first_variant_active(self):
        """Mark this calc "Main" IF it is the first variant of its lead.

        The first created variant of a lead gets the "Main" status. No-op when the lead already has other variants (a later
        variant must not steal the primary flag) or when the calc has no lead.
        Idempotent; safe to call after every lead-bound creation path.
        sudo on the sibling check so another user's variant on the same lead
        still counts (a plain salesman can't read other users' rows otherwise).
        """
        self.ensure_one()
        if not self.lead_id:
            return False
        others = self.sudo().search([
            ("lead_id", "=", self.lead_id.id),
            ("id", "!=", self.id),
        ], limit=1)
        if others:
            return False
        self.action_set_active_for_lead()
        return True

    def action_archive_calc(self):
        self.write({"state": "archived", "is_active_for_lead": False})
        return True

    def action_unarchive_calc(self):
        self.write({"state": "draft"})
        return True

    def action_clone(self):
        self.ensure_one()
        new_name = _("%s (copy)") % self.name
        copy = self.copy({"name": new_name, "state": "draft", "is_active_for_lead": False})
        return {
            "type": "ir.actions.act_window",
            "res_model": "deal.calc",
            "res_id": copy.id,
            "view_mode": "form",
            "target": "current",
        }

    def copy(self, default=None):
        self.ensure_one()
        default = dict(default or {})
        default.setdefault("name", _("%s (copy)") % (self.name or ""))
        new = super().copy(default)
        for kit in self.kit_ids:
            new_kit = kit.copy({"calc_id": new.id})
            for item in kit.item_ids:
                item.copy({"kit_id": new_kit.id})
            for svc in kit.service_ids:
                svc.copy({"kit_id": new_kit.id})
        for sa in self.standalone_ids:
            sa.copy({"calc_id": new.id})
        return new

    def action_add_kit(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "res_model": "deal.calc.add.kit.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {"default_calc_id": self.id},
        }

    def action_add_standalone(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "res_model": "deal.calc.add.product.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {"default_calc_id": self.id},
        }

    def create_kit_from_standalones(self, name=None):
        """Bundle all standalone lines of this calc into one new virtual kit.

        Virtual kit = deal.calc.kit WITHOUT product_tmpl_id (no catalog
        template / phantom BoM): it lives only inside this calculation. Goods
        become kit items (their per-line margin is kept as an individual
        margin so the kit price doesn't collapse to 0 %); services become kit
        services (0 % by design). The source standalones are then removed, so
        the standalone lines block is cleared.

        action_create_quotation already handles template-less kits (expands
        item_ids into individual SOLs), so a virtual kit yields a valid
        quotation with no downstream change. Callable over RPC from the OWL
        "Create kit" button. Returns the new kit id, or False if no
        standalones.
        """
        self.ensure_one()
        standalones = self.standalone_ids.sorted(lambda s: (s.sequence, s.id))
        if not standalones:
            return False

        Kit = self.env["deal.calc.kit"]
        Item = self.env["deal.calc.kit.item"]
        Service = self.env["deal.calc.kit.service"]

        next_seq = 10
        if self.kit_ids:
            next_seq = max(self.kit_ids.mapped("sequence")) + 10

        # Default the kit name from its positions, joined by comma — the same
        # way catalog kits are named. WITHOUT article codes: use the product's
        # bare name; fall back to stripping a leading "[code] " from the stored
        # display name. Capped so a huge list doesn't blow the header.
        def _bare_name(sa):
            if sa.product_id and sa.product_id.name:
                return sa.product_id.name
            return re.sub(r"^\[[^\]]*\]\s*", "", (sa.name or ""))
        default_name = ", ".join(
            n for n in (_bare_name(sa).strip() for sa in standalones) if n
        )[:150].strip(", ")
        kit = Kit.create({
            "calc_id": self.id,
            "sequence": next_seq,
            "name": (name or "").strip() or default_name or _("New Kit"),
            # product_tmpl_id intentionally empty → virtual kit
            "qty": 1,
            "margin_default": 0.0,
        })

        item_seq = 10
        svc_seq = 10
        for sa in standalones:
            if sa.is_service:
                Service.create({
                    "kit_id": kit.id,
                    "sequence": svc_seq,
                    "product_id": sa.product_id.id,
                    "name": sa.name,
                    "cost": sa.cost,
                    "qty": sa.qty or 1,
                    "manager_note": sa.manager_note or False,
                })
                svc_seq += 10
            else:
                item_vals = {
                    "kit_id": kit.id,
                    "sequence": item_seq,
                    "product_id": sa.product_id.id,
                    "name": sa.name,
                    "cost": sa.cost,
                    "qty": sa.qty or 1,
                    "manager_note": sa.manager_note or False,
                }
                # Only a NON-ZERO standalone margin becomes an individual
                # margin. A zero margin must NOT flag the item individual —
                # otherwise the kit wrongly shows "auto-fit unavailable" +
                # reset ↺ with margin 0, and autofit is disabled for nothing
                # (reported bug). Zero-margin items inherit the kit default,
                # exactly like catalog-kit items do.
                if sa.margin_percent:
                    item_vals["has_own_margin"] = True
                    item_vals["own_margin_percent"] = sa.margin_percent
                Item.create(item_vals)
                item_seq += 10

        standalones.unlink()
        return kit.id

    # ---- Global target autofit -------------------------------------
    def _calc_total_novat_at_margin(self, margin, round6=None):
        """Simulate total_sell_novat across the whole deal.calc if we applied
        the given ``margin`` uniformly to all kits and standalone items that
        do NOT have locked individual margins / service flag.

        Fixed parts (not affected by the simulated margin):
        - Kits with has_individual_margin=True — treated as constants.
        - Kit services (always 0 % margin).
        - Standalone items marked as services (always 0 %).

        ``round6=None`` takes the rounding rule from the calculation itself
        (disabled while a manual final price is in effect).
        """
        self.ensure_one()
        if round6 is None:
            round6 = not self.final_price_override
        # Real amounts pass through fields with digits=(16, 2), so cents are
        # rounded on every kit and on the unit price of a standalone line. In
        # multiple-of-6 mode this is noise (the grid step is 6 currency
        # units), but the final price is targeted to the cent, so the
        # simulation must round the same way, otherwise a "discrepancy with
        # lines" would remain after fitting. The legacy branch is left alone:
        # it has worked for years, and a change in rounding would shift
        # already fitted margins.
        mirror_store_rounding = not round6
        total_novat = 0.0
        for kit in self.kit_ids:
            if kit.has_individual_margin:
                total_novat += kit.sell_novat or 0.0
                continue
            kit_sell_vat = 0.0
            for item in kit.item_ids:
                sell_vat = compute_sell_vat(item.cost, margin, round6=round6)
                kit_sell_vat += (sell_vat or 0.0) * (item.qty or 0) * (kit.qty or 0)
            for svc in kit.service_ids:
                # Services: CEIL6-rounded sell (0 margin), like goods.
                svc_sell_vat = compute_sell_vat(svc.cost or 0.0, 0.0, round6=round6)
                kit_sell_vat += (svc_sell_vat or 0.0) * (svc.qty or 0) * (kit.qty or 0)
            kit_novat = kit_sell_vat / VAT_RATE
            total_novat += round(kit_novat, 2) if mirror_store_rounding else kit_novat
        for sa in self.standalone_ids:
            if sa.is_service:
                sell_vat = compute_sell_vat(sa.cost or 0.0, 0.0, round6=round6)
            else:
                sell_vat = compute_sell_vat(sa.cost, margin, round6=round6)
            unit_novat = (sell_vat or 0.0) / VAT_RATE
            if mirror_store_rounding:
                unit_novat = round(unit_novat, 2)
            total_novat += unit_novat * (sa.qty or 0)
        return total_novat

    def _find_global_margin_for_target(self, target, round6=None):
        self.ensure_one()
        if round6 is None:
            round6 = not self.final_price_override
        if not round6:
            # Without the multiple-of-6 rule the price is continuous in the
            # margin, so bisection brings the total to the final price to
            # within cents. A 0.01 step does not work here: on large amounts
            # it costs hundreds of currency units.
            if self._calc_total_novat_at_margin(0.0, round6=False) > target:
                # Even at zero margin the lines cost more than the final
                # price: we do not go below cost, the difference stays in
                # final_price_residual_novat and is visible to the manager.
                return 0.0
            lo, hi = 0.0, MAX_MARGIN
            for _ in range(80):
                mid = (lo + hi) / 2.0
                if self._calc_total_novat_at_margin(mid, round6=False) <= target:
                    lo = mid
                else:
                    hi = mid
            # 8 decimals: the same as the margin fields themselves hold
            # (truncating to 4 shifts the price, see margin_percent). It is
            # TRUNCATION, not rounding: a line price is stepwise (a cent per
            # unit × quantity), and rounding up jumps a step, so the total
            # came out 5 cents above the entered value. Truncation leaves the
            # margin slightly lower, i.e. the total slightly below the final
            # price.
            return int(lo * 1e8) / 1e8
        lo, hi, best = 0.0, MAX_MARGIN, 0.0
        for _ in range(200):
            mid = round((lo + hi) * 50) / 100  # 0.01 precision
            if self._calc_total_novat_at_margin(mid, round6=True) <= target:
                best = mid
                lo = mid + 0.01
            else:
                hi = mid - 0.01
            if hi < lo:
                break
        return round(best * 100) / 100

    def action_apply_global_target(self):
        for rec in self:
            if not rec.target_total_novat or rec.target_total_novat <= 0:
                continue
            margin = rec._find_global_margin_for_target(rec.target_total_novat)
            # Apply uniformly to kits without individual margins
            kits_to_update = rec.kit_ids.filtered(lambda k: not k.has_individual_margin)
            if kits_to_update:
                kits_to_update.with_context(deal_calc_skip_reset=True).write({
                    "margin_default": margin,
                    "target_price_novat": 0.0,  # per-kit target is superseded
                })
            # Apply to non-service standalone items
            sa_to_update = rec.standalone_ids.filtered(lambda s: not s.is_service)
            if sa_to_update:
                sa_to_update.write({"margin_percent": margin})
        return True

    def action_clear_global_target(self):
        self.write({"target_total_novat": 0.0})
        return True

    # ---- Final (auction) price --------------------------------------
    def _dc_check_final_price_rights(self):
        """Who may enter the final price.

        We deliberately do NOT look at state: the auction takes place after
        the calculation is approved, so forbidding it for "final" would defeat
        the whole mechanism. The lock of an approved calculation stays in
        force for everything else: lines, kits and margins are not edited by
        hand (except by the auto-fit to this very final price).
        """
        self.ensure_one()
        user = self.env.user
        # An administrator may do everything: this is the first condition,
        # before any custom logic (previously the gate rejected the admin and
        # seed scripts running as superuser).
        if self.env.su or user.id == SUPERUSER_ID or user.has_group("base.group_system"):
            return
        if self.user_id.id == user.id:
            return
        if user.has_group("sales_team.group_sale_manager"):
            return
        raise UserError(_(
            "Only the calculation author or the head of sales can enter the actual price."
        ))

    def _snapshot_margins(self):
        """Line margins before the override, so that "Reset" is a true rollback."""
        self.ensure_one()
        return {
            "kits": {str(k.id): k.margin_default or 0.0 for k in self.kit_ids},
            "standalones": {
                str(s.id): s.margin_percent or 0.0 for s in self.standalone_ids
            },
        }

    def _apply_final_price_to_lines(self):
        """Fit the line margins to the final price (without the multiple-of-6 rule).

        The same fitting as "target for the whole purchase": one margin for
        all kits and standalone lines WITHOUT an individual margin. Individual
        margins are a deliberate decision of the manager, the auto-fit does
        not touch them.

        dc_allow_final_write: the calculation may be approved, and the lock
        would otherwise not allow the fitted margin to be written. This is not
        a retroactive edit of the calculation but a transfer of the auction
        result into the same lines.
        """
        self.ensure_one()
        target = self.final_price_novat or 0.0
        if target <= 0:
            return 0.0
        margin = self._find_global_margin_for_target(target, round6=False)
        ctx = {"dc_allow_final_write": True, "deal_calc_skip_reset": True}
        kits = self.kit_ids.filtered(lambda k: not k.has_individual_margin)
        if kits:
            kits.with_context(**ctx).write({
                "margin_default": margin,
                "target_price_novat": 0.0,  # target is superseded by the final price
            })
        standalones = self.standalone_ids.filtered(lambda s: not s.is_service)
        if standalones:
            standalones.with_context(**ctx).write({"margin_percent": margin})
        return margin

    def action_set_final_price(self, kind, amount):
        """Enter the final auction price. ``kind`` is 'novat' or 'vat'.

        The other amount is computed from the entered one, so exactly one is
        always edited; otherwise two independent figures would drift apart on
        VAT rounding.
        """
        self.ensure_one()
        if kind not in ("novat", "vat"):
            raise UserError(_("Unknown actual price field: %s") % kind)
        self._dc_check_final_price_rights()
        try:
            value = round(float(amount or 0.0), 2)
        except (TypeError, ValueError):
            raise UserError(_("The actual price must be a number."))
        if value <= 0:
            # Zero is read as "remove the override", so the manager does not
            # need to look for a separate button.
            return self.action_clear_final_price()
        if kind == "vat":
            new_vat = value
            new_novat = round(value / VAT_RATE, 2)
        else:
            new_novat = value
            new_vat = round(value * VAT_RATE, 2)

        was_on = self.final_price_override
        old_novat = self.final_price_novat or 0.0
        old_vat = self.final_price_vat or 0.0
        lines_novat = self.total_sell_novat or 0.0

        vals = {
            "final_price_override": True,
            "final_price_novat": new_novat,
            "final_price_vat": new_vat,
            "final_price_edited_field": kind,
        }
        if not was_on:
            vals["final_price_margin_backup"] = self._snapshot_margins()
        # Write the override BEFORE fitting: the lines must be recomputed
        # without the multiple-of-6 rule, otherwise the fit targets the old
        # price grid.
        self.with_context(dc_allow_final_write=True).write(vals)
        margin = self._apply_final_price_to_lines()

        self._log_final_price(
            action="set", kind=kind, old_novat=old_novat, old_vat=old_vat,
            new_novat=new_novat, new_vat=new_vat,
            lines_novat=lines_novat, margin=margin,
        )
        return True

    def action_clear_final_price(self):
        """Remove the final price and restore the margins that preceded it."""
        self.ensure_one()
        self._dc_check_final_price_rights()
        if not (self.final_price_override or self.final_price_novat
                or self.final_price_vat):
            return False
        old_novat = self.final_price_novat or 0.0
        old_vat = self.final_price_vat or 0.0
        lines_novat = self.total_sell_novat or 0.0
        backup = self.final_price_margin_backup or {}

        self.with_context(dc_allow_final_write=True).write({
            "final_price_override": False,
            "final_price_novat": 0.0,
            "final_price_vat": 0.0,
            "final_price_edited_field": False,
            "final_price_margin_backup": False,
        })
        # Margin rollback. Lines may have disappeared after the override, so
        # we take only those that still exist and skip the rest silently.
        ctx = {"dc_allow_final_write": True, "deal_calc_skip_reset": True}
        for kit_id, margin in (backup.get("kits") or {}).items():
            kit = self.kit_ids.filtered(lambda k, i=int(kit_id): k.id == i)
            if kit:
                kit.with_context(**ctx).write({"margin_default": margin})
        for sa_id, margin in (backup.get("standalones") or {}).items():
            sa = self.standalone_ids.filtered(lambda s, i=int(sa_id): s.id == i)
            if sa:
                sa.with_context(**ctx).write({"margin_percent": margin})

        self._log_final_price(
            action="clear", kind=False, old_novat=old_novat, old_vat=old_vat,
            new_novat=0.0, new_vat=0.0, lines_novat=lines_novat, margin=0.0,
        )
        return True

    def _log_final_price(self, action, kind, old_novat, old_vat,
                         new_novat, new_vat, lines_novat, margin):
        """Write to the manual price change log (who, when, was, now).

        sudo: only an administrator can read the log and nobody has write
        access; rows are created by the system only, which is why they cannot
        be forged.
        """
        self.ensure_one()
        self.env["deal.calc.price.log"].sudo().create({
            "calc_id": self.id,
            "calc_name": self.display_name,
            "user_id": self.env.user.id,
            "action": action,
            "edited_field": kind or False,
            "old_novat": old_novat,
            "old_vat": old_vat,
            "new_novat": new_novat,
            "new_vat": new_vat,
            "lines_novat": lines_novat,
            "applied_margin": margin,
            "calc_state": self.state,
        })

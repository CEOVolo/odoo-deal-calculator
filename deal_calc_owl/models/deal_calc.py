"""Extensions on deal.calc for the OWL calculator.

- read_calc_tree: one RPC for the entire deal.calc tree.
- add_kit_from_template: atomic kit creation + item copy from mrp.bom phantom.
- add_product_standalone / add_service_to_kit: inline-selector helpers.
- read_catalogs: kit templates (product.template with phantom BoM) + products + services.
- action_create_quotation: turn the calc into a sale.order linked to the lead
  (standalone SOL vals come from the `_dc_sol_vals_standalone` hook).
- set_manager_note: per-item manager → buyer note.
"""
import logging
import re

from odoo import _, api, fields, models
from odoo.exceptions import UserError

# CEIL6 rounding shared with the calculator math — services sell at ceil6(cost).
from odoo.addons.deal_calc.models.deal_calc_kit_item import compute_sell_vat

_logger = logging.getLogger(__name__)


CALC_FIELDS = [
    "name", "state", "tender_amount", "target_total_novat",
    # announced budget in both forms (with / without VAT) + which one the tender platform gave
    "tender_amount_vat_included", "tender_amount_novat", "tender_amount_vat",
    "total_cost_vat", "total_sell_vat", "total_sell_novat",
    "total_profit", "avg_margin_percent", "avg_margin_no_services_percent",
    "delta_to_tender",
    # final (auction) price: override + the total the manager sees
    "final_price_override", "final_price_novat", "final_price_vat",
    "final_price_edited_field", "final_price_residual_novat",
    "final_sell_novat", "final_sell_vat", "total_vat_amount",
    "total_target_delta_novat", "implied_total_margin_percent",
    "lead_id", "partner_id", "user_id", "currency_id",
    "is_active_for_lead", "quotation_id",
]

KIT_FIELDS = [
    "sequence", "name", "qty", "margin_default", "target_price_novat",
    "has_individual_margin", "cost_vat", "sell_vat", "sell_novat",
    "unit_price_novat", "unit_price_vat", "target_delta_novat",
    "implied_margin_percent", "product_tmpl_id", "kit_type",
]

ITEM_FIELDS = [
    "sequence", "name", "cost", "qty",
    "has_own_margin", "own_margin_percent",
    "margin_effective", "is_inherited",
    "sell_vat_unit", "sell_novat_unit",
    "subtotal_qty", "total_sell_vat", "total_cost",
    "product_id", "manager_note",
    # trace of a substitution made by purchasing
    "substituted_from_product_id", "substitution_note",
]

SERVICE_FIELDS = [
    "sequence", "name", "cost", "qty",
    "sell_vat_unit", "sell_novat_unit",
    "subtotal_qty", "total_sell_vat", "total_cost",
    "product_id", "manager_note",
]

STANDALONE_FIELDS = [
    "sequence", "name", "cost", "qty", "margin_percent", "is_service",
    "sell_vat_unit", "sell_novat_unit", "total_sell_vat", "total_cost",
    "product_id", "manager_note",
    # trace of a substitution made by purchasing
    "substituted_from_product_id", "substitution_note",
    # added from the purchasing board
    "procurement_added", "procurement_note",
]

# Models the set_manager_note RPC accepts — explicit whitelist so a forged
# client can't write to arbitrary models via this endpoint.
MANAGER_NOTE_MODELS = (
    "deal.calc.kit.item",
    "deal.calc.kit.service",
    "deal.calc.standalone",
)
MANAGER_NOTE_MAX_LEN = 2000


class DealCalc(models.Model):
    _inherit = "deal.calc"

    def user_can_view_others(self):
        """True if the current user holds the “view other users' calculations”
        right. Drives whether the OWL shows the “Others' calculations” tab.

        NOT @api.model — the OWL calls it via orm.call(..., [[]]) (empty
        recordset as self), same pattern as read_catalogs; @api.model would
        add an extra positional arg and raise TypeError.
        """
        return self.env.user.has_group("deal_calc.group_deal_calc_view_all")

    # ---- Read entire calc tree in one RPC ---------------------------
    def read_calc_tree(self):
        """Return {calc, kits:[{...,items,services}], standalones}."""
        self.ensure_one()
        # sudo: when viewing someone else's variant the calc is readable (read-all
        # rule) but its lead_id/partner_id may point to a crm.lead the salesman
        # can't read directly — reading those M2o display names without sudo
        # raises AccessError. The variant data itself is allowed to be shown.
        calc_data = self.sudo().read(CALC_FIELDS)[0]
        # UI guard for other users' variants: own variant or manager → editable.
        # Read isn't restricted, so a salesman can open someone else's variant;
        # the OWL renders it view-only. The own-records write-rule is the real
        # server-side guard.
        # An approved calculation (state='final') is editable by NOBODY, neither
        # the author nor a manager: the quotation, purchasing and production
        # are already tied to it. The server-side lock is deal.calc.lock.mixin;
        # this flag only lets the OWL draw view mode at once instead of hitting
        # an error on every action.
        calc_data["can_edit"] = bool(
            self.state != "final"
            and (
                self.user_id.id == self.env.user.id
                or self.env.user.has_group("sales_team.group_sale_manager")
            )
        )
        # The final (auction) price can be entered on an approved calculation
        # too, because the auction happens after approval. So this is a
        # separate right, not derived from can_edit, which is always False on
        # final.
        calc_data["can_set_final_price"] = bool(
            self.user_id.id == self.env.user.id
            or self.env.user.has_group("sales_team.group_sale_manager")
        )
        # Approval rollback: empty means allowed, otherwise a ready-made reason
        # for refusing. The client gets the reason so the button explains
        # itself with a tooltip instead of silently disappearing (which is
        # exactly what confused a manager).
        calc_data["unmark_final_blocker"] = self._dc_unmark_final_blocker()
        kits = []
        for kit in self.kit_ids.sorted(lambda k: (k.sequence, k.id)):
            kit_data = kit.read(KIT_FIELDS)[0]
            kit_data["items"] = kit.item_ids.sorted(lambda i: (i.sequence, i.id)).read(ITEM_FIELDS)
            kit_data["services"] = kit.service_ids.sorted(lambda s: (s.sequence, s.id)).read(SERVICE_FIELDS)
            kits.append(kit_data)

        standalones = self.standalone_ids.sorted(lambda s: (s.sequence, s.id)).read(STANDALONE_FIELDS)

        return {"calc": calc_data, "kits": kits, "standalones": standalones}

    # ---- Catalog data for inline selectors --------------------------
    # Deliberately NOT @api.model. The OWL calls this via orm.call(..., [[], calcId]),
    # so the first argument is the ids of an empty recordset. With @api.model
    # Odoo would pass it to the method as a plain positional argument and the
    # call would fail with TypeError. That is exactly what broke the
    # calculator for everyone in a production regression.
    def read_catalogs(self, calc_id=None):
        """Return kit templates (product.template w/ phantom BoM) + products + services."""
        Template = self.env["product.template"]
        Product = self.env["product.product"]

        # Kits: product.template with sale_ok=True and a phantom BoM
        templates = Template.search_read(
            [("sale_ok", "=", True),
             ("bom_ids.type", "=", "phantom"),
             ("active", "=", True)],
            ["name", "default_code", "dc_kit_type", "dc_cost_vat"],
            order="dc_kit_type, name",
        )
        # Frontend expects "cost" key — add it from dc_cost_vat
        for t in templates:
            t["cost"] = t.pop("dc_cost_vat", 0.0)

        # Products for the "Add product" dropdown = every active non-service
        # product that is NOT a phantom-kit template (kits are the list above).
        # This covers BOTH purchased components (sale_ok=False) AND sellable
        # standalone products (sale_ok=True without a phantom BoM) — the latter were
        # previously invisible: not a component (sale_ok=True) and not a kit
        # (no phantom BoM), so they fell through and couldn't be added at all.
        kit_tmpl_ids = [t["id"] for t in templates]
        prods = Product.search_read(
            [("active", "=", True),
             ("product_tmpl_id.type", "!=", "service"),
             ("product_tmpl_id", "not in", kit_tmpl_ids)],
            ["display_name", "default_code", "categ_id", "dc_cost_vat_tmpl"],
            order="categ_id, default_code",
            limit=2000,
        )
        for p in prods:
            p["name"] = p.pop("display_name")
            p["cost"] = p.pop("dc_cost_vat_tmpl", 0.0) or 0.0
            p["category"] = p["categ_id"][1] if p.get("categ_id") else ""

        # Services
        svcs = Product.search_read(
            [("active", "=", True),
             ("product_tmpl_id.type", "=", "service")],
            ["display_name", "default_code", "categ_id", "dc_cost_vat_tmpl"],
            order="categ_id, default_code",
            limit=2000,
        )
        for s in svcs:
            s["name"] = s.pop("display_name")
            s["cost"] = s.pop("dc_cost_vat_tmpl", 0.0) or 0.0
            s["category"] = s["categ_id"][1] if s.get("categ_id") else ""

        return {"kit_templates": templates, "products": prods, "services": svcs}

    # ---- Manager → buyer note (per-item comment) -------------------
    def set_manager_note(self, model_name, rec_id, note):
        """Write the manager_note on a single calc-child record.

        Single RPC endpoint for all three child models (kit item / kit
        service / standalone). Trims, caps at 2000 chars, stores empty
        as `False` so truthiness checks (icon filled/empty) work cleanly
        everywhere.

        Returns True on success, False on invalid model (silent ignore
        rather than raising — frontend has no recovery path).
        """
        if model_name not in MANAGER_NOTE_MODELS:
            return False
        clean = (note or "").strip()[:MANAGER_NOTE_MAX_LEN] or False
        rec = self.env[model_name].browse(int(rec_id))
        if not rec.exists():
            return False
        rec.write({"manager_note": clean})
        return True

    # ---- Inline creation helpers -----------------------------------
    def add_kit_from_template(self, product_tmpl_id, qty=1, margin=0.0):
        """Create a kit on this calc from a product.template with phantom BoM.

        Copies bom_line_ids into kit.items — each item is editable without
        affecting the template.
        """
        self.ensure_one()
        template = self.env["product.template"].browse(int(product_tmpl_id))
        if not template.exists():
            return False
        bom = template.bom_ids.filtered(lambda b: b.type == "phantom")[:1]
        if not bom:
            return False

        Kit = self.env["deal.calc.kit"]
        Item = self.env["deal.calc.kit.item"]

        next_seq = 10
        if self.kit_ids:
            next_seq = max(self.kit_ids.mapped("sequence")) + 10

        kit = Kit.create({
            "calc_id": self.id,
            "sequence": next_seq,
            "name": template.name,
            "product_tmpl_id": template.id,
            "qty": max(1, int(qty or 1)),
            "margin_default": max(0.0, min(99.99, float(margin or 0.0))),
        })

        for seq, line in enumerate(bom.bom_line_ids, start=1):
            product = line.product_id
            Item.create({
                "kit_id": kit.id,
                "sequence": seq * 10,
                "product_id": product.id,
                "name": product.display_name,
                "cost": product.product_tmpl_id.dc_cost_vat or 0.0,
                "qty": int(line.product_qty or 1),
            })
        return kit.id

    def add_product_standalone(self, product_id, qty=1, margin=0.0):
        """Append a standalone product/service to this calc."""
        self.ensure_one()
        Product = self.env["product.product"]
        product = Product.browse(int(product_id))
        if not product.exists():
            return False

        is_service = product.product_tmpl_id.type == "service"
        cost = product.product_tmpl_id.dc_cost_vat or 0.0

        next_seq = 10
        if self.standalone_ids:
            next_seq = max(self.standalone_ids.mapped("sequence")) + 10

        rec = self.env["deal.calc.standalone"].create({
            "calc_id": self.id,
            "sequence": next_seq,
            "product_id": product.id,
            "name": product.display_name,
            "cost": cost,
            "qty": max(1, int(qty or 1)),
            "margin_percent": 0.0 if is_service else max(0.0, min(99.99, float(margin or 0.0))),
        })
        return rec.id

    # ---- Create Quotation (sale.order) -----------------------------
    def action_create_quotation(self):
        """Create a sale.order from this calc, linked to the lead.

        Strategy (one line per kit, the phantom BoM does the rest):
        - For each kit with a product_tmpl_id that has a phantom BoM AND
          whose composition matches calc.kit.item_ids → 1 SOL with the kit
          product. Phantom BoM is expanded by procurement on confirm.
        - Otherwise (no template OR composition diverges) → expand
          item_ids into individual SOLs (fallback).
        - Services in kit → separate SOLs (qty multiplied by kit.qty).
        - Standalone products & services → 1 SOL per row.

        Sets calc.quotation_id and lead.quotation_id, then opens the SO.
        """
        self.ensure_one()
        if not self.lead_id:
            raise UserError(_("Link a CRM opportunity before approving."))
        if not self.partner_id:
            raise UserError(_("Enter the client."))
        if not (self.kit_ids or self.standalone_ids):
            raise UserError(_("The calculation is empty — nothing to approve."))
        if self.lead_id.quotation_id:
            raise UserError(
                _("This opportunity's costing is already approved (%s).")
                % self.lead_id.quotation_id.name
            )
        self._dc_assert_no_orphan_lines()

        # Activate this calc as the lead's main variant.
        siblings = self.search([
            ("lead_id", "=", self.lead_id.id),
            ("id", "!=", self.id),
        ])
        if siblings:
            # sudo: a sibling may belong to another salesperson (the own-records
            # write rule would otherwise block de-activating it).
            siblings.sudo().write({"is_active_for_lead": False})
        if not self.is_active_for_lead:
            self.is_active_for_lead = True

        order_vals = {
            "partner_id": self.partner_id.id,
            "opportunity_id": self.lead_id.id,
            "origin": self.lead_id.name,
        }
        if self.lead_id.user_id:
            order_vals["user_id"] = self.lead_id.user_id.id
        if self.lead_id.team_id:
            order_vals["team_id"] = self.lead_id.team_id.id
        # The quotation is issued by the company taking part in the tender
        # (the lead's company_id), so stock.picking and account.move inherit
        # the right company.
        if self.lead_id.company_id:
            order_vals["company_id"] = self.lead_id.company_id.id
        # Contract term → the quotation's native commitment_date.
        # We store the LATEST DELIVERY DATE (contract date minus the
        # installation period), not the contract date itself: in core,
        # commitment_date means "when the goods must be at the customer" and
        # propagates from there to stock.move.date_deadline →
        # stock.picking.date_deadline, i.e. it drives the warehouse and the
        # carrier, who do not care about installation.
        deadline = (
            self.lead_id.delivery_deadline_date
            if "delivery_deadline_date" in self.lead_id._fields
            else False
        )
        if deadline:
            order_vals["commitment_date"] = deadline

        SO = self.env["sale.order"].sudo()
        SOL = self.env["sale.order.line"].sudo()
        order = SO.with_company(
            self.lead_id.company_id or self.env.company
        ).create(order_vals)

        # ---- Kits ---------------------------------------------------
        for kit in self.kit_ids:
            tmpl = kit.product_tmpl_id
            phantom_bom = (
                tmpl.bom_ids.filtered(lambda b: b.type == "phantom")[:1]
                if tmpl else False
            )

            # One SOL per kit (phantom BoM exploded by procurement on
            # confirm) is incompatible with per-item manager notes: a single
            # kit SOL carries no per-component carrier. If any item has a
            # note, fall back to expanded lines so each item gets its own SOL with
            # dc_manager_note set.
            has_notes = self._kit_has_manager_notes(kit)
            if (
                tmpl
                and phantom_bom
                and not self._kit_diverges_from_bom(kit, phantom_bom)
                and not has_notes
            ):
                # Single SOL for kit-product. Phantom BoM exploded by procurement on confirm.
                product = tmpl.product_variant_id
                if not product:
                    # An archived kit also gives an empty product_variant_id
                    # (active_test trims the one2many), and the old "has no
                    # variants" error sent people looking for a variant problem
                    # that does not exist. Tell the two cases apart explicitly.
                    # Look the variant up with a SEARCH, not via
                    # tmpl.with_context(active_test=False).product_variant_id:
                    # the x2many is already cached as empty and a context change
                    # does not re-read it, so the check would silently keep
                    # giving the old message.
                    archived_variant = self.env["product.product"].with_context(
                        active_test=False).search_count([("product_tmpl_id", "=", tmpl.id)])
                    if not archived_variant:
                        raise UserError(
                            _("Template %s has no variants.") % tmpl.name
                        )
                    raise UserError(_(
                        "Kit “%s” is archived, so a quotation cannot be made from it. "
                        "Remove this line and add a current kit from the catalog."
                    ) % tmpl.name)
                qty = kit.qty or 1
                # Odoo's sale_margin compares price_subtotal (no-VAT) to
                # purchase_price (no-VAT), so we strip the VAT from cost too.
                unit_price_no_vat = (
                    (kit.sell_vat / qty / 1.2) if qty else 0.0
                )
                unit_cost_no_vat = (
                    (kit.cost_vat / qty / 1.2) if qty else 0.0
                )
                SOL.create({
                    "order_id": order.id,
                    "product_id": product.id,
                    "name": product.display_name,
                    "product_uom_qty": qty,
                    "price_unit": unit_price_no_vat,
                    "purchase_price": unit_cost_no_vat,
                })
            else:
                if has_notes and tmpl and phantom_bom:
                    _logger.info(
                        "deal_calc_owl: expanding kit %s (id=%s) into lines, "
                        "items have manager_note (count=%d)",
                        kit.name, kit.id,
                        sum(1 for it in kit.item_ids if (it.manager_note or "").strip()),
                    )
                # Fallback: expand items into separate SOLs
                self._create_sol_from_kit_items(order, kit, SOL)

            # Services on this kit → separate SOLs (always 1 SOL each — no
            # Plan-B equivalent for services, so manager_note flows naturally).
            for svc in kit.service_ids:
                if not svc.product_id:
                    continue
                svc_qty = (svc.qty or 0) * (kit.qty or 0)
                cost_no_vat = (svc.cost or 0.0) / 1.2
                # Sell at the CEIL6-rounded price (matches the calculator), cost
                # stays the real purchase price. On a calculation with a manual
                # final price the multiple-of-6 rounding is off: the quotation must
                # match the amount that was won, not drift onto the grid.
                sell_no_vat = compute_sell_vat(
                    svc.cost or 0.0, 0.0, round6=not self.final_price_override
                ) / 1.2
                SOL.create({
                    "order_id": order.id,
                    "product_id": svc.product_id.id,
                    "name": self._decorate_sol_name(
                        svc.product_id.display_name, svc.manager_note
                    ),
                    "product_uom_qty": svc_qty,
                    "price_unit": sell_no_vat,
                    "purchase_price": cost_no_vat,
                    "dc_manager_note": (svc.manager_note or "").strip() or False,
                })

        # ---- Standalone --------------------------------------------
        for sa in self.standalone_ids:
            if not sa.product_id:
                continue
            SOL.create(self._dc_sol_vals_standalone(order, sa))

        self.quotation_id = order.id
        self.lead_id.sudo().quotation_id = order.id
        # Approval = the final state of the calculation. Previously the button
        # only created the quotation and `state` stayed a draft, so an
        # "approved" calculation did not exist as a concept and nothing could
        # hook onto it. After this line the calculation is locked for editing
        # (see deal.calc.write / _dc_assert_editable).
        self.sudo().with_context(dc_allow_final_write=True).state = "final"

        # The quotation stays "under the hood": purchasing, production and
        # logistics are tied to it, but the manager does not need to see it,
        # so we do NOT open the order form and keep the user in the calculator.
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "type": "success",
                "title": _("Costing approved"),
                "message": _(
                    "The calculation is locked and can no longer be edited. "
                    "The opportunity is ready to be handed over."
                ),
                "next": {"type": "ir.actions.act_window_close"},
            },
        }

    def _dc_orphan_lines(self):
        """Lines without a catalog product: the ones that will NOT reach the quotation.

        Building the order skips such a line (`if not X.product_id: continue`
        below, for services, standalone lines and kit items), because Odoo
        does not accept a `sale.order.line` without a product. The line is
        still priced normally in the calculator, so the gap between the
        approved total and the quotation total is visible NOWHERE.
        """
        self.ensure_one()
        orphans = []
        for kit in self.kit_ids:
            orphans += [
                _("Kit “%(kit)s” → %(line)s", kit=kit.name, line=it.name)
                for it in kit.item_ids if not it.product_id
            ]
            orphans += [
                _("Kit “%(kit)s” → service %(line)s", kit=kit.name, line=svc.name)
                for svc in kit.service_ids if not svc.product_id
            ]
        orphans += [sa.name for sa in self.standalone_ids if not sa.product_id]
        return orphans

    def _dc_assert_no_orphan_lines(self):
        """Better not to approve than to approve and silently leave lines out of the quotation."""
        self.ensure_one()
        orphans = self._dc_orphan_lines()
        if not orphans:
            return
        raise UserError(_(
            "These lines have no catalog product, so they will NOT reach the "
            "quotation, and it would come out cheaper than the "
            "calculation:\n\n%(lines)s\n\n"
            "Pick a product on each line or remove the line.",
            lines="\n".join("• %s" % o for o in orphans),
        ))

    def _dc_sol_vals_standalone(self, order, sa):
        """Quotation line values for one standalone line of the calculation.

        Extracted from the `action_create_quotation` loop with no change in
        behaviour, so that other modules can extend the line without
        rewriting the whole approval. For example, a module with per-line
        custom configurations can attach a hidden specification to the
        quotation line and append the contents to its name. The price stays
        whatever the calculator computes.

        Lines without a product never get here: the loop above skips them
        (and `_dc_assert_no_orphan_lines` runs before the order is created).
        """
        unit_price = (sa.sell_vat_unit or 0.0) / 1.2
        unit_cost_no_vat = (sa.cost or 0.0) / 1.2
        return {
            "order_id": order.id,
            "product_id": sa.product_id.id,
            "name": self._decorate_sol_name(
                sa.product_id.display_name, sa.manager_note
            ),
            "product_uom_qty": sa.qty or 1,
            "price_unit": unit_price,
            "purchase_price": unit_cost_no_vat,
            "dc_manager_note": (sa.manager_note or "").strip() or False,
        }

    def _create_sol_from_kit_items(self, order, kit, SOL):
        for item in kit.item_ids:
            if not item.product_id:
                continue
            qty = (item.qty or 0) * (kit.qty or 0)
            unit_price = (item.sell_vat_unit or 0.0) / 1.2
            unit_cost_no_vat = (item.cost or 0.0) / 1.2
            SOL.create({
                "order_id": order.id,
                "product_id": item.product_id.id,
                "name": self._decorate_sol_name(
                    item.product_id.display_name, item.manager_note
                ),
                "product_uom_qty": qty,
                "price_unit": unit_price,
                "purchase_price": unit_cost_no_vat,
                "dc_manager_note": (item.manager_note or "").strip() or False,
            })

    @staticmethod
    def _kit_diverges_from_bom(kit, bom):
        bom_map = {
            bl.product_id.id: float(bl.product_qty or 0)
            for bl in bom.bom_line_ids
        }
        kit_map = {
            it.product_id.id: float(it.qty or 0)
            for it in kit.item_ids if it.product_id
        }
        return bom_map != kit_map

    @staticmethod
    def _kit_has_manager_notes(kit):
        """True iff at least one item in the kit has a non-whitespace note.

        Services are not checked — they always go through their own per-line
        SOL loop, so notes on services flow without requiring Plan-A fallback.
        """
        return any((it.manager_note or "").strip() for it in kit.item_ids)

    @staticmethod
    def _decorate_sol_name(product_name, note):
        """Append the manager's note to the SOL name so it's visible on the
        sale.order form/printout (where the buyer might glance before opening
        the procurement board). Used for items / services / standalones.
        """
        clean = (note or "").strip()
        if not clean:
            return product_name
        return f"{product_name}\n💬 {clean}"

    # ---- OWL navigation helpers ------------------------------------
    def action_open_owl(self):
        self.ensure_one()
        return {
            "type": "ir.actions.client",
            "tag": "deal_calc_owl.calculator",
            "name": "Deal Calculator",
            "target": "current",
            "context": {"active_id": self.id},
        }

    def get_latest_for_current_user(self):
        rec = self.search(
            [("user_id", "=", self.env.user.id), ("state", "!=", "archived")],
            limit=1,
            order="write_date desc, id desc",
        )
        return rec.id if rec else False

    def get_recent_for_current_user(self, limit=10, lead_id=None, scope="mine", offset=0):
        """Recent calcs for the splash "Continue existing" list.

        scope:
        - "mine"   → only the current user's variants (default, back-compat).
        - "others" → other users' variants. Read isn't restricted by record
          rules, so every visible variant is returned; the own-records
          write-rule keeps plain salesmen from editing other users' variants (managers can).
          Powers the OWL "Mine / Others" tabs.

        offset paginates: the OWL "Load more" button re-calls with a
        growing offset and appends. Return stays a plain list (back-compat);
        the client infers "there is more" from a full-sized batch.
        """
        uid = self.env.user.id
        scope = scope if scope in ("mine", "others", "all") else "mine"
        # "all" = every owner's variant, no user filter. It is only meaningful
        # scoped to one lead: it powers the "open from opportunity" splash so the
        # list shows ALL calcs of that deal and matches the "Calculation N"
        # stat-button count (deal_calc_count counts every owner's calc). Guard
        # against an unscoped "all" (would dump everyone's calcs).
        if scope == "all" and not lead_id:
            scope = "mine"
        domain = [("state", "!=", "archived")]
        if scope == "mine":
            domain.append(("user_id", "=", uid))
        elif scope == "others":
            domain.append(("user_id", "!=", uid))
        # scope == "all": no user filter — show every owner's variant.
        if lead_id:
            domain.append(("lead_id", "=", int(lead_id)))
        is_manager = self.env.user.has_group("sales_team.group_sale_manager")
        recs = self.search(
            domain,
            limit=max(1, int(limit)),
            offset=max(0, int(offset or 0)),
            order="write_date desc, id desc",
        )
        result = []
        for r in recs:
            # sudo for the labels: the lead/partner of another user's variant may be a
            # crm.lead the salesman can't read directly — showing the context
            # name is intended and must not raise AccessError.
            rs = r.sudo()
            result.append({
                "id": r.id,
                "name": r.name,
                "state": r.state,
                "partner_label": rs.partner_id.display_name if rs.partner_id else "",
                "lead_id": rs.lead_id.id if rs.lead_id else False,
                "lead_label": rs.lead_id.name if rs.lead_id else "",
                # Salesperson of the opportunity (shown on the group header, right).
                "lead_user_label": (
                    rs.lead_id.user_id.name if rs.lead_id and rs.lead_id.user_id else ""
                ),
                # "Main variant" marker for the list (replaces the STATUS column) —
                # duplicates the flag set on the calc itself.
                "is_active_for_lead": bool(rs.is_active_for_lead),
                "user_id": rs.user_id.id,
                "user_label": rs.user_id.name if rs.user_id else "",
                # UI hint only — the record rule is the real guard. Own variant
                # or manager → editable; another user's row otherwise opens read-only.
                "can_edit": bool(rs.user_id.id == uid or is_manager),
                "total_sell_vat": r.total_sell_vat,
                "write_date": fields.Datetime.to_string(r.write_date) if r.write_date else "",
            })
        return result


class ProductProduct(models.Model):
    _inherit = "product.product"

    # Expose template's indicative cost as a variant-level related so
    # search_read on product.product can return it in a single call without
    # a second round-trip to product.template.
    dc_cost_vat_tmpl = fields.Float(
        related="product_tmpl_id.dc_cost_vat",
        readonly=True,
        string="Indicative incl. VAT (template)",
    )


class DealCalcKit(models.Model):
    _inherit = "deal.calc.kit"

    def add_service_from_product(self, product_id, qty=1):
        """Inline-add a service line from product.product (type='service')."""
        self.ensure_one()
        product = self.env["product.product"].browse(int(product_id))
        if not product.exists():
            return False

        next_seq = 10
        if self.service_ids:
            next_seq = max(self.service_ids.mapped("sequence")) + 10

        rec = self.env["deal.calc.kit.service"].create({
            "kit_id": self.id,
            "sequence": next_seq,
            "product_id": product.id,
            "name": product.display_name,
            "cost": product.product_tmpl_id.dc_cost_vat or 0.0,
            "qty": max(1, int(qty or 1)),
        })
        return rec.id

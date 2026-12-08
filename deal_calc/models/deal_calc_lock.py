"""Lock for an approved calculation.

After "Approve calculation" the calculation is no longer a draft: the
quotation, purchasing, production and logistics are all built on it. Changing
the numbers afterwards would diverge from what is already in progress, so an
approved calculation and all its content (kits, kit items, services,
standalone lines) is closed for writing and deletion.

If different numbers are needed, create a NEW variant of the calculation
instead of editing the old one.

Bypass: `with_context(dc_allow_final_write=True)` for the system's own service
writes (linking the quotation, changing the state). Fields listed in
`_DC_ALWAYS_WRITABLE` are not covered by the lock at all: writing them is
housekeeping, not editing the calculation.
"""
from odoo import _, api, models
from odoo.exceptions import UserError

_DC_ALWAYS_WRITABLE = {
    "state",
    "quotation_id",
    "is_active_for_lead",
    "active",
    # Final (auction) price. Bidding takes place when the calculation is
    # already approved, so locking these fields would make it impossible to
    # record the price the deal was actually won at. The rest of the
    # calculation stays locked; every price change is logged both in the
    # chatter (tracking) and in deal.calc.price.log.
    "final_price_override",
    "final_price_novat",
    "final_price_vat",
    "final_price_edited_field",
    "final_price_margin_backup",
    "message_follower_ids",
    "message_ids",
    "message_main_attachment_id",
    "activity_ids",
}


class DealCalcLockMixin(models.AbstractModel):
    _name = "deal.calc.lock.mixin"
    _description = "Approved Calculation Lock"

    def _dc_related_calcs(self):
        """Calculations that the records in self belong to.

        All child models (kit, kit item, service, standalone line) have
        `calc_id`, so the base implementation is the same for them.
        `deal.calc` overrides it: there the calculation is the record itself.
        """
        if "calc_id" not in self._fields:
            return self.env["deal.calc"]
        return self.mapped("calc_id")

    def _dc_assert_editable(self, vals=None):
        if self.env.context.get("dc_allow_final_write"):
            return
        if vals is not None and not (set(vals) - _DC_ALWAYS_WRITABLE):
            return
        locked = self._dc_related_calcs().filtered(
            lambda c: c.state == "final"
        )
        if not locked:
            return
        raise UserError(_(
            "Calculation “%s” is approved and can no longer be changed.\n\n"
            "If you need different numbers, create a new variant of the "
            "calculation and approve it."
        ) % (locked[:1].display_name or ""))

    def write(self, vals):
        self._dc_assert_editable(vals)
        return super().write(vals)

    def unlink(self):
        self._dc_assert_editable()
        return super().unlink()

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        # Check AFTER create: in the vals of child lines calc_id may not be
        # set explicitly (it comes through kit_id), and the exception rolls
        # the transaction back anyway, so no line is left in an approved
        # calculation.
        records._dc_assert_editable()
        return records

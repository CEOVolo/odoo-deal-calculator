"""Override crm.lead.action_open_deal_calc to redirect to the OWL client action."""
from odoo import _, models


class CrmLead(models.Model):
    _inherit = "crm.lead"

    def action_new_calc_for_lead(self):
        """Create a fresh deal.calc bound to THIS opportunity and open it in OWL.

        The plain “New” button inside the OWL goes to the splash and creates an
        UN-bound calc — users couldn't tell how to make another variant for the
        same opportunity. This button does exactly that (lead pre-bound).
        """
        self.ensure_one()
        # Name additional variants “<tender identifier> Calculation N”,
        # consistent with the first variant (just the identifier). N starts
        # at 2 for the second variant; the first (n==1) keeps only the id.
        n = len(self.deal_calc_ids) + 1
        ident = self._deal_calc_default_name()
        name = ident if n == 1 else _("%s Calculation %s") % (ident, n)
        calc = self.env["deal.calc"].create({
            "name": name,
            "lead_id": self.id,
            "tender_amount": self._deal_calc_default_tender_amount(),
            "tender_amount_vat_included": self._deal_calc_default_tender_vat_included(),
        })
        # The first variant of a lead is automatically the main variant.
        # No-op if the lead already has other variants.
        calc.mark_first_variant_active()
        return {
            "type": "ir.actions.client",
            "tag": "deal_calc_owl.calculator",
            "name": _("Deal Calculator"),
            "target": "current",
            "context": {
                "active_id": False,
                "active_model": False,
                "default_calc_id": calc.id,
                "default_lead_id": self.id,
            },
        }

    def action_open_deal_calc(self):
        """Always redirect CRM smart-button to the OWL calculator.

        - 0 calcs on the lead → OWL splash with lead prefill (user types name)
        - exactly 1 calc → OWL directly inside that calc
        - 2+ calcs → OWL splash, "Continue existing" will be filtered by this
          lead via default_lead_id so the user picks which variant to edit.
        """
        self.ensure_one()
        name = _("Deal Calculator")

        if self.deal_calc_count == 1:
            return {
                "type": "ir.actions.client",
                "tag": "deal_calc_owl.calculator",
                "name": name,
                "target": "current",
                "context": {
                    # Override CRM's auto active_id=lead.id; explicit calc id below.
                    "active_id": False,
                    "active_model": False,
                    "default_calc_id": self.deal_calc_ids[0].id,
                    "default_lead_id": self.id,
                },
            }

        return {
            "type": "ir.actions.client",
            "tag": "deal_calc_owl.calculator",
            "name": name,
            "target": "current",
            "context": {
                # Override CRM's automatic active_id=lead.id — otherwise OWL
                # treats it as a deal.calc id and read_calc_tree blows up.
                "active_id": False,
                "active_model": False,
                "default_lead_id": self.id,
                # Prefill the new-calc name with the opportunity name.
                "default_name": self._deal_calc_default_name(),
                "default_tender_amount": self._deal_calc_default_tender_amount(),
                "default_tender_amount_vat_included":
                    self._deal_calc_default_tender_vat_included(),
            },
        }

    def _deal_calc_default_name(self):
        """Default name for a new calculation: the opportunity name."""
        self.ensure_one()
        return self.name or _("Calculation")

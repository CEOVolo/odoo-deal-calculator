/** @odoo-module **/

import { patch } from "@web/core/utils/patch";
import { FormController } from "@web/views/form/form_controller";
import { onMounted, onWillUnmount } from "@odoo/owl";

/**
 * When a `deal.calc` form opens, collapse the Discuss chat hub so the big
 * kit/standalone table isn't squeezed. Toggleable — leaving the form
 * releases the CSS override and Discuss restores normally.
 */
patch(FormController.prototype, {
    setup() {
        super.setup(...arguments);
        if (this.props.resModel !== "deal.calc") return;

        onMounted(() => {
            try {
                const store = this.env.services?.["mail.store"];
                // Try the Odoo 18/19 Discuss API — best-effort.
                if (store?.ChatHub?.get) {
                    const hub = store.ChatHub.get({ id: 1 });
                    if (hub && "open" in hub) hub.open = false;
                    if (hub && "compact" in hub) hub.compact = true;
                }
            } catch (_err) {
                /* non-fatal — CSS fallback kicks in */
            }
            document.body.classList.add("o_deal_calc_collapsed_discuss");
        });

        onWillUnmount(() => {
            document.body.classList.remove("o_deal_calc_collapsed_discuss");
        });
    },
});

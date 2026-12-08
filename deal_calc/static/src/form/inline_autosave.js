/** @odoo-module **/

import { patch } from "@web/core/utils/patch";
import { FormController } from "@web/views/form/form_controller";
import { onMounted, onWillUnmount } from "@odoo/owl";

const DEBOUNCE_MS = 700;

/**
 * Autosave the `deal.calc` form on inline edits so computed/stored fields
 * refresh in the UI.
 *
 * Why this exists: in Odoo 19 the web-client `onchange` RPC does not
 * serialize back `store=True` compute fields for O2M children rows in an
 * editable list nested in the parent form. The Python `@api.onchange`
 * handlers we added do recompute everything in RAM, but the UI never
 * receives those values without a save round-trip.
 *
 * This patch listens for `change`/`focusout` events anywhere in the
 * `deal.calc` form view, and after a short debounce it calls
 * `model.root.save()`. The save triggers `@api.depends` → totals
 * recomputed → record reloaded → UI shows fresh numbers.
 *
 * Limited to `resModel === "deal.calc"` so other forms keep their normal
 * "Save"-button workflow.
 */
patch(FormController.prototype, {
    setup() {
        super.setup(...arguments);
        if (this.props.resModel !== "deal.calc") return;

        let saveTimer = null;
        let containerEl = null;

        const isRootDirty = () => {
            const root = this.model?.root;
            if (!root) return false;
            // Different Odoo 19 patches use either `dirty` or `isDirty`.
            return Boolean(root.dirty || root.isDirty);
        };

        const doSave = async () => {
            try {
                if (!isRootDirty()) return;
                const root = this.model?.root;
                if (root?.save) {
                    await root.save();
                } else if (this.model?.save) {
                    await this.model.save();
                }
            } catch (err) {
                // Silent — manual Save button still surfaces errors.
                // eslint-disable-next-line no-console
                console.warn("[deal.calc autosave] save failed:", err);
            }
        };

        const scheduleSave = () => {
            if (saveTimer) clearTimeout(saveTimer);
            saveTimer = setTimeout(doSave, DEBOUNCE_MS);
        };

        const onFormEvent = (ev) => {
            // Only react when the event happened inside a form view.
            const inForm = ev.target?.closest?.(".o_form_view");
            if (!inForm) return;
            scheduleSave();
        };

        onMounted(() => {
            // Defer one tick so the form renderer is fully in the DOM.
            setTimeout(() => {
                containerEl = document.querySelector(".o_action_manager") || document.body;
                if (!containerEl) return;
                containerEl.addEventListener("change", onFormEvent, true);
                containerEl.addEventListener("focusout", onFormEvent, true);
            }, 50);
        });

        onWillUnmount(() => {
            if (saveTimer) clearTimeout(saveTimer);
            if (containerEl) {
                containerEl.removeEventListener("change", onFormEvent, true);
                containerEl.removeEventListener("focusout", onFormEvent, true);
            }
        });
    },
});

/** @odoo-module **/

import { patch } from "@web/core/utils/patch";
import { FormController } from "@web/views/form/form_controller";
import { onMounted, onWillUnmount } from "@odoo/owl";

/**
 * On a `deal.calc` form, make the "Name" cell of a kit row clickable:
 * a single click opens the kit's full form (items + services) — same as
 * the ✎ icon button in the row.
 *
 * Why DOM-level: the kit name is a readonly Char field, so the editable
 * list never enters edit mode on click. We catch the click before the
 * list controller and route it to the same backend method as the icon.
 */
patch(FormController.prototype, {
    setup() {
        super.setup(...arguments);
        if (this.props.resModel !== "deal.calc") return;

        let containerEl = null;
        let clickHandler = null;

        const resolveRecordId = (row) => {
            // 1. Common DOM attributes used by Odoo list views
            const candidates = [
                row.getAttribute("data-id"),
                row.getAttribute("data-res-id"),
                row.getAttribute("data-resid"),
                row.dataset?.id,
                row.dataset?.resId,
                row.dataset?.resid,
            ];
            for (const c of candidates) {
                const n = parseInt(c, 10);
                if (n) return n;
            }

            // 2. Fallback: row index → kit_ids static-list records
            const tbody = row.parentNode;
            if (!tbody) return null;
            const allRows = Array.from(tbody.querySelectorAll("tr.o_data_row"));
            const index = allRows.indexOf(row);
            if (index < 0) return null;

            const kitList = this.model?.root?.data?.kit_ids;
            const records =
                kitList?.records ||
                kitList?._records ||
                kitList?.list?.records ||
                [];
            const record = records[index];
            return record?.resId || record?.id || null;
        };

        const onClick = async (ev) => {
            const cell = ev.target?.closest?.("td.o_data_cell");
            if (!cell) return;

            const fieldName =
                cell.getAttribute("name") || cell.dataset?.name;
            if (fieldName !== "name") return;

            const x2m = cell.closest(".o_dc_kit_ids");
            if (!x2m) return;

            const row = cell.closest("tr.o_data_row");
            if (!row) {
                // eslint-disable-next-line no-console
                console.warn("[deal.calc kit click] no parent o_data_row");
                return;
            }

            const recId = resolveRecordId(row);
            // eslint-disable-next-line no-console
            console.log(
                "[deal.calc kit click] cell:",
                fieldName,
                "row data-id:",
                row.getAttribute("data-id"),
                "data-res-id:",
                row.getAttribute("data-res-id"),
                "resolved recId:",
                recId,
                "kitList:",
                this.model?.root?.data?.kit_ids
            );
            if (!recId) {
                // eslint-disable-next-line no-console
                console.warn(
                    "[deal.calc kit click] could not resolve record id from row",
                    row
                );
                return;
            }

            ev.preventDefault();
            ev.stopPropagation();

            try {
                const orm = this.env.services.orm;
                const action = this.env.services.action;
                const result = await orm.call(
                    "deal.calc.kit",
                    "action_open_form",
                    [[recId]]
                );
                if (result) await action.doAction(result);
            } catch (err) {
                // eslint-disable-next-line no-console
                console.warn("[deal.calc kit click] failed:", err);
            }
        };

        onMounted(() => {
            setTimeout(() => {
                containerEl =
                    document.querySelector(".o_action_manager") ||
                    document.body;
                if (!containerEl) return;
                clickHandler = onClick;
                // Capture phase: run BEFORE the list controller would put
                // the cell into edit mode.
                containerEl.addEventListener("click", clickHandler, true);
            }, 50);
        });

        onWillUnmount(() => {
            if (containerEl && clickHandler) {
                containerEl.removeEventListener("click", clickHandler, true);
            }
        });
    },
});

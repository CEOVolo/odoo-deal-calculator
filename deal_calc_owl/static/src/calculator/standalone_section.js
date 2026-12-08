/** @odoo-module **/

import { Component } from "@odoo/owl";
import { fmtMoney, clampQty, parseMoney } from "./utils";
import { MarginInput } from "./margin_input";
import { CommentPopover } from "./comment_popover";

/**
 * Section with standalone (non-kit) products/services.
 *
 * Renders as:
 *   - Section header row (totals for the whole section)
 *   - One row per standalone record
 *
 * Props:
 *   standalones (Array)  all standalone records from read_calc_tree
 *   startNumber (number) top-level number for the section header (i.e. state.kits.length + 1)
 *   onChange (function)  (id, vals)
 *   onDelete (function)  (id)
 *   onCreateKit (function, optional) — bundle all standalones into one kit (item 4)
 *   readOnly (boolean, optional) — hide the “Create kit” button for other users' calculations
 */
export class StandaloneSection extends Component {
    static template = "deal_calc_owl.StandaloneSection";
    static components = { MarginInput, CommentPopover };
    static props = {
        standalones: Array,
        startNumber: Number,
        onChange: Function,
        onDelete: Function,
        onCreateKit: { type: Function, optional: true },
        readOnly: { type: Boolean, optional: true },
    };

    onNoteSave(id, note) {
        return this.props.onChange(id, { manager_note: note });
    }

    fmt(n) { return fmtMoney(n); }

    // ---- Section header totals ----
    get totals() {
        let cost = 0, sellVat = 0, sellNovat = 0;
        for (const s of this.props.standalones) {
            cost += (s.cost || 0) * (s.qty || 0);
            sellVat += (s.total_sell_vat || 0);
            sellNovat += (s.sell_novat_unit || 0) * (s.qty || 0);
        }
        return { cost, sellVat, sellNovat };
    }

    rowNumber(i) {
        return `${this.props.startNumber}.${i + 1}`;
    }

    // ---- Per-row handlers ----
    onMarginChange(id, margin) {
        this.props.onChange(id, { margin_percent: margin });
    }

    onQtyBlur(ev, id, currentQty) {
        const v = clampQty(ev.target.value);
        if (v !== currentQty) {
            this.props.onChange(id, { qty: v });
        } else {
            ev.target.value = v;
        }
    }

    onCostBlur(ev, id, currentCost) {
        const v = parseMoney(ev.target.value);
        if (v !== currentCost) {
            this.props.onChange(id, { cost: v });
        } else {
            ev.target.value = this.fmt(v);
        }
    }

    onEnter(ev) {
        if (ev.key === "Enter") ev.target.blur();
    }

    onFocusNum(ev) {
        ev.target.select();
    }
}

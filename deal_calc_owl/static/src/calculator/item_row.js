/** @odoo-module **/

import { Component } from "@odoo/owl";
import { fmtMoney, clampQty, parseMoney } from "./utils";
import { MarginInput } from "./margin_input";
import { CommentPopover } from "./comment_popover";

/**
 * Row inside a kit — a single goods line.
 *
 * Props:
 *   item           (Object)   full item record from read_calc_tree
 *   kitQty         (number)   parent kit.qty (for ×qty display)
 *   rowNumber      (string)   "1.2" style hierarchical number
 *   onMarginChange (function) (itemId, margin) → write own_margin_percent + has_own_margin=true
 *   onReset        (function) (itemId) → action_reset_margin
 *   onQtyChange    (function) (itemId, qty)
 *   onCostChange   (function) (itemId, cost)
 */
export class ItemRow extends Component {
    static template = "deal_calc_owl.ItemRow";
    static components = { MarginInput, CommentPopover };
    static props = {
        item: Object,
        kitQty: Number,
        rowNumber: String,
        onMarginChange: Function,
        onReset: Function,
        onQtyChange: Function,
        onCostChange: Function,
        onNoteSave: Function,
    };

    fmt(n) { return fmtMoney(n); }

    get totalQty() {
        return (this.props.item.qty || 0) * (this.props.kitQty || 0);
    }

    onQtyBlur(ev) {
        const v = clampQty(ev.target.value);
        if (v !== this.props.item.qty) {
            this.props.onQtyChange(this.props.item.id, v);
        } else {
            ev.target.value = v;
        }
    }

    onCostBlur(ev) {
        const v = parseMoney(ev.target.value);
        if (v !== (this.props.item.cost || 0)) {
            this.props.onCostChange(this.props.item.id, v);
        } else {
            ev.target.value = fmtMoney(v);
        }
    }

    onEnter(ev) {
        if (ev.key === "Enter") ev.target.blur();
    }

    onFocusNum(ev) {
        ev.target.select();
    }
}

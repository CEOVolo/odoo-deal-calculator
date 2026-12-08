/** @odoo-module **/

import { Component } from "@odoo/owl";
import { fmtMoney, clampQty } from "./utils";
import { CommentPopover } from "./comment_popover";

/**
 * Service row in a kit. Margin is always 0 % (fixed) — no MarginInput here.
 *
 * Props:
 *   service     (Object)   full service record
 *   kitQty      (number)
 *   rowNumber   (string)
 *   onQtyChange (function) (serviceId, qty)
 *   onDelete    (function) (serviceId)
 */
export class ServiceRow extends Component {
    static template = "deal_calc_owl.ServiceRow";
    static components = { CommentPopover };
    static props = {
        service: Object,
        kitQty: Number,
        rowNumber: String,
        onQtyChange: Function,
        onDelete: Function,
        onNoteSave: Function,
    };

    fmt(n) { return fmtMoney(n); }

    get totalQty() {
        return (this.props.service.qty || 0) * (this.props.kitQty || 0);
    }

    onQtyBlur(ev) {
        const v = clampQty(ev.target.value);
        if (v !== this.props.service.qty) {
            this.props.onQtyChange(this.props.service.id, v);
        } else {
            ev.target.value = v;
        }
    }

    onEnter(ev) {
        if (ev.key === "Enter") ev.target.blur();
    }

    onFocusNum(ev) {
        ev.target.select();
    }
}

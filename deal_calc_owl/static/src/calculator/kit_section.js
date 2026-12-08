/** @odoo-module **/

import { Component, useState } from "@odoo/owl";
import { fmtMoney, clampQty, parseMoney } from "./utils";
import { MarginInput } from "./margin_input";
import { ItemRow } from "./item_row";
import { ServiceRow } from "./service_row";
import { AddRow } from "./add_row";

/**
 * One kit: header section row + item rows + service rows + add-service row
 *          + target-price row ("Kit price with margin, without VAT, per unit").
 *
 * Props:
 *   kit              (Object)   full kit record (with items[], services[])
 *   kitNumber        (number)   top-level number in the table
 *   services         (Array)    catalog of services for the add-row
 *   onKitChange      (func)     (kitId, vals)
 *   onDeleteKit      (func)     (kitId)
 *   onItemMarginChange (func)   (itemId, margin)
 *   onItemReset      (func)     (itemId)
 *   onItemQtyChange  (func)     (itemId, qty)
 *   onItemCostChange (func)     (itemId, cost)
 *   onServiceQtyChange (func)   (serviceId, qty)
 *   onServiceDelete  (func)     (serviceId)
 *   onAddService     (func)     (kitId, productId)
 *   onApplyTarget    (func)     (kitId) → server autofit
 *   onClearTarget    (func)     (kitId)
 */
export class KitSection extends Component {
    static template = "deal_calc_owl.KitSection";
    static components = { MarginInput, ItemRow, ServiceRow, AddRow };
    static props = {
        kit: Object,
        kitNumber: Number,
        services: Array,
        onKitChange: Function,
        onDeleteKit: Function,
        onItemMarginChange: Function,
        onItemReset: Function,
        onItemQtyChange: Function,
        onItemCostChange: Function,
        onServiceQtyChange: Function,
        onServiceDelete: Function,
        onAddService: Function,
        onApplyTarget: Function,
        onClearTarget: Function,
        onItemNoteSave: Function,
        onServiceNoteSave: Function,
    };

    setup() {
        // Brief "copied" flash on the copy button (cleared after 1.2s).
        this.state = useState({ copiedKitId: null });
    }

    fmt(n) { return fmtMoney(n); }

    // ---- Copy kit price-per-unit to clipboard ----
    async onCopyTargetClick() {
        const kit = this.props.kit;
        // Use the actual fact value, not the user-typed target — that's what
        // the user sees and wants to paste elsewhere.
        const value = kit.unit_price_novat || 0;
        const text = String(Math.round(value));
        try {
            await navigator.clipboard.writeText(text);
        } catch (e) {
            // Fallback for non-secure contexts (HTTP without localhost).
            const ta = document.createElement("textarea");
            ta.value = text;
            ta.style.position = "fixed";
            ta.style.opacity = "0";
            document.body.appendChild(ta);
            ta.select();
            try { document.execCommand("copy"); } catch (_) { /* ignore */ }
            document.body.removeChild(ta);
        }
        this.state.copiedKitId = kit.id;
        setTimeout(() => {
            if (this.state.copiedKitId === kit.id) {
                this.state.copiedKitId = null;
            }
        }, 1200);
    }

    // ---- Kit name (editable inline — F5: rename “New kit”) ----
    onKitNameBlur(ev) {
        const v = (ev.target.value || "").trim();
        if (v && v !== this.props.kit.name) {
            this.props.onKitChange(this.props.kit.id, { name: v });
        } else {
            ev.target.value = this.props.kit.name;
        }
    }

    // ---- Margin on kit level ----
    onKitMarginChange(margin) {
        this.props.onKitChange(this.props.kit.id, { margin_default: margin });
    }

    // ---- Kit qty ----
    onKitQtyBlur(ev) {
        const v = clampQty(ev.target.value);
        if (v !== this.props.kit.qty) {
            this.props.onKitChange(this.props.kit.id, { qty: v });
        } else {
            ev.target.value = v;
        }
    }

    // ---- Target price ----
    // Displayed value: target if user set one, else fact (unit_price_novat).
    // Showing fact as a real value (not placeholder) means the user can
    // select-and-copy it.
    get targetDisplayValue() {
        const k = this.props.kit;
        const v = k.target_price_novat || k.unit_price_novat || 0;
        return v ? fmtMoney(v) : "";
    }

    onTargetFocus(ev) {
        // Stash the original so we can detect "user actually changed it".
        ev.target.dataset.original = ev.target.value;
        ev.target.select();
    }

    onTargetBlur(ev) {
        const v = parseMoney(ev.target.value);
        const fact = Math.round(this.props.kit.unit_price_novat || 0);
        const current = this.props.kit.target_price_novat || 0;
        // No change → just re-format display.
        if (Math.abs(v - parseMoney(ev.target.dataset.original || "")) < 0.5) {
            ev.target.value = v ? fmtMoney(v) : "";
            return;
        }
        // User typed the fact value back → clear target instead of saving fact-as-target.
        if (Math.abs(v - fact) < 0.5) {
            if (current) {
                this.props.onClearTarget(this.props.kit.id);
            } else {
                ev.target.value = fmtMoney(fact);
            }
            return;
        }
        if (v !== current) {
            this.props.onKitChange(this.props.kit.id, { target_price_novat: v });
        }
    }

    onTargetKey(ev) {
        if (ev.key === "Enter") ev.target.blur();
    }

    onFocusNum(ev) {
        ev.target.select();
    }

    itemRowNumber(index) {
        return `${this.props.kitNumber}.${index + 1}`;
    }

    serviceRowNumber(index) {
        const base = (this.props.kit.items || []).length;
        return `${this.props.kitNumber}.${base + index + 1}`;
    }

    // ---- Sub-callbacks that pre-curry kit/service ids ----
    onAddServiceToKit(productId) {
        this.props.onAddService(this.props.kit.id, productId);
    }

    onApplyTargetClick() {
        this.props.onApplyTarget(this.props.kit.id);
    }

    onClearTargetClick() {
        this.props.onClearTarget(this.props.kit.id);
    }

    get targetDeltaClass() {
        const d = this.props.kit.target_delta_novat || 0;
        if (!this.props.kit.target_price_novat) return "";
        return d >= 0 ? "kit-delta-ok" : "kit-delta-warn";
    }

    get targetDeltaText() {
        const k = this.props.kit;
        if (!k.target_price_novat) return "";
        const d = k.target_delta_novat || 0;
        const fact = this.fmt(k.unit_price_novat || 0);
        if (d >= 0) {
            return `actual: ${fact} (−${this.fmt(d)})`;
        }
        return `actual: ${fact} (+${this.fmt(Math.abs(d))})`;
    }

    get impliedMarginText() {
        const m = this.props.kit.implied_margin_percent || 0;
        return `${m.toFixed(2)}%`;
    }
}

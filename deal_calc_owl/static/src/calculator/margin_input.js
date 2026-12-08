/** @odoo-module **/

import { Component } from "@odoo/owl";
import { parseMargin, clampMargin } from "./utils";

/**
 * Margin input with −/+ step buttons and optional reset button ↺.
 *
 * Props:
 *   value (number)         — current margin %
 *   isInherited (boolean)  — true → render in "grey" state (inputs look disabled)
 *   resettable (boolean)   — show ↺ button (typically when margin is individual)
 *   onChange (function)    — called with new margin value
 *   onReset (function)     — called when ↺ clicked (only if resettable)
 *
 * Usage:
 *   <MarginInput value="kit.margin_default" onChange.bind="onKitMarginChange"/>
 *   <MarginInput value="item.margin_effective" isInherited="item.is_inherited"
 *                resettable="!item.is_inherited" onChange.bind="..." onReset.bind="..."/>
 */
export class MarginInput extends Component {
    static template = "deal_calc_owl.MarginInput";
    static props = {
        value: { type: Number, optional: true },
        isInherited: { type: Boolean, optional: true },
        resettable: { type: Boolean, optional: true },
        onChange: Function,
        onReset: { type: Function, optional: true },
    };

    get displayValue() {
        const v = Number(this.props.value || 0);
        // A round margin shows two decimals. A non-round one is shown in FULL, up to 8
        // decimals, without trailing zeros. It used to be cut to 4, and onInputBlur wrote
        // the displayed value back: just clicking into the field and leaving trimmed the
        // margin and the price jumped by 6 currency units (see clampMargin in utils.js).
        const r2 = Math.round(v * 100) / 100;
        if (Math.abs(v - r2) < 1e-9) {
            return v.toFixed(2);
        }
        return v.toFixed(8).replace(/0+$/, "").replace(/\.$/, "");
    }

    get inputClass() {
        return this.props.isInherited
            ? "input-edit input-m input-inherited"
            : "input-edit input-m";
    }

    onStep(delta) {
        const current = Number(this.props.value || 0);
        // Keep the whole fractional part (8 decimals), not 4.
        const next = clampMargin(current + delta);
        if (next !== current) {
            this.props.onChange(next);
        }
    }

    onInputBlur(ev) {
        // Compare with WHAT IS DISPLAYED. If the text was not touched, write
        // nothing. Otherwise leaving the field without an edit would write the
        // displayed (rounded) value back and shift the price.
        if (ev.target.value.trim() === this.displayValue) {
            return;
        }
        const next = clampMargin(parseMargin(ev.target.value));
        if (next !== Number(this.props.value || 0)) {
            this.props.onChange(next);
        } else {
            // Re-render original number formatting
            ev.target.value = this.displayValue;
        }
    }

    onInputKey(ev) {
        if (ev.key === "Enter") {
            ev.target.blur();
        }
    }

    onInputFocus(ev) {
        ev.target.select();
    }
}

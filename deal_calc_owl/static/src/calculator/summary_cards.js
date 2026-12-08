/** @odoo-module **/

import { Component, useEffect, useRef, useState } from "@odoo/owl";
import { fmtMoney, parseMoney } from "./utils";

/**
 * KPI cards at the top of the calculator, mirroring the HTML prototype.
 *
 * Cost with VAT → Sell no-VAT → Sell with VAT → VAT → Profit → Avg margin →
 * Margin w/o services → Announced w/o VAT → Announced with VAT → Delta.
 *
 * The two total cards (“Total with margin”) are edited with the pencil: after
 * an auction the manager enters the price the deal was actually won at. Exactly
 * one of them is edited at a time and the other is derived from it, since editing
 * both would give two independent numbers that do not agree on VAT.
 *
 * Row 3 (global target) was hidden on 2026-04-24 per tester feedback — the
 * backend fields stay in the DB so we can bring it back later.
 */
export class SummaryCards extends Component {
    static template = "deal_calc_owl.SummaryCards";
    static props = {
        calc: Object,
        onTenderChange: Function,
        onCreateQuotation: Function,
        onTenderVatToggle: { type: Function, optional: true },
        onFinalPriceSet: { type: Function, optional: true },
        onFinalPriceClear: { type: Function, optional: true },
    };

    setup() {
        this.state = useState({
            // Which card is being edited: null | "novat" | "vat".
            editing: null,
            draft: "",
            saving: false,
            // Which copy button just fired (short highlight).
            copied: null,
        });
        this.priceInput = useRef("priceInput");
        // Focus the field right after the pencil click, otherwise the manager has to
        // click twice: first the pencil, then the field itself.
        useEffect(
            (el) => {
                if (el) {
                    el.focus();
                    el.select();
                }
            },
            () => [this.priceInput.el]
        );
    }

    fmt(n) {
        return fmtMoney(n);
    }

    // ---- Totals ---------------------------------------------------
    // The server already decided what to show: the actual price or the computed
    // one (final_sell_*). Fall back to total_sell_* so the cards do not go empty
    // when the client is opened with an older set of fields.
    get sellNovat() {
        const c = this.props.calc;
        return c.final_sell_novat ?? c.total_sell_novat ?? 0;
    }

    get sellVat() {
        const c = this.props.calc;
        return c.final_sell_vat ?? c.total_sell_vat ?? 0;
    }

    get vatAmount() {
        const c = this.props.calc;
        if (c.total_vat_amount !== undefined && c.total_vat_amount !== null) {
            return c.total_vat_amount;
        }
        return (this.sellVat || 0) - (this.sellNovat || 0);
    }

    // ---- Actual price (auction) -----------------------------------
    get isForced() {
        return !!this.props.calc.final_price_override;
    }

    get forcedClass() {
        return this.isForced ? "is-forced" : "";
    }

    get canEditPrice() {
        // Separate right: it applies to an approved calculation too, because the
        // auction happens after approval (the server checks the same thing).
        return !!this.props.calc.can_set_final_price && !!this.props.onFinalPriceSet;
    }

    get editing() {
        return this.state.editing;
    }

    get isEditing() {
        return !!this.state.editing;
    }

    /**
     * The lines no longer add up to the entered price.
     *
     * The threshold is one currency unit, not one cent: margin fitting runs into
     * the rounding of sums to cents on each kit, so a small remainder is normal.
     * The real cause of the warning is a line edited after fitting, and that
     * shifts the sum by much more.
     */
    get residualWarning() {
        if (!this.isForced) {
            return false;
        }
        return Math.abs(this.props.calc.final_price_residual_novat || 0) >= 1;
    }

    startEdit(kind) {
        if (!this.canEditPrice || this.state.editing) {
            return;
        }
        const current = kind === "vat" ? this.sellVat : this.sellNovat;
        this.state.editing = kind;
        this.state.draft = String(Math.round((current || 0) * 100) / 100);
    }

    cancelEdit() {
        this.state.editing = null;
        this.state.draft = "";
    }

    onEditKey(ev) {
        if (ev.key === "Enter") {
            ev.preventDefault();
            this.savePrice();
        } else if (ev.key === "Escape") {
            ev.preventDefault();
            this.cancelEdit();
        }
    }

    /**
     * Explicit save: the field is NOT committed on blur.
     *
     * By design: after saving, the server fits the margins of all lines to this
     * price, and a stray click outside the field must not trigger that.
     */
    async savePrice() {
        const kind = this.state.editing;
        if (!kind || this.state.saving) {
            return;
        }
        const raw = this.priceInput.el ? this.priceInput.el.value : this.state.draft;
        const value = parseMoney(raw);
        this.state.saving = true;
        try {
            await this.props.onFinalPriceSet(kind, value);
            this.state.editing = null;
            this.state.draft = "";
        } finally {
            this.state.saving = false;
        }
    }

    async onClearForced() {
        if (!this.canEditPrice || !this.props.onFinalPriceClear) {
            return;
        }
        await this.props.onFinalPriceClear();
    }

    // ---- Copying ---------------------------------------------------
    /**
     * Copy a KPI amount to the clipboard (#10 + actual price / VAT).
     * execCommand fallback: dev runs over http, where the clipboard API is unavailable.
     */
    async onCopy(which) {
        let value = 0;
        if (which === "vat") {
            value = this.sellVat;
        } else if (which === "pdv") {
            value = this.vatAmount;
        } else {
            value = this.sellNovat;
        }
        const text = String(Math.round(value || 0));
        try {
            await navigator.clipboard.writeText(text);
        } catch (e) {
            const ta = document.createElement("textarea");
            ta.value = text;
            ta.style.position = "fixed";
            ta.style.opacity = "0";
            document.body.appendChild(ta);
            ta.select();
            try { document.execCommand("copy"); } catch (_) { /* ignore */ }
            document.body.removeChild(ta);
        }
        this.state.copied = which;
        setTimeout(() => {
            if (this.state.copied === which) {
                this.state.copied = null;
            }
        }, 1200);
    }

    // ---- Announced budget -------------------------------------------
    /**
     * The announced amount is two separate fields: the user enters the one shown
     * by the tender platform and the other is derived from it. The “with VAT” flag
     * is no longer a switch but a consequence of which field was filled in, so
     * the delta always compares like with like.
     */
    onTenderBlur(ev, kind) {
        const v = parseMoney(ev.target.value);
        const current = kind === "vat"
            ? (this.props.calc.tender_amount_vat || 0)
            : (this.props.calc.tender_amount_novat || 0);
        // Compare to the cent: the derived amount comes from the server already
        // rounded, and a raw !== would see a phantom change on every blur.
        if (Math.abs(v - current) > 0.005) {
            this.props.onTenderChange(v, kind === "vat");
        } else {
            // Re-render to normalise formatting.
            ev.target.value = fmtMoney(current);
        }
    }

    onTenderKey(ev) {
        if (ev.key === "Enter") {
            ev.target.blur();
        }
    }

    onFocusNumber(ev) {
        // Strip spaces so the raw number is easier to edit.
        ev.target.value = String(ev.target.value || "").replace(/\u00A0/g, "").replace(/\s/g, "").replace(",", ".");
        ev.target.select();
    }

    get deltaClass() {
        const d = this.props.calc.delta_to_tender || 0;
        return d >= 0 ? "card-success" : "card-danger";
    }

    // For the new compact .kpi-card.delta layout: colour goes on the value,
    // not the card. ".pos" / ".neg" green/red text on the same beige card.
    get deltaValueClass() {
        const d = this.props.calc.delta_to_tender || 0;
        return d >= 0 ? "pos" : "neg";
    }

    get avgMarginFmt() {
        const m = this.props.calc.avg_margin_percent || 0;
        return `${m.toFixed(2)}%`;
    }

    get avgMarginNoSvcFmt() {
        const m = this.props.calc.avg_margin_no_services_percent || 0;
        return `${m.toFixed(2)}%`;
    }

    get hasLead() {
        return !!(this.props.calc?.lead_id);
    }

    get hasQuotation() {
        return !!(this.props.calc?.quotation_id);
    }

    get quotationLabel() {
        const q = this.props.calc?.quotation_id;
        if (!q) return "";
        return Array.isArray(q) ? q[1] : String(q);
    }
}

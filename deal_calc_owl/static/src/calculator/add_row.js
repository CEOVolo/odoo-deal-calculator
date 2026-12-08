/** @odoo-module **/

import { Component, useState, useRef, onWillUnmount } from "@odoo/owl";
import { fmtMoney } from "./utils";

/**
 * Typeahead row for adding a kit / product / service from a (potentially
 * large) catalog. Replaces the original `<select>` because a 250-item drop-
 * down without text-filter is unusable.
 *
 * The catalog is already in props.options (loaded once in calculator.js),
 * so filtering happens entirely client-side — no RPC per keystroke.
 *
 * Props:
 *   label   (string)   placeholder like "Add kit..."
 *   options ([{id, name, cost?, category?, dc_kit_type?, default_code?}])
 *   onAdd   (function) (id) → caller creates the record
 *   colSpan (number, optional)
 *   mode    (string)   'kit' | 'product' | 'service' — drives grouping
 */
export class AddRow extends Component {
    static template = "deal_calc_owl.AddRow";
    static props = {
        label: String,
        options: Array,
        onAdd: Function,
        colSpan: { type: Number, optional: true },
        mode: { type: String, optional: true },
    };

    setup() {
        this.state = useState({
            open: false,
            query: "",
            // Keyboard-highlighted option (by id, stable across re-grouping).
            activeId: null,
            // Fixed-positioning coordinates for the dropdown — recomputed
            // every time we open. Fixed-position is required because the
            // table-wrap parent has overflow:auto and would clip an
            // absolute-positioned child extending beyond its bounds.
            dropTop: 0,
            dropLeft: 0,
            dropWidth: 320,
            // F6: flip the dropdown upward when there isn't enough room below
            // (otherwise it opens off the bottom of the screen and is invisible).
            dropUp: false,
            dropBottom: 0,
            dropMaxH: 320,
        });
        this.rootRef = useRef("root");
        this.inputRef = useRef("input");

        this._reposition = () => {
            if (!this.state.open) return;
            const inp = this.inputRef.el;
            if (!inp) return;
            const r = inp.getBoundingClientRect();
            const MAXH = 320;
            const gap = 8;
            const spaceBelow = window.innerHeight - r.bottom;
            const spaceAbove = r.top;
            // Flip up when below is cramped and above has more room.
            const flipUp = spaceBelow < Math.min(MAXH, 220) && spaceAbove > spaceBelow;
            this.state.dropUp = flipUp;
            this.state.dropLeft = r.left;
            this.state.dropWidth = r.width;
            if (flipUp) {
                this.state.dropBottom = window.innerHeight - r.top + 2;
                this.state.dropTop = 0;
                this.state.dropMaxH = Math.max(120, Math.min(MAXH, spaceAbove - gap));
            } else {
                this.state.dropTop = r.bottom + 2;
                this.state.dropBottom = 0;
                this.state.dropMaxH = Math.max(120, Math.min(MAXH, spaceBelow - gap));
            }
        };

        // Close on outside click (capture phase, same pattern as LeadPicker).
        this._onDocClick = (ev) => {
            const root = this.rootRef.el;
            if (!this.state.open) return;
            // The dropdown is now position:fixed in document.body coords —
            // its DOM is still inside rootRef, so a contains() check works.
            if (root && !root.contains(ev.target)) {
                this.state.open = false;
            }
        };
        document.addEventListener("mousedown", this._onDocClick, true);
        // Reposition on scroll / resize so the dropdown follows the input.
        window.addEventListener("scroll", this._reposition, true);
        window.addEventListener("resize", this._reposition);
        onWillUnmount(() => {
            document.removeEventListener("mousedown", this._onDocClick, true);
            window.removeEventListener("scroll", this._reposition, true);
            window.removeEventListener("resize", this._reposition);
        });
    }

    get dropdownStyle() {
        const base =
            `left: ${this.state.dropLeft}px;` +
            `width: ${this.state.dropWidth}px;` +
            `max-height: ${this.state.dropMaxH}px;`;
        // Anchor to the input's top (open up) or bottom (open down).
        return this.state.dropUp
            ? base + `bottom: ${this.state.dropBottom}px;`
            : base + `top: ${this.state.dropTop}px;`;
    }

    _open() {
        this.state.open = true;
        this._ensureActive();
        // Defer one tick so input has its laid-out rect.
        requestAnimationFrame(() => this._reposition());
    }

    /** Visible options flattened in display order (for keyboard nav). */
    get flatItems() {
        const flat = [];
        for (const g of this.filteredGroups) {
            for (const it of g.items) flat.push(it);
        }
        return flat;
    }

    /** Keep activeId pointing at a still-visible option (default: first). */
    _ensureActive() {
        const flat = this.flatItems;
        if (!flat.length) {
            this.state.activeId = null;
            return;
        }
        if (!flat.some((o) => o.id === this.state.activeId)) {
            this.state.activeId = flat[0].id;
        }
    }

    _moveActive(delta) {
        const flat = this.flatItems;
        if (!flat.length) return;
        let idx = flat.findIndex((o) => o.id === this.state.activeId);
        if (idx < 0) idx = 0;
        idx = Math.min(flat.length - 1, Math.max(0, idx + delta));
        this.state.activeId = flat[idx].id;
        requestAnimationFrame(() => {
            const root = this.rootRef.el;
            const el = root && root.querySelector(".add-row-option.is-active");
            if (el) el.scrollIntoView({ block: "nearest" });
        });
    }

    onOptionHover(id) {
        this.state.activeId = id;
    }

    /** Group + filter options based on current query. */
    get filteredGroups() {
        const q = (this.state.query || "").trim().toLowerCase();
        const opts = this.props.options || [];

        // Filter helper — matches name, default_code, or category.
        const match = (o) => {
            if (!q) return true;
            const hay = [
                o.name,
                o.default_code,
                o.category,
            ].filter(Boolean).join(" ").toLowerCase();
            return hay.includes(q);
        };

        if (this.props.mode === "kit") {
            const groups = { standard: [], premium: [], other: [] };
            for (const o of opts) {
                if (!match(o)) continue;
                const key = o.dc_kit_type || "other";
                (groups[key] || groups.other).push(o);
            }
            return [
                { label: "Standard", items: groups.standard },
                { label: "Premium", items: groups.premium },
                { label: "Other", items: groups.other },
            ].filter(g => g.items.length);
        }

        const byCat = {};
        for (const o of opts) {
            if (!match(o)) continue;
            const c = o.category || "—";
            if (!byCat[c]) byCat[c] = [];
            byCat[c].push(o);
        }
        return Object.entries(byCat).map(([label, items]) => ({ label, items }));
    }

    /** Total visible after filter — used to show "nothing found" hint. */
    get filteredCount() {
        let n = 0;
        for (const g of this.filteredGroups) n += g.items.length;
        return n;
    }

    optionLabel(o) {
        if (this.props.mode === "kit") {
            if (o.default_code) return `${o.default_code} · ${o.name}`;
            return o.name;
        }
        if (o.cost !== undefined) {
            return `${o.name} — ${fmtMoney(o.cost)}`;
        }
        return o.name;
    }

    onInputFocus() {
        this._open();
    }

    onInputClick() {
        // Re-open on click even if input already has focus (after a pick).
        this._open();
    }

    onInputChange(ev) {
        this.state.query = ev.target.value;
        this._open();
    }

    onInputKey(ev) {
        if (ev.key === "Escape") {
            ev.preventDefault();
            this.state.open = false;
            ev.target.blur();
            return;
        }
        if (ev.key === "ArrowDown") {
            ev.preventDefault();
            if (!this.state.open) {
                this._open();
            } else {
                this._moveActive(1);
            }
            return;
        }
        if (ev.key === "ArrowUp") {
            ev.preventDefault();
            this._moveActive(-1);
            return;
        }
        if (ev.key === "Enter") {
            ev.preventDefault();
            // Pick the keyboard-highlighted option (falls back to first).
            if (this.state.activeId) {
                this.onPick(this.state.activeId);
                return;
            }
            for (const g of this.filteredGroups) {
                if (g.items.length) {
                    this.onPick(g.items[0].id);
                    return;
                }
            }
        }
    }

    onPick(id) {
        if (!id) return;
        this.props.onAdd(id);
        // Reset for the next add — closing the dropdown so the user sees
        // the row was added (otherwise the still-open list hides the new row).
        this.state.query = "";
        this.state.activeId = null;
        this.state.open = false;
        if (this.inputRef.el) this.inputRef.el.blur();
    }
}

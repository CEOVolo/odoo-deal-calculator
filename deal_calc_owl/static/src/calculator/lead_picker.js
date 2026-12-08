/** @odoo-module **/

import { Component, useState, useRef, onWillUnmount } from "@odoo/owl";
import { useService } from "@web/core/utils/hooks";

/**
 * Live-search picker for crm.lead.
 *
 * Props:
 *   current (String) — display label of the currently-linked lead, or ""
 *   onPick  (Function) — (leadId, leadName) → caller writes lead_id
 *   onClear (Function) — caller unlinks the lead
 */
export class LeadPicker extends Component {
    static template = "deal_calc_owl.LeadPicker";
    static props = {
        current: { type: String, optional: true },
        onPick: Function,
        onClear: { type: Function, optional: true },
    };

    setup() {
        this.orm = useService("orm");
        this.state = useState({
            query: "",
            results: [],
            searching: false,
            open: false,
        });
        this.rootRef = useRef("root");
        this.inputRef = useRef("input");
        this._debounceTimer = null;

        this._onDocClick = (ev) => {
            const root = this.rootRef.el;
            if (!root || !root.contains(ev.target)) {
                this.state.open = false;
            }
        };
        document.addEventListener("mousedown", this._onDocClick, true);
        onWillUnmount(() => {
            document.removeEventListener("mousedown", this._onDocClick, true);
            if (this._debounceTimer) clearTimeout(this._debounceTimer);
        });
    }

    get isPicked() {
        return !!this.props.current;
    }

    onFocus() {
        this.state.open = true;
        // Always refresh on focus so the user sees an up-to-date list
        // without having to type anything.
        this._search(this.state.query || "");
    }

    onInput(ev) {
        this.state.query = ev.target.value;
        this.state.open = true;
        if (this._debounceTimer) clearTimeout(this._debounceTimer);
        this._debounceTimer = setTimeout(() => this._search(this.state.query), 200);
    }

    async _search(q) {
        this.state.searching = true;
        try {
            const results = await this.orm.call(
                "crm.lead", "name_search", [],
                { name: q || "", domain: [["type", "=", "opportunity"]], limit: 15 }
            );
            this.state.results = results || [];
        } catch (err) {
            this.state.results = [];
        } finally {
            this.state.searching = false;
        }
    }

    async onPick(id, name) {
        this.state.query = "";
        this.state.open = false;
        this.state.results = [];
        await this.props.onPick(id, name);
    }

    async onClear() {
        if (this.props.onClear) await this.props.onClear();
    }

    onChangeClick() {
        // Show the picker input even if a lead is already linked.
        this.state.open = true;
        setTimeout(() => {
            if (this.inputRef.el) this.inputRef.el.focus();
        }, 0);
    }
}

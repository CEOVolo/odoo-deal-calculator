/** @odoo-module **/

import { Component, useState, useRef, onWillUnmount } from "@odoo/owl";
import { useService } from "@web/core/utils/hooks";

/**
 * Live-search picker for res.partner, with inline "+ Create" quick-create
 * when the typed query doesn't match any existing partner.
 *
 * Props:
 *   current (String)   — display label of the currently-linked partner, or ""
 *   onPick  (Function) — (partnerId, partnerName) → caller writes partner_id
 *   onClear (Function) — caller unlinks the partner
 */
export class PartnerPicker extends Component {
    static template = "deal_calc_owl.PartnerPicker";
    static props = {
        current: { type: String, optional: true },
        onPick: Function,
        onClear: { type: Function, optional: true },
    };

    setup() {
        this.orm = useService("orm");
        this.notification = useService("notification");
        this.state = useState({
            query: "",
            results: [],
            searching: false,
            creating: false,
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

    /** Show "+ Create" when the query is non-empty and no exact match. */
    get canCreate() {
        const q = (this.state.query || "").trim();
        if (!q) return false;
        const lower = q.toLowerCase();
        return !this.state.results.some(([, n]) => (n || "").toLowerCase() === lower);
    }

    onFocus() {
        this.state.open = true;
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
                "res.partner", "name_search", [],
                { name: q || "", domain: [], limit: 15 }
            );
            this.state.results = results || [];
        } catch (_err) {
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

    async onCreate() {
        const name = (this.state.query || "").trim();
        if (!name) return;
        this.state.creating = true;
        try {
            // name_create returns [id, display_name]
            const [id, created_name] = await this.orm.call(
                "res.partner", "name_create", [name]
            );
            this.state.query = "";
            this.state.open = false;
            this.state.results = [];
            await this.props.onPick(id, created_name);
            this.notification.add(`Customer “${created_name}” created`, { type: "success" });
        } catch (err) {
            this.notification.add(
                err.message || String(err),
                { type: "danger", sticky: true }
            );
        } finally {
            this.state.creating = false;
        }
    }

    async onClear() {
        if (this.props.onClear) await this.props.onClear();
    }

    onChangeClick() {
        this.state.open = true;
        setTimeout(() => this.inputRef.el?.focus(), 0);
    }
}

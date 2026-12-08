/** @odoo-module **/

import { Component, useState, useRef, onWillStart, onMounted, onPatched, onWillUnmount, useEffect } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { _t } from "@web/core/l10n/translation";

import { SummaryCards } from "./summary_cards";
import { KitSection } from "./kit_section";
import { StandaloneSection } from "./standalone_section";
import { AddRow } from "./add_row";
import { LeadPicker } from "./lead_picker";
import { PartnerPicker } from "./partner_picker";

// Page size for the splash “Continue existing” list. “Load more”
// fetches another page of this size.
const RECENT_PAGE_SIZE = 15;

/**
 * Deal Calculator OWL client action.
 *
 * Thin-client: every user interaction → orm.write / orm.call → refreshCalc()
 * to re-read computed fields.
 */
export class DealCalcCalculator extends Component {
    static template = "deal_calc_owl.Calculator";
    static components = { SummaryCards, KitSection, StandaloneSection, AddRow, LeadPicker, PartnerPicker };
    static props = ["*"];

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.notification = useService("notification");
        this.rootRef = useRef("root");
        this.tableWrapRef = useRef("tableWrap");
        this.infoWrapRef = useRef("infoWrap");

        // The page itself doesn't scroll (Odoo's .o_action height rules win
        // over ours no matter what we try), so instead we give the TABLE its
        // own scroll. JS measures where the table wrapper sits in the viewport
        // and pins its max-height so the bottom edge meets the viewport bottom.
        // sticky thead inside the wrapper keeps the header visible while
        // scrolling rows.
        // Heights for two scroll containers:
        //   - root (.o_deal_calc_owl): page-level scroll. Needed on splash
        //     view; on calc view it's normally tall enough that nothing
        //     overflows here (the table-wrap below has its own bounded height).
        //   - tableWrap (.o_dc_table_wrap): inner scroll for the table on calc
        //     view, with sticky thead inside.
        // Odoo's .o_action ignores our height rules so we set max-height
        // directly on .o_deal_calc_owl (which it doesn't touch).
        let lastRootTop = -1;
        let lastWrapTop = -1;
        const updateHeights = () => {
            const root = this.rootRef.el;
            if (root) {
                const top = root.getBoundingClientRect().top;
                if (top >= 0 && Math.abs(top - lastRootTop) >= 2) {
                    lastRootTop = top;
                    root.style.maxHeight = `calc(100vh - ${top}px)`;
                    root.style.overflowY = "auto";
                }
            }
            const wrap = this.tableWrapRef.el;
            if (wrap) {
                const top = wrap.getBoundingClientRect().top;
                if (top > 0 && Math.abs(top - lastWrapTop) >= 2) {
                    lastWrapTop = top;
                    wrap.style.maxHeight = `calc(100vh - ${top + 24}px)`;
                }
            }
        };
        this._onResize = () => { lastRootTop = -1; lastWrapTop = -1; updateHeights(); };
        // Re-pin the table height once the KPI collapse/expand animation
        // settles. onPatched fires immediately (one frame into the 0.28s
        // max-height transition) and measures a stale table top; without a
        // second pass after the animation the table keeps its pre-animation
        // height and leaves an empty strip at the page bottom when the KPIs
        // are collapsed.
        this._syncHeightsAfterAnim = () => {
            const wrap = this.infoWrapRef.el;
            if (wrap) {
                const onEnd = (ev) => {
                    if (ev.propertyName !== "max-height") return;
                    wrap.removeEventListener("transitionend", onEnd);
                    this._onResize();
                };
                wrap.addEventListener("transitionend", onEnd);
            }
            // Fallback if transitionend doesn't fire (reduced motion, etc.).
            setTimeout(() => this._onResize(), 340);
        };
        onMounted(() => {
            requestAnimationFrame(updateHeights);
            window.addEventListener("resize", this._onResize);
        });
        // Re-run after every patch — fires when state.view flips splash → calc,
        // when summary cards re-render (lead/quotation state changes), etc.
        onPatched(() => {
            requestAnimationFrame(updateHeights);
        });
        onWillUnmount(() => {
            window.removeEventListener("resize", this._onResize);
            // Clear sessionStorage persist on real unmount (SPA navigation
            // away from the action). F5 reloads the page entirely so
            // onWillUnmount doesn't fire — sessionStorage stays, and the
            // next mount restores the calc. Clicking the module-menu icon
            // unmounts → SS cleared → fresh mount lands on splash.
            try {
                window.sessionStorage.removeItem(this._SS_KEY());
            } catch (e) { /* ignore */ }
        });

        // Keep the action breadcrumb title in sync with the current calc.
        // Without this, Odoo shows "Unnamed" (or the static action name)
        // when the user navigates away (e.g. into a CRM lead) and the calc
        // sits as a parent in the breadcrumb stack.
        useEffect(
            () => {
                const cfg = this.env?.config;
                if (!cfg || typeof cfg.setDisplayName !== "function") return;
                if (this.state.view === "calc" && this.state.calc?.name) {
                    cfg.setDisplayName(this.state.calc.name);
                } else {
                    cfg.setDisplayName("Deal Calculator");
                }
            },
            () => [this.state.view, this.state.calc?.name],
        );

        // view: 'splash' → pick or create; 'calc' → work on state.calc
        this.state = useState({
            view: "splash",
            calc: null,
            kits: [],
            standalones: [],
            kitTemplates: [],
            products: [],
            services: [],
            loading: true,
            error: null,
            recent: [],
            // Pagination for “Continue existing”: the list is
            // no longer capped at one page — “Load more” appends more.
            recentOffset: 0,
            recentHasMore: false,
            recentLoadingMore: false,
            // Splash “Continue existing” tab: "mine" | "others".
            recentScope: "mine",
            // Whether the “Others' calculations” tab is shown — driven by the
            // “view others' calculations” right.
            canViewOthers: false,
            // True when the open calc belongs to someone else and the current
            // user isn't a manager → view-only. Set in refreshCalc.
            readOnly: false,
            newName: "",
            suggestedName: "",
            creating: false,
            // Approval rollback in progress: blocks a repeated click on the button.
            unmarking: false,
            // KPI block expanded by default (per feedback); toggle works within
            // the session but is not persisted, so every open starts expanded.
            infoCollapsed: false,
            // Per-opportunity collapse state for the splash list (key → true).
            groupsCollapsed: {},
        });

        onWillStart(async () => {
            try {
                await this.loadCatalogs();
                this.state.canViewOthers = await this.orm.call(
                    "deal.calc", "user_can_view_others", [[]]
                );
                const ctx = this.props.action?.context || {};
                // Only treat the id as ours if active_model is deal.calc OR if
                // a dedicated default_calc_id was passed. Otherwise the CRM-
                // form's automatic active_id=lead.id leaks through.
                const fromActive = (
                    ctx.active_model === "deal.calc" ? ctx.active_id : null
                );
                // F5-persistence: URL hash (#calc=42) + localStorage fallback.
                // IMPORTANT: only honour persisted id when the action is
                // opened "standalone" (no CRM lead context). If we got here
                // from a lead's smart-button, the lead-flow must run cleanly
                // (zero/one/many calcs for that lead) — using a stale
                // persisted id from another lead would hijack the navigation.
                const hasLeadCtx = !!ctx.default_lead_id;
                const persisted = hasLeadCtx ? null : this._readCalcPersist();
                const explicit = ctx.default_calc_id || fromActive || persisted;
                let opened = false;
                if (explicit) {
                    try {
                        this.calcId = explicit;
                        await this.refreshCalc();
                        // Reread the catalogs now that the calculation is known: hidden
                        // product lines must show up if the calculation already has them.
                        await this.loadCatalogs(this.calcId);
                        this.state.view = "calc";
                        this._writeCalcHash();
                        opened = true;
                    } catch (err) {
                        // Calc id was bogus (deleted / wrong model) — fall back
                        // to splash silently. Clear stale hash if it pointed there.
                        console.warn("deal_calc_owl: invalid calc id", explicit, err);
                        this.calcId = null;
                        this._clearCalcHash();
                    }
                }
                if (!opened) {
                    // Splash with recent list + create form. Prefill the name
                    // with the procurement identifier passed by CRM (default_name
                    // = the tender id); still
                    // editable. Falls back to empty when opened standalone.
                    this.state.newName = ctx.default_name || "";
                    this.state.suggestedName = ctx.default_name || "";
                    this.state.newLeadId = ctx.default_lead_id || false;
                    this.state.newTenderAmount = ctx.default_tender_amount || 0;
                    // The flag travels with the amount: without it the second amount in the
                    // card would be computed with the default value, not the tender's.
                    this.state.newTenderVatIncluded =
                        !!ctx.default_tender_amount_vat_included;
                    await this.loadRecent();
                    this.state.view = "splash";
                    this._clearCalcHash();
                }
            } catch (err) {
                this.state.error = err.message || String(err);
            } finally {
                this.state.loading = false;
            }
        });
    }

    // ---- Persistence: URL hash + sessionStorage fallback ----
    // F5 returns to the same calc via two redundant channels:
    //   • URL hash (#calc=N) — shareable across tabs / via copy-paste.
    //   • sessionStorage (dco_last_calc_v1) — survives F5 (tab stays alive)
    //     but NOT SPA navigation (component unmounts → we clear it). This
    //     is the right scoping: F5 should restore the calc, but clicking
    //     the module-menu icon should land on splash, not the last calc.
    // localStorage was tried earlier but its lifetime extends across
    // navigations / sessions, so module-menu clicks ended up reopening
    // an unrelated calc — wrong UX.
    _SS_KEY() { return "dco_last_calc_v1"; }
    _writeCalcPersist() {
        if (!this.calcId) return;
        try {
            const url = new URL(window.location.href);
            url.hash = "calc=" + this.calcId;
            history.replaceState(null, "", url.toString());
        } catch (e) { /* ignore */ }
        try {
            window.sessionStorage.setItem(this._SS_KEY(), String(this.calcId));
        } catch (e) { /* ignore */ }
    }
    _clearCalcPersist() {
        try {
            const url = new URL(window.location.href);
            if (url.hash) {
                url.hash = "";
                history.replaceState(null, "", url.toString().replace(/#$/, ""));
            }
        } catch (e) { /* ignore */ }
        try {
            window.sessionStorage.removeItem(this._SS_KEY());
        } catch (e) { /* ignore */ }
    }
    _readCalcPersist() {
        try {
            const m = (window.location.hash || "").match(/(?:^|[#&])calc=(\d+)/);
            if (m) return parseInt(m[1], 10);
        } catch (e) { /* ignore */ }
        try {
            const v = window.sessionStorage.getItem(this._SS_KEY());
            if (v) return parseInt(v, 10) || null;
        } catch (e) { /* ignore */ }
        return null;
    }
    // Legacy aliases — internal callers still use the old names.
    _writeCalcHash() { this._writeCalcPersist(); }
    _clearCalcHash() { this._clearCalcPersist(); }
    _readCalcHash() { return this._readCalcPersist(); }

    async loadRecent() {
        // Two distinct modes:
        //  • Opened from an opportunity (newLeadId): show ALL calcs of THIS deal —
        //    every owner, not just “mine” — so the list matches the
        //    “Calculator N” stat-button count (it counts all owners). No
        //    mine/others filter, no pagination (a deal has few variants).
        //  • Standalone (module menu): paginated recent list across all deals,
        //    driven by the mine/others scope tabs.
        this.state.recentOffset = 0;
        const leadId = this.state.newLeadId || false;
        if (leadId) {
            const rows = await this.orm.call(
                "deal.calc", "get_recent_for_current_user",
                [[], 500, leadId, "all", 0]
            );
            this.state.recent = rows || [];
            this.state.recentHasMore = false;
        } else {
            const rows = await this.orm.call(
                "deal.calc", "get_recent_for_current_user",
                [[], RECENT_PAGE_SIZE, false, this.state.recentScope, 0]
            );
            this.state.recent = rows || [];
            this.state.recentHasMore = (this.state.recent.length === RECENT_PAGE_SIZE);
        }
    }

    async loadMoreRecent() {
        // “Load more” — standalone splash pagination only (lead-context
        // loads every variant at once, so recentHasMore is false there).
        if (this.state.recentLoadingMore || !this.state.recentHasMore) return;
        this.state.recentLoadingMore = true;
        try {
            const nextOffset = this.state.recentOffset + RECENT_PAGE_SIZE;
            const rows = (await this.orm.call(
                "deal.calc", "get_recent_for_current_user",
                [[], RECENT_PAGE_SIZE, false, this.state.recentScope, nextOffset]
            )) || [];
            this.state.recent = [...this.state.recent, ...rows];
            this.state.recentOffset = nextOffset;
            this.state.recentHasMore = (rows.length === RECENT_PAGE_SIZE);
        } finally {
            this.state.recentLoadingMore = false;
        }
    }

    // The “Author” column is shown when the list can contain other people's
    // variants: the standalone “Others” tab, or the opportunity-scoped view (which
    // shows every owner's calc for the deal).
    get showAuthorCol() {
        return !!this.state.newLeadId || this.state.recentScope === "others";
    }

    async onSwitchRecentScope(scope) {
        if (this.state.recentScope === scope) return;
        this.state.recentScope = scope;
        await this.loadRecent();
    }

    async openCalc(calcId) {
        this.calcId = calcId;
        this.state.loading = true;
        try {
            await this.refreshCalc();
            this.state.view = "calc";
            this._writeCalcHash();
        } finally {
            this.state.loading = false;
        }
    }

    async _createNewCalc() {
        const name = (this.state.newName || "").trim();
        if (!name) {
            this.notification.add(_t("Enter a calculation name"), { type: "warning" });
            return;
        }
        this.state.creating = true;
        try {
            const vals = { name };
            if (this.state.newLeadId) vals.lead_id = this.state.newLeadId;
            if (this.state.newTenderAmount) {
                vals.tender_amount = this.state.newTenderAmount;
                vals.tender_amount_vat_included = !!this.state.newTenderVatIncluded;
            }
            const ids = await this.orm.create("deal.calc", [vals]);
            const newId = Array.isArray(ids) ? ids[0] : ids;
            // The first variant of a lead becomes
            // the main variant. Backend no-ops if the lead already has variants.
            if (this.state.newLeadId) {
                try {
                    await this.orm.call("deal.calc", "mark_first_variant_active", [[newId]]);
                } catch (e) {
                    // Non-fatal — the calc is still created and usable.
                    console.warn("deal_calc_owl: mark_first_variant_active failed", e);
                }
            }
            this.state.newName = "";
            await this.openCalc(newId);
        } catch (err) {
            this.notification.add(err.message || String(err), { type: "danger", sticky: true });
        } finally {
            this.state.creating = false;
        }
    }

    // Splash handlers
    onNewNameInput(ev) {
        this.state.newName = ev.target.value;
    }

    onNewNameKey(ev) {
        if (ev.key === "Enter") {
            ev.preventDefault();
            this._createNewCalc();
        }
    }

    async onSubmitCreate() {
        await this._createNewCalc();
    }

    async onOpenRecent(id) {
        await this.openCalc(id);
    }

    // “Make main” from the recent list (per-row). Exclusive per lead —
    // the backend flips siblings off; we mirror that locally so the ★ moves
    // without a full reload (keeps loaded pagination).
    async onSetPrimary(id) {
        const row = this.state.recent.find((r) => r.id === id);
        if (!row || !row.lead_id) return;
        try {
            await this.orm.call("deal.calc", "action_set_active_for_lead", [[id]]);
            for (const r of this.state.recent) {
                if (r.lead_id === row.lead_id) {
                    r.is_active_for_lead = (r.id === id);
                }
            }
            this.notification.add(_t("Marked as primary"), { type: "success" });
        } catch (err) {
            this.notification.add(err.message || String(err), { type: "danger", sticky: true });
        }
    }

    // “Make main” for the currently-open calc (header button).
    async onSetPrimaryCurrent() {
        await this._do(
            () => this.orm.call("deal.calc", "action_set_active_for_lead", [[this.calcId]]),
            _t("Marked as the primary opportunity variant")
        );
    }

    // Group the recent list by opportunity for the splash “Continue existing”
    // table; calcs without a lead go into a “No opportunity” group shown last.
    // Order within a group follows the backend (write_date desc).
    get recentGroups() {
        const groups = [];
        const byKey = new Map();
        for (const r of this.state.recent) {
            const key = r.lead_id || 0;
            let g = byKey.get(key);
            if (!g) {
                g = {
                    key,
                    leadLabel: r.lead_label || "",
                    // Salesperson responsible for the opportunity (crm.lead.user_id).
                    leadUserLabel: r.lead_user_label || "",
                    noLead: !r.lead_id,
                    rows: [],
                };
                byKey.set(key, g);
                groups.push(g);
            }
            g.rows.push(r);
        }
        // “No opportunity” always last (stable sort preserves the rest).
        groups.sort((a, b) => (a.noLead ? 1 : 0) - (b.noLead ? 1 : 0));
        return groups;
    }

    async refreshCalc() {
        const tree = await this.orm.call("deal.calc", "read_calc_tree", [[this.calcId]]);
        this.state.calc = tree.calc;
        this.state.kits = tree.kits;
        this.state.standalones = tree.standalones;
        // can_edit is computed server-side (own variant or manager). Default
        // to editable if an older backend doesn't return it.
        this.state.readOnly = !(tree.calc?.can_edit ?? true);
    }

    // calcId lets an extension tailor the catalog to the open calculation;
    // the base read_catalogs ignores it.
    async loadCatalogs(calcId = null) {
        const cats = await this.orm.call(
            "deal.calc", "read_catalogs", [[], calcId]
        );
        this.state.kitTemplates = cats.kit_templates || [];
        this.state.products = cats.products || [];
        this.state.services = cats.services || [];
    }

    // Combined catalog for the single standalone picker — products + services
    // in one dropdown. AddRow groups by `category`, so services (categories
    // "Service packages" / "Software") appear as their own groups
    // below the goods. add_product_standalone detects service by product type,
    // so no extra routing needed here.
    get standaloneOptions() {
        return [...this.state.products, ...this.state.services];
    }

    async _do(op, successMsg) {
        if (this.state.readOnly) {
            this.notification.add(
                _t("Someone else's calculation — editing is not available."),
                { type: "warning" }
            );
            return;
        }
        try {
            await op();
            await this.refreshCalc();
            if (successMsg) {
                this.notification.add(successMsg, { type: "success" });
            }
        } catch (err) {
            const msg = err.data?.message || err.message || String(err);
            this.notification.add(msg, { type: "danger", sticky: false });
        }
    }

    // ---- Identity handlers (name / client / navigation) -----------
    onNameBlur(ev) {
        const newName = (ev.target.value || "").trim();
        if (newName && newName !== this.state.calc.name) {
            this._do(() => this.orm.write("deal.calc", [this.calcId], { name: newName }));
        } else {
            ev.target.value = this.state.calc.name;
        }
    }

    onNameKey(ev) {
        if (ev.key === "Enter") ev.target.blur();
    }

    async onCreateNew() {
        // Don't auto-create. Go back to the splash screen so the user
        // consciously confirms the name. Current calc was auto-saved on every
        // change so nothing is lost.
        this.state.newName = "";
        this.state.suggestedName = "";
        this.state.newLeadId = false;
        this.state.newTenderAmount = 0;
        await this.loadRecent();
        this.state.view = "splash";
        this._clearCalcHash();
    }

    async onCreateNewForLead() {
        // F3: create ANOTHER variant bound to the SAME opportunity as the current
        // calc, and open it — unlike “New” which goes to the un-bound splash.
        // Route through the backend action so the new variant is named
        // “<tender id> Calculation N” and marked as the main variant if it's
        // the first — single source of naming truth,
        // shared with the CRM smart-button.
        const l = this.state.calc?.lead_id;
        const lid = Array.isArray(l) ? l[0] : l;
        if (!lid) return;
        this.state.creating = true;
        try {
            const act = await this.orm.call("crm.lead", "action_new_calc_for_lead", [[lid]]);
            const newId = act && act.context ? act.context.default_calc_id : null;
            if (newId) {
                await this.openCalc(newId);
            }
        } catch (err) {
            this.notification.add(err.message || String(err), { type: "danger", sticky: true });
        } finally {
            this.state.creating = false;
        }
    }

    async onDeleteCalc() {
        if (!this.state.calc) return;
        if (this.state.readOnly) {
            this.notification.add(
                _t("Someone else's calculation — deletion is not available."),
                { type: "warning" }
            );
            return;
        }
        const name = this.state.calc.name;
        // Native confirm — small dialog, no extra component needed.
        if (!window.confirm(_t("Delete calculation “%s”? This cannot be undone.").replace("%s", name))) {
            return;
        }
        try {
            await this.orm.unlink("deal.calc", [this.calcId]);
            this.notification.add(_t("Calculation deleted"), { type: "info" });
            this.calcId = null;
            this.state.calc = null;
            this.state.kits = [];
            this.state.standalones = [];
            this.state.newName = "";
            this.state.suggestedName = "";
            this.state.newLeadId = false;
            this.state.newTenderAmount = 0;
            await this.loadRecent();
            this.state.view = "splash";
            this._clearCalcHash();
        } catch (err) {
            this.notification.add(err.message || String(err), { type: "danger", sticky: true });
        }
    }

    async onBackToList() {
        // Stay inside the OWL UI — show the splash screen with its
        // "Continue existing" table (already scoped to current user).
        this.state.newName = "";
        this.state.suggestedName = "";
        this.state.newLeadId = false;
        this.state.newTenderAmount = 0;
        await this.loadRecent();
        this.state.view = "splash";
        this._clearCalcHash();
    }

    async onPickLead(leadId, leadName) {
        // The announced amount is pulled in by the server (deal.calc.write -> lead_id),
        // together with the “with VAT” flag. This used to be done here in JS and only
        // took the amount, so the flag stayed at its default and the second amount in
        // the card was wrong. _do runs refreshCalc, so the result shows up at once.
        await this._do(() =>
            this.orm.write("deal.calc", [this.calcId], { lead_id: leadId })
        );
    }

    async onClearLead() {
        await this._do(() =>
            this.orm.write("deal.calc", [this.calcId], { lead_id: false })
        );
    }

    async onPickPartner(partnerId, _partnerName) {
        await this._do(() =>
            this.orm.write("deal.calc", [this.calcId], { partner_id: partnerId })
        );
    }

    async onClearPartner() {
        await this._do(() =>
            this.orm.write("deal.calc", [this.calcId], { partner_id: false })
        );
    }

    async onOpenLead() {
        if (!this.state.calc.lead_id) return;
        const leadId = Array.isArray(this.state.calc.lead_id)
            ? this.state.calc.lead_id[0]
            : this.state.calc.lead_id;
        this.action.doAction({
            type: "ir.actions.act_window",
            res_model: "crm.lead",
            res_id: leadId,
            views: [[false, "form"]],
            target: "current",
        });
    }

    get partnerLabel() {
        const p = this.state.calc?.partner_id;
        if (!p) return "";
        return Array.isArray(p) ? p[1] : String(p);
    }

    get leadLabel() {
        const l = this.state.calc?.lead_id;
        if (!l) return "";
        return Array.isArray(l) ? l[1] : String(l);
    }

    // ---- Top-meta CRM/quotation helpers used in template -----------------
    get hasLead() {
        return !!(this.state.calc?.lead_id);
    }

    get hasQuotation() {
        return !!(this.state.calc?.quotation_id);
    }

    /** Approved calculation. It is the STATE that counts, not the presence of a
    *  quotation: a calculation approved without a quotation (which is exactly what
    *  the “Mark final” button in the backend form does) must not be treated as a draft either. */
    get isFinal() {
        return this.state.calc?.state === "final";
    }

    /** Why the rollback is unavailable; empty means it is available. Computed by the server. */
    get unmarkBlocker() {
        return this.state.calc?.unmark_final_blocker || "";
    }

    /**
     * Cancel the approval. Bypasses `_do`: it refuses on readOnly, and an
     * approved calculation is always readOnly, so the button could never work.
     * The right and the procurement sub-status gate are checked by the server.
     */
    async onUnmarkFinal() {
        if (!this.calcId || this.state.unmarking) {
            return;
        }
        if (!window.confirm(_t(
            "Cancel the approval? The calculation becomes editable again, " +
            "and the linked quotation will be detached from the opportunity and cancelled."
        ))) {
            return;
        }
        this.state.unmarking = true;
        try {
            await this.orm.call("deal.calc", "action_unmark_final", [[this.calcId]]);
            await this.refreshCalc();
            this.notification.add(
                _t("Approval canceled — the calculation is editable again"),
                { type: "success" }
            );
        } catch (err) {
            const msg = err.data?.message || err.message || String(err);
            this.notification.add(msg, { type: "danger", sticky: true });
        } finally {
            this.state.unmarking = false;
        }
    }

    get quotationLabel() {
        const q = this.state.calc?.quotation_id;
        if (!q) return "";
        return Array.isArray(q) ? q[1] : String(q);
    }

    onOpenQuotation() {
        const q = this.state.calc?.quotation_id;
        if (!q) return;
        const id = Array.isArray(q) ? q[0] : q;
        this.action.doAction({
            type: "ir.actions.act_window",
            res_model: "sale.order",
            res_id: id,
            views: [[false, "form"]],
            target: "current",
        });
    }

    // ---- KPI block collapse (session-only; always starts expanded) ----
    onToggleInfo() {
        this.state.infoCollapsed = !this.state.infoCollapsed;
        // Recompute the table's pinned height after the collapse/expand
        // animation finishes (fixes the empty strip left at the page bottom
        // when the KPIs collapse).
        this._syncHeightsAfterAnim();
    }

    // ---- Per-opportunity group collapse in the splash list ----------------
    onToggleGroup(key) {
        this.state.groupsCollapsed[key] = !this.state.groupsCollapsed[key];
    }
    isGroupCollapsed(key) {
        return !!this.state.groupsCollapsed[key];
    }

    // ---- Summary KPI handlers -------------------------------------
    /**
     * Announced amount. `vatIncluded` says which of the two fields it was entered in:
     * the amount is stored as is, and the flag decides how to read it. The other
     * amount is computed on the server (_compute_tender_amount_split).
     */
    onTenderChange(amount, vatIncluded) {
        this._do(() => this.orm.write("deal.calc", [this.calcId], {
            tender_amount: amount,
            tender_amount_vat_included: !!vatIncluded,
        }));
    }

    /** Kept for compatibility: there is no switch in the UI any more, the two fields are separate. */
    onTenderVatToggle(vatIncluded) {
        this._do(() => this.orm.write("deal.calc", [this.calcId], {
            tender_amount_vat_included: !!vatIncluded,
        }));
    }

    /**
     * Actual auction price — a separate path that bypasses `_do`.
     *
     * `_do` refuses as soon as the calculation is readOnly, and it is readOnly on
     * an approved calculation too, which is exactly when the price has to be
     * entered (bidding happens with an already approved calculation). The server
     * checks the right: the author or a sales manager.
     */
    async onFinalPriceSet(kind, amount) {
        if (!this.calcId) {
            return;
        }
        await this._runFinalPriceOp(() => this.orm.call(
            "deal.calc", "action_set_final_price", [[this.calcId], kind, amount]
        ), _t("Actual price saved, margins adjusted"));
    }

    async onFinalPriceClear() {
        if (!this.calcId) {
            return;
        }
        await this._runFinalPriceOp(() => this.orm.call(
            "deal.calc", "action_clear_final_price", [[this.calcId]]
        ), _t("Actual price reset, margins restored"));
    }

    async _runFinalPriceOp(op, successMsg) {
        try {
            await op();
            await this.refreshCalc();
            this.notification.add(successMsg, { type: "success" });
        } catch (err) {
            const msg = err.data?.message || err.message || String(err);
            this.notification.add(msg, { type: "danger", sticky: false });
        }
    }

    async onCreateQuotation() {
        if (this.state.readOnly) {
            this.notification.add(
                _t("Someone else's calculation — editing is not available."),
                { type: "warning" }
            );
            return;
        }
        try {
            await this.orm.call(
                "deal.calc", "action_create_quotation", [[this.calcId]]
            );
            // The quotation is created in the background and is not shown:
            // the manager stays in the calculator, which after refreshCalc
            // redraws in view mode (can_edit=false on final).
            this.notification.add(
                _t("Calculation approved — editing is closed"),
                { type: "success" }
            );
            await this.refreshCalc();
        } catch (err) {
            const msg = err.data?.message || err.message || String(err);
            this.notification.add(msg, { type: "danger", sticky: true });
        }
    }

    // Calculation-wide target handlers were removed (the fields stay in the DB).

    // ---- Kit handlers ---------------------------------------------
    onKitChange(kitId, vals) {
        this._do(() => this.orm.write("deal.calc.kit", [kitId], vals));
    }

    onDeleteKit(kitId) {
        this._do(() => this.orm.unlink("deal.calc.kit", [kitId]));
    }

    onAddKit(templateId) {
        this._do(() =>
            this.orm.call("deal.calc", "add_kit_from_template", [[this.calcId], templateId, 1, 0.0])
        );
    }

    onApplyKitTarget(kitId) {
        this._do(
            () => this.orm.call("deal.calc.kit", "action_apply_target", [[kitId]]),
            _t("Target applied to the kit")
        );
    }

    onClearKitTarget(kitId) {
        this._do(() => this.orm.call("deal.calc.kit", "action_clear_target", [[kitId]]));
    }

    // ---- Item handlers --------------------------------------------
    onItemMarginChange(itemId, margin) {
        // A positive % is an individual override; 0 means "inherit the kit
        // margin" — the same state the reset button produces. Sending
        // has_own_margin=false for 0 clears the phantom flag that otherwise
        // keeps the ↺ reset button and "auto-fit unavailable" stuck on.
        this._do(() =>
            this.orm.write("deal.calc.kit.item", [itemId], {
                own_margin_percent: margin,
                has_own_margin: margin > 0,
            })
        );
    }

    onItemReset(itemId) {
        this._do(() => this.orm.call("deal.calc.kit.item", "action_reset_margin", [[itemId]]));
    }

    onItemQtyChange(itemId, qty) {
        this._do(() => this.orm.write("deal.calc.kit.item", [itemId], { qty }));
    }

    onItemCostChange(itemId, cost) {
        this._do(() => this.orm.write("deal.calc.kit.item", [itemId], { cost }));
    }

    // ---- Service handlers -----------------------------------------
    onServiceQtyChange(serviceId, qty) {
        this._do(() => this.orm.write("deal.calc.kit.service", [serviceId], { qty }));
    }

    onServiceDelete(serviceId) {
        this._do(() => this.orm.unlink("deal.calc.kit.service", [serviceId]));
    }

    // ---- Manager-note handlers (one RPC per child model) ----------
    onItemNoteSave(itemId, note) {
        return this._do(() => this.orm.call(
            "deal.calc", "set_manager_note",
            [[this.calcId], "deal.calc.kit.item", itemId, note],
        ));
    }

    onServiceNoteSave(serviceId, note) {
        return this._do(() => this.orm.call(
            "deal.calc", "set_manager_note",
            [[this.calcId], "deal.calc.kit.service", serviceId, note],
        ));
    }

    onAddService(kitId, productId) {
        this._do(() =>
            this.orm.call("deal.calc.kit", "add_service_from_product", [[kitId], productId, 1])
        );
    }

    // ---- Standalone handlers (Phase 4) ----------------------------
    onAddStandalone(productId) {
        this._do(() =>
            this.orm.call("deal.calc", "add_product_standalone", [[this.calcId], productId, 1, 0.0])
        );
    }

    onStandaloneDelete(id) {
        this._do(() => this.orm.unlink("deal.calc.standalone", [id]));
    }

    onStandaloneChange(id, vals) {
        this._do(() => this.orm.write("deal.calc.standalone", [id], vals));
    }

    // ---- Virtual kit from standalones -----------------------
    onCreateKitFromStandalones() {
        if (!this.state.standalones.length) return;
        this._do(
            () => this.orm.call("deal.calc", "create_kit_from_standalones", [[this.calcId]]),
            _t("Standalone products combined into a kit")
        );
    }
}

registry.category("actions").add("deal_calc_owl.calculator", DealCalcCalculator);

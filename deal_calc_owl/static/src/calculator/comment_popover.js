/** @odoo-module **/

import { Component, useState, useRef, onWillUnmount, onMounted } from "@odoo/owl";

/**
 * Per-row manager note (for kit.item / kit.service / standalone).
 *
 * Tiny icon button → click → popover with textarea + Save/Cancel.
 * Outside-click closes without saving (consistent with LeadPicker pattern).
 *
 * Props:
 *   value         (String) current note text, "" if empty
 *   onSave        (Function) (newNote: String) => Promise — caller persists
 *   placeholder   (String, optional)
 *   maxLength     (Number, optional, default 2000)
 */
export class CommentPopover extends Component {
    static template = "deal_calc_owl.CommentPopover";
    static props = {
        value: { type: String, optional: true },
        onSave: Function,
        placeholder: { type: String, optional: true },
        maxLength: { type: Number, optional: true },
    };
    static defaultProps = {
        value: "",
        placeholder: "Note for purchasing (e.g. “Apple only”, “no substitutes”)",
        maxLength: 2000,
    };

    setup() {
        this.state = useState({
            open: false,
            draft: this.props.value || "",
            saving: false,
        });
        this.rootRef = useRef("root");
        this.textareaRef = useRef("ta");

        // Outside-click → close without save. Capture phase so OWL's own
        // click delegation doesn't swallow the event first.
        this._onDocClick = (ev) => {
            const root = this.rootRef.el;
            if (this.state.open && root && !root.contains(ev.target)) {
                this.state.open = false;
            }
        };
        document.addEventListener("mousedown", this._onDocClick, true);
        onWillUnmount(() => {
            document.removeEventListener("mousedown", this._onDocClick, true);
        });

        // If props.value changes from upstream (e.g. after a save round-trip
        // refreshes calc tree), reset draft to keep them in sync when closed.
        onMounted(() => {
            // No-op for now — Owl tracks props automatically. Kept as a
            // hook point in case we add reactive sync later.
        });
    }

    /** Filled state — icon turns blue when there's a saved note. */
    get hasNote() {
        return !!(this.props.value || "").trim();
    }

    get notePreview() {
        const v = (this.props.value || "").trim();
        if (!v) return "";
        return v.length > 80 ? v.slice(0, 80) + "…" : v;
    }

    get counterClass() {
        const len = (this.state.draft || "").length;
        return len > this.props.maxLength ? "note-counter over" : "note-counter";
    }

    onTriggerClick() {
        this.state.draft = this.props.value || "";
        this.state.open = !this.state.open;
        if (this.state.open) {
            // Defer focus to next tick so the textarea is actually mounted.
            setTimeout(() => {
                if (this.textareaRef.el) {
                    this.textareaRef.el.focus();
                    this.textareaRef.el.select();
                }
            }, 0);
        }
    }

    onTextareaInput(ev) {
        this.state.draft = ev.target.value;
    }

    onTextareaKey(ev) {
        if (ev.key === "Escape") {
            ev.preventDefault();
            this.state.open = false;
            return;
        }
        // Ctrl+Enter or Cmd+Enter to save quickly.
        if (ev.key === "Enter" && (ev.ctrlKey || ev.metaKey)) {
            ev.preventDefault();
            this.onSaveClick();
        }
    }

    async onSaveClick() {
        if (this.state.saving) return;
        this.state.saving = true;
        try {
            await this.props.onSave(this.state.draft || "");
            this.state.open = false;
        } finally {
            this.state.saving = false;
        }
    }

    onCancelClick() {
        this.state.open = false;
    }

    async onClearClick() {
        if (this.state.saving) return;
        this.state.saving = true;
        try {
            await this.props.onSave("");
            this.state.draft = "";
            this.state.open = false;
        } finally {
            this.state.saving = false;
        }
    }
}

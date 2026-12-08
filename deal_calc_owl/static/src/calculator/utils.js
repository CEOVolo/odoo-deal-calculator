/** @odoo-module **/

import { localization } from "@web/core/l10n/localization";

function groupThousands(intDigits) {
    const sep = localization.thousandsSep ?? ",";
    return intDigits.replace(/\B(?=(\d{3})+(?!\d))/g, sep);
}

/**
 * Format an amount with the user's thousands separator and decimal point,
 * hiding the decimals when they are zero (English user):
 *   fmtMoney(45147)     -> "45,147"
 *   fmtMoney(45147.5)   -> "45,147.50"
 */
export function fmtMoney(n) {
    if (n === null || n === undefined || isNaN(n)) return "—";
    const num = Number(n);
    const [intDigits, dec] = Math.abs(num).toFixed(2).split(".");
    let out = groupThousands(intDigits);
    if (dec !== "00") {
        out += (localization.decimalPoint || ".") + dec;
    }
    return num < 0 ? `-${out}` : out;
}

/**
 * Parse user input for a margin field ("10,5" or "10.5" → 10.5).
 * Falls back to 0.
 */
export function parseMargin(raw) {
    if (raw === null || raw === undefined) return 0;
    const v = parseFloat(String(raw).replace(",", "."));
    return isNaN(v) ? 0 : v;
}

/**
 * Parse an amount typed in the user's format ("1,200.50" → 1200.5 for an
 * English user). Strips spaces and the thousands separator, then reads the
 * user's decimal point as ".".
 */
export function parseMoney(raw) {
    if (raw === null || raw === undefined) return 0;
    const sep = localization.thousandsSep || "";
    const point = localization.decimalPoint || ".";
    let cleaned = String(raw).replace(/[\s  ]/g, "");
    if (sep.trim()) {
        cleaned = cleaned.split(sep).join("");
    }
    if (point !== ".") {
        cleaned = cleaned.replace(point, ".");
    }
    const v = parseFloat(cleaned);
    return isNaN(v) ? 0 : v;
}

export const MAX_MARGIN = 99.9999;

export function clampMargin(v) {
    // 8 decimals, not 4. The price is computed FROM the margin and rounded up to a
    // multiple of 6, so a truncated margin costs a full 6 units per item:
    // 23.09588316 gives exactly 56694, while 23.0959 -> 56694.01 -> ceil6 -> 56700.
    // The rounding stays: it kills float noise, but now below the threshold at
    // which the difference shows up in money.
    const clamped = Math.max(0, Math.min(MAX_MARGIN, Number(v) || 0));
    return Math.round(clamped * 1e8) / 1e8;
}

export function clampQty(v) {
    return Math.max(1, Math.round(Number(v) || 1));
}

/**
 * TaskMate Rewards Card
 * A Lovelace card for displaying available rewards.
 * Shows rewards in a vertical list with star cost, name, description, and progress gauges.
 * Supports regular rewards, Jackpot rewards, and (v3.0+) Pool Mode "savings jar" rewards.
 *
 * Version: 0.1.3
 * Last Updated: 2026-04-17
 */

// Dates and times follow Home Assistant's language and time format, not the
// browser's (#771): one shared rule in taskmate-localize.js. The fallback only
// covers a cold load before that module has run.
const __tmDateArgs = (hass, opts, kind) => (window.__taskmate_dates
  ? window.__taskmate_dates.args(hass, opts, kind)
  : [(hass && hass.locale && hass.locale.language) || (hass && hass.language) || undefined, opts]);

// Numbers follow Home Assistant's language and number format, not the
// browser's (#771): one shared rule in taskmate-localize.js. The fallback only
// covers a cold load before that module has run.
const __tmNum = (hass, value, opts) => (window.__taskmate_numbers
  ? window.__taskmate_numbers.format(hass, value, opts)
  : (typeof value === "number" ? (value === 0 ? 0 : value).toLocaleString((hass && hass.locale && hass.locale.language) || (hass && hass.language) || undefined, opts) : (value == null ? "" : String(value))));

const __tmPct = (hass, n) => (window.__taskmate_numbers && window.__taskmate_numbers.percent ? window.__taskmate_numbers.percent(hass, n) : `${n}%`);
const LitElement = customElements.get("hui-masonry-view")
  ? Object.getPrototypeOf(customElements.get("hui-masonry-view"))
  : Object.getPrototypeOf(customElements.get("hui-view"));

const html = LitElement.prototype.html;
const css = LitElement.prototype.css;

// A pending-claims attribute is only ever usable as a list. The resolver used
// to hand back the pending-approvals sensor's scalar COUNT under this name,
// which turned .filter()/.some() into a TypeError and blanked the whole card
// (#834). The name collision is fixed in the resolver; this keeps a stray
// value from taking the card down again.
const tmClaimList = (v) => (Array.isArray(v) ? v : []);

const _safeColor = (c, d) => (typeof c === "string" && /^#[0-9a-fA-F]{3,8}$/.test(c) ? c : d);
// Keeps number runs like "3 / 1" reading left to right in RTL text (#995);
// identity until the design layer has loaded (it is also what stamps dir).
const _ltrNums = (s) => (window.__taskmate_design && window.__taskmate_design.ltrNums ? window.__taskmate_design.ltrNums(s) : s);
// "a / b" for a template: the same text nodes as a literal `${a} / ${b}` in
// LTR (so it renders pixel-for-pixel as before), the isolated string in RTL.
const _ltrRatio = (a, b) => {
  const s = `${a} / ${b}`;
  const r = _ltrNums(s);
  return r === s ? html`${a} / ${b}` : r;
};

class TaskMateRewardsCard extends LitElement {
  static get properties() {
    return {
      hass: { type: Object },
      config: { type: Object },
      _loading: { type: Object },
      _selectedChildId: { type: String },
      _pendingClaim: { type: Object },
      _loanAsk: { type: String },
    };
  }

  shouldUpdate(changedProps) {
    if (changedProps.has("hass")) {
      return window.__taskmate_hasChanged
        ? window.__taskmate_hasChanged(changedProps.get("hass"), this.hass, this.config?.entity)
        : true;
    }
    return true;
  }

  constructor() {
    super();
    this._loading = {};
    this._selectedChildId = null;
    this._pendingClaim = null;
    // Points loans: the reward whose "Ask to borrow?" strip is open.
    this._loanAsk = "";
  }

  /** A backend error in the user's language (see __taskmate_error_text in taskmate-localize.js). */
  _errText(err) {
    return window.__taskmate_error_text
      ? window.__taskmate_error_text(this.hass, err)
      : String((err && err.message) || err || "");
  }

  _t(key, params) {
    const fn = window.__taskmate_localize;
    return fn ? fn(this.hass, key, params) : key;
  }

  /** Avatar: child's photo → MDI avatar → default icon. */
  _avatarGlyph(source, fallback = "mdi:account-circle", cls = "tm-face-img") {
    const face = window.__taskmate_child_visual(source);
    return face.kind === "image"
      ? html`<img class="${cls}" src="${face.url}" alt="" loading="lazy">`
      : html`<ha-icon icon="${face.kind === "icon" ? face.icon : fallback}"></ha-icon>`;
  }

  static get styles() {
    const base = css`
      :host {
        display: block;
        --reward-purple: #9b59b6;
        --reward-purple-light: #a569bd;
        --reward-gold: #f1c40f;
        --reward-gold-dark: #d4a80a;
        --text-primary: var(--primary-text-color, #212121);
        --text-secondary: var(--secondary-text-color, #757575);
        --card-bg: var(--card-background-color, #fff);
        --divider: var(--divider-color, #e0e0e0);
      }

      ha-card {
        overflow: hidden;
      }

      .card-header {
        display: flex;
        align-items: center;
        justify-content: space-between;
        padding: 14px 18px;
        background: var(--taskmate-header-bg, #e67e22);
        color: var(--tmd-hd-text, white);
      }

      .header-content {
        display: flex;
        align-items: center;
        gap: 12px;
      }

      .header-icon {
        --mdc-icon-size: 32px;
        opacity: 0.95;
      }

      .header-title {
        font-size: 1.3rem;
        font-weight: 600;
      }

      .reward-count {
        background: rgba(var(--tmd-hd-ink, 255, 255, 255), 0.2);
        padding: 4px 12px;
        border-radius: 16px;
        font-size: 0.9rem;
        font-weight: 500;
      }

      /* ── Child tabs (shown when no child_id is pinned and 2+ children) ── */
      .child-tabs {
        display: flex;
        gap: 6px;
        padding: 12px 16px 0;
        overflow-x: auto;
        scrollbar-width: none;
      }
      .child-tabs::-webkit-scrollbar { display: none; }
      .child-tab {
        display: flex;
        align-items: center;
        gap: 6px;
        padding: 6px 14px;
        border-radius: 20px;
        background: var(--divider, rgba(0, 0, 0, 0.08));
        border: 2px solid transparent;
        cursor: pointer;
        font-size: 0.9rem;
        font-weight: 500;
        white-space: nowrap;
        color: var(--text-secondary, #666);
        transition: all 0.15s;
      }
      .child-tab ha-icon { --mdc-icon-size: 18px; }
      .child-tab.selected {
        background: color-mix(in srgb, var(--taskmate-header-bg, #e67e22) 16%, transparent);
        border-color: var(--taskmate-header-bg, #e67e22);
        color: var(--taskmate-header-bg, #e67e22);
      }

      .card-content {
        padding: 16px;
        display: flex;
        flex-direction: column;
        gap: 12px;
      }

      /* Individual reward row */
      .reward-row {
        display: flex;
        align-items: flex-start;
        gap: 16px;
        padding: 16px;
        background: var(--card-bg);
        border: 1px solid var(--divider);
        border-radius: 12px;
        transition: box-shadow 0.2s ease, transform 0.15s ease;
      }

      .reward-row:hover {
        box-shadow: 0 4px 12px rgba(0, 0, 0, 0.1);
        transform: translateY(-1px);
      }

      /* Cost badge - prominently displayed */
      .cost-badge {
        display: flex;
        flex-direction: column;
        align-items: center;
        justify-content: center;
        min-width: 70px;
        padding: 12px 8px;
        background: linear-gradient(135deg, var(--reward-gold) 0%, var(--reward-gold-dark) 100%);
        border-radius: 12px;
        box-shadow: 0 2px 8px rgba(241, 196, 15, 0.3);
        flex-shrink: 0;
      }

      .cost-badge ha-icon {
        --mdc-icon-size: 24px;
        color: white;
        filter: drop-shadow(0 1px 2px rgba(0, 0, 0, 0.2));
        margin-bottom: 4px;
      }

      .cost-value {
        font-size: 1.4rem;
        font-weight: 700;
        color: white;
        text-shadow: 0 1px 2px rgba(0, 0, 0, 0.2);
        line-height: 1;
      }

      .cost-label {
        font-size: 0.65rem;
        font-weight: 600;
        color: rgba(255, 255, 255, 0.9);
        text-transform: uppercase;
        letter-spacing: 0.5px;
        margin-top: 2px;
      }

      /* Reward details */
      .reward-details {
        display: flex;
        flex-direction: column;
        gap: 6px;
        flex: 1;
        min-width: 0;
        padding-top: 4px;
      }

      .reward-name {
        font-size: 1.15rem;
        font-weight: 600;
        color: var(--text-primary);
        line-height: 1.3;
      }

      .reward-description {
        font-size: 0.9rem;
        color: var(--text-secondary);
        line-height: 1.4;
      }

      /* Child assignment indicator */
      .assigned-children {
        display: flex;
        flex-wrap: wrap;
        gap: 4px;
        margin-top: 4px;
      }

      .child-badge {
        display: inline-flex;
        align-items: center;
        padding: 2px 8px;
        background: rgba(155, 89, 182, 0.15);
        border-radius: 12px;
        font-size: 0.75rem;
        color: var(--reward-purple);
        font-weight: 500;
      }

      .child-badge.all-children {
        background: rgba(46, 204, 113, 0.15);
        color: #27ae60;
      }

      /* Progress bar styles */
      .progress-section {
        display: flex;
        flex-direction: column;
        gap: 6px;
        margin-top: 8px;
        width: 100%;
      }

      /* In a narrow column the count moves under the bar; beside it, a long
         count squeezed the bar to a sliver. */
      .progress-bar-container {
        display: flex;
        flex-wrap: wrap;
        align-items: center;
        gap: 4px 10px;
        width: 100%;
      }

      .progress-bar {
        flex: 1 1 80px;
        height: 14px;
        background: var(--divider-color, #e0e0e0);
        border-radius: 7px;
        overflow: hidden;
        position: relative;
        border: 2px solid rgba(52, 152, 219, 0.4);
        box-shadow: inset 0 1px 3px rgba(0, 0, 0, 0.1);
      }

      .progress-fill {
        height: 100%;
        border-radius: 7px;
        background: linear-gradient(90deg, #3498db 0%, #2ecc71 100%);
        transition: width 0.4s ease;
        position: relative;
        overflow: hidden;
      }

      .progress-fill::after {
        content: '';
        position: absolute;
        top: 0;
        inset-inline-start: -100%;
        width: 50%;
        height: 100%;
        background: linear-gradient(
          90deg,
          transparent,
          rgba(255, 255, 255, 0.4),
          transparent
        );
        animation: shimmer 2s infinite;
      }

      @keyframes shimmer {
        0% { inset-inline-start: -100%; }
        100% { inset-inline-start: 200%; }
      }

      .progress-text {
        font-size: 0.85rem;
        font-weight: 600;
        color: var(--text-secondary);
        white-space: nowrap;
        min-width: 0;
        text-align: end;
      }

      /* Jackpot reward styles */
      .reward-row.jackpot {
        border: 2px solid var(--reward-gold);
        background: linear-gradient(135deg, rgba(241, 196, 15, 0.08) 0%, rgba(255, 255, 255, 0) 100%);
        position: relative;
        overflow: hidden;
      }

      .reward-row.jackpot::before {
        content: '';
        position: absolute;
        top: 0;
        inset-inline-start: 0;
        inset-inline-end: 0;
        bottom: 0;
        background: linear-gradient(
          45deg,
          transparent 40%,
          rgba(241, 196, 15, 0.1) 50%,
          transparent 60%
        );
        animation: jackpot-shine 40s ease-in-out infinite;
        pointer-events: none;
      }

      /* Shine 3 times (each ~2.5s = 7.5s total), then wait ~32.5s before repeating */
      @keyframes jackpot-shine {
        0% { transform: translateX(-100%); }
        2.5% { transform: translateX(100%); }
        5% { transform: translateX(-100%); }
        7.5% { transform: translateX(100%); }
        10% { transform: translateX(-100%); }
        12.5% { transform: translateX(100%); }
        15%, 100% { transform: translateX(-100%); opacity: 0; }
      }

      .jackpot-label {
        display: inline-flex;
        align-items: center;
        gap: 4px;
        padding: 3px 10px;
        background: linear-gradient(135deg, var(--reward-gold) 0%, #e67e22 100%);
        border-radius: 12px;
        font-size: 0.7rem;
        font-weight: 700;
        color: white;
        text-transform: uppercase;
        letter-spacing: 0.5px;
        margin-bottom: 4px;
        box-shadow: 0 2px 6px rgba(241, 196, 15, 0.4);
      }

      .jackpot-label span {
        font-size: 0.8rem;
      }

      /* Multi-child progress bar for jackpot */
      .jackpot-progress-bar {
        flex: 1 1 80px;
        height: 18px;
        background: var(--divider-color, #e0e0e0);
        border-radius: 9px;
        overflow: hidden;
        position: relative;
        display: flex;
        border: 2px solid rgba(241, 196, 15, 0.5);
        box-shadow: inset 0 1px 3px rgba(0, 0, 0, 0.1);
      }

      .jackpot-segment {
        height: 100%;
        transition: width 0.4s ease;
        position: relative;
        overflow: hidden;
      }

      .jackpot-segment::after {
        content: '';
        position: absolute;
        top: 0;
        inset-inline-start: -100%;
        width: 100%;
        height: 100%;
        background: linear-gradient(
          90deg,
          transparent,
          rgba(255, 255, 255, 0.4),
          transparent
        );
        animation: jackpot-segment-shimmer 40s infinite;
      }

      /* Shimmer 3 times then wait ~30s before repeating */
      @keyframes jackpot-segment-shimmer {
        0% { inset-inline-start: -100%; }
        2.5% { inset-inline-start: 200%; }
        5% { inset-inline-start: -100%; }
        7.5% { inset-inline-start: 200%; }
        10% { inset-inline-start: -100%; }
        12.5% { inset-inline-start: 200%; }
        15%, 100% { inset-inline-start: -100%; opacity: 0; }
      }

      .jackpot-segment:first-child {
        border-start-start-radius: 9px; border-start-end-radius: 0; border-end-end-radius: 0; border-end-start-radius: 9px;
      }

      .jackpot-segment:last-child {
        border-start-start-radius: 0; border-start-end-radius: 9px; border-end-end-radius: 9px; border-end-start-radius: 0;
      }

      .jackpot-segment:only-child {
        border-radius: 9px;
      }

      /* Fun kid-friendly colors for segments */
      .jackpot-segment.color-0 { background: linear-gradient(180deg, #ff6b9d 0%, #e91e63 100%); }
      .jackpot-segment.color-1 { background: linear-gradient(180deg, #64b5f6 0%, #2196f3 100%); }
      .jackpot-segment.color-2 { background: linear-gradient(180deg, #81c784 0%, #4caf50 100%); }
      .jackpot-segment.color-3 { background: linear-gradient(180deg, #ffb74d 0%, #ff9800 100%); }
      .jackpot-segment.color-4 { background: linear-gradient(180deg, #ba68c8 0%, #9c27b0 100%); }
      .jackpot-segment.color-5 { background: linear-gradient(180deg, #4dd0e1 0%, #00bcd4 100%); }

      .jackpot-breakdown {
        display: flex;
        flex-wrap: wrap;
        gap: 6px;
        margin-top: 4px;
        font-size: 0.8rem;
        color: var(--text-secondary);
      }

      .jackpot-child-contribution {
        display: inline-flex;
        align-items: center;
        gap: 3px;
        padding: 2px 8px;
        background: color-mix(in srgb, var(--primary-text-color, #212121) 8%, transparent);
        border-radius: 10px;
        font-weight: 500;
      }

      /* Only children who have put something in get a chip. A long name is
         cut with "…" and the amount stays on the same line (full text in the
         tooltip), so twelve children no longer stack chips six lines tall. */
      .jackpot-child-contribution { max-width: 100%; min-width: 0; box-sizing: border-box; }
      .jackpot-child-contribution .jackpot-name {
        min-width: 0;
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
      }
      .jackpot-child-contribution .jackpot-val {
        flex: none;
        white-space: nowrap;
      }
      /* In a very narrow column (a one-third desktop column) the percentage
         goes, so a short name like "Malia" is not cut to "M…". The bar
         already shows each share. */
      .jackpot-breakdown { container-type: inline-size; }
      @container (max-width: 200px) {
        .jackpot-child-contribution .jackpot-pct { display: none; }
      }

      .jackpot-child-contribution .color-dot {
        width: 8px;
        height: 8px;
        border-radius: 50%;
        flex-shrink: 0;
      }

      .jackpot-child-contribution ha-icon {
        --mdc-icon-size: 13px;
        vertical-align: middle;
        position: relative;
        top: -1px;
      }

      .jackpot-child-contribution .color-dot.color-0 { background: #e91e63; }
      .jackpot-child-contribution .color-dot.color-1 { background: #2196f3; }
      .jackpot-child-contribution .color-dot.color-2 { background: #4caf50; }
      .jackpot-child-contribution .color-dot.color-3 { background: #ff9800; }
      .jackpot-child-contribution .color-dot.color-4 { background: #9c27b0; }
      .jackpot-child-contribution .color-dot.color-5 { background: #00bcd4; }

      .jackpot-total {
        font-weight: 700;
        color: var(--reward-gold-dark);
        padding: 2px 8px;
        background: rgba(241, 196, 15, 0.15);
        border-radius: 10px;
      }

      /* Cost badge for jackpot - special styling */
      .reward-row.jackpot .cost-badge {
        background: linear-gradient(135deg, var(--reward-gold) 0%, #e67e22 100%);
        box-shadow: 0 3px 10px rgba(241, 196, 15, 0.4);
      }

      /* Reward icon + claim button wrapper */
      /* Child picker shown when no child_id configured */
      .child-picker-row {
        display: flex;
        align-items: center;
        gap: 10px;
        padding: 10px 16px;
        background: var(--secondary-background-color, #f5f5f5);
        border-bottom: 1px solid var(--divider-color, #e0e0e0);
      }

      .child-picker-label {
        font-size: 0.82rem;
        font-weight: 600;
        color: var(--secondary-text-color);
        white-space: nowrap;
      }

      .child-picker-select {
        flex: 1;
        padding: 5px 8px;
        border: 1px solid var(--divider-color, #e0e0e0);
        border-radius: 6px;
        background: var(--card-background-color, #fff);
        color: var(--primary-text-color);
        font-size: 0.85rem;
        cursor: pointer;
      }

      .reward-right-col {
        display: flex;
        flex-direction: column;
        align-items: center;
        gap: 8px;
        flex-shrink: 0;
      }

      .reward-icon-container {
        width: 44px;
        height: 44px;
        border-radius: 50%;
        background: linear-gradient(135deg, var(--reward-purple) 0%, var(--reward-purple-light) 100%);
        display: flex;
        align-items: center;
        justify-content: center;
        flex-shrink: 0;
      }

      /* Jackpot / savings jar not yet full: same grey as an unaffordable claim button */
      .reward-icon-container.not-ready {
        background: linear-gradient(135deg, #bdc3c7, #95a5a6);
        box-shadow: none;
      }

      .reward-icon-container ha-icon {
        --mdc-icon-size: 24px;
        color: white;
      }

      /* Pending approval state */
      .reward-row.pending-approval {
        opacity: 0.6;
        border-inline-start: 3px solid #e67e22;
      }

      /* Reject reason (#976) */
      .reject-note {
        margin-top: 6px;
        padding: 4px 8px;
        border-radius: 8px;
        font-size: 0.75rem;
        font-weight: 600;
        line-height: 1.3;
        white-space: normal;
        overflow-wrap: anywhere;
        background: rgba(244, 67, 54, 0.12);
        color: var(--error-color, #d32f2f);
      }

      .pending-label {
        display: inline-flex;
        align-items: center;
        gap: 4px;
        background: rgba(230,126,34,0.12);
        color: #e67e22;
        border-radius: 8px;
        padding: 3px 8px;
        font-size: 0.75rem;
        font-weight: 600;
        margin-top: 4px;
      }

      .pending-label ha-icon { --mdc-icon-size: 12px; }

      /* Availability badges (low stock / sold out / expiring / expired) */
      .availability-badges { display: inline-flex; flex-wrap: wrap; gap: 4px; margin-top: 4px; }
      .availability-badge {
        display: inline-flex;
        align-items: center;
        border-radius: 8px;
        padding: 3px 8px;
        font-size: 0.72rem;
        font-weight: 700;
        letter-spacing: 0.02em;
      }
      .availability-badge.badge-sold-out {
        background: rgba(189,195,199,0.25);
        color: var(--secondary-text-color, #757575);
      }
      .availability-badge.badge-expired {
        background: color-mix(in srgb, var(--secondary-text-color, #757575) 18%, transparent);
        color: var(--secondary-text-color, #757575);
      }
      .availability-badge.badge-low-stock {
        background: rgba(231,76,60,0.15);
        color: #c0392b;
      }
      .availability-badge.badge-time-locked {
        gap: 3px;
        background: rgba(52,152,219,0.16);
        color: #2471a3;
      }
      .availability-badge.badge-time-locked ha-icon { --mdc-icon-size: 13px; }
      .availability-badge.badge-expiring-soon {
        background: rgba(243,156,18,0.18);
        color: #d35400;
      }
      .reward-row.unavailable { opacity: 0.55; }
      /* Reward extras: picture, per-child limit, gift picker */
      .reward-pic { width: 64px; height: 64px; border-radius: 12px; object-fit: cover; display: block; margin-bottom: 6px; }
      .limit-label { display: flex; align-items: center; gap: 4px; font-size: 0.8rem; font-weight: 600; color: var(--secondary-text-color, #727272); margin-top: 6px; }
      .limit-label ha-icon { --mdc-icon-size: 14px; }

      /* Mystery box: label, optional prize list, and the prize a claim won.
         The reveal plays once and stops: nothing here loops (old iPads). */
      .tm-myst { margin-top: 6px; display: flex; flex-direction: column; gap: 4px; text-align: start; }
      .tm-myst-label { font-size: 0.75rem; font-weight: 800; color: #d35400; }
      .tm-myst-count, .tm-myst-empty { font-size: 0.8rem; font-weight: 600; color: var(--secondary-text-color, #727272); overflow-wrap: anywhere; }
      .tm-myst-empty { color: var(--error-color, #d32f2f); }
      .tm-myst-list { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 3px; }
      /* In a narrow column the points and the tier move under the name; the
         name used to be squeezed to one letter per line. */
      .tm-myst-list li { display: flex; flex-wrap: wrap; align-items: center; gap: 2px 6px; font-size: 0.8rem; }
      .tm-myst-name { flex: 1 1 8em; min-width: 0; overflow-wrap: anywhere; }
      .tm-myst-pts { font-weight: 700; white-space: nowrap; }
      .tm-myst-pts ha-icon { --mdc-icon-size: 1em; vertical-align: -0.12em; }
      .tm-myst-tier { flex: none; padding: 1px 8px; border-radius: 999px; font-size: 0.7rem; font-weight: 700;
        background: rgba(127, 127, 127, 0.18); color: var(--primary-text-color); }
      .tm-myst-tier.tm-myst-rare { background: rgba(243, 156, 18, 0.22); }
      .tm-myst-tier.tm-myst-very_rare { background: rgba(155, 89, 182, 0.24); }
      .tm-myst-won { padding: 6px 10px; border-radius: 10px; font-size: 0.9rem; font-weight: 800; overflow-wrap: anywhere;
        background: rgba(46, 204, 113, 0.16); color: var(--primary-text-color);
        animation: tm-myst-reveal 0.45s ease-out 1 both; }
      @keyframes tm-myst-reveal {
        from { opacity: 0; transform: scale(0.85); }
        to { opacity: 1; transform: scale(1); }
      }
      @media (prefers-reduced-motion: reduce) { .tm-myst-won { animation: none; } }
      .tm-myst-confirm { margin: 0 0 12px; font-size: 0.85rem; font-weight: 600; color: var(--secondary-text-color, #727272); }
      .gift-picker { margin: 12px 0 4px; text-align: start; }
      .gift-picker-title { font-weight: 700; font-size: 0.9rem; margin-bottom: 6px; }
      .gift-picker-opts { display: flex; flex-wrap: wrap; gap: 6px; }
      .gift-opt { border: 2px solid var(--divider-color, #ddd); background: var(--card-background-color, #fff); color: var(--primary-text-color);
        border-radius: 999px; padding: 6px 12px; font: inherit; font-size: 0.85rem; font-weight: 600; cursor: pointer; }
      .gift-opt.on { border-color: #9b59b6; background: #f3e9fb; color: #4a2070; }

      /* Claim button */
      .claim-btn {
        width: 42px; height: 42px;
        border-radius: 50%; border: none; cursor: pointer;
        background: linear-gradient(135deg, #9b59b6, #8e44ad);
        color: white;
        display: flex; align-items: center; justify-content: center;
        box-shadow: 0 3px 10px rgba(155,89,182,0.35);
        transition: transform 0.15s, box-shadow 0.15s;
        flex-shrink: 0;
      }

      .claim-btn:hover { transform: scale(1.08); box-shadow: 0 4px 14px rgba(155,89,182,0.45); }
      .claim-btn:active { transform: scale(0.96); }
      .claim-btn:disabled { opacity: 0.4; cursor: not-allowed; transform: none; }
      .claim-btn ha-icon { --mdc-icon-size: 22px; }

      .claim-btn.cant-afford {
        background: linear-gradient(135deg, #bdc3c7, #95a5a6);
        box-shadow: none;
        cursor: not-allowed;
      }

      /* Empty state */
      .empty-state {
        display: flex;
        flex-direction: column;
        align-items: center;
        justify-content: center;
        padding: 48px 24px;
        color: var(--text-secondary);
        text-align: center;
      }

      .empty-state ha-icon {
        --mdc-icon-size: 56px;
        margin-bottom: 16px;
        opacity: 0.5;
        color: var(--reward-purple);
      }

      .empty-state .message {
        font-size: 1.1rem;
        font-weight: 500;
        margin-bottom: 4px;
        color: var(--text-primary);
      }

      .empty-state .submessage {
        font-size: 0.9rem;
        opacity: 0.8;
      }

      /* Error state */
      .error-state {
        display: flex;
        flex-direction: column;
        align-items: center;
        justify-content: center;
        padding: 40px 20px;
        color: var(--error-color, #f44336);
        text-align: center;
      }

      .error-state ha-icon {
        --mdc-icon-size: 48px;
        margin-bottom: 16px;
      }

      /* Responsive adjustments */
      @media (max-width: 430px) {
        .card-header {
          padding: 14px 18px;
        }

        .header-title {
          font-size: 1.15rem;
        }

        .card-content {
          padding: 12px;
          gap: 10px;
        }

        .reward-row {
          padding: 12px;
          gap: 12px;
        }

        .cost-badge {
          min-width: 60px;
          padding: 10px 6px;
        }

        .cost-badge ha-icon {
          --mdc-icon-size: 20px;
        }

        .cost-value {
          font-size: 1.2rem;
        }

        .reward-name {
          font-size: 1.05rem;
        }

        .reward-description {
          font-size: 0.85rem;
        }

        .reward-icon-container {
          width: 38px;
          height: 38px;
        }

        .reward-icon-container ha-icon {
          --mdc-icon-size: 20px;
        }
      }

      /* v3.0 Pool Mode styles */
      .spendable-banner {
        display: flex;
        align-items: center;
        gap: 10px;
        padding: 10px 14px;
        margin: 8px 14px 0 14px;
        background: linear-gradient(135deg, rgba(52, 152, 219, 0.15), rgba(46, 204, 113, 0.12));
        border-radius: 10px;
        border: 1px solid rgba(52, 152, 219, 0.25);
      }

      .spendable-banner ha-icon {
        color: var(--reward-purple);
        --mdc-icon-size: 22px;
      }

      .spendable-banner .spendable-label {
        color: var(--text-secondary);
        font-size: 0.82rem;
        text-transform: uppercase;
        letter-spacing: 0.04em;
      }

      .spendable-banner .spendable-value {
        font-weight: 700;
        font-size: 1.15rem;
        color: var(--text-primary);
        margin-inline-start: auto;
      }

      .spendable-banner .spendable-of {
        font-weight: 400;
        color: var(--text-secondary);
        font-size: 0.82rem;
        margin-inline-start: 4px;
      }

      /* Pool Mode controls — render BELOW the progress bar, full width */
      .pool-controls {
        display: flex;
        gap: 6px;
        flex-wrap: wrap;
        justify-content: flex-start;
        margin-top: 4px;
      }

      .pool-controls-redeem {
        justify-content: flex-start;
      }

      .alloc-btn {
        flex: 1 1 0;
        min-width: 56px;
        padding: 7px 10px;
        border-radius: 8px;
        border: none;
        cursor: pointer;
        background: linear-gradient(135deg, #3498db, #2980b9);
        color: white;
        font-weight: 700;
        font-size: 0.9rem;
        transition: transform 0.1s, opacity 0.1s, box-shadow 0.15s;
        box-shadow: 0 1px 3px rgba(52, 152, 219, 0.3);
      }

      .alloc-btn:hover:not(:disabled) {
        transform: scale(1.04);
        box-shadow: 0 2px 6px rgba(52, 152, 219, 0.5);
      }

      .alloc-btn:disabled {
        opacity: 0.4;
        cursor: not-allowed;
      }

      /* Custom-amount deposit (#559): sits beside the quick buttons, wraps
         below them on narrow widths. */
      .deposit-custom {
        display: flex;
        align-items: stretch;
        gap: 6px;
        margin-inline-start: auto;
        flex: 0 0 auto;
      }
      .deposit-custom input {
        width: 72px;
        min-width: 0;
        padding: 7px 8px;
        border-radius: 8px;
        border: 1px solid var(--divider-color, rgba(0, 0, 0, 0.18));
        background: var(--card-background-color, #fff);
        color: var(--primary-text-color, #111);
        font-size: 0.9rem;
        font-weight: 600;
        text-align: center;
      }
      .deposit-custom input:disabled {
        opacity: 0.4;
        cursor: not-allowed;
      }
      .deposit-custom .alloc-btn.deposit-add {
        flex: 0 0 auto;
        min-width: 0;
      }
      /* Hide the number spinners for a cleaner look */
      .deposit-custom input::-webkit-outer-spin-button,
      .deposit-custom input::-webkit-inner-spin-button {
        -webkit-appearance: none;
        margin: 0;
      }
      .deposit-custom input[type="number"] { -moz-appearance: textfield; }

      .redeem-btn {
        display: inline-flex;
        align-items: center;
        justify-content: center;
        gap: 6px;
        flex: 1 1 auto;
        padding: 9px 18px;
        border-radius: 20px;
        border: none;
        cursor: pointer;
        background: linear-gradient(135deg, #2ecc71, #27ae60);
        color: white;
        font-weight: 700;
        font-size: 0.95rem;
        box-shadow: 0 3px 10px rgba(46, 204, 113, 0.35);
        animation: pulse-green 1.6s ease-in-out infinite;
      }

      .redeem-btn ha-icon {
        --mdc-icon-size: 18px;
      }

      @keyframes pulse-green {
        0%, 100% { box-shadow: 0 3px 10px rgba(46, 204, 113, 0.35); transform: scale(1); }
        50% { box-shadow: 0 3px 18px rgba(46, 204, 113, 0.65); transform: scale(1.02); }
      }

      /* Parent match promise / paid line under a savings jar's bar. */
      .match-note, .rw-match {
        font-size: 0.8rem;
        color: var(--tmd-dim, var(--secondary-text-color));
        margin-top: 6px;
        overflow-wrap: anywhere;
      }
      .match-note.paid, .rw-match.paid {
        color: var(--tmd-good, #2ecc71);
        font-weight: 600;
      }

      .pool-locked-note {
        font-size: 0.72rem;
        color: var(--text-secondary);
        font-style: italic;
        margin-top: 4px;
      }

      .confirm-overlay {
        position: fixed;
        inset: 0;
        background: rgba(0, 0, 0, 0.5);
        display: flex;
        align-items: center;
        justify-content: center;
        z-index: 9999;
      }
      .confirm-dialog {
        background: var(--card-background-color, #fff);
        border-radius: 16px;
        padding: 24px;
        max-width: 320px;
        width: 90%;
        box-shadow: 0 8px 32px rgba(0, 0, 0, 0.3);
        display: flex;
        flex-direction: column;
        gap: 16px;
      }
      .confirm-dialog .dialog-icon {
        display: flex;
        justify-content: center;
        --mdc-icon-size: 48px;
        color: var(--reward-purple);
      }
      .confirm-dialog .dialog-title {
        font-size: 1.15rem;
        font-weight: 600;
        color: var(--primary-text-color);
        text-align: center;
      }
      .confirm-dialog .dialog-body {
        font-size: 0.9rem;
        color: var(--secondary-text-color);
        text-align: center;
        line-height: 1.5;
      }
      .confirm-dialog .dialog-buttons {
        display: flex;
        gap: 10px;
      }
      .confirm-dialog button {
        flex: 1;
        padding: 10px;
        border: none;
        border-radius: 8px;
        font-size: 0.95rem;
        font-weight: 600;
        cursor: pointer;
        transition: transform 0.15s ease, box-shadow 0.15s ease;
      }
      .confirm-dialog button:hover {
        transform: translateY(-1px);
        box-shadow: 0 4px 12px rgba(0, 0, 0, 0.15);
      }
      .confirm-dialog button:active {
        transform: scale(0.97);
      }
      .confirm-dialog .btn-cancel {
        background: var(--secondary-background-color, #f5f5f5);
        color: var(--primary-text-color);
      }
      .confirm-dialog .btn-confirm {
        background: linear-gradient(135deg, var(--reward-purple) 0%, var(--reward-purple-light) 100%);
        color: white;
      }
      .dialog-points-summary {
        background: var(--secondary-background-color, #f5f5f5);
        border-radius: 8px;
        padding: 10px 14px;
        display: flex;
        flex-direction: column;
        gap: 6px;
        font-size: 0.9rem;
        text-align: start;
      }
      .dialog-points-row {
        display: flex;
        justify-content: space-between;
        align-items: center;
        color: var(--primary-text-color);
      }
      .dialog-points-row.cost {
        color: var(--secondary-text-color);
        border-top: 1px solid var(--divider-color, #e0e0e0);
        padding-top: 6px;
      }
      .dialog-points-row.remaining {
        font-weight: 700;
        border-top: 1px solid var(--divider-color, #e0e0e0);
        padding-top: 6px;
        color: var(--reward-purple);
      }
      .points-val {
        display: flex;
        align-items: center;
        gap: 2px;
        font-weight: 600;
      }

      /* ── Designed (playroom / console / cleanpro) — shared .tmd kit comes
         from taskmate-design.js styles(); only card-specific layout below. ── */
      .rw-list { display: flex; flex-direction: column; gap: 11px; }
      /* #604: default is fluid — the list grows to fit every reward. Opt into a
         fixed 360px scroll region with expand_to_fit: false. */
      .rw-list.rw-scroll { max-height: 360px; overflow-y: auto; }
      .rw-jackpot-label { align-self: flex-start; background: var(--tmd-gold); color: #3a2e26;
                          border-color: transparent; font-weight: 800; text-transform: uppercase;
                          letter-spacing: 0.04em; font-size: 10.5px; margin-bottom: 2px; }
      .rw-badges { display: flex; flex-wrap: wrap; gap: 4px; margin-top: 2px; }
      .rw-badge { font-size: 11px; padding: 2px 8px; }
      .rw-badge-all { background: color-mix(in srgb, var(--tmd-good) 16%, transparent);
                      color: var(--tmd-good); border-color: transparent; }
      .rw-tabs { display: flex; gap: 6px; flex-wrap: wrap; margin-bottom: 2px; }
      .rw-sel { background: var(--tmd-surface-2); border: 1px solid var(--tmd-border);
                border-radius: var(--tmd-radius-sm); padding: 9px 12px; flex-wrap: wrap; }
      .rw-sel-name { flex: 1 1 7em; min-width: 0; font-weight: 800; overflow-wrap: anywhere; }
      .rw-card { background: var(--tmd-surface-2); border: 1px solid var(--tmd-border);
                 border-radius: var(--tmd-radius-sm); padding: 13px; display: flex;
                 flex-direction: column; gap: 9px; }
      .rw-card.rw-unavail { opacity: 0.55; }
      .rw-jackpot { border: 2px dashed var(--tmd-accent);
                    background: color-mix(in srgb, var(--tmd-accent) 9%, var(--tmd-surface-2)); }
      .rw-top { align-items: flex-start; }
      .rw-emoji { font-size: 28px; line-height: 1; flex: none; }
      .rw-pic { width: 48px; height: 48px; border-radius: var(--tmd-radius-sm, 10px); object-fit: cover; flex: none; display: block; }
      .rw-info { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 3px; }
      .rw-name { font-weight: 800; font-size: 15px; }
      .rw-desc { font-size: 12px; }
      .rw-reject {
        margin: 2px 0 6px; padding: 4px 8px; border-radius: 8px;
        font-size: 12px; font-weight: 700; line-height: 1.3;
        white-space: normal; overflow-wrap: anywhere;
        background: color-mix(in srgb, var(--tmd-bad, #e74c3c) 14%, transparent); color: var(--tmd-bad, #e74c3c);
      }
      .rw-avail { align-self: flex-start; font-size: 11px; }
      .rw-avail-warn { background: color-mix(in srgb, var(--tmd-warn) 16%, transparent);
                       color: var(--tmd-warn); }
      .rw-avail-bad { background: color-mix(in srgb, var(--tmd-bad) 16%, transparent);
                      color: var(--tmd-bad); }
      .rw-cost { flex: none; align-self: flex-start; background: var(--tmd-gold);
                 color: #3a2e26; border-color: transparent; font-weight: 800; }
      .rw-pool-bar { height: 14px; display: flex; gap: 0; padding: 0; }
      .rw-pool-bar > i { border-radius: 0; }
      .rw-pool-foot { flex-wrap: wrap; gap: 6px; }
      .rw-contrib { gap: 5px; font-size: 11px; }
      /* Wrap the deposit controls under the status on a narrow card rather
         than squeezing "0 / 50" into a one-word column. */
      .rw-foot { gap: 8px; flex-wrap: wrap; }
      .rw-status { font-size: 12px; white-space: nowrap; }
      .rw-status-good { color: var(--tmd-good); font-weight: 800; }

      /* Points loans: one set of rules for the classic and the designed card. */
      .tm-loan-btn {
        margin-top: 6px; padding: 5px 10px; border-radius: 999px; cursor: pointer;
        font: inherit; font-size: 0.78rem; font-weight: 700; line-height: 1.2;
        border: 1px solid #8e44ad; background: transparent; color: #8e44ad;
        align-self: flex-start;
      }
      .tm-loan-btn.solid { background: #8e44ad; color: #fff; }
      .tm-loan-btn.plain { border-color: var(--tmd-border, var(--divider-color, #ccc)); color: inherit; }
      .tm-loan-btn:disabled { opacity: 0.5; cursor: default; }
      .tm-loan-ask {
        margin-top: 6px; padding: 8px 10px; border-radius: 10px;
        border: 1px solid #8e44ad; font-size: 0.8rem; line-height: 1.35;
        white-space: normal; overflow-wrap: anywhere;
      }
      .tm-loan-ask b { display: block; }
      .tm-loan-ask .tm-loan-acts { display: flex; gap: 8px; flex-wrap: wrap; }
      .tm-loan-strip {
        margin: 8px 16px 0; padding: 8px 12px; border-radius: 10px;
        font-size: 0.82rem; line-height: 1.35; overflow-wrap: anywhere;
        border: 1px solid var(--tmd-border, var(--divider-color, #ddd));
        background: var(--tmd-surface-2, var(--secondary-background-color, #f5f5f5));
        color: var(--tmd-text, var(--primary-text-color));
      }
      .tmd .tm-loan-strip { margin: 0 0 10px; }
      .tm-loan-strip .tm-loan-head { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; font-weight: 700; }
      .tm-loan-strip .tm-loan-tag {
        padding: 1px 8px; border-radius: 999px; font-size: 0.72rem; font-weight: 700;
        background: #f39c12; color: #3a2e26;
      }
      .tm-loan-strip .tm-loan-bar {
        height: 6px; margin-top: 6px; border-radius: 999px; overflow: hidden;
        background: var(--tmd-border, var(--divider-color, #ddd));
      }
      .tm-loan-strip .tm-loan-bar > i { display: block; height: 100%; background: #8e44ad; }
      .tm-loan-strip .tm-loan-last { margin-top: 4px; opacity: 0.8; font-size: 0.76rem; }
      .rw-pool-btns { gap: 6px; flex-wrap: wrap; align-items: center; }
      .rw-pool-btns .deposit-custom { margin-inline-start: auto; gap: 6px; }
      .rw-deposit-input {
        width: 70px;
        min-width: 0;
        padding: 7px 8px;
        border-radius: var(--tmd-radius-sm);
        border: 1px solid var(--tmd-border);
        background: var(--tmd-surface);
        color: var(--tmd-text);
        font-size: 13px;
        font-weight: 700;
        text-align: center;
      }
      .rw-deposit-input:disabled { opacity: 0.4; cursor: not-allowed; }
      .rw-deposit-input::-webkit-outer-spin-button,
      .rw-deposit-input::-webkit-inner-spin-button { -webkit-appearance: none; margin: 0; }
      .rw-deposit-input[type="number"] { -moz-appearance: textfield; }
    `;
    const tokens = window.__taskmate_design && window.__taskmate_design.styles
      ? window.__taskmate_design.styles() : null;
    return tokens ? [tokens, base] : base;
  }

  setConfig(config) {
    if (!config.entity) {
      throw new Error(this._t('rewards.error.entity_required'));
    }
    this.config = {
      title: null,
      child_id: null, // Optional: filter rewards for a specific child
      show_child_badges: true, // Show which children can claim each reward
      enable_pool_mode: false, // v3.0: "savings jar" allocation mode (opt-in per card)
      expand_to_fit: true, // #604: grow the card to fit all rewards (designed styles). false = fixed 360px scroll.
      deposit_amounts: [1, 5, 10], // #559: quick-deposit button amounts for pool/jackpot rewards
      header_color: '#e67e22',
      ...config,
    };
    // Dashboards saved before #1010 stored the English default title; treat it
    // as unset so the translated default is shown instead.
    if (this.config.title === "Rewards") this.config.title = "";
  }

  getCardSize() {
    return 3;
  }

  static async getConfigElement() {
    // The editor ships as its own module so dashboards never parse it.
    await Promise.all([
      import(`./editors/taskmate-rewards-card-editor.js${new URL(import.meta.url).search}`),
      window.__taskmate_loadTranslations?.(null, ["editor"]),
    ]);
    return document.createElement("taskmate-rewards-card-editor");
  }

  static getStubConfig() {
    return {
      entity: "sensor.taskmate_overview",
      child_id: null,
      show_child_badges: true,
      enable_pool_mode: false,
    };
  }

  willUpdate() {
    // #547: when the card isn't pinned to a child via config.child_id, default the
    // in-card selection to the first child so the claim button renders (and the
    // child tabs have a selection). Without this, childId stays null and no claim
    // button is ever shown, making rewards impossible to claim.
    // Adult profiles (#1071): the default is the first family child, and a
    // selection that's no longer listed (show_adults switched off) moves back.
    if (this.hass && this.config && !this.config.child_id) {
      const attrs = (window.__taskmate_attrs && window.__taskmate_attrs(this.hass, this.config.entity))
        || this.hass.states?.[this.config.entity]?.attributes || {};
      const kids = this._family(attrs.children || []);
      if (kids.length && !kids.some((c) => c.id === this._selectedChildId)) this._selectedChildId = kids[0].id;
    }
  }

  // The children a family-wide view lists (#1061/#1071): adults only with
  // show_adults, and everyone when the card is pinned to a child_id.
  _family(children) {
    return (window.__taskmate_family_children ? window.__taskmate_family_children(children, this.config) : children);
  }

  /**
   * Who a reward row lists (#1071). Non-jackpot rewards and the child badges
   * follow the family filter. A jackpot's breakdown does too, except that an
   * adult who has put points into it stays listed — dropping them would leave
   * the segments and the total not adding up.
   */
  _rewardPeople(reward, children) {
    const assignedTo = reward.assigned_to || [];
    const family = this._family(children);
    const assigned = (c) => assignedTo.length === 0 || assignedTo.includes(c.id);
    const relevantChildren = family.filter(assigned);
    const listed = new Set(family.map((c) => c.id));
    const hidden = new Set(children.filter((c) => !listed.has(c.id)).map((c) => c.id));
    const allocations = reward.pool_allocations || {};
    const contributors = relevantChildren.concat(
      children.filter((c) => hidden.has(c.id) && assigned(c) && (allocations[c.id] || 0) !== 0)
    );
    return {
      relevantChildren,
      contributors,
      badgeIds: assignedTo.filter((cid) => !hidden.has(cid)),
    };
  }

  // The rewards the card lists: those open to everyone plus those assigned to
  // the pinned child, or to the selected tab when nothing is pinned (#1074).
  // Without the tab filter a child was offered a sibling's reward to claim.
  _rewardsFor(allRewards) {
    const childId = this.config.child_id || this._selectedChildId;
    if (!childId) return allRewards;
    return allRewards.filter((reward) => {
      const assignedTo = reward.assigned_to || [];
      return assignedTo.length === 0 || assignedTo.includes(childId);
    });
  }

  _selectChild(id) {
    this._selectedChildId = id;
  }

  // Classic child picker — shown only when no child_id is pinned and 2+ children.
  _renderChildTabs(children) {
    if (this.config.child_id || children.length <= 1) return html``;
    const activeId = this._selectedChildId || children[0]?.id;
    return html`
      <div class="child-tabs">
        ${children.map((c) => html`
          <div class="child-tab ${activeId === c.id ? 'selected' : ''}"
               @click=${() => this._selectChild(c.id)}>
            ${this._avatarGlyph(c, "mdi:account-circle", "tm-face-chip")}
            ${c.name}
          </div>
        `)}
      </div>
    `;
  }

  // Designed-style child picker (reuses the .btn sm button styling).
  _designChildTabs(children) {
    if (this.config.child_id || children.length <= 1) return html``;
    const activeId = this._selectedChildId || children[0]?.id;
    return html`
      <div class="row rw-tabs">
        ${children.map((c) => html`
          <button class="btn sm ${activeId === c.id ? 'good' : 'ghost'}"
                  @click=${() => this._selectChild(c.id)}>${c.name}</button>
        `)}
      </div>
    `;
  }

  render() {
    if (!this.hass || !this.config) {
      return html``;
    }

    const design = window.__taskmate_design
      ? window.__taskmate_design.apply(this, this.hass, this.config, this.config.entity, "#e67e22")
      : "classic";
    if (design !== "classic") return this._renderDesigned(design);

    const entity = this.hass.states[this.config.entity];

    if (!entity) {
      return html`
        <ha-card>
          <div class="error-state">
            <ha-icon icon="mdi:alert-circle"></ha-icon>
            <div>${this._t('common.entity_not_found', { entity: this.config.entity })}</div>
          </div>
        </ha-card>
      `;
    }

    const attrs = (window.__taskmate_attrs && window.__taskmate_attrs(this.hass, this.config.entity)) || entity.attributes || {};
    const allRewards = attrs.rewards || [];
    const children = attrs.children || [];
    const pointsIcon = attrs.points_icon || "mdi:star";
    const pointsName = attrs.points_name || this._t("common.stars");

    const rewards = this._rewardsFor(allRewards);

    // Sort rewards: jackpot first, then by calculated cost ascending within each
    // group — unless a parent has set an order in the panel (rewards_ordered),
    // which the list already comes in.
    const sortedRewards = attrs.rewards_ordered ? [...rewards] : [...rewards].sort((a, b) => {
      // Jackpot rewards come first
      if (a.is_jackpot && !b.is_jackpot) return -1;
      if (!a.is_jackpot && b.is_jackpot) return 1;
      // Within same type, sort by calculated cost ascending
      const aCost = this._getDisplayCost(a);
      const bCost = this._getDisplayCost(b);
      return aCost - bCost;
    });

    // Create a map of child IDs to names for badge display
    const childMap = {};
    children.forEach((child) => {
      childMap[child.id] = child.name;
    });

    // Card-level override: when true, every reward on this card is treated as a pool reward.
    // Otherwise each reward decides for itself via reward.pool_enabled.
    const cardForcesPool = this.config.enable_pool_mode === true;
    const activeChildId = this.config.child_id || this._selectedChildId;
    const activeChild = activeChildId ? children.find((c) => c.id === activeChildId) : null;
    // Show the spendable banner when any visible reward is in pool mode
    const anyPoolReward = sortedRewards.some(
      (r) => cardForcesPool || r.pool_enabled === true || r.is_jackpot
    );

    return html`
      <ha-card>
        <style>:host { --taskmate-header-bg: ${_safeColor(this.config.header_color, '#e67e22')}; }</style>
        <div class="card-header">
          <div class="header-content">
            <ha-icon class="header-icon" icon="mdi:gift-outline"></ha-icon>
            <span class="header-title">${this.config.title || this._t('rewards.default_title')}</span>
          </div>
          ${rewards.length > 0
            ? html`<span class="reward-count">${rewards.length === 1 ? this._t('rewards.reward_count_singular', { count: rewards.length }) : this._t('rewards.reward_count_plural', { count: rewards.length })}</span>`
            : ""}
        </div>

        ${this._renderChildTabs(this._family(children))}

        ${anyPoolReward && activeChild ? this._renderSpendableBanner(activeChild, pointsIcon, pointsName) : ''}
        ${this._renderLoanStrip(activeChild, pointsName)}

        <div class="card-content">
          ${sortedRewards.length === 0
            ? this._renderEmptyState()
            : sortedRewards.map((reward) => this._renderRewardRow(reward, pointsIcon, pointsName, childMap, children))}
        </div>
      </ha-card>

      ${this._renderConfirmDialog(pointsIcon, pointsName)}
    `;
  }

  _renderSpendableBanner(child, pointsIcon, pointsName) {
    const spendable = typeof child.spendable_balance === 'number' ? child.spendable_balance : (child.points || 0);
    const gross = child.points || 0;
    // Only show "/ gross" when points are reserved by a pending claim.
    const detail = spendable !== gross
      ? html`<span class="spendable-of">/ ${__tmNum(this.hass, gross)} ${pointsName}</span>`
      : html`<span class="spendable-of">${pointsName}</span>`;
    return html`
      <div class="spendable-banner">
        <ha-icon icon="${pointsIcon}"></ha-icon>
        <span class="spendable-label">${this._t('rewards.spendable_balance')}</span>
        <span class="spendable-value">
          ${spendable !== gross && this.getAttribute("dir") === "rtl"
            // "12 / 40" spans two elements, so isolate it with markup (#995).
            ? html`<bdi dir="ltr">${__tmNum(this.hass, spendable)} ${detail}</bdi>`
            : html`${__tmNum(this.hass, spendable)} ${detail}`}
        </span>
      </div>
    `;
  }

  _renderEmptyState() {
    return html`
      <div class="empty-state">
        <ha-icon icon="mdi:gift-off-outline"></ha-icon>
        <div class="message">${this._t('rewards.empty_title')}</div>
        <div class="submessage">${this._t('rewards.empty_subtitle')}</div>
      </div>
    `;
  }

  _renderRewardRow(reward, pointsIcon, pointsName, childMap, children) {
    const rewardIcon = reward.icon || "mdi:gift";
    const hasDescription = reward.description && reward.description.trim().length > 0;
    const assignedTo = reward.assigned_to || [];
    const showChildBadges = this.config.show_child_badges !== false;
    const isJackpot = reward.is_jackpot || false;
    // Pool mode is enabled per-reward (reward.pool_enabled) OR forced on via card config.
    const cardForcesPool = this.config.enable_pool_mode === true;
    // Jackpot rewards are always pool-mode (#552): everyone deposits into the
    // shared jar and it's redeemed when full. Combined points only work via the
    // pool, so jackpots never show the single-child claim button.
    const enablePoolMode = cardForcesPool || reward.pool_enabled === true || isJackpot;
    // All costs are static — just use reward.cost
    const displayCost = this._getDisplayCost(reward);

    // Get relevant children for this reward (family-filtered, #1071)
    const { relevantChildren, contributors, badgeIds } = this._rewardPeople(reward, children);

    // Determine active child context
    const childId = this.config?.child_id || this._selectedChildId;
    const relevantChild = childId
      ? children.find(c => c.id === childId)
      : relevantChildren[0];

    // Pool allocations for this reward (v3.0). Falls back to empty dict in wallet mode.
    const poolAllocations = reward.pool_allocations || {};
    const jackpotPoolTotal = typeof reward.jackpot_pool_total === 'number' ? reward.jackpot_pool_total : 0;

    // Calculate progress
    let currentStars = 0;
    let childContributions = [];

    if (isJackpot) {
      contributors.forEach((child, index) => {
        // In pool mode, show allocated points only; in wallet mode show wallet points
        const points = enablePoolMode
          ? (poolAllocations[child.id] || 0)
          : (child.points || 0);

        currentStars += points;
        childContributions.push({
          name: child.name,
          points: points,
          colorIndex: index % 6,
        });
      });
    } else {
      if (enablePoolMode) {
        // Pool mode: show this child's allocation for this reward
        currentStars = childId ? (poolAllocations[childId] || 0) : 0;
      } else {
        // The pinned or selected child, so switching tabs moves the bar (#1068)
        currentStars = relevantChild ? this._walletBalance(relevantChild) : 0;
      }
    }

    const percentage = displayCost > 0 ? Math.min((currentStars / displayCost) * 100, 100) : 0;

    // Pending claim check
    const pcAttrs = (window.__taskmate_attrs && window.__taskmate_attrs(this.hass, this.config?.entity)) || this.hass?.states?.[this.config?.entity]?.attributes || {};
    // Always a list, even if the attribute arrives as something else (#834).
    const pendingClaims = tmClaimList(pcAttrs.pending_reward_claims);
    // A jackpot is one shared pool redeemed once per funding cycle, so a claim
    // from any contributor puts the reward into "awaiting approval" for every
    // child — not just the one who tapped Redeem (#873).
    const hasPendingClaim = pendingClaims.some(c =>
      c.reward_id === reward.id && (isJackpot || !childId || c.child_id === childId)
    );

    // Pool mode affordability / redeem state
    const spendable = relevantChild
      ? (typeof relevantChild.spendable_balance === 'number'
          ? relevantChild.spendable_balance
          : (relevantChild.points || 0) - (relevantChild.committed_points || 0))
      : 0;
    const poolFull = enablePoolMode && (
      isJackpot ? jackpotPoolTotal >= displayCost : currentStars >= displayCost
    );
    // Grey the pool icon until the pool is full. Jackpot funding is shared, so
    // it applies with or without a child; a savings jar needs a child in context.
    const poolNotReady = enablePoolMode && !poolFull && (isJackpot || !!childId);

    // Wallet mode: affordability based on gross − committed
    const committedPoints = relevantChild?.committed_points || 0;
    const availablePoints = (relevantChild?.points || 0) - committedPoints;
    const canAfford = relevantChild && availablePoints >= displayCost;
    const isLoading = this._loading[reward.id];
    const isAllocLoading = this._loading[`${reward.id}_alloc`];
    // Per-child limit: the day this child may have it again, when they've hit it.
    const limitNext = this._limitNext(reward, childId);
    const pic = this._rewardPic(reward);

    // Availability (quantity / expiration / time lock)
    const isSoldOut = reward.is_sold_out === true;
    const isExpired = reward.is_expired === true;
    const isUnavailable = isSoldOut || isExpired;
    const isTimeLocked = reward.is_time_locked === true;
    // An empty mystery box cannot be opened; the row says why.
    const mysteryEmpty = !!(reward.mystery && reward.mystery.empty === true);
    const canClaimNow = !isUnavailable && !isTimeLocked && !mysteryEmpty;
    const daysUntilExpiry = (typeof reward.days_until_expiry === 'number')
      ? reward.days_until_expiry
      : null;
    const availabilityBadge = this._renderAvailabilityBadge(reward, isSoldOut, isExpired, daysUntilExpiry);

    // Pool-mode controls render below the progress bar (full width) rather than
    // in the right column, so the progress bar keeps its full width.
    const showPoolControls = enablePoolMode && childId && !hasPendingClaim && !isUnavailable;

    return html`
      <div class="reward-row ${isJackpot ? 'jackpot' : ''} ${hasPendingClaim ? 'pending-approval' : ''} ${enablePoolMode ? 'pool-mode' : ''} ${isUnavailable || isTimeLocked ? 'unavailable' : ''}">
        <div class="cost-badge">
          <ha-icon icon="${pointsIcon}"></ha-icon>
          <span class="cost-value">${__tmNum(this.hass, displayCost)}</span>
          <span class="cost-label">${pointsName}</span>
        </div>
        <div class="reward-details">
          ${isJackpot ? html`<div class="jackpot-label"><span>&#127920;</span> ${this._t('rewards.jackpot')}</div>` : ''}
          ${pic ? html`<img class="reward-pic" src="${pic}" alt="">` : ''}
          <div class="reward-name">${reward.name}</div>
          ${availabilityBadge}
          ${hasDescription
            ? html`<div class="reward-description">${reward.description}</div>`
            : ""}
          ${this._renderMystery(reward, childId, pointsIcon)}

          ${isJackpot
            ? this._renderJackpotProgress(reward, childContributions, currentStars, pointsIcon, displayCost)
            : this._renderRegularProgress(currentStars, displayCost, percentage, pointsIcon)}

          ${enablePoolMode && !isUnavailable ? this._renderMatchNote(reward, childId, currentStars, 'match-note') : ''}

          ${showPoolControls
            ? this._renderPoolControls(reward, relevantChild, spendable, poolFull, isAllocLoading, isLoading)
            : ''}

          ${hasPendingClaim ? html`
            <div class="pending-label">
              <ha-icon icon="mdi:clock-outline"></ha-icon>
              ${this._t('rewards.awaiting_approval')}
            </div>
          ` : limitNext ? html`
            <div class="limit-label">
              <ha-icon icon="mdi:calendar-clock"></ha-icon>
              ${this._t('rewards.limit_again', { day: this._dayLabel(limitNext) })}
            </div>
          ` : this._renderRejectNote(reward, childId ? relevantChild : null, 'reject-note')}

          ${this._renderBorrow(reward, relevantChild, pointsName, this._loanShort({
            child: childId ? relevantChild : null,
            reward,
            available: availablePoints,
            eligible: !enablePoolMode && !hasPendingClaim && canClaimNow && !limitNext,
          }))}

          ${showChildBadges && !isJackpot
            ? html`
                <div class="assigned-children">
                  ${assignedTo.length === 0
                    ? html`<span class="child-badge all-children">${this._t('rewards.all_children')}</span>`
                    : badgeIds.map(
                        (cid) =>
                          html`<span class="child-badge">${childMap[cid] || cid}</span>`
                      )}
                </div>
              `
            : ""}
        </div>
        <div class="reward-right-col">
          ${!enablePoolMode && !hasPendingClaim && childId && canClaimNow ? html`
            <button
              class="claim-btn ${!canAfford || limitNext ? 'cant-afford' : ''}"
              ?disabled="${!canAfford || isLoading || !!limitNext}"
              @click="${(e) => { e.stopPropagation(); this._promptClaim(reward, relevantChild); }}"
              title="${limitNext ? this._t('rewards.limit_again', { day: this._dayLabel(limitNext) }) : canAfford ? this._t(reward.mystery ? 'rewards.mystery_open' : 'rewards.claim_reward') : this._t('rewards.not_enough_points')}"
            >
              <ha-icon icon="${isLoading ? 'mdi:loading' : rewardIcon}"></ha-icon>
            </button>
          ` : html`
            <div class="reward-icon-container ${poolNotReady ? 'not-ready' : ''}" title="${mysteryEmpty ? this._t('rewards.mystery_empty') : isTimeLocked ? this._timeLockLabel(reward) : (isUnavailable ? this._t('rewards.unavailable_hint') : (poolNotReady ? this._t('rewards.not_enough_points') : ''))}">
              <ha-icon icon="${rewardIcon}"></ha-icon>
            </div>
          `}
        </div>
      </div>
    `;
  }

  /**
   * Reject reasons (#976): why a parent turned down this child's last claim.
   * Only with a child in context — the reason is personal. Called from the
   * classic row AND _designRewardRow, so every design shows it.
   */
  _renderRejectNote(reward, child, cls) {
    const rej = ((child && child.rejections) || []).find(r => r.kind === "reward" && r.id === reward.id);
    if (!rej || !rej.reason) return '';
    return html`<div class="${cls}" role="note">↩️ ${this._t('rewards.rejected_note', { reason: rej.reason })}</div>`;
  }

  /** "Available Fri, Sat · 18:00–21:00" for a time-locked reward (#857). */
  _timeLockLabel(reward) {
    const summary = window.__taskmate_time_lock_label
      ? window.__taskmate_time_lock_label(reward.time_lock, (k, pr) => this._t(k, pr))
      : '';
    return summary ? this._t('rewards.available_when', { window: summary }) : this._t('rewards.locked_now');
  }

  _renderAvailabilityBadge(reward, isSoldOut, isExpired, daysUntilExpiry) {
    if (isExpired) {
      return html`<div class="availability-badge badge-expired">${this._t('rewards.expired')}</div>`;
    }
    if (isSoldOut) {
      return html`<div class="availability-badge badge-sold-out">${this._t('rewards.sold_out')}</div>`;
    }
    if (reward.is_time_locked === true) {
      return html`<div class="availability-badge badge-time-locked">
        <ha-icon icon="mdi:clock-outline"></ha-icon>${this._timeLockLabel(reward)}
      </div>`;
    }
    const badges = [];
    if (typeof reward.quantity === 'number' && reward.quantity > 0 && reward.quantity <= 3) {
      badges.push(html`<div class="availability-badge badge-low-stock">${this._t('rewards.only_n_left', { count: reward.quantity })}</div>`);
    }
    if (typeof daysUntilExpiry === 'number' && daysUntilExpiry >= 0 && daysUntilExpiry <= 7) {
      const label = daysUntilExpiry === 0
        ? this._t('rewards.expires_today')
        : (daysUntilExpiry === 1
            ? this._t('rewards.expires_in_days', { count: daysUntilExpiry })
            : this._t('rewards.expires_in_days_plural', { count: daysUntilExpiry }));
      badges.push(html`<div class="availability-badge badge-expiring-soon">${label}</div>`);
    }
    if (badges.length === 0) return '';
    return html`<div class="availability-badges">${badges}</div>`;
  }

  /**
   * Parent match on a savings jar: "reach X and your parents add +Y", then
   * "your parents added +Y" once it is in the jar. A one-off top-up INTO the
   * jar — the reward's cost is fixed and is not touched by it. Called from
   * the classic row AND _designRewardRow, so every design shows it. Only for
   * a child's own jar with a child in context; a jar already at or past the
   * mark when the match was set no longer earns it, so it shows nothing.
   */
  _renderMatchNote(reward, childId, inJar, cls) {
    if (!childId || reward.is_jackpot) return '';
    const paid = Number((reward.pool_matched || {})[childId]) || 0;
    if (paid > 0) {
      return html`<div class="${cls} paid" role="note">🤝 ${this._t('rewards.match_paid', { points: __tmNum(this.hass, paid) })}</div>`;
    }
    const m = reward.match;
    const at = Number(m && m.at) || 0;
    const points = Number(m && m.points) || 0;
    if (!(at > 0 && points > 0) || inJar >= at) return '';
    return html`<div class="${cls}" role="note">🤝 ${this._t('rewards.match_promise', { mark: __tmNum(this.hass, at), points: __tmNum(this.hass, points) })}</div>`;
  }

  _renderPoolControls(reward, child, spendable, poolFull, isAllocLoading, isRedeemLoading) {
    if (poolFull) {
      return html`
        <div class="pool-controls pool-controls-redeem">
          <button
            class="redeem-btn"
            ?disabled="${isRedeemLoading}"
            @click="${(e) => { e.stopPropagation(); this._handleRedeem(reward, child); }}"
            title="${this._t('rewards.redeem')}"
          >
            <ha-icon icon="${isRedeemLoading ? 'mdi:loading' : 'mdi:check-circle'}"></ha-icon>
            ${this._t('rewards.redeem')}
          </button>
        </div>
      `;
    }
    const amounts = this._quickDepositAmounts();
    return html`
      <div class="pool-controls">
        ${amounts.map((amt) => {
          const disabled = !child || spendable < amt || isAllocLoading;
          const tooltip = this._depositTooltip({ child, spendable, amt, isAllocLoading });
          return html`
            <button
              class="alloc-btn"
              ?disabled="${disabled}"
              @click="${(e) => { e.stopPropagation(); this._handleAllocate(reward, child, amt); }}"
              title="${tooltip}"
              aria-label="${tooltip}"
            >+${__tmNum(this.hass, amt)}</button>
          `;
        })}
        ${this._renderCustomDeposit(reward, child, spendable, isAllocLoading)}
      </div>
    `;
  }

  _depositTooltip({ child, spendable, amt, isAllocLoading }) {
    if (isAllocLoading) return this._t('rewards.deposit_disabled_loading');
    if (!child) return this._t('rewards.deposit_disabled_no_child');
    if (spendable < amt) {
      return this._t('rewards.deposit_disabled_insufficient', { spendable: __tmNum(this.hass, spendable) });
    }
    return this._t('rewards.deposit_points', { amount: __tmNum(this.hass, amt) });
  }

  /**
   * Quick-deposit button amounts from config.deposit_amounts (#559). Sanitised
   * to positive integers (deduped, order preserved); falls back to [1, 5, 10]
   * when unset or invalid so existing cards are unaffected.
   */
  _quickDepositAmounts() {
    const raw = this.config && this.config.deposit_amounts;
    if (Array.isArray(raw)) {
      const cleaned = [];
      for (const v of raw) {
        const n = Math.floor(Number(v));
        if (Number.isFinite(n) && n >= 1 && !cleaned.includes(n)) cleaned.push(n);
      }
      if (cleaned.length) return cleaned;
    }
    return [1, 5, 10];
  }

  /**
   * Deposit a typed custom amount (#559). The <input> is uncontrolled — we read
   * it from the DOM on submit so keystrokes don't trigger re-renders (which
   * would steal focus). The backend silently caps the amount to the child's
   * spendable balance and the pool's remaining room.
   */
  _handleCustomDeposit(reward, child, e) {
    const wrap = e.target.closest(".deposit-custom");
    const input = wrap && wrap.querySelector("input");
    if (!input) return;
    const amount = Math.floor(Number(input.value));
    if (!Number.isFinite(amount) || amount < 1) return;
    input.value = "";
    this._handleAllocate(reward, child, amount);
  }

  /**
   * The "type any amount + Add" control shown beside the quick-deposit buttons.
   * Shared by the classic and designed layouts; `cls` carries layout-specific
   * button/input classes so each matches its surrounding style.
   */
  _renderCustomDeposit(reward, child, spendable, isAllocLoading, cls = {}) {
    if (!child) return "";
    const disabled = spendable < 1 || isAllocLoading;
    const inputCls = cls.input || "";
    const btnCls = cls.button || "alloc-btn";
    const submit = (e) => { e.stopPropagation(); this._handleCustomDeposit(reward, child, e); };
    return html`
      <span class="deposit-custom">
        <input
          type="number" min="1" inputmode="numeric"
          class="${inputCls}"
          placeholder="${this._t('rewards.deposit_custom_placeholder')}"
          aria-label="${this._t('rewards.deposit_custom_label')}"
          ?disabled="${disabled}"
          @click="${(e) => e.stopPropagation()}"
          @keydown="${(e) => { if (e.key === 'Enter') { e.preventDefault(); submit(e); } }}"
        >
        <button
          class="${btnCls} deposit-add"
          ?disabled="${disabled}"
          @click="${submit}"
          title="${this._t('rewards.deposit_custom_add')}"
        >${this._t('rewards.deposit_custom_add')}</button>
      </span>
    `;
  }

  _promptClaim(reward, child) {
    if (!child || !reward) return;
    this._giftTo = "";
    this._pendingClaim = { ...reward, _child: child };
  }

  _cancelClaim() {
    this._pendingClaim = null;
  }

  async _confirmClaim() {
    const pending = this._pendingClaim;
    if (!pending) return;
    const child = pending._child;
    const recipient = this._giftTo || "";
    this._pendingClaim = null;
    return this._handleClaim(pending, child, recipient);
  }

  // ── Reward extras ───────────────────────────────────────────────────────

  /** A picture uploaded through TaskMate's own image endpoint, else "". */
  _rewardPic(reward) {
    const u = reward && reward.image_url;
    return typeof u === "string" && u.startsWith("/api/taskmate/image/") ? u : "";
  }

  /** Per-child limit: the ISO day this child may claim again, or null. */
  _limitNext(reward, childId) {
    return (childId && reward && reward.limit_reached && reward.limit_reached[childId]) || null;
  }

  /** "Monday" within the week, else "12 Nov". */
  _dayLabel(iso) {
    const d = new Date(`${iso}T12:00:00`);
    if (isNaN(d)) return String(iso || "");
    const days = Math.round((d - new Date().setHours(12, 0, 0, 0)) / 86400000);
    return days >= 0 && days <= 6
      ? d.toLocaleDateString(...__tmDateArgs(this.hass, { weekday: "long" }))
      : d.toLocaleDateString(...__tmDateArgs(this.hass, { day: "numeric", month: "short" }));
  }

  /**
   * Mystery box state for a reward row, or null for an ordinary reward.
   * The draw is made by Home Assistant when the claim is made; the card only
   * shows what the rewards sensor says. `won` is the prize on this child's
   * waiting claim, `prizes` is only there when the parent chose to show it.
   */
  _mysteryInfo(reward, childId) {
    const m = reward && reward.mystery;
    if (!m || typeof m !== "object") return null;
    const attrs = (window.__taskmate_attrs && window.__taskmate_attrs(this.hass, this.config?.entity))
      || this.hass?.states?.[this.config?.entity]?.attributes || {};
    const claim = childId
      ? tmClaimList(attrs.pending_reward_claims).find((c) =>
          c.reward_id === reward.id && c.child_id === childId && c.prize && c.prize.name)
      : null;
    return {
      empty: m.empty === true,
      count: Number(m.count) || 0,
      prizes: Array.isArray(m.prizes) ? m.prizes : [],
      won: claim ? claim.prize : null,
    };
  }

  /** Called from the classic row AND _designRewardRow, so every design shows it. */
  _renderMystery(reward, childId, pointsIcon) {
    const m = this._mysteryInfo(reward, childId);
    if (!m) return '';
    const tier = (t) => (t === 'very_rare' || t === 'rare' ? t : 'common');
    const pts = (n) => (Number(n) > 0
      ? html`<span class="tm-myst-pts">+${__tmNum(this.hass, Number(n))} <ha-icon icon="${pointsIcon}"></ha-icon></span>`
      : '');
    return html`
      <div class="tm-myst">
        <div class="tm-myst-label">📦 ${this._t('rewards.mystery_label')}</div>
        ${m.won ? html`<div class="tm-myst-won" role="status">🎉 ${this._t('rewards.mystery_won', { prize: m.won.name })} ${pts(m.won.points)}</div>` : ''}
        ${m.empty
          ? html`<div class="tm-myst-empty" role="note">${this._t('rewards.mystery_empty')}</div>`
          : m.prizes.length
            ? html`<ul class="tm-myst-list">${m.prizes.map((p) => html`
                <li><span class="tm-myst-name">${p.name}</span>${pts(p.points)}<span class="tm-myst-tier tm-myst-${tier(p.tier)}">${this._t(`rewards.mystery_${tier(p.tier)}`)}</span></li>`)}</ul>`
            : html`<div class="tm-myst-count">${this._t('rewards.mystery_count', { count: m.count })}</div>`}
      </div>`;
  }

  /** Brothers and sisters this reward may be bought for, when gifting is on. */
  _giftTargets(reward, buyer) {
    const attrs = (window.__taskmate_attrs && window.__taskmate_attrs(this.hass, this.config?.entity))
      || this.hass?.states?.[this.config?.entity]?.attributes || {};
    if (attrs.reward_gifting !== true || !reward || !buyer) return [];
    // A mystery box is opened by the child who pays for it.
    if (reward.is_jackpot || reward.pool_enabled || reward.streak_freeze || reward.mystery || this.config.enable_pool_mode === true) return [];
    const assigned = reward.assigned_to || [];
    return this._family(attrs.children || []).filter((c) =>
      c.id !== buyer.id && !c.is_adult && (assigned.length === 0 || assigned.includes(c.id)) && !this._limitNext(reward, c.id));
  }

  /** "Who is it for?" — Me, or a sibling (the buyer still pays). */
  _renderGiftPicker() {
    const r = this._pendingClaim;
    const targets = r ? this._giftTargets(r, r._child) : [];
    if (!targets.length) return '';
    const pick = (id) => { this._giftTo = id; this.requestUpdate(); };
    return html`
      <div class="gift-picker" role="radiogroup" aria-label="${this._t('rewards.gift_who')}">
        <div class="gift-picker-title">${this._t('rewards.gift_who')}</div>
        <div class="gift-picker-opts">
          <button type="button" class="gift-opt ${!this._giftTo ? 'on' : ''}" role="radio" aria-checked="${!this._giftTo}"
            @click="${() => pick('')}">${this._t('rewards.gift_me')}</button>
          ${targets.map((c) => html`<button type="button" class="gift-opt ${this._giftTo === c.id ? 'on' : ''}" role="radio"
            aria-checked="${this._giftTo === c.id}" @click="${() => pick(c.id)}">🎁 ${c.name}</button>`)}
        </div>
      </div>`;
  }

  async _handleClaim(reward, child, recipientId = "") {
    if (!child || !reward) return;
    if (this._loading[reward.id]) return;
    this._loading = { ...this._loading, [reward.id]: true };
    this.requestUpdate();
    try {
      // Prefer pressing the per-child/per-reward button entity so HA
      // state-trigger automations on button.taskmate_<child>_claim_<reward>
      // fire. Falls back to the service call if the entity isn't registered.
      const buttonEntityId = !recipientId && window.__taskmate_find_button
        && window.__taskmate_find_button(this.hass, child.id, "claim", reward.id);
      if (buttonEntityId) {
        await this.hass.callService("button", "press", { entity_id: buttonEntityId });
      } else {
        // A gift for a sibling goes through the service: the button is the child's own claim.
        await this.hass.callService("taskmate", "claim_reward", {
          reward_id: reward.id,
          child_id: child.id,
          ...(recipientId ? { recipient_id: recipientId } : {}),
        });
      }
    } catch (e) {
      console.error("Failed to claim reward:", e);
      if (this.hass && this.hass.callService) {
        this.hass.callService("persistent_notification", "create", {
          title: this._t('approvals.error_title'),
          message: this._t('approvals.error_failed', {
            message: this._errText(e) || String(e),
          }),
          notification_id: `taskmate_reward_claim_${reward.id}`,
        });
      }
    } finally {
      this._loading = { ...this._loading, [reward.id]: false };
      this.requestUpdate();
    }
  }

  // ---- points loans ----------------------------------------------------
  // Called from the classic row AND _designRewardRow, so every design offers
  // the loan the same way. The backend works the amount out again itself.

  /** `{max, share}` while loans are switched on, else null. */
  _loanSettings() {
    const attrs = (window.__taskmate_attrs && window.__taskmate_attrs(this.hass, this.config?.entity))
      || this.hass?.states?.[this.config?.entity]?.attributes || {};
    const s = attrs.loans;
    return s && typeof s === "object" ? s : null;
  }

  /**
   * How many points a loan for this reward would be, or 0 when none can be
   * offered: loans off, no child in context, an adult, a loan already asked
   * for or open, enough points already, or more than the family allows.
   */
  _loanShort({ child, reward, available, eligible }) {
    const s = this._loanSettings();
    if (!s || !eligible || !child || child.is_adult || child.loan) return 0;
    const short = (Number(reward.cost) || 0) - Math.max(0, Number(available) || 0);
    return short > 0 && short <= (Number(s.max) || 0) ? short : 0;
  }

  _renderBorrow(reward, child, pointsName, short) {
    if (!short || !child) return "";
    const isLoading = this._loading[`${reward.id}_loan`];
    if (this._loanAsk !== reward.id) {
      return html`<button class="tm-loan-btn" ?disabled="${isLoading}"
        @click="${(e) => { e.stopPropagation(); this._loanAsk = reward.id; }}"
      >${this._t('rewards.loan_borrow', { points: __tmNum(this.hass, short) })}</button>`;
    }
    const share = (this._loanSettings() || {}).share || 50;
    return html`
      <div class="tm-loan-ask" role="group">
        <b>${this._t('rewards.loan_ask_title', { points: __tmNum(this.hass, short), points_name: pointsName })}</b>
        ${this._t('rewards.loan_ask_body', { share: __tmNum(this.hass, share) })}
        <div class="tm-loan-acts">
          <button class="tm-loan-btn solid" ?disabled="${isLoading}"
            @click="${(e) => { e.stopPropagation(); return this._handleBorrow(reward, child); }}"
          >${this._t('rewards.loan_ask')}</button>
          <button class="tm-loan-btn plain" ?disabled="${isLoading}"
            @click="${(e) => { e.stopPropagation(); this._loanAsk = ""; }}"
          >${this._t('common.cancel')}</button>
        </div>
      </div>`;
  }

  /** The child's own loan: asked for and waiting, or open with what is owed. */
  _renderLoanStrip(child, pointsName) {
    const loan = child && child.loan;
    if (!loan || !this._loanSettings()) return "";
    const amount = Number(loan.amount) || 0;
    if (loan.status === "pending") {
      return html`<div class="tm-loan-strip" role="status">🏦 ${this._t('rewards.loan_asked', {
        points: __tmNum(this.hass, amount), points_name: pointsName,
      })}</div>`;
    }
    const owed = Math.max(0, Number(loan.owed) || 0);
    const paid = amount > 0 ? Math.min(100, Math.max(0, ((amount - owed) / amount) * 100)) : 0;
    const lastRepaid = Number(loan.last_repaid) || 0;
    const lastPoints = Number(loan.last_points) || 0;
    return html`
      <div class="tm-loan-strip" role="status">
        <div class="tm-loan-head">
          <span>🏦 ${this._t('rewards.loan_title', { points: __tmNum(this.hass, amount), points_name: pointsName })}</span>
          <span class="tm-loan-tag">${this._t('rewards.loan_owes', { points: __tmNum(this.hass, owed) })}</span>
        </div>
        <div class="tm-loan-bar"><i style="width:${paid}%"></i></div>
        ${lastRepaid > 0 ? html`<div class="tm-loan-last">${this._t('rewards.loan_last', {
          points: __tmNum(this.hass, lastPoints),
          kept: __tmNum(this.hass, Math.max(0, lastPoints - lastRepaid)),
          repaid: __tmNum(this.hass, lastRepaid),
        })}</div>` : ''}
      </div>`;
  }

  async _handleBorrow(reward, child) {
    if (!child || !reward) return;
    const key = `${reward.id}_loan`;
    if (this._loading[key]) return;
    this._loading = { ...this._loading, [key]: true };
    this.requestUpdate();
    try {
      await this.hass.callService("taskmate", "request_loan", { child_id: child.id, reward_id: reward.id });
      this._loanAsk = "";
    } catch (e) {
      console.error("Failed to ask for a loan:", e);
      if (this.hass && this.hass.callService) {
        this.hass.callService("persistent_notification", "create", {
          title: this._t('approvals.error_title'),
          message: this._t('approvals.error_failed', { message: this._errText(e) || String(e) }),
          notification_id: `taskmate_loan_${reward.id}`,
        });
      }
    } finally {
      this._loading = { ...this._loading, [key]: false };
      this.requestUpdate();
    }
  }

  async _handleAllocate(reward, child, points) {
    if (!child || !reward) return;
    const key = `${reward.id}_alloc`;
    if (this._loading[key]) return;
    this._loading = { ...this._loading, [key]: true };
    this.requestUpdate();
    try {
      await this.hass.callService("taskmate", "allocate_points_to_pool", {
        child_id: child.id,
        reward_id: reward.id,
        points,
      });
    } catch (e) {
      console.error("Failed to allocate points to pool:", e);
      if (this.hass && this.hass.callService) {
        this.hass.callService("persistent_notification", "create", {
          title: this._t('approvals.error_title'),
          message: this._t('approvals.error_failed', {
            message: this._errText(e) || String(e),
          }),
          notification_id: `taskmate_pool_alloc_${reward.id}`,
        });
      }
    } finally {
      this._loading = { ...this._loading, [key]: false };
      this.requestUpdate();
    }
  }

  async _handleRedeem(reward, child) {
    return this._promptClaim(reward, child);
  }

  _renderRegularProgress(currentStars, cost, percentage, pointsIcon) {
    return html`
      <div class="progress-section">
        <div class="progress-bar-container">
          <div class="progress-bar">
            <div class="progress-fill" style="width: ${percentage}%"></div>
          </div>
          <span class="progress-text">${__tmNum(this.hass, this._progressNow(currentStars, cost))}/${__tmNum(this.hass, cost)} <ha-icon icon="${pointsIcon}" style="--mdc-icon-size: 14px;"></ha-icon></span>
        </div>
      </div>
    `;
  }

  /**
   * What a child can put towards a reward from their wallet: the spendable
   * balance (their points less rewards already claimed and waiting for
   * approval), not the gross points, so the bar matches the Claim button.
   * Older sensors without spendable_balance fall back to points less
   * committed claims.
   */
  _walletBalance(child) {
    const value = typeof child.spendable_balance === 'number'
      ? child.spendable_balance
      : (child.points || 0) - (child.committed_points || 0);
    return Math.max(0, value);
  }

  /** The "have" side of a progress label, never more than the cost ("45/1" read as nonsense). */
  _progressNow(current, cost) {
    return cost > 0 ? Math.min(current, cost) : current;
  }

  /**
   * Get the display cost for a reward based on child context.
   * For non-jackpot rewards, each child has their own calculated cost.
   * For jackpot rewards, all children share the same cost.
   */
  _getDisplayCost(reward) {
    // All reward costs are static — just return reward.cost
    // calculated_costs is still provided by the sensor for jackpot display purposes
    const calculatedCosts = reward.calculated_costs || {};

    if (this.config.child_id && calculatedCosts[this.config.child_id]) {
      return calculatedCosts[this.config.child_id];
    }

    return reward.cost;
  }

  _renderJackpotProgress(reward, childContributions, totalStars, pointsIcon, displayCost) {
    const cost = displayCost || reward.cost;

    // Every segment is measured against the shared goal (#874): a child who
    // puts in 40 of a 50-point jackpot fills 80% of the bar. Sizing segments
    // against an equal per-child share instead capped the over-contributor at
    // their own slice, so a fully funded jackpot drew a part-empty bar.
    const segments = childContributions.map((contrib) => {
      const sharePct = cost > 0 ? Math.min((contrib.points / cost) * 100, 100) : 0;
      return {
        ...contrib,
        sharePct: sharePct,
        width: sharePct,
      };
    });

    return html`
      <div class="progress-section">
        <div class="progress-bar-container">
          <div class="jackpot-progress-bar">
            ${segments.map((seg) => html`
              <div class="jackpot-segment color-${seg.colorIndex}"
                   style="width: ${seg.width}%"></div>
            `)}
          </div>
          <span class="progress-text">${__tmNum(this.hass, this._progressNow(totalStars, cost))}/${__tmNum(this.hass, cost)} <ha-icon icon="${pointsIcon}" style="--mdc-icon-size: 14px;"></ha-icon></span>
        </div>
        ${segments.some((contrib) => contrib.points > 0) ? html`<div class="jackpot-breakdown">
          ${segments.filter((contrib) => contrib.points > 0).map((contrib) => html`
            <span class="jackpot-child-contribution" title="${contrib.name}: ${__tmNum(this.hass, contrib.points)}">
              <span class="color-dot color-${contrib.colorIndex}"></span>
              <strong class="jackpot-name">${contrib.name}</strong>
              <span class="jackpot-val">:
                ${__tmNum(this.hass, contrib.points)}
                <ha-icon icon="${pointsIcon}" style="--mdc-icon-size: 12px;"></ha-icon>
                ${cost > 0 ? html`
                  <span class="jackpot-pct">(${__tmPct(this.hass, Math.round(contrib.sharePct))})</span>
                ` : ''}
              </span>
            </span>
          `)}
        </div>` : ''}
      </div>
    `;
  }

  /* ══════════════════════════════════════════════════════════════════════
     DESIGNED STYLES (playroom / console / cleanpro) — see taskmate-design.js
     Ported from docs/design/redesigns (§card-rewards). FIXED COSTS ONLY —
     never any dynamic/surge pricing. All existing claim/pool/confirm logic is
     preserved: designed buttons call the SAME handlers as classic.
  ══════════════════════════════════════════════════════════════════════ */

  _designTone(i) { return `var(--tmd-c${(i % 6) + 1})`; }

  _av(child, tone, size) {
    const face = window.__taskmate_child_visual(child);
    const inner = face.kind === "icon"
      ? html`<ha-icon icon="${face.icon}"></ha-icon>`
      : face.kind === "image"
        ? html`<img src="${face.url}" alt="${child.name}">`
        : window.__taskmate_initials((child && child.name), 2);
    return html`<div class="av" style="--av:${size}px;--ac:${tone}">${inner}</div>`;
  }

  /**
   * Compute all per-reward display data once, mirroring the classic
   * _renderRewardRow calculations. FIXED COST is reward.cost (via
   * _getDisplayCost — static only). Returns everything the designed rows need.
   */
  _rewardData(reward, children) {
    const isJackpot = reward.is_jackpot || false;
    const cardForcesPool = this.config.enable_pool_mode === true;
    // Jackpot rewards are always pool-mode (#552): everyone deposits into the
    // shared jar and it's redeemed when full. Combined points only work via the
    // pool, so jackpots never show the single-child claim button.
    const enablePoolMode = cardForcesPool || reward.pool_enabled === true || isJackpot;
    const displayCost = this._getDisplayCost(reward);

    const { relevantChildren, contributors } = this._rewardPeople(reward, children);

    const childId = this.config?.child_id || this._selectedChildId;
    const relevantChild = childId
      ? children.find(c => c.id === childId)
      : relevantChildren[0];

    const poolAllocations = reward.pool_allocations || {};
    const jackpotPoolTotal = typeof reward.jackpot_pool_total === 'number' ? reward.jackpot_pool_total : 0;

    let currentStars = 0;
    const childContributions = [];

    if (isJackpot) {
      contributors.forEach((child, index) => {
        const points = enablePoolMode
          ? (poolAllocations[child.id] || 0)
          : (child.points || 0);
        currentStars += points;
        childContributions.push({
          name: child.name,
          child,
          points,
          tone: this._designTone(index),
        });
      });
    } else if (enablePoolMode) {
      currentStars = childId ? (poolAllocations[childId] || 0) : 0;
    } else {
      // The pinned or selected child, so switching tabs moves the bar (#1068)
      currentStars = relevantChild ? this._walletBalance(relevantChild) : 0;
    }

    const percentage = displayCost > 0 ? Math.min((currentStars / displayCost) * 100, 100) : 0;

    const pcAttrs = (window.__taskmate_attrs && window.__taskmate_attrs(this.hass, this.config?.entity))
      || this.hass?.states?.[this.config?.entity]?.attributes || {};
    // Always a list, even if the attribute arrives as something else (#834).
    const pendingClaims = tmClaimList(pcAttrs.pending_reward_claims);
    // A jackpot is one shared pool redeemed once per funding cycle, so a claim
    // from any contributor puts the reward into "awaiting approval" for every
    // child — not just the one who tapped Redeem (#873).
    const hasPendingClaim = pendingClaims.some(c =>
      c.reward_id === reward.id && (isJackpot || !childId || c.child_id === childId)
    );

    const spendable = relevantChild
      ? (typeof relevantChild.spendable_balance === 'number'
          ? relevantChild.spendable_balance
          : (relevantChild.points || 0) - (relevantChild.committed_points || 0))
      : 0;
    const poolFull = enablePoolMode && (
      isJackpot ? jackpotPoolTotal >= displayCost : currentStars >= displayCost
    );

    const committedPoints = relevantChild?.committed_points || 0;
    const availablePoints = (relevantChild?.points || 0) - committedPoints;
    const canAfford = !!relevantChild && availablePoints >= displayCost;

    const isSoldOut = reward.is_sold_out === true;
    const isExpired = reward.is_expired === true;
    const isUnavailable = isSoldOut || isExpired;
    // Time lock (#857) is temporary: it blocks claiming and greys the reward,
    // but leaves pool allocation alone — saving up is not spending.
    const isTimeLocked = reward.is_time_locked === true;
    const daysUntilExpiry = (typeof reward.days_until_expiry === 'number')
      ? reward.days_until_expiry : null;

    return {
      limitNext: this._limitNext(reward, childId),
      reward, isJackpot, enablePoolMode, displayCost, relevantChildren, relevantChild,
      childId, currentStars, childContributions, percentage, hasPendingClaim,
      spendable, poolFull, canAfford, isSoldOut, isExpired, isUnavailable, isTimeLocked, daysUntilExpiry,
      // An empty mystery box cannot be opened; the row says why.
      showClaim: !enablePoolMode && !hasPendingClaim && childId && !isUnavailable && !isTimeLocked
        && !(reward.mystery && reward.mystery.empty === true),
      showPoolControls: enablePoolMode && childId && !hasPendingClaim && !isUnavailable,
    };
  }

  /** Designed availability chip label/tone for a reward, or null. */
  _designAvail(d) {
    if (d.isExpired) return { label: this._t('rewards.expired'), tone: 'muted' };
    if (d.isSoldOut) return { label: this._t('rewards.sold_out'), tone: 'muted' };
    if (d.isTimeLocked) return { label: this._timeLockLabel(d.reward), tone: 'muted' };
    if (typeof d.reward.quantity === 'number' && d.reward.quantity > 0 && d.reward.quantity <= 3) {
      return { label: this._t('rewards.only_n_left', { count: d.reward.quantity }), tone: 'bad' };
    }
    if (typeof d.daysUntilExpiry === 'number' && d.daysUntilExpiry >= 0 && d.daysUntilExpiry <= 7) {
      const label = d.daysUntilExpiry === 0
        ? this._t('rewards.expires_today')
        : (d.daysUntilExpiry === 1
            ? this._t('rewards.expires_in_days', { count: d.daysUntilExpiry })
            : this._t('rewards.expires_in_days_plural', { count: d.daysUntilExpiry }));
      return { label, tone: 'warn' };
    }
    return null;
  }

  _renderDesigned(design) {
    const entity = this.hass.states[this.config.entity];
    const hd = _safeColor(this.config.header_color, '#e67e22');

    if (!entity) {
      return html`<ha-card class="tmd" style="--hd:${hd}">
        ${this._designHeader(0)}
        <div class="tmd-bd"><div class="tmd-empty">${this._t('common.entity_not_found', { entity: this.config.entity })}</div></div>
      </ha-card>`;
    }

    const attrs = (window.__taskmate_attrs && window.__taskmate_attrs(this.hass, this.config.entity)) || entity.attributes || {};
    const allRewards = attrs.rewards || [];
    const children = attrs.children || [];
    const pointsIcon = attrs.points_icon || "mdi:star";
    const pointsName = attrs.points_name || this._t("common.stars");

    const rewards = this._rewardsFor(allRewards);

    const sortedRewards = attrs.rewards_ordered ? [...rewards] : [...rewards].sort((a, b) => {
      if (a.is_jackpot && !b.is_jackpot) return -1;
      if (!a.is_jackpot && b.is_jackpot) return 1;
      return this._getDisplayCost(a) - this._getDisplayCost(b);
    });

    const cardForcesPool = this.config.enable_pool_mode === true;
    const activeChildId = this.config.child_id || this._selectedChildId;
    const activeChild = activeChildId ? children.find((c) => c.id === activeChildId) : null;
    const anyPoolReward = sortedRewards.some((r) => cardForcesPool || r.pool_enabled === true || r.is_jackpot);

    const header = this._designHeader(rewards.length);

    const empty = html`<div class="tmd-empty">${this._t('rewards.empty_title')}<br>${this._t('rewards.empty_subtitle')}</div>`;
    // The tabs stay up when only the selected child has nothing, so the other
    // children can still be picked (#1074).
    const body = allRewards.length === 0
      ? empty
      : html`
        ${this._designChildTabs(this._family(children))}
        ${(anyPoolReward && activeChild) || activeChild
          ? this._designChildSelector(activeChild, pointsIcon, pointsName, design)
          : ''}
        ${this._renderLoanStrip(activeChild, pointsName)}
        ${sortedRewards.length === 0 ? empty : html`
        <div class="rw-list ${this.config.expand_to_fit === false ? 'rw-scroll' : ''}">
          ${sortedRewards.map((r) => this._designRewardRow(r, children, pointsIcon, pointsName, design))}
        </div>`}`;

    return html`
      <ha-card class="tmd" style="--hd:${hd}">
        ${header}
        <div class="tmd-bd">${body}</div>
      </ha-card>
      ${this._renderConfirmDialog(pointsIcon, pointsName)}
    `;
  }

  _designHeader(count) {
    return html`
      <div class="tmd-hd">
        <span class="ic">🎁</span>
        <span class="tt">${this.config.title || this._t('rewards.default_title')}${count
          ? html`<small>${count === 1
              ? this._t('rewards.reward_count_singular', { count })
              : this._t('rewards.reward_count_plural', { count })}</small>` : ''}</span>
      </div>`;
  }

  _designChildSelector(child, pointsIcon, _pointsName, _design) {
    const spendable = typeof child.spendable_balance === 'number'
      ? child.spendable_balance : (child.points || 0);
    return html`
      <div class="row rw-sel" style="--ac:${this._designTone(0)}">
        ${this._av(child, this._designTone(0), 38)}
        <div class="rw-sel-name">${child.name}</div>
        <span class="chip soft">
          <ha-icon style="color:var(--tmd-gold);--mdc-icon-size:1.1em;vertical-align:-0.15em" icon="${pointsIcon}"></ha-icon>
          ${this._t('rewards.spendable_chip', { points: __tmNum(this.hass, spendable) })}
        </span>
      </div>`;
  }

  _designRewardRow(reward, children, pointsIcon, pointsName, _design) {
    const d = this._rewardData(reward, children);
    const tone = this._designTone((reward.id || reward.name || '').length);
    const isLoading = this._loading[reward.id];
    const avail = this._designAvail(d);
    const emoji = "🎁";

    // Child-assignment badges — honour show_child_badges (default on), classic-parity:
    // only for non-jackpot rewards; "all children" chip when unassigned.
    const showChildBadges = this.config.show_child_badges !== false;
    const assignedTo = reward.assigned_to || [];
    const childMap = {};
    children.forEach((c) => { childMap[c.id] = c.name; });
    const badges = showChildBadges && !d.isJackpot
      ? (assignedTo.length === 0
          ? html`<span class="chip soft rw-badge rw-badge-all">${this._t('rewards.all_children')}</span>`
          : this._rewardPeople(reward, children).badgeIds.map((cid) => html`<span class="chip rw-badge">${childMap[cid] || cid}</span>`))
      : '';

    const costBadge = html`<span class="chip rw-cost"><ha-icon style="--mdc-icon-size:1.1em;vertical-align:-0.15em" icon="${pointsIcon}"></ha-icon> ${__tmNum(this.hass, d.displayCost)} ${pointsName}</span>`;

    const bar = d.isJackpot
      ? html`<div class="bar rw-pool-bar">
          ${d.childContributions.map((c) => {
            const w = d.displayCost > 0 ? Math.min((c.points / d.displayCost) * 100, 100) : 0;
            return html`<i style="width:${w}%;background:${c.tone}"></i>`;
          })}
        </div>`
      : html`<div class="bar"><i style="width:${d.percentage}%;${d.canAfford ? 'background:var(--tmd-good)' : ''}"></i></div>`;

    const claimBtn = d.showClaim
      ? html`<button class="btn sm ${d.canAfford && !d.limitNext ? 'good' : ''}"
          ?disabled="${!d.canAfford || isLoading || !!d.limitNext}"
          @click="${(e) => { e.stopPropagation(); this._promptClaim(reward, d.relevantChild); }}"
          title="${d.limitNext ? this._t('rewards.limit_again', { day: this._dayLabel(d.limitNext) }) : d.canAfford ? this._t(reward.mystery ? 'rewards.mystery_open' : 'rewards.claim_reward') : this._t('rewards.not_enough_points')}"
        >${this._t(reward.mystery ? 'rewards.mystery_open' : 'rewards.claim_reward')}</button>`
      : '';

    const poolControls = d.showPoolControls
      ? (d.poolFull
        ? html`<button class="btn sm good"
            ?disabled="${isLoading}"
            @click="${(e) => { e.stopPropagation(); this._handleRedeem(reward, d.relevantChild); }}"
          >${this._t('rewards.redeem')}</button>`
        : html`<span class="row rw-pool-btns">
            ${this._quickDepositAmounts().map((amt, i, arr) => {
              const disabled = !d.relevantChild || d.spendable < amt || this._loading[`${reward.id}_alloc`];
              return html`<button class="btn sm ${i === arr.length - 1 ? '' : 'ghost'}"
                ?disabled="${disabled}"
                title="${this._depositTooltip({ child: d.relevantChild, spendable: d.spendable, amt, isAllocLoading: this._loading[`${reward.id}_alloc`] })}"
                @click="${(e) => { e.stopPropagation(); this._handleAllocate(reward, d.relevantChild, amt); }}"
              >+${__tmNum(this.hass, amt)}</button>`;
            })}
            ${this._renderCustomDeposit(reward, d.relevantChild, d.spendable, this._loading[`${reward.id}_alloc`], { button: 'btn sm', input: 'rw-deposit-input' })}
          </span>`)
      : '';

    const statusLine = d.hasPendingClaim
      ? html`<span class="muted rw-status">⏳ ${this._t('rewards.awaiting_approval')}</span>`
      : d.limitNext
        ? html`<span class="muted rw-status">📅 ${this._t('rewards.limit_again', { day: this._dayLabel(d.limitNext) })}</span>`
      : d.canAfford && d.showClaim
        ? html`<span class="rw-status rw-status-good">${this._t('reward_progress.ready_to_claim')}</span>`
        : html`<span class="muted rw-status">${_ltrRatio(__tmNum(this.hass, this._progressNow(d.currentStars, d.displayCost)), __tmNum(this.hass, d.displayCost))}</span>`;

    return html`
      <div class="rw-card ${d.isJackpot ? 'rw-jackpot' : ''} ${d.isUnavailable || d.isTimeLocked ? 'rw-unavail' : ''}"
           style="--ac:${tone}">
        <div class="row rw-top">
          ${this._rewardPic(reward) ? html`<img class="rw-pic" src="${this._rewardPic(reward)}" alt="">` : html`<span class="rw-emoji">${emoji}</span>`}
          <div class="rw-info">
            ${d.isJackpot ? html`<span class="chip rw-jackpot-label">🎰 ${this._t('rewards.jackpot')}</span>` : ''}
            <div class="rw-name">${reward.name}</div>
            ${reward.description ? html`<div class="muted rw-desc">${reward.description}</div>` : ''}
            ${avail ? html`<span class="chip soft rw-avail rw-avail-${avail.tone}">${avail.label}</span>` : ''}
            ${badges ? html`<div class="rw-badges">${badges}</div>` : ''}
          </div>
          ${costBadge}
        </div>
        ${d.hasPendingClaim ? '' : this._renderRejectNote(reward, d.childId ? d.relevantChild : null, 'rw-reject')}
        ${this._renderMystery(reward, d.childId, pointsIcon)}
        ${bar}
        ${d.enablePoolMode && !d.isUnavailable ? this._renderMatchNote(reward, d.childId, d.currentStars, 'rw-match') : ''}
        ${d.isJackpot && d.childContributions.some((c) => c.points > 0) ? html`
          <div class="row rw-pool-foot">
            ${d.childContributions.filter((c) => c.points > 0).map((c) => html`
              <span class="chip rw-contrib" title="${c.name}: ${__tmNum(this.hass, c.points)}">${this._av(c.child, c.tone, 16)} ${__tmNum(this.hass, c.points)}</span>`)}
          </div>` : ''}
        <div class="row rw-foot">
          ${statusLine}
          <span style="flex:1"></span>
          ${claimBtn}${poolControls}
        </div>
        ${this._renderBorrow(reward, d.relevantChild, pointsName, this._loanShort({
          child: d.childId ? d.relevantChild : null,
          reward,
          available: (d.relevantChild?.points || 0) - (d.relevantChild?.committed_points || 0),
          eligible: !!d.showClaim && !d.limitNext,
        }))}
      </div>`;
  }

  /** The confirm dialog markup, shared by classic + designed paths. */
  _renderConfirmDialog(pointsIcon, pointsName) {
    if (!this._pendingClaim) return '';
    return html`
      <div class="confirm-overlay" @click="${this._cancelClaim}">
        <div class="confirm-dialog" @click="${(e) => e.stopPropagation()}">
          <ha-icon class="dialog-icon" icon="mdi:gift-outline"></ha-icon>
          <div class="dialog-title">${this._t('rewards.confirm_title')}</div>
          <div class="dialog-body">
            ${(() => {
              const r = this._pendingClaim;
              const child = r._child;
              const cost = r.cost;
              // Pool/jackpot redemptions spend POOLED points, not the claiming
              // child's wallet. Showing the child's balance vs the full cost
              // produced a nonsensical negative "Remaining" (#557). Use the pool
              // total (jackpot: summed across all children; savings-jar: this
              // child's allocation) so the calculation reflects the pooled points.
              const isJackpot = r.is_jackpot === true;
              const isPoolRedeem = isJackpot || r.pool_enabled === true || this.config.enable_pool_mode === true;
              let currentPoints;
              let availableLabel;
              if (isPoolRedeem) {
                const poolAllocations = r.pool_allocations || {};
                currentPoints = isJackpot
                  ? (typeof r.jackpot_pool_total === 'number' ? r.jackpot_pool_total : 0)
                  : (child ? (poolAllocations[child.id] || 0) : 0);
                availableLabel = this._t('rewards.confirm_pool_total');
              } else {
                currentPoints = child ? (typeof child.spendable_balance === 'number' ? child.spendable_balance : (child.points || 0)) : null;
                availableLabel = this._t('rewards.confirm_your_points', { name: pointsName });
              }
              const remaining = currentPoints !== null ? currentPoints - cost : null;
              return html`
                <div style="margin-bottom: 12px;">${this._t('rewards.confirm_body', { name: r.name })}</div>
                ${r.mystery ? html`<div class="tm-myst-confirm">📦 ${this._t('rewards.mystery_confirm')}</div>` : ''}
                ${currentPoints !== null ? html`
                  <div class="dialog-points-summary">
                    <div class="dialog-points-row">
                      <span>${availableLabel}</span>
                      <span class="points-val">
                        <ha-icon icon="${pointsIcon}" style="--mdc-icon-size:14px;"></ha-icon>
                        ${__tmNum(this.hass, currentPoints)}
                      </span>
                    </div>
                    <div class="dialog-points-row cost">
                      <span>${this._t('rewards.confirm_cost')}</span>
                      <span class="points-val">
                        <ha-icon icon="${pointsIcon}" style="--mdc-icon-size:14px;"></ha-icon>
                        −${__tmNum(this.hass, cost)}
                      </span>
                    </div>
                    <div class="dialog-points-row remaining">
                      <span>${this._t('rewards.confirm_remaining')}</span>
                      <span class="points-val">
                        <ha-icon icon="${pointsIcon}" style="--mdc-icon-size:14px;"></ha-icon>
                        ${__tmNum(this.hass, remaining)}
                      </span>
                    </div>
                  </div>
                ` : ''}
              `;
            })()}
          </div>
          ${this._renderGiftPicker()}
          <div class="dialog-buttons">
            <button class="btn-cancel" @click="${this._cancelClaim}">${this._t('common.cancel')}</button>
            <button class="btn-confirm" @click="${this._confirmClaim}">${this._t('rewards.confirm_claim_btn')}</button>
          </div>
        </div>
      </div>`;
  }
}

// Register the cards
customElements.define("taskmate-rewards-card", TaskMateRewardsCard);

// Register with Home Assistant
// The card picker reads name and description each time it opens, so they
// are getters: the picker shows them in the user's language (English if
// the translations have not loaded).
const _tmPick = (key, en) => (window.__taskmate_picker_text ? window.__taskmate_picker_text(key, en) : en);
window.customCards = window.customCards || [];
window.customCards.push({
  type: "taskmate-rewards-card",
  get name() { return _tmPick("rewards.card_name", "TaskMate Rewards Card"); },
  get description() { return _tmPick("rewards.card_description", "A card displaying available rewards with star costs"); },
  preview: true,
  getEntitySuggestion: (hass, entityId) =>
    window.__taskmate_suggest(hass, entityId, "taskmate-rewards-card", "overview"),
});

// Version is injected by the HA resource URL (?v=x.x.x) and read from the DOM
const _tmVersion = new URLSearchParams(
  Array.from(document.querySelectorAll('script[src*="/taskmate-rewards-card.js"]'))
    .map(s => s.src.split("?")[1]).find(Boolean) || ""
).get("v") || "?";
console.info(
  "%c TASKMATE REWARDS CARD %c v" + _tmVersion + " ",
  "background:#e67e22;color:white;font-weight:bold;padding:2px 4px;border-radius:4px 0 0 4px;",
  "background:#2c3e50;color:white;font-weight:bold;padding:2px 4px;border-radius:0 4px 4px 0;"
);

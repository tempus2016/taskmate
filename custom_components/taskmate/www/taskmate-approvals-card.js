/**
 * TaskMate Approvals Card
 * A custom Lovelace card for managing pending chore approvals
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

const LitElement = customElements.get("hui-masonry-view")
  ? Object.getPrototypeOf(customElements.get("hui-masonry-view"))
  : Object.getPrototypeOf(customElements.get("hui-view"));

const html = LitElement.prototype.html;
const css = LitElement.prototype.css;

// Security defense-in-depth: only ever emit our own auth-gated photo endpoint
// into an href/src. The backend already rejects foreign/crafted photo_url
// values, but guard here too so a stored bad value can never become a
// javascript:/external link in a parent's browser.
const tmSafePhotoUrl = (u) =>
  typeof u === "string" && u.startsWith("/api/taskmate/photo/") ? u : "";
// A chore's reference picture ("what done looks like") is a chore image,
// already signed by the sensor; only our own image endpoint is accepted.
const safeReferenceUrl = (u) =>
  typeof u === "string" && u.startsWith("/api/taskmate/image/") ? u : "";

// AI photo check: what Home Assistant's AI made of the evidence photo. Only
// the four fixed verdicts are ever shown; anything else, and a completion
// that was never checked, gives null. The reason is the model's own words:
// it is cut short here and only ever rendered as text.
const aiAdvice = (c) => {
  const kinds = { looks_done: "ok", not_sure: "warn", not_done: "bad", unavailable: "off" };
  const verdict = c && typeof c.ai_verdict === "string" ? c.ai_verdict : "";
  if (!Object.prototype.hasOwnProperty.call(kinds, verdict)) return null;
  const reason = verdict !== "unavailable" && typeof c.ai_reason === "string" ? Array.from(c.ai_reason).slice(0, 140).join("") : "";
  return { kind: kinds[verdict], label: `approvals.ai_${verdict}`, reason };
};

// A pending-claims attribute is only ever usable as a list. The resolver used
// to hand back the pending-approvals sensor's scalar COUNT under this name,
// which turned .filter()/.some() into a TypeError and blanked the whole card
// (#834). The name collision is fixed in the resolver; this keeps a stray
// value from taking the card down again.
const tmClaimList = (v) => (Array.isArray(v) ? v : []);

// Missed mandatory chores shown before "Show N more". A family that never
// reviews them can pile up hundreds, and each one is a full row.
const MISS_PREVIEW = 10;

const _safeColor = (c, d) => (typeof c === "string" && /^#[0-9a-fA-F]{3,8}$/.test(c) ? c : d);

class TaskMateApprovalsCard extends LitElement {
  static get properties() {
    return {
      hass: { type: Object },
      config: { type: Object },
      _loading: { type: Object },
      _signed: { state: true },
      _review: { state: true },
      _compare: { state: true },
      _ratings: { state: true },
      _rejecting: { state: true },
      _missesOpen: { state: true },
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
    this._ratings = {};       // completion_id -> picked 1-3 star rating (#927)
    this._signed = {};        // safe photo path -> per-viewer signed path
    this._inflight = new Set();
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

  // Evidence photos are served from an auth-gated view; an <img> carries no
  // bearer token, so each path is signed per-viewer via auth/sign_path. The
  // sensor now publishes bare paths (no self-authenticating URL in shared
  // state), so this binds photo access to the actual viewer.
  _photoHref(raw) {
    const safe = tmSafePhotoUrl(raw);
    return (safe && this._signed[safe]) || "";
  }

  _collectPhotoUrls() {
    const out = [];
    const st = this.hass && this.hass.states;
    if (!st) return out;
    for (const eid in st) {
      if (eid.indexOf("sensor.taskmate") !== 0) continue;
      const attrs = (st[eid] && st[eid].attributes) || {};
      for (const k in attrs) {
        const v = attrs[k];
        if (!Array.isArray(v)) continue;
        for (const item of v) {
          if (item && typeof item === "object" && typeof item.photo_url === "string" && item.photo_url) {
            out.push(item.photo_url);
          }
        }
      }
    }
    return out;
  }

  async _ensureSignedPhotos(rawUrls) {
    for (const raw of rawUrls) {
      const url = tmSafePhotoUrl(raw);
      if (!url || this._signed[url] || this._inflight.has(url)) continue;
      this._inflight.add(url);
      try {
        const res = await this.hass.callWS({ type: "auth/sign_path", path: url, expires: 3600 });
        if (res && res.path) this._signed = { ...this._signed, [url]: res.path };
      } catch (e) {
        console.warn("taskmate: sign_path failed", e);
      } finally {
        this._inflight.delete(url);
      }
    }
  }

  updated() {
    const urls = this._collectPhotoUrls();
    if (urls.length) this._ensureSignedPhotos(urls);
  }

  static get styles() {
    const base = css`
      :host {
        display: block;
      }

      ha-card { overflow: hidden; }

      .card-header {
        display: flex;
        align-items: center;
        justify-content: space-between;
        padding: 14px 18px;
        background: var(--taskmate-header-bg, #27ae60);
        color: var(--tmd-hd-text, white);
      }

      .header-left {
        display: flex;
        align-items: center;
        gap: 10px;
        min-width: 0;
        flex: 1;
      }

      .header-icon {
        --mdc-icon-size: 22px;
        color: var(--tmd-hd-text, white);
        opacity: 0.9;
        flex-shrink: 0;
      }

      .card-title {
        font-size: 1.05rem;
        font-weight: 600;
        color: var(--tmd-hd-text, white);
        white-space: nowrap;
        overflow: hidden;
        text-overflow: ellipsis;
      }

      .pending-count {
        background: #e74c3c;
        color: white;
        border-radius: 12px;
        padding: 3px 10px;
        font-size: 0.82rem;
        font-weight: 700;
        flex-shrink: 0;
      }

      .header-right {
        display: flex;
        align-items: center;
        gap: 10px;
        flex-shrink: 0;
      }

      .approve-all-btn {
        display: inline-flex;
        align-items: center;
        gap: 6px;
        background: rgba(var(--tmd-hd-ink, 255, 255, 255), 0.2);
        color: var(--tmd-hd-text, white);
        border: 1px solid rgba(var(--tmd-hd-ink, 255, 255, 255), 0.45);
        border-radius: 14px;
        padding: 5px 12px;
        /* Tall enough to tap comfortably on a phone. */
        min-height: 32px;
        font-size: 0.82rem;
        font-weight: 600;
        cursor: pointer;
        white-space: nowrap;
      }
      .approve-all-btn:hover { background: rgba(var(--tmd-hd-ink, 255, 255, 255), 0.3); }
      .approve-all-btn:disabled { opacity: 0.6; cursor: default; }
      /* Reuses the spin keyframes already defined for the loading spinner. */
      .btn-spinner {
        width: 12px; height: 12px;
        border: 2px solid rgba(var(--tmd-hd-ink, 255, 255, 255), 0.45);
        border-top-color: var(--tmd-hd-text, #fff);
        border-radius: 50%;
        animation: spin 0.7s linear infinite;
        flex-shrink: 0;
      }
      @media (prefers-reduced-motion: reduce) {
        .btn-spinner { animation: none; opacity: 0.7; }
      }

      .card-content { padding: 16px; }

      .day-group {
        margin-bottom: 20px;
      }

      .day-header {
        font-size: 0.95em;
        font-weight: 600;
        color: var(--primary-text-color);
        margin-bottom: 12px;
        padding: 8px 12px;
        background: var(--secondary-background-color);
        border-radius: 8px;
      }

      .time-group {
        margin-inline-start: 8px;
        margin-bottom: 12px;
      }

      .time-header {
        font-size: 0.85em;
        font-weight: 500;
        color: var(--secondary-text-color);
        margin-bottom: 8px;
        display: flex;
        align-items: center;
        gap: 6px;
      }

      .time-header ha-icon {
        --mdc-icon-size: 16px;
      }

      .approval-item {
        display: flex;
        align-items: center;
        justify-content: space-between;
        padding: 12px;
        margin-bottom: 8px;
        background: var(--card-background-color);
        border: 1px solid var(--divider-color);
        border-radius: 8px;
        transition: box-shadow 0.2s ease;
      }

      .approval-item:hover {
        box-shadow: 0 2px 8px rgba(0, 0, 0, 0.1);
      }

      .approval-item.loading {
        opacity: 0.6;
        pointer-events: none;
      }

      .item-info {
        display: flex;
        flex-direction: column;
        gap: 4px;
        flex: 1;
        min-width: 0;
      }

      .chore-name {
        font-weight: 500;
        color: var(--primary-text-color);
        white-space: nowrap;
        overflow: hidden;
        text-overflow: ellipsis;
      }

      /* A swap row is one sentence naming both the child and the chore, so
         it wraps instead of cutting the chore off (#1275). */
      .chore-name.swap-text {
        white-space: normal;
      }

      .approval-photo {
        display: inline-block;
        margin-top: 4px;
        line-height: 0;
      }
      .approval-photos { display: flex; gap: 6px; align-items: flex-end; }
      .ap-ref { position: relative; }
      .ap-ref-badge { position: absolute; inset-inline-end: -4px; top: -4px; width: 18px; height: 18px; border-radius: 50%;
        background: #f5b301; color: #3a2e26; font-size: 11px; line-height: 18px; text-align: center; font-weight: 800;
        box-shadow: 0 1px 3px rgba(0,0,0,.3); }
      .ap-cmp-overlay { z-index: 10; }
      .ap-cmp { background: var(--card-background-color, #fff); color: var(--primary-text-color); border-radius: 16px;
        padding: 14px; width: min(760px, 94vw); max-height: 92vh; overflow: auto; box-shadow: 0 10px 40px rgba(0,0,0,.35); }
      .ap-cmp-head { display: flex; align-items: center; gap: 8px; font-weight: 700; margin-bottom: 10px; }
      .ap-cmp-head span { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
      .ap-cmp-close { border: 0; background: none; font-size: 18px; cursor: pointer; color: inherit; }
      .ap-cmp-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
      .ap-cmp-grid.single { grid-template-columns: 1fr; }
      .ap-cmp-grid figure { margin: 0; }
      .ap-cmp-grid img { width: 100%; aspect-ratio: 4 / 3; object-fit: cover; border-radius: 12px; display: block;
        background: var(--secondary-background-color, #eee); }
      .ap-cmp-grid figcaption { text-align: center; font-size: 0.85rem; font-weight: 700; margin-top: 4px; opacity: .8; }
      .tm-rv-cmp { margin: 8px 0; }
      .tm-rv-cmp img { aspect-ratio: 1 / 1; max-height: 28vh; }
      .ap-cmp-note { font-size: 0.85rem; opacity: .75; margin-top: 8px; text-align: center; }
      .approval-photo img {
        width: 48px;
        height: 48px;
        object-fit: cover;
        border-radius: 8px;
        border: 1px solid var(--divider-color, #e0e0e0);
      }

      .item-details {
        display: flex;
        flex-wrap: wrap;
        align-items: center;
        gap: 12px;
        font-size: 0.85em;
        color: var(--secondary-text-color);
      }

      .child-name {
        display: flex;
        align-items: center;
        gap: 4px;
      }

      .points-badge {
        display: flex;
        align-items: center;
        gap: 4px;
        background: var(--accent-color, #ffc107);
        color: var(--text-primary-color, #000);
        padding: 2px 8px;
        border-radius: 12px;
        font-weight: 500;
      }

      .points-badge ha-icon {
        --mdc-icon-size: 14px;
      }

      .duration-badge {
        display: flex;
        align-items: center;
        gap: 4px;
        background: rgba(26, 188, 156, 0.15);
        color: #1abc9c;
        padding: 2px 8px;
        border-radius: 12px;
        font-weight: 500;
        font-size: 0.85em;
      }
      .duration-badge ha-icon {
        --mdc-icon-size: 14px;
      }

      .action-buttons {
        display: flex;
        gap: 8px;
      }

      .action-buttons.left {
        margin-inline-end: 12px;
      }

      .action-buttons.right {
        margin-inline-start: 12px;
      }

      .action-button {
        border: none;
        border-radius: 50%;
        width: 36px;
        height: 36px;
        cursor: pointer;
        display: flex;
        align-items: center;
        justify-content: center;
        transition: transform 0.15s ease, box-shadow 0.15s ease;
      }

      .action-button:hover {
        transform: scale(1.1);
        box-shadow: 0 2px 8px rgba(0, 0, 0, 0.2);
      }

      .action-button:active {
        transform: scale(0.95);
      }

      .action-button.approve {
        background: #4caf50;
        color: white;
      }

      .action-button.reject {
        background: #f44336;
        color: white;
      }

      /* Review-and-award sheet (#832) */
      .action-button.adjust {
        background: var(--secondary-background-color, #f1f1f1);
        color: var(--primary-text-color, #33373d);
        font-size: 1rem;
        line-height: 1;
      }

      /* Fixed, not absolute: ha-card sets overflow:hidden, which would clip an
         absolutely-positioned overlay to the card's own box. */
      .tm-rv-overlay {
        position: fixed;
        inset: 0;
        background: rgba(20, 20, 30, 0.72);
        display: flex;
        align-items: center;
        justify-content: center;
        padding: 18px;
        z-index: 10000;
      }

      .tm-rv-sheet {
        width: 100%;
        max-width: 340px;
        box-sizing: border-box;
        background: var(--card-background-color, #fff);
        color: var(--primary-text-color, #33373d);
        border-radius: 16px;
        padding: 18px;
        box-shadow: 0 12px 32px rgba(0, 0, 0, 0.3);
        max-height: 88vh;
        overflow-y: auto;
      }

      .tm-rv-title { font-size: 1.05rem; font-weight: 800; }
      .tm-rv-sub {
        font-size: 0.82rem;
        color: var(--secondary-text-color, #6b7280);
        margin: 2px 0 12px;
      }

      .tm-rv-quote {
        border-inline-start: 3px solid var(--accent-color, #ffc107);
        padding-block: 6px; padding-inline: 10px 0;
        margin-bottom: 12px;
        font-size: 0.92rem;
        white-space: pre-wrap;
        overflow-wrap: anywhere;
      }

      /* Capped: a portrait photo would otherwise push the award field and the
         buttons off the bottom of the sheet. */
      .tm-rv-photo img {
        width: 100%;
        max-height: 34vh;
        object-fit: cover;
        border-radius: 12px;
        display: block;
        margin-bottom: 12px;
      }

      .tm-rv-label {
        display: block;
        font-size: 0.8rem;
        font-weight: 700;
        color: var(--secondary-text-color, #6b7280);
        margin-bottom: 6px;
      }

      .tm-rv-points {
        width: 100%;
        box-sizing: border-box;
        font: inherit;
        font-size: 1.1rem;
        font-weight: 800;
        padding: 10px 12px;
        border-radius: 12px;
        border: 2px solid var(--divider-color, #e0e0e0);
        background: var(--card-background-color, #fff);
        color: var(--primary-text-color, #33373d);
      }

      .tm-rv-points:focus { outline: none; border-color: #4caf50; }

      .tm-rv-row { display: flex; gap: 10px; margin-top: 16px; }
      .tm-rv-btn {
        flex: 1;
        border: none;
        border-radius: 12px;
        padding: 11px 0;
        font: inherit;
        font-weight: 800;
        cursor: pointer;
      }
      .tm-rv-btn.ghost {
        background: var(--secondary-background-color, #f1f1f1);
        color: var(--primary-text-color, #33373d);
      }
      .tm-rv-btn.primary { background: #4caf50; color: #fff; }
      .tm-rv-btn.danger { background: #f44336; color: #fff; }

      /* Reject-with-a-reason sheet (#976) */
      .tm-rj-chips { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 8px; }
      .tm-rj-chip {
        border: 2px solid var(--divider-color, #e0e0e0);
        background: var(--card-background-color, #fff);
        color: var(--primary-text-color, #33373d);
        border-radius: 999px;
        padding: 5px 12px;
        font: inherit;
        font-size: 0.85rem;
        font-weight: 700;
        cursor: pointer;
      }
      .tm-rj-chip.on { border-color: #f44336; background: rgba(244, 67, 54, 0.12); }
      .tm-rj-input { font-size: 0.95rem; font-weight: 600; }
      .tm-rj-input:focus { border-color: #f44336; }
      .tm-rj-hint {
        font-size: 0.75rem;
        color: var(--secondary-text-color, #6b7280);
        margin-top: 6px;
      }

      /* Mandatory-miss review actions (#532) */
      .action-button.penalty {
        background: var(--fun-red, #e74c3c);
        color: white;
      }

      .action-button.postpone {
        background: var(--fun-orange, #e67e22);
        color: white;
      }

      .action-button.dismiss {
        background: var(--fun-green, #2ecc71);
        color: white;
      }

      .approval-item.owed { border-inline-start: 3px solid #8e44ad; }
      .approval-item.owed .owed-since { font-size: 0.8rem; color: var(--secondary-text-color); }
      .action-button.delivered { width: auto; border-radius: 999px; padding: 0 12px; gap: 6px; }
      .action-button.delivered .delivered-label { font-size: 0.8rem; font-weight: 600; }
      .approval-item.mandatory {
        border-inline-start: 5px solid var(--fun-red, #e74c3c);
        flex-wrap: wrap;
      }

      /* #1271: when and why, plus buttons that say what they do */
      .miss-help {
        font-size: 0.78rem;
        color: var(--secondary-text-color, #888);
        margin: 0 0 8px;
      }

      .approval-item.mandatory .miss-context {
        display: block;
        font-size: 0.82rem;
        color: var(--primary-text-color);
      }

      .approval-item.mandatory .item-info {
        flex: 1 1 100%;
      }

      .miss-footer {
        display: flex;
        flex-wrap: wrap;
        gap: 8px;
        margin: 4px 0 12px;
      }
      .miss-more, .miss-dismiss-all {
        flex: 1 1 130px;
        min-height: 44px;
        padding: 8px 12px;
        border: 1px dashed var(--divider-color, #ccc);
        border-radius: 10px;
        background: transparent;
        color: var(--primary-color);
        font: inherit;
        font-weight: 600;
        cursor: pointer;
      }

      .action-buttons.miss-actions {
        flex: 1 1 100%;
        flex-wrap: wrap;
        justify-content: flex-end;
        margin-top: 10px;
      }

      .action-button.labelled {
        width: auto;
        min-height: 36px;
        height: auto;
        border-radius: 999px;
        padding: 0 14px;
        gap: 6px;
        font: inherit;
        font-size: 0.85rem;
        font-weight: 600;
      }

      .action-button.labelled ha-icon {
        --mdc-icon-size: 18px;
      }

      .approval-item.mandatory .penalty-note {
        display: block;
        margin-top: 2px;
        font-size: 0.78rem;
        font-weight: 700;
        color: var(--fun-red, #e74c3c);
      }

      .approval-item.mandatory .penalty-note.none {
        color: var(--secondary-text-color, #888);
        font-weight: 600;
      }

      .action-button ha-icon {
        --mdc-icon-size: 20px;
      }

      .action-button.loading {
        opacity: 0.6;
        cursor: not-allowed;
      }

      .empty-state {
        display: flex;
        flex-direction: column;
        align-items: center;
        justify-content: center;
        padding: 40px 20px;
        color: var(--secondary-text-color);
        text-align: center;
      }

      .empty-state ha-icon {
        --mdc-icon-size: 48px;
        margin-bottom: 16px;
        opacity: 0.5;
      }

      .empty-state .message {
        font-size: 1.1em;
        margin-bottom: 4px;
      }

      .empty-state .submessage {
        font-size: 0.9em;
        opacity: 0.8;
      }

      .error-state {
        display: flex;
        flex-direction: column;
        align-items: center;
        justify-content: center;
        padding: 40px 20px;
        color: var(--error-color);
        text-align: center;
      }

      .error-state ha-icon {
        --mdc-icon-size: 48px;
        margin-bottom: 16px;
      }

      .loading-spinner {
        display: flex;
        align-items: center;
        justify-content: center;
        padding: 40px;
      }

      @keyframes spin {
        0% { transform: rotate(0deg); }
        100% { transform: rotate(360deg); }
      }

      .spinner {
        width: 40px;
        height: 40px;
        border: 3px solid var(--divider-color);
        border-top-color: var(--primary-color);
        border-radius: 50%;
        animation: spin 1s linear infinite;
      }

      /* ── Designed styles (playroom / console / cleanpro) ──
         Shared .tmd kit + design tokens come from taskmate-design.js styles().
         Only card-specific layout classes are declared here. */
      .ap-group-label { font-weight: 800; font-size: 12px; text-transform: uppercase;
        letter-spacing: .04em; margin: 4px 0 9px; }
      .ap-group-label + .ap-group-label { margin-top: 14px; }

      /* Playroom — soft cards */
      .ap-pl-item { background: var(--tmd-surface-2); border-radius: 18px; padding: 12px; }
      .ap-pl-item + .ap-pl-item { margin-top: 11px; }
      .ap-pl-title { font-weight: 800; }
      .ap-pl-sub { font-size: 12.5px; }
      .ap-pl-photo { width: 46px; height: 46px; border-radius: 14px; overflow: hidden;
        display: grid; place-items: center; background: var(--tmd-accent); color: #fff;
        font-size: 20px; flex: none; }
      .ap-pl-photo img { width: 100%; height: 100%; object-fit: cover; }
      .ap-gold { background: var(--tmd-gold); border-color: transparent; color: #3a2e26; }

      /* Console — compact HUD rows */
      .ap-cn-item { background: var(--tmd-surface-2); border: 1px solid var(--tmd-border);
        border-radius: 10px; padding: 11px; }
      .ap-cn-item + .ap-cn-item { margin-top: 9px; }
      .ap-cn-title { font-weight: 700; }
      .ap-cn-sub { font-size: 11px; }
      .ap-cn-photo { width: 34px; height: 34px; border-radius: 8px; overflow: hidden;
        background: #0b1424; border: 1px solid var(--tmd-border); display: grid;
        place-items: center; font-size: 15px; color: var(--tmd-accent); flex: none; }
      .ap-cn-photo img { width: 100%; height: 100%; object-fit: cover; }

      /* Clean Pro — divided list */
      .ap-cp-item { padding: 10px 0; flex-wrap: wrap; row-gap: 8px; }
      .ap-cp-mid { flex: 1 1 130px; min-width: 130px; }
      /* Buttons keep their labels on one line, so on a narrow card the row of
         actions wraps (onto its own line under the item, then button by
         button) rather than running past the card's edge. */
      .ap-cp-actions { display: flex; gap: 8px; flex: 0 1 auto; flex-wrap: wrap; justify-content: flex-end; max-width: 100%; margin-inline-start: auto; }
      .ap-cp-title { font-weight: 600; }
      .ap-cp-sub { font-size: 12px; }
      .ap-miss-ctx { font-size: 12px; margin-top: 2px; }
      .ap-kid-note {
        font-size: 0.85rem; margin-top: 4px; line-height: 1.35;
        border-inline-start: 3px solid var(--accent-color, #ffc107); padding-inline-start: 8px;
        white-space: pre-wrap; overflow-wrap: anywhere;
        display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 3; overflow: hidden;
      }
      .ap-kid-note-lbl { font-weight: 600; }
      .ap-ai { font-size: 12px; margin-top: 4px; line-height: 1.5; overflow-wrap: anywhere; }
      .ap-ai-chip { display: inline-block; max-width: 100%; box-sizing: border-box; padding: 1px 8px; border-radius: 10px; font-weight: 700; }
      .ap-ai-ok { background: rgba(46, 125, 50, 0.14); color: #2e7d32; }
      .ap-ai-warn { background: rgba(239, 108, 0, 0.16); color: #b85500; }
      .ap-ai-bad { background: rgba(198, 40, 40, 0.14); color: #c62828; }
      .ap-ai-off { background: rgba(120, 120, 120, 0.18); color: var(--secondary-text-color, #666); }
      .ap-kid-sugg { font-size: 12px; margin-top: 2px; }
      .ap-cn-item.miss { flex-wrap: wrap; }
      .ap-cn-miss-actions { flex: 1 1 100%; display: flex; flex-wrap: wrap; gap: 8px; justify-content: flex-end; }
      .ap-cp-photo { width: 32px; height: 32px; border-radius: 8px; overflow: hidden;
        background: var(--tmd-surface-2); border: 1px solid var(--tmd-border); display: grid;
        place-items: center; font-size: 14px; flex: none; }
      .ap-cp-photo img { width: 100%; height: 100%; object-fit: cover; }
      .ap-gold-soft { color: var(--tmd-gold); }
      .ap-pen { background: var(--tmd-bad); border-color: transparent; color: #3a0d0d; }
      .chip.soft.ap-pen-soft { background: color-mix(in srgb, var(--tmd-bad) 14%, transparent); color: var(--tmd-bad); }

      .ap-d-photo-link { line-height: 0; text-decoration: none; }
      .ap-ref-link + .ap-d-photo-link { margin-inline-start: -4px; }

      /* Quality rating star picker (#927) — shared by every design. */
      .ap-stars { display: inline-flex; align-items: center; gap: 1px; flex: none; }
      .ap-star {
        background: none; border: 0; margin: 0; padding: 2px 3px; cursor: pointer;
        font: inherit; font-size: 20px; line-height: 1; border-radius: 6px;
        color: var(--tmd-dim, var(--secondary-text-color, #9e9e9e));
      }
      .ap-star:hover, .ap-star.on { color: var(--tmd-gold, #f5b301); }
      /* Console rows are one tight line: the picker sits under the subtitle. */
      .ap-cn-stars { margin-top: 3px; }
      .ap-cn-stars .ap-star { font-size: 17px; padding: 1px 2px; }
      .ap-star:focus-visible { outline: 2px solid var(--tmd-accent, var(--primary-color)); outline-offset: 1px; }
      .ap-star:disabled { cursor: default; opacity: .5; }
      .tm-rv-stars { margin: 4px 0 10px; }
      .tm-rv-stars .ap-star { font-size: 28px; }

      /* Scrollable list (parity with classic content) */
      .ap-d-scroll { max-height: 360px; overflow-y: auto; }
    `;
    const tokens = window.__taskmate_design && window.__taskmate_design.styles
      ? window.__taskmate_design.styles() : null;
    return tokens ? [tokens, base] : base;
  }

  setConfig(config) {
    if (!config.entity) {
      throw new Error(this._t("approvals.error.entity_required"));
    }
    this.config = {
      title: "",
      header_color: '#27ae60',
      ...config,
    };
    // Dashboards saved before #1010 stored the English default title; treat it
    // as unset so the translated default is shown instead.
    if (this.config.title === "Pending Approvals") this.config.title = "";
  }

  getCardSize() {
    return 3;
  }

  static async getConfigElement() {
    // The editor ships as its own module so dashboards never parse it.
    await Promise.all([
      import(`./editors/taskmate-approvals-card-editor.js${new URL(import.meta.url).search}`),
      window.__taskmate_loadTranslations?.(null, ["editor"]),
    ]);
    return document.createElement("taskmate-approvals-card-editor");
  }

  static getStubConfig() {
    return {
      entity: "sensor.taskmate_overview",
    };
  }

  render() {
    if (!this.hass || !this.config) {
      return html``;
    }

    const design = window.__taskmate_design
      ? window.__taskmate_design.apply(this, this.hass, this.config, this.config.entity, "#27ae60")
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

    // Support both the pending_approvals sensor (chore_completions)
    // and the overview sensor (todays_completions filtered to unapproved).
    // The resolver is used so pending_reward_claims / todays_completions
    // resolve from their new companion sensors when the card is pointed at
    // the overview entity.
    const attrs = (window.__taskmate_attrs && window.__taskmate_attrs(this.hass, this.config.entity)) || entity.attributes || {};
    // Prefer the full pending list (chore_completions, resolved from the
    // pending_approvals companion sensor) so approvals left pending from a
    // previous day still appear after a recurring chore resets at midnight.
    // Fall back to today's completions only on older backends that don't
    // expose chore_completions via the resolver.
    let completions = attrs.chore_completions;
    if (!completions) {
      completions = (attrs.todays_completions || []).filter(c => !c.approved);
    }
    const filteredCompletions = this._filterByChild(completions);
    const groupedByDay = this._groupByDay(filteredCompletions);

    // Pending reward claims: supported via either the pending_approvals sensor
    // (reward_claims attribute) or the rewards sensor (pending_reward_claims).
    let rewardClaims = tmClaimList(
      entity.attributes.reward_claims || attrs.pending_reward_claims,
    );
    const filteredClaims = this._filterClaimsByChild(rewardClaims);

    // Missed mandatory chores awaiting parent review (#532)
    const misses = this._filterMissesByChild(attrs.mandatory_misses || [], attrs);
    // Reward fulfilment (#1098): redeemed rewards still to hand over. Not an
    // approval, so it never counts in the header badge.
    const owed = this._owedRewards(entity, attrs);
    // Chore swap requests (#1275): a child asking to take over today's turn.
    const swaps = this._swapRequests(attrs);
    // Points loans: a child asking to borrow what a reward is short by.
    const loans = this._loanRequests(attrs);

    const totalPending = filteredCompletions.length + filteredClaims.length + misses.length + swaps.length + loans.length;

    return html`
      <ha-card>
        <style>:host { --taskmate-header-bg: ${_safeColor(this.config.header_color, '#27ae60')}; }</style>
        <div class="card-header">
          <div class="header-left">
            <ha-icon class="header-icon" icon="mdi:check-circle-outline"></ha-icon>
            <span class="card-title">${this.config.title || this._t('approvals.default_title')}</span>
          </div>
          <div class="header-right">
            ${filteredCompletions.length > 0
              ? html`<button class="approve-all-btn" ?disabled="${this._loading['__all__']}"
                  @click="${() => this._handleApproveAll(filteredCompletions)}">${this._loading['__all__']
                    ? html`<span class="btn-spinner"></span>${this._t('approvals.approve_all_busy')}`
                    : this._t('approvals.approve_all')}</button>`
              : ""}
            ${totalPending > 0 ? html`<span class="pending-count">${__tmNum(this.hass, totalPending)}</span>` : ""}
          </div>
        </div>

        <div class="card-content">
          ${totalPending === 0 && owed.length === 0
            ? this._renderEmptyState()
            : html`
                ${swaps.length > 0 ? this._renderSwapRequests(swaps) : ''}
                ${loans.length > 0 ? this._renderLoanRequests(loans) : ''}
                ${misses.length > 0 ? this._renderMandatoryMisses(misses) : ''}
                ${filteredClaims.length > 0 ? this._renderRewardClaims(filteredClaims) : ''}
                ${filteredCompletions.length > 0 ? this._renderApprovals(groupedByDay) : ''}
                ${owed.length > 0 ? this._renderOwedRewards(owed) : ''}
              `}
        </div>
        ${this._renderReview()}
        ${this._renderRejectSheet()}
        ${this._renderCompare()}
      </ha-card>
    `;
  }

  /* ══════════════════════════════════════════════════════════════════════
     DESIGNED STYLES (playroom / console / cleanpro) — see taskmate-design.js
     Ported from docs/design/redesigns/frag/11-approvals.html.
     Wraps the SAME data + handlers as the classic path.
  ══════════════════════════════════════════════════════════════════════ */

  _designTone(i) { return `var(--tmd-c${(i % 6) + 1})`; }

  // `source` is whatever _childAvatar returned: a child object, or a bare
  // avatar string from an older payload. The shared helper accepts either.
  _av(name, source, tone, size) {
    const face = window.__taskmate_child_visual(source);
    const inner = face.kind === "icon"
      ? html`<ha-icon icon="${face.icon}"></ha-icon>`
      : face.kind === "image"
        ? html`<img src="${face.url}" alt="${name || ''}">`
        : window.__taskmate_initials(name, 2);
    return html`<div class="av" style="--av:${size}px;--ac:${tone}">${inner}</div>`;
  }

  // Resolve a child's face from the overview sensor's children list (the
  // completion/claim payloads don't carry one). Returns the whole child so the
  // child's photo travels with the avatar, not just the icon.
  _childAvatar(childId) {
    const attrs = (window.__taskmate_attrs && window.__taskmate_attrs(this.hass, this.config.entity))
      || this.hass?.states?.[this.config.entity]?.attributes || {};
    const child = (attrs.children || []).find(c => c.id === childId);
    return child || null;
  }

  _pointsAttrs() {
    return (window.__taskmate_attrs && window.__taskmate_attrs(this.hass, this.config.entity))
      || this.hass?.states?.[this.config.entity]?.attributes || {};
  }

  _pointsIcon() {
    return this._pointsAttrs().points_icon || "mdi:star";
  }

  _pointsName() {
    return this._pointsAttrs().points_name || this._t("common.points");
  }

  // Flatten all pending items into a single ordered, day/time-grouped list so
  // the designed views can render approvals, reward claims and mandatory misses
  // together while reusing every existing handler.
  _designItems() {
    const entity = this.hass.states[this.config.entity];
    const attrs = (window.__taskmate_attrs && window.__taskmate_attrs(this.hass, this.config.entity)) || entity.attributes || {};

    let completions = attrs.chore_completions;
    if (!completions) completions = (attrs.todays_completions || []).filter(c => !c.approved);
    const filteredCompletions = this._filterByChild(completions);

    const rewardClaims = tmClaimList(entity.attributes.reward_claims || attrs.pending_reward_claims);
    const filteredClaims = this._filterClaimsByChild(rewardClaims);

    const misses = this._filterMissesByChild(attrs.mandatory_misses || [], attrs);

    const items = [];

    this._swapRequests(attrs).forEach((swap) => {
      items.push({
        kind: "swap",
        id: swap.request_id,
        title: this._swapText(swap),
        childName: swap.child_name || "",
        childId: swap.child_id,
        sub: this._swapFrom(swap),
        icon: "mdi:swap-horizontal",
        sortTime: 0,
      });
    });

    // Points loans ride the swap row: one sentence, a yes and a no.
    this._loanRequests(attrs).forEach((loan) => {
      items.push({
        kind: "swap",
        id: this._loanKey(loan),
        loanChildId: loan.child_id,
        title: this._loanText(loan),
        childName: loan.child_name || "",
        childId: loan.child_id,
        sub: this._loanFor(loan),
        icon: "mdi:bank-outline",
        sortTime: 0,
      });
    });

    const shownMisses = this._shownMisses(misses);
    shownMisses.forEach((miss, i) => {
      const penalty = miss.penalty_points ?? 0;
      items.push({
        // The last miss shown carries "Show N more" and "Dismiss all".
        missFooter: i === shownMisses.length - 1 ? misses : null,
        kind: "miss",
        id: miss.id,
        title: miss.chore_name || "",
        childName: miss.child_name || "",
        childId: miss.child_id,
        points: penalty,
        penalty,
        context: this._missContext(miss),
        sortTime: 0,
      });
    });

    filteredClaims.forEach((claim) => {
      const claimId = claim.claim_id || claim.id;
      items.push({
        kind: "claim",
        id: claimId,
        // A gift for a sibling: who it is for.
        title: `${claim.reward_name || ""}${claim.recipient_name ? ` · 🎁 ${claim.recipient_name}` : ""}`,
        childName: claim.child_name || "",
        childId: claim.child_id,
        points: claim.cost ?? 0,
        icon: claim.reward_icon || "mdi:gift",
        sortTime: claim.claimed_at ? new Date(claim.claimed_at).getTime() : 1,
      });
    });

    this._owedRewards(entity, attrs).forEach((o) => {
      items.push({
        kind: "owed",
        id: o.claim_id,
        title: o.reward_name || "",
        childName: o.child_name || "",
        childId: o.child_id,
        points: o.cost ?? 0,
        icon: o.reward_icon || "mdi:gift",
        daysOwed: o.days_owed || 0,
        sortTime: 3,
      });
    });

    filteredCompletions.forEach((c) => {
      items.push({
        kind: "completion",
        completion: c,
        id: c.completion_id,
        title: c.chore_name || "",
        childName: c.child_name || "",
        childId: c.child_id,
        points: c.points,
        photo: c.photo_url || "",
        reference: safeReferenceUrl(c.reference_image_url),
        quantity: c.quantity ? `${c.quantity} ${c.quantity_unit || ""}`.trim() : "",
        completedAt: c.completed_at,
        timeCategory: c.time_category || "anytime",
        sortTime: c.completed_at ? new Date(c.completed_at).getTime() : 2,
      });
    });

    // Misses folded away by "Show N more" still count in the header badge.
    items.hiddenMisses = misses.length - shownMisses.length;
    return items;
  }

  // Group designed items by day label, then by time-category, mirroring the
  // classic _groupByDay/_renderTimeCategories ordering. Non-completion items
  // (misses/claims) bucket under "Today" so they stay visible at the top.
  _designGrouped(items) {
    const groups = new Map();
    const todayLabel = this._t('common.today');
    items.forEach((it) => {
      let dayLabel = todayLabel;
      let cat = "anytime";
      if (it.kind === "completion" && it.completedAt) {
        dayLabel = this._getDayLabel(new Date(it.completedAt));
        cat = it.timeCategory || "anytime";
      } else if (it.kind === "owed") {
        // Owed rewards sit in their own group after the approvals.
        dayLabel = this._t('approvals.owed_section');
      }
      if (!groups.has(dayLabel)) groups.set(dayLabel, new Map());
      const cats = groups.get(dayLabel);
      if (!cats.has(cat)) cats.set(cat, []);
      cats.get(cat).push(it);
    });
    // Build ordered list of { dayLabel, sub, items[] } sections.
    const sections = [];
    const owedLabel = this._t('approvals.owed_section');
    const ordered_days = [...groups.keys()].sort((a, b) => (a === owedLabel) - (b === owedLabel));
    for (const dayLabel of ordered_days) {
      const cats = groups.get(dayLabel);
      const ordered = [...cats.entries()].sort(
        ([a], [b]) => this._getTimeCategoryOrder(a) - this._getTimeCategoryOrder(b)
      );
      for (const [cat, list] of ordered) {
        const sub = cat === "anytime" ? dayLabel : `${dayLabel} · ${this._getTimeCategoryLabel(cat)}`;
        sections.push({ label: sub, items: list });
      }
    }
    return sections;
  }

  _renderDesigned(design) {
    const entity = this.hass.states[this.config.entity];
    const hd = _safeColor(this.config.header_color, '#27ae60');

    if (!entity) {
      return html`<ha-card class="tmd" style="--hd:${hd}">
        ${this._designHeader(hd, 0)}
        <div class="tmd-bd"><div class="tmd-empty">${this._t('common.entity_not_found', { entity: this.config.entity })}</div></div>
      </ha-card>`;
    }

    const items = this._designItems();
    const sections = this._designGrouped(items);

    let body;
    if (!items.length) {
      body = html`<div class="tmd-empty">${this._t('approvals.no_pending_approvals')}</div>`;
    } else {
      const rowFn =
        design === "playroom" ? (it, i) => this._apPlayroom(it, i) :
        design === "console"  ? (it, i) => this._apConsole(it, i) :
                                (it, i) => this._apCleanpro(it, i);
      let idx = 0;
      body = html`<div class="ap-d-scroll">${sections.map((sec) => html`
        <div class="ap-group-label muted">${sec.label}</div>
        ${sec.items.map((it) => html`${rowFn(it, idx++)}${it.missFooter ? this._missFooter(it.missFooter, true) : ''}`)}
      `)}</div>`;
    }

    const completions = items.filter((it) => it.kind === "completion").map((it) => it.completion);
    const pendingCount = items.filter((it) => it.kind !== "owed").length + (items.hiddenMisses || 0);
    return html`<ha-card class="tmd" style="--hd:${hd}">
      ${this._designHeader(hd, pendingCount, completions)}
      <div class="tmd-bd">${body}</div>
      ${this._renderReview()}
      ${this._renderRejectSheet()}
      ${this._renderCompare()}
    </ha-card>`;
  }

  _designHeader(hd, count, completions = []) {
    const title = this.config.title || this._t('approvals.default_title');
    return html`
      <div class="tmd-hd">
        <span class="ic">✅</span>
        <span class="tt">${title}</span>
        ${completions.length > 0
          ? html`<button class="approve-all-btn" ?disabled="${this._loading['__all__']}"
              @click="${() => this._handleApproveAll(completions)}">${this._loading['__all__']
                ? html`<span class="btn-spinner"></span>${this._t('approvals.approve_all_busy')}`
                : this._t('approvals.approve_all')}</button>`
          : ""}
        ${count > 0 ? html`<span class="cnt">${count}</span>` : ""}
      </div>`;
  }

  // Approve/reject (or miss-review) buttons wired to the EXISTING handlers,
  // varying only label/shape per design.
  _designActions(it, shape) {
    const isLoading = !!this._loading[it.id];
    if (it.kind === "completion") {
      const approve = () => this._handleApprove(it.completion);
      const reject = () => this._handleReject(it.completion);
      return this._apActionPair(approve, reject, isLoading, shape, it.completion);
    }
    if (it.kind === "swap" && it.loanChildId) {
      const approve = () => this._callLoanService("approve_loan", it.loanChildId);
      const reject = () => this._callLoanService("decline_loan", it.loanChildId);
      return this._apActionPair(approve, reject, isLoading, shape);
    }
    if (it.kind === "swap") {
      const approve = () => this._callSwapService("approve_swap", it.id);
      const reject = () => this._callSwapService("reject_swap", it.id);
      return this._apActionPair(approve, reject, isLoading, shape);
    }
    if (it.kind === "claim") {
      const approve = () => this._handleApproveReward(it.id);
      const reject = () => this._handleRejectReward(it.id, it.title, it.childName);
      return this._apActionPair(approve, reject, isLoading, shape);
    }
    if (it.kind === "owed") {
      const done = () => this._handleRewardDelivered(it.id);
      if (shape === "round") {
        return html`<button class="btn good sm round" ?disabled="${isLoading}"
          title="${this._t('approvals.owed_delivered')}" @click="${done}">🎁</button>`;
      }
      return html`<button class="btn good ${shape === "ghost" ? "sm" : ""}" style="${shape === "full" ? "flex:1" : ""}"
        ?disabled="${isLoading}" @click="${done}">🎁 ${this._t('approvals.owed_delivered')}</button>`;
    }
    // mandatory miss: apply penalty (if any) / postpone / dismiss. Always
    // labelled, even in the round-button layout: a tooltip never shows on a
    // phone or tablet (#1271).
    const sm = shape === "sm" || shape === "round" ? "sm" : "";
    return html`
      ${it.penalty > 0 ? html`<button class="btn bad ${sm}" ?disabled="${isLoading}"
        @click="${() => this._handleApplyPenalty(it.id)}">${this._t('approvals.apply_penalty')}</button>` : ""}
      <button class="btn ghost ${sm}" ?disabled="${isLoading}"
        @click="${() => this._handlePostpone(it.id)}">${this._t('approvals.postpone')}</button>
      <button class="btn good ${sm}" ?disabled="${isLoading}"
        @click="${() => this._handleDismiss(it.id)}">${this._t('approvals.dismiss')}</button>`;
  }

  _apActionPair(approve, reject, isLoading, shape, completion = null) {
    const adjust = completion
      ? html`${shape === "round" ? "" : this._renderStars(completion)}<button class="btn ghost sm ${shape === "round" ? "round" : ""}" ?disabled="${isLoading}"
          title="${this._t('approvals.award_label')}"
          @click="${() => this._openReview(completion)}">${this._reviewGlyph(completion)}</button>`
      : "";
    if (shape === "round") {
      return html`
        ${adjust}
        <button class="btn good sm round" ?disabled="${isLoading}"
          title="${this._t('approvals.approve')}" @click="${approve}">✓</button>
        <button class="btn bad sm round" ?disabled="${isLoading}"
          title="${this._t('approvals.reject')}" @click="${reject}">✕</button>`;
    }
    if (shape === "ghost") {
      return html`
        ${adjust}
        <button class="btn good sm" ?disabled="${isLoading}" @click="${approve}">${this._t('approvals.approve')}</button>
        <button class="btn ghost sm" ?disabled="${isLoading}" @click="${reject}">${this._t('approvals.reject')}</button>`;
    }
    return html`
      ${adjust}
      <button class="btn good" style="flex:1" ?disabled="${isLoading}" @click="${approve}">👍 ${this._t('approvals.approve')}</button>
      <button class="btn bad" style="flex:1" ?disabled="${isLoading}" @click="${reject}">👎 ${this._t('approvals.reject')}</button>`;
  }

  _apPhotoDesigned(it, cls) {
    const photoUrl = this._photoHref(it.photo);
    const ref = it.kind === "completion" ? it.reference : "";
    if (it.kind !== "completion" || !(photoUrl || ref)) {
      return (it.kind === "claim" || it.kind === "owed" || it.kind === "swap") && it.icon
        ? html`<div class="${cls}"><ha-icon icon="${it.icon}"></ha-icon></div>`
        : "";
    }
    const cap = this._photoCaption(it.title, it.childName, it.completedAt);
    const open = (e) => ref ? this._openCompare(e, ref, photoUrl, cap) : this._openPhoto(e, photoUrl, cap);
    return html`
      ${ref ? html`<a class="ap-d-photo-link ap-ref-link" href="${ref}" target="_blank" rel="noopener" @click="${open}"
        title="${this._t('approvals.reference_title')}"><div class="${cls} ap-ref"><img src="${ref}" alt=""><span class="ap-ref-badge">★</span></div></a>` : ""}
      ${photoUrl ? html`<a class="ap-d-photo-link" href="${photoUrl}" target="_blank" rel="noopener"
        @click="${open}"
        title="${this._t('approvals.view_photo')}"><div class="${cls}"><img src="${photoUrl}" alt=""></div></a>` : ""}`;
  }

  /* ── Reference photo: "what done looks like" beside the child's photo ── */

  _openCompare(e, reference, photo, caption) {
    if (e) e.preventDefault();
    this._compare = { reference, photo, caption };
    this.requestUpdate();
  }

  _renderCompare() {
    const cmp = this._compare;
    if (!cmp) return "";
    const close = () => { this._compare = null; this.requestUpdate(); };
    return html`
      <div class="tm-rv-overlay ap-cmp-overlay" @click="${close}">
        <div class="ap-cmp" role="dialog" aria-modal="true" aria-label="${cmp.caption}" @click="${(e) => e.stopPropagation()}">
          <div class="ap-cmp-head">
            <span>${cmp.caption}</span>
            <button class="ap-cmp-close" aria-label="${this._t('common.close')}" @click="${close}">✕</button>
          </div>
          <div class="ap-cmp-grid ${cmp.photo ? "" : "single"}">
            <figure>
              <img src="${cmp.reference}" alt="">
              <figcaption>★ ${this._t('approvals.reference_label')}</figcaption>
            </figure>
            ${cmp.photo ? html`<figure>
              <img src="${cmp.photo}" alt="">
              <figcaption>📷 ${this._t('approvals.evidence_label')}</figcaption>
            </figure>` : ""}
          </div>
          ${cmp.photo ? "" : html`<div class="ap-cmp-note">${this._t('approvals.reference_no_photo')}</div>`}
        </div>
      </div>`;
  }

  // Build "Chore · Child · date" for the lightbox caption from whatever row
  // fields are present (any missing part is dropped).
  _photoCaption(chore, child, iso) {
    let when = "";
    if (iso) {
      const d = new Date(iso);
      if (!isNaN(d)) when = d.toLocaleString(...__tmDateArgs(this.hass, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" }, "datetime"));
    }
    return [chore, child, when].filter(Boolean).join(" · ");
  }

  // Open the shared in-page lightbox; fall through to the href (new tab) if the
  // shared design layer somehow isn't loaded.
  _openPhoto(e, url, caption) {
    if (window.__taskmate_lightbox) {
      e.preventDefault();
      window.__taskmate_lightbox(url, caption, this._t("common.close"));
    }
  }

  // A mandatory miss's day, window and progress (#1271); for a chore, what
  // the child wrote and the points they suggested (#1279); nothing otherwise.
  _apContext(it) {
    if (it.kind === "completion") return html`${this._childNote(it.completion)}${this._aiAdvice(it.completion)}`;
    if (!it.context || !it.context.length) return "";
    return html`${it.context.map((line) => html`<div class="muted ap-miss-ctx">${line}</div>`)}`;
  }

  // The child's own description and estimate, on the row itself (#1279):
  // before this they only showed inside the ✍️ review sheet. Clamped to three
  // lines here; the sheet shows the whole text.
  _childNote(completion) {
    if (!completion) return "";
    const note = completion.note || "";
    const suggested = completion.suggested_points || 0;
    if (!note && !suggested) return "";
    return html`
      ${note ? html`<div class="ap-kid-note" title="${note}"><span class="ap-kid-note-lbl">${this._t('approvals.child_said')}</span> “${note}”</div>` : ""}
      ${suggested ? html`<div class="muted ap-kid-sugg">${this._t('approvals.suggested', { points: __tmNum(this.hass, suggested) })}</div>` : ""}`;
  }

  // AI photo check: what Home Assistant's AI made of the photo. Advice for
  // the parent, shown beside the photo; the buttons still decide. The verdict
  // is one of a fixed set and the reason is the model's own words, rendered
  // as text. Nothing shows for a completion that was never checked.
  _aiAdvice(completion) {
    const advice = aiAdvice(completion);
    if (!advice) return "";
    return html`<div class="ap-ai">
      <span class="ap-ai-chip ap-ai-${advice.kind}" title="${this._t('approvals.ai_hint')}">🤖 ${this._t(advice.label)}</span>${advice.reason ? html` <span class="ap-ai-reason">“${advice.reason}”</span>` : ""}
    </div>`;
  }

  // The points on a designed row, signed by what approving it does: a chore
  // earns them, a missed chore's penalty takes them. A reward shows its plain
  // cost. "" when there is nothing to show.
  _apPoints(it) {
    if (it.kind === "swap" || (it.kind === "miss" && !(it.points > 0))) return "";
    const sign = { completion: "+", miss: "−" }[it.kind] || "";
    return `${sign}${__tmNum(this.hass, it.points)}`;
  }

  _apPlayroom(it, i) {
    const tone = this._designTone(i);
    return html`
      <div class="ap-pl-item" style="--ac:${tone}">
        <div class="row">
          ${this._av(it.childName, this._childAvatar(it.childId), tone, 40)}
          <div style="flex:1;min-width:0">
            <div class="ap-pl-title">${it.title}</div>
            <div class="muted ap-pl-sub">${it.kind === "swap" ? it.sub : it.childName}${it.quantity ? html` · 🔢 ${it.quantity}` : ""}${it.kind === "owed" ? html` · ${this._owedFor(it.daysOwed)}` : ""}</div>
          ${this._apContext(it)}
          </div>
          ${this._apPhotoDesigned(it, "ap-pl-photo")}
          ${this._apPoints(it) === "" ? "" : html`<div class="chip ${it.kind === "miss" ? "ap-pen" : "ap-gold"}">${this._apPoints(it)} <ha-icon style="--mdc-icon-size:1.1em;vertical-align:-0.15em" icon="${this._pointsIcon()}"></ha-icon></div>`}
        </div>
        <div class="row" style="margin-top:11px;gap:8px;flex-wrap:wrap">
          ${this._designActions(it, "full")}
        </div>
      </div>`;
  }

  _apConsole(it, i) {
    const tone = this._designTone(i);
    return html`
      <div class="row ap-cn-item ${it.kind === "miss" ? "miss" : ""}" style="--ac:${tone}">
        ${this._av(it.childName, this._childAvatar(it.childId), tone, 34)}
        <div style="flex:1;min-width:0">
          <div class="ap-cn-title">${it.title}</div>
          <div class="muted num ap-cn-sub">${(it.childName || '').toUpperCase()}${it.kind === "swap" ? (it.sub ? html` · ${it.sub}` : "") : html` · ${it.kind === "owed" ? this._owedFor(it.daysOwed) : this._apPoints(it) === "" ? this._t('approvals.no_penalty') : html`${this._apPoints(it)} ${this._t('common.xp')}`}`}${it.quantity ? html` · ${it.quantity}` : ""}</div>
          ${this._apContext(it)}
          ${it.kind === "completion" ? this._renderStars(it.completion, "ap-cn-stars") : ""}
        </div>
        ${this._apPhotoDesigned(it, "ap-cn-photo")}
        ${it.kind === "miss"
          ? html`<div class="ap-cn-miss-actions">${this._designActions(it, "round")}</div>`
          : this._designActions(it, "round")}
      </div>`;
  }

  _apCleanpro(it, i) {
    const tone = this._designTone(i);
    const time = it.completedAt
      ? new Date(it.completedAt).toLocaleTimeString(...__tmDateArgs(this.hass, { hour: "2-digit", minute: "2-digit" }, "time"))
      : "";
    return html`
      <div class="row ap-cp-item" style="--ac:${tone}">
        ${this._av(it.childName, this._childAvatar(it.childId), tone, 38)}
        <div class="ap-cp-mid">
          <div class="ap-cp-title">${it.title}</div>
          <div class="muted ap-cp-sub">${it.kind === "swap" ? it.sub : it.childName}${time ? html` · ${time}` : ""}${it.quantity ? html` · 🔢 ${it.quantity}` : ""}${it.kind === "owed" ? html` · ${this._owedFor(it.daysOwed)}` : ""}</div>
          ${this._apContext(it)}
        </div>
        ${this._apPhotoDesigned(it, "ap-cp-photo")}
        ${this._apPoints(it) === "" ? "" : html`<span class="chip soft ${it.kind === "miss" ? "ap-pen-soft" : "ap-gold-soft"}">${this._apPoints(it)}</span>`}
        <div class="ap-cp-actions">${this._designActions(it, "ghost")}</div>
      </div>`;
  }

  _filterByChild(completions) {
    if (!this.config.child_id) {
      return completions;
    }
    return completions.filter(
      (c) => c.child_id === this.config.child_id
    );
  }

  _filterClaimsByChild(claims) {
    if (!this.config.child_id) return claims;
    return claims.filter((c) => c.child_id === this.config.child_id);
  }

  // ---- chore swaps (#1275) ---------------------------------------------
  /** Pending swap requests, limited to the configured child (either side). */
  _swapRequests(attrs) {
    const list = Array.isArray(attrs.swap_requests) ? attrs.swap_requests : [];
    const only = this.config.child_id;
    if (!only) return list;
    return list.filter((r) => r.child_id === only || r.from_child_id === only);
  }

  _swapText(swap) {
    return this._t('approvals.swap_request_text', { child: swap.child_name || "", chore: swap.chore_name || "" });
  }

  _swapFrom(swap) {
    return swap.from_child_name ? this._t('approvals.swap_from', { name: swap.from_child_name }) : "";
  }

  _renderSwapRequests(swaps) {
    return html`
      <div class="day-group">
        <div class="day-header">
          <ha-icon icon="mdi:swap-horizontal" style="--mdc-icon-size: 18px; vertical-align: -3px; margin-inline-end: 6px;"></ha-icon>
          ${this._t('approvals.swap_section')}
        </div>
        ${swaps.map((swap) => this._renderSwapItem(swap))}
      </div>
    `;
  }

  _renderSwapItem(swap) {
    const id = swap.request_id;
    const isLoading = this._loading[id];
    const from = this._swapFrom(swap);
    return html`
      <div class="approval-item ${isLoading ? 'loading' : ''}">
        <div class="action-buttons left">
          <button
            class="action-button reject ${isLoading ? 'loading' : ''}"
            @click="${() => this._callSwapService('reject_swap', id)}"
            title="${this._t('approvals.reject')}"
            ?disabled="${isLoading}"
          >
            <ha-icon icon="mdi:close"></ha-icon>
          </button>
        </div>
        <div class="item-info">
          <span class="chore-name swap-text">${this._swapText(swap)}</span>
          <div class="item-details">
            <span class="child-name">
              <ha-icon icon="mdi:swap-horizontal"></ha-icon>
              ${from || (swap.child_name || '')}
            </span>
          </div>
        </div>
        <div class="action-buttons right">
          <button
            class="action-button approve ${isLoading ? 'loading' : ''}"
            @click="${() => this._callSwapService('approve_swap', id)}"
            title="${this._t('approvals.approve')}"
            ?disabled="${isLoading}"
          >
            <ha-icon icon="mdi:check"></ha-icon>
          </button>
        </div>
      </div>
    `;
  }

  // ---- points loans ----------------------------------------------------
  /** Loan requests waiting for a parent, limited to the configured child. */
  _loanRequests(attrs) {
    const list = Array.isArray(attrs.loan_requests) ? attrs.loan_requests : [];
    const only = this.config.child_id;
    return only ? list.filter((r) => r.child_id === only) : list;
  }

  /** One per child, so the child is the key (prefixed: ids share _loading). */
  _loanKey(loan) {
    return `loan_${loan.child_id}`;
  }

  _loanText(loan) {
    return this._t('approvals.loan_request_text', {
      child: loan.child_name || "",
      points: __tmNum(this.hass, loan.amount || 0),
      points_name: this._pointsName(),
    });
  }

  _loanFor(loan) {
    return loan.reward_name ? this._t('approvals.loan_for', { reward: loan.reward_name }) : "";
  }

  _renderLoanRequests(loans) {
    return html`
      <div class="day-group">
        <div class="day-header">
          <ha-icon icon="mdi:bank-outline" style="--mdc-icon-size: 18px; vertical-align: -3px; margin-inline-end: 6px;"></ha-icon>
          ${this._t('approvals.loan_section')}
        </div>
        ${loans.map((loan) => this._renderLoanItem(loan))}
      </div>
    `;
  }

  _renderLoanItem(loan) {
    const key = this._loanKey(loan);
    const isLoading = this._loading[key];
    const why = this._loanFor(loan);
    return html`
      <div class="approval-item ${isLoading ? 'loading' : ''}">
        <div class="action-buttons left">
          <button
            class="action-button reject ${isLoading ? 'loading' : ''}"
            @click="${() => this._callLoanService('decline_loan', loan.child_id)}"
            title="${this._t('approvals.reject')}"
            ?disabled="${isLoading}"
          >
            <ha-icon icon="mdi:close"></ha-icon>
          </button>
        </div>
        <div class="item-info">
          <span class="chore-name swap-text">${this._loanText(loan)}</span>
          <div class="item-details">
            <span class="child-name">
              <ha-icon icon="mdi:bank-outline"></ha-icon>
              ${why || (loan.child_name || '')}
            </span>
          </div>
        </div>
        <div class="action-buttons right">
          <button
            class="action-button approve ${isLoading ? 'loading' : ''}"
            @click="${() => this._callLoanService('approve_loan', loan.child_id)}"
            title="${this._t('approvals.approve')}"
            ?disabled="${isLoading}"
          >
            <ha-icon icon="mdi:check"></ha-icon>
          </button>
        </div>
      </div>
    `;
  }

  async _callLoanService(service, childId) {
    const key = `loan_${childId}`;
    if (this._loading[key]) return;
    this._loading = { ...this._loading, [key]: true };
    this.requestUpdate();
    try {
      await this.hass.callService('taskmate', service, { child_id: childId });
    } catch (error) {
      console.error(`Failed to call ${service}:`, error);
      if (this.hass.callService) {
        this.hass.callService('persistent_notification', 'create', {
          title: this._t('approvals.error_title'),
          message: this._t('approvals.error_failed', { message: this._errText(error) }),
          notification_id: `taskmate_error_${key}`,
        });
      }
    } finally {
      this._loading = { ...this._loading, [key]: false };
      this.requestUpdate();
    }
  }

  async _callSwapService(service, requestId) {
    if (this._loading[requestId]) return;
    this._loading = { ...this._loading, [requestId]: true };
    this.requestUpdate();
    try {
      await this.hass.callService('taskmate', service, { request_id: requestId });
    } catch (error) {
      console.error(`Failed to call ${service}:`, error);
      if (this.hass.callService) {
        this.hass.callService('persistent_notification', 'create', {
          title: this._t('approvals.error_title'),
          message: this._t('approvals.error_failed', { message: this._errText(error) }),
          notification_id: `taskmate_error_${requestId}`,
        });
      }
    } finally {
      this._loading = { ...this._loading, [requestId]: false };
      this.requestUpdate();
    }
  }

  _renderRewardClaims(claims) {
    return html`
      <div class="day-group">
        <div class="day-header">
          <ha-icon icon="mdi:gift-outline" style="--mdc-icon-size: 18px; vertical-align: -3px; margin-inline-end: 6px;"></ha-icon>
          ${this._t('approvals.reward_claims_section')}
        </div>
        ${claims.map((claim) => this._renderClaimItem(claim))}
      </div>
    `;
  }

  _renderClaimItem(claim) {
    const claimId = claim.claim_id || claim.id;
    const isLoading = this._loading[claimId];
    const rewardName = claim.reward_name || '';
    const childName = claim.child_name || '';
    const cost = claim.cost ?? 0;

    return html`
      <div class="approval-item ${isLoading ? 'loading' : ''}">
        <div class="action-buttons left">
          <button
            class="action-button reject ${isLoading ? 'loading' : ''}"
            @click="${() => this._handleRejectReward(claimId, rewardName, childName)}"
            title="${this._t('approvals.reject')}"
            ?disabled="${isLoading}"
          >
            <ha-icon icon="mdi:close"></ha-icon>
          </button>
        </div>
        <div class="item-info">
          <span class="chore-name">
            <ha-icon icon="${claim.reward_icon || 'mdi:gift'}" style="--mdc-icon-size: 16px; vertical-align: -3px; margin-inline-end: 4px;"></ha-icon>
            ${rewardName}${claim.recipient_name ? ` · 🎁 ${claim.recipient_name}` : ''}
          </span>
          <div class="item-details">
            <span class="child-name">
              <ha-icon icon="mdi:account"></ha-icon>
              ${childName}
            </span>
            <span class="points-badge">
              <ha-icon icon="${this._pointsIcon()}"></ha-icon>
              ${__tmNum(this.hass, cost)}
            </span>
          </div>
        </div>
        <div class="action-buttons right">
          <button
            class="action-button approve ${isLoading ? 'loading' : ''}"
            @click="${() => this._handleApproveReward(claimId)}"
            title="${this._t('approvals.approve')}"
            ?disabled="${isLoading}"
          >
            <ha-icon icon="mdi:check"></ha-icon>
          </button>
        </div>
      </div>
    `;
  }

  async _handleApproveReward(claimId) {
    await this._callClaimService('approve_reward', claimId);
  }

  _handleRejectReward(claimId, name = "", childName = "") {
    this._openRejectSheet({ kind: "reward", id: claimId, name, childName });
  }

  async _callClaimService(service, claimId, extra = null) {
    if (this._loading[claimId]) return;
    this._loading = { ...this._loading, [claimId]: true };
    this.requestUpdate();
    try {
      await this.hass.callService('taskmate', service, { claim_id: claimId, ...(extra || {}) });
    } catch (error) {
      console.error(`Failed to call ${service}:`, error);
      if (this.hass.callService) {
        this.hass.callService('persistent_notification', 'create', {
          title: this._t('approvals.error_title'),
          message: this._t('approvals.error_failed', { message: this._errText(error) }),
          notification_id: `taskmate_error_${claimId}`,
        });
      }
    } finally {
      this._loading = { ...this._loading, [claimId]: false };
      this.requestUpdate();
    }
  }

  // ---- reward fulfilment (#1098) ----------------------------------------
  /** Redeemed rewards still to hand over, from either sensor, filtered like the claims. */
  _owedRewards(entity, attrs) {
    const list = (entity && entity.attributes && entity.attributes.owed_rewards) || attrs.owed_rewards || [];
    return this._filterClaimsByChild(Array.isArray(list) ? list : []);
  }

  _owedFor(days) {
    const n = Number(days) || 0;
    if (n <= 0) return this._t('approvals.owed_today');
    return this._t(n === 1 ? 'approvals.owed_days_one' : 'approvals.owed_days', { count: n });
  }

  _renderOwedRewards(owed) {
    return html`
      <div class="day-group ap-owed">
        <div class="day-header">
          <ha-icon icon="mdi:gift-open-outline" style="--mdc-icon-size: 18px; vertical-align: -3px; margin-inline-end: 6px;"></ha-icon>
          ${this._t('approvals.owed_section')}
        </div>
        ${owed.map((o) => this._renderOwedItem(o))}
      </div>
    `;
  }

  _renderOwedItem(o) {
    const isLoading = this._loading[o.claim_id];
    return html`
      <div class="approval-item owed ${isLoading ? 'loading' : ''}">
        <div class="item-info">
          <span class="chore-name">
            <ha-icon icon="${o.reward_icon || 'mdi:gift'}" style="--mdc-icon-size: 16px; vertical-align: -3px; margin-inline-end: 4px;"></ha-icon>
            ${o.reward_name || ''}
          </span>
          <div class="item-details">
            <span class="child-name">
              <ha-icon icon="mdi:account"></ha-icon>
              ${o.child_name || ''}
            </span>
            <span class="owed-since">${this._owedFor(o.days_owed)}</span>
          </div>
        </div>
        <div class="action-buttons right">
          <button
            class="action-button approve delivered ${isLoading ? 'loading' : ''}"
            @click="${() => this._handleRewardDelivered(o.claim_id)}"
            title="${this._t('approvals.owed_delivered')}"
            ?disabled="${isLoading}"
          >
            <ha-icon icon="mdi:gift-open"></ha-icon>
            <span class="delivered-label">${this._t('approvals.owed_delivered')}</span>
          </button>
        </div>
      </div>
    `;
  }

  async _handleRewardDelivered(claimId) {
    await this._callClaimService('mark_reward_delivered', claimId);
  }

  // ---- mandatory-miss review (#532) ------------------------------------
  _filterMissesByChild(misses, attrs = {}) {
    // Reviewed in the admin panel only (#1259): the card leaves them out.
    if (attrs && attrs.miss_review_location === 'panel') return [];
    if (!this.config.child_id) return misses;
    return misses.filter((m) => m.child_id === this.config.child_id);
  }

  // What a parent needs to judge a miss (#1271): the day and window it was
  // missed in, and how far the child got with a choice set or weekly target.
  _missContext(miss) {
    const lines = [];
    const day = this._missDay(miss.due_date);
    if (day) {
      const date = this._missDate(day, { weekday: 'short', day: 'numeric', month: 'short' });
      const period = this._missPeriod(miss);
      lines.push(period
        ? this._t('approvals.missed_on_period', { date, period })
        : this._t('approvals.missed_on', { date }));
    }
    if (miss.set_id && miss.set_min != null) {
      lines.push(this._t('approvals.choice_set_missed', { done: __tmNum(this.hass, miss.set_done || 0), min: __tmNum(this.hass, miss.set_min) }));
    }
    if (miss.weekly_target > 0 && day) {
      // Monday-anchored, like the weekly target itself.
      const start = new Date(day);
      start.setDate(day.getDate() - ((day.getDay() + 6) % 7));
      const end = new Date(start);
      end.setDate(start.getDate() + 6);
      const opts = { day: 'numeric', month: 'short' };
      lines.push(this._t('approvals.weekly_target_missed', {
        done: __tmNum(this.hass, miss.weekly_done || 0),
        target: __tmNum(this.hass, miss.weekly_target),
        week: `${this._missDate(start, opts)}–${this._missDate(end, opts)}`,
      }));
    }
    return lines;
  }

  // due_date is a plain ISO day; parse it as a local date so it never shifts
  // to the day before west of UTC.
  _missDay(iso) {
    const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso || '');
    return m ? new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3])) : null;
  }

  _missDate(day, opts) {
    return day.toLocaleDateString(...__tmDateArgs(this.hass, opts, 'date'));
  }

  // A set time is already named in the chore title; a renamed period comes
  // from the server; the built-in ones are translated here.
  _missPeriod(miss) {
    if (miss.set_id || miss.time_id || miss.period_id === 'set_time') return '';
    if (miss.period_name) return miss.period_name;
    if (['anytime', 'morning', 'afternoon', 'evening', 'night'].includes(miss.period_id)) {
      return this._t(`common.${miss.period_id}`);
    }
    return '';
  }

  _renderMandatoryMisses(misses) {
    return html`
      <div class="day-group">
        <div class="day-header">
          <ha-icon icon="mdi:alert-octagon-outline" style="--mdc-icon-size: 18px; vertical-align: -3px; margin-inline-end: 6px;"></ha-icon>
          ${this._t('approvals.mandatory_section')}
        </div>
        <div class="miss-help">${this._t('approvals.miss_help')}</div>
        ${this._shownMisses(misses).map((miss) => this._renderMissItem(miss))}
        ${this._missFooter(misses, false)}
      </div>
    `;
  }

  // The first MISS_PREVIEW misses, or all of them once "Show more" is open.
  _shownMisses(misses) {
    return this._missesOpen ? misses : misses.slice(0, MISS_PREVIEW);
  }

  _missFooter(misses, designed) {
    if (misses.length < 2) return '';
    return html`<div class="miss-footer">${this._missToggle(misses.length, designed)}${this._dismissAllButton(misses, designed)}</div>`;
  }

  // One tap for a pile of misses. A single miss has its own Dismiss.
  _dismissAllButton(misses, designed) {
    const busy = !!this._loading['__misses__'];
    return html`<button class="miss-dismiss-all ${designed ? 'btn ghost sm' : ''}" ?disabled="${busy}"
      @click="${() => this._handleDismissAll(misses)}">${busy ? html`<span class="btn-spinner"></span>` : ''}${this._t('approvals.dismiss_all')}</button>`;
  }

  // "Show N more" under the misses, "Show fewer" once open. Nothing when
  // they all fit.
  _missToggle(total, designed) {
    if (total <= MISS_PREVIEW) return '';
    const label = this._missesOpen
      ? this._t('approvals.misses_show_less')
      : this._t('approvals.misses_show_more', { count: __tmNum(this.hass, total - MISS_PREVIEW) });
    return html`<button class="miss-more ${designed ? 'btn ghost sm' : ''}" aria-expanded="${this._missesOpen ? 'true' : 'false'}"
      @click="${() => { this._missesOpen = !this._missesOpen; }}">${label}</button>`;
  }

  _renderMissItem(miss) {
    const missId = miss.id;
    const isLoading = this._loading[missId];
    const choreName = miss.chore_name || '';
    const childName = miss.child_name || '';
    const penalty = miss.penalty_points ?? 0;

    return html`
      <div class="approval-item mandatory ${isLoading ? 'loading' : ''}">
        <div class="item-info">
          <span class="chore-name">
            <ha-icon icon="mdi:alert-circle-outline" style="--mdc-icon-size: 16px; vertical-align: -3px; margin-inline-end: 4px;"></ha-icon>
            ${choreName}
          </span>
          <div class="item-details">
            <span class="child-name">
              <ha-icon icon="mdi:account"></ha-icon>
              ${childName}
            </span>
          </div>
          ${this._missContext(miss).map((line) => html`<span class="miss-context">${line}</span>`)}
          ${penalty > 0
            ? html`<span class="penalty-note">${this._t('approvals.penalty_points', { points: __tmNum(this.hass, penalty), pointsName: this._pointsName() })}</span>`
            : html`<span class="penalty-note none">${this._t('approvals.no_penalty')}</span>`}
        </div>
        <div class="action-buttons miss-actions">
          ${penalty > 0 ? html`
            <button
              class="action-button labelled penalty ${isLoading ? 'loading' : ''}"
              @click="${() => this._handleApplyPenalty(missId)}"
              ?disabled="${isLoading}"
            >
              <ha-icon icon="mdi:alert-circle"></ha-icon>
              <span>${this._t('approvals.apply_penalty')}</span>
            </button>
          ` : ''}
          <button
            class="action-button labelled postpone ${isLoading ? 'loading' : ''}"
            @click="${() => this._handlePostpone(missId)}"
            ?disabled="${isLoading}"
          >
            <ha-icon icon="mdi:clock-plus-outline"></ha-icon>
            <span>${this._t('approvals.postpone')}</span>
          </button>
          <button
            class="action-button labelled dismiss ${isLoading ? 'loading' : ''}"
            @click="${() => this._handleDismiss(missId)}"
            ?disabled="${isLoading}"
          >
            <ha-icon icon="mdi:check"></ha-icon>
            <span>${this._t('approvals.dismiss')}</span>
          </button>
        </div>
      </div>
    `;
  }

  async _handleApplyPenalty(missId) {
    await this._callMissService('apply_mandatory_penalty', missId);
  }

  async _handlePostpone(missId) {
    await this._callMissService('postpone_mandatory_chore', missId);
  }

  async _handleDismiss(missId) {
    await this._callMissService('dismiss_mandatory_chore', missId);
  }

  // Sends the ids on this card, so a card filtered to one child leaves the
  // others alone, and so does a miss that arrives while the parent confirms.
  async _handleDismissAll(misses) {
    if (this._loading['__misses__']) return;
    const ids = misses.map((m) => m.id).filter(Boolean);
    if (ids.length === 0) return;
    if (!window.confirm(this._t('approvals.dismiss_all_confirm', { count: __tmNum(this.hass, ids.length) }))) return;
    this._loading = { ...this._loading, '__misses__': true };
    this.requestUpdate();
    try {
      await this.hass.callService('taskmate', 'dismiss_all_mandatory_chores', { miss_ids: ids });
      this._missesOpen = false;
    } catch (error) {
      console.error('Failed to dismiss all:', error);
      this.hass.callService('persistent_notification', 'create', {
        title: this._t('approvals.error_title'),
        message: this._t('approvals.error_failed', { message: this._errText(error) }),
        notification_id: 'taskmate_error_dismiss_all',
      });
    } finally {
      this._loading = { ...this._loading, '__misses__': false };
      this.requestUpdate();
    }
  }

  async _callMissService(service, missId) {
    if (this._loading[missId]) return;
    this._loading = { ...this._loading, [missId]: true };
    this.requestUpdate();
    try {
      await this.hass.callService('taskmate', service, { miss_id: missId });
    } catch (error) {
      console.error(`Failed to call ${service}:`, error);
      if (this.hass.callService) {
        this.hass.callService('persistent_notification', 'create', {
          title: this._t('approvals.error_title'),
          message: this._t('approvals.error_failed', { message: this._errText(error) }),
          notification_id: `taskmate_error_${missId}`,
        });
      }
    } finally {
      this._loading = { ...this._loading, [missId]: false };
      this.requestUpdate();
    }
  }

  _groupByDay(completions) {
    const groups = {};

    completions.forEach((completion) => {
      const date = new Date(completion.completed_at);
      const dayKey = this._getDayKey(date);

      if (!groups[dayKey]) {
        groups[dayKey] = {
          label: this._getDayLabel(date),
          date: date,
          timeCategories: {},
        };
      }

      const timeCategory = completion.time_category || "anytime";
      if (!groups[dayKey].timeCategories[timeCategory]) {
        groups[dayKey].timeCategories[timeCategory] = [];
      }
      groups[dayKey].timeCategories[timeCategory].push(completion);
    });

    // Sort groups by date (most recent first)
    const sortedGroups = Object.entries(groups).sort(
      ([, a], [, b]) => b.date - a.date
    );

    return sortedGroups;
  }

  _getTimezone() {
    // Get timezone from Home Assistant config, fallback to browser timezone
    return this.hass?.config?.time_zone || Intl.DateTimeFormat().resolvedOptions().timeZone;
  }

  _formatDateInTimezone(date, options = {}) {
    const timezone = this._getTimezone();
    return date.toLocaleDateString(...__tmDateArgs(this.hass, { ...options, timeZone: timezone }));
  }

  _getDatePartsInTimezone(date) {
    const timezone = this._getTimezone();
    // Get year, month, day in the HA timezone
    const formatter = new Intl.DateTimeFormat("en-CA", {
      timeZone: timezone,
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
    });
    // en-CA formats as YYYY-MM-DD
    const dateStr = formatter.format(date);
    const [year, month, day] = dateStr.split("-").map(Number);
    return { year, month, day };
  }

  _getDayKey(date) {
    // Use HA timezone to determine the day key
    const { year, month, day } = this._getDatePartsInTimezone(date);
    return `${year}-${String(month).padStart(2, "0")}-${String(day).padStart(2, "0")}`;
  }

  _getDayLabel(date) {
    // Get today's date parts in HA timezone
    const now = new Date();
    const todayParts = this._getDatePartsInTimezone(now);
    const dateParts = this._getDatePartsInTimezone(date);

    // Calculate yesterday in HA timezone
    const yesterdayDate = new Date(now);
    yesterdayDate.setDate(yesterdayDate.getDate() - 1);
    const yesterdayParts = this._getDatePartsInTimezone(yesterdayDate);

    // Compare date parts
    const isToday =
      dateParts.year === todayParts.year &&
      dateParts.month === todayParts.month &&
      dateParts.day === todayParts.day;

    const isYesterday =
      dateParts.year === yesterdayParts.year &&
      dateParts.month === yesterdayParts.month &&
      dateParts.day === yesterdayParts.day;

    if (isToday) {
      return this._t('common.today');
    } else if (isYesterday) {
      return this._t('common.yesterday');
    } else {
      return this._formatDateInTimezone(date, {
        month: "short",
        day: "numeric",
      });
    }
  }

  // User-defined periods from the overview sensor; legacy fixed four when
  // the integration hasn't published time_periods yet.
  _getTimePeriods() {
    const entity = this.hass?.states?.[this.config?.entity];
    const attrs = (window.__taskmate_attrs && window.__taskmate_attrs(this.hass, this.config?.entity))
      || entity?.attributes || {};
    if (Array.isArray(attrs.time_periods) && attrs.time_periods.length) {
      return attrs.time_periods.filter(p => p && p.id);
    }
    return [
      { id: "morning",   label: "", icon: "mdi:weather-sunset-up" },
      { id: "afternoon", label: "", icon: "mdi:weather-sunny" },
      { id: "evening",   label: "", icon: "mdi:weather-sunset-down" },
      { id: "night",     label: "", icon: "mdi:weather-night" },
    ];
  }

  _getTimeCategoryIcon(category) {
    const period = this._getTimePeriods().find(p => p.id === category);
    if (period && period.icon) return period.icon;
    const icons = {
      morning: "mdi:weather-sunset-up",
      afternoon: "mdi:weather-sunny",
      evening: "mdi:weather-sunset-down",
      night: "mdi:weather-night",
      anytime: "mdi:clock-outline",
    };
    return icons[category] || icons.anytime;
  }

  _getTimeCategoryLabel(category) {
    const period = this._getTimePeriods().find(p => p.id === category);
    if (period && period.label) return period.label;
    const keyMap = {
      morning: 'common.morning',
      afternoon: 'common.afternoon',
      evening: 'common.evening',
      night: 'common.night',
      anytime: 'common.anytime',
    };
    return keyMap[category] ? this._t(keyMap[category]) : category;
  }

  _getTimeCategoryOrder(category) {
    const ids = this._getTimePeriods().map(p => p.id);
    const idx = ids.indexOf(category);
    if (idx >= 0) return idx;
    return category === "anytime" ? ids.length : ids.length + 1;
  }

  _renderEmptyState() {
    return html`
      <div class="empty-state">
        <ha-icon icon="mdi:check-circle-outline"></ha-icon>
        <div class="message">${this._t('approvals.all_caught_up')}</div>
        <div class="submessage">${this._t('approvals.no_pending_approvals')}</div>
      </div>
    `;
  }

  _renderApprovals(groupedByDay) {
    return html`
      ${groupedByDay.map(
        ([, dayGroup]) => html`
          <div class="day-group">
            <div class="day-header">${dayGroup.label}</div>
            ${this._renderTimeCategories(dayGroup.timeCategories)}
          </div>
        `
      )}
    `;
  }

  _renderTimeCategories(timeCategories) {
    const sortedCategories = Object.entries(timeCategories).sort(
      ([a], [b]) => this._getTimeCategoryOrder(a) - this._getTimeCategoryOrder(b)
    );

    return html`
      ${sortedCategories.map(
        ([category, completions]) => html`
          <div class="time-group">
            <div class="time-header">
              <ha-icon icon="${this._getTimeCategoryIcon(category)}"></ha-icon>
              ${this._getTimeCategoryLabel(category)}
            </div>
            ${completions.map((completion) => this._renderApprovalItem(completion))}
          </div>
        `
      )}
    `;
  }

  _renderApprovalItem(completion) {
    const isLoading = this._loading[completion.completion_id];

    return html`
      <div class="approval-item ${isLoading ? "loading" : ""}">
        <div class="action-buttons left">
          <button
            class="action-button reject ${isLoading ? "loading" : ""}"
            @click="${() => this._handleReject(completion)}"
            title="${this._t('approvals.reject')}"
            ?disabled="${isLoading}"
          >
            <ha-icon icon="mdi:close"></ha-icon>
          </button>
        </div>
        <div class="item-info">
          <span class="chore-name">${completion.chore_name}</span>
          <div class="item-details">
            <span class="child-name">
              <ha-icon icon="mdi:account"></ha-icon>
              ${completion.child_name}
            </span>
            ${completion.timed_duration_seconds > 0 ? html`
              <span class="duration-badge">
                <ha-icon icon="mdi:timer-outline"></ha-icon>
                ${this._t('approvals.timed_duration', {count: Math.floor(completion.timed_duration_seconds / 60)})}
              </span>
            ` : ''}
            ${completion.quantity ? html`
              <span class="duration-badge">
                <ha-icon icon="mdi:counter"></ha-icon>
                ${completion.quantity} ${completion.quantity_unit || ''}
              </span>
            ` : ''}
            <span class="points-badge">
              <ha-icon icon="${this._pointsIcon()}"></ha-icon>
              ${__tmNum(this.hass, completion.points)}
            </span>
            ${this._renderStars(completion)}
          </div>
          ${this._childNote(completion)}
          ${this._aiAdvice(completion)}
          ${(() => {
            const photo = this._photoHref(completion.photo_url);
            const ref = safeReferenceUrl(completion.reference_image_url);
            if (!photo && !ref) return '';
            const cap = this._photoCaption(completion.chore_name, completion.child_name, completion.completed_at);
            const open = (e) => ref ? this._openCompare(e, ref, photo, cap) : this._openPhoto(e, photo, cap);
            return html`<div class="approval-photos">
              ${ref ? html`<a class="approval-photo ap-ref" href="${ref}" target="_blank" rel="noopener" @click="${open}"
                   title="${this._t('approvals.reference_title')}">
                  <img src="${ref}" alt="" loading="lazy"><span class="ap-ref-badge">★</span>
                </a>` : ''}
              ${photo ? html`<a class="approval-photo" href="${photo}" target="_blank" rel="noopener" @click="${open}"
                   title="${this._t('approvals.view_photo')}">
                  <img src="${photo}" alt="" loading="lazy">
                </a>` : ''}
            </div>`;
          })()}
        </div>
        <div class="action-buttons right">
          <button
            class="action-button adjust"
            @click="${() => this._openReview(completion)}"
            title="${this._t('approvals.award_label')}"
            ?disabled="${isLoading}"
          >${this._reviewGlyph(completion)}</button>
          <button
            class="action-button approve ${isLoading ? "loading" : ""}"
            @click="${() => this._handleApprove(completion)}"
            title="${this._t('approvals.approve')}"
            ?disabled="${isLoading}"
          >
            <ha-icon icon="mdi:check"></ha-icon>
          </button>
        </div>
      </div>
    `;
  }

  async _handleApprove(completion) {
    const id = completion.completion_id;
    const rating = this._ratingMultipliers() ? this._ratings[id] || 0 : 0;
    await this._callService("approve_chore", id, rating ? { rating } : null);
    if (rating) this._clearRating(id);
  }

  /* ── Quality rating (#927) ────────────────────────────────────────────
     Published by the pending-approvals sensor only while the feature is on,
     so its absence is the "off" switch. Picking a star is a selection, not an
     approval — Approve still does the approving, and tapping the picked star
     again clears it back to "unrated" (100%). */

  _ratingMultipliers() {
    const attrs = (window.__taskmate_attrs && window.__taskmate_attrs(this.hass, this.config.entity))
      || this.hass?.states?.[this.config.entity]?.attributes || {};
    const m = attrs.quality_rating && attrs.quality_rating.multipliers;
    return Array.isArray(m) && m.length === 3 ? m : null;
  }

  _pickRating(completion, n) {
    const id = completion.completion_id;
    const next = this._ratings[id] === n ? 0 : n;
    this._ratings = { ...this._ratings, [id]: next };
    // In the review sheet the parent sees the number they will pay, so a star
    // rescales it there rather than silently on the server.
    if (this._review && this._review.completion.completion_id === id) {
      const input = this.renderRoot && this.renderRoot.querySelector("#tm-review-points");
      const mults = this._ratingMultipliers();
      if (input && mults) {
        const base = Number(this._review.base) || 0;
        input.value = String(Math.max(0, Math.round(next ? base * mults[next - 1] : base)));
      }
    }
  }

  _clearRating(id) {
    if (!(id in this._ratings)) return;
    const next = { ...this._ratings };
    delete next[id];
    this._ratings = next;
  }

  _renderStars(completion, extraClass = "") {
    const mults = this._ratingMultipliers();
    if (!mults || !completion) return "";
    const id = completion.completion_id;
    const sel = this._ratings[id] || 0;
    const busy = !!this._loading[id];
    return html`<span class="ap-stars ${extraClass}" role="group" aria-label="${this._t('approvals.rating_label')}">
      ${[1, 2, 3].map((n) => {
        const label = this._t('approvals.rating_star_title', { count: n, percent: Math.round(Number(mults[n - 1]) * 100) });
        // Filled vs outlined, not just gold vs grey, so the pick reads without colour.
        return html`<button type="button" class="ap-star ${n <= sel ? "on" : ""}" ?disabled="${busy}"
          aria-pressed="${n === sel ? "true" : "false"}" title="${label}" aria-label="${label}"
          @click="${(e) => { e.stopPropagation(); this._pickRating(completion, n); }}">${n <= sel ? "★" : "☆"}</button>`;
      })}
    </span>`;
  }

  _handleReject(completion) {
    this._openRejectSheet({
      kind: "chore",
      id: completion.completion_id,
      name: completion.chore_name || "",
      childName: completion.child_name || "",
    });
  }

  /* ── Reject with a reason (#976) ─────────────────────────────────────
     Reject opens a small sheet: quick-pick chips or free text, both
     optional — an empty box rejects exactly as before. Rendered from both
     the classic and the designed paths. The input is uncontrolled so a
     coordinator refresh can't wipe what the parent is typing. */

  _rejectChips() {
    return ["reject.chip_not_finished", "reject.chip_redo", "reject.chip_not_today"].map(k => this._t(k));
  }

  _rejectInput() {
    return this.renderRoot && this.renderRoot.querySelector("#tm-reject-reason");
  }

  _openRejectSheet(target) {
    this._rejecting = { ...target, chip: "" };
    this.updateComplete.then(() => {
      const input = this._rejectInput();
      if (!input) return;
      input.value = "";
      input.focus();
    });
  }

  _closeRejectSheet() {
    this._rejecting = null;
  }

  _pickRejectChip(text) {
    const input = this._rejectInput();
    const chip = this._rejecting && this._rejecting.chip === text ? "" : text;
    if (input) input.value = chip;
    this._rejecting = { ...this._rejecting, chip };
  }

  async _confirmReject() {
    const target = this._rejecting;
    if (!target) return;
    const input = this._rejectInput();
    const reason = String((input && input.value) || "").trim().slice(0, 200);
    this._closeRejectSheet();
    const extra = reason ? { reason } : null;
    if (target.kind === "reward") await this._callClaimService("reject_reward", target.id, extra);
    else await this._callService("reject_chore", target.id, extra);
  }

  _renderRejectSheet() {
    const target = this._rejecting;
    if (!target) return "";
    const stop = (e) => e.stopPropagation();
    const onKey = (e) => { if (e.key === "Enter") this._confirmReject(); };
    const onInput = (e) => {
      const chip = this._rejectChips().includes(e.target.value) ? e.target.value : "";
      if (chip !== target.chip) this._rejecting = { ...target, chip };
    };
    return html`
      <div class="tm-rv-overlay" @click="${() => this._closeRejectSheet()}">
        <div class="tm-rv-sheet tm-rj-sheet" role="dialog" aria-modal="true"
             aria-label="${this._t('reject.title', { name: target.name })}" @click="${stop}">
          <div class="tm-rv-title">${this._t('reject.title', { name: target.name })}</div>
          ${target.childName ? html`<div class="tm-rv-sub">${target.childName}</div>` : ""}
          <label class="tm-rv-label" for="tm-reject-reason">${this._t('reject.reason_label')}</label>
          <div class="tm-rj-chips">
            ${this._rejectChips().map(c => html`
              <button type="button" class="tm-rj-chip ${target.chip === c ? "on" : ""}"
                aria-pressed="${target.chip === c}"
                @click="${() => this._pickRejectChip(c)}">${c}</button>`)}
          </div>
          <input id="tm-reject-reason" class="tm-rv-points tm-rj-input" type="text" maxlength="200"
                 placeholder="${this._t('reject.reason_placeholder')}"
                 @input="${onInput}" @keydown="${onKey}">
          <div class="tm-rj-hint">${this._t('reject.reason_hint')}</div>
          <div class="tm-rv-row">
            <button class="tm-rv-btn ghost" @click="${() => this._closeRejectSheet()}">
              ${this._t('common.cancel')}
            </button>
            <button class="tm-rv-btn danger" @click="${() => this._confirmReject()}">
              ${this._t('reject.confirm')}
            </button>
          </div>
        </div>
      </div>
    `;
  }

  async _handleApproveAll(completions) {
    const ids = (completions || []).map(c => c.completion_id).filter(Boolean);
    if (ids.length === 0) return;
    if (!window.confirm(this._t(ids.length === 1 ? 'approvals.approve_all_confirm_one' : 'approvals.approve_all_confirm', { count: ids.length }))) return;
    if (this._loading['__all__']) return;
    this._loading = { ...this._loading, '__all__': true };
    this.requestUpdate();
    try {
      await this.hass.callService('taskmate', 'approve_all_chores', { completion_ids: ids });
    } catch (error) {
      console.error('Failed to approve all:', error);
      if (this.hass.callService) {
        this.hass.callService('persistent_notification', 'create', {
          title: this._t('approvals.error_title'),
          message: this._t('approvals.error_failed', { message: this._errText(error) }),
          notification_id: 'taskmate_error_approve_all',
        });
      }
    } finally {
      this._loading = { ...this._loading, '__all__': false };
      this.requestUpdate();
    }
  }

  /* ── Review and award (#832) ──────────────────────────────────────────
     Every approve stays one tap. This is the second control beside it: read
     what the child wrote and set what the work was actually worth. The points
     input is uncontrolled and filled imperatively on open — binding .value
     would reset the parent's typing on the next coordinator refresh. */

  _reviewGlyph(completion) {
    return (completion && completion.note) ? "✍️" : "✎";
  }

  _openReview(completion) {
    const base = completion.suggested_points || completion.points || 0;
    this._review = { completion, base };
    this.requestUpdate();
    this.updateComplete.then(() => {
      const input = this.renderRoot && this.renderRoot.querySelector("#tm-review-points");
      if (!input) return;
      const mults = this._ratingMultipliers();
      const picked = this._ratings[completion.completion_id] || 0;
      input.value = String(mults && picked ? Math.max(0, Math.round(base * mults[picked - 1])) : base);
      input.focus();
      input.select();
    });
  }

  // Praise note: an optional "well done" the child sees on their card.
  _praiseChips() {
    return ["praise.chip_well_done", "praise.chip_super_effort", "praise.chip_proud", "praise.chip_thank_you"].map(k => this._t(k));
  }

  _pickPraiseChip(text) {
    const input = this.renderRoot && this.renderRoot.querySelector("#tm-review-praise");
    if (input) input.value = text;
  }

  _closeReview() {
    this._review = null;
    this.requestUpdate();
  }

  async _confirmReview() {
    const review = this._review;
    if (!review) return;
    const input = this.renderRoot && this.renderRoot.querySelector("#tm-review-points");
    const points = Math.max(0, Math.round(Number(input && input.value) || 0));
    const completionId = review.completion.completion_id;
    const rating = this._ratingMultipliers() ? this._ratings[completionId] || 0 : 0;
    const praiseInput = this.renderRoot && this.renderRoot.querySelector("#tm-review-praise");
    const note = String((praiseInput && praiseInput.value) || "").trim().slice(0, 120);
    this._closeReview();
    // The typed award is paid as-is; a picked rating is recorded with it
    // (the stars above already rescaled the number the parent confirmed).
    await this._callService("approve_chore", completionId, {
      points, ...(rating ? { rating } : {}), ...(note ? { note } : {}),
    });
    if (rating) this._clearRating(completionId);
  }

  _renderReview() {
    const review = this._review;
    if (!review) return "";
    const completion = review.completion;
    const photoUrl = this._photoHref(completion.photo_url);
    const stop = (e) => e.stopPropagation();
    return html`
      <div class="tm-rv-overlay" @click="${() => this._closeReview()}">
        <div class="tm-rv-sheet" @click="${stop}">
          <div class="tm-rv-title">${completion.chore_name}</div>
          <div class="tm-rv-sub">
            ${completion.child_name}${completion.suggested_points
              ? html` · ${this._t('approvals.suggested', { points: __tmNum(this.hass, completion.suggested_points) })}`
              : ""}
          </div>

          ${completion.note ? html`
            <div class="tm-rv-label">${this._t('approvals.child_said')}</div>
            <div class="tm-rv-quote">${completion.note}</div>
          ` : ""}
          ${this._aiAdvice(completion)}

          ${(() => {
            const ref = safeReferenceUrl(completion.reference_image_url);
            if (ref) {
              return html`<div class="ap-cmp-grid ${photoUrl ? "" : "single"} tm-rv-cmp">
                <figure><img src="${ref}" alt=""><figcaption>★ ${this._t('approvals.reference_label')}</figcaption></figure>
                ${photoUrl ? html`<figure><img src="${photoUrl}" alt=""><figcaption>📷 ${this._t('approvals.evidence_label')}</figcaption></figure>` : ""}
              </div>`;
            }
            return photoUrl ? html`<div class="tm-rv-photo"><img src="${photoUrl}" alt="" loading="lazy"></div>` : "";
          })()}
          ${completion.quantity ? html`<div class="tm-rv-sub">🔢 ${completion.quantity} ${completion.quantity_unit || ""}</div>` : ""}

          ${this._ratingMultipliers() ? html`
            <div class="tm-rv-label">${this._t('approvals.rating_label')}</div>
            <div class="tm-rv-stars">${this._renderStars(completion)}</div>
          ` : ""}

          <label class="tm-rv-label" for="tm-review-points">${this._t('approvals.award_label')}</label>
          <input id="tm-review-points" class="tm-rv-points" type="number"
                 min="0" max="9999" inputmode="numeric">

          <label class="tm-rv-label" for="tm-review-praise">${this._t('praise.label')}</label>
          <div class="tm-rj-chips">
            ${this._praiseChips().map(c => html`
              <button type="button" class="tm-rj-chip" @click="${() => this._pickPraiseChip(c)}">${c}</button>`)}
          </div>
          <input id="tm-review-praise" class="tm-rv-points tm-rj-input" type="text" maxlength="120"
                 placeholder="${this._t('praise.placeholder')}">

          <div class="tm-rv-row">
            <button class="tm-rv-btn ghost" @click="${() => this._closeReview()}">
              ${this._t('common.cancel')}
            </button>
            <button class="tm-rv-btn primary" @click="${() => this._confirmReview()}">
              ${this._t('approvals.approve')}
            </button>
          </div>
        </div>
      </div>
    `;
  }

  async _callService(service, completionId, extra = null) {
    if (this._loading[completionId]) return;
    this._loading = { ...this._loading, [completionId]: true };
    this.requestUpdate();

    try {
      await this.hass.callService("taskmate", service, {
        completion_id: completionId,
        ...(extra || {}),
      });
    } catch (error) {
      console.error(`Failed to call ${service}:`, error);
      // Show error toast if available
      if (this.hass.callService) {
        this.hass.callService("persistent_notification", "create", {
          title: this._t('approvals.error_title'),
          message: this._t('approvals.error_failed', { message: this._errText(error) }),
          notification_id: `taskmate_error_${completionId}`,
        });
      }
    } finally {
      this._loading = { ...this._loading, [completionId]: false };
      this.requestUpdate();
    }
  }
}

// Register the cards
customElements.define(
  "taskmate-approvals-card",
  TaskMateApprovalsCard
);

// Register with Home Assistant
// The card picker reads name and description each time it opens, so they
// are getters: the picker shows them in the user's language (English if
// the translations have not loaded).
const _tmPick = (key, en) => (window.__taskmate_picker_text ? window.__taskmate_picker_text(key, en) : en);
window.customCards = window.customCards || [];
window.customCards.push({
  type: "taskmate-approvals-card",
  get name() { return _tmPick("approvals.card_name", "TaskMate Approvals"); },
  get description() { return _tmPick("approvals.card_description", "A card to manage pending chore approvals for TaskMate"); },
  preview: true,
  getEntitySuggestion: (hass, entityId) =>
    window.__taskmate_suggest(hass, entityId, "taskmate-approvals-card", "overview"),
});

// Version is injected by the HA resource URL (?v=x.x.x) and read from the DOM
const _tmVersion = new URLSearchParams(
  Array.from(document.querySelectorAll('script[src*="/taskmate-approvals-card.js"]'))
    .map(s => s.src.split("?")[1]).find(Boolean) || ""
).get("v") || "?";
console.info(
  "%c TASKMATE APPROVALS CARD %c v" + _tmVersion + " ",
  "background:#27ae60;color:white;font-weight:bold;padding:2px 4px;border-radius:4px 0 0 4px;",
  "background:#2c3e50;color:white;font-weight:bold;padding:2px 4px;border-radius:0 4px 4px 0;"
);

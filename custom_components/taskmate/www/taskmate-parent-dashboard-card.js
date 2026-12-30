/**
 * TaskMate Parent Dashboard Card
 * Unified parent view: all children's today progress, pending approvals
 * with inline approve/reject, pending reward claims, and quick point adjustments.
 *
 * Version: 1.0.0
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

// A pending-claims attribute is only ever usable as a list. The resolver used
// to hand back the pending-approvals sensor's scalar COUNT under this name,
// which turned .filter()/.some() into a TypeError and blanked the whole card
// (#834). The name collision is fixed in the resolver; this keeps a stray
// value from taking the card down again.
const tmClaimList = (v) => (Array.isArray(v) ? v : []);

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

// New wishes waiting for a parent (#1284), from the pending-approvals sensor.
// Only our own stored images are ever signed or shown, and only an absolute
// http(s) link is ever rendered: a child typed it.
const tmWishList = (v) => (Array.isArray(v) ? v : []);
const tmSafeImageUrl = (u) =>
  typeof u === "string" && u.startsWith("/api/taskmate/image/") ? u : "";
const tmSafeLink = (u) => {
  if (typeof u !== "string" || !u) return "";
  try {
    const url = new URL(u);
    return url.protocol === "http:" || url.protocol === "https:" ? url.href : "";
  } catch (_e) {
    return "";
  }
};

const _safeColor = (c, d) => (typeof c === "string" && /^#[0-9a-fA-F]{3,8}$/.test(c) ? c : d);
// Keeps number runs like "3 / 1" reading left to right in RTL text (#995);
// identity until the design layer has loaded (it is also what stamps dir).
const _ltrNums = (s) => (window.__taskmate_design && window.__taskmate_design.ltrNums ? window.__taskmate_design.ltrNums(s) : s);

class TaskMateParentDashboardCard extends LitElement {
  static get properties() {
    return {
      hass: { type: Object },
      config: { type: Object },
      _loading: { type: Object },
      _activeSection: { type: String },
      _expanded: { type: Object },
      _signed: { state: true },
      _ratings: { state: true },
      _wishForm: { state: true },
      _inspForm: { state: true },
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

  // Build "Chore · Child · date" for the lightbox caption (missing parts drop).
  _photoCaption(chore, child, iso) {
    let when = "";
    if (iso) {
      const d = new Date(iso);
      if (!isNaN(d)) when = d.toLocaleString(...__tmDateArgs(this.hass, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" }, "datetime"));
    }
    return [chore, child, when].filter(Boolean).join(" · ");
  }

  // Open the shared in-page lightbox; fall through to the href if it's absent.
  _openPhoto(e, url, caption) {
    if (window.__taskmate_lightbox) {
      e.preventDefault();
      window.__taskmate_lightbox(url, caption, this._t("common.close"));
    }
  }

  constructor() {
    super();
    this._loading = {};
    this._activeSection = "overview";
    this._expanded = {};
    this._signed = {};        // safe photo path -> per-viewer signed path
    this._ratings = {};       // completion_id -> picked 1-3 star rating (#1114)
    this._wishForm = null;    // { id, mode: "approve"|"decline", target, reason, error } (#1284)
    this._inflight = new Set();
    this._inspForm = null;    // the one open inline inspection form (#1285)
  }

  // Evidence photos come from an auth-gated view; an <img> sends no bearer
  // token, so sign each path per-viewer via auth/sign_path. The sensor now
  // publishes bare paths, keeping any self-authenticating URL out of shared
  // state and binding photo access to the actual viewer.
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
      const url = tmSafePhotoUrl(raw) || tmSafeImageUrl(raw);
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
    // A wish's picture (#1284) is a stored image, signed the same way.
    for (const w of this._wishRequests()) if (w.image_url) urls.push(w.image_url);
    if (urls.length) this._ensureSignedPhotos(urls);
    this._balanceTabs();
    this._syncTabFade();
    // Once inspections are on: straight away, then once a minute.
    if (!this._inspAsked && this._inspSettingsOn()) {
      this._inspAsked = true;
      this._loadSecretInspections();
    }
  }

  _inspSettingsOn() {
    const attrs = window.__taskmate_attrs && window.__taskmate_attrs(this.hass, this.config?.entity);
    return !!this._inspData(attrs || this.hass?.states?.[this.config?.entity]?.attributes);
  }

  connectedCallback() {
    super.connectedCallback();
    // The card's width decides whether the designed tab bar has to scroll.
    if (typeof ResizeObserver === "function" && !this._tabResize) {
      this._tabResize = new ResizeObserver(() => { this._balanceTabs(); this._syncTabFade(); });
    }
    if (this._tabResize) this._tabResize.observe(this);
    // "1h 20m left" on an open inspection (#1285): redraw once a minute,
    // and only while the Inspections tab is showing.
    if (!this._inspTick) {
      this._inspTick = setInterval(() => {
        if (this._activeSection === "inspections") this.requestUpdate();
        if (this._inspAsked) this._loadSecretInspections();
      }, 60000);
    }
  }

  disconnectedCallback() {
    super.disconnectedCallback();
    if (this._tabResize) this._tabResize.disconnect();
    if (this._inspTick) { clearInterval(this._inspTick); this._inspTick = null; }
  }

  /**
   * The classic tab row and the pill rows (playroom, accessible) wrap when
   * the tabs don't fit on one line. Left to flow, that leaves one tab alone
   * on the second row (German "Punkte", English "Points" at 360px). Once a
   * bar wraps, lay its tabs out as an even grid instead: two rows, half the
   * tabs in each (2 × 2 for the usual four).
   */
  _balanceTabs() {
    const bar = this.shadowRoot && this.shadowRoot.querySelector(".tab-nav, .pd-tabs");
    if (!bar) return;
    const tabs = Array.from(bar.children);
    // Measure the natural flow first: drop the grid, see whether it wraps.
    bar.classList.remove("pd-even");
    if (tabs.length < 3) return;
    const rows = new Set(tabs.map(t => Math.round(t.getBoundingClientRect().top))).size;
    if (rows < 2) return;
    bar.style.setProperty("--pd-cols", String(Math.ceil(tabs.length / 2)));
    bar.classList.add("pd-even");
  }

  /**
   * The underlined (graphite / clean pro) and segmented (console) tab bars
   * keep one row, so on a narrow card or with long labels (de, pl) they
   * scroll sideways. Fade whichever edge has more tabs past it, so the bar
   * reads as scrollable rather than as a tab cut off at the card's edge.
   * The fade classes are physical (left/right), so RTL is handled too.
   * With `reveal`, the active tab is first scrolled fully into view.
   */
  _syncTabFade(reveal = false) {
    const bar = this.shadowRoot && this.shadowRoot.querySelector(".pd-tabs-cp, .pd-tabs-cn");
    if (!bar) return;
    if (reveal) {
      const box = bar.getBoundingClientRect();
      const active = bar.querySelector(".active");
      if (active) {
        const r = active.getBoundingClientRect();
        if (r.left < box.left) bar.scrollLeft -= box.left - r.left + 28;
        else if (r.right > box.right) bar.scrollLeft += r.right - box.right + 28;
      }
    }
    // scrollLeft runs 0 → max in LTR and 0 → -max in RTL (older WebKit:
    // max → 0); the distance from the start edge is the same either way.
    const max = bar.scrollWidth - bar.clientWidth;
    const rtl = typeof getComputedStyle === "function" && getComputedStyle(bar).direction === "rtl";
    let fromStart = Math.abs(bar.scrollLeft);
    if (rtl && bar.scrollLeft > 0) fromStart = max - bar.scrollLeft;
    const startHidden = max > 1 && fromStart > 1;
    const endHidden = max > 1 && fromStart < max - 1;
    bar.classList.toggle("fade-l", rtl ? endHidden : startHidden);
    bar.classList.toggle("fade-r", rtl ? startHidden : endHidden);
  }

  static get styles() {
    const base = css`
      :host { display: block; }
      ha-card { overflow: hidden; }

      /* ── Header ── */
      .card-header {
        display: flex; align-items: center; justify-content: space-between;
        padding: 14px 18px;
        background: var(--taskmate-header-bg, #c0392b);
        color: var(--tmd-hd-text, white); gap: 12px;
      }

      .header-content { display: flex; align-items: center; gap: 10px; min-width: 0; flex: 1; }
      .header-icon { --mdc-icon-size: 26px; opacity: 0.9; flex-shrink: 0; }
      .header-title { font-size: 1.1rem; font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }

      .pending-badge {
        background: #e74c3c; color: white;
        border-radius: 12px; padding: 3px 10px;
        font-size: 0.82rem; font-weight: 700;
        display: flex; align-items: center; gap: 4px;
        flex-shrink: 0;
        animation: badge-pulse 2s ease-in-out infinite;
      }

      .pending-badge ha-icon { --mdc-icon-size: 14px; }

      @keyframes badge-pulse {
        0%, 100% { box-shadow: 0 0 0 0 rgba(231,76,60,0.4); }
        50% { box-shadow: 0 0 0 5px rgba(231,76,60,0); }
      }

      /* ── Tab nav ── */
      .tab-nav {
        display: flex;
        border-bottom: 1px solid var(--divider-color, #e0e0e0);
        background: var(--secondary-background-color, #f5f5f5);
        /* Flex items refuse to shrink below their content, so on a narrow card
           the last tab used to be clipped off the edge with no way to reach it.
           Wrapping keeps every tab visible without asking the parent to
           discover a horizontal swipe on a card that doesn't look scrollable. */
        flex-wrap: wrap;
      }

      .tab-btn {
        /* Grow to fill a wide card, but keep the label intact when narrow. */
        flex: 1 0 auto;
        min-width: 0;
        white-space: nowrap;
        padding: 10px 8px;
        background: none; border: none;
        font-size: 0.78rem; font-weight: 600;
        color: var(--secondary-text-color);
        cursor: pointer;
        border-bottom: 2px solid transparent;
        transition: color 0.15s, border-color 0.15s;
        display: flex; align-items: center; justify-content: center; gap: 5px;
        position: relative;
      }

      .tab-btn ha-icon { --mdc-icon-size: 16px; }

      .tab-btn.active {
        color: var(--primary-color, #3498db);
        border-bottom-color: var(--primary-color, #3498db);
      }

      .tab-badge {
        background: #e74c3c; color: white;
        border-radius: 8px; padding: 1px 5px;
        font-size: 0.65rem; font-weight: 700;
        line-height: 1.4;
      }

      /* ── Content ── */
      .tab-content { padding: 14px; display: flex; flex-direction: column; gap: 10px; }

      /* ── Child overview tiles ── */
      .child-tile {
        display: flex; align-items: center; gap: 12px;
        padding: 12px 14px;
        background: var(--card-background-color, #fff);
        border: 1px solid var(--divider-color, #e0e0e0);
        border-radius: 12px;
      }

      .child-avatar {
        width: 42px; height: 42px; min-width: 42px;
        border-radius: 50%;
        background: linear-gradient(135deg, #9b59b6 0%, #8e44ad 100%);
        display: flex; align-items: center; justify-content: center;
        flex-shrink: 0;
      }

      .child-avatar ha-icon { --mdc-icon-size: 26px; color: white; }

      .child-tile-main { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 6px; }

      .child-tile-header {
        display: flex; align-items: center; justify-content: space-between; gap: 8px;
      }

      .child-tile-name {
        font-size: 0.95rem; font-weight: 600;
        color: var(--primary-text-color);
        white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
      }

      .points-pill {
        display: flex; align-items: center; gap: 3px;
        background: rgba(241,196,15,0.15);
        color: #e67e22; border-radius: 10px;
        padding: 2px 8px; font-size: 0.8rem; font-weight: 700;
        flex-shrink: 0;
      }

      .points-pill ha-icon { --mdc-icon-size: 13px; color: #f1c40f; }

      .progress-row { display: flex; align-items: center; gap: 8px; }

      .progress-bar {
        flex: 1; height: 7px;
        background: var(--divider-color, #e0e0e0);
        border-radius: 4px; overflow: hidden;
      }

      .progress-fill {
        height: 100%; border-radius: 4px;
        transition: width 0.4s ease;
      }

      .progress-fill.complete { background: linear-gradient(90deg, #27ae60, #2ecc71); }
      .progress-fill.partial { background: linear-gradient(90deg, #3498db, #2980b9); }
      .progress-fill.none { width: 0 !important; }

      .progress-label {
        font-size: 0.75rem; font-weight: 600;
        color: var(--secondary-text-color);
        white-space: nowrap; min-width: 32px; text-align: end;
      }

      /* ── Approval items ── */
      .approval-item {
        display: flex; align-items: center; gap: 10px;
        padding: 12px 14px;
        background: var(--card-background-color, #fff);
        border: 1px solid var(--divider-color, #e0e0e0);
        border-radius: 12px;
        transition: opacity 0.2s;
      }

      .approval-item.loading { opacity: 0.5; pointer-events: none; }

      .approval-child-avatar {
        width: 38px; height: 38px; min-width: 38px;
        border-radius: 50%;
        background: linear-gradient(135deg, #3498db 0%, #2980b9 100%);
        display: flex; align-items: center; justify-content: center;
      }

      .approval-child-avatar ha-icon { --mdc-icon-size: 22px; color: white; }

      .approval-info { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 2px; }
      .approval-photo { display: inline-block; margin-top: 4px; line-height: 0; }
      .approval-photo img { width: 48px; height: 48px; object-fit: cover; border-radius: 8px; border: 1px solid var(--divider-color, #e0e0e0); }

      .approval-chore {
        font-size: 0.9rem; font-weight: 600;
        color: var(--primary-text-color);
        white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
      }

      .approval-meta {
        font-size: 0.75rem; color: var(--secondary-text-color);
        display: flex; align-items: center; gap: 6px;
      }

      .approval-points {
        display: flex; align-items: center; gap: 2px;
        font-weight: 600; color: #e67e22;
      }

      .approval-points ha-icon { --mdc-icon-size: 12px; color: #f1c40f; }

      .approval-actions { display: flex; gap: 6px; flex-shrink: 0; }

      .btn-approve, .btn-reject {
        width: 34px; height: 34px;
        border-radius: 50%; border: none; cursor: pointer;
        display: flex; align-items: center; justify-content: center;
        transition: transform 0.1s, box-shadow 0.1s;
        flex-shrink: 0;
      }

      .btn-approve {
        background: linear-gradient(135deg, #27ae60, #2ecc71);
        color: white; box-shadow: 0 2px 8px rgba(46,204,113,0.3);
      }

      .btn-reject {
        background: linear-gradient(135deg, #c0392b, #e74c3c);
        color: white; box-shadow: 0 2px 8px rgba(231,76,60,0.3);
      }

      .btn-approve:hover { transform: scale(1.1); }
      .btn-reject:hover { transform: scale(1.1); }
      .btn-approve ha-icon, .btn-reject ha-icon { --mdc-icon-size: 18px; }

      /* ── Reward claim items ── */
      .claim-item {
        display: flex; align-items: center; gap: 10px;
        padding: 12px 14px;
        background: var(--card-background-color, #fff);
        border: 1px solid rgba(155,89,182,0.3);
        border-radius: 12px;
        background: rgba(155,89,182,0.04);
        transition: opacity 0.2s;
      }

      .claim-item.loading { opacity: 0.5; pointer-events: none; }

      .claim-icon-wrap {
        width: 38px; height: 38px; min-width: 38px;
        border-radius: 50%;
        background: linear-gradient(135deg, #9b59b6, #8e44ad);
        display: flex; align-items: center; justify-content: center;
      }

      .claim-icon-wrap ha-icon { --mdc-icon-size: 22px; color: white; }

      .claim-info { flex: 1; min-width: 0; }

      .claim-reward-name {
        font-size: 0.9rem; font-weight: 600;
        color: var(--primary-text-color);
        white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
      }

      .claim-meta {
        font-size: 0.75rem; color: var(--secondary-text-color); margin-top: 2px;
      }

      /* ── Quick points ── */
      .quick-points-row {
        display: flex; align-items: center; gap: 10px;
        padding: 12px 14px;
        background: var(--card-background-color, #fff);
        border: 1px solid var(--divider-color, #e0e0e0);
        border-radius: 12px;
      }

      .qp-avatar {
        width: 38px; height: 38px; min-width: 38px;
        border-radius: 50%;
        background: linear-gradient(135deg, #9b59b6 0%, #8e44ad 100%);
        display: flex; align-items: center; justify-content: center;
      }

      .qp-avatar ha-icon { --mdc-icon-size: 22px; color: white; }

      .qp-name {
        flex: 1; font-size: 0.9rem; font-weight: 600;
        color: var(--primary-text-color);
        white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
      }

      .qp-points {
        font-size: 1rem; font-weight: 700;
        color: #9b59b6; white-space: nowrap;
        display: flex; align-items: center; gap: 3px;
      }

      .qp-points ha-icon { --mdc-icon-size: 14px; color: #f1c40f; }

      .qp-actions { display: flex; gap: 6px; }

      .btn-add, .btn-remove {
        width: 32px; height: 32px;
        border-radius: 50%; border: none; cursor: pointer;
        display: flex; align-items: center; justify-content: center;
        transition: transform 0.1s;
        flex-shrink: 0;
      }

      .btn-add {
        background: linear-gradient(135deg, #27ae60, #2ecc71);
        color: white; box-shadow: 0 2px 6px rgba(46,204,113,0.3);
      }

      .btn-remove {
        background: linear-gradient(135deg, #c0392b, #e74c3c);
        color: white; box-shadow: 0 2px 6px rgba(231,76,60,0.3);
      }

      .btn-add:hover, .btn-remove:hover { transform: scale(1.1); }
      .btn-add ha-icon, .btn-remove ha-icon { --mdc-icon-size: 16px; }

      /* ── Complete on behalf (admin) ── */
      .tm-outstanding { margin-top: 8px; border-top: 1px dashed var(--divider-color, #e0e0e0); padding-top: 8px; }
      .tm-outstanding-hdr { font-size: 0.7rem; text-transform: uppercase; letter-spacing: 0.04em; opacity: 0.6; margin-bottom: 6px; }
      .tm-outstanding-row { display: flex; align-items: center; gap: 8px; padding: 5px 0; }
      .tm-outstanding-row + .tm-outstanding-row { border-top: 1px solid var(--divider-color, #eee); }
      .tm-outstanding-name { flex: 1; font-size: 0.9rem; }
      .tm-outstanding-pts { opacity: 0.6; font-size: 0.8rem; display: inline-flex; align-items: center; gap: 2px; }
      .btn-complete-behalf { flex: 0 0 auto; display: inline-flex; align-items: center; gap: 4px; border: none; cursor: pointer; background: #2e9e5b; color: #fff; font: 600 0.75rem/1 inherit; padding: 6px 10px; border-radius: 8px; }
      .btn-complete-behalf:hover { background: #27894e; }
      .btn-complete-behalf:active { transform: scale(0.96); }
      .btn-complete-behalf[disabled] { opacity: 0.5; pointer-events: none; }
      .child-tile.tm-expandable .child-tile-main { cursor: pointer; }
      .tm-all-done { font-size: 0.85rem; opacity: 0.6; font-style: italic; padding: 4px 0; }

      /* ── Empty state ── */
      .empty-section {
        display: flex; flex-direction: column; align-items: center;
        padding: 24px 16px; text-align: center; gap: 8px;
        color: var(--secondary-text-color);
      }

      .empty-section ha-icon { --mdc-icon-size: 40px; opacity: 0.35; }
      .empty-section span { font-size: 0.9rem; }

      .timed-sessions-section {
        padding: 8px 0; margin-bottom: 8px;
        border-bottom: 1px solid var(--divider-color, #e0e0e0);
      }
      .timed-session-row {
        display: flex; align-items: center; gap: 8px;
        padding: 6px 0; font-size: 0.9rem;
      }
      .timed-session-row ha-icon { --mdc-icon-size: 18px; }
      .paused-tag {
        font-size: 0.65rem; font-weight: 700; text-transform: uppercase;
        color: #e67e22; background: rgba(230, 126, 34, 0.12);
        padding: 2px 6px; border-radius: 4px;
      }

      .error-state {
        display: flex; flex-direction: column; align-items: center;
        justify-content: center; padding: 40px 20px;
        color: var(--error-color, #f44336); text-align: center;
      }

      .error-state ha-icon { --mdc-icon-size: 48px; margin-bottom: 12px; opacity: 0.5; }

      @media (max-width: 480px) {
        .card-header { padding: 12px 14px; }
        .tab-btn { font-size: 0.72rem; padding: 8px 6px; }
        .tab-content { padding: 10px; gap: 8px; }
        .approval-item, .claim-item, .quick-points-row, .child-tile { padding: 10px 12px; }
      }

      /* ── Designed styles (playroom / console / cleanpro) ──
         Shared .tmd kit + tokens come from taskmate-design.js styles().
         Only card-specific layout classes are declared here. */
      /* Tab bar */
      .pd-tabs { display: flex; gap: 7px; flex-wrap: wrap; margin-bottom: 13px; }
      .pd-tab { font: inherit; font-family: var(--tmd-font-display); font-weight: 800;
        font-size: 13px; border: 0; cursor: pointer; padding: 8px 13px; border-radius: 999px;
        background: var(--tmd-surface-2); color: var(--tmd-text); border: 1px solid var(--tmd-border);
        display: inline-flex; align-items: center; gap: 6px; }
      .pd-tab.active { background: var(--tmd-accent); color: #fff; border-color: transparent; }
      :host([data-tm-design="console"]) .pd-tab.active { color: #06101c;
        background: linear-gradient(135deg, var(--tmd-accent), color-mix(in srgb,var(--tmd-accent) 60%,var(--tmd-accent2)));
        box-shadow: 0 0 14px color-mix(in srgb,var(--tmd-accent) 45%,transparent); }
      .pd-tab .tab-cnt { min-width: 18px; height: 18px; padding: 0 5px; border-radius: 999px;
        background: var(--tmd-bad); color: #fff; font-size: 11px; font-weight: 800;
        display: grid; place-items: center; }
      .pd-tab.active .tab-cnt { background: rgba(255,255,255,.3); }
      /* Console tab bar segmented */
      .pd-tabs-cn { display: flex; gap: 0; background: #0b1424; border: 1px solid var(--tmd-border);
        border-radius: 8px; padding: 3px; margin-bottom: 13px; }
      .pd-tab-cn { flex: 1 0 auto; white-space: nowrap; text-align: center; padding: 7px 4px; border-radius: 6px; border: 0;
        cursor: pointer; background: transparent; color: var(--tmd-dim);
        font-family: var(--tmd-font-mono); font-size: 11px; font-weight: 700; letter-spacing: .04em; }
      .pd-tab-cn.active { background: var(--tmd-surface-2); color: var(--tmd-accent); font-weight: 800; }
      /* Clean Pro tab bar underline */
      /* The rule under the tabs is an inset shadow, not a border, so the
         active tab's underline can sit on it inside a scrolling bar. */
      .pd-tabs-cp { display: flex; gap: 0; box-shadow: inset 0 -1px 0 var(--tmd-border); margin: -2px 0 14px; }
      .pd-tab-cp { flex: none; white-space: nowrap; padding: 8px 12px; border: 0; background: transparent; cursor: pointer;
        font-family: var(--tmd-font-body); font-weight: 700; font-size: 13.5px; color: var(--tmd-dim);
        border-bottom: 2px solid transparent; display: inline-flex; align-items: center; gap: 6px; }
      .pd-tab-cp.active { color: var(--tmd-accent); border-bottom-color: var(--tmd-accent); }
      .pd-tab-cp .tab-cnt { padding: 1px 7px; border-radius: 999px; background: var(--tmd-bad);
        color: #fff; font-size: 11px; font-weight: 800; }
      /* Both one-row bars scroll sideways when the tabs don't fit (narrow
         card, long labels); _syncTabFade() fades the edge with more past it. */
      .pd-tabs-cp, .pd-tabs-cn {
        overflow-x: auto; overflow-y: hidden; overscroll-behavior-x: contain;
        scrollbar-width: none; -webkit-overflow-scrolling: touch;
      }
      .pd-tabs-cp::-webkit-scrollbar, .pd-tabs-cn::-webkit-scrollbar { display: none; }
      .pd-tabs-cp.fade-r, .pd-tabs-cn.fade-r {
        -webkit-mask-image: linear-gradient(to right, #000 calc(100% - 32px), transparent);
        mask-image: linear-gradient(to right, #000 calc(100% - 32px), transparent);
      }
      .pd-tabs-cp.fade-l, .pd-tabs-cn.fade-l {
        -webkit-mask-image: linear-gradient(to left, #000 calc(100% - 32px), transparent);
        mask-image: linear-gradient(to left, #000 calc(100% - 32px), transparent);
      }
      .pd-tabs-cp.fade-l.fade-r, .pd-tabs-cn.fade-l.fade-r {
        -webkit-mask-image: linear-gradient(to right, transparent, #000 32px, #000 calc(100% - 32px), transparent);
        mask-image: linear-gradient(to right, transparent, #000 32px, #000 calc(100% - 32px), transparent);
      }
      /* Set by _balanceTabs() once a wrapping bar would leave a tab alone on
         its own row: an even grid, two rows. A long label wraps inside its
         cell rather than overflow it. */
      .tab-nav.pd-even, .pd-tabs.pd-even {
        display: grid; grid-template-columns: repeat(var(--pd-cols, 2), minmax(0, 1fr));
      }
      .tab-nav.pd-even .tab-btn, .pd-tabs.pd-even .pd-tab {
        min-width: 0; white-space: normal; text-align: center; justify-content: center;
        /* A long single word (German "Genehmigungen") must still fit its
           cell: the count badge drops under the label, padding tightens, and
           as a last resort the word hyphenates (or breaks) inside the cell. */
        flex-wrap: wrap; row-gap: 3px; padding-inline: 8px;
        -webkit-hyphens: auto; hyphens: auto; overflow-wrap: anywhere;
      }
      @media (max-width: 400px) {
        .pd-tabs.pd-even .pd-tab { font-size: 12px; }
      }
      /* On a phone, tighter underlined tabs let the usual four fit without
         scrolling; longer labels or a fifth tab still scroll. */
      @media (max-width: 480px) {
        .pd-tab-cp { padding-inline: 8px; }
      }

      /* Overview rows */
      .pd-ov-pl { background: var(--tmd-surface-2); border-radius: 18px; padding: 12px; }
      .pd-ov-pl + .pd-ov-pl { margin-top: 10px; }
      .pd-ov-cn { background: var(--tmd-surface-2); border: 1px solid var(--tmd-border);
        border-radius: 10px; padding: 11px; }
      .pd-ov-cn + .pd-ov-cn { margin-top: 9px; }
      .pd-ov-cp { padding: 9px 0; }
      .pd-name { font-weight: 800; }
      .pd-name-cp { font-weight: 600; }
      .pd-sub { font-size: 12.5px; }
      .pd-pts { font-size: 20px; color: var(--tmd-accent); }
      .pd-pts ha-icon { --mdc-icon-size: 18px; vertical-align: -2px; margin-inline-start: 2px; }
      .pd-pts-cn { font-family: var(--tmd-font-mono); font-weight: 800; font-size: 18px; color: var(--tmd-accent); }
      .pd-mini { font-family: var(--tmd-font-mono); font-size: 10px; }

      /* Generic designed item rows (approvals / claims / points) */
      .pd-item { background: var(--tmd-surface-2); border: 1px solid var(--tmd-border);
        border-radius: var(--tmd-radius-sm); padding: 11px; }
      .pd-item + .pd-item { margin-top: 9px; }
      .pd-item-title { font-weight: 700; }
      .pd-item-sub { font-size: 12px; }
      .pd-ai { font-size: 12px; margin-top: 4px; line-height: 1.5; overflow-wrap: anywhere; }
      .pd-ai-chip { display: inline-block; max-width: 100%; box-sizing: border-box; padding: 1px 8px; border-radius: 10px; font-weight: 700; }
      .pd-ai-ok { background: rgba(46, 125, 50, 0.14); color: #2e7d32; }
      .pd-ai-warn { background: rgba(239, 108, 0, 0.16); color: #b85500; }
      .pd-ai-bad { background: rgba(198, 40, 40, 0.14); color: #c62828; }
      .pd-ai-off { background: rgba(120, 120, 120, 0.18); color: var(--secondary-text-color, #666); }
      .pd-acts { display: flex; gap: 6px; flex: none; }
      .pd-photo { width: 36px; height: 36px; border-radius: 8px; overflow: hidden;
        background: var(--tmd-surface); border: 1px solid var(--tmd-border); display: grid;
        place-items: center; font-size: 15px; flex: none; }
      .pd-photo img { width: 100%; height: 100%; object-fit: cover; }
      .pd-ref { position: relative; overflow: visible; }
      .pd-ref img { border-radius: 8px; }
      .pd-ref-badge { position: absolute; inset-inline-end: -4px; top: -4px; width: 15px; height: 15px; border-radius: 50%;
        background: #f5b301; color: #3a2e26; font-size: 9px; line-height: 15px; text-align: center; font-weight: 800; }
      .pd-photo-link { line-height: 0; text-decoration: none; }
      .pd-gold-soft { color: var(--tmd-gold); }

      /* Wish requests (#1284) — both render paths, in the Approvals tab. */
      .pd-section-hd { font-size: 0.72rem; font-weight: 700; text-transform: uppercase; letter-spacing: .05em;
        opacity: .65; margin: 6px 2px 0; }
      .pd-item + .pd-section-hd { margin-top: 12px; }
      .pd-section-hd + .pd-item { margin-top: 6px; }
      .approval-item.pd-wish { flex-direction: column; align-items: stretch; }
      .pd-wish-top { display: flex; align-items: center; gap: 10px; }
      .pd-wish.loading { opacity: .5; pointer-events: none; }
      .pd-wish-info { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 2px; }
      .pd-wish-info > div:first-child { overflow-wrap: anywhere; white-space: normal; }
      .pd-wish-heart { --mdc-icon-size: 15px; margin-inline-end: 4px; vertical-align: -2px; color: #e84393; }
      .pd-wish-link { color: inherit; opacity: .7; margin-inline-start: 6px; text-decoration: none; }
      .pd-wish-link ha-icon { --mdc-icon-size: 15px; vertical-align: -2px; }
      .pd-wish-form { display: flex; flex-wrap: wrap; align-items: flex-end; gap: 8px; margin-top: 10px;
        padding-top: 10px; border-top: 1px dashed var(--tmd-border, var(--divider-color, #e0e0e0)); }
      .pd-wish-field { flex: 1 1 100%; min-width: 0; display: flex; flex-direction: column; gap: 4px; font-size: 12px; opacity: .9; }
      .pd-input { font: inherit; font-size: 14px; padding: 8px 10px; border-radius: 8px; min-width: 0; width: 100%; box-sizing: border-box;
        border: 1px solid var(--tmd-border, var(--divider-color, #c8c8c8));
        background: var(--tmd-surface, var(--card-background-color, #fff)); color: var(--tmd-text, var(--primary-text-color, inherit)); }
      .pd-input:focus-visible { outline: 2px solid var(--tmd-accent, var(--primary-color, #03a9f4)); outline-offset: 1px; }
      .pd-wish-btns { display: flex; gap: 6px; flex: none; margin-inline-start: auto; }
      .pd-wish-err { flex-basis: 100%; font-size: 12px; color: var(--tmd-bad, var(--error-color, #c0392b)); }
      .pd-fbtn { font: 600 0.82rem/1 inherit; padding: 9px 14px; border-radius: 8px; cursor: pointer;
        border: 1px solid var(--divider-color, #c8c8c8); background: transparent; color: inherit; }
      .pd-fbtn.go { background: #2e9e5b; border-color: transparent; color: #fff; }
      .pd-fbtn.no { background: #c0392b; border-color: transparent; color: #fff; }
      .pd-fbtn[disabled] { opacity: .5; pointer-events: none; }

      /* Quality rating star picker (#1114) — both render paths, under the subtitle. */
      .pd-stars { display: inline-flex; align-items: center; gap: 1px; margin-top: 2px; }
      .pd-star {
        background: none; border: 0; margin: 0; padding: 1px 3px; cursor: pointer;
        font: inherit; font-size: 18px; line-height: 1; border-radius: 6px;
        color: var(--tmd-dim, var(--secondary-text-color, #9e9e9e));
      }
      .pd-star:hover, .pd-star.on { color: var(--tmd-gold, #f5b301); }
      .pd-star:focus-visible { outline: 2px solid var(--tmd-accent, var(--primary-color)); outline-offset: 1px; }
      .pd-star:disabled { cursor: default; opacity: .5; }

      /* Surprise inspections (#1285) — both render paths. Rows carry an
         inline form under them, so the row stacks: line, then form. */
      .pi-hd { font-size: 0.72rem; font-weight: 700; text-transform: uppercase; letter-spacing: .05em;
        opacity: .65; margin: 2px 2px 0; }
      .pd-item + .pi-hd { margin-top: 14px; }
      .pi-hd + .pd-item { margin-top: 7px; }
      .approval-item.pi-item { display: block; }
      .pi-line { display: flex; align-items: center; gap: 10px; }
      .pd-item.loading { opacity: .5; pointer-events: none; }
      .pi-form { margin-top: 10px; padding-top: 10px; display: flex; flex-direction: column; gap: 10px;
        border-top: 1px dashed var(--tmd-border, var(--divider-color, #e0e0e0)); }
      .pi-field { display: flex; flex-direction: column; gap: 5px; font-size: 12.5px; font-weight: 600; min-width: 0; }
      .pi-field input, .pi-field textarea { font: inherit; font-size: 14px; font-weight: 400; padding: 8px 10px;
        border-radius: 8px; border: 1px solid var(--tmd-border, var(--divider-color, #ccc)); box-sizing: border-box;
        width: 100%; background: var(--tmd-surface, var(--card-background-color, #fff));
        color: var(--tmd-text, var(--primary-text-color, #212121)); }
      .pi-field input[type="number"] { max-width: 130px; }
      .pi-field textarea { resize: vertical; }
      .pi-chips { display: flex; flex-wrap: wrap; gap: 6px; }
      .pi-chip { font: inherit; font-size: 13px; font-weight: 600; padding: 7px 12px; border-radius: 999px; cursor: pointer;
        border: 1px solid var(--tmd-border, var(--divider-color, #ccc)); background: transparent;
        color: var(--tmd-text, var(--primary-text-color, #212121)); }
      .pi-chip.on { background: var(--tmd-accent, var(--primary-color, #03a9f4)); border-color: transparent; color: #fff; }
      .pi-check { display: flex; align-items: center; gap: 8px; font-size: 13.5px; cursor: pointer; }
      .pi-check input { width: 18px; height: 18px; margin: 0; flex: none; accent-color: var(--tmd-accent, var(--primary-color, #03a9f4)); }
      .pi-opts { display: flex; flex-direction: column; gap: 6px; }
      .pi-opt { display: flex; align-items: flex-start; gap: 10px; text-align: start; font: inherit; font-size: 13.5px;
        font-weight: 600; padding: 9px 10px; border-radius: 10px; cursor: pointer; background: transparent;
        color: var(--tmd-text, var(--primary-text-color, #212121));
        border: 1px solid var(--tmd-border, var(--divider-color, #ccc)); }
      .pi-opt.on { border-color: var(--tmd-accent, var(--primary-color, #03a9f4));
        box-shadow: inset 0 0 0 1px var(--tmd-accent, var(--primary-color, #03a9f4)); }
      .pi-opt:disabled { opacity: .55; cursor: default; }
      .pi-opt small { display: block; font-weight: 400; font-size: 12px; opacity: .75; margin-top: 2px; }
      .pi-radio { width: 16px; height: 16px; border-radius: 50%; flex: none; margin-top: 1px; box-sizing: border-box;
        border: 2px solid var(--tmd-dim, var(--secondary-text-color, #888)); }
      .pi-opt.on .pi-radio { border-color: var(--tmd-accent, var(--primary-color, #03a9f4));
        background: radial-gradient(circle, var(--tmd-accent, var(--primary-color, #03a9f4)) 40%, transparent 46%); }
      .pi-hint { font-size: 12px; opacity: .75; margin: 0; }
      .pi-btns { display: flex; justify-content: flex-end; flex-wrap: wrap; gap: 8px; }
      .pi-btn { font: inherit; font-size: 13.5px; font-weight: 600; border: 0; border-radius: 8px; padding: 8px 14px;
        cursor: pointer; white-space: nowrap; background: var(--primary-color, #03a9f4); color: var(--text-primary-color, #fff); }
      .pi-btn.sm { padding: 6px 10px; font-size: 12.5px; }
      .pi-btn.ghost { background: transparent; color: var(--primary-text-color, #212121);
        border: 1px solid var(--divider-color, #ccc); }
      .pi-btn.good { background: #27ae60; color: #fff; }
      .pi-btn.bad { background: #e74c3c; color: #fff; }
      .pi-btn[disabled], .pi-icon[disabled] { opacity: .5; pointer-events: none; }
      .pi-icon { width: 34px; height: 34px; border-radius: 50%; border: 0; cursor: pointer; flex: none; display: grid;
        place-items: center; background: var(--secondary-background-color, #eee); color: var(--primary-text-color, #212121); }
      .pi-icon ha-icon { --mdc-icon-size: 18px; }
      .pi-flag.on { background: var(--tmd-accent, var(--primary-color, #03a9f4)); color: #fff; }
      .pd-acts .pi-flag ha-icon { --mdc-icon-size: 18px; }
      /* Real-money ledger: the "Owed" line above the Overview tab. */
      .money-owed { display: flex; flex-wrap: wrap; align-items: center; gap: 4px 8px; margin: 0 0 10px; padding: 8px 10px;
        border-radius: 10px; background: var(--secondary-background-color, #f5f5f5); color: var(--primary-text-color, #212121);
        font-size: 13px; line-height: 1.3; }
      .money-owed ha-icon { --mdc-icon-size: 18px; color: var(--secondary-text-color, #727272); flex: none; }
      .money-owed-label { color: var(--secondary-text-color, #727272); }
      .money-owed-list { display: flex; flex-wrap: wrap; gap: 2px 12px; min-width: 0; }
      .money-owed-item { overflow-wrap: anywhere; }
      .money-owed-item b { font-variant-numeric: tabular-nums; font-weight: 600; }
    `;
    const tokens = window.__taskmate_design && window.__taskmate_design.styles
      ? window.__taskmate_design.styles() : null;
    return tokens ? [tokens, base] : base;
  }

  setConfig(config) {
    if (!config.entity) throw new Error(this._t("common.please_define_entity"));
    this.config = {
      title: "",
      quick_points_amount: 5,
      show_claims: true,
      show_wishes: true,
      show_inspections: true,
            header_color: '#c0392b',
    ...config,
    };
    // Dashboards saved before #1010 stored the English default title; treat it
    // as unset so the translated default is shown instead.
    if (this.config.title === "Parent Dashboard") this.config.title = "";
  }

  getCardSize() { return 6; }
  static async getConfigElement() {
    // The editor ships as its own module so dashboards never parse it.
    await Promise.all([
      import(`./editors/taskmate-parent-dashboard-card-editor.js${new URL(import.meta.url).search}`),
      window.__taskmate_loadTranslations?.(null, ["editor"]),
    ]);
    return document.createElement("taskmate-parent-dashboard-card-editor");
  }
  static getStubConfig() {
    return { entity: "sensor.taskmate_overview" };
  }

  render() {
    if (!this.hass || !this.config) return html``;

    const design = window.__taskmate_design
      ? window.__taskmate_design.apply(this, this.hass, this.config, this.config.entity, "#c0392b")
      : "classic";
    if (design !== "classic") return this._renderDesigned(design);

    const entity = this.hass.states[this.config.entity];
    if (!entity) return html`<ha-card><div class="error-state"><ha-icon icon="mdi:alert-circle"></ha-icon><div>${this._t('common.entity_not_found', { entity: this.config.entity })}</div></div></ha-card>`;
    if (entity.state === "unavailable" || entity.state === "unknown") return html`<ha-card><div class="error-state"><ha-icon icon="mdi:alert-circle"></ha-icon><div>${this._t('common.unavailable')}</div></div></ha-card>`;

    const attrs = (window.__taskmate_attrs && window.__taskmate_attrs(this.hass, this.config.entity)) || entity.attributes || {};
    const children = attrs.children || [];
    // Grown-ups (#1061) only drop out of the per-child lists; approvals and
    // rotation still need every profile to name whoever did the job.
    const family = (window.__taskmate_family_children ? window.__taskmate_family_children(children, this.config) : children);
    const chores = attrs.chores || [];
    const completions = attrs.todays_completions || [];
    // Pending approvals come from the full pending list (not filtered to
    // today) so a completion left pending from a previous day still shows an
    // approve button after a recurring chore resets. `completions` stays
    // today-only for the overview tab's activity display.
    const pendingCompletions = attrs.chore_completions || completions.filter(c => !c.approved);
    const pendingRewardClaims = tmClaimList(attrs.pending_reward_claims);
    const pointsIcon = attrs.points_icon || "mdi:star";
    const pointsName = attrs.points_name || this._t('common.points');
    // Chore swap requests (#1275) wait on a parent too.
    const pendingSwaps = Array.isArray(attrs.swap_requests) ? attrs.swap_requests.length : 0;
    // New wishes (#1284) sit in the Approvals tab unless show_wishes is off.
    const pendingWishes = this.config.show_wishes !== false ? tmWishList(attrs.wish_requests) : [];
    // Surprise inspections (#1285): open ones wait on a parent too.
    const insp = this._inspData(attrs);
    const totalPending = pendingCompletions.length + pendingRewardClaims.length + pendingSwaps + pendingWishes.length + (insp ? insp.open.length : 0);

    const rotationChores = chores.filter(c => ['alternating', 'random', 'balanced'].includes(c.assignment_mode || 'everyone'));

    const tabs = [
      { id: "overview", label: this._t('dashboard.tab_overview'), icon: "mdi:view-dashboard" },
      { id: "approvals", label: this._t('dashboard.tab_approvals'), icon: "mdi:check-circle", count: pendingCompletions.length + pendingWishes.length },
      ...(insp ? [{ id: "inspections", label: this._t('dashboard.tab_inspections'), icon: "mdi:magnify-scan", count: insp.open.length }] : []),
      { id: "points", label: this._t('dashboard.tab_points'), icon: "mdi:star-plus" },
    ];

    if (rotationChores.length > 0) {
      tabs.splice(1, 0, { id: "rotation", label: this._t('dashboard.tab_rotation', {}, 'Rotation'), icon: "mdi:rotate-3d-variant" });
    }

    if (this.config.show_claims) {
      const insertAt = tabs.findIndex(t => t.id === "points");
      tabs.splice(insertAt, 0, { id: "claims", label: this._t('dashboard.tab_claims'), icon: "mdi:gift", count: pendingRewardClaims.length });
    }

    // The Inspections tab can go (feature switched off, show_inspections
    // false): don't leave the card on a tab that no longer exists.
    if (!tabs.some(t => t.id === this._activeSection)) this._activeSection = "overview";

    return html`
      <ha-card>
        <style>:host { --taskmate-header-bg: ${_safeColor(this.config.header_color, '#c0392b')}; }</style>
        <div class="card-header">
          <div class="header-content">
            <ha-icon class="header-icon" icon="mdi:shield-account"></ha-icon>
            <span class="header-title">${this.config.title || this._t('dashboard.default_title')}</span>
          </div>
          ${totalPending > 0 ? html`
            <div class="pending-badge">
              <ha-icon icon="mdi:clock-alert"></ha-icon>
              ${totalPending}
            </div>
          ` : ''}
        </div>

        <div class="tab-nav" lang="${(this.hass && this.hass.language) || ""}">
          ${tabs.map(tab => html`
            <button
              class="tab-btn ${this._activeSection === tab.id ? 'active' : ''}"
              @click="${() => { this._activeSection = tab.id; this.requestUpdate(); }}"
            >
              <ha-icon icon="${tab.icon}"></ha-icon>
              ${tab.label}
              ${tab.count ? html`<span class="tab-badge">${tab.count}</span>` : ''}
            </button>
          `)}
        </div>

        <div class="tab-content">
          ${this._activeSection === "overview" ? html`${this._renderMoneyOwed(attrs, family)}${this._renderOverview(family, chores, completions, pointsIcon, pointsName)}` : ''}
          ${this._activeSection === "rotation" ? this._renderRotation(rotationChores, children, attrs) : ''}
          ${this._activeSection === "approvals" ? this._renderApprovals(pendingCompletions, children, chores, pointsIcon, pendingWishes, pointsName) : ''}
          ${this._activeSection === "claims" ? this._renderClaims(pendingRewardClaims, pointsIcon) : ''}
          ${this._activeSection === "inspections" ? this._renderInspections("classic", insp, children, pointsName) : ''}
          ${this._activeSection === "points" ? this._renderPoints(family, pointsIcon, pointsName) : ''}
        </div>
      </ha-card>
    `;
  }

  /* ══════════════════════════════════════════════════════════════════════
     DESIGNED STYLES (playroom / console / cleanpro) — see taskmate-design.js
     Ported from docs/design/redesigns/frag/12-parent-dashboard.html.
     Preserves the tab state machine (_activeSection) and reuses every
     existing handler.
  ══════════════════════════════════════════════════════════════════════ */

  _designTone(i) { return `var(--tmd-c${(i % 6) + 1})`; }

  // `source` is a child object (so the child's photo travels with
  // the avatar) or a bare icon string; the shared helper accepts either.
  _av(name, source, tone, size) {
    const face = window.__taskmate_child_visual(source);
    const inner = face.kind === "icon"
      ? html`<ha-icon icon="${face.icon}"></ha-icon>`
      : face.kind === "image"
        ? html`<img src="${face.url}" alt="${name || ''}">`
        : window.__taskmate_initials(name, 2);
    return html`<div class="av" style="--av:${size}px;--ac:${tone}">${inner}</div>`;
  }

  // Per-child today progress (approved / total due today), mirroring the
  // classic _renderOverview filter logic, for the designed overview tab.
  _designChildProgress(child, chores, completions, attrs) {
    const todayDow = attrs.today_day_of_week ||
      new Date().toLocaleDateString('en-US', { weekday: 'long' }).toLowerCase();
    const availability = attrs.chore_availability || {};
    const childChores = chores.filter(c => {
      if (c.enabled === false) return false;
      if ((c.disabled_for || []).includes(child.id)) return false;
      const at = c.assigned_to || [];
      const assigned = at.length === 0 || at.includes(child.id);
      if (!assigned) return false;
      const perChild = availability[c.id];
      // Calendar move/removal (#977) settles today outright.
      if (c.occ_today === false) return false;
      if (c.schedule_mode === 'one_shot') {
        if (perChild && perChild[child.id] === false) return false;
      }
      if (c.schedule_mode === 'specific_days' && c.occ_today !== true) {
        const dueDays = Array.isArray(c.due_days) ? c.due_days : [];
        if (dueDays.length > 0 && !dueDays.includes(todayDow)) return false;
      }
      if (c.schedule_mode === 'recurring') {
        if (perChild && perChild[child.id] === false) return false;
      }
      return true;
    });
    const childChoreIds = new Set(childChores.map(c => c.id));
    const approved = completions.filter(c => c.child_id === child.id && c.approved && childChoreIds.has(c.chore_id)).length;
    const total = childChores.length;
    const pct = total > 0 ? Math.min(100, Math.round((approved / total) * 100)) : 0;
    return { approved, total, pct };
  }

  _renderDesigned(design) {
    const hd = _safeColor(this.config.header_color, '#c0392b');
    const entity = this.hass.states[this.config.entity];

    if (!entity) {
      return html`<ha-card class="tmd" style="--hd:${hd}">
        ${this._dHeader(hd, 0)}
        <div class="tmd-bd"><div class="tmd-empty">${this._t('common.entity_not_found', { entity: this.config.entity })}</div></div>
      </ha-card>`;
    }
    if (entity.state === "unavailable" || entity.state === "unknown") {
      return html`<ha-card class="tmd" style="--hd:${hd}">
        ${this._dHeader(hd, 0)}
        <div class="tmd-bd"><div class="tmd-empty">${this._t('common.unavailable')}</div></div>
      </ha-card>`;
    }

    const attrs = (window.__taskmate_attrs && window.__taskmate_attrs(this.hass, this.config.entity)) || entity.attributes || {};
    const children = attrs.children || [];
    // Grown-ups (#1061) only drop out of the per-child lists; approvals and
    // rotation still need every profile to name whoever did the job.
    const family = (window.__taskmate_family_children ? window.__taskmate_family_children(children, this.config) : children);
    const chores = attrs.chores || [];
    const completions = attrs.todays_completions || [];
    const pendingCompletions = attrs.chore_completions || completions.filter(c => !c.approved);
    const pendingRewardClaims = tmClaimList(attrs.pending_reward_claims);
    const pointsIcon = attrs.points_icon || "mdi:star";
    const pointsName = attrs.points_name || this._t('common.points');
    // Chore swap requests (#1275) wait on a parent too.
    const pendingSwaps = Array.isArray(attrs.swap_requests) ? attrs.swap_requests.length : 0;
    // New wishes (#1284) sit in the Approvals tab unless show_wishes is off.
    const pendingWishes = this.config.show_wishes !== false ? tmWishList(attrs.wish_requests) : [];
    // Surprise inspections (#1285): open ones wait on a parent too.
    const insp = this._inspData(attrs);
    const totalPending = pendingCompletions.length + pendingRewardClaims.length + pendingSwaps + pendingWishes.length + (insp ? insp.open.length : 0);

    const rotationChores = chores.filter(c => ['alternating', 'random', 'balanced'].includes(c.assignment_mode || 'everyone'));

    const tabs = [
      { id: "overview", label: this._t('dashboard.tab_overview') },
      { id: "approvals", label: this._t('dashboard.tab_approvals'), count: pendingCompletions.length + pendingWishes.length },
      ...(insp ? [{ id: "inspections", label: this._t('dashboard.tab_inspections'), count: insp.open.length }] : []),
      { id: "points", label: this._t('dashboard.tab_points') },
    ];
    if (rotationChores.length > 0) {
      tabs.splice(1, 0, { id: "rotation", label: this._t('dashboard.tab_rotation', {}, 'Rotation') });
    }
    if (this.config.show_claims) {
      const insertAt = tabs.findIndex(t => t.id === "points");
      tabs.splice(insertAt, 0, { id: "claims", label: this._t('dashboard.tab_claims'), count: pendingRewardClaims.length });
    }

    // Guard: if the active section is no longer present (e.g. rotation/claims
    // toggled off), fall back to overview.
    if (!tabs.some(t => t.id === this._activeSection)) this._activeSection = "overview";

    const tabBar =
      design === "console"  ? this._dTabsConsole(tabs) :
      design === "cleanpro" ? this._dTabsCleanpro(tabs) :
                              this._dTabsPlayroom(tabs);

    let body;
    const sec = this._activeSection;
    if (sec === "overview") body = html`${this._renderMoneyOwed(attrs, family)}${this._dOverview(design, family, chores, completions, attrs, pointsIcon)}`;
    else if (sec === "rotation") body = this._dRotation(design, rotationChores, children, attrs);
    else if (sec === "approvals") body = this._dApprovals(design, pendingCompletions, children, chores, pointsIcon, pendingWishes, pointsName);
    else if (sec === "claims") body = this._dClaims(design, pendingRewardClaims, pointsIcon);
    else if (sec === "inspections") body = this._renderInspections(design, insp, children, pointsName);
    else if (sec === "points") body = this._dPoints(design, family, pointsIcon, pointsName);

    return html`<ha-card class="tmd" style="--hd:${hd}">
      ${this._dHeader(hd, totalPending)}
      <div class="tmd-bd">
        ${tabBar}
        ${body}
      </div>
    </ha-card>`;
  }

  _dHeader(hd, count) {
    const title = this.config.title || this._t('dashboard.default_title');
    return html`
      <div class="tmd-hd">
        <span class="ic">🏠</span>
        <span class="tt">${title}</span>
        ${count > 0 ? html`<span class="cnt">${count}</span>` : ""}
      </div>`;
  }

  _switchTab(id) {
    this._activeSection = id;
    this.requestUpdate();
    if (this.updateComplete) this.updateComplete.then(() => this._syncTabFade(true));
  }

  _dTabsPlayroom(tabs) {
    return html`
      <div class="pd-tabs" lang="${(this.hass && this.hass.language) || ""}">
        ${tabs.map(t => html`
          <button class="pd-tab ${this._activeSection === t.id ? 'active' : ''}"
            @click="${() => this._switchTab(t.id)}">
            ${t.label}${t.count ? html`<span class="tab-cnt">${t.count}</span>` : ""}
          </button>`)}
      </div>`;
  }

  _dTabsConsole(tabs) {
    return html`
      <div class="pd-tabs-cn" @scroll="${() => this._syncTabFade()}">
        ${tabs.map(t => html`
          <button class="pd-tab-cn ${this._activeSection === t.id ? 'active' : ''}"
            @click="${() => this._switchTab(t.id)}">
            ${(t.label || '').toUpperCase()}${t.count ? html`·${t.count}` : ""}
          </button>`)}
      </div>`;
  }

  _dTabsCleanpro(tabs) {
    return html`
      <div class="pd-tabs-cp" @scroll="${() => this._syncTabFade()}">
        ${tabs.map(t => html`
          <button class="pd-tab-cp ${this._activeSection === t.id ? 'active' : ''}"
            @click="${() => this._switchTab(t.id)}">
            ${t.label}${t.count ? html`<span class="tab-cnt">${t.count}</span>` : ""}
          </button>`)}
      </div>`;
  }

  _dEmpty(msg) { return html`<div class="tmd-empty">${msg}</div>`; }

  // Real-money ledger: one small "Owed" line above the Overview tab. The
  // pending-approvals sensor carries `money_owed` only while the ledger is
  // on. Shown to admins and TaskMate parents; `show_money_owed: false` hides
  // it. Grown-up profiles are left out unless they are owed something.
  _moneyOwedRows(attrs, family) {
    const data = attrs && attrs.money_owed;
    if (!data || !Array.isArray(data.children) || this.config.show_money_owed === false) return [];
    if (!(window.__taskmate_is_parent && window.__taskmate_is_parent(this.hass))) return [];
    const shown = new Set((family || []).map(c => c.id));
    const cur = typeof data.currency === "string" ? data.currency : "";
    return data.children
      .filter(r => r && (shown.has(r.child_id) || Number(r.owed)))
      .map(r => {
        const owed = Number(r.owed) || 0;
        const text = this._t('dashboard.money_amount', {
          currency: cur,
          amount: __tmNum(this.hass, Math.abs(owed), { minimumFractionDigits: 2, maximumFractionDigits: 2 }),
        }).trim();
        return { name: r.child_name || "", money: _ltrNums(`${owed < 0 ? "\u2212" : ""}${text}`), owed };
      });
  }

  _renderMoneyOwed(attrs, family) {
    const rows = this._moneyOwedRows(attrs, family);
    if (!rows.length) return '';
    return html`
      <div class="money-owed">
        <ha-icon icon="mdi:cash-multiple"></ha-icon>
        <span class="money-owed-label">${this._t('dashboard.money_owed_label')}</span>
        <span class="money-owed-list">
          ${rows.map(r => html`<span class="money-owed-item ${r.owed > 0 ? 'due' : ''}">${r.name} <b>${r.money}</b></span>`)}
        </span>
      </div>`;
  }

  _dOverview(design, children, chores, completions, attrs, pointsIcon) {
    if (!children.length) return this._dEmpty(this._t('dashboard.empty_no_children'));
    return html`${children.map((child, i) => {
      const tone = this._designTone(i);
      const { approved, total, pct } = this._designChildProgress(child, chores, completions, attrs);
      if (design === "console") {
        return html`
          <div class="row pd-ov-cn" style="--ac:${tone}">
            ${this._av(child.name, child, tone, 34)}
            <div style="flex:1;min-width:0">
              <div class="pd-name">${child.name} <span class="muted pd-mini">${approved}/${total}</span></div>
              <div class="bar" style="margin-top:6px"><i style="width:${pct}%"></i></div>
            </div>
            <div class="pd-pts-cn">${__tmNum(this.hass, child.points)}</div>
          </div>`;
      }
      if (design === "cleanpro") {
        const isParent = window.__taskmate_is_parent(this.hass);
        return html`
          <div class="row pd-ov-cp" style="--ac:${tone}">
            ${this._av(child.name, child, tone, 36)}
            <div style="flex:1;min-width:0">
              <div class="row" style="justify-content:space-between">
                <span class="pd-name-cp">${child.name}</span>
                <span class="muted" style="font-size:12px">${approved}/${total} · ${__tmNum(this.hass, child.points)} ${attrs.points_name || this._t('common.points')}</span>
              </div>
              <div class="bar" style="margin-top:7px;height:8px"><i style="width:${pct}%"></i></div>
            </div>
            ${isParent ? html`<button class="btn ghost round sm"
              title="${this._t('dashboard.tab_points')}"
              @click="${() => this._switchTab('points')}">+</button>` : ""}
          </div>
          ${i < children.length - 1 ? html`<div class="divide" style="margin:0"></div>` : ""}`;
      }
      // playroom
      return html`
        <div class="pd-ov-pl" style="--ac:${tone}">
          <div class="row">
            ${this._av(child.name, child, tone, 42)}
            <div style="flex:1;min-width:0">
              <div class="pd-name">${child.name}</div>
              <div class="muted pd-sub">${_ltrNums(this._t('dashboard.chores_done', { done: approved, total }, `${approved} / ${total} chores done`))}</div>
            </div>
            <div class="big pd-pts">${__tmNum(this.hass, child.points)}<ha-icon icon="${pointsIcon}"></ha-icon></div>
          </div>
          <div class="bar" style="margin-top:9px"><i style="width:${pct}%"></i></div>
        </div>`;
    })}`;
  }

  _dApprovals(design, pending, children, chores, _pointsIcon, wishes = [], pointsName = "") {
    if (!pending.length && !wishes.length) return this._dEmpty(this._t('dashboard.empty_approvals'));
    const childMap = {}; children.forEach(c => { childMap[c.id] = c; });
    const choreMap = {}; chores.forEach(c => { choreMap[c.id] = c; });
    return html`${this._dApprovalRows(pending, childMap, choreMap)}${this._renderWishes(wishes, childMap, pointsName, design)}`;
  }

  // AI photo check: advice beside the photo, in every design. The buttons
  // still decide. Nothing shows for a completion that was never checked.
  _aiAdvice(comp) {
    const advice = aiAdvice(comp);
    if (!advice) return "";
    return html`<div class="pd-ai">
      <span class="pd-ai-chip pd-ai-${advice.kind}" title="${this._t('approvals.ai_hint')}">🤖 ${this._t(advice.label)}</span>${advice.reason ? html` <span class="pd-ai-reason">“${advice.reason}”</span>` : ""}
    </div>`;
  }

  _dApprovalRows(pending, childMap, choreMap) {
    return html`${pending.map((comp, i) => {
      const tone = this._designTone(i);
      const child = childMap[comp.child_id];
      const isLoading = !!this._loading[comp.completion_id];
      const time = comp.completed_at
        ? new Date(comp.completed_at).toLocaleTimeString(...__tmDateArgs(this.hass, { hour: "2-digit", minute: "2-digit" }, "time")) : "";
      const pts = comp.points || choreMap[comp.chore_id]?.points || 0;
      const photoUrl = this._photoHref(comp.photo_url);
      const photoCap = this._photoCaption(comp.chore_name, child && child.name, comp.completed_at);
      const photo = photoUrl
        ? html`<a class="pd-photo-link" href="${photoUrl}" target="_blank" rel="noopener"
            @click="${(e) => this._openPhoto(e, photoUrl, photoCap)}"
            title="${this._t('approvals.view_photo') || 'View photo'}"><div class="pd-photo"><img src="${photoUrl}" alt=""></div></a>`
        : "";
      // The chore's "what done looks like" picture, beside the evidence.
      const refUrl = typeof comp.reference_image_url === "string" && comp.reference_image_url.startsWith("/api/taskmate/image/")
        ? comp.reference_image_url : "";
      const ref = refUrl
        ? html`<a class="pd-photo-link" href="${refUrl}" target="_blank" rel="noopener"
            @click="${(e) => this._openPhoto(e, refUrl, `★ ${this._t('approvals.reference_label')} · ${comp.chore_name || ''}`)}"
            title="${this._t('approvals.reference_title')}"><div class="pd-photo pd-ref"><img src="${refUrl}" alt=""><span class="pd-ref-badge">★</span></div></a>`
        : "";
      const qty = comp.quantity ? ` · 🔢 ${comp.quantity} ${comp.quantity_unit || ""}` : "";
      const acts = html`
        <button class="btn good sm round" ?disabled="${isLoading}" title="${this._t('common.approve')}"
          @click="${() => this._handleApprove(comp.completion_id)}">✓</button>
        <button class="btn bad sm round" ?disabled="${isLoading}" title="${this._t('common.reject')}"
          @click="${() => this._handleReject(comp.completion_id)}">✕</button>`;
      return html`
        <div class="row pd-item ${isLoading ? 'loading' : ''}" style="--ac:${tone}">
          ${this._av(child?.name || '?', child, tone, 36)}
          <div style="flex:1;min-width:0">
            <div class="pd-item-title">${comp.chore_name || choreMap[comp.chore_id]?.name || this._t('common.unknown')}</div>
            <div class="muted pd-item-sub">${child?.name || this._t('common.unknown')}${time ? ` · ${time}` : ""} · +${__tmNum(this.hass, pts)}${qty}</div>
            ${this._aiAdvice(comp)}
            ${this._renderStars(comp)}
          </div>
          ${ref}
          ${photo}
          <div class="pd-acts">${acts}</div>
        </div>`;
    })}`;
  }

  _dClaims(design, claims, _pointsIcon) {
    if (!claims.length) return this._dEmpty(this._t('dashboard.empty_claims'));
    return html`${claims.map((claim, i) => {
      const tone = this._designTone(i);
      const isLoading = !!this._loading[claim.claim_id];
      const time = claim.claimed_at
        ? new Date(claim.claimed_at).toLocaleTimeString(...__tmDateArgs(this.hass, { hour: "2-digit", minute: "2-digit" }, "time")) : "";
      return html`
        <div class="row pd-item ${isLoading ? 'loading' : ''}" style="--ac:${tone}">
          <div class="pd-photo"><ha-icon icon="${claim.reward_icon || 'mdi:gift'}"></ha-icon></div>
          <div style="flex:1;min-width:0">
            <div class="pd-item-title">${claim.reward_name}</div>
            <div class="muted pd-item-sub">${claim.child_name}${time ? ` · ${time}` : ""} · ${__tmNum(this.hass, claim.cost)}</div>
          </div>
          <div class="pd-acts">
            <button class="btn good sm round" ?disabled="${isLoading}" title="${this._t('common.approve')}"
              @click="${() => this._handleApproveReward(claim.claim_id)}">✓</button>
            <button class="btn bad sm round" ?disabled="${isLoading}" title="${this._t('common.reject')}"
              @click="${() => this._handleRejectReward(claim.claim_id)}">✕</button>
          </div>
        </div>`;
    })}`;
  }

  _dRotation(design, rotationChores, children, attrs) {
    if (!rotationChores.length) {
      return this._dEmpty(this._t('dashboard.empty_rotation', {}, 'No rotating chores configured'));
    }
    const childById = Object.fromEntries((children || []).map(c => [c.id, c]));
    const groups = attrs.task_groups || [];
    const groupByChoreId = {};
    for (const g of groups) for (const cid of (g.chore_ids || [])) groupByChoreId[cid] = g;
    const unknown = this._t('dashboard.rotation_unassigned', {}, 'Nobody');
    return html`${rotationChores.map((chore, i) => {
      const tone = this._designTone(i);
      const currentChild = childById[chore.assignment_current_child_id || ''];
      const pool = (chore.assigned_to && chore.assigned_to.length) ? chore.assigned_to : (children || []).map(c => c.id);
      const group = groupByChoreId[chore.id];
      const isSticky = group && group.policy === 'sticky';
      const isStickyFollower = isSticky && group.chore_ids[0] !== chore.id;
      const skipDisabled = pool.length <= 1 || isStickyFollower;
      const key = `skip_${chore.id}`;
      const loading = !!this._loading[key];
      return html`
        <div class="row pd-item ${loading ? 'loading' : ''}" style="--ac:${tone}">
          ${this._av(currentChild?.name || '?', currentChild?.avatar ? currentChild : 'mdi:rotate-3d-variant', tone, 36)}
          <div style="flex:1;min-width:0">
            <div class="pd-item-title">${chore.name}</div>
            <div class="muted pd-item-sub">${currentChild?.name || unknown} · ${this._t(`dashboard.mode_${chore.assignment_mode}`)}${group ? ` · ${group.policy === 'sticky' ? '🔗' : '🔀'} ${group.name}` : ""}</div>
          </div>
          <div class="pd-acts">
            <button class="btn ghost sm round" ?disabled="${skipDisabled}"
              title="${this._t('dashboard.rotation_skip_hint', {}, 'Skip current child and move to the next in rotation (today only)')}"
              @click="${() => this._handleSkip(chore.id)}">⏭</button>
          </div>
        </div>`;
    })}`;
  }

  _dPoints(design, children, pointsIcon, pointsName) {
    if (!children.length) return this._dEmpty(this._t('dashboard.empty_no_children'));
    const amount = this.config.quick_points_amount || 5;
    return html`${children.map((child, i) => {
      const tone = this._designTone(i);
      return html`
        <div class="row pd-item" style="--ac:${tone}">
          ${this._av(child.name, child, tone, 36)}
          <div style="flex:1;min-width:0">
            <div class="pd-item-title">${child.name}</div>
            <div class="muted pd-item-sub">${__tmNum(this.hass, child.points)} ${pointsName}</div>
          </div>
          <div class="pd-acts">
            <button class="btn bad sm round"
              title="${this._t('dashboard.btn_remove_points_title', { amount, pointsName })}"
              @click="${() => this._handlePoints(child.id, -amount)}">−</button>
            <button class="btn good sm round"
              title="${this._t('dashboard.btn_add_points_title', { amount, pointsName })}"
              @click="${() => this._handlePoints(child.id, amount)}">+</button>
          </div>
        </div>`;
    })}`;
  }

  _renderOverview(children, chores, completions, pointsIcon, _pointsName) {
    if (!children.length) return html`<div class="empty-section"><ha-icon icon="mdi:account-group"></ha-icon><span>${this._t('dashboard.empty_no_children')}</span></div>`;

    const attrs = (window.__taskmate_attrs && window.__taskmate_attrs(this.hass, this.config?.entity)) || {};
    const todayDow = attrs.today_day_of_week ||
      new Date().toLocaleDateString('en-US', { weekday: 'long' }).toLowerCase();
    const availability = attrs.chore_availability || {};

    const timedSessions = attrs.active_timed_sessions || [];
    const childById = Object.fromEntries(children.map(c => [c.id, c]));
    const choreById = Object.fromEntries(chores.map(c => [c.id, c]));

    return html`
      ${timedSessions.length > 0 ? html`
        <div class="timed-sessions-section">
          ${timedSessions.map(s => {
            const sChild = childById[s.child_id];
            const sChore = choreById[s.chore_id];
            if (!sChild || !sChore) return '';
            let elapsed = s.total_seconds_today || 0;
            if (s.state === 'running' && s.current_segment_start) {
              elapsed += Math.max(0, Math.floor((Date.now() - new Date(s.current_segment_start).getTime()) / 1000));
            }
            const mins = Math.floor(elapsed / 60);
            const secs = elapsed % 60;
            return html`
              <div class="timed-session-row">
                <ha-icon icon="mdi:timer-outline" style="color: ${s.state === 'running' ? '#2ecc71' : '#e67e22'};"></ha-icon>
                <span><strong>${sChild.name}</strong> — ${sChore.name} (${String(mins).padStart(2,'0')}:${String(secs).padStart(2,'0')})</span>
                ${s.state === 'paused' ? html`<span class="paused-tag">${this._t('dashboard.paused_tag')}</span>` : ''}
              </div>
            `;
          })}
        </div>
      ` : ''}
      ${children.map(child => {
        const childChores = chores.filter(c => {
          // Skip disabled chores (one-shot completed or expired)
          if (c.enabled === false) return false;
          if ((c.disabled_for || []).includes(child.id)) return false;

          const at = c.assigned_to || [];
          const assigned = at.length === 0 || at.includes(child.id);
          if (!assigned) return false;
          const perChild = availability[c.id];
          // Calendar move/removal (#977) settles today outright.
          if (c.occ_today === false) return false;
          // One-shot: use is_available check (same as recurring)
          if (c.schedule_mode === 'one_shot') {
            if (perChild && perChild[child.id] === false) return false;
          }
          // Mode A: due days check
          if (c.schedule_mode === 'specific_days' && c.occ_today !== true) {
            const dueDays = Array.isArray(c.due_days) ? c.due_days : [];
            if (dueDays.length > 0 && !dueDays.includes(todayDow)) return false;
          }
          // Mode B: recurrence availability check
          if (c.schedule_mode === 'recurring') {
            if (perChild && perChild[child.id] === false) return false;
          }
          // Weekly target (#883): quota filled for the week, so it is neither
          // outstanding nor part of today's total.
          const weeklyTarget = Number(c.weekly_target) || 0;
          if (weeklyTarget > 0 && Number((child.weekly_chore_progress || {})[c.id] || 0) >= weeklyTarget) return false;
          return true;
        });
        const childChoreIds = new Set(childChores.map(c => c.id));
        const approved = completions.filter(c => c.child_id === child.id && c.approved && childChoreIds.has(c.chore_id)).length;
        const total = childChores.length;
        const pct = total > 0 ? Math.min(100, (approved / total) * 100) : 0;
        const isComplete = total > 0 && approved >= total;
        const cls = isComplete ? "complete" : pct > 0 ? "partial" : "none";

        const isParent = window.__taskmate_is_parent(this.hass);
        const outstanding = childChores.filter(c => {
          const doneToday = completions.filter(
            x => x.child_id === child.id && x.chore_id === c.id && !x.bonus_subtask_id
          ).length;
          return doneToday < (c.daily_limit || 1);
        });
        const isOpen = !!this._expanded[child.id];

        return html`
          <div class="child-tile ${isParent ? 'tm-expandable' : ''}">
            <div class="child-avatar">
              ${this._avatarGlyph(child)}
            </div>
            <div class="child-tile-main"
              @click="${isParent ? () => { this._expanded = { ...this._expanded, [child.id]: !isOpen }; this.requestUpdate(); } : null}">
              <div class="child-tile-header">
                <span class="child-tile-name">${child.name}</span>
                <span class="points-pill">
                  <ha-icon icon="${pointsIcon}"></ha-icon>
                  ${__tmNum(this.hass, child.points)}
                </span>
              </div>
              <div class="progress-row">
                <div class="progress-bar">
                  <div class="progress-fill ${cls}" style="width: ${pct}%"></div>
                </div>
                <span class="progress-label">${approved}/${total}</span>
              </div>
              ${isParent && isOpen ? html`
                <div class="tm-outstanding" @click="${(e) => e.stopPropagation()}">
                  <div class="tm-outstanding-hdr">${this._t('common.complete_on_behalf_heading')}</div>
                  ${outstanding.length === 0 ? html`
                    <div class="tm-all-done">${this._t('common.complete_on_behalf_all_done')}</div>
                  ` : outstanding.map(c => {
                    const key = `behalf_${child.id}_${c.id}`;
                    const loading = !!this._loading[key];
                    return html`
                      <div class="tm-outstanding-row">
                        <span class="tm-outstanding-name">${c.name}</span>
                        <span class="tm-outstanding-pts">
                          <ha-icon icon="${pointsIcon}" style="--mdc-icon-size:14px;"></ha-icon>${__tmNum(this.hass, c.points)}
                        </span>
                        <button class="btn-complete-behalf" ?disabled="${loading}"
                          title="${this._t('common.complete_on_behalf_tooltip', { name: child.name })}"
                          @click="${() => this._handleCompleteOnBehalf(c.id, child.id)}">
                          <ha-icon icon="mdi:check" style="--mdc-icon-size:16px;"></ha-icon>
                          ${this._t('common.complete_on_behalf')}
                        </button>
                      </div>
                    `;
                  })}
                </div>
              ` : ''}
            </div>
          </div>
        `;
      })}
    `;
  }

  _renderRotation(rotationChores, children, attrs) {
    if (!rotationChores.length) {
      return html`
        <div class="empty-section">
          <ha-icon icon="mdi:rotate-3d-variant"></ha-icon>
          <span>${this._t('dashboard.empty_rotation', {}, 'No rotating chores configured')}</span>
        </div>
      `;
    }
    const childById = Object.fromEntries((children || []).map(c => [c.id, c]));
    const groups = attrs.task_groups || [];
    const groupByChoreId = {};
    for (const g of groups) {
      for (const cid of (g.chore_ids || [])) {
        groupByChoreId[cid] = g;
      }
    }
    const unknown = this._t('dashboard.rotation_unassigned', {}, 'Nobody');
    return html`
      ${rotationChores.map(chore => {
        const currentChildId = chore.assignment_current_child_id || '';
        const currentChild = childById[currentChildId];
        const pool = (chore.assigned_to && chore.assigned_to.length) ? chore.assigned_to : (children || []).map(c => c.id);
        const poolSize = pool.length;
        const isSticky = groupByChoreId[chore.id] && groupByChoreId[chore.id].policy === 'sticky';
        const isStickyFollower = isSticky && groupByChoreId[chore.id].chore_ids[0] !== chore.id;
        const skipDisabled = poolSize <= 1 || isStickyFollower;
        const group = groupByChoreId[chore.id];
        const key = `skip_${chore.id}`;
        const loading = !!this._loading[key];
        return html`
          <div class="approval-item ${loading ? 'loading' : ''}">
            <div class="approval-child-avatar" style="background: linear-gradient(135deg, #16a085, #1abc9c);">
              ${this._avatarGlyph(currentChild, "mdi:rotate-3d-variant")}
            </div>
            <div class="approval-info">
              <span class="approval-chore">${chore.name}</span>
              <span class="approval-meta">
                <ha-icon icon="mdi:account" style="--mdc-icon-size: 14px;"></ha-icon>
                ${currentChild?.name || unknown}
                · <span>${this._t(`dashboard.mode_${chore.assignment_mode}`)}</span>
                ${group ? html`· <span>${group.policy === 'sticky' ? '🔗' : '🔀'} ${group.name}</span>` : ''}
              </span>
            </div>
            <div class="approval-actions">
              <button
                class="btn-reject"
                title="${this._t('dashboard.rotation_skip_hint', {}, 'Skip current child and move to the next in rotation (today only)')}"
                ?disabled="${skipDisabled}"
                style="${skipDisabled ? 'opacity:0.4; cursor: not-allowed;' : ''}"
                @click="${() => this._handleSkip(chore.id)}"
              >
                <ha-icon icon="mdi:skip-next"></ha-icon>
              </button>
            </div>
          </div>
        `;
      })}
    `;
  }

  _renderApprovals(pending, children, chores, pointsIcon, wishes = [], pointsName = "") {
    if (!pending.length && !wishes.length) return html`
      <div class="empty-section">
        <ha-icon icon="mdi:check-all" style="color: #2ecc71;"></ha-icon>
        <span>${this._t('dashboard.empty_approvals')}</span>
      </div>
    `;

    const childMap = {};
    children.forEach(c => { childMap[c.id] = c; });
    const choreMap = {};
    chores.forEach(c => { choreMap[c.id] = c; });

    return html`
      ${pending.map(comp => {
        const child = childMap[comp.child_id];
        const chore = choreMap[comp.chore_id];
        const isLoading = this._loading[comp.completion_id];
        const time = new Date(comp.completed_at).toLocaleTimeString(...__tmDateArgs(this.hass, { hour: "2-digit", minute: "2-digit" }, "time"));

        return html`
          <div class="approval-item ${isLoading ? 'loading' : ''}">
            <div class="approval-child-avatar">
              ${this._avatarGlyph(child)}
            </div>
            <div class="approval-info">
              <div class="approval-chore">${comp.chore_name || chore?.name || this._t('common.unknown')}</div>
              <div class="approval-meta">
                <span>${child?.name || this._t('common.unknown')}</span>
                <span>•</span>
                <span>${time}</span>
                <span class="approval-points">
                  <ha-icon icon="${pointsIcon}"></ha-icon>
                  +${__tmNum(this.hass, comp.points || chore?.points || 0)}
                </span>
              </div>
              ${this._aiAdvice(comp)}
              ${this._renderStars(comp)}
              ${this._photoHref(comp.photo_url) ? html`
                <a class="approval-photo" href="${this._photoHref(comp.photo_url)}" target="_blank" rel="noopener"
                   @click="${(e) => this._openPhoto(e, this._photoHref(comp.photo_url), this._photoCaption(comp.chore_name || chore?.name, child && child.name, comp.completed_at))}"
                   title="${this._t('approvals.view_photo') || 'View photo'}">
                  <img src="${this._photoHref(comp.photo_url)}" alt="" loading="lazy">
                </a>
              ` : ''}
            </div>
            <div class="approval-actions">
              <button class="btn-approve" @click="${() => this._handleApprove(comp.completion_id)}" title="${this._t('common.approve')}" aria-label="${this._t('common.approve')}">
                <ha-icon icon="mdi:check-bold"></ha-icon>
              </button>
              <button class="btn-reject" @click="${() => this._handleReject(comp.completion_id)}" title="${this._t('common.reject')}" aria-label="${this._t('common.reject')}">
                <ha-icon icon="mdi:close-thick"></ha-icon>
              </button>
            </div>
          </div>
        `;
      })}
      ${this._renderWishes(wishes, childMap, pointsName, "classic")}
    `;
  }

  _renderClaims(claims, pointsIcon) {
    if (!claims.length) return html`
      <div class="empty-section">
        <ha-icon icon="mdi:gift-outline" style="color: #9b59b6;"></ha-icon>
        <span>${this._t('dashboard.empty_claims')}</span>
      </div>
    `;

    return html`
      ${claims.map(claim => {
        const isLoading = this._loading[claim.claim_id];
        const time = new Date(claim.claimed_at).toLocaleTimeString(...__tmDateArgs(this.hass, { hour: "2-digit", minute: "2-digit" }, "time"));
        return html`
          <div class="claim-item ${isLoading ? 'loading' : ''}">
            <div class="claim-icon-wrap">
              <ha-icon icon="${claim.reward_icon || 'mdi:gift'}"></ha-icon>
            </div>
            <div class="claim-info">
              <div class="claim-reward-name">${claim.reward_name}</div>
              <div class="claim-meta">
                ${claim.child_name} • ${time} •
                <span style="display:inline-flex;align-items:center;gap:2px;color:#e67e22;font-weight:600;">
                  <ha-icon icon="${pointsIcon}" style="--mdc-icon-size:11px;color:#f1c40f;"></ha-icon>
                  ${__tmNum(this.hass, claim.cost)}
                </span>
              </div>
            </div>
            <div class="approval-actions">
              <button class="btn-approve" @click="${() => this._handleApproveReward(claim.claim_id)}" title="${this._t('common.approve')}" aria-label="${this._t('common.approve')}">
                <ha-icon icon="mdi:check-bold"></ha-icon>
              </button>
              <button class="btn-reject" @click="${() => this._handleRejectReward(claim.claim_id)}" title="${this._t('common.reject')}" aria-label="${this._t('common.reject')}">
                <ha-icon icon="mdi:close-thick"></ha-icon>
              </button>
            </div>
          </div>
        `;
      })}
    `;
  }

  _renderPoints(children, pointsIcon, pointsName) {
    const amount = this.config.quick_points_amount || 5;

    return html`
      ${children.map(child => html`
        <div class="quick-points-row">
          <div class="qp-avatar">
            ${this._avatarGlyph(child)}
          </div>
          <span class="qp-name">${child.name}</span>
          <span class="qp-points">
            <ha-icon icon="${pointsIcon}"></ha-icon>
            ${__tmNum(this.hass, child.points)}
          </span>
          <div class="qp-actions">
            <button class="btn-remove" @click="${() => this._handlePoints(child.id, -amount)}" title="${this._t('dashboard.btn_remove_points_title', { amount, pointsName })}" aria-label="${this._t('dashboard.btn_remove_points_title', { amount, pointsName })}">
              <ha-icon icon="mdi:minus"></ha-icon>
            </button>
            <button class="btn-add" @click="${() => this._handlePoints(child.id, amount)}" title="${this._t('dashboard.btn_add_points_title', { amount, pointsName })}" aria-label="${this._t('dashboard.btn_add_points_title', { amount, pointsName })}">
              <ha-icon icon="mdi:plus"></ha-icon>
            </button>
          </div>
        </div>
      `)}
    `;
  }

  /* ── Wish requests (#1284) ─────────────────────────────────────────────
     New wishes wait for a parent's yes or no, like a chore or a claim. ✓ and
     ✕ open a short form under the row (the target to approve at, or an
     optional reason for the child) rather than acting on one tap: approving
     sets what the child saves towards, so it gets a second look. */

  _wishRequests() {
    if (!this.hass || !this.config || this.config.show_wishes === false) return [];
    const attrs = (window.__taskmate_attrs && window.__taskmate_attrs(this.hass, this.config.entity))
      || this.hass?.states?.[this.config.entity]?.attributes || {};
    return tmWishList(attrs.wish_requests);
  }

  _openWishForm(wish, mode) {
    const f = this._wishForm;
    if (f && f.id === wish.wish_id && f.mode === mode) { this._wishForm = null; return; }
    this._wishForm = { id: wish.wish_id, mode, target: String(wish.target ?? ""), reason: "", error: "" };
  }

  _renderWishes(wishes, childMap, pointsName, design) {
    if (!wishes.length) return "";
    const classic = design === "classic";
    return html`
      <div class="pd-section-hd">${this._t('dashboard.wishes_heading')}</div>
      ${wishes.map((w, i) => {
        const child = childMap[w.child_id];
        const name = w.child_name || child?.name || this._t('common.unknown');
        const busy = !!this._loading[w.wish_id];
        const safeImg = tmSafeImageUrl(w.image_url);
        const pic = (safeImg && this._signed[safeImg]) || "";
        const link = tmSafeLink(w.link);
        const time = w.requested_at
          ? new Date(w.requested_at).toLocaleDateString(...__tmDateArgs(this.hass, { month: "short", day: "numeric" }, "date")) : "";
        // "Mia suggested 250 Points · Nov 23": the suggestion names the child.
        const sub = [this._t('dashboard.wish_suggested', { child: name, points: __tmNum(this.hass, Number(w.target) || 0), points_name: pointsName }), time]
          .filter(Boolean).join(" · ");
        const tone = this._designTone(i);
        const avatar = classic
          ? html`<div class="approval-child-avatar">${this._avatarGlyph(child)}</div>`
          : this._av(name, child, tone, 36);
        const thumb = pic
          ? html`<a class="pd-photo-link" href="${pic}" target="_blank" rel="noopener"
              @click="${(e) => this._openPhoto(e, pic, [w.wish_name, name].filter(Boolean).join(" · "))}"
              title="${w.wish_name || ''}"><div class="pd-photo"><img src="${pic}" alt=""></div></a>`
          : "";
        const linkBtn = link
          ? html`<a class="pd-wish-link" href="${link}" target="_blank" rel="noopener noreferrer"
              title="${this._t('wishlist.open_link')}" aria-label="${this._t('wishlist.open_link')}"><ha-icon icon="mdi:open-in-new"></ha-icon></a>`
          : "";
        const acts = classic
          ? html`
            <button class="btn-approve" ?disabled="${busy}" @click="${() => this._openWishForm(w, 'approve')}"
              title="${this._t('common.approve')}" aria-label="${this._t('common.approve')}"><ha-icon icon="mdi:check-bold"></ha-icon></button>
            <button class="btn-reject" ?disabled="${busy}" @click="${() => this._openWishForm(w, 'decline')}"
              title="${this._t('dashboard.wish_decline')}" aria-label="${this._t('dashboard.wish_decline')}"><ha-icon icon="mdi:close-thick"></ha-icon></button>`
          : html`
            <button class="btn good sm round" ?disabled="${busy}" title="${this._t('common.approve')}"
              aria-label="${this._t('common.approve')}" @click="${() => this._openWishForm(w, 'approve')}">✓</button>
            <button class="btn bad sm round" ?disabled="${busy}" title="${this._t('dashboard.wish_decline')}"
              aria-label="${this._t('dashboard.wish_decline')}" @click="${() => this._openWishForm(w, 'decline')}">✕</button>`;
        const top = html`
          ${avatar}
          <div class="pd-wish-info">
            <div class="${classic ? 'approval-chore' : 'pd-item-title'}"><ha-icon class="pd-wish-heart" icon="mdi:heart-outline"></ha-icon>${w.wish_name || this._t('common.unknown')}${linkBtn}</div>
            <div class="${classic ? 'approval-meta' : 'muted pd-item-sub'}">${sub}</div>
          </div>
          ${thumb}
          <div class="${classic ? 'approval-actions' : 'pd-acts'}">${acts}</div>`;
        const form = this._wishForm && this._wishForm.id === w.wish_id ? this._renderWishForm(w, name, classic) : "";
        return classic
          ? html`<div class="approval-item pd-wish ${busy ? 'loading' : ''}"><div class="pd-wish-top">${top}</div>${form}</div>`
          : html`<div class="pd-item pd-wish ${busy ? 'loading' : ''}" style="--ac:${tone}"><div class="row">${top}</div>${form}</div>`;
      })}`;
  }

  _renderWishForm(w, childName, classic) {
    const f = this._wishForm;
    const busy = !!this._loading[w.wish_id];
    const btn = (kind) => classic ? `pd-fbtn ${kind}` : `btn sm ${kind === "go" ? "good" : kind === "no" ? "bad" : "ghost"}`;
    const set = (patch) => { this._wishForm = { ...this._wishForm, ...patch }; };
    const cancel = html`<button type="button" class="${btn('plain')}" ?disabled="${busy}"
      @click="${() => { this._wishForm = null; }}">${this._t('common.cancel')}</button>`;
    if (f.mode === "approve") {
      return html`
        <div class="pd-wish-form">
          <label class="pd-wish-field">
            <span>${this._t('dashboard.wish_target_label')}</span>
            <input class="pd-input" type="number" inputmode="numeric" min="1" max="100000" step="1"
              .value="${f.target}" ?disabled="${busy}"
              @input="${(e) => set({ target: e.target.value, error: "" })}"
              @keydown="${(e) => { if (e.key === "Enter") this._handleApproveWish(w); }}">
          </label>
          <div class="pd-wish-btns">
            ${cancel}
            <button type="button" class="${btn('go')}" ?disabled="${busy}"
              @click="${() => this._handleApproveWish(w)}">${this._t('common.approve')}</button>
          </div>
          ${f.error ? html`<div class="pd-wish-err" role="alert">${f.error}</div>` : ""}
        </div>`;
    }
    return html`
      <div class="pd-wish-form">
        <label class="pd-wish-field">
          <span>${this._t('dashboard.wish_reason_label', { name: childName })}</span>
          <input class="pd-input" type="text" maxlength="200" .value="${f.reason}" ?disabled="${busy}"
            placeholder="${this._t('dashboard.wish_reason_placeholder')}"
            @input="${(e) => set({ reason: e.target.value })}"
            @keydown="${(e) => { if (e.key === "Enter") this._handleDeclineWish(w); }}">
        </label>
        <div class="pd-wish-btns">
          ${cancel}
          <button type="button" class="${btn('no')}" ?disabled="${busy}"
            @click="${() => this._handleDeclineWish(w)}">${this._t('dashboard.wish_decline')}</button>
        </div>
      </div>`;
  }

  async _handleApproveWish(w) {
    const id = w.wish_id;
    const f = this._wishForm;
    if (!f || f.id !== id || this._loading[id]) return;
    const raw = String(f.target ?? "").trim();
    const target = raw === "" ? Number(w.target) : Number(raw);
    if (!Number.isInteger(target) || target < 1 || target > 100000) {
      this._wishForm = { ...f, error: this._t('dashboard.wish_err_target', { max: __tmNum(this.hass, 100000) }) };
      return;
    }
    this._loading = { ...this._loading, [id]: true };
    try {
      await this.hass.callService("taskmate", "approve_wish", { wish_id: id, target });
      this._wishForm = null;
    } catch (e) {
      this._notifyServiceError("approve_wish", e, `taskmate_dashboard_approve_wish_${id}`);
    } finally {
      this._loading = { ...this._loading, [id]: false };
    }
  }

  async _handleDeclineWish(w) {
    const id = w.wish_id;
    const f = this._wishForm;
    if (!f || f.id !== id || this._loading[id]) return;
    const reason = String(f.reason || "").trim().slice(0, 200);
    this._loading = { ...this._loading, [id]: true };
    try {
      await this.hass.callService("taskmate", "decline_wish", { wish_id: id, ...(reason ? { reason } : {}) });
      this._wishForm = null;
    } catch (e) {
      this._notifyServiceError("decline_wish", e, `taskmate_dashboard_decline_wish_${id}`);
    } finally {
      this._loading = { ...this._loading, [id]: false };
    }
  }

  /* ── Surprise inspections (#1285) ─────────────────────────────────────
     The pending-approvals sensor publishes `inspection_settings` while the
     feature is on (that is what shows the tab), plus `open_inspections` and
     `inspectable_completions` while they have rows. Every action is a
     taskmate.* service. The forms open inline under their row, one at a
     time, in both render paths, so they work the same on a phone. */

  _inspData(attrs) {
    if (!this.config || this.config.show_inspections === false) return null;
    const settings = attrs && attrs.inspection_settings;
    if (!settings || typeof settings !== "object") return null;
    const list = (v) => (Array.isArray(v) ? v : []);
    // Inspections the child wasn't told about aren't on the sensor, which the
    // child can read too. The card asks for those itself.
    const secret = list(this._inspSecret);
    const hidden = new Set(secret.map((r) => r.completion_id));
    return {
      settings,
      open: [...list(attrs.open_inspections), ...secret],
      recent: list(attrs.inspectable_completions).filter((r) => !hidden.has(r.completion_id)),
    };
  }

  /** Fetch the secret inspections; a non-parent is refused and sees none. */
  async _loadSecretInspections() {
    if (this.config?.show_inspections === false || !this.hass || typeof this.hass.callWS !== "function") return;
    let rows = [];
    try {
      rows = ((await this.hass.callWS({ type: "taskmate/inspection/secret" })) || {}).open || [];
    } catch (_e) { /* not a parent, or an older backend */ }
    if (JSON.stringify(rows) === JSON.stringify(this._inspSecret || [])) return;
    this._inspSecret = rows;
    this.requestUpdate();
  }

  // "1h 58m" / "12m" until an ISO time (never negative), as in the panel.
  _inspLeft(iso) {
    const ms = new Date(iso).getTime() - Date.now();
    if (!Number.isFinite(ms)) return "—";
    const mins = Math.max(0, Math.round(ms / 60000));
    const h = Math.floor(mins / 60);
    return h
      ? this._t("dashboard.insp_left_hm", { h, m: String(mins % 60).padStart(2, "0") })
      : this._t("dashboard.insp_left_m", { m: mins });
  }

  /** A stored "HH:MM" in Home Assistant's time format (12- or 24-hour). */
  _inspClock(hhmm) {
    return window.__taskmate_dates ? window.__taskmate_dates.clock(this.hass, hhmm) : String(hhmm || "");
  }

  _inspTime(iso) {
    const d = new Date(iso);
    return isNaN(d) ? "" : d.toLocaleTimeString(...__tmDateArgs(this.hass, { hour: "2-digit", minute: "2-digit" }, "time"));
  }

  // When "Until bedtime" started now really closes. Mirrors the server's
  // inspection_until (and the panel's start dialog): bedtime today in HA's
  // time zone, or the fallback when that's under min_minutes away. Both
  // numbers come from the sensor so the card can't drift from the server.
  _inspBedUntil(settings, now = Date.now()) {
    const rule = (settings && settings.bed_rule) || {};
    const minMinutes = Number.isFinite(rule.min_minutes) ? rule.min_minutes : 30;
    const fallbackHours = Number.isFinite(rule.fallback_hours) ? rule.fallback_hours : 1;
    const tz = (this.hass && this.hass.config && this.hass.config.time_zone) || undefined;
    const opts = { hourCycle: "h23", year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit" };
    let fmt;
    try {
      fmt = new Intl.DateTimeFormat("en-US", { timeZone: tz, ...opts });
    } catch (_e) {
      fmt = new Intl.DateTimeFormat("en-US", opts);
    }
    const wall = (ms) => {
      const p = {};
      for (const { type, value } of fmt.formatToParts(new Date(ms))) p[type] = Number(value);
      return p;
    };
    const p = wall(now);
    const nowSec = Math.floor(now / 1000) * 1000;
    // The zone's offset right now, as wall-clock minus UTC.
    const offset = Date.UTC(p.year, p.month - 1, p.day, p.hour % 24, p.minute, p.second) - nowSec;
    const [bh, bm] = String((settings && settings.bedtime) || "20:00").split(":").map(Number);
    const bedtime = Date.UTC(p.year, p.month - 1, p.day, bh || 0, bm || 0) - offset;
    const fallback = bedtime - now < minMinutes * 60000;
    const w = wall(fallback ? now + fallbackHours * 3600000 : bedtime);
    const time = `${String(w.hour % 24).padStart(2, "0")}:${String(w.minute).padStart(2, "0")}`;
    return { time, fallback, minutes: minMinutes };
  }

  // The same rounding and clamp the server applies (0 – 10000).
  _inspBonus(value) {
    return Math.max(0, Math.min(10000, Math.round(Number(value) || 0)));
  }

  // Tapping the same action again closes its form.
  _toggleInspForm(kind, row, settings) {
    const key = kind === "start" ? row.completion_id : row.id;
    const f = this._inspForm;
    if (f && f.kind === kind && f.key === key) { this._inspForm = null; return; }
    const windows = ["1h", "2h", "4h", "bed"];
    this._inspForm = {
      kind,
      key,
      window: windows.includes(settings.window) ? settings.window : "2h",
      bonus: kind === "start" ? settings.bonus : row.bonus,
      tell: settings.tell_child !== false,
      note: "",
      can_redo: !!row.can_redo,
      mode: settings.fail_mode === "redo" && row.can_redo ? "redo" : "note",
    };
  }

  _patchInspForm(patch) {
    if (this._inspForm) this._inspForm = { ...this._inspForm, ...patch };
  }

  async _inspCall(service, data, key) {
    const lk = `insp_${key}`;
    if (this._loading[lk]) return;
    this._loading = { ...this._loading, [lk]: true };
    this.requestUpdate();
    try {
      await this.hass.callService("taskmate", service, data);
      if (this._inspForm && this._inspForm.key === key) this._inspForm = null;
      await this._loadSecretInspections();
    } catch (e) {
      this._notifyServiceError(service, e, `taskmate_dashboard_${service}_${key}`);
    } finally {
      this._loading = { ...this._loading, [lk]: false };
      this.requestUpdate();
    }
  }

  _inspStart(row) {
    const f = this._inspForm || {};
    return this._inspCall("start_inspection", {
      completion_id: row.completion_id,
      bonus: this._inspBonus(f.bonus),
      window: f.window,
      tell_child: !!f.tell,
    }, row.completion_id);
  }

  _inspPass(row) {
    const f = this._inspForm || {};
    return this._inspCall("pass_inspection", {
      inspection_id: row.id,
      bonus: this._inspBonus(f.bonus),
      note: String(f.note || "").trim().slice(0, 200),
    }, row.id);
  }

  _inspFail(row) {
    const f = this._inspForm || {};
    return this._inspCall("fail_inspection", {
      inspection_id: row.id,
      redo: f.mode === "redo" && !!f.can_redo,
      note: String(f.note || "").trim().slice(0, 200),
    }, row.id);
  }

  _inspCancel(row) {
    const ask = typeof window.confirm === "function" ? window.confirm.bind(window) : null;
    if (ask && !ask(this._t("dashboard.insp_cancel_confirm"))) return;
    return this._inspCall("cancel_inspection", { inspection_id: row.id }, row.id);
  }

  _renderInspections(design, insp, children, pointsName) {
    if (!insp) return "";
    const classic = design === "classic";
    const { open, recent, settings } = insp;
    if (!open.length && !recent.length) {
      return classic
        ? html`<div class="empty-section"><ha-icon icon="mdi:magnify-scan"></ha-icon><span>${this._t('dashboard.insp_empty')}</span></div>`
        : this._dEmpty(this._t('dashboard.insp_empty'));
    }
    const childMap = {};
    (children || []).forEach(c => { childMap[c.id] = c; });
    const section = (title, rows) => (rows.length ? html`<div class="pi-hd">${title}</div>${rows}` : "");
    return html`
      ${section(this._t('dashboard.insp_open_heading'), open.map((r, i) => this._inspOpenRow(design, r, i, childMap, settings)))}
      ${section(this._t('dashboard.insp_recent_heading'), recent.map((r, i) => this._inspRecentRow(design, r, open.length + i, childMap, settings, pointsName)))}`;
  }

  // One row in either look: avatar, title, subtitle, actions, then its form.
  _inspShell(design, i, child, name, title, sub, acts, form, loading) {
    if (design === "classic") {
      return html`
        <div class="approval-item pi-item ${loading ? 'loading' : ''}">
          <div class="pi-line">
            <div class="approval-child-avatar">${this._avatarGlyph(child)}</div>
            <div class="approval-info">
              <div class="approval-chore">${title}</div>
              <div class="approval-meta">${sub}</div>
            </div>
            <div class="approval-actions">${acts}</div>
          </div>
          ${form}
        </div>`;
    }
    const tone = this._designTone(i);
    return html`
      <div class="pd-item pi-item ${loading ? 'loading' : ''}" style="--ac:${tone}">
        <div class="row pi-line">
          ${this._av(name, child, tone, 36)}
          <div style="flex:1;min-width:0">
            <div class="pd-item-title">${title}</div>
            <div class="muted pd-item-sub">${sub}</div>
          </div>
          <div class="pd-acts">${acts}</div>
        </div>
        ${form}
      </div>`;
  }

  // Button classes per look: the designed kit's .btn, or the card's own.
  _inspBtn(design, kind) {
    const classic = design === "classic";
    const map = classic
      ? { primary: "pi-btn", ghost: "pi-btn ghost", good: "pi-btn good sm", bad: "pi-btn bad sm", icon: "pi-icon" }
      : { primary: "btn sm", ghost: "btn ghost sm", good: "btn good sm", bad: "btn bad sm", icon: "btn ghost sm round" };
    return map[kind];
  }

  _inspOpenRow(design, r, i, childMap, settings) {
    const child = childMap[r.child_id];
    const name = r.child_name || (child && child.name) || "?";
    const busy = !!this._loading[`insp_${r.id}`];
    const f = this._inspForm && this._inspForm.key === r.id ? this._inspForm : null;
    const sub = [
      name,
      this._t('dashboard.insp_needs_meta', { bonus: __tmNum(this.hass, Number(r.bonus) || 0), time: this._inspLeft(r.until) }),
      r.tell_child ? this._t('dashboard.insp_told', { name }) : this._t('dashboard.insp_secret'),
      ...(r.source === "random" ? [this._t('dashboard.insp_random')] : []),
    ].join(" · ");
    const passLabel = this._t('dashboard.insp_pass');
    const failLabel = this._t('dashboard.insp_fail');
    const cancelLabel = this._t('dashboard.insp_cancel');
    const acts = html`
      <button type="button" class="${this._inspBtn(design, "good")}" ?disabled="${busy}" aria-expanded="${f && f.kind === "pass" ? "true" : "false"}"
        @click="${() => this._toggleInspForm("pass", r, settings)}">${passLabel}</button>
      <button type="button" class="${this._inspBtn(design, "bad")}" ?disabled="${busy}" aria-expanded="${f && f.kind === "fail" ? "true" : "false"}"
        @click="${() => this._toggleInspForm("fail", r, settings)}">${failLabel}</button>
      <button type="button" class="${this._inspBtn(design, "icon")}" ?disabled="${busy}" title="${cancelLabel}" aria-label="${cancelLabel}"
        @click="${() => this._inspCancel(r)}">${design === "classic" ? html`<ha-icon icon="mdi:close"></ha-icon>` : "✕"}</button>`;
    let form = "";
    if (f && f.kind === "pass") form = this._inspPassForm(design, r, f, name, busy);
    else if (f && f.kind === "fail") form = this._inspFailForm(design, r, f, name, busy);
    return this._inspShell(design, i, child, name, r.chore_name || this._t('common.unknown'), sub, acts, form, busy);
  }

  _inspRecentRow(design, r, i, childMap, settings, pointsName) {
    const child = childMap[r.child_id];
    const name = r.child_name || (child && child.name) || "?";
    const busy = !!this._loading[`insp_${r.completion_id}`];
    const f = this._inspForm && this._inspForm.kind === "start" && this._inspForm.key === r.completion_id ? this._inspForm : null;
    const sub = `${name} · ${this._t('dashboard.insp_ctx', { time: this._inspTime(r.approved_at), points: __tmNum(this.hass, Number(r.points) || 0), points_name: pointsName })}`;
    const label = this._t('dashboard.insp_flag_tooltip');
    const acts = html`
      <button type="button" class="${this._inspBtn(design, "icon")} pi-flag ${f ? "on" : ""}" ?disabled="${busy}" title="${label}" aria-label="${label}"
        aria-expanded="${f ? "true" : "false"}" @click="${() => this._toggleInspForm("start", r, settings)}"><ha-icon icon="mdi:magnify-scan"></ha-icon></button>`;
    const form = f ? this._inspStartForm(design, r, f, name, busy, settings) : "";
    return this._inspShell(design, i, child, name, r.chore_name || this._t('common.unknown'), sub, acts, form, busy);
  }

  _inspBonusField(label, f) {
    return html`
      <label class="pi-field"><span>${label}</span>
        <input type="number" min="0" max="10000" step="1" inputmode="numeric" .value="${String(f.bonus ?? "")}"
          @input="${(e) => this._patchInspForm({ bonus: e.target.value })}">
      </label>`;
  }

  _inspNoteField(label, f, placeholder = "") {
    return html`
      <label class="pi-field"><span>${label}</span>
        <textarea maxlength="200" rows="2" placeholder="${placeholder}" .value="${f.note || ""}"
          @input="${(e) => this._patchInspForm({ note: e.target.value })}"></textarea>
      </label>`;
  }

  _inspButtons(design, busy, goLabel, onGo) {
    return html`
      <div class="pi-btns">
        <button type="button" class="${this._inspBtn(design, "ghost")}" ?disabled="${busy}"
          @click="${() => { this._inspForm = null; }}">${this._t('common.cancel')}</button>
        <button type="button" class="${this._inspBtn(design, "primary")} pi-go" ?disabled="${busy}"
          @click="${onGo}">${goLabel}</button>
      </div>`;
  }

  _inspStartForm(design, r, f, name, busy, settings) {
    const bed = this._inspBedUntil(settings);
    const winLabel = (w) => (w === "bed"
      ? this._t('dashboard.insp_window_bed', { time: this._inspClock(bed.time) })
      : this._t(`dashboard.insp_window_${w}`));
    return html`
      <div class="pi-form">
        <div class="pi-field"><span>${this._t('dashboard.insp_window_label')}</span>
          <div class="pi-chips" role="radiogroup">
            ${["1h", "2h", "4h", "bed"].map(w => html`
              <button type="button" class="pi-chip ${f.window === w ? "on" : ""}" role="radio" aria-checked="${f.window === w ? "true" : "false"}"
                @click="${() => this._patchInspForm({ window: w })}">${winLabel(w)}</button>`)}
          </div>
          ${f.window === "bed" && bed.fallback ? html`<p class="pi-hint">${this._t('dashboard.insp_window_bed_soon', {
            bedtime: this._inspClock(settings.bedtime || "20:00"), minutes: bed.minutes, time: this._inspClock(bed.time) })}</p>` : ""}
        </div>
        ${this._inspBonusField(this._t('dashboard.insp_bonus_label'), f)}
        <label class="pi-check">
          <input type="checkbox" .checked="${!!f.tell}" @change="${(e) => this._patchInspForm({ tell: e.target.checked })}">
          <span>${this._t('dashboard.insp_tell_label', { name })}</span>
        </label>
        ${this._inspButtons(design, busy, this._t('dashboard.insp_start_btn'), () => this._inspStart(r))}
      </div>`;
  }

  _inspPassForm(design, r, f, name, busy) {
    return html`
      <div class="pi-form">
        ${this._inspBonusField(this._t('dashboard.insp_bonus'), f)}
        ${this._inspNoteField(this._t('dashboard.insp_note_pass_label', { name }), f)}
        ${this._inspButtons(design, busy, this._t('dashboard.insp_pass_btn', { bonus: __tmNum(this.hass, this._inspBonus(f.bonus)) }), () => this._inspPass(r))}
      </div>`;
  }

  _inspFailForm(design, r, f, name, busy) {
    const opt = (mode, labelKey, disabled) => html`
      <button type="button" class="pi-opt ${f.mode === mode ? "on" : ""}" role="radio" aria-checked="${f.mode === mode ? "true" : "false"}"
        ?disabled="${disabled}" @click="${() => this._patchInspForm({ mode })}">
        <span class="pi-radio"></span>
        <span>${this._t(labelKey)}${disabled ? html`<small>${this._t('dashboard.insp_fail_redo_unavailable')}</small>` : ""}</span>
      </button>`;
    return html`
      <div class="pi-form">
        <div class="pi-opts" role="radiogroup">
          ${opt("note", 'dashboard.insp_fail_note_label', false)}
          ${opt("redo", 'dashboard.insp_fail_redo_label', !f.can_redo)}
        </div>
        ${this._inspNoteField(this._t('dashboard.insp_fail_fix_label', { name }), f)}
        <p class="pi-hint">${this._t('dashboard.insp_fail_no_penalty')}</p>
        ${this._inspButtons(design, busy, this._t(f.mode === "redo" ? 'dashboard.insp_fail_send_back' : 'dashboard.insp_fail_save'), () => this._inspFail(r))}
      </div>`;
  }

  _notifyServiceError(service, error, notificationId) {
    console.error(`Failed to call ${service}:`, error);
    if (this.hass && this.hass.callService) {
      this.hass.callService("persistent_notification", "create", {
        title: this._t('approvals.error_title'),
        message: this._t('approvals.error_failed', {
          message: this._errText(error) || String(error),
        }),
        notification_id: notificationId,
      });
    }
  }

  async _handleApprove(completionId) {
    if (this._loading[completionId]) return;
    this._loading = { ...this._loading, [completionId]: true };
    this.requestUpdate();
    try {
      const rating = this._ratingMultipliers() ? this._ratings[completionId] || 0 : 0;
      await this.hass.callService("taskmate", "approve_chore", {
        completion_id: completionId,
        ...(rating ? { rating } : {}),
      });
      if (rating) this._clearRating(completionId);
    } catch (e) {
      this._notifyServiceError("approve_chore", e, `taskmate_dashboard_approve_${completionId}`);
    } finally {
      this._loading = { ...this._loading, [completionId]: false };
      this.requestUpdate();
    }
  }

  /* ── Quality rating (#1114) ───────────────────────────────────────────
     Same picker as the approvals card (#927). The pending-approvals sensor
     publishes `quality_rating` only while the feature is on, so its absence
     hides the stars. Picking a star is a selection, not an approval — the ✓
     still approves, and tapping the picked star again clears it (100%). */

  _ratingMultipliers() {
    const attrs = (window.__taskmate_attrs && window.__taskmate_attrs(this.hass, this.config.entity))
      || this.hass?.states?.[this.config.entity]?.attributes || {};
    const m = attrs.quality_rating && attrs.quality_rating.multipliers;
    return Array.isArray(m) && m.length === 3 ? m : null;
  }

  _pickRating(completionId, n) {
    this._ratings = { ...this._ratings, [completionId]: this._ratings[completionId] === n ? 0 : n };
  }

  _clearRating(completionId) {
    if (!(completionId in this._ratings)) return;
    const next = { ...this._ratings };
    delete next[completionId];
    this._ratings = next;
  }

  _renderStars(comp) {
    const mults = this._ratingMultipliers();
    if (!mults || !comp) return "";
    const id = comp.completion_id;
    const sel = this._ratings[id] || 0;
    const busy = !!this._loading[id];
    return html`<span class="pd-stars" role="group" aria-label="${this._t('approvals.rating_label')}">
      ${[1, 2, 3].map((n) => {
        const label = this._t('approvals.rating_star_title', { count: n, percent: Math.round(Number(mults[n - 1]) * 100) });
        // Filled vs outlined, not just gold vs grey, so the pick reads without colour.
        return html`<button type="button" class="pd-star ${n <= sel ? "on" : ""}" ?disabled="${busy}"
          aria-pressed="${n === sel ? "true" : "false"}" title="${label}" aria-label="${label}"
          @click="${(e) => { e.stopPropagation(); this._pickRating(id, n); }}">${n <= sel ? "★" : "☆"}</button>`;
      })}
    </span>`;
  }

  async _handleReject(completionId) {
    if (this._loading[completionId]) return;
    this._loading = { ...this._loading, [completionId]: true };
    this.requestUpdate();
    try {
      await this.hass.callService("taskmate", "reject_chore", { completion_id: completionId });
      this._clearRating(completionId);
    } catch (e) {
      this._notifyServiceError("reject_chore", e, `taskmate_dashboard_reject_${completionId}`);
    } finally {
      this._loading = { ...this._loading, [completionId]: false };
      this.requestUpdate();
    }
  }

  async _handleApproveReward(claimId) {
    if (this._loading[claimId]) return;
    this._loading = { ...this._loading, [claimId]: true };
    this.requestUpdate();
    try {
      await this.hass.callService("taskmate", "approve_reward", { claim_id: claimId });
    } catch (e) {
      this._notifyServiceError("approve_reward", e, `taskmate_dashboard_approve_reward_${claimId}`);
    } finally {
      this._loading = { ...this._loading, [claimId]: false };
      this.requestUpdate();
    }
  }

  async _handleRejectReward(claimId) {
    if (this._loading[claimId]) return;
    this._loading = { ...this._loading, [claimId]: true };
    this.requestUpdate();
    try {
      await this.hass.callService("taskmate", "reject_reward", { claim_id: claimId });
    } catch (e) {
      this._notifyServiceError("reject_reward", e, `taskmate_dashboard_reject_reward_${claimId}`);
    } finally {
      this._loading = { ...this._loading, [claimId]: false };
      this.requestUpdate();
    }
  }

  async _handleSkip(choreId) {
    const key = `skip_${choreId}`;
    this._loading = { ...this._loading, [key]: true };
    this.requestUpdate();
    try {
      await this.hass.callService("taskmate", "skip_chore", { chore_id: choreId });
    } catch (e) {
      this._notifyServiceError("skip_chore", e, `taskmate_dashboard_skip_${choreId}`);
    } finally {
      this._loading = { ...this._loading, [key]: false };
      this.requestUpdate();
    }
  }

  async _handlePoints(childId, delta) {
    const key = `${childId}_${delta}`;
    this._loading = { ...this._loading, [key]: true };
    this.requestUpdate();
    const service = delta > 0 ? "add_points" : "remove_points";
    try {
      await this.hass.callService("taskmate", service, {
        child_id: childId,
        points: Math.abs(delta),
      });
    } catch (e) {
      this._notifyServiceError(service, e, `taskmate_dashboard_points_${key}`);
    } finally {
      this._loading = { ...this._loading, [key]: false };
      this.requestUpdate();
    }
  }

  async _handleCompleteOnBehalf(choreId, childId) {
    const key = `behalf_${childId}_${choreId}`;
    if (this._loading[key]) return;
    this._loading = { ...this._loading, [key]: true };
    this.requestUpdate();
    try {
      await this.hass.callService("taskmate", "complete_chore", {
        chore_id: choreId,
        child_id: childId,
        as_parent: true,
      });
    } catch (e) {
      this._notifyServiceError("complete_chore", e, `taskmate_dashboard_behalf_${key}`);
    } finally {
      this._loading = { ...this._loading, [key]: false };
      this.requestUpdate();
    }
  }
}

customElements.define("taskmate-parent-dashboard-card", TaskMateParentDashboardCard);

// The card picker reads name and description each time it opens, so they
// are getters: the picker shows them in the user's language (English if
// the translations have not loaded).
const _tmPick = (key, en) => (window.__taskmate_picker_text ? window.__taskmate_picker_text(key, en) : en);
window.customCards = window.customCards || [];
window.customCards.push({
  type: "taskmate-parent-dashboard-card",
  get name() { return _tmPick("dashboard.card_name", "TaskMate Parent Dashboard"); },
  get description() { return _tmPick("dashboard.card_description", "Unified parent view with approvals, child progress, and quick point controls"); },
  preview: true,
  getEntitySuggestion: (hass, entityId) =>
    window.__taskmate_suggest(hass, entityId, "taskmate-parent-dashboard-card", "overview"),
});

// Version is injected by the HA resource URL (?v=x.x.x) and read from the DOM
const _tmVersion = new URLSearchParams(
  Array.from(document.querySelectorAll('script[src*="/taskmate-parent-dashboard-card.js"]'))
    .map(s => s.src.split("?")[1]).find(Boolean) || ""
).get("v") || "?";
console.info(
  "%c TASKMATE PARENT DASHBOARD CARD %c v" + _tmVersion + " ",
  "background:#c0392b;color:white;font-weight:bold;padding:2px 4px;border-radius:4px 0 0 4px;",
  "background:#2c3e50;color:white;font-weight:bold;padding:2px 4px;border-radius:0 4px 4px 0;"
);

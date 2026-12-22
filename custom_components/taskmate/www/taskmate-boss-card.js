/**
 * TaskMate Boss Card
 *
 * The co-op boss week: the whole family fights one boss. Every approved chore
 * takes its points off the boss's health; beat it before the last day and
 * everyone gets the prize. If time runs out it gets away: no prize, and
 * nothing is taken away.
 *
 * Reads the `boss` attribute the overview sensor publishes while a parent has
 * a boss set up (Admin panel → Challenges). The health bar is a plain width
 * with a one-off transition: no looping animation (old tablets, #1126).
 *
 * Single layout consuming the design tokens directly, like the raffle card;
 * layout classes carry a bs- prefix.
 */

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

const _safeColor = (c, d) => (typeof c === "string" && /^#[0-9a-fA-F]{3,8}$/.test(c) ? c : d);
const _ltrNums = (s) => (window.__taskmate_design && window.__taskmate_design.ltrNums ? window.__taskmate_design.ltrNums(s) : s);
const DEFAULT_ACCENT = "#6c3483";
const DEFAULT_EMOJI = "👾";
const CHILD_COLOURS = ["#ff6b9d", "#3498db", "#1abc9c", "#e67e22", "#9b59b6", "#2ecc71"];
const DAY_MS = 24 * 60 * 60 * 1000;

class TaskMateBossCard extends LitElement {
  static get properties() {
    return { hass: { type: Object }, config: { type: Object } };
  }

  constructor() {
    super();
    this._tick = null;
  }

  setConfig(config) {
    if (!config || !config.entity) throw new Error(this._t("common.please_define_entity"));
    this.config = config;
  }

  static getStubConfig() {
    return { entity: "sensor.taskmate_overview" };
  }

  static async getConfigElement() {
    // The editor ships as its own module so dashboards never parse it.
    await Promise.all([
      import(`./editors/taskmate-boss-card-editor.js${new URL(import.meta.url).search}`),
      window.__taskmate_loadTranslations?.(null, ["editor"]),
    ]);
    return document.createElement("taskmate-boss-card-editor");
  }

  getCardSize() {
    return 4;
  }

  connectedCallback() {
    super.connectedCallback();
    // "3 days left" only moves at midnight; once a minute is plenty.
    this._tick = setInterval(() => this.requestUpdate(), 60000);
  }

  disconnectedCallback() {
    super.disconnectedCallback();
    clearInterval(this._tick);
    this._tick = null;
  }

  shouldUpdate(changedProps) {
    if (changedProps.has("hass") && changedProps.size === 1) {
      return window.__taskmate_hasChanged
        ? window.__taskmate_hasChanged(changedProps.get("hass"), this.hass, this.config?.entity)
        : true;
    }
    return true;
  }

  _t(key, params) {
    const fn = window.__taskmate_localize;
    return fn ? fn(this.hass, key, params) : key;
  }

  _attrs() {
    return (window.__taskmate_attrs && window.__taskmate_attrs(this.hass, this.config.entity))
      || this.hass?.states?.[this.config.entity]?.attributes || {};
  }

  _children() {
    return this._attrs().children || [];
  }

  _now() {
    return Date.now();
  }

  _applyDesign() {
    const design = window.__taskmate_design
      ? window.__taskmate_design.apply(this, this.hass, this.config, this.config.entity, DEFAULT_ACCENT)
      : "classic";
    const configured = this.config.header_color;
    if (typeof configured === "string" && /^#[0-9a-fA-F]{3,8}$/.test(configured)) {
      this.style.setProperty("--bs-accent", _safeColor(configured, DEFAULT_ACCENT));
    } else {
      this.style.removeProperty("--bs-accent");
    }
    return design;
  }

  /**
   * Where the fight stands right now. The sensor's status is trusted for a
   * finished boss; for an open one the clock decides, so the card turns over
   * at midnight without waiting for the next sensor update.
   */
  _status(boss) {
    if (boss.status === "won" || boss.status === "escaped") return boss.status;
    const now = this._now();
    const start = Date.parse(boss.starts_at || "");
    const end = Date.parse(boss.ends_at || "");
    if (Number.isFinite(start) && now < start) return "upcoming";
    if ((Number(boss.remaining) || 0) <= 0) return "won";
    if (Number.isFinite(end) && now >= end) return "escaped";
    return "active";
  }

  /** The line under the boss's name: how long is left, or how it ended. */
  _timeLine(boss, status) {
    if (status === "won") return this._t("boss.status_won");
    if (status === "escaped") return this._t("boss.status_escaped");
    if (status === "upcoming") {
      const days = Math.ceil((Date.parse(boss.starts_at) - this._now()) / DAY_MS);
      return days <= 1 ? this._t("boss.starts_tomorrow") : _ltrNums(this._t("boss.starts_in_days", { count: __tmNum(this.hass, days) }));
    }
    const days = Math.ceil((Date.parse(boss.ends_at) - this._now()) / DAY_MS);
    if (!Number.isFinite(days)) return "";
    return days <= 1 ? this._t("boss.last_day") : _ltrNums(this._t("boss.days_left", { count: __tmNum(this.hass, days) }));
  }

  /** "Prize: 25 Stars each", "Prize: Film night", both, or "" with no prize. */
  _prize(boss) {
    const parts = [];
    const points = Number(boss.prize_points) || 0;
    if (points > 0) {
      const pointsName = this._attrs().points_name || this._t("common.points");
      parts.push(_ltrNums(this._t("boss.prize_points", { points: `${__tmNum(this.hass, points)} ${pointsName}` })));
    }
    if (boss.prize_text) parts.push(this._t(parts.length ? "boss.prize_also" : "boss.prize_treat", { prize: boss.prize_text }));
    return parts.join(" ");
  }

  _childName(id) {
    const c = this._children().find(ch => String(ch.id) === String(id));
    return c ? c.name : "?";
  }

  _avatar(childId, size = 34) {
    const children = this._children();
    const idx = Math.max(0, children.findIndex(c => String(c.id) === String(childId)));
    const name = this._childName(childId);
    const child = children.find(c => String(c.id) === String(childId));
    const colour = (child && typeof child.color === "string" && /^#[0-9a-fA-F]{3,8}$/.test(child.color))
      ? child.color
      : `var(--tmd-c${(idx % 6) + 1}, ${CHILD_COLOURS[idx % CHILD_COLOURS.length]})`;
    const face = child && window.__taskmate_child_visual ? window.__taskmate_child_visual(child) : null;
    const inner = face && face.kind === "image" ? html`<img src="${face.url}" alt="">` : (window.__taskmate_initials ? window.__taskmate_initials(name) : Array.from(String(name || "?"))[0].toUpperCase());
    return html`<span class="bs-av" style="--bs-ac:${colour};--bs-s:${size}px" aria-hidden="true">${inner}</span>`;
  }

  render() {
    if (!this.hass || !this.config) return html``;
    this._applyDesign();
    const defaultTitle = this.config.title || this._t("boss.default_title");
    const entity = this.hass.states[this.config.entity];
    if (!entity) {
      return html`<ha-card>${this._header(DEFAULT_EMOJI, defaultTitle, "", "")}<div class="bs-empty">${this._t("common.entity_not_found", { entity: this.config.entity })}</div></ha-card>`;
    }
    const boss = this._attrs().boss;
    if (!boss || !boss.id) {
      return html`<ha-card>${this._header(DEFAULT_EMOJI, defaultTitle, "", "")}<div class="bs-empty">${this._t("boss.empty")}</div></ha-card>`;
    }
    const status = this._status(boss);
    const health = Math.max(1, Number(boss.health) || 1);
    const left = status === "won" ? 0 : Math.max(0, Math.min(health, Number(boss.remaining) || 0));
    const pct = Math.round((left / health) * 100);
    const emoji = boss.emoji || DEFAULT_EMOJI;
    const hits = status === "upcoming" ? [] : (Array.isArray(boss.hits) ? boss.hits : []);
    const healthText = _ltrNums(this._t("boss.health_left", { remaining: __tmNum(this.hass, left), total: __tmNum(this.hass, health) }));
    return html`
      <ha-card class="bs-${status}">
        ${this._header(emoji, boss.name || defaultTitle, this._timeLine(boss, status), this._prize(boss))}
        <div class="bs-body">
          <div class="bs-art" aria-hidden="true">${status === "won" ? "🏆" : emoji}</div>
          ${status === "won" ? html`<div class="bs-result won" role="status">🎉 ${this._t("boss.won")}</div>` : ""}
          ${status === "escaped" ? html`<div class="bs-result" role="status">${_ltrNums(this._t("boss.escaped", { remaining: __tmNum(this.hass, left) }))}</div>` : ""}
          <div class="bs-hp" role="progressbar" aria-valuemin="0" aria-valuemax="${health}" aria-valuenow="${left}" aria-label="${healthText}">
            <div class="bs-hp-fill" style="width:${pct}%"></div>
            <span class="bs-hp-text">${healthText}</span>
          </div>
          ${hits.length ? html`
            <div class="bs-sec">${this._t("boss.hits_title")}</div>
            ${hits.map(h => html`
              <div class="bs-row">
                ${this._avatar(h.child_id)}
                <div class="bs-main">
                  <div class="bs-l1">${this._childName(h.child_id)}</div>
                  ${h.chore ? html`<div class="bs-l2">${h.chore}</div>` : ""}
                </div>
                <span class="bs-pts">−${__tmNum(this.hass, Number(h.points) || 0)}</span>
              </div>`)}`
            : status === "active" || status === "upcoming" ? html`<div class="bs-none">${this._t(status === "upcoming" ? "boss.not_yet" : "boss.no_hits")}</div>` : ""}
        </div>
      </ha-card>`;
  }

  _header(emoji, title, sub, prize) {
    return html`
      <div class="bs-hd">
        <div class="bs-chip" aria-hidden="true">${emoji}</div>
        <div class="bs-hd-text">
          <div class="bs-hd-title">${title}</div>
          ${sub ? html`<div class="bs-hd-sub">${sub}</div>` : ""}
        </div>
        ${prize ? html`<span class="bs-hd-pill">${prize}</span>` : ""}
      </div>`;
  }

  static get styles() {
    const base = css`
      :host { display: block; --bs-accent: var(--tmd-accent, #6c3483); }
      ha-card {
        overflow: hidden;
        background: var(--tmd-surface, var(--ha-card-background, var(--card-background-color, #fff)));
        color: var(--tmd-text, var(--primary-text-color));
        border-radius: var(--tmd-radius, var(--ha-card-border-radius, 12px));
        font-family: var(--tmd-font-body, inherit);
        /* The narrow header below follows the card's own width, so a card in
           a one-third desktop column gets it too, not only a phone. */
        container-type: inline-size;
      }
      .bs-hd { display: flex; align-items: center; gap: 12px; padding: 14px 18px; background: var(--bs-accent); color: var(--tmd-hd-text, #fff); }
      :host([data-tm-design="playroom"]) .bs-hd { background: linear-gradient(135deg, var(--bs-accent), color-mix(in srgb, var(--bs-accent) 72%, #fff)); }
      .bs-chip { width: 42px; height: 42px; flex: none; border-radius: 12px; display: grid; place-items: center; font-size: 24px; line-height: 1;
        background: rgba(var(--tmd-hd-ink, 255,255,255), .2); }
      .bs-hd-text { flex: 1; min-width: 0; }
      .bs-hd-title { font-family: var(--tmd-font-display, inherit); font-size: 1.25rem; font-weight: 600; overflow-wrap: break-word; }
      .bs-hd-sub { font-size: .85rem; opacity: .9; }
      .bs-hd-pill { flex: 0 1 auto; max-width: 45%; background: rgba(var(--tmd-hd-ink, 255,255,255), .2); padding: 4px 12px; border-radius: 16px;
        font-size: .85rem; font-weight: 600; text-align: center; overflow-wrap: anywhere; }
      /* Narrow cards: the prize pill moves under the name, so the boss's name
         keeps the full width instead of breaking one word per line. The
         container query covers a narrow card on a wide screen; the media
         query is the same rule for browsers without container queries
         (iOS 15), which keeps their phone layout as it was. */
      @container (max-width: 420px) {
        .bs-hd { flex-wrap: wrap; row-gap: 8px; }
        .bs-hd-text { flex-basis: calc(100% - 54px); }
        .bs-hd-pill { max-width: none; margin-inline-start: 54px; }
      }
      @media (max-width: 420px) {
        .bs-hd { flex-wrap: wrap; row-gap: 8px; }
        .bs-hd-text { flex-basis: calc(100% - 54px); }
        .bs-hd-pill { max-width: none; margin-inline-start: 54px; }
      }
      .bs-body { padding: 14px 16px 16px; display: flex; flex-direction: column; gap: 10px; }
      .bs-art { text-align: center; font-size: 54px; line-height: 1.1; }
      .bs-escaped .bs-art { opacity: .45; }
      .bs-hp { position: relative; height: 26px; border-radius: 13px; overflow: hidden;
        background: var(--tmd-surface-2, var(--secondary-background-color, #eee));
        border: 1px solid var(--tmd-border, transparent); box-sizing: border-box; }
      .bs-hp-fill { height: 100%; background: var(--tmd-bad, #c0392b); transition: width .4s ease; }
      .bs-hp-text { position: absolute; inset: 0; display: grid; place-items: center; padding: 0 8px;
        font-size: .82rem; font-weight: 700; color: var(--tmd-text, var(--primary-text-color));
        text-shadow: 0 0 3px var(--tmd-surface, var(--card-background-color, #fff)), 0 0 3px var(--tmd-surface, var(--card-background-color, #fff)); }
      .bs-result { text-align: center; font-size: .95rem; color: var(--tmd-dim, var(--secondary-text-color)); }
      .bs-result.won { font-weight: 700; font-size: 1.05rem; color: var(--tmd-gold, #b7950b); }
      .bs-sec { font-size: .8rem; font-weight: 700; letter-spacing: .06em; text-transform: uppercase;
        color: var(--tmd-dim, var(--secondary-text-color)); margin-top: 4px; }
      .bs-row { display: flex; align-items: center; gap: 12px; min-height: 44px; }
      .bs-main { flex: 1; min-width: 0; }
      .bs-l1 { font-weight: 600; }
      .bs-l2 { font-size: .85rem; color: var(--tmd-dim, var(--secondary-text-color)); overflow-wrap: anywhere; }
      .bs-pts { flex: none; font-weight: 800; color: var(--tmd-bad, #c0392b); font-variant-numeric: tabular-nums; }
      .bs-none, .bs-empty { text-align: center; color: var(--tmd-dim, var(--secondary-text-color)); font-size: .9rem; }
      .bs-empty { padding: 26px 16px; }
      .bs-av { width: var(--bs-s); height: var(--bs-s); border-radius: 50%; display: inline-grid; place-items: center; overflow: hidden; flex: none;
        background: var(--bs-ac); color: #fff; font-weight: 800; font-size: calc(var(--bs-s) * .45); }
      .bs-av img { width: 100%; height: 100%; object-fit: cover; }
      @media (prefers-reduced-motion: reduce) { .bs-hp-fill { transition: none; } }
    `;
    const tokens = window.__taskmate_design && window.__taskmate_design.styles
      ? window.__taskmate_design.styles() : null;
    return tokens ? [tokens, base] : base;
  }
}

customElements.define("taskmate-boss-card", TaskMateBossCard);

// The card picker reads name and description each time it opens, so they
// are getters: the picker shows them in the user's language (English if
// the translations have not loaded).
const _tmPick = (key, en) => (window.__taskmate_picker_text ? window.__taskmate_picker_text(key, en) : en);
window.customCards = window.customCards || [];
window.customCards.push({
  type: "taskmate-boss-card",
  get name() { return _tmPick("boss.card_name", "TaskMate Boss Week"); },
  get description() { return _tmPick("boss.card_description", "The family fights one boss together: approved chores take its health"); },
  preview: true,
  getEntitySuggestion: (hass, entityId) =>
    window.__taskmate_suggest ? window.__taskmate_suggest(hass, entityId, "taskmate-boss-card", "overview") : undefined,
});

/**
 * TaskMate Give Jar Card
 *
 * A third place for points, beside spending and saving. The family picks
 * causes; a child moves points from their balance into one, and the family
 * can match each gift by a fixed percentage. With a child_id the card is that
 * child's: pick a cause, pick an amount, confirm. Without one it is the family
 * view (a wall tablet): the totals and who gave, no giving.
 *
 * Given points leave the balance for good, so the card always asks before it
 * sends: "You give 20 · parents add 10 · you keep 100".
 *
 * Reads the `give_jar` attribute the overview sensor publishes while the jar
 * is switched on, through the attribute resolver. Single layout consuming the
 * design tokens directly, like the raffle card; layout classes carry a gj-
 * prefix.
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
const DEFAULT_ACCENT = "#16a085";
const CHILD_COLOURS = ["#ff6b9d", "#3498db", "#1abc9c", "#e67e22", "#9b59b6", "#2ecc71"];
const QUICK_AMOUNTS = [5, 10, 20, 50];
const MAX_GIFT = 10000;

class TaskMateGiveJarCard extends LitElement {
  static get properties() {
    return {
      hass: { type: Object },
      config: { type: Object },
      _open: { type: String },
      _amount: { type: Number },
      _busy: { type: Boolean },
      _error: { type: String },
      _thanks: { type: Object },
    };
  }

  constructor() {
    super();
    this._open = "";
    this._amount = 0;
    this._busy = false;
    this._error = "";
    this._thanks = null;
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
      import(`./editors/taskmate-give-jar-card-editor.js${new URL(import.meta.url).search}`),
      window.__taskmate_loadTranslations?.(null, ["editor"]),
    ]);
    return document.createElement("taskmate-give-jar-card-editor");
  }

  getCardSize() {
    return 4;
  }

  shouldUpdate(changedProps) {
    if (changedProps.has("hass") && changedProps.size === 1) {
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

  _attrs() {
    return (window.__taskmate_attrs && window.__taskmate_attrs(this.hass, this.config.entity))
      || this.hass?.states?.[this.config.entity]?.attributes || {};
  }

  /** The jar, or null while the give jar is switched off. */
  _jar() {
    const jar = this._attrs().give_jar;
    return jar && typeof jar === "object" ? jar : null;
  }

  _causes() {
    const jar = this._jar();
    return jar && Array.isArray(jar.causes) ? jar.causes : [];
  }

  _children() {
    return this._attrs().children || [];
  }

  _child() {
    const id = this.config.child_id;
    return id ? this._children().find(c => String(c.id) === String(id)) : null;
  }

  _pointsName() {
    return this._attrs().points_name || this._t("common.points");
  }

  _pointsIcon() {
    return this._attrs().points_icon || "mdi:star";
  }

  /** What the child may give: the balance less points promised to a reward awaiting a parent. */
  _balance(child) {
    return Math.max(0, Math.floor(Number(child && (child.spendable_balance ?? child.points)) || 0));
  }

  /** What the family adds to a gift of `points`, rounded down, the same as the backend. */
  _matchFor(points) {
    const pct = Math.max(0, Number((this._jar() || {}).match) || 0);
    return Math.floor((Math.max(0, points) * pct) / 100);
  }

  _maxGive(child) {
    return Math.min(MAX_GIFT, this._balance(child));
  }

  _applyDesign() {
    const design = window.__taskmate_design
      ? window.__taskmate_design.apply(this, this.hass, this.config, this.config.entity)
      : "classic";
    const configured = this.config.header_color;
    if (typeof configured === "string" && /^#[0-9a-fA-F]{3,8}$/.test(configured)) {
      this.style.setProperty("--gj-accent", _safeColor(configured, DEFAULT_ACCENT));
    } else {
      this.style.removeProperty("--gj-accent");
    }
    return design;
  }

  // ── giving ──────────────────────────────────────────────────────────────

  _pick(cause, child) {
    const max = this._maxGive(child);
    this._error = "";
    this._thanks = null;
    if (this._open === cause.id) {
      this._open = "";
      return;
    }
    this._open = cause.id;
    this._amount = Math.min(10, max);
  }

  _setAmount(n, child) {
    const max = this._maxGive(child);
    this._amount = Math.max(Math.min(1, max), Math.min(max, Math.floor(Number(n) || 0)));
  }

  async _give(cause, child) {
    if (this._busy) return;
    const points = Math.min(Math.floor(Number(this._amount) || 0), this._maxGive(child));
    if (points < 1) return;
    this._busy = true;
    this._error = "";
    const matched = this._matchFor(points);
    try {
      await this.hass.callService("taskmate", "give_points", { child_id: child.id, cause_id: cause.id, points });
      this._thanks = { name: cause.name, points, matched };
      this._open = "";
    } catch (err) {
      this._error = this._errText(err) || String(err);
    } finally {
      this._busy = false;
    }
  }

  // ── render ──────────────────────────────────────────────────────────────

  render() {
    if (!this.hass || !this.config) return html``;
    this._applyDesign();
    const title = this.config.title || this._t("givejar.title");
    const jar = this._jar();
    if (!jar) {
      const admin = !!(this.hass.user && this.hass.user.is_admin);
      return html`<ha-card>${this._header(title, null, null)}<div class="gj-empty">
        <div class="gj-off-title">${this._t("givejar.off")}</div>
        ${admin ? html`<div>${this._t("givejar.off_admin")}</div>` : ""}
      </div></ha-card>`;
    }
    const child = this._child();
    if (this.config.child_id && !child) {
      return html`<ha-card>${this._header(title, jar, null)}<div class="gj-empty">${this._t("givejar.no_child")}</div></ha-card>`;
    }
    const causes = this._causes();
    const biggest = Math.max(1, ...causes.map(c => Number(c.total) || 0));
    return html`
      <ha-card>
        ${this._header(title, jar, child)}
        <div class="gj-content">
          ${this._thanks ? html`<div class="gj-thanks" role="status">💝 ${this._t(this._thanks.matched ? "givejar.thanks_matched" : "givejar.thanks", {
            points: __tmNum(this.hass, this._thanks.points), matched: __tmNum(this.hass, this._thanks.matched), name: this._thanks.name })}</div>` : ""}
          ${causes.length ? causes.map(c => this._row(c, child, jar, biggest)) : html`<div class="gj-empty">${this._t("givejar.empty")}</div>`}
          ${this._error ? html`<div class="gj-err" role="alert">${this._error}</div>` : ""}
        </div>
      </ha-card>`;
  }

  _header(title, jar, child) {
    const given = jar ? Number(jar.given) || 0 : 0;
    return html`
      <div class="gj-hd">
        <ha-icon class="gj-hd-icon" icon="mdi:hand-heart"></ha-icon>
        <div class="gj-hd-text">
          <div class="gj-hd-title">${title}</div>
          <div class="gj-hd-sub">${given
            ? this._t("givejar.family_given", { total: __tmNum(this.hass, given), points_name: this._pointsName() })
            : this._t("givejar.subtitle")}</div>
        </div>
        ${child ? this._pill(child) : ""}
      </div>`;
  }

  // The child's balance in the header. A long name is cut with "…" and the
  // number always stays in view; the full text is the tooltip.
  _pill(child) {
    return html`<span class="gj-hd-pill" title="${child.name}: ${__tmNum(this.hass, this._balance(child))}">
      <span class="gj-hd-name">${child.name}:</span>
      <span class="gj-hd-num">${__tmNum(this.hass, this._balance(child))}</span>
      <ha-icon icon="${this._pointsIcon()}"></ha-icon>
    </span>`;
  }

  _icon(icon) {
    const v = String(icon || "💝");
    return v.startsWith("mdi:") ? html`<ha-icon icon="${v}"></ha-icon>` : html`<span aria-hidden="true">${v}</span>`;
  }

  _avatar(childId, size = 22) {
    const children = this._children();
    const idx = Math.max(0, children.findIndex(c => String(c.id) === String(childId)));
    const child = children[idx];
    const name = child ? child.name : "?";
    const colour = `var(--tmd-c${(idx % 6) + 1}, ${CHILD_COLOURS[idx % CHILD_COLOURS.length]})`;
    const face = child && window.__taskmate_child_visual ? window.__taskmate_child_visual(child) : null;
    const inner = face && face.kind === "image" ? html`<img src="${face.url}" alt="">` : (window.__taskmate_initials ? window.__taskmate_initials(name) : Array.from(String(name || "?"))[0].toUpperCase());
    return html`<span class="gj-av" style="--gj-ac:${colour};--gj-s:${size}px" title="${name}">${inner}</span>`;
  }

  _row(cause, child, jar, biggest) {
    const total = Number(cause.total) || 0;
    const target = Number(cause.target) || 0;
    const match = Number(jar.match) || 0;
    const by = cause.by || {};
    const mine = child ? Number(by[child.id] || 0) : 0;
    // With a target the bar is progress towards it; without, causes compare with each other.
    const pct = Math.max(0, Math.min(100, Math.round((total / (target || biggest)) * 100)));
    const open = child && this._open === cause.id;
    const canGive = child && this._maxGive(child) >= 1;
    // The family view shows who gave; grown-ups' profiles stay out (#1061).
    const family = window.__taskmate_family_children
      ? window.__taskmate_family_children(this._children(), this.config) : this._children();
    const givers = child ? [] : family.filter(c => Number(by[c.id] || 0) > 0);
    return html`
      <div class="gj-row ${open ? "open" : ""}">
        <div class="gj-main">
          <div class="gj-ic">${this._icon(cause.icon)}</div>
          <div class="gj-body">
            <div class="gj-name">${cause.name}</div>
            <div class="gj-meta">
              ${target
                ? this._t("givejar.total_of", { total: __tmNum(this.hass, total), target: __tmNum(this.hass, target) })
                : this._t("givejar.total", { total: __tmNum(this.hass, total) })}${match ? html` · ${this._t("givejar.match", { pct: __tmNum(this.hass, match) })}` : ""}
            </div>
            <div class="gj-bar" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${pct}"><i style="width:${pct}%"></i></div>
            ${mine ? html`<div class="gj-mine">${this._t("givejar.you_gave", { points: __tmNum(this.hass, mine) })}</div>` : ""}
            ${givers.length ? html`<div class="gj-givers">${givers.map(c => html`<span class="gj-giver">${this._avatar(c.id)}<b>${__tmNum(this.hass, Number(by[c.id]))}</b></span>`)}</div>` : ""}
          </div>
          ${child ? html`<button class="gj-btn sm" ?disabled=${!canGive || this._busy} aria-expanded="${open ? "true" : "false"}"
            @click=${() => this._pick(cause, child)}>${canGive ? this._t("givejar.give") : this._t("givejar.nothing_to_give", { points_name: this._pointsName() })}</button>` : ""}
        </div>
        ${open ? this._confirm(cause, child) : ""}
      </div>`;
  }

  _confirm(cause, child) {
    const max = this._maxGive(child);
    const n = Math.max(Math.min(1, max), Math.min(Math.floor(Number(this._amount) || 0), max));
    const matched = this._matchFor(n);
    const keep = this._balance(child) - n;
    const num = (v) => __tmNum(this.hass, v);
    return html`
      <div class="gj-confirm">
        <div class="gj-q">${this._t("givejar.confirm_title", { points: num(n), name: cause.name })}</div>
        <div class="gj-sum">${this._t(matched ? "givejar.confirm_sum_matched" : "givejar.confirm_sum", { points: num(n), matched: num(matched), keep: num(keep) })}</div>
        <div class="gj-pick">
          <button class="gj-step" aria-label="${this._t("givejar.less")}" ?disabled=${n <= 1 || this._busy} @click=${() => this._setAmount(n - 1, child)}>−</button>
          <span class="gj-n">${num(n)}</span>
          <button class="gj-step" aria-label="${this._t("givejar.more")}" ?disabled=${n >= max || this._busy} @click=${() => this._setAmount(n + 1, child)}>+</button>
          ${QUICK_AMOUNTS.filter(q => q <= max).map(q => html`
            <button class="gj-chip ${q === n ? "on" : ""}" ?disabled=${this._busy} @click=${() => this._setAmount(q, child)}>${num(q)}</button>`)}
        </div>
        <div class="gj-note">${this._t("givejar.for_good")}</div>
        <div class="gj-acts">
          <button class="gj-btn ghost" ?disabled=${this._busy} @click=${() => { this._open = ""; }}>${this._t("common.cancel")}</button>
          <button class="gj-btn ok" ?disabled=${n < 1 || this._busy} @click=${() => this._give(cause, child)}>${this._t("givejar.give_n", { points: num(n) })}</button>
        </div>
      </div>`;
  }

  static get styles() {
    const base = css`
      :host { display: block; --gj-accent: var(--tmd-accent, #16a085); }
      ha-card {
        position: relative; overflow: hidden;
        background: var(--tmd-surface, var(--ha-card-background, var(--card-background-color, #fff)));
        color: var(--tmd-text, var(--primary-text-color));
        border-radius: var(--tmd-radius, var(--ha-card-border-radius, 12px));
        font-family: var(--tmd-font-body, inherit);
      }
      .gj-hd { display: flex; align-items: center; gap: 12px; padding: 14px 18px; background: var(--gj-accent); color: var(--tmd-hd-text, #fff); }
      :host([data-tm-design="playroom"]) .gj-hd { background: linear-gradient(135deg, var(--gj-accent), color-mix(in srgb, var(--gj-accent) 72%, #fff)); }
      .gj-hd-icon { --mdc-icon-size: 30px; flex: none; }
      .gj-hd-text { flex: 1; min-width: 0; }
      .gj-hd-title { font-family: var(--tmd-font-display, inherit); font-size: 1.3rem; font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
      .gj-hd-sub { font-size: .8rem; opacity: .85; }
      .gj-hd-pill { flex: none; display: inline-flex; align-items: center; gap: 4px; max-width: 46%; background: rgba(var(--tmd-hd-ink, 255,255,255), .2); padding: 4px 12px; border-radius: 16px; font-size: .9rem; white-space: nowrap; overflow: hidden; }
      .gj-hd-name { min-width: 0; overflow: hidden; text-overflow: ellipsis; }
      .gj-hd-num { flex: none; font-variant-numeric: tabular-nums; }
      .gj-hd-pill ha-icon { --mdc-icon-size: 16px; flex: none; }
      .gj-content { padding: 16px; display: flex; flex-direction: column; gap: 12px; }
      .gj-empty { text-align: center; padding: 26px 12px; color: var(--tmd-dim, var(--secondary-text-color)); }
      .gj-off-title { font-weight: 600; color: var(--tmd-text, var(--primary-text-color)); margin-bottom: 4px; }
      .gj-row { border: 1px solid var(--tmd-border, var(--divider-color, #e0e0e0)); border-radius: var(--tmd-radius-sm, 14px);
        background: var(--tmd-surface, var(--ha-card-background, var(--card-background-color, #fff))); }
      .gj-row.open { border-color: var(--gj-accent); }
      .gj-main { display: flex; align-items: center; gap: 14px; padding: 14px; }
      .gj-ic { width: 46px; height: 46px; flex: none; border-radius: 14px; display: grid; place-items: center; font-size: 1.6rem;
        background: color-mix(in srgb, var(--gj-accent) 16%, transparent); color: var(--gj-accent); }
      .gj-ic ha-icon { --mdc-icon-size: 28px; }
      .gj-body { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 5px; }
      .gj-name { font-weight: 700; font-size: 1.05rem; overflow-wrap: anywhere; }
      .gj-meta, .gj-mine, .gj-note { font-size: .85rem; color: var(--tmd-dim, var(--secondary-text-color)); }
      .gj-mine { font-weight: 600; color: var(--tmd-text, var(--primary-text-color)); }
      .gj-bar { height: 8px; border-radius: 999px; overflow: hidden; background: var(--tmd-surface-2, rgba(127,127,127,.16)); }
      .gj-bar i { display: block; height: 100%; border-radius: 999px; background: var(--gj-accent); }
      .gj-givers { display: flex; gap: 8px; flex-wrap: wrap; }
      .gj-giver { display: inline-flex; align-items: center; gap: 4px; font-size: .85rem; }
      .gj-av { width: var(--gj-s); height: var(--gj-s); border-radius: 50%; display: inline-grid; place-items: center; overflow: hidden; flex: none;
        background: var(--gj-ac); color: #fff; font-weight: 800; font-size: calc(var(--gj-s) * .45); }
      .gj-av img { width: 100%; height: 100%; object-fit: cover; }
      .gj-btn { flex: none; border: 0; border-radius: var(--tmd-radius-sm, 999px); padding: 10px 16px; min-height: 40px; font: inherit; font-weight: 700; cursor: pointer;
        background: var(--gj-accent); color: #fff; }
      .gj-btn.sm { padding: 8px 14px; }
      .gj-btn.ghost { background: var(--tmd-surface-2, rgba(127,127,127,.14)); color: var(--tmd-text, var(--primary-text-color)); }
      .gj-btn:disabled { opacity: .45; cursor: default; }
      .gj-confirm { display: flex; flex-direction: column; gap: 8px; padding: 12px 14px 14px; border-top: 1px solid var(--tmd-border, var(--divider-color, #e0e0e0)); }
      .gj-q { font-weight: 700; font-size: 1.05rem; overflow-wrap: anywhere; }
      .gj-sum { font-size: .9rem; }
      .gj-pick { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
      .gj-step { width: 40px; height: 40px; border-radius: 50%; border: 0; font-size: 1.2rem; font-weight: 800; cursor: pointer;
        background: var(--tmd-surface-2, rgba(127,127,127,.14)); color: var(--tmd-text, var(--primary-text-color)); }
      .gj-step:disabled { opacity: .35; cursor: default; }
      .gj-n { min-width: 3ch; text-align: center; font-weight: 800; font-size: 1.15rem; }
      .gj-chip { border: 1px solid var(--tmd-border, var(--divider-color, #e0e0e0)); border-radius: 999px; padding: 6px 12px; min-height: 36px; font: inherit; font-weight: 600; cursor: pointer;
        background: transparent; color: var(--tmd-text, var(--primary-text-color)); }
      .gj-chip.on { border-color: var(--gj-accent); background: color-mix(in srgb, var(--gj-accent) 16%, transparent); }
      .gj-acts { display: flex; gap: 8px; justify-content: flex-end; flex-wrap: wrap; }
      .gj-thanks { padding: 10px 14px; border-radius: var(--tmd-radius-sm, 14px); font-weight: 600;
        background: color-mix(in srgb, var(--gj-accent) 14%, transparent); }
      .gj-err { color: var(--tmd-bad, var(--error-color, #c62828)); font-size: .85rem; }
      /* Phones: the text takes the rest of the first line (beside the icon)
         and the Give button wraps underneath, lined up with the text. With
         flex-basis 0 the row never wrapped and the name was squeezed into a
         narrow column beside the button. */
      @media (max-width: 380px) {
        .gj-main { flex-wrap: wrap; row-gap: 10px; }
        .gj-main > .gj-body { flex-basis: calc(100% - 60px); }
        .gj-main > .gj-btn { margin-inline-start: 60px; }
      }
    `;
    const tokens = window.__taskmate_design && window.__taskmate_design.styles
      ? window.__taskmate_design.styles() : null;
    return tokens ? [tokens, base] : base;
  }
}

customElements.define("taskmate-give-jar-card", TaskMateGiveJarCard);

// The card picker reads name and description each time it opens, so they
// are getters: the picker shows them in the user's language (English if
// the translations have not loaded).
const _tmPick = (key, en) => (window.__taskmate_picker_text ? window.__taskmate_picker_text(key, en) : en);
window.customCards = window.customCards || [];
window.customCards.push({
  type: "taskmate-give-jar-card",
  get name() { return _tmPick("givejar.card_name", "TaskMate Give Jar"); },
  get description() { return _tmPick("givejar.card_description", "Children give points to the family's causes, and parents can match them"); },
  preview: true,
  getEntitySuggestion: (hass, entityId) =>
    window.__taskmate_suggest ? window.__taskmate_suggest(hass, entityId, "taskmate-give-jar-card", "overview") : undefined,
});

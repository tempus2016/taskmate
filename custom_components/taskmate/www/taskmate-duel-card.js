/**
 * TaskMate Duel Card
 *
 * Sibling duels: one child challenges another to finish more chores by the
 * end of today or of this week. Each puts the same stake in and the winner
 * takes both. With a child_id the card is that child's: send a challenge,
 * answer one, watch the score. Without one it is the family view (a wall
 * tablet): every duel, no buttons.
 *
 * Reads the `duels` attribute the rewards sensor publishes (only while duels
 * are on or one is open or just over), through the attribute resolver.
 * Single layout consuming the design tokens directly, like the raffle card;
 * layout classes carry a du- prefix. Nothing here animates in a loop.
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
const DEFAULT_ACCENT = "#c0392b";
const REWARDS_ENTITY = "sensor.taskmate_rewards";
const CHILD_COLOURS = ["#ff6b9d", "#3498db", "#1abc9c", "#e67e22", "#9b59b6", "#2ecc71"];
const OPEN = ["pending", "approval", "active"];

class TaskMateDuelCard extends LitElement {
  static get properties() {
    return {
      hass: { type: Object },
      config: { type: Object },
      _form: { type: Object },
      _busy: { type: Boolean },
      _error: { type: String },
    };
  }

  constructor() {
    super();
    this._form = {};
    this._busy = false;
    this._error = "";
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
      import(`./editors/taskmate-duel-card-editor.js${new URL(import.meta.url).search}`),
      window.__taskmate_loadTranslations?.(null, ["editor"]),
    ]);
    return document.createElement("taskmate-duel-card-editor");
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

  /** The `duels` attribute: null while duels are off and there is none to show. */
  _duels() {
    const d = this._attrs().duels || this.hass?.states?.[REWARDS_ENTITY]?.attributes?.duels;
    return d && typeof d === "object" ? d : null;
  }

  _children() {
    return this._attrs().children || [];
  }

  /** The children who can duel: the family's kids, never grown-ups or guests. */
  _duellers() {
    const all = this._children();
    const family = window.__taskmate_family_children ? window.__taskmate_family_children(all, {}) : all;
    return family.filter(c => !c.is_adult && !c.is_guest);
  }

  _child() {
    const id = this.config.child_id;
    return id ? this._children().find(c => String(c.id) === String(id)) : null;
  }

  _childName(id) {
    const c = this._children().find(ch => String(ch.id) === String(id));
    return c ? c.name : "?";
  }

  _pointsIcon() {
    return this._attrs().points_icon || "mdi:star";
  }

  _applyDesign() {
    const design = window.__taskmate_design
      ? window.__taskmate_design.apply(this, this.hass, this.config, this.config.entity)
      : "classic";
    const configured = this.config.header_color;
    if (typeof configured === "string" && /^#[0-9a-fA-F]{3,8}$/.test(configured)) {
      this.style.setProperty("--du-accent", _safeColor(configured, DEFAULT_ACCENT));
    } else {
      this.style.removeProperty("--du-accent");
    }
    return design;
  }

  _avatar(childId, size = 40) {
    const children = this._children();
    const idx = Math.max(0, children.findIndex(c => String(c.id) === String(childId)));
    const name = this._childName(childId);
    const colour = `var(--tmd-c${(idx % 6) + 1}, ${CHILD_COLOURS[idx % CHILD_COLOURS.length]})`;
    const child = children.find(c => String(c.id) === String(childId));
    const face = child && window.__taskmate_child_visual ? window.__taskmate_child_visual(child) : null;
    const inner = face && face.kind === "image" ? html`<img src="${face.url}" alt="">` : (window.__taskmate_initials ? window.__taskmate_initials(name) : Array.from(String(name || "?"))[0].toUpperCase());
    return html`<span class="du-av" style="--du-ac:${colour};--du-s:${size}px" title="${name}">${inner}</span>`;
  }

  // ── what a duel says ────────────────────────────────────────────────────

  _terms(duel) {
    const length = this._t(duel.length === "week" ? "duel.length_week" : "duel.length_today");
    const stake = duel.stake
      ? this._t("duel.stake_each", { stake: __tmNum(this.hass, duel.stake) })
      : this._t("duel.no_stake");
    return `${length} · ${stake}`;
  }

  _ends(duel) {
    return this._t(duel.length === "week" ? "duel.ends_week" : "duel.ends_today");
  }

  /** Who is in front in a running duel: a child id, or "" while level. */
  _leader(duel) {
    const s = duel.scores || {};
    const a = Number(s[duel.challenger_id]) || 0;
    const b = Number(s[duel.opponent_id]) || 0;
    if (a === b) return "";
    return a > b ? duel.challenger_id : duel.opponent_id;
  }

  _statusText(duel, child) {
    const mine = child ? String(child.id) : "";
    const stakesBack = duel.stake ? ` ${this._t("duel.stakes_back")}` : "";
    switch (duel.status) {
      case "pending":
        if (mine && mine === String(duel.opponent_id)) return this._t("duel.challenged_you", { name: this._childName(duel.challenger_id) });
        if (mine) return this._t("duel.waiting_answer", { name: this._childName(duel.opponent_id) });
        return this._t("duel.challenged", { a: this._childName(duel.challenger_id), b: this._childName(duel.opponent_id) });
      case "approval":
        return this._t("duel.waiting_parent");
      case "active":
        if (duel.waiting) {
          return this._t(duel.waiting === 1 ? "duel.waiting_checks_one" : "duel.waiting_checks", { count: duel.waiting });
        }
        return this._ends(duel);
      case "settled":
        if (!duel.winner_id) return `${this._t("duel.draw")}${stakesBack}`;
        return duel.stake
          ? this._t("duel.won_pot", { name: this._childName(duel.winner_id), pot: __tmNum(this.hass, duel.stake * 2) })
          : this._t("duel.won", { name: this._childName(duel.winner_id) });
      default: {
        const reason = ["declined", "withdrawn", "parent", "expired", "away"].includes(duel.reason) ? duel.reason : "removed";
        const text = reason === "declined"
          ? this._t("duel.off_declined", { name: this._childName(duel.opponent_id) })
          : this._t(`duel.off_${reason}`);
        return `${text}${stakesBack}`;
      }
    }
  }

  // ── actions ─────────────────────────────────────────────────────────────

  async _call(service, data) {
    if (this._busy) return false;
    this._busy = true;
    this._error = "";
    try {
      await this.hass.callService("taskmate", service, data);
      return true;
    } catch (err) {
      this._error = this._errText(err) || String(err);
      return false;
    } finally {
      this._busy = false;
    }
  }

  _answer(duel, child, yes) {
    return this._call(yes ? "accept_duel" : "decline_duel", { duel_id: duel.id, child_id: child.id });
  }

  /** The children `child` could challenge now: not themselves, not anyone already in a duel. */
  _opponents(child, list) {
    const taken = new Set();
    for (const d of list) {
      if (OPEN.includes(d.status)) { taken.add(String(d.challenger_id)); taken.add(String(d.opponent_id)); }
    }
    return this._duellers().filter(c => String(c.id) !== String(child.id) && !taken.has(String(c.id)));
  }

  _maxStake(child, duels) {
    const balance = Number(child.spendable_balance ?? child.points) || 0;
    return Math.max(0, Math.min(Number(duels.max_stake) || 0, balance));
  }

  _stakeStep(max) {
    return max > 10 ? 5 : 1;
  }

  _setForm(patch) {
    this._form = { ...this._form, ...patch };
  }

  async _send(child, opponentId, length, stake) {
    const ok = await this._call("start_duel", { child_id: child.id, opponent_id: opponentId, length, stake });
    if (ok) this._form = {};
  }

  // ── render ──────────────────────────────────────────────────────────────

  render() {
    if (!this.hass || !this.config) return html``;
    this._applyDesign();
    const title = this.config.title || this._t("duel.title");
    const duels = this._duels();
    const all = duels && Array.isArray(duels.list) ? duels.list : [];
    if (!duels || (duels.off && !all.length)) {
      const admin = !!(this.hass.user && this.hass.user.is_admin);
      return html`<ha-card class="du-off">${this._header(title, null)}<div class="du-empty">
        <div class="du-off-title">${this._t("duel.off_title")}</div>
        ${admin ? html`<div>${this._t("duel.off_admin")}</div>` : ""}
      </div></ha-card>`;
    }
    const child = this._child();
    if (this.config.child_id && !child) {
      return html`<ha-card>${this._header(title, null)}<div class="du-empty">${this._t("duel.no_child")}</div></ha-card>`;
    }
    const mineOnly = (d) => !child || [String(d.challenger_id), String(d.opponent_id)].includes(String(child.id));
    const list = all.filter(mineOnly);
    const open = list.filter(d => OPEN.includes(d.status));
    const done = list.filter(d => !OPEN.includes(d.status));
    const featured = open.find(d => d.status === "active") || null;
    const canChallenge = child && !duels.off && !open.length && !child.is_adult && !child.is_guest;
    return html`
      <ha-card>
        ${this._header(title, featured)}
        <div class="du-content">
          ${open.map(d => this._duel(d, child))}
          ${canChallenge ? this._challengeForm(child, duels, all) : ""}
          ${!open.length && !canChallenge && !done.length ? html`<div class="du-empty">${this._t("duel.empty")}</div>` : ""}
          ${done.length ? html`<div class="du-sec">${this._t("duel.recent")}</div>${done.map(d => this._duel(d, child))}` : ""}
          ${this._error ? html`<div class="du-err" role="alert">${this._error}</div>` : ""}
        </div>
      </ha-card>`;
  }

  _header(title, featured) {
    return html`
      <div class="du-hd">
        <ha-icon class="du-hd-icon" icon="mdi:sword-cross"></ha-icon>
        <div class="du-hd-text">
          <div class="du-hd-title">${title}</div>
          <div class="du-hd-sub">${featured && !featured.waiting ? this._ends(featured) : this._t("duel.subtitle")}</div>
        </div>
        ${featured && featured.stake ? html`<span class="du-hd-pill"><ha-icon icon="${this._pointsIcon()}"></ha-icon>${this._t("duel.pot", { pot: __tmNum(this.hass, featured.stake * 2) })}</span>` : ""}
      </div>`;
  }

  _side(duel, childId) {
    const scored = duel.status === "active" || duel.status === "settled";
    const score = Number((duel.scores || {})[childId]) || 0;
    const leader = duel.status === "active" ? this._leader(duel) : "";
    const won = duel.status === "settled" && String(duel.winner_id) === String(childId);
    const ahead = leader && String(leader) === String(childId);
    const tag = duel.status === "active" && scored
      ? (ahead ? this._t("duel.in_front") : (!leader ? this._t("duel.level") : ""))
      : "";
    return html`
      <div class="du-side ${ahead ? "ahead" : ""} ${won ? "won" : ""}">
        ${this._avatar(childId)}
        ${scored ? html`<b class="du-score">${__tmNum(this.hass, score)}</b>` : ""}
        <span class="du-name">${this._childName(childId)}${tag ? html` · <span class="du-tag">${tag}</span>` : ""}</span>
      </div>`;
  }

  _duel(duel, child) {
    const mine = child ? String(child.id) : "";
    const isOpen = OPEN.includes(duel.status);
    const asked = duel.status === "pending" && mine === String(duel.opponent_id);
    const sent = duel.status === "pending" && mine === String(duel.challenger_id);
    const waitingParent = duel.status === "approval" && !!mine;
    return html`
      <div class="du-duel ${isOpen ? "" : "closed"} du-${duel.status}">
        <div class="du-vs">
          ${this._side(duel, duel.challenger_id)}
          <ha-icon class="du-vs-icon" icon="mdi:sword-cross"></ha-icon>
          ${this._side(duel, duel.opponent_id)}
        </div>
        <div class="du-status">${this._statusText(duel, child)}</div>
        <div class="du-terms">${this._terms(duel)}</div>
        ${asked ? html`
          <div class="du-btns">
            <button class="du-btn" ?disabled=${this._busy} @click=${() => this._answer(duel, child, true)}>${this._t("duel.accept")}</button>
            <button class="du-btn ghost" ?disabled=${this._busy} @click=${() => this._answer(duel, child, false)}>${this._t("duel.decline")}</button>
          </div>` : ""}
        ${sent ? html`
          <div class="du-btns">
            <button class="du-btn ghost" ?disabled=${this._busy} @click=${() => this._answer(duel, child, false)}>${this._t("duel.take_back")}</button>
          </div>` : ""}
        ${waitingParent ? html`
          <div class="du-btns">
            <button class="du-btn ghost" ?disabled=${this._busy} @click=${() => this._answer(duel, child, false)}>${this._t("duel.back_out")}</button>
          </div>` : ""}
      </div>`;
  }

  _challengeForm(child, duels, all) {
    const opponents = this._opponents(child, all);
    if (!opponents.length) {
      return html`<div class="du-form"><div class="du-form-title">${this._t("duel.challenge_title")}</div>
        <div class="du-none">${this._t("duel.no_one")}</div></div>`;
    }
    const picked = opponents.find(c => String(c.id) === String(this._form.opponent)) || (opponents.length === 1 ? opponents[0] : null);
    const length = this._form.length === "week" ? "week" : "today";
    const max = this._maxStake(child, duels);
    const step = this._stakeStep(max);
    const stake = Math.max(0, Math.min(max, Number(this._form.stake) || 0));
    const capped = Number(duels.max_stake) > 0 && max < Number(duels.max_stake) && stake >= max;
    return html`
      <div class="du-form">
        <div class="du-form-title">${this._t("duel.challenge_title")}</div>
        <div class="du-field">
          <span class="du-label">${this._t("duel.opponent_label")}</span>
          <div class="du-chips">
            ${opponents.map(c => html`
              <button class="du-chip ${picked && String(picked.id) === String(c.id) ? "on" : ""}" aria-pressed="${picked && String(picked.id) === String(c.id) ? "true" : "false"}"
                @click=${() => this._setForm({ opponent: c.id })}>${this._avatar(c.id, 22)} ${c.name}</button>`)}
          </div>
        </div>
        <div class="du-field">
          <span class="du-label">${this._t("duel.length_label")}</span>
          <div class="du-chips">
            ${["today", "week"].map(l => html`
              <button class="du-chip ${length === l ? "on" : ""}" aria-pressed="${length === l ? "true" : "false"}"
                @click=${() => this._setForm({ length: l })}>${this._t(l === "week" ? "duel.length_week" : "duel.length_today")}</button>`)}
          </div>
        </div>
        ${Number(duels.max_stake) > 0 ? html`
          <div class="du-field">
            <span class="du-label">${this._t("duel.stake_label")}</span>
            <div class="du-stake">
              <button class="du-step" aria-label="${this._t("duel.less_stake")}" ?disabled=${stake <= 0 || this._busy} @click=${() => this._setForm({ stake: Math.max(0, stake - step) })}>−</button>
              <span class="du-n">${stake ? html`<ha-icon icon="${this._pointsIcon()}"></ha-icon>${__tmNum(this.hass, stake)}` : this._t("duel.no_stake")}</span>
              <button class="du-step" aria-label="${this._t("duel.more_stake")}" ?disabled=${stake >= max || this._busy} @click=${() => this._setForm({ stake: Math.min(max, stake + step) })}>+</button>
            </div>
            ${capped ? html`<span class="du-none">${this._t("duel.not_enough", { points_name: this._attrs().points_name || this._t("common.points") })}</span>` : ""}
          </div>` : ""}
        ${duels.parent_approval ? html`<div class="du-none">${this._t("duel.parent_note")}</div>` : ""}
        <div class="du-btns">
          <button class="du-btn" ?disabled=${!picked || this._busy} @click=${() => this._send(child, picked.id, length, stake)}>${this._t("duel.send")}</button>
        </div>
      </div>`;
  }

  static get styles() {
    const base = css`
      :host { display: block; --du-accent: var(--tmd-accent, #c0392b); }
      ha-card {
        position: relative; overflow: hidden;
        background: var(--tmd-surface, var(--ha-card-background, var(--card-background-color, #fff)));
        color: var(--tmd-text, var(--primary-text-color));
        border-radius: var(--tmd-radius, var(--ha-card-border-radius, 12px));
        font-family: var(--tmd-font-body, inherit);
      }
      .du-hd { display: flex; align-items: center; gap: 12px; padding: 14px 18px; background: var(--du-accent); color: var(--tmd-hd-text, #fff); }
      :host([data-tm-design="playroom"]) .du-hd { background: linear-gradient(135deg, var(--du-accent), color-mix(in srgb, var(--du-accent) 72%, #fff)); }
      .du-hd-icon { --mdc-icon-size: 30px; flex: none; }
      .du-hd-text { flex: 1; min-width: 0; }
      .du-hd-title { font-family: var(--tmd-font-display, inherit); font-size: 1.3rem; font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
      .du-hd-sub { font-size: .8rem; opacity: .85; }
      .du-hd-pill { flex: none; display: inline-flex; align-items: center; gap: 4px; background: rgba(var(--tmd-hd-ink, 255,255,255), .2); padding: 4px 12px; border-radius: 16px; font-size: .9rem; white-space: nowrap; }
      .du-hd-pill ha-icon { --mdc-icon-size: 16px; }
      .du-content { padding: 16px; display: flex; flex-direction: column; gap: 12px; }
      .du-empty { text-align: center; padding: 26px 12px; color: var(--tmd-dim, var(--secondary-text-color)); }
      .du-off-title { font-weight: 600; color: var(--tmd-text, var(--primary-text-color)); margin-bottom: 4px; }
      .du-sec { font-size: .8rem; font-weight: 700; letter-spacing: .06em; text-transform: uppercase; color: var(--tmd-dim, var(--secondary-text-color)); margin: 4px 2px -4px; }
      .du-duel, .du-form { display: flex; flex-direction: column; gap: 10px; padding: 14px; border: 1px solid var(--tmd-border, var(--divider-color, #e0e0e0)); border-radius: var(--tmd-radius-sm, 14px);
        background: var(--tmd-surface, var(--ha-card-background, var(--card-background-color, #fff))); }
      .du-duel.closed { opacity: .85; }
      .du-vs { display: flex; align-items: stretch; gap: 8px; }
      .du-vs-icon { flex: none; align-self: center; --mdc-icon-size: 22px; color: var(--tmd-dim, var(--secondary-text-color)); }
      .du-side { flex: 1; min-width: 0; display: flex; flex-direction: column; align-items: center; gap: 4px; padding: 10px 6px; text-align: center;
        border: 2px solid transparent; border-radius: var(--tmd-radius-sm, 12px); background: var(--tmd-surface-2, rgba(127,127,127,.1)); }
      .du-side.ahead { border-color: var(--tmd-good, var(--success-color, #2e7d32)); }
      .du-side.won { border-color: #f5b301; background: color-mix(in srgb, #f5b301 14%, transparent); }
      .du-score { font-size: 1.8rem; font-weight: 800; line-height: 1; }
      .du-name { font-size: .85rem; max-width: 100%; overflow-wrap: anywhere; }
      .du-tag { color: var(--tmd-dim, var(--secondary-text-color)); }
      .du-status { font-weight: 700; text-align: center; }
      .du-terms, .du-none { font-size: .85rem; color: var(--tmd-dim, var(--secondary-text-color)); text-align: center; }
      .du-form-title { font-weight: 700; font-size: 1.05rem; }
      .du-field { display: flex; flex-direction: column; gap: 6px; }
      .du-label { font-size: .8rem; font-weight: 600; color: var(--tmd-dim, var(--secondary-text-color)); }
      .du-chips { display: flex; gap: 6px; flex-wrap: wrap; }
      .du-chip { display: inline-flex; align-items: center; gap: 6px; min-height: 36px; padding: 4px 12px; border-radius: 999px; font: inherit; cursor: pointer;
        border: 2px solid var(--tmd-border, var(--divider-color, #e0e0e0)); background: transparent; color: var(--tmd-text, var(--primary-text-color)); }
      .du-chip.on { border-color: var(--du-accent); background: color-mix(in srgb, var(--du-accent) 14%, transparent); font-weight: 700; }
      .du-stake { display: flex; align-items: center; gap: 10px; }
      .du-step { width: 36px; height: 36px; border-radius: 50%; border: 0; font-size: 1.2rem; font-weight: 800; cursor: pointer;
        background: var(--tmd-surface-2, rgba(127,127,127,.14)); color: var(--tmd-text, var(--primary-text-color)); }
      .du-step:disabled { opacity: .35; cursor: default; }
      .du-n { display: inline-flex; align-items: center; gap: 4px; min-width: 4ch; justify-content: center; font-weight: 800; font-size: 1.05rem; }
      .du-n ha-icon { --mdc-icon-size: 18px; color: #f5b301; }
      .du-btns { display: flex; gap: 8px; flex-wrap: wrap; justify-content: center; }
      .du-btn { border: 0; border-radius: var(--tmd-radius-sm, 999px); min-height: 38px; padding: 8px 18px; font: inherit; font-weight: 700; cursor: pointer;
        background: var(--du-accent); color: #fff; }
      .du-btn.ghost { background: var(--tmd-surface-2, rgba(127,127,127,.14)); color: var(--tmd-text, var(--primary-text-color)); }
      .du-btn:disabled { opacity: .45; cursor: default; }
      .du-av { width: var(--du-s); height: var(--du-s); border-radius: 50%; display: inline-grid; place-items: center; overflow: hidden; flex: none;
        background: var(--du-ac); color: #fff; font-weight: 800; font-size: calc(var(--du-s) * .45); }
      .du-av img { width: 100%; height: 100%; object-fit: cover; }
      .du-err { color: var(--tmd-bad, var(--error-color, #c62828)); font-size: .85rem; text-align: center; }
    `;
    const tokens = window.__taskmate_design && window.__taskmate_design.styles
      ? window.__taskmate_design.styles() : null;
    return tokens ? [tokens, base] : base;
  }
}

customElements.define("taskmate-duel-card", TaskMateDuelCard);

// The card picker reads name and description each time it opens, so they
// are getters: the picker shows them in the user's language (English if
// the translations have not loaded).
const _tmPick = (key, en) => (window.__taskmate_picker_text ? window.__taskmate_picker_text(key, en) : en);
window.customCards = window.customCards || [];
window.customCards.push({
  type: "taskmate-duel-card",
  get name() { return _tmPick("duel.card_name", "TaskMate Duel"); },
  get description() { return _tmPick("duel.card_description", "Two children race to finish more chores; the winner takes both stakes"); },
  preview: true,
  getEntitySuggestion: (hass, entityId) =>
    window.__taskmate_suggest ? window.__taskmate_suggest(hass, entityId, "taskmate-duel-card", "overview") : undefined,
});

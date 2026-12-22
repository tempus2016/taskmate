/**
 * TaskMate Skills Card
 *
 * A child's skill tracks: the level they have reached in each skill, how far
 * they are towards the next one, and the chores still locked behind a level.
 *
 * Reads `skills` ([{id, name, icon}]) and `children[].skills`
 * ({skill_id: approved completions}) from the overview sensor, and each
 * chore's `skill_id` / `skill_level` from the chores sensor. With a
 * `child_id` it is that child's card; without one it shows every child.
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

// "24 of 30" keeps its order in a right-to-left sentence.
const _ltrNums = (s) => (window.__taskmate_design && window.__taskmate_design.ltrNums ? window.__taskmate_design.ltrNums(s) : s);

const _safeColor = (c, d) => (typeof c === "string" && /^#[0-9a-fA-F]{3,8}$/.test(c) ? c : d);

const HEADER = "#16a085";
const DEFAULT_ICON = "mdi:star-four-points";

// Approved completions that reach levels 1 to 5. The same steps the backend
// uses (SKILL_LEVEL_STEPS in models.py) to decide whether a chore is locked.
const SKILL_STEPS = [5, 15, 30, 60, 100];

/**
 * Where a count of approved completions stands:
 * { count, level, target, next, pct }. `target` is the count that reaches
 * `next` (null at the top level); `pct` is how far through the current
 * level's band the child is, 0 to 100.
 */
function skillStanding(count) {
  const n = Math.max(0, Math.floor(Number(count) || 0));
  const level = SKILL_STEPS.filter((step) => n >= step).length;
  if (level >= SKILL_STEPS.length) return { count: n, level, target: null, next: null, pct: 100 };
  const floor = level ? SKILL_STEPS[level - 1] : 0;
  const target = SKILL_STEPS[level];
  return { count: n, level, target, next: level + 1, pct: Math.round(((n - floor) / (target - floor)) * 100) };
}

class TaskMateSkillsCard extends LitElement {
  static get properties() {
    return {
      hass: { type: Object },
      config: { type: Object },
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

  _t(key, params) {
    const fn = window.__taskmate_localize;
    return fn ? fn(this.hass, key, params) : key;
  }

  static get styles() {
    const base = css`
      :host { display: block; }
      ha-card { overflow: hidden; }

      .card-header {
        display: flex; align-items: center; justify-content: space-between;
        padding: 14px 18px; background: var(--taskmate-header-bg, #16a085); color: var(--tmd-hd-text, white);
      }
      .header-content { display: flex; align-items: center; gap: 10px; min-width: 0; }
      .header-icon { --mdc-icon-size: 28px; opacity: 0.9; flex: none; }
      .header-title { font-size: 1.2rem; font-weight: 600; overflow-wrap: anywhere; }
      .header-count { flex: none; font-size: .85rem; font-weight: 700; background: rgba(var(--tmd-hd-ink, 255,255,255), .25); border-radius: 999px; padding: 3px 10px; }

      .card-content { padding: 14px; display: flex; flex-direction: column; gap: 14px; }

      .sk-child-name { font-weight: 600; font-size: 1rem; color: var(--primary-text-color); margin-bottom: 8px; }
      .sk-rows { display: flex; flex-direction: column; gap: 10px; }
      .sk-row { display: flex; align-items: center; gap: 12px; padding: 10px 12px; border-radius: 12px;
        background: var(--secondary-background-color, #f5f5f5); }
      .sk-row.locked { opacity: .75; }
      .sk-ico { width: 38px; height: 38px; border-radius: 10px; flex: none; display: flex; align-items: center; justify-content: center;
        background: var(--card-background-color, #fff); color: var(--taskmate-header-bg, #16a085); }
      .sk-ico ha-icon { --mdc-icon-size: 22px; }
      .sk-main { flex: 1; min-width: 0; }
      .sk-l1 { display: flex; align-items: center; flex-wrap: wrap; gap: 6px 8px; font-weight: 600; color: var(--primary-text-color); overflow-wrap: anywhere; }
      .sk-tag { font-size: .72rem; font-weight: 700; border-radius: 999px; padding: 2px 9px; white-space: nowrap;
        background: var(--taskmate-header-bg, #16a085); color: var(--tmd-hd-text, white); }
      .sk-tag.zero { background: var(--divider-color, #e0e0e0); color: var(--secondary-text-color); }
      .sk-bar { height: 8px; border-radius: 999px; background: var(--divider-color, #e0e0e0); overflow: hidden; margin-top: 6px; }
      .sk-bar > i { display: block; height: 100%; border-radius: 999px; background: var(--taskmate-header-bg, #16a085); }
      .sk-l2 { font-size: .8rem; color: var(--secondary-text-color); margin-top: 4px; overflow-wrap: anywhere; }

      .empty-state, .error-state { padding: 32px 16px; text-align: center; color: var(--secondary-text-color); }
      .empty-state ha-icon, .error-state ha-icon { --mdc-icon-size: 40px; display: block; margin: 0 auto 8px; opacity: .6; }

      /* Designed layouts (shared kit in taskmate-design.js) */
      .sk-d-child { margin-bottom: 14px; }
      .sk-d-child:last-child { margin-bottom: 0; }
      .sk-d-name { font-family: var(--tmd-font-display); font-weight: 800; font-size: 15px; margin-bottom: 8px; }
      .sk-d-rows { display: flex; flex-direction: column; gap: 8px; }
      .sk-d-row { display: flex; align-items: center; gap: 10px; padding: 10px 12px; border-radius: var(--tmd-radius-sm);
        background: var(--tmd-surface-2); border: 1px solid var(--tmd-border); }
      .sk-d-row.locked { opacity: .75; }
      .sk-d-ico { flex: none; width: 34px; height: 34px; border-radius: 10px; display: flex; align-items: center; justify-content: center;
        background: color-mix(in srgb, var(--tmd-accent) 16%, transparent); color: var(--tmd-accent); }
      .sk-d-ico ha-icon { --mdc-icon-size: 20px; }
      .sk-d-main { flex: 1; min-width: 0; }
      .sk-d-l1 { display: flex; align-items: center; flex-wrap: wrap; gap: 6px 8px; font-weight: 700; overflow-wrap: anywhere; }
      .sk-d-l1 .chip { padding: 2px 8px; font-size: 11px; }
      .sk-d-row .bar { margin-top: 6px; }
      .sk-d-l2 { font-size: 12px; color: var(--tmd-dim); margin-top: 4px; overflow-wrap: anywhere; }
      :host([data-tm-design="playroom"]) .sk-d-row { border-radius: 16px; border: 0; }
      :host([data-tm-design="graphite"]) .sk-d-row { background: transparent; }
    `;
    const tokens = window.__taskmate_design && window.__taskmate_design.styles
      ? window.__taskmate_design.styles() : null;
    return tokens ? [tokens, base] : base;
  }

  setConfig(config) {
    if (!config.entity) throw new Error(this._t("skills.error.entity_required"));
    this.config = {
      title: null,
      child_id: null,
      header_color: HEADER,
      ...config,
    };
  }

  getCardSize() { return 4; }
  static async getConfigElement() {
    // The editor ships as its own module so dashboards never parse it.
    await Promise.all([
      import(`./editors/taskmate-skills-card-editor.js${new URL(import.meta.url).search}`),
      window.__taskmate_loadTranslations?.(null, ["editor"]),
    ]);
    return document.createElement("taskmate-skills-card-editor");
  }
  static getStubConfig() {
    return { entity: "sensor.taskmate_overview" };
  }

  /* ── data ─────────────────────────────────────────────────────────── */

  _attrs(entity) {
    return (window.__taskmate_attrs && window.__taskmate_attrs(this.hass, this.config.entity)) || entity.attributes || {};
  }

  _children(attrs) {
    // A card set to one child is never filtered (an adult can have their own).
    if (this.config.child_id) return (attrs.children || []).filter(c => c.id === this.config.child_id);
    return window.__taskmate_family_children
      ? window.__taskmate_family_children(attrs.children || [], this.config)
      : (attrs.children || []);
  }

  _skills(attrs) {
    return (Array.isArray(attrs.skills) ? attrs.skills : []).filter(s => s && s.id);
  }

  /** One row per skill for a child: the skill plus where the child stands in it. */
  _skillRows(child, skills) {
    const counts = (child && child.skills) || {};
    return skills.map(s => ({ ...s, ...skillStanding(counts[s.id]) }));
  }

  /**
   * The rows to draw. A card for one child lists every skill; the family
   * view lists only the skills each child has started, or 12 children with
   * 12 skills each made a card thousands of pixels tall.
   */
  _visibleRows(child, skills, family) {
    const rows = this._skillRows(child, skills);
    return family ? rows.filter(r => r.count > 0) : rows;
  }

  /**
   * The child's chores still locked behind a skill level:
   * [{ id, name, skill, level }], lowest level first.
   */
  _lockedChores(child, skills, chores) {
    const counts = (child && child.skills) || {};
    const byId = new Map(skills.map(s => [s.id, s]));
    return (Array.isArray(chores) ? chores : [])
      .filter((c) => {
        const needs = Number(c && c.skill_level) || 0;
        if (!c || !needs || !byId.has(c.skill_id) || c.enabled === false) return false;
        const assigned = Array.isArray(c.assigned_to) ? c.assigned_to : [];
        if (assigned.length && !assigned.includes(child.id)) return false;
        return skillStanding(counts[c.skill_id]).level < needs;
      })
      .map(c => ({ id: c.id, name: c.name, skill: byId.get(c.skill_id).name, level: Number(c.skill_level) }))
      .sort((a, b) => a.level - b.level || String(a.name).localeCompare(String(b.name)));
  }

  _title(children) {
    if (this.config.title) return this.config.title;
    return this.config.child_id && children.length === 1
      ? this._t("skills.title_for", { name: children[0].name })
      : this._t("skills.default_title");
  }

  _countText(n) {
    return this._t(n === 1 ? "skills.count_one" : "skills.count", { count: __tmNum(this.hass, n) });
  }

  _progressText(row) {
    if (row.next == null) return this._t("skills.max_level");
    const params = { count: __tmNum(this.hass, row.count), target: __tmNum(this.hass, row.target), level: __tmNum(this.hass, row.next) };
    return _ltrNums(this._t("skills.to_next", params));
  }

  _levelText(level) {
    return this._t("skills.level_tag", { level: __tmNum(this.hass, level) });
  }

  _lockText(lock) {
    return this._t("skills.unlocks_at", { skill: lock.skill, level: __tmNum(this.hass, lock.level) });
  }

  /* ── classic ──────────────────────────────────────────────────────── */

  render() {
    if (!this.hass || !this.config) return html``;

    const design = window.__taskmate_design
      ? window.__taskmate_design.apply(this, this.hass, this.config, this.config.entity, HEADER)
      : "classic";
    if (design !== "classic") return this._renderDesigned(design);

    const entity = this.hass.states[this.config.entity];
    if (!entity) {
      return html`<ha-card><div class="error-state"><ha-icon icon="mdi:alert-circle"></ha-icon><div>${this._t("common.entity_not_found", { entity: this.config.entity })}</div></div></ha-card>`;
    }
    if (entity.state === "unavailable" || entity.state === "unknown") {
      return html`<ha-card><div class="error-state"><ha-icon icon="mdi:alert-circle"></ha-icon><div>${this._t("common.unavailable")}</div></div></ha-card>`;
    }

    const attrs = this._attrs(entity);
    const children = this._children(attrs);
    const skills = this._skills(attrs);

    return html`
      <ha-card>
        <style>:host { --taskmate-header-bg: ${_safeColor(this.config.header_color, HEADER)}; }</style>
        <div class="card-header">
          <div class="header-content">
            <ha-icon class="header-icon" icon="mdi:hammer-wrench"></ha-icon>
            <span class="header-title">${this._title(children)}</span>
          </div>
          ${skills.length ? html`<span class="header-count">${this._countText(skills.length)}</span>` : ""}
        </div>
        <div class="card-content">
          ${skills.length === 0
            ? html`<div class="empty-state"><ha-icon icon="mdi:hammer-wrench"></ha-icon><div>${this._t("skills.none")}</div></div>`
            : children.length === 0
              ? html`<div class="empty-state"><ha-icon icon="mdi:account-group"></ha-icon><div>${this._t("common.no_children")}</div></div>`
              : children.map((child) => this._renderChild(child, skills, attrs.chores, children.length > 1))}
        </div>
      </ha-card>
    `;
  }

  _renderChild(child, skills, chores, named) {
    const rows = this._visibleRows(child, skills, named);
    const locked = this._lockedChores(child, skills, chores);
    return html`
      <div class="sk-child">
        ${named ? html`<div class="sk-child-name">${child.name}</div>` : ""}
        ${named && !rows.length ? html`<div class="sk-l2 sk-none-started">${this._t("skills.none_started")}</div>` : ""}
        <div class="sk-rows">
          ${rows.map((r) => html`
            <div class="sk-row">
              <div class="sk-ico"><ha-icon icon="${r.icon || DEFAULT_ICON}"></ha-icon></div>
              <div class="sk-main">
                <div class="sk-l1"><span>${r.name}</span><span class="sk-tag ${r.level ? "" : "zero"}">${this._levelText(r.level)}</span></div>
                <div class="sk-bar" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${r.pct}" aria-label="${r.name}"><i style="width:${r.pct}%"></i></div>
                <div class="sk-l2">${this._progressText(r)}</div>
              </div>
            </div>`)}
          ${locked.map((l) => html`
            <div class="sk-row locked">
              <div class="sk-ico"><ha-icon icon="mdi:lock"></ha-icon></div>
              <div class="sk-main">
                <div class="sk-l1"><span>${l.name}</span></div>
                <div class="sk-l2">${this._lockText(l)}</div>
              </div>
            </div>`)}
        </div>
      </div>`;
  }

  /* ── designed (playroom / console / cleanpro / accessible / graphite) ── */

  _designHeader(children, count) {
    return html`
      <div class="tmd-hd">
        <span class="ic">🛠️</span>
        <span class="tt">${this._title(children)}</span>
        ${count ? html`<span class="pill">${this._countText(count)}</span>` : ""}
      </div>`;
  }

  _renderDesigned() {
    const entity = this.hass.states[this.config.entity];
    const hd = _safeColor(this.config.header_color, HEADER);
    const shell = (children, count, body) => html`<ha-card class="tmd" style="--hd:${hd}">
        ${this._designHeader(children, count)}
        <div class="tmd-bd">${body}</div>
      </ha-card>`;
    if (!entity) {
      return shell([], 0, html`<div class="tmd-empty">${this._t("common.entity_not_found", { entity: this.config.entity })}</div>`);
    }
    if (entity.state === "unavailable" || entity.state === "unknown") {
      return shell([], 0, html`<div class="tmd-empty">${this._t("common.unavailable")}</div>`);
    }
    const attrs = this._attrs(entity);
    const children = this._children(attrs);
    const skills = this._skills(attrs);
    const body = skills.length === 0
      ? html`<div class="tmd-empty">${this._t("skills.none")}</div>`
      : children.length === 0
        ? html`<div class="tmd-empty">${this._t("common.no_children")}</div>`
        : children.map((child, i) => this._designChild(child, i, skills, attrs.chores, children.length > 1));
    return shell(children, skills.length, body);
  }

  _designChild(child, i, skills, chores, named) {
    const rows = this._visibleRows(child, skills, named);
    const locked = this._lockedChores(child, skills, chores);
    return html`
      <div class="sk-d-child" style="--ac:var(--tmd-c${(i % 6) + 1})">
        ${named ? html`<div class="sk-d-name">${child.name}</div>` : ""}
        ${named && !rows.length ? html`<div class="sk-d-l2 sk-none-started">${this._t("skills.none_started")}</div>` : ""}
        <div class="sk-d-rows">
          ${rows.map((r) => html`
            <div class="sk-d-row">
              <div class="sk-d-ico"><ha-icon icon="${r.icon || DEFAULT_ICON}"></ha-icon></div>
              <div class="sk-d-main">
                <div class="sk-d-l1"><span>${r.name}</span><span class="chip ${r.level ? "" : "soft"}">${this._levelText(r.level)}</span></div>
                <div class="bar" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${r.pct}" aria-label="${r.name}"><i style="width:${r.pct}%"></i></div>
                <div class="sk-d-l2">${this._progressText(r)}</div>
              </div>
            </div>`)}
          ${locked.map((l) => html`
            <div class="sk-d-row locked">
              <div class="sk-d-ico"><ha-icon icon="mdi:lock"></ha-icon></div>
              <div class="sk-d-main">
                <div class="sk-d-l1"><span>${l.name}</span></div>
                <div class="sk-d-l2">${this._lockText(l)}</div>
              </div>
            </div>`)}
        </div>
      </div>`;
  }
}

customElements.define("taskmate-skills-card", TaskMateSkillsCard);

// The card picker reads name and description each time it opens, so they
// are getters: the picker shows them in the user's language (English if
// the translations have not loaded).
const _tmPick = (key, en) => (window.__taskmate_picker_text ? window.__taskmate_picker_text(key, en) : en);
window.customCards = window.customCards || [];
window.customCards.push({
  type: "taskmate-skills-card",
  get name() { return _tmPick("skills.card_name", "TaskMate Skills"); },
  get description() { return _tmPick("skills.card_description", "A child's skills: the level in each, progress to the next and chores still locked"); },
  preview: true,
  getEntitySuggestion: (hass, entityId) =>
    window.__taskmate_suggest ? window.__taskmate_suggest(hass, entityId, "taskmate-skills-card", "overview") : undefined,
});

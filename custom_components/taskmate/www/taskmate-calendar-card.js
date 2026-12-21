/**
 * TaskMate Calendar Card
 * One-day view of the chores assigned to each child. Each child gets a
 * section with the chores scheduled for the selected day, colour-coded
 * by completion state. Prev/Next/Today buttons step through days.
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

const _safeColor = (c, d) => (typeof c === "string" && /^#[0-9a-fA-F]{3,8}$/.test(c) ? c : d);
// Keeps number runs like "3 / 1" reading left to right in RTL text (#995);
// identity until the design layer has loaded (it is also what stamps dir).
const _ltrNums = (s) => (window.__taskmate_design && window.__taskmate_design.ltrNums ? window.__taskmate_design.ltrNums(s) : s);

const DAY_NAMES = [
  "monday", "tuesday", "wednesday", "thursday",
  "friday", "saturday", "sunday",
];

const WINDOW_DAYS = {
  every_2_days: 2,
  weekly: 7,
  every_2_weeks: 14,
  monthly: 30,
  every_3_months: 90,
  every_6_months: 180,
};

// Custom "every N days" recurrences (#1038) are stored as every_<N>_days
// (every_2_days included); bounds match recurrence_interval_days() in const.py.
function recurrenceIntervalDays(recurrence) {
  const m = /^every_(\d{1,3})_days$/.exec(recurrence || "");
  if (!m) return null;
  const n = Number(m[1]);
  return n >= 2 && n <= 365 ? n : null;
}

function ymd(date, tz) {
  return date.toLocaleDateString("en-CA", { timeZone: tz });
}

function addDays(date, days) {
  const d = new Date(date);
  d.setDate(d.getDate() + days);
  return d;
}

function diffDays(a, b) {
  const ms = 24 * 60 * 60 * 1000;
  return Math.round((a.getTime() - b.getTime()) / ms);
}

class TaskMateCalendarCard extends LitElement {
  static get properties() {
    return {
      hass: { type: Object },
      config: { type: Object },
      _dayOffset: { type: Number, state: true },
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
    this._dayOffset = 0;
  }

  _t(key, params) {
    const fn = window.__taskmate_localize;
    return fn ? fn(this.hass, key, params) : key;
  }

  static get styles() {
    const base = css`
      :host {
        display: block;
        --cal-green: #2ecc71;
        --cal-amber: #f39c12;
        --cal-grey: #bdc3c7;
        --cal-blue: #3498db;
      }

      ha-card { overflow: hidden; }

      .card-header {
        display: flex;
        align-items: center;
        justify-content: space-between;
        flex-wrap: wrap;
        row-gap: 8px;
        padding: 14px 18px;
        background: var(--taskmate-header-bg, #3498db);
        color: var(--tmd-hd-text, white);
      }

      .header-content { display: flex; align-items: center; gap: 10px; min-width: 0; }
      .header-icon { --mdc-icon-size: 28px; opacity: 0.9; flex: none; }
      .header-title { font-size: 1.2rem; font-weight: 600; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }

      .day-nav {
        display: flex;
        align-items: center;
        gap: 6px;
      }
      .day-nav button {
        background: rgba(var(--tmd-hd-ink, 255,255,255), 0.2);
        border: none;
        color: var(--tmd-hd-text, white);
        border-radius: 8px;
        padding: 4px 8px;
        cursor: pointer;
        font-size: 0.8rem;
        font-weight: 500;
        display: inline-flex;
        align-items: center;
        gap: 4px;
      }
      .day-nav button:hover { background: rgba(var(--tmd-hd-ink, 255,255,255), 0.3); }
      .day-nav ha-icon { --mdc-icon-size: 18px; }
      .day-label {
        background: rgba(var(--tmd-hd-ink, 255,255,255), 0.2);
        padding: 4px 12px;
        border-radius: 12px;
        font-size: 0.85rem;
        font-weight: 600;
        white-space: nowrap;
      }

      .card-content {
        padding: 14px;
        display: flex;
        flex-direction: column;
        gap: 12px;
      }

      .child-block {
        background: var(--secondary-background-color, #f5f5f5);
        border-radius: 12px;
        padding: 10px 12px;
      }

      .child-head {
        display: flex;
        align-items: center;
        gap: 10px;
        margin-bottom: 8px;
      }

      .child-avatar {
        width: 34px;
        height: 34px;
        border-radius: 50%;
        background: linear-gradient(135deg, #9b59b6, #a569bd);
        display: flex;
        align-items: center;
        justify-content: center;
        flex-shrink: 0;
      }
      .child-avatar ha-icon { --mdc-icon-size: 20px; color: white; }

      .child-name {
        font-weight: 700;
        font-size: 0.95rem;
        color: var(--primary-text-color);
        flex: 1;
      }

      .child-summary {
        font-size: 0.75rem;
        color: var(--secondary-text-color);
        font-weight: 500;
      }

      .chore-list {
        display: flex;
        flex-direction: column;
        gap: 4px;
      }

      .chore-row {
        display: flex;
        align-items: center;
        gap: 8px;
        padding: 6px 10px;
        background: var(--card-background-color, white);
        border-radius: 8px;
        border-inline-start: 4px solid var(--cal-grey);
      }
      .chore-row.approved { border-inline-start-color: var(--cal-green); }
      .chore-row.pending  { border-inline-start-color: var(--cal-amber); }
      .chore-row.rotating { opacity: 0.6; font-style: italic; }

      .chore-icon { --mdc-icon-size: 18px; color: var(--secondary-text-color); }
      .chore-icon.approved { color: var(--cal-green); }
      .chore-icon.pending  { color: var(--cal-amber); }

      .chore-name {
        flex: 1;
        font-size: 0.88rem;
        color: var(--primary-text-color);
      }

      .chore-points {
        display: inline-flex;
        align-items: center;
        gap: 3px;
        font-size: 0.78rem;
        color: var(--secondary-text-color);
        font-weight: 600;
      }
      .chore-points ha-icon { --mdc-icon-size: 14px; color: #f1c40f; }

      .no-chores {
        padding: 8px 10px;
        font-size: 0.82rem;
        color: var(--secondary-text-color);
        font-style: italic;
      }

      .legend {
        display: flex;
        gap: 12px;
        flex-wrap: wrap;
        padding: 4px 4px 0;
        font-size: 0.72rem;
        color: var(--secondary-text-color);
      }
      .legend-item { display: flex; align-items: center; gap: 4px; }
      .dot { width: 8px; height: 8px; border-radius: 50%; flex-shrink: 0; }
      .dot.approved { background: var(--cal-green); }
      .dot.pending  { background: var(--cal-amber); }
      .dot.due      { background: var(--cal-grey); }

      .error-state, .empty-state {
        display: flex; flex-direction: column; align-items: center;
        justify-content: center; padding: 40px 20px;
        color: var(--secondary-text-color); text-align: center;
      }
      .error-state { color: var(--error-color, #f44336); }
      .error-state ha-icon, .empty-state ha-icon {
        --mdc-icon-size: 48px; margin-bottom: 12px; opacity: 0.5;
      }

      /* ── Designed styles (playroom / console / cleanpro) ── */
      .cal-nav { justify-content: center; gap: 10px; margin-bottom: 13px; }
      .cal-nav-btn { width: 32px; height: 32px; font-size: 16px; }
      .cal-nav-cur { cursor: pointer; font-size: 13px; padding: 6px 16px; }
      .cal-nav-cn { justify-content: space-between; margin-bottom: 12px; }
      /* Console's labelled day buttons may wrap their words on a narrow card
         (the shared .btn doesn't), with the arrow held to its word. */
      .cal-nav-cn .btn { white-space: normal; text-align: center; min-width: 0; flex: 0 1 auto; }
      .cal-nav-cn .cal-nav-cur { font-size: 13px; color: var(--tmd-accent); padding: 0; }
      .cal-grid { gap: 11px; }
      .cal-head { margin-bottom: 8px; }
      .cal-name { font-weight: 800; }
      .cal-chips { gap: 7px; flex-wrap: wrap; }
      .cal-chip { white-space: normal; overflow-wrap: anywhere; }
      .cal-empty-line { font-size: 12px; font-style: italic; }
      .cal-card-pl { background: var(--tmd-surface-2); border-radius: 18px; padding: 11px 12px; }

      /* Console */
      .cal-grid-cn { gap: 9px; }
      .cal-card-cn { background: var(--tmd-surface-2); border: 1px solid var(--tmd-border); border-radius: 8px; padding: 10px 11px; }
      .cal-head-cn { margin-bottom: 7px; }
      .cal-name-cn { font-weight: 700; font-size: 12.5px; }
      .cal-count { margin-inline-start: auto; font-size: 10px; }

      /* Clean Pro */
      .cal-grid-cp { gap: 0; }
      .cal-row-cp { align-items: flex-start; padding: 11px 0; border-bottom: 1px solid var(--tmd-border); }
      .cal-row-cp:last-child { border-bottom: none; }
      .cal-row-mid { flex: 1; min-width: 0; }
      .cal-name-cp { font-weight: 600; font-size: 13px; margin-bottom: 5px; }
    `;
    const tokens = window.__taskmate_design && window.__taskmate_design.styles
      ? window.__taskmate_design.styles() : null;
    return tokens ? [tokens, base] : base;
  }

  setConfig(config) {
    if (!config.entity) throw new Error(this._t("calendar.error.entity_required"));
    this.config = {
      title: null,
      child_id: null,
      header_color: "#3498db",
      ...config,
    };
    // Cards added before v7.7.1 saved the English default title "Task Calendar" from
    // the card picker; treat exactly that as unset so the translated
    // default shows. Any other title is the user's own and is kept.
    if (this.config.title === "Task Calendar") this.config.title = "";
  }

  getCardSize() { return 4; }
  static async getConfigElement() {
    // The editor ships as its own module so dashboards never parse it.
    await Promise.all([
      import(`./editors/taskmate-calendar-card-editor.js${new URL(import.meta.url).search}`),
      window.__taskmate_loadTranslations?.(null, ["editor"]),
    ]);
    return document.createElement("taskmate-calendar-card-editor");
  }
  static getStubConfig() {
    return { entity: "sensor.taskmate_overview" };
  }

  _shiftDay(delta) { this._dayOffset = (this._dayOffset || 0) + delta; }
  _resetDay() { this._dayOffset = 0; }

  _getSelectedDay(tz) {
    const today = new Date();
    const selected = addDays(today, this._dayOffset || 0);
    const dow = selected.getDay(); // 0 = Sunday
    const dayNameIdx = dow === 0 ? 6 : dow - 1;
    return {
      key: ymd(selected, tz),
      dow: DAY_NAMES[dayNameIdx],
      date: selected,
      todayKey: ymd(today, tz),
    };
  }

  // School terms: true on a day a "term time only" / "holidays only" chore is
  // off. `school_holidays` ([[start, end], ...]) is only on the sensor once
  // the feature is set up, so without it nothing is hidden (as the backend).
  _schoolTermHides(chore, dayKey) {
    const mode = chore.term_mode;
    if (mode !== "term" && mode !== "holidays") return false;
    const spans = this._schoolHolidays;
    if (!Array.isArray(spans)) return false;
    const holiday = spans.some((s) => Array.isArray(s) && s[0] <= dayKey && dayKey <= s[1]);
    return mode === "term" ? holiday : !holiday;
  }

  _isChoreScheduledOn(chore, dayDow, dayDate, todayKey, tz) {
    if (chore.enabled === false) return false;
    if (this._schoolTermHides(chore, ymd(dayDate, tz))) return false;

    // One occurrence moved or removed from the HA calendar (#977):
    // {scheduled date: new date, or "" when removed}. Mirrors the backend's
    // occurrence_override — a day something was moved onto is on, a day
    // something was moved away from or removed is off.
    const moved = chore.moved_occurrences;
    if (moved && typeof moved === "object") {
      const key = ymd(dayDate, tz);
      if (Object.values(moved).includes(key)) return true;
      if (Object.prototype.hasOwnProperty.call(moved, key)) return false;
    }

    const scheduleMode = chore.schedule_mode || "specific_days";
    const createdDate = chore.created_date || "";

    if (scheduleMode === "one_shot") {
      if (!createdDate) return false;
      return createdDate === ymd(dayDate, tz);
    }

    if (createdDate) {
      try {
        const created = new Date(createdDate + "T00:00:00");
        if (dayDate < new Date(created.toDateString())) return false;
      } catch (e) { /* ignore */ }
    }

    if (scheduleMode === "specific_days") {
      const dueDays = Array.isArray(chore.due_days) ? chore.due_days : [];
      if (dueDays.length === 0) return true;
      return dueDays.includes(dayDow);
    }

    if (scheduleMode === "recurring") {
      const recurrence = chore.recurrence || "weekly";
      const recurrenceDay = (chore.recurrence_day || "").toLowerCase();
      const recurrenceStart = chore.recurrence_start || "";
      // Fall back to created_date as the cadence anchor for interval
      // recurrences with no explicit start, so they still project (ERR-2).
      const anchorStr = recurrenceStart || createdDate;

      if (recurrenceDay && (recurrence === "weekly" || recurrence === "every_2_weeks")) {
        if (recurrenceDay !== dayDow) return false;
        if (recurrence === "every_2_weeks" && recurrenceStart) {
          try {
            const anchor = new Date(recurrenceStart + "T00:00:00");
            const diff = diffDays(dayDate, anchor);
            if (diff < 0) return false;
            if (Math.floor(diff / 7) % 2 !== 0) return false;
          } catch (e) { /* ignore */ }
        }
        return true;
      }

      const intervalDays = recurrenceIntervalDays(recurrence);
      if (intervalDays && anchorStr) {
        try {
          const anchor = new Date(anchorStr + "T00:00:00");
          const diff = diffDays(dayDate, anchor);
          if (diff < 0) return false;
          return diff % intervalDays === 0;
        } catch (e) { return false; }
      }

      const monthSteps = { monthly: 1, every_3_months: 3, every_6_months: 6 }[recurrence];
      if (monthSteps && anchorStr) {
        try {
          const anchor = new Date(anchorStr + "T00:00:00");
          if (dayDate < anchor) return false;
          const monthsDiff =
            (dayDate.getFullYear() - anchor.getFullYear()) * 12 +
            (dayDate.getMonth() - anchor.getMonth());
          if (monthsDiff % monthSteps !== 0) return false;
          // Clamp the anchor day for shorter months (e.g. 31st -> Feb 28th)
          const lastDay = new Date(dayDate.getFullYear(), dayDate.getMonth() + 1, 0).getDate();
          return dayDate.getDate() === Math.min(anchor.getDate(), lastDay);
        } catch (e) { return false; }
      }

      const windowDays = WINDOW_DAYS[recurrence] || 7;
      if (windowDays === 7 || windowDays === 14) {
        const todayDow = new Date(todayKey + "T00:00:00").getDay();
        const todayIdx = todayDow === 0 ? 6 : todayDow - 1;
        return dayDow === DAY_NAMES[todayIdx];
      }
      return false;
    }

    return false;
  }

  _isAssignedTo(chore, childId) {
    const assignedTo = Array.isArray(chore.assigned_to) ? chore.assigned_to : [];
    if (assignedTo.length === 0) return true;
    return assignedTo.includes(childId);
  }

  // What the chore pays ``childId`` on ``dayKey``: a won auction occurrence
  // pays the winning bid, days ahead included (#998).
  _dayPoints(chore, childId, dayKey) {
    const won = (chore.auction_wins || {})[dayKey];
    const price = (chore.auction_prices || {})[dayKey];
    if (won && String(won) === String(childId) && Number.isFinite(price)) return price;
    return chore.points;
  }

  _rotationRenderMode(chore, childId, dayKey, todayKey) {
    // Won at auction (#982): that day's occurrence is the winner's alone.
    const won = (chore.auction_wins || {})[dayKey];
    if (won) return String(won) === String(childId) ? "active" : "hidden";
    const mode = chore.assignment_mode || "everyone";
    if (mode === "everyone") return "active";
    const current = chore.assignment_current_child_id || "";
    if (dayKey === todayKey) {
      return current === childId ? "active" : "hidden";
    }
    return "rotating";
  }

  render() {
    if (!this.hass || !this.config) return html``;

    const design = window.__taskmate_design
      ? window.__taskmate_design.apply(this, this.hass, this.config, this.config.entity, "#3498db")
      : "classic";
    if (design !== "classic") return this._renderDesigned(design);

    const entity = this.hass.states[this.config.entity];
    if (!entity) {
      return html`
        <ha-card>
          <div class="error-state">
            <ha-icon icon="mdi:alert-circle"></ha-icon>
            <div>${this._t("common.entity_not_found", { entity: this.config.entity })}</div>
          </div>
        </ha-card>`;
    }
    if (entity.state === "unavailable" || entity.state === "unknown") {
      return html`
        <ha-card>
          <div class="error-state">
            <ha-icon icon="mdi:alert-circle"></ha-icon>
            <div>${this._t("common.unavailable")}</div>
          </div>
        </ha-card>`;
    }

    const tz = this.hass?.config?.time_zone || Intl.DateTimeFormat().resolvedOptions().timeZone;
    const attrs = (window.__taskmate_attrs && window.__taskmate_attrs(this.hass, this.config.entity)) || entity.attributes || {};
    let children = (window.__taskmate_family_children ? window.__taskmate_family_children(attrs.children || [], this.config) : attrs.children || []);
    const chores = attrs.chores || [];
    this._schoolHolidays = attrs.school_holidays;
    const pointsIcon = attrs.points_icon || "mdi:star";

    if (this.config.child_id) {
      children = children.filter((c) => c.id === this.config.child_id);
    }

    if (children.length === 0) {
      return html`
        <ha-card>
          <div class="empty-state">
            <ha-icon icon="mdi:account-off"></ha-icon>
            <div>${this._t("common.no_children")}</div>
          </div>
        </ha-card>`;
    }

    const day = this._getSelectedDay(tz);

    const rawCompletions = attrs.recent_completions
      || attrs.todays_completions
      || [];
    const seen = new Set();
    const dayCompletions = [];
    rawCompletions.forEach((c) => {
      const id = c.completion_id || `${c.chore_id}:${c.child_id}:${c.completed_at}`;
      if (seen.has(id)) return;
      seen.add(id);
      if (!c.completed_at) return;
      if (ymd(new Date(c.completed_at), tz) !== day.key) return;
      dayCompletions.push(c);
    });

    const dayLabel = day.date.toLocaleDateString(...__tmDateArgs(this.hass, {
      weekday: "long", month: "short", day: "numeric",
    }));
    const isToday = day.key === day.todayKey;

    return html`
      <ha-card>
        <style>:host { --taskmate-header-bg: ${_safeColor(this.config.header_color, "#3498db")}; }</style>
        <div class="card-header">
          <div class="header-content">
            <ha-icon class="header-icon" icon="mdi:calendar-account"></ha-icon>
            <span class="header-title">${this.config.title || this._t("calendar.default_title")}</span>
          </div>
          <div class="day-nav">
            <button @click=${() => this._shiftDay(-1)} title=${this._t("calendar.prev_day")}>
              <ha-icon class="tm-rtl-flip" icon="mdi:chevron-left"></ha-icon>
            </button>
            <span class="day-label">${isToday ? this._t("common.today") : dayLabel}</span>
            <button @click=${() => this._shiftDay(1)} title=${this._t("calendar.next_day")}>
              <ha-icon class="tm-rtl-flip" icon="mdi:chevron-right"></ha-icon>
            </button>
            ${!isToday ? html`
              <button @click=${() => this._resetDay()} title=${this._t("common.today")}>
                <ha-icon icon="mdi:calendar-today"></ha-icon>
              </button>
            ` : ""}
          </div>
        </div>

        <div class="card-content">
          ${children.map((child) => this._renderChildBlock(child, day, chores, dayCompletions, pointsIcon, tz))}

          <div class="legend">
            <span class="legend-item"><span class="dot approved"></span>${this._t("common.approved")}</span>
            <span class="legend-item"><span class="dot pending"></span>${this._t("common.pending")}</span>
            <span class="legend-item"><span class="dot due"></span>${this._t("calendar.legend_due")}</span>
          </div>
        </div>
      </ha-card>
    `;
  }

  // Shared per-child chore extraction used by both classic and designed paths.
  // Returns { items: [{chore, state, stateIcon, rotation}], dueCount, doneCount }.
  _computeChildChores(child, day, chores, dayCompletions, tz) {
    const items = [];
    let dueCount = 0;
    let doneCount = 0;

    chores.forEach((chore) => {
      if (!this._isAssignedTo(chore, child.id)) return;

      const disabledFor = Array.isArray(chore.disabled_for) ? chore.disabled_for : [];
      if (disabledFor.includes(child.id)) return;

      if (!this._isChoreScheduledOn(chore, day.dow, day.date, day.todayKey, tz)) return;

      const rotation = this._rotationRenderMode(chore, child.id, day.key, day.todayKey);
      if (rotation === "hidden") return;

      const comp = dayCompletions.find(
        (c) => c.chore_id === chore.id && c.child_id === child.id,
      );
      let state = "due";
      let stateIcon = "mdi:circle-outline";
      if (comp) {
        if (comp.approved) { state = "approved"; stateIcon = "mdi:check-circle"; doneCount++; }
        else { state = "pending"; stateIcon = "mdi:clock-outline"; }
      }
      dueCount++;

      items.push({ chore, state, stateIcon, rotation });
    });

    return { items, dueCount, doneCount };
  }

  _renderChildBlock(child, day, chores, dayCompletions, pointsIcon, tz) {
    const { items, dueCount, doneCount } = this._computeChildChores(child, day, chores, dayCompletions, tz);
    const rows = items.map(({ chore, state, stateIcon, rotation }) => {
      const rotatingClass = rotation === "rotating" ? " rotating" : "";
      const title = `${chore.name}${rotation === "rotating" ? ` · ${this._t("calendar.rotating")}` : ""}`;

      return html`
        <div class="chore-row ${state}${rotatingClass}" title=${title}>
          <ha-icon class="chore-icon ${state}" icon="${stateIcon}"></ha-icon>
          <span class="chore-name">${chore.name}</span>
          <span class="chore-points">
            <ha-icon icon="${pointsIcon}"></ha-icon>${__tmNum(this.hass, this._dayPoints(chore, child.id, day.key))}
          </span>
        </div>
      `;
    });

    const summary = dueCount === 0
      ? this._t("calendar.no_chores_today")
      : _ltrNums(this._t("calendar.child_summary", { done: doneCount, total: __tmNum(this.hass, dueCount) }));

    return html`
      <div class="child-block">
        <div class="child-head">
          <div class="child-avatar">
            ${(() => {
              const face = window.__taskmate_child_visual(child);
              return face.kind === "image"
                ? html`<img class="tm-face-img" src="${face.url}" alt="" loading="lazy">`
                : html`<ha-icon icon="${face.kind === "icon" ? face.icon : "mdi:account-circle"}"></ha-icon>`;
            })()}
          </div>
          <span class="child-name">${child.name}</span>
          <span class="child-summary">${summary}</span>
        </div>
        <div class="chore-list">
          ${rows.length > 0 ? rows : html`<div class="no-chores">${this._t("calendar.no_chores_today")}</div>`}
        </div>
      </div>
    `;
  }

  /* ══════════════════════════════════════════════════════════════════════
     DESIGNED STYLES (playroom / console / cleanpro) — see taskmate-design.js
     Ported from docs/design/redesigns/frag/18-calendar.html
  ══════════════════════════════════════════════════════════════════════ */

  _designTone(i) { return `var(--tmd-c${(i % 6) + 1})`; }

  _av(child, tone, size) {
    const face = window.__taskmate_child_visual(child);
    const inner = face.kind === "icon"
      ? html`<ha-icon icon="${face.icon}"></ha-icon>`
      : face.kind === "image"
        ? html`<img src="${face.url}" alt="${child.name}">`
        : (child.name || "?").split(" ").map((w) => w[0]).slice(0, 2).join("").toUpperCase();
    return html`<div class="av" style="--av:${size}px;--ac:${tone}">${inner}</div>`;
  }

  _renderDesigned(design) {
    const hd = _safeColor(this.config.header_color, "#3498db");
    const tz = this.hass?.config?.time_zone || Intl.DateTimeFormat().resolvedOptions().timeZone;
    const entity = this.hass.states[this.config.entity];

    const wrap = (sub, pill, body) => html`
      <ha-card class="tmd" style="--hd:${hd}">
        <div class="tmd-hd">
          <span class="ic">📅</span>
          <span class="tt">${this.config.title || this._t("calendar.default_title")}${sub ? html`<small>${sub}</small>` : ""}</span>
          ${pill ? html`<span class="pill">${pill}</span>` : ""}
        </div>
        <div class="tmd-bd">${body}</div>
      </ha-card>`;

    if (!entity) {
      return wrap("", "", html`<div class="tmd-empty">${this._t("common.entity_not_found", { entity: this.config.entity })}</div>`);
    }
    if (entity.state === "unavailable" || entity.state === "unknown") {
      return wrap("", "", html`<div class="tmd-empty">${this._t("common.unavailable")}</div>`);
    }

    const attrs = (window.__taskmate_attrs && window.__taskmate_attrs(this.hass, this.config.entity)) || entity.attributes || {};
    let children = (window.__taskmate_family_children ? window.__taskmate_family_children(attrs.children || [], this.config) : attrs.children || []);
    const chores = attrs.chores || [];
    this._schoolHolidays = attrs.school_holidays;
    const pointsIcon = attrs.points_icon || "mdi:star";
    if (this.config.child_id) children = children.filter((c) => c.id === this.config.child_id);

    if (children.length === 0) {
      return wrap("", "", html`<div class="tmd-empty">${this._t("common.no_children")}</div>`);
    }

    const day = this._getSelectedDay(tz);
    const rawCompletions = attrs.recent_completions || attrs.todays_completions || [];
    const seen = new Set();
    const dayCompletions = [];
    rawCompletions.forEach((c) => {
      const id = c.completion_id || `${c.chore_id}:${c.child_id}:${c.completed_at}`;
      if (seen.has(id)) return;
      seen.add(id);
      if (!c.completed_at) return;
      if (ymd(new Date(c.completed_at), tz) !== day.key) return;
      dayCompletions.push(c);
    });

    const dayLabel = day.date.toLocaleDateString(...__tmDateArgs(this.hass, { weekday: "long", month: "short", day: "numeric" }));
    const dayShort = day.date.toLocaleDateString(...__tmDateArgs(this.hass, { weekday: "short", month: "short", day: "numeric" }));
    const isToday = day.key === day.todayKey;

    const blocks = children.map((child, i) => {
      const tone = this._designTone(i);
      const { items, dueCount, doneCount } = this._computeChildChores(child, day, chores, dayCompletions, tz);
      return { child, tone, items, dueCount, doneCount };
    });

    const totalPending = blocks.reduce((s, b) => s + b.items.filter((it) => it.state !== "approved").length, 0);

    const nav = this._designDayNav(design, isToday, dayLabel);
    const body = html`
      ${nav}
      ${design === "console"
        ? this._calConsole(blocks, pointsIcon)
        : design === "cleanpro"
          ? this._calCleanpro(blocks, pointsIcon)
          : this._calPlayroom(blocks, pointsIcon)}`;

    const sub = isToday ? this._t("common.today") : dayShort;
    const pill = design === "console" && totalPending
      ? _ltrNums(this._t(totalPending === 1 ? "calendar.left_count_one" : "calendar.left_count", { count: __tmNum(this.hass, totalPending) })) : "";
    return wrap(sub, pill, body);
  }

  _designDayNav(design, isToday, dayLabel) {
    if (design === "console") {
      return html`
        <div class="row cal-nav-cn">
          <button class="btn ghost sm" @click=${() => this._shiftDay(-1)}>‹\u00a0${this._t("calendar.prev_day")}</button>
          <span class="num cal-nav-cur" @click=${() => this._resetDay()}>${isToday ? this._t("common.today") : dayLabel}</span>
          <button class="btn ghost sm" @click=${() => this._shiftDay(1)}>${this._t("calendar.next_day")}\u00a0›</button>
        </div>`;
    }
    return html`
      <div class="row cal-nav">
        <button class="btn round ghost cal-nav-btn" title=${this._t("calendar.prev_day")} @click=${() => this._shiftDay(-1)}>‹</button>
        <span class="chip soft cal-nav-cur" @click=${() => this._resetDay()}>${isToday ? this._t("common.today") : dayLabel}</span>
        <button class="btn round ghost cal-nav-btn" title=${this._t("calendar.next_day")} @click=${() => this._shiftDay(1)}>›</button>
      </div>`;
  }

  // state → token colour mapping per spec: done=good, pending=warn, due/unassigned=dim
  _choreChip(item, glyph) {
    const map = { approved: "good", pending: "warn" };
    const tok = map[item.state] || "dim";
    const dim = item.state === "due";
    return html`<span class="chip cal-chip ${dim ? "muted" : ""}"
      style="${dim ? "" : `color:var(--tmd-${tok});background:color-mix(in srgb,var(--tmd-${tok}) 16%,transparent);border-color:transparent`}">${glyph[item.state] || glyph.due} ${item.chore.name}</span>`;
  }

  _calPlayroom(blocks, _pointsIcon) {
    const glyph = { approved: "✓", pending: "◌", due: "—" };
    return html`
      <div class="grid cal-grid">
        ${blocks.map((b) => html`
          <div class="cal-card-pl" style="--ac:${b.tone}">
            <div class="row cal-head">${this._av(b.child, b.tone, 34)}<div class="cal-name">${b.child.name}</div></div>
            <div class="row cal-chips">
              ${b.items.length
                ? b.items.map((it) => this._choreChip(it, glyph))
                : html`<span class="muted cal-empty-line">${this._t("calendar.no_chores_today")}</span>`}
            </div>
          </div>`)}
      </div>`;
  }

  _calConsole(blocks, _pointsIcon) {
    const glyph = { approved: "▮", pending: "▯", due: "▢" };
    return html`
      <div class="grid cal-grid-cn">
        ${blocks.map((b) => html`
          <div class="cal-card-cn" style="--ac:${b.tone}">
            <div class="row cal-head-cn">
              ${this._av(b.child, b.tone, 24)}
              <div class="cal-name-cn">${b.child.name}</div>
              <span class="num muted cal-count">${b.doneCount}/${b.dueCount}</span>
            </div>
            <div class="row cal-chips">
              ${b.items.length
                ? b.items.map((it) => this._choreChip(it, glyph))
                : html`<span class="muted cal-empty-line">${this._t("calendar.no_chores_today")}</span>`}
            </div>
          </div>`)}
      </div>`;
  }

  _calCleanpro(blocks, _pointsIcon) {
    const glyph = { approved: "●", pending: "○", due: "—" };
    return html`
      <div class="grid cal-grid-cp">
        ${blocks.map((b) => html`
          <div class="row cal-row-cp" style="--ac:${b.tone}">
            ${this._av(b.child, b.tone, 32)}
            <div class="cal-row-mid">
              <div class="cal-name-cp">${b.child.name}</div>
              <div class="row cal-chips">
                ${b.items.length
                  ? b.items.map((it) => this._choreChip(it, glyph))
                  : html`<span class="muted cal-empty-line">${this._t("calendar.no_chores_today")}</span>`}
              </div>
            </div>
          </div>`)}
      </div>`;
  }
}

customElements.define("taskmate-calendar-card", TaskMateCalendarCard);

// The card picker reads name and description each time it opens, so they
// are getters: the picker shows them in the user's language (English if
// the translations have not loaded).
const _tmPick = (key, en) => (window.__taskmate_picker_text ? window.__taskmate_picker_text(key, en) : en);
window.customCards = window.customCards || [];
window.customCards.push({
  type: "taskmate-calendar-card",
  get name() { return _tmPick("calendar.card_name", "TaskMate Calendar"); },
  get description() { return _tmPick("calendar.card_description", "One-day view of chores assigned to each child"); },
  preview: true,
  getEntitySuggestion: (hass, entityId) =>
    window.__taskmate_suggest(hass, entityId, "taskmate-calendar-card", "overview"),
});

const _tmVersion = new URLSearchParams(
  Array.from(document.querySelectorAll('script[src*="/taskmate-calendar-card.js"]'))
    .map((s) => s.src.split("?")[1]).find(Boolean) || "",
).get("v") || "?";
console.info(
  "%c TASKMATE CALENDAR CARD %c v" + _tmVersion + " ",
  "background:#3498db;color:white;font-weight:bold;padding:2px 4px;border-radius:4px 0 0 4px;",
  "background:#2c3e50;color:white;font-weight:bold;padding:2px 4px;border-radius:0 4px 4px 0;",
);

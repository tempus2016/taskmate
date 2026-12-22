/**
 * TaskMate Kiosk Card (#930)
 *
 * A full-screen view for a shared wall tablet. The family sees a picker of
 * faces; a child taps theirs, types their 4-digit PIN if they have one, and
 * gets only their own chores for today with big Done buttons, their points,
 * streak and progress towards the next reward. After a spell without a tap
 * (and straight after an "all done" celebration) it goes back to the picker.
 *
 * What it deliberately does NOT have: any parent action. No approve/reject,
 * no complete-on-behalf, no points adjustments, no settings — there is no
 * option to turn them on.
 *
 * Rewards (#1248), off unless `show_rewards: true`: the unlocked child sees
 * the rewards they can spend their points on and claims one. A claim goes to
 * the grown-ups for approval like any other, and names the child, so the
 * backend's linked-child check decides, as for chores.
 *
 * Chore descriptions (#1255), off unless `show_description: true`: shown
 * under the chore name, as on the child card.
 *
 * Bounties (#1054), off unless `show_bounties: true`: the unlocked child sees
 * the bounty board's child side — claim, give back, finish (taking a photo
 * with the tablet when the bounty asks for one) and undo. Each call names the
 * child and runs the same linked-child check as complete_chore.
 *
 * Each completion gets the child card's feedback (#1039): the chore's
 * completion sound, confetti and a short popup — each can be switched off.
 *
 * Ambient mode (`ambient_mode: progress | photos`): after the picker has sat
 * untouched for `ambient_after` seconds the tablet shows the family's day —
 * everyone's progress, open raffles — or a slideshow of chore photos. The
 * first tap only wakes it.
 *
 * Offline taps: a Done pressed while Home Assistant is unreachable (a wobbly
 * mesh link) is kept on the tablet, shown as "waiting to send", and sent as
 * soon as the connection is back.
 *
 * Raffles: when a raffle is drawn the tablet spins the names and lands on the
 * winner, once per draw (`show_raffle_draws: false` turns it off).
 *
 * Less clutter (#1079): `completed_mode: hide` drops done and waiting rows
 * (they still count towards the done/total ring), and `elapsed_time_mode`
 * dims or hides chores whose part of the day has passed, as on the child
 * card. Both default to "show". A dimmed missed chore can't be ticked off
 * here (the child card refuses the tap too), so dimmed or hidden it leaves
 * the count — or a child could never reach all done. A chore for a later
 * part of the day isn't open yet (#771): like the child card's locked
 * preview it shows "Available at HH:MM" instead of a Done button.
 *
 * `grabs_first: true` (default off) moves open first-come chores to the top
 * of a child's list, keeping their relative order. A child with their own
 * chore_order (v7.8.0) keeps it: the option never overrides a parent's order.
 *
 * PINs are set by a parent in the admin panel and checked on the server
 * (taskmate/kiosk/verify_pin, rate-limited); the card never sees a PIN or its
 * hash, and only remembers which child is unlocked until it returns to the
 * picker. Completions go through the normal complete path, so the backend's
 * linked-child rule still decides who may act for whom: taskmate/kiosk/status
 * reports it per child and the card explains a refusal instead of offering
 * buttons that would fail.
 *
 * The card has ONE layout, so it consumes the design tokens directly: every
 * --tmd-* is written with the classic value as its fallback.
 *
 * Version: 1.0.0
 */

// Dates and times follow Home Assistant's language and time format, not the
// browser's (#771): one shared rule in taskmate-localize.js. The fallback only
// covers a cold load before that module has run.
const __tmDateArgs = (hass, opts, kind) => (window.__taskmate_dates
  ? window.__taskmate_dates.args(hass, opts, kind)
  : [(hass && hass.locale && hass.locale.language) || (hass && hass.language) || undefined, opts]);
const __tmClock = (hass, hhmm) => (window.__taskmate_dates && window.__taskmate_dates.clock
  ? window.__taskmate_dates.clock(hass, hhmm) : (hhmm == null ? "" : String(hhmm)));

// Numbers follow Home Assistant's language and number format, not the
// browser's (#771): one shared rule in taskmate-localize.js. The fallback only
// covers a cold load before that module has run.
const __tmNum = (hass, value, opts) => (window.__taskmate_numbers
  ? window.__taskmate_numbers.format(hass, value, opts)
  : (typeof value === "number" ? (value === 0 ? 0 : value).toLocaleString((hass && hass.locale && hass.locale.language) || (hass && hass.language) || undefined, opts) : (value == null ? "" : String(value))));

// Early-bird bonus still to be had on a chore: { points, time, minsLeft }, or
// null once its time has passed. Judged by Home Assistant's clock, not the
// browser's: the backend decides the bonus by its own local time.
const __tmEarlyBird = (hass, chore, now) => {
  const points = Number(chore && chore.early_bird_points) || 0;
  const m = /^(\d{1,2}):(\d{2})$/.exec(String((chore && chore.early_bird_time) || ""));
  if (points <= 0 || !m) return null;
  const at = now ? new Date(now) : new Date();
  let mins;
  try {
    const parts = new Intl.DateTimeFormat("en-US", {
      timeZone: (hass && hass.config && hass.config.time_zone) || undefined, hour: "numeric", minute: "numeric", hourCycle: "h23",
    }).formatToParts(at);
    const get = (t) => Number((parts.find((p) => p.type === t) || {}).value || 0);
    mins = (get("hour") % 24) * 60 + get("minute");
  } catch (_e) {
    mins = at.getHours() * 60 + at.getMinutes();
  }
  const minsLeft = Number(m[1]) * 60 + Number(m[2]) - mins;
  return minsLeft > 0 ? { points, time: `${m[1].padStart(2, "0")}:${m[2]}`, minsLeft } : null;
};

// Combo chain: the child's running chain from the overview sensor's
// `combo_chains` block: { count, length, bonus, endsMs, minsLeft }, or null
// when there is none or its clock has run out. The block is only there while
// the feature is on and a chain is running; the clock is checked here so the
// strip goes at the right moment, not at the next sensor update.
const __tmCombo = (attrs, childId, nowMs) => {
  const raw = attrs && attrs.combo_chains && childId ? attrs.combo_chains[childId] : null;
  if (!raw) return null;
  const endsMs = Date.parse(raw.ends_at);
  const now = nowMs == null ? Date.now() : nowMs;
  const count = Number(raw.count) || 0;
  const length = Number(raw.length) || 0;
  const bonus = Number(raw.bonus) || 0;
  if (isNaN(endsMs) || now >= endsMs || count < 1 || length <= count || bonus <= 0) return null;
  return { count, length, bonus, endsMs, minsLeft: Math.ceil((endsMs - now) / 60000) };
};
// Green bonus to be had on a chore right now: its points, or 0. "Green now" is
// TaskMate's own flag on the chores sensor, present only while a green source
// is chosen in Settings; the cards never read that source themselves.
const __tmGreenBonus = (attrs, chore) => (attrs && attrs.green_now === true
  ? Math.max(0, Number(chore && chore.green_bonus_points) || 0) : 0);

const __tmPct = (hass, n) => (window.__taskmate_numbers && window.__taskmate_numbers.percent ? window.__taskmate_numbers.percent(hass, n) : `${n}%`);
const LitElement = customElements.get("hui-masonry-view")
  ? Object.getPrototypeOf(customElements.get("hui-masonry-view"))
  : Object.getPrototypeOf(customElements.get("hui-view"));

const html = LitElement.prototype.html;
const css = LitElement.prototype.css;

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

const DEFAULT_HEADER = "#9b59b6";
const DEFAULT_TIMEOUT = 60;
const MIN_TIMEOUT = 15;
const MAX_TIMEOUT = 600;
// The "Still there?" countdown covers the last WARN_SECONDS of the timeout.
const WARN_SECONDS = 10;
// How long the all-done celebration stays up before the picker comes back.
const CELEBRATE_MS = 4000;
// How long the per-chore popup and its confetti stay up (#1039), as on the child card.
const POPUP_MS = 2500;
const CONFETTI_MS = 3500;
const PIN_LENGTH = 4;
const DEFAULT_AMBIENT_AFTER = 120;
const AMBIENT_SLIDE_MS = 8000;
const QUEUE_KEY = "__taskmate_kiosk_queue";
const RAFFLE_SEEN_KEY = "__taskmate_kiosk_raffle_seen";
const RAFFLE_REVEAL_WINDOW_MS = 15 * 60 * 1000;
// The idle clock waits this long for a bounty photo: the camera covers the
// card, so no tap reaches it while the child lines up the shot.
const PHOTO_GRACE_MS = 120000;
// Badge tier colours, as on the child card.
const TIER_COLOURS = { bronze: "#cd7f32", silver: "#c0c0c0", gold: "#f1c40f", platinum: "#67e8f9" };
// The same six-colour ring the child card uses for per-child tones.
const CHILD_FALLBACK = ["#ff7043", "#42a5f5", "#66bb6a", "#ab47bc", "#ffa726", "#26c6da"];

const clampTimeout = (v) => {
  const n = Number(v);
  if (!Number.isFinite(n)) return DEFAULT_TIMEOUT;
  return Math.min(MAX_TIMEOUT, Math.max(MIN_TIMEOUT, Math.round(n)));
};

class TaskMateKioskCard extends LitElement {
  static get properties() {
    return {
      hass: { type: Object },
      config: { type: Object },
      _screen: { type: String },
      _kid: { type: String },
      _pin: { type: String },
      _pinError: { type: String },
      _status: { type: Object },
      _statusError: { type: String },
      _idle: { type: Number },
      _busy: { type: String },
      _celebrating: { type: Boolean },
      _popup: { type: Object },
      _confetti: { type: Array },
      _fullscreen: { type: Boolean },
      _bountyDlg: { type: Object },
      _rewardDlg: { type: Object },
      _ambient: { type: Boolean },
      _queue: { type: Array },
      _rafReveal: { type: Object },
      _slide: { type: Number },
      _avatarPicker: { type: Boolean },
    };
  }

  constructor() {
    super();
    this._screen = "picker";
    this._kid = null;
    this._pin = "";
    this._pinError = "";
    this._shake = false;
    this._lockedUntil = 0;
    this._status = null;
    this._statusError = "";
    this._idle = 0;
    this._busy = "";
    this._celebrating = false;
    this._armCelebrate = false;
    this._popup = null;
    this._confetti = [];
    this._fullscreen = false;
    this._bountyDlg = null;
    this._rewardDlg = null;
    // The bounty a photo is being taken for; outlives a return to the picker
    // so a photo that comes back late still lands on the right child.
    this._photoFor = null;
    this._photoSince = 0;
    this._uploading = false;
    this._now = new Date();
    this._ambient = false;
    this._pickerIdle = 0;
    this._slide = 0;
    this._signedPhotos = {};
    this._rafReveal = null;
    this._queue = this._loadQueue();
    // Any touch or key press counts as activity and restarts the idle timer.
    // On the ambient screen the first tap only wakes the tablet (capture
    // phase, so the face under the finger isn't opened by accident).
    this._onActivity = (e) => {
      this._idle = 0;
      this._pickerIdle = 0;
      if (this._ambient) {
        this._ambient = false;
        this._swallowClick = true;
        e?.stopPropagation?.();
        e?.preventDefault?.();
      }
    };
    // The click that follows a waking tap is swallowed too.
    this._onClickCapture = (e) => {
      if (!this._swallowClick) return;
      this._swallowClick = false;
      e.stopPropagation();
      e.preventDefault();
    };
    this.addEventListener?.("click", this._onClickCapture, true);
    this._onFullscreen = () => {
      this._fullscreen = typeof document !== "undefined" && document.fullscreenElement === this;
    };
    this.addEventListener?.("pointerdown", this._onActivity, true);
    this.addEventListener?.("keydown", this._onActivity);
  }

  setConfig(config) {
    if (!config) throw new Error(this._t("kiosk.error.invalid_config"));
    if (config.children !== undefined && !Array.isArray(config.children)) {
      throw new Error(this._t("kiosk.error.children_list"));
    }
    this.config = { entity: "sensor.taskmate_overview", ...config };
  }

  getCardSize() { return 12; }

  static async getConfigElement() {
    // The editor ships as its own module so dashboards never parse it.
    await Promise.all([
      import(`./editors/taskmate-kiosk-card-editor.js${new URL(import.meta.url).search}`),
      window.__taskmate_loadTranslations?.(null, ["editor"]),
    ]);
    return document.createElement("taskmate-kiosk-card-editor");
  }

  static getStubConfig() {
    return { entity: "sensor.taskmate_overview" };
  }

  connectedCallback() {
    super.connectedCallback?.();
    clearInterval(this._ticker);
    this._ticker = setInterval(() => this._tick(), 1000);
    if (typeof document !== "undefined") document.addEventListener?.("fullscreenchange", this._onFullscreen);
    this._scheduleStatus(0);
    // A layout re-attach mid-draw would otherwise leave the names frozen.
    if (this._rafReveal && !this._rafReveal.done) this._rafSpin();
  }

  disconnectedCallback() {
    super.disconnectedCallback?.();
    clearInterval(this._ticker);
    this._ticker = null;
    clearTimeout(this._statusTimer);
    clearTimeout(this._celebrateTimer);
    clearTimeout(this._popupTimer);
    clearTimeout(this._confettiTimer);
    clearTimeout(this._undoExpiryTimer);
    clearTimeout(this._rafTimer);
    if (typeof document !== "undefined") document.removeEventListener?.("fullscreenchange", this._onFullscreen);
    // Leaving the dashboard locks the kiosk again.
    this._resetToPicker();
  }

  shouldUpdate(changedProps) {
    if (changedProps.has("hass") && changedProps.size === 1) {
      return window.__taskmate_hasChanged
        ? window.__taskmate_hasChanged(changedProps.get("hass"), this.hass, this.config?.entity)
        : true;
    }
    return true;
  }

  updated(changedProps) {
    super.updated?.(changedProps);
    // Only TaskMate-relevant hass changes get this far (shouldUpdate), so each
    // one may have changed who has what left to do: ask the server again.
    if (changedProps.has("hass")) this._scheduleStatus(300);
    if (this._screen !== "picker" && !(this._kid && this._entry(this._kid))) {
      this._toPicker();
      return;
    }
    this._scheduleUndoExpiry();
    this._maybeCelebrate();
    this._revealScanned();
    if (changedProps.has("hass")) this._maybeRaffleReveal(this._attrs());
  }

  /** Whether a printed QR code opened this page for this chore (see
   *  __taskmate_scanned_chore). It only points the chore out: the child still
   *  picks themselves and taps Done. */
  _scanned(chore) {
    const id = window.__taskmate_scanned_chore ? window.__taskmate_scanned_chore() : "";
    return !!id && !!chore && chore.id === id;
  }

  /** Bring the scanned chore into view, once per visit to a child's screen. */
  _revealScanned() {
    if (!window.__taskmate_scanned_chore || !window.__taskmate_scanned_chore()) return;
    const row = this.renderRoot && this.renderRoot.querySelector && this.renderRoot.querySelector(".km-row.tm-scanned");
    if (!row) { this._scanShown = false; return; }
    if (this._scanShown) return;
    this._scanShown = true;
    try { row.scrollIntoView({ block: "center" }); } catch (_e) { /* old WebView */ }
  }

  // ── Helpers ──────────────────────────────────────────────────────────────

  /** A backend error in the user's language (see __taskmate_error_text in taskmate-localize.js). */
  _errText(err) {
    return window.__taskmate_error_text
      ? window.__taskmate_error_text(this.hass, err)
      : String((err && err.message) || err || "");
  }

  /** A refused upload as an error: the server's JSON body (translation_key, message) when it sent one. */
  async _uploadError(resp) {
    let body = null;
    try { body = await resp.json(); } catch (_e) { /* not JSON */ }
    const err = new Error((body && body.message) || `upload failed (${resp.status})`);
    return body && typeof body === "object" ? Object.assign(err, body) : err;
  }

  _t(key, params) {
    const fn = window.__taskmate_localize;
    return fn ? fn(this.hass, key, params) : key;
  }

  // Count strings have a `<key>_one` twin. Which form a number takes follows
  // the language (French and Brazilian Portuguese say "1" and "0" alike), not a
  // bare `=== 1`. Intl's "pt" is Brazilian; HA's "pt" is European.
  _tn(key, count, params) {
    const lang = this.hass?.language === "pt" ? "pt-PT" : this.hass?.language || "en";
    let one;
    try { one = new Intl.PluralRules(lang).select(Number(count)) === "one"; } catch { one = Number(count) === 1; }
    return this._t(one ? `${key}_one` : key, params);
  }

  _attrs() {
    return (window.__taskmate_attrs && window.__taskmate_attrs(this.hass, this.config.entity))
      || this.hass?.states?.[this.config.entity]?.attributes || {};
  }

  _timeout() { return clampTimeout(this.config.timeout ?? DEFAULT_TIMEOUT); }

  /**
   * Stamp the design on the host and settle the banner colour. Set inline on
   * the host: a shadow <style> loses to the :host default in static styles.
   */
  _applyDesign() {
    const design = window.__taskmate_design
      ? window.__taskmate_design.apply(this, this.hass, this.config, this.config.entity)
      : "classic";
    const configured = this.config.header_color;
    if (typeof configured === "string" && /^#[0-9a-fA-F]{3,8}$/.test(configured)) {
      this.style.setProperty("--km-header", _safeColor(configured, DEFAULT_HEADER));
    } else {
      this.style.removeProperty("--km-header");
    }
    // The top banner is flat in every design (no Playroom fade), so its ink
    // is judged on the colour as painted. The child band sets its own.
    if (window.__taskmate_design && window.__taskmate_design.headerInk) {
      window.__taskmate_design.headerInk(this, _safeColor(configured, ""), "");
    }
    return design;
  }

  /** Ink declarations for the child band, painted the child's tone or a season. */
  _bandInk(bg) {
    const d = window.__taskmate_design;
    return d && d.headerInkCSS ? ";" + d.headerInkCSS(bg, "", this) : "";
  }

  /** Today's seasonal theme, unless this card opts out (`seasonal: false`). */
  _season() {
    return window.__taskmate_season ? window.__taskmate_season(this._attrs(), this.config) : null;
  }

  /** The children on the picker, in the configured order. */
  _children() {
    const all = (this._attrs().children || []);
    // The child's own colour (#1078) when they have one, else the palette.
    const d = window.__taskmate_design;
    const design = this.getAttribute?.("data-tm-design") || "classic";
    const tone = (c) => {
      const own = c.color && d && d.childColour ? d.childColour(c.color, design) : "";
      if (own) return own;
      const i = Math.max(0, all.findIndex(k => String(k.id) === String(c.id)));
      return `var(--tmd-c${(i % 6) + 1}, ${CHILD_FALLBACK[i % 6]})`;
    };
    const configured = Array.isArray(this.config.children) ? this.config.children : null;
    if (!configured) {
      return (window.__taskmate_family_children ? window.__taskmate_family_children(all, this.config) : all).filter(c => !c.is_guest).map(c => ({ child: c, requirePin: true, tone: tone(c) }));
    }
    const out = [];
    for (const entry of configured) {
      const id = String(entry && (entry.child_id ?? entry));
      const child = all.find(c => String(c.id) === id);
      if (child && !out.some(o => o.child.id === child.id)) {
        out.push({ child, requirePin: entry?.require_pin !== false, tone: tone(child) });
      }
    }
    return out;
  }

  _entry(id) { return this._children().find(e => String(e.child.id) === String(id)) || null; }

  _statusFor(id) { return this._status ? this._status[String(id)] || null : null; }

  _canAct(id) {
    const s = this._statusFor(id);
    return s ? s.can_act !== false : true;
  }

  _needsPin(entry) {
    const s = this._statusFor(entry.child.id);
    return entry.requirePin && !!(s && s.has_pin);
  }

  // ── Server status ────────────────────────────────────────────────────────

  _scheduleStatus(delay) {
    clearTimeout(this._statusTimer);
    this._statusTimer = setTimeout(() => this._refreshStatus(), delay);
  }

  async _refreshStatus() {
    if (!this.hass?.callWS) return;
    if (this._statusInflight) { this._statusAgain = true; return; }
    this._statusInflight = true;
    try {
      const res = await this.hass.callWS({ type: "taskmate/kiosk/status" });
      const map = {};
      for (const c of (res && res.children) || []) {
        map[String(c.id)] = { has_pin: !!c.has_pin, can_act: c.can_act !== false, due: new Set((c.due || []).map(String)) };
      }
      this._status = map;
      this._statusError = "";
    } catch (err) {
      this._statusError = this._errText(err) || String(err);
    } finally {
      this._statusInflight = false;
      if (this._statusAgain) {
        this._statusAgain = false;
        this._scheduleStatus(0);
      } else {
        // A slow safety net: day rollovers and schedule changes that no
        // state push announces.
        this._scheduleStatus(60000);
      }
      this.requestUpdate();
    }
  }

  // ── Today's chores for one child ─────────────────────────────────────────

  /**
   * Rows for the child view. The server's `due` list (the same definition
   * the todo platform uses) says what is still to do; today's completions
   * say what is done or waiting. Before the first status reply, the
   * availability matrix stands in so the view isn't blank.
   *
   * Photo, timed and open-ended chores can't be finished here, so they carry
   * `phone: true`: they're listed in their own group and left out of the
   * done/total count, or a child with one due could never reach all done.
   */
  _rows(child) {
    const attrs = this._attrs();
    const id = String(child.id);
    const status = this._statusFor(id);
    const availability = attrs.chore_availability || {};
    const isDue = (chore) => {
      if (status) return status.due.has(String(chore.id));
      const assigned = Array.isArray(chore.assigned_to) ? chore.assigned_to.map(String) : [];
      return availability[chore.id]?.[id] === true && (!assigned.length || assigned.includes(id));
    };
    const latest = new Map();
    for (const c of attrs.todays_completions || []) {
      if (String(c.child_id) !== id || c.bonus_subtask_id) continue;
      const prev = latest.get(String(c.chore_id));
      if (!prev || new Date(c.completed_at || 0) > new Date(prev.completed_at || 0)) latest.set(String(c.chore_id), c);
    }
    // First come: who finished each chore today when it wasn't this child,
    // so a lost race shows as "Malia got it first" instead of vanishing.
    const takenBy = new Map();
    for (const c of attrs.todays_completions || []) {
      if (String(c.child_id) === id || c.bonus_subtask_id) continue;
      const prev = takenBy.get(String(c.chore_id));
      if (!prev || new Date(c.completed_at || 0) > new Date(prev.completed_at || 0)) takenBy.set(String(c.chore_id), c);
    }
    const order = (child.chore_order || []).map(String);
    const inRooms = window.__taskmate_chore_in_rooms || (() => true);
    const chores = (attrs.chores || []).filter(c => inRooms(c, this.config)).sort((a, b) => {
      const ai = order.indexOf(String(a.id));
      const bi = order.indexOf(String(b.id));
      if (ai !== -1 && bi !== -1) return ai - bi;
      if (ai !== -1) return -1;
      if (bi !== -1) return 1;
      return 0;
    });
    const rows = [];
    for (const chore of chores) {
      const due = isDue(chore);
      // Set times (several times a day): one row per time, or one row with a
      // pill per time — the same parent choice the child card follows.
      if (Array.isArray(chore.times) && chore.times.length && window.__taskmate_set_times) {
        const assigned = Array.isArray(chore.assigned_to) ? chore.assigned_to.map(String) : [];
        if (assigned.length && !assigned.includes(id)) continue;
        const ticked = (attrs.todays_completions || []).filter(c => String(c.chore_id) === String(chore.id)
          && (String(c.child_id) === id || c.child_id === "__parent__") && !c.bonus_subtask_id);
        if (!due && !ticked.length) continue;
        rows.push(...this._setTimeRows(chore, id, ticked));
        continue;
      }
      const comp = latest.get(String(chore.id));
      const team = chore.team;
      const joined = team && Array.isArray(team.joined) ? team.joined.map(String) : [];
      if (!due && !comp) {
        const taker = chore.assignment_mode === "first_come" ? takenBy.get(String(chore.id)) : null;
        const assigned = Array.isArray(chore.assigned_to) ? chore.assigned_to.map(String) : [];
        if (taker && (!assigned.length || assigned.includes(id))) {
          rows.push({ chore, state: "taken", phone: false, missed: false, opensAt: null, completion: null, team: null, taker: String(taker.child_id) });
        }
        continue;
      }
      // A multipart chore (#1253) is ticked step by step on the child card,
      // so the tablet sends it there like the other chores it can't finish.
      const phone = !!(chore.require_photo || chore.open_ended || chore.task_type === "timed" || chore.quantity_unit
        || (Array.isArray(chore.steps) && chore.steps.length));
      // A chore for a later part of the day isn't open yet (#771): the child
      // card shows it as a locked "Available at …" preview, so the tablet
      // does too, instead of a live Done button at any hour.
      const opensAt = !comp && due ? this._opensAt(chore) : null;
      let state;
      if (due && team && joined.includes(id)) state = "team";
      else if (opensAt) state = "later";
      else if (due) state = phone ? "elsewhere" : "todo";
      else state = comp.approved ? "done" : "wait";
      const missed = !comp && this._isMissed(chore);
      rows.push({ chore, state, phone, missed, opensAt, completion: comp || null, team: team ? { size: Number(team.size) || 0, joined: joined.length } : null });
    }
    return rows;
  }

  /** Rows for a chore with set times. Each carries its time, so a tap ticks
   *  that time and an undo takes back that time's completion. */
  _setTimeRows(chore, childId, ticked) {
    const helper = window.__taskmate_set_times;
    const entries = helper.states(chore, childId, this.hass);
    const phone = !!chore.require_photo;
    const toRow = (entry, all) => {
      const t = entry.time;
      const comp = ticked.find(c => c.time_id === t.id) || ticked.find(c => !c.time_id) || null;
      const state = entry.state === "done" ? "done" : entry.state === "pending" ? "wait"
        : entry.state === "later" ? "later" : phone ? "elsewhere" : "todo";
      const virtual = Object.assign({}, chore, {
        id: `${chore.id}@${t.id}`, _baseId: chore.id, _setTime: t,
        points: Number(t.points) || 0, effective_points: undefined,
      });
      return {
        chore: virtual, state, phone, missed: entry.state === "missed", completion: comp, team: null,
        setTime: { entry, all },
      };
    };
    if (helper.layout(this._attrs(), this.config) === "pills") {
      const focus = helper.focus(entries);
      return focus ? [toRow(focus, entries)] : [];
    }
    return entries.map(e => toRow(e, entries));
  }

  /**
   * Counts only what can be ticked off on this tablet. A chore waiting for a
   * grown-up counts as done — the child has done their part, as on the child
   * card.
   */
  _progress(child) {
    const isDone = r => r.state === "done" || r.state === "wait";
    const missedMode = this._missedMode();
    const hideDone = this.config.completed_mode === "hide";
    let all = this._rows(child).filter(r => !(missedMode === "hide" && r.missed));
    // grabs_first: open first-come chores lead the list, so a race is seen
    // before a sibling wins it. A child's own chore_order always wins.
    if (this.config.grabs_first === true && !(child.chore_order || []).length) {
      all = [...all.filter(r => this._upForGrabs(r)), ...all.filter(r => !this._upForGrabs(r))];
    }
    // A first-come chore a sibling got first was never this child's to do:
    // shown, but left out of the count so "all done" still comes.
    const counted = all.filter(r => !r.phone && r.state !== "taken" && !(missedMode === "dim" && r.missed));
    const shown = r => !(hideDone && (isDone(r) || r.state === "taken"));
    // A chore with set times counts once, in either layout, and only once
    // every time is done (waiting for a grown-up counts as done).
    let done = 0;
    let total = 0;
    const setTimeChores = new Set();
    for (const r of counted) {
      if (r.setTime) {
        if (setTimeChores.has(r.chore._baseId)) continue;
        setTimeChores.add(r.chore._baseId);
        total += 1;
        if (r.setTime.all.every(e => e.state === "done" || e.state === "pending")) done += 1;
        continue;
      }
      total += 1;
      if (isDone(r)) done += 1;
    }
    return {
      done,
      total,
      rows: all.filter(r => !r.phone && shown(r)),
      phoneRows: all.filter(r => r.phone && shown(r)),
    };
  }

  _missedMode() { return this.config.elapsed_time_mode || "show"; }

  /** A set time that closed undone can't be ticked any more, whatever the
   *  missed-chore mode says, so it never offers a Done button. */
  _dimMissed(row) {
    return row.missed && (this._missedMode() === "dim" || (!!row.setTime && row.state === "todo"));
  }

  /** First come: it sits on every sibling's list until one of them finishes
   *  it, so it's marked as a race rather than as this child's own chore. */
  _upForGrabs(row) {
    return row.chore.assignment_mode === "first_come" && !this._dimMissed(row)
      && (row.state === "todo" || row.state === "elsewhere" || row.state === "later");
  }

  // ── Missed chores (#1079) ────────────────────────────────────────────────
  // The child card's rule (_isTimePeriodElapsed): a chore is missed once the
  // current part of the day is later than its own, except "anytime" chores
  // and while its claim allowance after the period end still runs.

  /** The family's parts of the day, in minutes since midnight, earliest first. */
  _timePeriods() {
    const attrs = this._attrs();
    const mins = (str, fallback) => {
      if (!str) return fallback;
      const [h, m] = String(str).split(":").map(Number);
      return isNaN(h) ? fallback : h * 60 + (m || 0);
    };
    if (Array.isArray(attrs.time_periods) && attrs.time_periods.length) {
      return attrs.time_periods
        .filter(p => p && p.id)
        .map(p => ({ id: p.id, start: mins(p.start, 0), end: mins(p.end, 1439) }))
        .sort((a, b) => a.start - b.start);
    }
    const tb = attrs.time_boundaries || {};
    return [["morning", 360, 720], ["afternoon", 720, 1020], ["evening", 1020, 1260], ["night", 1260, 1439]]
      .map(([id, start, end]) => ({ id, start: mins(tb[`${id}_start`], start), end: mins(tb[`${id}_end`], end) }));
  }

  /** Minutes since midnight in HA's time zone. */
  _nowMinutes() {
    const parts = new Intl.DateTimeFormat("en-US", {
      timeZone: this.hass?.config?.time_zone || undefined, hour: "numeric", minute: "numeric", hour12: false,
    }).formatToParts(new Date());
    const hour = (parseInt(parts.find(p => p.type === "hour")?.value, 10) || 0) % 24;
    const minute = parseInt(parts.find(p => p.type === "minute")?.value, 10) || 0;
    return hour * 60 + minute;
  }

  _isMissed(chore) {
    const cat = chore.time_category;
    if (!cat || cat === "anytime") return false;
    const periods = this._timePeriods();
    const own = periods.findIndex(p => p.id === cat);
    if (own < 0) return false;
    const now = this._nowMinutes();
    // Before the first period starts, it's still the first one (as on the child card).
    let current = 0;
    periods.forEach((p, i) => { if (now >= p.start) current = i; });
    if (current <= own) return false;
    const allowance = Math.max(0, parseInt(chore.claim_allowance_minutes, 10) || 0);
    const { start, end } = periods[own];
    return !(now >= start && now < Math.min(1440, end + allowance));
  }

  /**
   * "HH:MM" when the chore's part of the day starts later today, else null —
   * the child card's locked-preview rule (_isChorePreviewLocked): the chore's
   * period comes after the current one. "anytime" chores are always open.
   */
  _opensAt(chore) {
    const cat = chore.time_category;
    if (!cat || cat === "anytime") return null;
    const periods = this._timePeriods();
    const own = periods.findIndex(p => p.id === cat);
    if (own < 0) return null;
    const now = this._nowMinutes();
    // Before the first period starts, it's still the first one (as on the child card).
    let current = 0;
    periods.forEach((p, i) => { if (now >= p.start) current = i; });
    if (own <= current) return null;
    const start = periods[own].start;
    return `${String(Math.floor(start / 60)).padStart(2, "0")}:${String(start % 60).padStart(2, "0")}`;
  }

  _pointsFor(chore, childId) {
    const base = chore.effective_points ?? chore.points ?? 0;
    const m = this._boostMult(chore, childId);
    return m && Number(base) > 0 ? Math.round(Number(base) * m) : base;
  }

  // ── Avatar and badges (#1112) ────────────────────────────────────────────
  // The child card's header avatar picker and badge strip, so the kiosk can
  // stand in for it. The avatar is the child's own choice behind their PIN,
  // not a parent action: choose_avatar runs the same linked-child check as
  // complete_chore.

  // The season badge wraps only the face: the picker must position against
  // .km-head, not against a relatively positioned wrapper round the face.
  _headAvatar(child, tone, season) {
    const opts = child.avatar_options || [];
    const canChange = this.config.allow_avatar_change !== false && opts.filter(o => o.unlocked).length > 1;
    const face = html`
      <div class="km-face-wrap">
        ${this._face(child, tone, "head")}
        ${season ? html`<span class="tm-season-badge" aria-hidden="true">${season.emoji}</span>` : ""}
      </div>`;
    if (!canChange) return face;
    return html`
      <div class="km-av">
        <button class="km-av-btn" title="${this._t("child.avatar_change")}" aria-label="${this._t("child.avatar_change")}"
                aria-expanded="${this._avatarPicker ? "true" : "false"}"
                @click=${() => { this._avatarPicker = !this._avatarPicker; }}>
          ${face}
          <span class="km-av-dot"><ha-icon icon="mdi:pencil"></ha-icon></span>
        </button>
        ${this._avatarPicker ? html`
          <div class="km-av-picker">
            ${opts.map(o => html`
              <button class="km-av-opt ${o.unlocked ? "" : "locked"} ${o.icon === child.avatar ? "current" : ""}"
                      ?disabled=${!o.unlocked || !!this._busy}
                      title="${o.unlocked ? (window.__taskmate_avatar_label ? window.__taskmate_avatar_label(this.hass, o) : (o.label || "")) : (o.requirement ? this._t("kiosk.avatar_locked_req", { requirement: this._avatarReq(o.requirement, o) }) : this._t("child.avatar_locked"))}"
                      @click=${() => this._chooseAvatar(child, o.icon)}>
                <ha-icon icon="${o.unlocked ? o.icon : "mdi:lock"}"></ha-icon>
                ${o.label ? html`<span>${window.__taskmate_avatar_label ? window.__taskmate_avatar_label(this.hass, o) : o.label}</span>` : ""}
              </button>`)}
          </div>` : ""}
      </div>`;
  }

  // The server words an unlock requirement in English ("Level 5", "120 earned",
  // "7-day streak"; coord_avatars.py); say it in the tablet's language.
  _avatarReq(req, opt) {
    // Newer backends send the rule as data; older ones only the English text.
    const t = opt && opt.unlock_type, v = opt && Number(opt.unlock_value);
    if (t && Number.isFinite(v)) {
      if (t === "level") return this._t("kiosk.avatar_req_level", { value: __tmNum(this.hass, v) });
      if (t === "points") return this._t("kiosk.avatar_req_points", { value: __tmNum(this.hass, v), pointsName: this._pointsName() });
      if (t === "streak") return this._t(v === 1 ? "kiosk.avatar_req_streak_one" : "kiosk.avatar_req_streak", { value: __tmNum(this.hass, v) });
    }
    const s = String(req || "");
    let m = /^Level (\d+)$/.exec(s);
    if (m) return this._t("kiosk.avatar_req_level", { value: __tmNum(this.hass, Number(m[1])) });
    m = /^(\d+) earned$/.exec(s);
    if (m) return this._t("kiosk.avatar_req_points", { value: __tmNum(this.hass, Number(m[1])), pointsName: this._pointsName() });
    m = /^(\d+)-day streak$/.exec(s);
    if (m) return this._t(Number(m[1]) === 1 ? "kiosk.avatar_req_streak_one" : "kiosk.avatar_req_streak", { value: __tmNum(this.hass, Number(m[1])) });
    return s;
  }

  async _chooseAvatar(child, icon) {
    this._avatarPicker = false;
    if (icon === child.avatar || this._busy) return;
    this._busy = "avatar";
    try {
      await this.hass.callService("taskmate", "choose_avatar", { child_id: child.id, icon });
    } catch (err) {
      this._notify(this._t("child.avatar_change_failed"));
    } finally {
      this._busy = "";
      this.requestUpdate();
    }
  }

  // The per-child badges sensor: the overview's entity map first (#1018),
  // then the default entity id built from the child's name.
  _badgesEntity(child) {
    if (!this.hass || !child) return null;
    const mapped = window.__taskmate_badges_state && window.__taskmate_badges_state(this.hass, child.id);
    if (mapped) return mapped;
    const slug = String(child.name || "").toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "");
    return (slug && this.hass.states?.[`sensor.taskmate_${slug}_badges`]) || null;
  }

  // Built-in badge names arrive from the sensor in English; the shared helper
  // (taskmate-localize.js) reads their translation from badge.name_<suffix>.
  _badgeName(b) {
    return window.__taskmate_badge_name ? window.__taskmate_badge_name(this.hass, b) : (b && b.name) || "";
  }

  // The closest unearned badge that has been started, as on the child card (#780).
  _nextBadge(badges) {
    let best = null;
    for (const b of badges?.attributes?.available || []) {
      const pct = Math.max(0, Math.min(100, Number(b.progress_pct) || 0));
      if (pct > 0 && (!best || pct > best.pct)) best = { badge: b, pct };
    }
    if (!best) return null;
    const c = best.badge.closest_criterion;
    best.label = c && c.target ? _ltrNums(`${__tmNum(this.hass, c.current)} / ${__tmNum(this.hass, c.target)}`) : __tmPct(this.hass, best.pct);
    best.oneMore = !!c && Number(c.target) - Number(c.current) === 1;
    return best;
  }

  /** Season event packs: the advent calendar as a small side tile (today's
   *  door stays in the chore list, where the kiosk ticks it off). */
  _adventTile(child, attrs) {
    const adv = attrs && attrs.advent;
    const doors = child && child.advent;
    if (!adv || typeof doors !== "string" || doors.length !== 24) return "";
    const letters = doors.split("");
    const opened = letters.filter(l => l === "o").length;
    const counted = letters.filter(l => l === "o" || l === "p" || l === "m" || l === "t").length;
    return html`
      <div class="km-tile km-advent">
        <h3><span aria-hidden="true">🎄</span> ${this._t("child.advent_title")}</h3>
        <div class="km-advent-grid" role="list">
          ${letters.map((l, i) => html`<span role="listitem" class="km-door ${l === "-" ? "x" : l}"
            aria-label="${this._t("child.advent_door_aria", { n: i + 1, state: this._t(`child.advent_state_${l === "-" ? "l" : l}`) })}">${i + 1}</span>`)}
        </div>
        <div class="km-dim km-small">${_ltrNums(this._t("child.advent_opened", { done: opened, total: __tmNum(this.hass, counted) }))}</div>
      </div>`;
  }

  _badgesTile(child) {
    if (this.config.show_badges === false) return "";
    const badges = this._badgesEntity(child);
    const earned = badges?.attributes?.earned || [];
    const next = this._nextBadge(badges);
    if (!earned.length && !next) return "";
    const shown = earned.slice(0, 5);
    return html`
      <div class="km-tile km-badges">
        <h3><ha-icon icon="mdi:medal"></ha-icon> ${this._t("badges.label")}</h3>
        ${earned.length ? html`
          <div class="km-badge-row">
            ${shown.map(b => html`
              <span class="km-badge" style="--t:${TIER_COLOURS[b.tier] || "#888"}" title="${_ltrNums(this._badgeName(b))}">
                <ha-icon icon="${b.icon || "mdi:medal"}"></ha-icon>
              </span>`)}
            ${earned.length > shown.length ? html`<span class="km-dim km-badge-more">+${__tmNum(this.hass, earned.length - shown.length)}</span>` : ""}
          </div>` : ""}
        ${next ? html`
          <div class="km-next-badge">
            <span class="km-badge" style="--t:${TIER_COLOURS[next.badge.tier] || "#888"}">
              <ha-icon icon="${next.badge.icon || "mdi:trophy-outline"}"></ha-icon>
            </span>
            <div class="km-grow">
              <div class="km-reward-row">
                <small class="km-dim">${this._t("badges.next_up")}</small>
                <b class="km-grow km-next-name">${_ltrNums(this._badgeName(next.badge))}</b>
                <span class="km-dim">${next.label}</span>
              </div>
              <div class="km-bar" role="progressbar" aria-valuenow="${next.pct}" aria-valuemin="0" aria-valuemax="100">
                <i style="width:${next.pct}%;background:${TIER_COLOURS[next.badge.tier] || "#888"}"></i>
              </div>
              ${next.oneMore ? html`<div class="km-dim km-small">${this._t("badges.one_more")}</div>` : ""}
            </div>
          </div>` : ""}
      </div>`;
  }

  // ── Pet (#1094) ──────────────────────────────────────────────────────────
  // The child's virtual pet in the side column, drawn by the real pet card in
  // its compact mode, so it looks and behaves exactly like the pet card. Only
  // while pets are on (`child.pet` is present) and the pet card is loaded.
  _petTile(child) {
    if (this.config.show_pet === false || !child || !child.pet) return "";
    const PetCard = customElements.get("taskmate-pet-card");
    if (!PetCard) return "";
    this._petEls = this._petEls || {};
    let el = this._petEls[child.id];
    if (!el) {
      el = new PetCard();
      el.setConfig({
        entity: this.config.entity,
        child_id: child.id,
        compact: true,
        ...(this.config.card_design ? { card_design: this.config.card_design } : {}),
      });
      this._petEls[child.id] = el;
    }
    el.hass = this.hass;
    // Tapping the pet counts as using the screen, like any other tap.
    return html`<div class="km-tile km-pet" @click=${() => { this._idle = 0; }}>${el}</div>`;
  }

  // ── Boost windows ────────────────────────────────────────────────────────
  // A live boost wakes the tablet out of ambient mode and fills the screen
  // until someone taps; after that a countdown strip sits under the top bar.

  _boosts(childId) {
    return window.__taskmate_boosts ? window.__taskmate_boosts(this._attrs(), childId) : [];
  }

  _boostMult(chore, childId) {
    if (!chore || !childId || chore.task_type === "timed" || (chore.auction && chore.auction.child_id)) return 0;
    const m = window.__taskmate_boost_for ? window.__taskmate_boost_for(this._boosts(childId), chore.id) : 0;
    return m > 1 ? m : 0;
  }

  _fmtMult(m) { return __tmNum(this.hass, Math.round(Number(m) * 10) / 10); }

  _boostWhat(b) {
    const names = b.chore_names || [];
    if (!names.length) return this._t("child.boost_all_chores");
    return names.length > 2
      ? this._t("child.boost_some_chores", { first: names.slice(0, 2).join(", "), count: names.length - 2 })
      : names.join(", ");
  }

  /** Called every second from the tick: is there a live boost this tablet hasn't announced? */
  _checkBoost() {
    const live = this._boosts().find(b => b.status === "active");
    if (this._boostTake && (!live || live.id !== this._boostTake.id)) { this._boostTake = null; return true; }
    if (!live || this._boostTake || this.config.show_boost_alert === false) return false;
    const key = `kiosk:${live.id}`;
    if (window.__taskmate_boost_seen && window.__taskmate_boost_seen(key)) return false;
    this._boostTake = live;
    // Wake out of the ambient screen (and keep the idle timer from sending a
    // child's screen back to the picker underneath).
    this._ambient = false;
    this._pickerIdle = 0;
    this._idle = 0;
    return true;
  }

  _dismissBoost() {
    if (this._boostTake && window.__taskmate_boost_mark) window.__taskmate_boost_mark(`kiosk:${this._boostTake.id}`);
    this._boostTake = null;
    this._pickerIdle = 0;
    this.requestUpdate();
  }

  // Combo chain strip, from the overview sensor's per-child `combo_chains`
  // block. This screen already repaints with the clock (the switch ring),
  // so the minutes and the moment the strip goes follow `_now` for free.
  _renderCombo(child, attrs) {
    const combo = __tmCombo(attrs, child && child.id, this._now.getTime());
    if (!combo) return "";
    const more = combo.length - combo.count;
    const links = [];
    for (let i = 1; i <= combo.length; i++) {
      links.push(html`<i class="${i <= combo.count ? "" : "off"}">${__tmNum(this.hass, i)}</i>`);
    }
    return html`<div class="km-combo" role="status">
      <div class="km-combo-main">
        <span class="km-combo-title">${_ltrNums(this._t("child.combo_title", { count: __tmNum(this.hass, combo.count), length: __tmNum(this.hass, combo.length) }))} 🔥</span>
        <span class="km-combo-hint">${_ltrNums(this._tn("child.combo_hint", more, {
          count: __tmNum(this.hass, more), mins: __tmNum(this.hass, combo.minsLeft), points: __tmNum(this.hass, combo.bonus),
        }))}</span>
      </div>
      <div class="km-combo-links" aria-hidden="true">${links}</div>
    </div>`;
  }

  _renderBoostStrip() {
    const live = this._boosts().find(b => b.status === "active");
    if (!live || this._boostTake) return "";
    const clock = window.__taskmate_clock ? window.__taskmate_clock(live.endsMs - Date.now()) : "";
    return html`<div class="km-boost-strip" role="status">
      <span aria-hidden="true">⚡</span>
      <span class="km-boost-strip-text">${this._t("kiosk.boost_strip", { multiplier: this._fmtMult(live.multiplier), what: this._boostWhat(live) })}</span>
      <span class="km-boost-strip-clock">${clock}</span>
    </div>`;
  }

  _renderBoostTakeover(attrs) {
    const b = this._boostTake;
    if (!b) return "";
    const kids = (attrs.children || []).filter(c => !(b.child_ids || []).length || b.child_ids.includes(c.id));
    const clock = window.__taskmate_clock ? window.__taskmate_clock(b.endsMs - Date.now()) : "";
    return html`
      <div class="km-boost-take" role="dialog" aria-modal="true" aria-label="${this._t("kiosk.boost_title")}" @click=${() => this._dismissBoost()}>
        <div class="km-boost-bolt" aria-hidden="true">⚡</div>
        <div class="km-boost-title">${this._t("kiosk.boost_title")}</div>
        <div class="km-boost-mult">×${this._fmtMult(b.multiplier)}</div>
        <div class="km-boost-sub">${this._t("kiosk.boost_sub", { multiplier: this._fmtMult(b.multiplier), what: this._boostWhat(b) })}</div>
        <div class="km-boost-clock">${clock}</div>
        ${b.name ? html`<div class="km-boost-name">${b.name}</div>` : ""}
        <div class="km-boost-who">${kids.slice(0, 6).map((c, i) => this._face(c, `var(--tmd-c${(i % 6) + 1}, #fff3)`, "sm"))}</div>
        <button type="button" class="km-boost-go" @click=${(e) => { e.stopPropagation(); this._dismissBoost(); }}>${this._t("kiosk.boost_go")}</button>
      </div>`;
  }

  /** The cheapest reward this child can't afford yet — what they're saving for.
   *  Counts only what they can spend, as the rewards list does (#1248). */
  _nextReward(child) {
    const balance = Math.max(0, this._spendable(child));
    const id = String(child.id);
    let best = null;
    for (const r of this._attrs().rewards || []) {
      if (r.is_jackpot || r.pool_enabled || r.streak_freeze || r.is_available === false) continue;
      const assigned = Array.isArray(r.assigned_to) ? r.assigned_to.map(String) : [];
      if (assigned.length && !assigned.includes(id)) continue;
      const cost = Number(r.calculated_costs?.[id] ?? r.cost) || 0;
      if (cost <= balance) continue;
      if (!best || cost < best.cost) best = { reward: r, cost, have: balance };
    }
    return best;
  }

  // ── Child undo (#918) ────────────────────────────────────────────────────
  // Exactly the child card's rule: the server marks a completion the child
  // may still take back (child_undo_pending / child_undo_until).

  _undoable(completion, now = Date.now()) {
    if (!completion || !(completion.completion_id || completion.id)) return null;
    if (completion.child_undo_pending === true) return completion;
    const until = Date.parse(completion.child_undo_until || "");
    return Number.isFinite(until) && until > now ? completion : null;
  }

  _scheduleUndoExpiry() {
    clearTimeout(this._undoExpiryTimer);
    this._undoExpiryTimer = null;
    if (this._screen !== "child" || !this._kid) return;
    const now = Date.now();
    const deadlines = (this._attrs().todays_completions || [])
      .filter(c => String(c.child_id) === String(this._kid))
      .map(c => Date.parse(c.child_undo_until || ""))
      .filter(t => Number.isFinite(t) && t > now);
    if (!deadlines.length) return;
    this._undoExpiryTimer = setTimeout(() => {
      this._undoExpiryTimer = null;
      this.requestUpdate();
    }, Math.min(Math.min(...deadlines) - now + 50, 2 ** 31 - 1));
  }

  // ── Actions ──────────────────────────────────────────────────────────────

  _notify(message) {
    this.dispatchEvent(new CustomEvent("hass-notification", {
      detail: { message }, bubbles: true, composed: true,
    }));
  }

  _openKid(entry) {
    // Until the server has said who has a PIN, a tap can't know whether to
    // ask for one — so faces stay inert rather than risk skipping the pad.
    if (!this._status) return;
    this._idle = 0;
    this._pin = "";
    this._pinError = "";
    this._kid = String(entry.child.id);
    this._armCelebrate = false;
    this._celebrating = false;
    if (!this._canAct(entry.child.id)) this._screen = "blocked";
    else if (this._needsPin(entry)) this._screen = "pin";
    else this._screen = "child";
  }

  _resetToPicker() {
    clearTimeout(this._celebrateTimer);
    clearTimeout(this._popupTimer);
    clearTimeout(this._confettiTimer);
    this._popup = null;
    this._confetti = [];
    this._bountyDlg = null;
    this._rewardDlg = null;
    this._avatarPicker = false;
    this._screen = "picker";
    this._kid = null;
    this._tourFor = null;
    this._pin = "";
    this._pinError = "";
    this._idle = 0;
    this._celebrating = false;
    this._armCelebrate = false;
    this._pickerIdle = 0;
  }

  _toPicker() {
    this._resetToPicker();
    this.requestUpdate();
  }

  _lockSeconds() {
    return Math.max(0, Math.ceil((this._lockedUntil - Date.now()) / 1000));
  }

  _pressDigit(d) {
    if (this._pin.length >= PIN_LENGTH || this._busy || this._lockSeconds() > 0) return;
    this._pin += String(d);
    this._pinError = "";
    if (this._pin.length === PIN_LENGTH) this._submitPin();
  }

  _deleteDigit() {
    this._pin = this._pin.slice(0, -1);
    this._pinError = "";
  }

  async _submitPin() {
    const kid = this._kid;
    const pin = this._pin;
    this._busy = "pin";
    try {
      const res = await this.hass.callWS({ type: "taskmate/kiosk/verify_pin", child_id: kid, pin });
      if (this._kid !== kid || this._screen !== "pin") return;
      if (res && res.ok) {
        this._screen = "child";
        this._pin = "";
        this._idle = 0;
        return;
      }
      const locked = Number(res && res.locked_for) || 0;
      if (locked > 0) this._lockedUntil = Date.now() + locked * 1000;
      this._pinError = locked > 0 ? "" : this._t("kiosk.pin_wrong");
      this._shake = true;
      this._pin = "";
    } catch (err) {
      this._pin = "";
      this._pinError = this._errText(err) || String(err);
    } finally {
      this._busy = "";
      this.requestUpdate();
    }
  }

  async _complete(child, chore) {
    if (this._busy) return;
    if (!this._online()) {
      // Home Assistant is out of reach: keep the tap, cheer anyway, send later.
      this._enqueue(child, chore);
      this._cheer(chore, child);
      return;
    }
    this._busy = String(chore.id);
    this._armCelebrate = true;
    // Decided before the call: once it lands, this child's own completion
    // is in today's list too.
    const won = this._firstWin(chore);
    try {
      // The per-chore button first, like the child card, so HA automations on
      // it fire; the service when the entity isn't registered yet. Both run
      // the backend's linked-child check against this tablet's user.
      // A set time names its time on the call, which a button press can't.
      const buttonEntityId = !chore._setTime && window.__taskmate_find_button
        && window.__taskmate_find_button(this.hass, child.id, "complete", chore.id);
      if (buttonEntityId) {
        await this.hass.callService("button", "press", { entity_id: buttonEntityId });
      } else {
        await this.hass.callService("taskmate", "complete_chore", {
          chore_id: chore._baseId || chore.id,
          child_id: child.id,
          ...(chore._setTime ? { time_id: chore._setTime.id } : {}),
        });
      }
      this._cheer(chore, child, won);
    } catch (err) {
      if (this._isConnectionError(err)) {
        this._enqueue(child, chore);
        this._cheer(chore, child);
      } else {
        this._notify(this._errText(err) || String(err));
      }
    } finally {
      this._busy = "";
      this._scheduleStatus(0);
    }
  }

  // ── Offline taps ─────────────────────────────────────────────────────────

  _online() {
    const conn = this.hass?.connection;
    return !(conn && conn.connected === false);
  }

  _isConnectionError(err) {
    // home-assistant-js-websocket rejects with code 3 (connection lost) when
    // the socket drops mid-call; a fetch-style failure says "Failed to fetch".
    return err?.code === 3 || /connection lost|failed to fetch|network/i.test(String(err?.message || err));
  }

  // The queue lives on the page, not in browser storage: this card stores
  // nothing on the tablet (see the PIN note above). It outlives HA re-creating
  // the card, which is what a dropped connection does; a full page reload
  // while offline loses it.
  _loadQueue() {
    const q = typeof window !== "undefined" ? window[QUEUE_KEY] : null;
    return Array.isArray(q) ? q : [];
  }

  _saveQueue() {
    if (typeof window !== "undefined") window[QUEUE_KEY] = this._queue;
  }

  _enqueue(child, chore) {
    this._queue = [...this._queue, {
      child_id: String(child.id), chore_id: String(chore._baseId || chore.id), name: chore.name, at: Date.now(),
      ...(chore._setTime ? { time_id: chore._setTime.id, key: String(chore.id) } : {}),
    }];
    this._saveQueue();
  }

  _queued(childId, choreId) {
    return this._queue.some(q => q.child_id === String(childId) && (q.key || q.chore_id) === String(choreId));
  }

  /**
   * First come with a shared daily limit above 1 (#1159): how many of today's
   * completions are still up for grabs, or null when there's nothing to say
   * (a single-winner race, or none left). Counted the way the server fills
   * the quota: every pool child's completion today and a pool-wide "Parent
   * did it", but not one a grown-up did for a single child (#1096). A tap
   * held on this tablet while offline already takes a slot.
   */
  _grabsLeft(chore, childId) {
    const limit = Number(chore.daily_limit) || 1;
    if (chore.assignment_mode !== "first_come" || limit <= 1 || chore._setTime) return null;
    const assigned = Array.isArray(chore.assigned_to) ? chore.assigned_to.map(String) : [];
    const pool = assigned.length ? new Set(assigned) : null;
    let used = 0;
    for (const c of this._attrs().todays_completions || []) {
      if (String(c.chore_id) !== String(chore.id) || c.bonus_subtask_id) continue;
      if (c.child_id === "__parent__") {
        if (!c.for_child_id) used += 1;
      } else if (!pool || pool.has(String(c.child_id))) {
        used += 1;
      }
    }
    if (this._queued(childId, chore.id)) used += 1;
    const remaining = limit - used;
    return remaining > 0 ? remaining : null;
  }

  async _flushQueue() {
    if (this._flushing || !this._queue.length) return;
    this._flushing = true;
    try {
      while (this._queue.length && this._online()) {
        const [next] = this._queue;
        try {
          await this.hass.callService("taskmate", "complete_chore", {
            chore_id: next.chore_id, child_id: next.child_id, ...(next.time_id ? { time_id: next.time_id } : {}),
          });
        } catch (err) {
          if (this._isConnectionError(err)) break;
          // Refused on arrival (already done, no longer due): drop it and say so.
          this._notify(this._t("kiosk.queue_refused", { chore: next.name || "" }));
        }
        this._queue = this._queue.slice(1);
        this._saveQueue();
      }
    } finally {
      this._flushing = false;
      this._scheduleStatus(0);
    }
  }

  // ── Ambient mode ─────────────────────────────────────────────────────────

  _ambientMode() {
    const m = this.config.ambient_mode;
    return m === "progress" || m === "photos" ? m : "off";
  }

  _ambientAfter() {
    const n = Number(this.config.ambient_after);
    return Number.isFinite(n) ? Math.min(1800, Math.max(30, Math.round(n))) : DEFAULT_AMBIENT_AFTER;
  }

  /** Our own evidence photos, signed once per viewer (an <img> can't carry a token). */
  _ambientPhotos() {
    const list = (this._attrs().photo_gallery || []).filter(p => typeof p.photo_url === "string" && p.photo_url.startsWith("/api/taskmate/photo/"));
    for (const p of list) {
      if (this._signedPhotos[p.photo_url] === undefined && this.hass?.callWS) {
        this._signedPhotos[p.photo_url] = null;
        this.hass.callWS({ type: "auth/sign_path", path: p.photo_url, expires: 3600 })
          .then(res => { this._signedPhotos = { ...this._signedPhotos, [p.photo_url]: res.path }; this.requestUpdate(); })
          .catch(() => {});
      }
    }
    return list.filter(p => this._signedPhotos[p.photo_url]);
  }

  _renderAmbient(attrs) {
    const time = this._now.toLocaleTimeString(...__tmDateArgs(this.hass, { hour: "2-digit", minute: "2-digit" }, "time"));
    const date = this._now.toLocaleDateString(...__tmDateArgs(this.hass, { weekday: "long", day: "numeric", month: "long" }, "now"));
    const photos = this._ambientMode() === "photos" ? this._ambientPhotos() : [];
    if (photos.length) {
      const p = photos[this._slide % photos.length];
      return html`
        <div class="km-amb km-amb-photo" role="button" aria-label="${this._t("kiosk.ambient_wake")}">
          <img src="${this._signedPhotos[p.photo_url]}" alt="">
          <div class="km-amb-cap"><b>${time}</b> · ${p.child_name || ""} — ${p.chore_name || ""}</div>
        </div>`;
    }
    const icon = attrs.points_icon || "mdi:star";
    const raffles = (attrs.raffles || []).filter(r => r.status === "open");
    return html`
      <div class="km-amb" role="button" aria-label="${this._t("kiosk.ambient_wake")}">
        <div class="km-amb-clock"><b>${time}</b><span>${date}</span></div>
        <div class="km-amb-kids">
          ${this._children().map(({ child, tone }) => {
            const { done, total } = this._progress(child);
            const pct = total ? Math.round((done / total) * 100) : 0;
            return html`
              <div class="km-amb-kid" style="--kc:${tone};--p:${pct}">
                <div class="km-amb-ring">${this._face(child, tone)}</div>
                <div class="km-name">${child.name}</div>
                <div class="km-amb-sub">${!total ? this._t("kiosk.nothing_today") : done === total ? this._t("kiosk.all_done_short") : _ltrNums(this._t("kiosk.progress", { done, total }))}</div>
                <div class="km-pts"><ha-icon icon="${icon}"></ha-icon> ${__tmNum(this.hass, child.points ?? 0)}</div>
              </div>`;
          })}
        </div>
        ${raffles.length ? html`
          <div class="km-amb-raffles">
            ${raffles.map(r => html`<div class="km-amb-raffle">🎟️ <b>${r.name}</b> · ${r.prize || ""} · ${this._t((r.total || 0) === 1 ? "kiosk.raffle_tickets_one" : "kiosk.raffle_tickets", { count: r.total || 0 })}</div>`)}
          </div>` : ""}
        <div class="km-amb-hint">${this._t("kiosk.ambient_wake")}</div>
      </div>`;
  }

  // ── Raffle draws ─────────────────────────────────────────────────────────

  _maybeRaffleReveal(attrs) {
    if (this._rafReveal || this.config.show_raffle_draws === false) return;
    const seen = (typeof window !== "undefined" && Array.isArray(window[RAFFLE_SEEN_KEY])) ? window[RAFFLE_SEEN_KEY] : [];
    const r = (attrs.raffles || []).find(x => x.status === "drawn" && x.winner_id && !seen.includes(x.id)
      && Date.now() - Date.parse(x.drawn_at || "") < RAFFLE_REVEAL_WINDOW_MS);
    if (!r) return;
    if (typeof window !== "undefined") window[RAFFLE_SEEN_KEY] = [...seen, r.id].slice(-40);
    const pool = [];
    for (const [cid, n] of Object.entries(r.tickets || {})) for (let i = 0; i < Math.min(n, 12); i++) pool.push(cid);
    this._ambient = false;
    this._rafReveal = { raffle: r, pool: pool.length ? pool : [r.winner_id], shown: pool[0] || r.winner_id, step: 0, done: false };
    this._rafSpin();
  }

  _rafSpin() {
    const rv = this._rafReveal;
    if (!rv || rv.done) return;
    const steps = 30;
    if (rv.step >= steps) {
      this._rafReveal = { ...rv, shown: rv.raffle.winner_id, done: true };
      return;
    }
    const next = rv.step === steps - 1 ? rv.raffle.winner_id : rv.pool[(rv.step * 7 + 3) % rv.pool.length];
    this._rafReveal = { ...rv, shown: next, step: rv.step + 1 };
    clearTimeout(this._rafTimer);
    this._rafTimer = setTimeout(() => this._rafSpin(), 60 + rv.step * rv.step * 0.8);
  }

  _renderRaffleReveal() {
    const rv = this._rafReveal;
    if (!rv) return "";
    const all = this._attrs().children || [];
    const kid = all.find(c => String(c.id) === String(rv.shown));
    const i = Math.max(0, all.findIndex(c => String(c.id) === String(rv.shown)));
    const tone = `var(--tmd-c${(i % 6) + 1}, ${CHILD_FALLBACK[i % 6]})`;
    const winner = all.find(c => String(c.id) === String(rv.raffle.winner_id));
    return html`
      <div class="km-raffle" role="dialog" aria-modal="true" aria-live="polite"
           @click=${() => { if (rv.done) this._rafReveal = null; }}>
        <div class="km-raffle-box ${rv.done ? "done" : ""}">
          <div class="km-raffle-title">🎟️ ${rv.raffle.name}</div>
          ${rv.raffle.prize ? html`<div class="km-raffle-prize">🏆 ${rv.raffle.prize}</div>` : ""}
          <div class="km-raffle-wheel">${kid ? this._face(kid, tone, "big") : ""}<div class="km-raffle-name">${kid ? kid.name : "?"}</div></div>
          ${rv.done
            ? html`<div class="km-raffle-win">${this._t("kiosk.raffle_winner", { name: winner ? winner.name : "?" })}</div>
                   <div class="km-sub">${this._t("kiosk.raffle_tap")}</div>`
            : html`<div class="km-sub">${this._t("kiosk.raffle_drawing")}</div>`}
        </div>
      </div>`;
  }

  async _undo(completion) {
    if (this._busy) return;
    this._busy = "undo";
    try {
      // The service takes the child from the stored completion itself.
      await this.hass.callService("taskmate", "undo_chore", {
        completion_id: completion.completion_id || completion.id,
      });
      if (this.config.play_sounds !== false) this._playSound(this.config.undo_sound || "undo");
    } catch (err) {
      this._notify(this._errText(err) || String(err));
    } finally {
      this._busy = "";
      this._scheduleStatus(0);
    }
  }

  // ── Bounties (#1054) ─────────────────────────────────────────────────────
  // The bounty card's child side for the unlocked child. Every call names the
  // child, so the backend's linked-child check decides, as for chores.

  _showBounties() { return this.config.show_bounties === true; }
  _showDescription() { return this.config.show_description === true; }

  /** What this child may claim, anything they hold, and what they finished. */
  _bountiesFor(child) {
    const id = String(child.id);
    const list = this._attrs().bounties;
    if (!Array.isArray(list)) return [];
    const shown = list.filter(b => {
      const mine = String(b.claimed_by || "") === id;
      if (b.status === "completed") return mine;
      return mine || !Array.isArray(b.eligible) || !b.eligible.length || b.eligible.map(String).includes(id);
    });
    return shown.filter(b => b.status !== "completed").concat(shown.filter(b => b.status === "completed"));
  }

  _msUntil(iso, now) {
    const t = Date.parse(iso || "");
    return Number.isFinite(t) ? t - now : null;
  }

  _fmtDur(ms) {
    const sec = Math.max(0, Math.round(ms / 1000));
    const d = Math.floor(sec / 86400);
    const h = Math.floor((sec % 86400) / 3600);
    const m = Math.floor((sec % 3600) / 60);
    const s = sec % 60;
    if (d) return this._t("bounty.dur_days", { d, h });
    if (h) return this._t("bounty.dur_hours", { h, m: String(m).padStart(2, "0") });
    return this._t("bounty.dur_minutes", { m, s: String(s).padStart(2, "0") });
  }

  _pointsName() { return this._attrs().points_name || this._t("common.points"); }

  // ── Rewards (#1248) ──────────────────────────────────────────────────────
  // The rewards card's claim for the unlocked child. Shared jars (jackpots and
  // pool rewards) and streak freezes stay on the Rewards card: they need its
  // deposit controls or its own rules.

  _showRewards() { return this.config.show_rewards === true; }

  /** What this child could spend: points less any already set aside. */
  _spendable(child) {
    if (typeof child.spendable_balance === "number") return child.spendable_balance;
    return (Number(child.points) || 0) - (Number(child.committed_points) || 0);
  }

  /** Every reward this child may claim, cheapest first, with its state. */
  _rewardsFor(child) {
    const id = String(child.id);
    const attrs = this._attrs();
    const pending = (Array.isArray(attrs.pending_reward_claims) ? attrs.pending_reward_claims : [])
      .filter(c => String(c.child_id) === id);
    const balance = this._spendable(child);
    const out = [];
    for (const r of Array.isArray(attrs.rewards) ? attrs.rewards : []) {
      if (r.is_jackpot || r.pool_enabled || r.streak_freeze) continue;
      if (r.is_sold_out || r.is_expired) continue;
      const assigned = Array.isArray(r.assigned_to) ? r.assigned_to.map(String) : [];
      if (assigned.length && !assigned.includes(id)) continue;
      const cost = Number(r.calculated_costs?.[id] ?? r.cost) || 0;
      const again = (r.limit_reached && r.limit_reached[id]) || null;
      let state;
      if (pending.some(c => c.reward_id === r.id)) state = "wait";
      else if (again) state = "limit";
      else if (r.is_time_locked) state = "locked";
      else if (cost > balance) state = "save";
      else state = "claim";
      out.push({ reward: r, cost, state, again });
    }
    return out.sort((a, b) => a.cost - b.cost);
  }

  /** "Monday" within the week, else "12 Nov" — as on the Rewards card. */
  _dayLabel(iso) {
    const d = new Date(`${iso}T12:00:00`);
    if (isNaN(d)) return String(iso || "");
    const days = Math.round((d - new Date().setHours(12, 0, 0, 0)) / 86400000);
    return days >= 0 && days <= 6
      ? d.toLocaleDateString(...__tmDateArgs(this.hass, { weekday: "long" }))
      : d.toLocaleDateString(...__tmDateArgs(this.hass, { day: "numeric", month: "short" }));
  }

  async _claimReward(child, r) {
    if (this._busy) return;
    this._busy = `reward:${r.id}`;
    try {
      await this.hass.callService("taskmate", "claim_reward", { reward_id: r.id, child_id: child.id });
      this._rewardDlg = { kind: "sent", id: r.id };
      if (this.config.play_sounds !== false) this._playSound(this.config.default_sound || "coin");
    } catch (err) {
      this._rewardDlg = null;
      this._notify(this._errText(err) || String(err));
    } finally {
      this._busy = "";
      this.requestUpdate();
    }
  }

  async _bountyAction(b, run) {
    if (this._busy) return false;
    this._busy = `bounty:${b.id}`;
    try {
      await run();
      return true;
    } catch (err) {
      this._notify(this._errText(err) || String(err));
      return false;
    } finally {
      this._busy = "";
      this.requestUpdate();
    }
  }

  async _claimBounty(child, b) {
    const ok = await this._bountyAction(b, () =>
      this.hass.callService("taskmate", "claim_bounty", { bounty_id: b.id, child_id: child.id }));
    if (ok) this._bountyDlg = null;
  }

  _giveBackBounty(child, b) {
    return this._bountyAction(b, () =>
      this.hass.callService("taskmate", "give_back_bounty", { bounty_id: b.id, child_id: child.id }));
  }

  async _finishBounty(child, b) {
    if (b.require_photo) {
      this._bountyDlg = { kind: "photo", id: b.id };
      return;
    }
    const ok = await this._bountyAction(b, () =>
      this.hass.callService("taskmate", "complete_bounty", { bounty_id: b.id, child_id: child.id }));
    if (ok) this._bountyDone(b);
  }

  _undoBounty(b) {
    return this._bountyAction(b, () =>
      this.hass.callService("taskmate", "undo_chore", { completion_id: b.completion_id }));
  }

  /** The bounty goes to a grown-up: a sound, confetti, and a note saying so. */
  _bountyDone(b) {
    if (this.config.play_sounds !== false) this._playSound(this.config.default_sound || "coin");
    if (this.config.show_confetti !== false) this._spawnConfetti();
    this._bountyDlg = { kind: "yay", id: b.id };
  }

  /**
   * Opens the tablet's camera (or photo library). No `capture` attribute: a
   * wall-mounted tablet's rear camera faces the wall, so the child picks.
   */
  _pickBountyPhoto(child, b) {
    this._photoFor = { childId: String(child.id), bountyId: b.id };
    this._photoSince = Date.now();
    this._idle = 0;
    const input = this.renderRoot && this.renderRoot.querySelector("#km-photo");
    if (input) input.click();
  }

  _photoCancelled() {
    this._photoFor = null;
    this._photoSince = 0;
  }

  /** Shrink the photo, upload it, then complete — for the child who asked. */
  async _bountyPhotoPicked(e) {
    const file = e.target.files && e.target.files[0];
    e.target.value = "";
    const target = this._photoFor;
    this._photoCancelled();
    if (!file || !target || this._busy) return;
    // The kiosk may have gone back to the picker meanwhile: the completion
    // still counts for the child who took the photo, but only their own
    // screen shows the result.
    const here = () => this._screen === "child" && this._kid === target.childId;
    this._busy = `bounty:${target.bountyId}`;
    this._uploading = true;
    if (here()) this._bountyDlg = { kind: "photo", id: target.bountyId, uploading: true };
    try {
      const photoUrl = await this._upload(await this._shrink(file));
      await this.hass.callService("taskmate", "complete_bounty", {
        bounty_id: target.bountyId, child_id: target.childId, photo_url: photoUrl,
      });
      if (here()) this._bountyDone({ id: target.bountyId });
      this._idle = 0;
    } catch (err) {
      if (here()) {
        // A refusal the server explains (storage full, bounty taken, ...) in
        // the user's language; anything else keeps the generic wording.
        const error = err && err.translation_key ? this._errText(err) : this._t("child.photo_upload_failed");
        this._bountyDlg = { kind: "photo", id: target.bountyId, error };
      } else {
        this._notify(this._errText(err) || String(err));
      }
    } finally {
      this._busy = "";
      this._uploading = false;
      this.requestUpdate();
    }
  }

  _shrink(file) {
    return new Promise((resolve, reject) => {
      const url = URL.createObjectURL(file);
      const img = new Image();
      img.onload = () => {
        const max = 1280;
        let { width, height } = img;
        if (width > max || height > max) {
          const scale = Math.min(max / width, max / height);
          width = Math.round(width * scale);
          height = Math.round(height * scale);
        }
        const canvas = document.createElement("canvas");
        canvas.width = width;
        canvas.height = height;
        canvas.getContext("2d").drawImage(img, 0, 0, width, height);
        URL.revokeObjectURL(url);
        canvas.toBlob(blob => (blob ? resolve(blob) : reject(new Error("no blob"))), "image/jpeg", 0.8);
      };
      img.onerror = () => { URL.revokeObjectURL(url); reject(new Error("bad image")); };
      img.src = url;
    });
  }

  async _upload(blob) {
    // Bearer-authenticated POST, refreshing a stale access token once on 401 —
    // the same upload the bounty and child cards use.
    const post = () => {
      const token = this.hass?.auth?.data?.access_token;
      const fd = new FormData();
      fd.append("file", blob, "evidence.jpg");
      return fetch("/api/taskmate/photo", {
        method: "POST", headers: token ? { Authorization: `Bearer ${token}` } : {}, body: fd,
      });
    };
    if (this.hass?.auth?.expired && this.hass.auth.refreshAccessToken) {
      try { await this.hass.auth.refreshAccessToken(); } catch (_e) { /* retried below */ }
    }
    let resp = await post();
    if (resp.status === 401 && this.hass?.auth?.refreshAccessToken) {
      await this.hass.auth.refreshAccessToken();
      resp = await post();
    }
    if (!resp.ok) throw await this._uploadError(resp);
    const { photo_url: photoUrl } = await resp.json();
    if (!photoUrl) throw new Error("no photo_url");
    return photoUrl;
  }

  // ── Completion feedback (#1039) ──────────────────────────────────────────

  /** The child card's reward for a tap: the chore's sound, the child's own
   *  celebration (confetti unless they picked another), a popup. */
  _cheer(chore, child, won = false) {
    if (this.config.play_sounds !== false) {
      this._playSound(chore.completion_sound || this.config.default_sound || "coin");
    }
    if (this.config.show_confetti !== false) this._spawnConfetti(child);
    if (this.config.show_completion_popup !== false) {
      // A won race gets its own popup. With approval on, the child has the
      // slot but not the points yet, so it says so instead of "+10".
      this._popup = {
        points: this._pointsFor(chore),
        won: !!won,
        check: !!won && chore.requires_approval !== false,
      };
      clearTimeout(this._popupTimer);
      this._popupTimer = setTimeout(() => { this._popup = null; }, POPUP_MS);
    }
  }

  /** A first-come chore nobody has done yet today (for a set time: that
   *  time), so a tap that goes through is the first one: the child won. */
  _firstWin(chore) {
    if (chore.assignment_mode !== "first_come") return false;
    const base = String(chore._baseId || chore.id);
    const time = chore._setTime ? chore._setTime.id : null;
    return !(this._attrs().todays_completions || []).some(c => String(c.chore_id) === base
      && !c.bonus_subtask_id && (!time || !c.time_id || c.time_id === time));
  }

  /** Shared engine in taskmate-sounds.js; custom sounds (#856) resolve
   *  through the custom_sounds table the attr resolver merges in. */
  _playSound(name) {
    const engine = window.__taskmate_sounds;
    if (!engine) return;
    engine.play(name, this._attrs().custom_sounds || []);
  }

  /** The shared effect engine (taskmate-design.js), as on the child card:
   *  the child's own style, else the season's, else confetti. */
  _spawnConfetti(child = null) {
    const fx = window.__taskmate_fx;
    const own = child ? this._children().find(e => String(e.child.id) === String(child.id)) : null;
    this._fxTint = own && own.child.color ? own.tone : "";
    if (fx) {
      const burst = fx.spawn(fx.pick(child && child.celebration_style, this._season()));
      this._fxEffect = burst ? burst.effect : "confetti";
      this._confetti = burst ? burst.pieces : [];
    } else {
      this._fxEffect = "confetti";
      this._confetti = Array.from({ length: 50 }, () => ({
        x: Math.random() * 100,
        delay: Math.random() * 0.5,
        size: Math.random() * 8 + 6,
        round: Math.random() > 0.5,
      }));
    }
    clearTimeout(this._confettiTimer);
    this._confettiTimer = setTimeout(() => { this._confetti = []; }, CONFETTI_MS);
  }

  /** Straight back to the picker once a child finishes their last chore here. */
  _maybeCelebrate() {
    if (!this._armCelebrate || this._celebrating || this._screen !== "child") return;
    const entry = this._entry(this._kid);
    if (!entry) return;
    const { done, total } = this._progress(entry.child);
    if (!total || done < total) return;
    this._armCelebrate = false;
    this._celebrating = true;
    // The all-done overlay is the bigger party: it replaces the chore popup.
    clearTimeout(this._popupTimer);
    this._popup = null;
    clearTimeout(this._celebrateTimer);
    this._celebrateTimer = setTimeout(() => this._toPicker(), CELEBRATE_MS);
  }

  _tick() {
    const prevMinute = this._now.getMinutes();
    this._now = new Date();
    let dirty = this._now.getMinutes() !== prevMinute;
    if (this._checkBoost()) dirty = true;
    // A live boost's countdown ticks every second.
    if (!dirty && this._boosts().some(b => b.status === "active")) dirty = true;
    if (this._screen === "pin" && this._lockedUntil) {
      if (this._lockSeconds() === 0) this._lockedUntil = 0;
      dirty = true;
    }
    if (this._screen === "picker" && this._ambientMode() !== "off" && !this._ambient) {
      this._pickerIdle += 1;
      if (this._pickerIdle >= this._ambientAfter()) {
        this._ambient = true;
        this._slide = 0;
        dirty = true;
      }
    }
    if (this._ambient && this._now.getSeconds() % (AMBIENT_SLIDE_MS / 1000) === 0) {
      this._slide += 1;
      dirty = true;
    }
    if (this._queue.length && this._online()) this._flushQueue();
    if (this._screen !== "picker") {
      const photo = this._uploading || (this._photoSince && Date.now() - this._photoSince < PHOTO_GRACE_MS);
      // The first-time tour holds the timer: a child reading it isn't idle.
      if (!photo && !this._tourFor) this._idle += 1;
      if (this._idle >= this._timeout()) {
        this._resetToPicker();
      }
      dirty = true;
    }
    if (dirty) this.requestUpdate();
  }

  _toggleFullscreen() {
    if (typeof document === "undefined") return;
    if (document.fullscreenElement) document.exitFullscreen?.();
    else this.requestFullscreen?.()?.catch?.(() => {});
  }

  // ── Render ───────────────────────────────────────────────────────────────

  // ── Kid onboarding tour ──────────────────────────────────────────────────
  // The shared <taskmate-tour> (taskmate-tour.js) over the child screen,
  // once the face/PIN step is done. The kiosk has one layout, so one set of
  // anchors; no pre-reader variant (the kiosk has no picture mode).

  _tourAnchor(key) {
    const root = this.shadowRoot;
    if (!root) return null;
    const vis = (el) => (el && el.getClientRects && el.getClientRects().length ? el : null);
    const q = (sel) => root.querySelector(sel);
    const tile = (sel) => { const el = q(sel); return el && el.closest ? el.closest(".km-tile") : null; };
    switch (key) {
      case "hello": return vis(q(".km-head"));
      // Only a row with a live Done button: a missed, not-yet-open, queued
      // or done row has none, and then the step is skipped.
      case "tick": {
        for (const row of root.querySelectorAll(".km-row.todo:not(.km-bounty)")) {
          if (vis(row) && row.querySelector("button.km-done:not([disabled])")) return row;
        }
        return null;
      }
      case "points": return vis(q(".km-pts-pill"));
      case "streak": return vis(tile(".km-tile b.warm"));
      // The next-reward tile, not the badges tile (which reuses the row class).
      case "rewards": return vis(tile(".km-side > .km-tile > .km-reward-row"));
      default: return null;
    }
  }

  _renderTour(child, attrs) {
    const T = window.__taskmate_tour;
    if (!T || !child || !this.hass) return "";
    if (this._tourClosed && this._tourClosed[child.id]) return "";
    if (this._tourFor !== child.id) {
      const flag = T.syncFlag(this.hass, child);
      if (!T.shouldStart({ child, attrs, config: this.config, userId: this.hass.user && this.hass.user.id, localFlag: flag })) {
        return "";
      }
      this._tourFor = child.id;
    }
    const tour = attrs.tour || {};
    const d = window.__taskmate_design;
    const childId = child.id;
    return html`<taskmate-tour .opts=${{
      preReader: false,
      resolve: (k) => this._tourAnchor(k),
      t: (k, p) => this._t(k, p),
      params: { name: child.name, points_name: attrs.points_name || this._t("common.stars") },
      pointsIcon: attrs.points_icon || "mdi:star",
      speak: !!tour.speak,
      autoRead: false,
      design: (this.getAttribute && this.getAttribute("data-tm-design")) || "classic",
      dark: !!(d && d.isDark && d.isDark(this.hass, this)),
      // The completion popup, the all-done party, confetti and the bounty
      // and reward dialogs sit below the tour's layer: step aside while one is up.
      paused: !!(this._popup || this._celebrating || (this._confetti && this._confetti.length) || this._bountyDlg || this._rewardDlg),
      onSpeak: (k) => T.speak(this.hass, childId, k),
      onActivity: () => { this._idle = 0; },
      onFinish: (status, step) => this._finishTour(childId, status, step),
    }}></taskmate-tour>`;
  }

  _finishTour(childId, status, step) {
    const T = window.__taskmate_tour;
    // Once per child per tablet session, whatever the server says next.
    this._tourClosed = { ...(this._tourClosed || {}), [childId]: true };
    this._tourFor = null;
    this._idle = 0;
    if (T) {
      T.writeFlag(childId, status, step);
      T.mark(this.hass, childId, status, step);
    }
    this.requestUpdate();
  }

  _face(child, tone, size = "") {
    // The child's photo first (the shared face helper), then their avatar.
    const face = window.__taskmate_child_visual ? window.__taskmate_child_visual(child) : { kind: "none" };
    if (face.kind === "image") {
      return html`<div class="km-face ${size}" style="--kc:${tone}"><img src="${face.url}" alt=""></div>`;
    }
    const avatar = face.kind === "icon" ? face.icon : "";
    // The default avatar is a generic silhouette, so a child who never picked
    // one gets their initial instead — easier to tell apart on a picker.
    const icon = avatar.startsWith("mdi:") && avatar !== "mdi:account-circle";
    return html`<div class="km-face ${size}" style="--kc:${tone}">
      ${icon ? html`<ha-icon icon="${avatar}"></ha-icon>` : html`<span>${(window.__taskmate_initials ? window.__taskmate_initials(child.name) : Array.from(String(child.name || "?"))[0].toUpperCase())}</span>`}
    </div>`;
  }

  render() {
    if (!this.hass || !this.config) return html``;
    this._applyDesign();
    const attrs = this._attrs();
    const title = this.config.title || "TaskMate";
    const time = this._now.toLocaleTimeString(...__tmDateArgs(this.hass, { hour: "2-digit", minute: "2-digit" }, "time"));
    const date = this._now.toLocaleDateString(...__tmDateArgs(this.hass, { weekday: "long", day: "numeric", month: "long" }, "now"));
    const canFullscreen = typeof document !== "undefined" && document.fullscreenEnabled !== false;

    this._overlays = "";
    let body;
    // A child removed from the config mid-session falls back to the picker
    // (updated() then resets the state to match).
    const entry = this._kid ? this._entry(this._kid) : null;
    if (this._ambient && this._screen === "picker") body = this._renderAmbient(attrs);
    else if (this._screen === "pin" && entry) body = this._renderPin(entry);
    else if (this._screen === "child" && entry) body = this._renderChild(entry, attrs);
    else if (this._screen === "blocked" && entry) body = this._renderBlocked(entry);
    else body = this._renderPicker(attrs);

    return html`
      <ha-card class="km">
        <div class="km-cq">
        <div class="km-top">
          <ha-icon class="km-top-icon" icon="mdi:tablet-dashboard"></ha-icon>
          <span class="km-title">${title}</span>
          ${this._queue.length ? html`<span class="km-queue" role="status" title="${this._t("kiosk.queue_hint")}">
            <span aria-hidden="true">⏳</span>${this._t("kiosk.queue_waiting", { count: this._queue.length })}</span>` : ""}
          ${!this._online() ? html`<span class="km-queue offline" role="status"><span aria-hidden="true">📵</span>${this._t("kiosk.offline")}</span>` : ""}
          <span class="km-clock"><b>${time}</b>${date}</span>
          ${canFullscreen ? html`
            <button class="km-icon-btn" title="${this._fullscreen ? this._t("kiosk.exit_fullscreen") : this._t("kiosk.fullscreen")}"
                    aria-label="${this._fullscreen ? this._t("kiosk.exit_fullscreen") : this._t("kiosk.fullscreen")}"
                    @click=${() => this._toggleFullscreen()}>
              <ha-icon icon="${this._fullscreen ? "mdi:fullscreen-exit" : "mdi:fullscreen"}"></ha-icon>
            </button>` : ""}
        </div>
        ${this._renderBoostStrip()}
        <div class="km-main">${body}</div>
        ${this._screen === "child" && entry ? this._renderTour(entry.child, attrs) : ""}
        ${this._renderBoostTakeover(attrs)}
        ${this._showBounties() ? html`
          <input id="km-photo" type="file" accept="image/*" hidden
                 @change=${e => this._bountyPhotoPicked(e)} @cancel=${() => this._photoCancelled()}>` : ""}
        ${this._confetti.length ? html`
          <div class="km-confetti tm-fx tm-fx-${this._fxEffect || "confetti"}" aria-hidden="true">
            ${window.__taskmate_fx ? window.__taskmate_fx.render(html, { effect: this._fxEffect || "confetti", pieces: this._confetti },
              { tint: this._fxTint, label: this._t("child.fx_stamp") }) : ""}
          </div>` : ""}
        </div>
        ${this._overlays}
        ${this._renderRaffleReveal()}
      </ha-card>
    `;
  }

  _renderPicker(attrs) {
    const entries = this._children();
    const icon = attrs.points_icon || "mdi:star";
    const showProgress = this.config.show_picker_progress !== false;
    const showPoints = this.config.show_points !== false;
    if (!entries.length) {
      return html`<div class="km-empty"><ha-icon icon="mdi:account-group"></ha-icon><p>${this._t("kiosk.no_children")}</p></div>`;
    }
    return html`
      <div class="km-picker">
        <h1>${this._t("kiosk.who")}</h1>
        <div class="km-sub">${this._t("kiosk.tap_face")}</div>
        <div class="km-kids">
          ${entries.map(entry => {
            const { child, tone } = entry;
            const blocked = !this._canAct(child.id);
            const { done, total, phoneRows } = this._progress(child);
            const all = total > 0 && done === total;
            const none = phoneRows.length ? this._t("kiosk.nothing_here") : this._t("kiosk.nothing_today");
            return html`
              <button class="km-kid ${all ? "all-done" : ""} ${blocked ? "blocked" : ""}" style="--kc:${tone}"
                      data-kid="${child.id}" ?disabled=${!this._status} @click=${() => this._openKid(entry)}>
                <div class="km-face-wrap">
                  ${this._face(child, tone)}
                  ${this._needsPin(entry) ? html`<span class="km-lock"><ha-icon icon="mdi:lock"></ha-icon></span>` : ""}
                </div>
                <div class="km-name">${child.name}</div>
                ${blocked
                  ? html`<div class="km-kid-note">${this._t("kiosk.ask_grownup")}</div>`
                  : showProgress ? html`
                    <div class="km-prog">
                      <div class="km-bar"><i style="width:${total ? Math.round((done / total) * 100) : 0}%"></i></div>
                      <small>${!total ? none : all ? this._t("kiosk.all_done_short") : _ltrNums(this._t("kiosk.progress", { done, total }))}</small>
                    </div>` : ""}
                ${showPoints ? html`<div class="km-pts"><ha-icon icon="${icon}"></ha-icon> ${__tmNum(this.hass, child.points ?? 0)}</div>` : ""}
              </button>`;
          })}
        </div>
        ${this._statusError ? html`<div class="km-error">${this._statusError}</div>` : ""}
      </div>
    `;
  }

  _renderPin(entry) {
    const { child, tone } = entry;
    const locked = this._lockSeconds();
    const shake = this._shake;
    this._shake = false;
    const disabled = locked > 0 || this._busy === "pin";
    return html`
      <div class="km-pin" style="--kc:${tone}">
        <button class="km-ghost km-pin-back" @click=${() => this._toPicker()}>
          <ha-icon class="tm-rtl-flip" icon="mdi:chevron-left"></ha-icon> ${this._t("kiosk.back")}
        </button>
        <div class="km-pin-left">
          ${this._face(child, tone, "big")}
          <h2>${this._t("kiosk.hi", { name: child.name })}</h2>
          <p>${this._t("kiosk.enter_pin")}</p>
          <div class="km-dots ${shake ? "shake" : ""}">
            ${Array.from({ length: PIN_LENGTH }, (_, i) => html`<i class="${i < this._pin.length ? "on" : ""}"></i>`)}
          </div>
          <div class="km-pin-err" role="alert">${locked > 0 ? this._t("kiosk.pin_locked", { seconds: locked }) : this._pinError}</div>
        </div>
        <div class="km-pad">
          ${[1, 2, 3, 4, 5, 6, 7, 8, 9].map(n => html`
            <button class="km-key" ?disabled=${disabled} @click=${() => this._pressDigit(n)}>${n}</button>`)}
          <button class="km-key fn" @click=${() => this._toPicker()}>${this._t("kiosk.cancel")}</button>
          <button class="km-key" ?disabled=${disabled} @click=${() => this._pressDigit(0)}>0</button>
          <button class="km-key fn" aria-label="${this._t("kiosk.delete_digit")}" ?disabled=${disabled}
                  @click=${() => this._deleteDigit()}><ha-icon class="tm-rtl-flip" icon="mdi:backspace-outline"></ha-icon></button>
        </div>
      </div>
    `;
  }

  _renderBlocked(entry) {
    const { child, tone } = entry;
    return html`
      <div class="km-blocked" style="--kc:${tone}">
        ${this._face(child, tone, "big")}
        <h2>${this._t("kiosk.blocked_title", { name: child.name })}</h2>
        <p>${this._t("kiosk.blocked_body", { name: child.name })}</p>
        <button class="km-primary" @click=${() => this._toPicker()}>
          <ha-icon class="tm-rtl-flip" icon="mdi:chevron-left"></ha-icon> ${this._t("kiosk.back")}
        </button>
      </div>
    `;
  }

  _renderChild(entry, attrs) {
    const { child, tone } = entry;
    const icon = attrs.points_icon || "mdi:star";
    const { done, total, rows, phoneRows } = this._progress(child);
    const all = total > 0 && done === total;
    const timeout = this._timeout();
    const left = Math.max(0, timeout - this._idle);
    const showPoints = this.config.show_points !== false;
    const showStreak = this.config.show_streak !== false;
    const showReward = this.config.show_reward_progress !== false;
    const warn = this.config.warn_before_return !== false && left <= WARN_SECONDS && left > 0 && !this._celebrating && !this._popup;
    const earnedToday = (attrs.todays_completions || [])
      .filter(c => String(c.child_id) === String(child.id))
      .reduce((sum, c) => sum + (Number(c.points) || 0), 0);
    const next = showReward ? this._nextReward(child) : null;
    const levelPct = child.level_target ? Math.min(100, Math.round(((child.level_progress || 0) / child.level_target) * 100)) : 0;

    const season = this._season();
    // Popups and dialogs are drawn outside the container-query wrapper
    // (see render()), so position: fixed pins them to the screen.
    this._overlays = html`
        ${this._showBounties() ? this._renderBountyDialog(child) : ""}
        ${this._showRewards() ? this._renderRewardDialog(child, icon) : ""}
        ${warn ? html`
          <div class="km-idle">
            <div class="km-idle-n" style="--p:${left / WARN_SECONDS}"><span>${left}</span></div>
            <h2>${this._t("kiosk.still_there", { name: child.name })}</h2>
            <p>${this._t("kiosk.going_back")}</p>
            <button class="km-primary" @click=${() => { this._idle = 0; this.requestUpdate(); }}>
              <ha-icon icon="mdi:hand-wave"></ha-icon> ${this._t("kiosk.still_here")}
            </button>
          </div>` : ""}
        ${this._popup && !this._celebrating ? html`
          <div class="km-idle km-pop" role="status" @click=${() => { this._popup = null; }}>
            ${this._popup.won ? html`
            <div class="km-pop-card km-pop-won">
              <div class="km-pop-medal" aria-hidden="true"><ha-icon icon="mdi:medal"></ha-icon></div>
              <h2>${this._t("kiosk.win_title")}</h2>
              <p>${this._t(this._popup.check ? "kiosk.win_check" : "kiosk.win_message")}</p>
              ${showPoints && !this._popup.check ? html`<div class="km-pop-pts"><ha-icon icon="${icon}"></ha-icon> +${__tmNum(this.hass, this._popup.points)}</div>` : ""}
            </div>` : html`
            <div class="km-pop-card">
              <div class="km-pop-stars">🌟🌟🌟</div>
              <h2>${this._t("child.celebration_title")}</h2>
              <p>${this._t("child.celebration_message")}</p>
              ${showPoints ? html`<div class="km-pop-pts"><ha-icon icon="${icon}"></ha-icon> +${__tmNum(this.hass, this._popup.points)}</div>` : ""}
            </div>`}
          </div>` : ""}
        ${this._celebrating ? html`
          <div class="km-idle km-party">
            <div class="km-cheer">🎉</div>
            <h2>${this._t("kiosk.all_done", { name: child.name })}</h2>
          </div>` : ""}
    `;
    return html`
      <div class="km-child" style="--kc:${tone}">
        <div class="km-head" style="${season ? `background:${season.grad}` : ""}${this._bandInk(season ? season.grad : tone)}">
          ${this._headAvatar(child, tone, season)}
          <div class="km-grow">
            <div class="km-head-name">${child.name}</div>
            ${showPoints && child.level ? html`
              <div class="km-level">
                <span class="km-level-badge">${this._t("child.level_label", { level: child.level })}</span>
                <span class="km-level-track"><i style="width:${levelPct}%"></i></span>
              </div>` : ""}
          </div>
          ${showPoints ? html`<div class="km-pts-pill">${season ? html`<span aria-hidden="true">${season.emoji}</span>` : html`<ha-icon icon="${icon}"></ha-icon>`} ${__tmNum(this.hass, child.points ?? 0)}</div>` : ""}
          <button class="km-switch" @click=${() => this._toPicker()}>
            <span>${this._t("kiosk.switch", { name: child.name })}</span>
            <span class="km-ring" style="--p:${left / timeout}"><span>${left}</span></span>
          </button>
        </div>

        <div class="km-body">
          <div class="km-list">
            <h3><ha-icon icon="mdi:calendar-check"></ha-icon> ${this._t("kiosk.todays_chores")}</h3>
            ${this._renderCombo(child, attrs)}
            ${all ? html`<div class="km-celebrate"><ha-icon icon="mdi:trophy"></ha-icon> ${this._t("kiosk.all_done", { name: child.name })}</div>` : ""}
            ${!total ? html`<div class="km-none">${phoneRows.length || rows.length ? this._t("kiosk.nothing_here") : this._t("kiosk.nothing_today")}</div>` : ""}
            ${rows.map(row => this._renderRow(child, row, icon))}
            ${phoneRows.length ? html`
              <div class="km-phone-group">
                <h3><ha-icon icon="mdi:cellphone"></ha-icon> ${this._t("kiosk.phone_group")}</h3>
                ${phoneRows.map(row => this._renderRow(child, row, icon))}
              </div>` : ""}
            ${this._showBounties() ? this._renderBounties(child, icon) : ""}
            ${this._showRewards() ? this._renderRewards(child, icon) : ""}
          </div>
          <div class="km-side">
            <div class="km-tile km-center">
              <h3>${this._t("kiosk.today")}</h3>
              <div class="km-big-ring" style="--p:${total ? done / total : 0}">
                <div><b>${done}/${total}</b><small>${this._t("kiosk.chores_done")}</small></div>
              </div>
            </div>
            ${showPoints || showStreak ? html`
              <div class="km-stat2">
                ${showPoints ? html`<div class="km-tile"><b class="gold"><ha-icon icon="${icon}"></ha-icon> +${__tmNum(this.hass, earnedToday)}</b><small>${this._t("kiosk.earned_today")}</small></div>` : ""}
                ${showStreak ? html`<div class="km-tile"><b class="warm"><ha-icon icon="mdi:fire"></ha-icon> ${child.current_streak || 0}</b><small>${this._t("kiosk.day_streak")}</small></div>` : ""}
              </div>` : ""}
            ${next ? html`
              <div class="km-tile">
                <div class="km-reward-row">
                  <ha-icon icon="${next.reward.icon || "mdi:gift"}"></ha-icon>
                  <b class="km-grow">${next.reward.name}</b>
                  <span class="km-dim">${_ltrRatio(__tmNum(this.hass, next.have), __tmNum(this.hass, next.cost))}</span>
                </div>
                <div class="km-bar"><i style="width:${Math.min(100, Math.round((next.have / next.cost) * 100))}%"></i></div>
                <div class="km-dim km-small">${this._t("kiosk.to_go", { points: __tmNum(this.hass, next.cost - next.have) })}</div>
              </div>` : ""}
            ${this._adventTile(child, attrs)}
            ${this._badgesTile(child)}
            ${this._petTile(child)}
          </div>
        </div>

      </div>
    `;
  }

  /**
   * Handover note: what the child who last did a shared chore left for
   * whoever has it now. Shown while the chore is still this child's to do,
   * never to the child who wrote it. The tablet only shows notes; writing
   * one is done on the child's own card. Drawn as a Lit text binding, so the
   * note is always plain text.
   */
  _renderHandoverNote(child, row) {
    const chore = row.chore;
    const note = chore && chore.handover === true ? chore.handover_note : null;
    if (!note || typeof note.text !== "string" || !note.text.trim()) return "";
    if (!["todo", "elsewhere", "later"].includes(row.state) || String(note.from) === String(child.id)) return "";
    const author = (this._attrs().children || []).find(c => String(c.id) === String(note.from));
    if (!author) return "";
    return html`<div class="km-row-handover" role="note">📝 ${this._t("child.handover_from", { name: author.name || "", note: Array.from(note.text).slice(0, 140).join("") })}</div>`;
  }

  _renderRow(child, row, icon) {
    const { chore, state, completion, team } = row;
    const visual = window.__taskmate_chore_visual ? window.__taskmate_chore_visual(chore) : { kind: "none" };
    const undoable = (state === "done" || state === "wait") ? this._undoable(completion) : null;
    const dimMissed = this._dimMissed(row);
    const needsCheck = state === "todo" && !dimMissed && chore.requires_approval !== false;
    const upForGrabs = this._upForGrabs(row);
    const grabsLeft = upForGrabs ? this._grabsLeft(chore, child.id) : null;
    // As on the child card: a set time is flagged only while it is owed now
    // or already missed; a done or waiting time, or one to come, is not.
    const stState = row.setTime ? row.setTime.entry.state : null;
    const mandatory = chore.mandatory === true && (!row.setTime || stState === "now" || stState === "missed");
    // Early-bird bonus: while it can still be had. The tag goes when its
    // time passes (the card re-renders on the minute) or the chore is ticked.
    const earlyBird = (state === "todo" || state === "elsewhere") && !dimMissed && !completion && !row.setTime
      ? __tmEarlyBird(this.hass, chore, this._now) : null;
    // Green bonus: on the same rows, only while the green window is open.
    const greenBonus = (state === "todo" || state === "elsewhere") && !dimMissed && !completion && !row.setTime
      ? __tmGreenBonus(this._attrs(), chore) : 0;
    let action;
    if (dimMissed) {
      action = html`<div class="km-done is-elsewhere"><ha-icon icon="mdi:clock-alert-outline"></ha-icon><span>${this._t("kiosk.missed")}</span></div>`;
    } else if (state === "todo" && this._queued(child.id, chore.id)) {
      // Tapped while offline: kept on the tablet until the connection is back.
      // Emoji, not ha-icon: icons load from the server, which is out of reach.
      action = html`<div class="km-done is-wait"><span aria-hidden="true">⏳</span><span>${this._t("kiosk.queued_row")}</span></div>`;
    } else if (state === "todo") {
      action = html`<button class="km-done" ?disabled=${!!this._busy} @click=${() => this._complete(child, chore)}>
        <ha-icon icon="mdi:check-bold"></ha-icon> ${this._t("child.done")}</button>`;
    } else if (state === "later" && row.opensAt) {
      action = html`<div class="km-done is-elsewhere"><ha-icon icon="mdi:lock-clock"></ha-icon><span>${this._t("child.chore_locked_until", { time: window.__taskmate_dates && window.__taskmate_dates.clock ? window.__taskmate_dates.clock(this.hass, row.opensAt) : row.opensAt })}</span></div>`;
    } else if (state === "later") {
      action = html`<div class="km-done is-elsewhere"><ha-icon icon="mdi:lock-clock"></ha-icon><span>${this._t("child.set_time_opens", { time: __tmClock(this.hass, row.setTime.entry.opens) })}</span></div>`;
    } else if (state === "done") {
      action = html`<div class="km-done is-done"><ha-icon icon="mdi:check-bold"></ha-icon> ${this._t("child.done")}</div>`;
    } else if (state === "wait") {
      action = html`<div class="km-done is-wait"><ha-icon icon="mdi:timer-sand"></ha-icon><span>${this._t("kiosk.waiting")}</span></div>`;
    } else if (state === "taken") {
      const taker = (this._attrs().children || []).find(c => String(c.id) === row.taker);
      const text = taker && taker.name ? this._t("kiosk.taken_by", { name: taker.name }) : this._t("kiosk.taken_by_grownup");
      action = html`<div class="km-done is-elsewhere"><ha-icon icon="mdi:flag-checkered"></ha-icon><span>${text}</span></div>`;
    } else if (state === "team") {
      action = html`<div class="km-done is-wait"><ha-icon icon="mdi:account-group"></ha-icon><span>${this._t("kiosk.team_waiting", { joined: team.joined, size: team.size })}</span></div>`;
    } else {
      action = html`<div class="km-done is-elsewhere"><ha-icon icon="mdi:cellphone"></ha-icon><span>${this._t("kiosk.do_on_phone")}</span></div>`;
    }
    return html`
      <div class="km-row ${dimMissed ? "missed" : state}${upForGrabs ? " grab" : ""}${mandatory ? " mandatory" : ""}${this._scanned(chore) ? " tm-scanned" : ""}">
        <div class="km-row-icon">
          ${visual.kind === "image"
            ? html`<img src="${visual.url}" alt="" loading="lazy">`
            : html`<ha-icon icon="${visual.kind === "icon" ? visual.icon : "mdi:checkbox-marked-circle-outline"}"></ha-icon>`}
        </div>
        <div class="km-row-body">
          <div class="km-row-name">${chore.name}</div>
          ${this._showDescription() && chore.description ? html`<div class="km-row-desc">${chore.description}</div>` : ""}
          ${this._renderHandoverNote(child, row)}
          ${row.setTime && this._setTimeLayout() === "rows" ? html`<div class="km-st-sub">🕑 <b>${row.setTime.entry.time.name || __tmClock(this.hass, row.setTime.entry.opens)}</b>
            <span>${_ltrNums(this._t("child.set_time_of", { n: row.setTime.all.indexOf(row.setTime.entry) + 1, total: __tmNum(this.hass, row.setTime.all.length) }))}</span></div>` : ""}
          ${row.setTime && this._setTimeLayout() === "pills" ? this._renderSetTimePills(child, row) : ""}
          <div class="km-row-meta">
            ${mandatory ? html`<span class="km-tag km-mandatory-tag"><ha-icon icon="mdi:alert"></ha-icon>${this._t("child.mandatory")}</span>` : ""}
            <span class="km-row-pts"><ha-icon icon="${icon}"></ha-icon> ${__tmNum(this.hass, this._pointsFor(chore, child.id))}</span>
            ${this._boostMult(chore, child.id) ? html`<span class="km-boost-x">×${this._fmtMult(this._boostMult(chore, child.id))}</span>` : ""}
            ${earlyBird ? html`<span class="km-tag km-early-bird-tag">🐦 ${_ltrNums(this._t("child.early_bird_tag", { points: __tmNum(this.hass, earlyBird.points), time: __tmClock(this.hass, earlyBird.time) })
              + (earlyBird.minsLeft <= 60 ? ` · ${this._t("child.deadline_minutes", { mins: earlyBird.minsLeft })}` : ""))}</span>` : ""}
            ${greenBonus ? html`<span class="km-tag km-green-bonus-tag" title="${this._t("child.green_bonus_title", { points: __tmNum(this.hass, greenBonus) })}">🌱 ${_ltrNums(this._t("child.green_bonus_tag", { points: __tmNum(this.hass, greenBonus) }))}</span>` : ""}
            ${upForGrabs ? html`<span class="km-tag km-grab-tag"><ha-icon icon="mdi:hand-back-right"></ha-icon>${this._t("kiosk.up_for_grabs")}${grabsLeft !== null
              ? html`<span class="km-grab-left">${_ltrNums(this._tn("kiosk.left_today", grabsLeft, { count: __tmNum(this.hass, grabsLeft) }))}</span>` : ""}</span>` : ""}
            ${needsCheck ? html`<span class="km-tag"><ha-icon icon="mdi:account-check-outline"></ha-icon>${this._t("kiosk.needs_check")}</span>` : ""}
            ${undoable ? html`<button class="km-undo" ?disabled=${!!this._busy}
                                      aria-label="${this._t("child.undo_named", { name: chore.name })}"
                                      @click=${() => this._undo(undoable)}>
                                <ha-icon class="tm-rtl-flip" icon="mdi:undo-variant"></ha-icon> ${this._t("kiosk.undo")}</button>` : ""}
          </div>
        </div>
        ${action}
      </div>
    `;
  }

  _setTimeLayout() {
    return window.__taskmate_set_times ? window.__taskmate_set_times.layout(this._attrs(), this.config) : "rows";
  }

  /** One pill per set time; an open one can be tapped from here too. */
  _renderSetTimePills(child, row) {
    const { all } = row.setTime;
    const base = row.chore;
    return html`<div class="km-st-pills">${all.map(e => {
      const open = e.state === "now" && !row.phone;
      const v = Object.assign({}, base, { id: `${base._baseId}@${e.time.id}`, _setTime: e.time, points: Number(e.time.points) || 0 });
      return html`<button type="button" class="km-st-pill st-${e.state}" ?disabled=${!open || !!this._busy}
          @click=${() => open && this._complete(child, v)}>
        <span class="km-st-dot">${e.state === "done" ? "✓" : e.state === "pending" ? "…" : e.state === "missed" ? "✕" : ""}</span>
        ${e.time.name || __tmClock(this.hass, e.opens)}${e.state === "later" ? html` <small>${__tmClock(this.hass, e.opens)}</small>` : ""}
      </button>`;
    })}</div>`;
  }

  _renderBounties(child, icon) {
    const list = this._bountiesFor(child);
    if (!list.length) return "";
    const me = String(child.id);
    const now = Date.now();
    const holding = list.some(b => b.status === "claimed" && String(b.claimed_by) === me);
    return html`
      <div class="km-bounty-group">
        <h3><ha-icon icon="mdi:flag-outline"></ha-icon> ${this._t("bounty.title")}</h3>
        ${list.map(b => this._renderBountyRow(child, b, me, now, holding, icon))}
      </div>
    `;
  }

  _renderBountyRow(child, b, me, now, holding, icon) {
    const mine = String(b.claimed_by || "") === me;
    const busy = !!this._busy;
    const live = b.status === "open" || b.status === "claimed";
    const expLeft = live && b.expires_at ? this._msUntil(b.expires_at, now) : null;
    const sibling = (this._attrs().children || []).find(c => String(c.id) === String(b.claimed_by))?.name || "?";
    const box = (cls, mdi, text) =>
      html`<div class="km-done ${cls}"><ha-icon icon="${mdi}"></ha-icon><span>${text}</span></div>`;
    let state = b.status;
    let action;
    let extra = "";
    if (b.status === "open") {
      action = html`<button class="km-done km-claim" ?disabled=${busy || holding}
                            @click=${() => { this._bountyDlg = { kind: "claim", id: b.id }; }}>
        <ha-icon icon="mdi:hand-back-right-outline"></ha-icon> ${this._t("bounty.claim")}</button>`;
      extra = html`<span class="km-dim">${holding ? this._t("bounty.finish_first") : this._t("bounty.claim_hint", { hours: b.claim_hours })}</span>`;
    } else if (b.status === "claimed" && mine) {
      state = "mine";
      action = html`<button class="km-done" ?disabled=${busy} @click=${() => this._finishBounty(child, b)}>
        <ha-icon icon="${b.require_photo ? "mdi:camera" : "mdi:check-bold"}"></ha-icon> ${this._t("bounty.done")}</button>`;
      extra = html`
        <span class="km-claim-left"><ha-icon icon="mdi:timer-sand"></ha-icon> ${this._t("bounty.claimed_by_you", { time: this._fmtDur(this._msUntil(b.claim_until, now) ?? 0) })}</span>
        <button class="km-undo" ?disabled=${busy} @click=${() => this._giveBackBounty(child, b)}>${this._t("bounty.give_back")}</button>`;
    } else if (b.status === "claimed") {
      state = "locked";
      action = box("is-elsewhere", "mdi:account-clock", this._t("bounty.sibling_on_it", { name: sibling }));
      extra = html`<span class="km-dim">${this._t("bounty.sibling_back_in", { time: this._fmtDur(this._msUntil(b.claim_until, now) ?? 0) })}</span>`;
    } else if (b.status === "pending" && mine) {
      state = "wait";
      action = box("is-wait", "mdi:timer-sand", this._t("kiosk.waiting"));
      if (b.undo && b.completion_id) {
        extra = html`<button class="km-undo" ?disabled=${busy} aria-label="${this._t("child.undo_named", { name: b.title })}"
                             @click=${() => this._undoBounty(b)}>
          <ha-icon class="tm-rtl-flip" icon="mdi:undo-variant"></ha-icon> ${this._t("kiosk.undo")}</button>`;
      }
    } else if (b.status === "pending") {
      state = "locked";
      action = box("is-elsewhere", "mdi:account-clock", this._t("bounty.sibling_checking", { name: sibling }));
    } else {
      state = "done";
      action = box("is-done", "mdi:check-bold", this._t("bounty.you_earned", { points: __tmNum(this.hass, b.points_awarded ?? b.points), pointsName: this._pointsName() }));
    }
    return html`
      <div class="km-row km-bounty ${state}" data-bounty="${b.id}">
        <div class="km-row-icon"><ha-icon icon="${b.icon || "mdi:flag-outline"}"></ha-icon></div>
        <div class="km-row-body">
          <div class="km-row-name">${b.title}</div>
          ${b.description ? html`<div class="km-row-desc">${b.description}</div>` : ""}
          <div class="km-row-meta">
            <span class="km-row-pts"><ha-icon icon="${icon}"></ha-icon> ${__tmNum(this.hass, b.points)}</span>
            ${expLeft !== null ? html`<span class="km-tag"><ha-icon icon="mdi:clock-outline"></ha-icon> ${this._t("bounty.left", { time: this._fmtDur(expLeft) })}</span>` : ""}
            ${b.require_photo ? html`<span class="km-tag"><ha-icon icon="mdi:camera-outline"></ha-icon> ${this._t("bounty.photo_tag")}</span>` : ""}
            ${extra}
          </div>
        </div>
        ${action}
      </div>
    `;
  }

  _renderRewards(child, icon) {
    const list = this._rewardsFor(child);
    if (!list.length) return "";
    return html`
      <div class="km-reward-group">
        <h3><ha-icon icon="mdi:gift-outline"></ha-icon> ${this._t("kiosk.rewards_title")}</h3>
        ${list.map(item => this._renderRewardRow(child, item, icon))}
      </div>
    `;
  }

  _renderRewardRow(child, item, icon) {
    const { reward: r, cost, state, again } = item;
    const pic = typeof r.image_url === "string" && r.image_url.startsWith("/api/taskmate/image/") ? r.image_url : "";
    const box = (cls, ic, text) => html`<div class="km-done ${cls}"><ha-icon icon="${ic}"></ha-icon><span>${text}</span></div>`;
    let action;
    if (state === "claim") {
      action = html`<button class="km-done km-reward-claim" ?disabled=${!!this._busy}
                            @click=${() => { this._rewardDlg = { kind: "confirm", id: r.id }; }}>
        <ha-icon icon="mdi:gift"></ha-icon> ${this._t("kiosk.reward_claim")}</button>`;
    } else if (state === "wait") {
      action = box("is-wait", "mdi:timer-sand", this._t("kiosk.waiting"));
    } else if (state === "limit") {
      action = box("is-elsewhere", "mdi:calendar-clock", this._t("kiosk.reward_again", { day: this._dayLabel(again) }));
    } else if (state === "locked") {
      action = box("is-elsewhere", "mdi:lock-clock", this._t("kiosk.reward_locked"));
    } else {
      const have = Math.max(0, this._spendable(child));
      action = html`<div class="km-done is-elsewhere km-reward-save">
        <span>${this._t("kiosk.to_go", { points: __tmNum(this.hass, cost - have) })}</span>
        <span class="km-bar"><i style="width:${cost > 0 ? Math.min(100, Math.round((have / cost) * 100)) : 0}%"></i></span>
      </div>`;
    }
    return html`
      <div class="km-row km-reward ${state}" data-reward="${r.id}">
        <div class="km-row-icon">
          ${pic ? html`<img src="${pic}" alt="" loading="lazy">` : html`<ha-icon icon="${r.icon || "mdi:gift"}"></ha-icon>`}
        </div>
        <div class="km-row-body">
          <div class="km-row-name">${r.name}</div>
          <div class="km-row-meta">
            <span class="km-row-pts"><ha-icon icon="${icon}"></ha-icon> ${__tmNum(this.hass, cost)}</span>
          </div>
        </div>
        ${action}
      </div>
    `;
  }

  _renderRewardDialog(child, icon) {
    const d = this._rewardDlg;
    if (!d) return "";
    const item = this._rewardsFor(child).find(x => x.reward.id === d.id);
    if (!item) return "";
    const r = item.reward;
    const close = () => { this._rewardDlg = null; };
    const points = __tmNum(this.hass, item.cost);
    const pointsName = this._pointsName();
    let inner;
    if (d.kind === "confirm") {
      inner = html`
        <div class="km-bdlg-ic"><ha-icon icon="${r.icon || "mdi:gift"}"></ha-icon></div>
        <h2>${this._t("kiosk.reward_confirm_title", { name: r.name })}</h2>
        <p>${this._t("kiosk.reward_confirm_body", { points, pointsName })}</p>
        <div class="km-bdlg-acts">
          <button class="km-ghost" @click=${close}>${this._t("bounty.not_now")}</button>
          <button class="km-primary" ?disabled=${!!this._busy || item.state !== "claim"} @click=${() => this._claimReward(child, r)}>
            <ha-icon icon="${icon}"></ha-icon> ${this._t("kiosk.reward_confirm_btn", { points, pointsName })}</button>
        </div>`;
    } else {
      inner = html`
        <div class="km-bdlg-ic good"><ha-icon icon="mdi:check-bold"></ha-icon></div>
        <h2>${this._t("kiosk.reward_sent_title")}</h2>
        <p>${this._t("kiosk.reward_sent_body", { name: r.name })}</p>
        <div class="km-bdlg-acts"><button class="km-primary" @click=${close}>${this._t("bounty.ok")}</button></div>`;
    }
    return html`
      <div class="km-idle km-bdlg" role="dialog" aria-modal="true" @click=${e => { if (e.target === e.currentTarget) close(); }}>
        <div class="km-bdlg-card">${inner}</div>
      </div>
    `;
  }

  _renderBountyDialog(child) {
    const d = this._bountyDlg;
    if (!d) return "";
    const b = this._bountiesFor(child).find(x => x.id === d.id);
    if (!b) return "";
    const close = () => { if (!d.uploading) this._bountyDlg = null; };
    const pointsName = this._pointsName();
    let inner;
    if (d.kind === "claim") {
      inner = html`
        <div class="km-bdlg-ic"><ha-icon icon="${b.icon || "mdi:flag-outline"}"></ha-icon></div>
        <h2>${this._t("bounty.claim_title", { title: b.title })}</h2>
        <p>${this._t(Number(b.claim_hours) === 1 ? "bounty.claim_body_one" : "bounty.claim_body", { hours: b.claim_hours })}</p>
        <div class="km-bdlg-acts">
          <button class="km-ghost" @click=${close}>${this._t("bounty.not_now")}</button>
          <button class="km-primary" ?disabled=${!!this._busy} @click=${() => this._claimBounty(child, b)}>
            ${this._t("bounty.claim_it", { points: __tmNum(this.hass, b.points), pointsName })}</button>
        </div>`;
    } else if (d.kind === "photo") {
      inner = html`
        <div class="km-bdlg-ic"><ha-icon icon="mdi:camera-outline"></ha-icon></div>
        <h2>${this._t("bounty.photo_title")}</h2>
        <p>${this._t("bounty.photo_body", { title: b.title })}</p>
        ${d.error ? html`<p class="km-error" role="alert">${d.error}</p>` : ""}
        <div class="km-bdlg-acts">
          <button class="km-ghost" ?disabled=${!!d.uploading} @click=${close}>${this._t("bounty.cancel")}</button>
          <button class="km-primary" ?disabled=${!!d.uploading || !!this._busy} @click=${() => this._pickBountyPhoto(child, b)}>
            <ha-icon icon="mdi:camera"></ha-icon> ${d.uploading ? this._t("bounty.uploading") : this._t("bounty.take_photo")}</button>
        </div>`;
    } else {
      inner = html`
        <div class="km-bdlg-ic good"><ha-icon icon="mdi:check-bold"></ha-icon></div>
        <h2>${this._t("bounty.yay_title")}</h2>
        <p>${this._t("bounty.yay_body", { title: b.title, points: __tmNum(this.hass, b.points), pointsName })}</p>
        <div class="km-bdlg-acts"><button class="km-primary" @click=${close}>${this._t("bounty.ok")}</button></div>`;
    }
    return html`
      <div class="km-idle km-bdlg" role="dialog" aria-modal="true" @click=${e => { if (e.target === e.currentTarget) close(); }}>
        <div class="km-bdlg-card">${inner}</div>
      </div>
    `;
  }

  static get styles() {
    // Layout classes carry a km- prefix: the shared design kit defines its own
    // .btn and .bar, and its :host([data-tm-design=...]) rules would outrank
    // bare class names here.
    const base = css`
      /* #9b59b6 is DEFAULT_HEADER (a css tag cannot interpolate a plain string). */
      :host { display: block; --km-header: var(--tmd-accent, #9b59b6); }
      :host(:fullscreen) { background: var(--tmd-bg, var(--primary-background-color, #111)); }
      :host(:fullscreen) ha-card { height: 100vh; min-height: 100vh; border-radius: 0; }
      /* Full screen fixes the card's height, so the content scrolls inside it
         (#1278). Two columns: the chore list and the side column each scroll
         in one row capped at the space left under the banners. One column
         (container query below): the whole body scrolls as one page. Other
         screens (picker, PIN) scroll in .km-main instead of being cut off. */
      :host(:fullscreen) .km-main { overflow-y: auto; overscroll-behavior: contain; }
      :host(:fullscreen) .km-body { grid-template-rows: minmax(0, 1fr); }
      :host(:fullscreen) .km-side { min-height: 0; overflow-y: auto; overscroll-behavior: contain; }
      .km-queue { display: inline-flex; align-items: center; gap: 6px; padding: 6px 12px; border-radius: 999px; font-weight: 700; font-size: .9rem;
        background: rgba(255,255,255,.22); white-space: nowrap; }
      .km-queue.offline { background: rgba(0,0,0,.25); }
      .km-queue ha-icon { --mdc-icon-size: 18px; }
      .km-amb { display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 28px; min-height: 60vh; padding: 24px; cursor: pointer; }
      .km-amb-clock { display: flex; flex-direction: column; align-items: center; }
      .km-amb-clock b { font-size: clamp(3rem, 9vw, 6.5rem); font-weight: 800; line-height: 1; letter-spacing: -.02em; }
      .km-amb-clock span { font-size: 1.3rem; color: var(--tmd-dim, var(--secondary-text-color)); }
      .km-amb-kids { display: flex; gap: 28px; flex-wrap: wrap; justify-content: center; }
      .km-amb-kid { display: flex; flex-direction: column; align-items: center; gap: 6px; min-width: 150px; }
      .km-amb-ring { padding: 8px; border-radius: 50%; background: conic-gradient(var(--kc) calc(var(--p) * 1%), var(--tmd-surface-2, rgba(127,127,127,.18)) 0); }
      .km-amb-ring .km-face { border: 6px solid var(--tmd-surface, var(--card-background-color, #fff)); }
      .km-amb-sub { color: var(--tmd-dim, var(--secondary-text-color)); }
      .km-amb-raffles { display: flex; flex-direction: column; gap: 8px; align-items: center; }
      .km-amb-raffle { padding: 10px 18px; border-radius: 16px; background: color-mix(in srgb, #8e44ad 12%, transparent); font-size: 1.05rem; }
      .km-amb-hint { color: var(--tmd-dim, var(--secondary-text-color)); font-size: .95rem; opacity: .8; }
      .km-amb-photo { position: relative; padding: 0; min-height: 70vh; background: #000; border-radius: var(--tmd-radius, 16px); overflow: hidden; }
      .km-amb-photo img { width: 100%; height: 70vh; object-fit: contain; }
      .km-amb-cap { position: absolute; inset-inline: 0; bottom: 0; padding: 14px 18px; color: #fff; font-size: 1.2rem;
        background: linear-gradient(transparent, rgba(0,0,0,.65)); }
      .km-raffle { position: fixed; inset: 0; z-index: 20; display: grid; place-items: center; background: rgba(20,14,40,.78); }
      .km-raffle-box { width: min(460px, 90vw); padding: 28px; border-radius: 26px; text-align: center; display: flex; flex-direction: column; gap: 12px; align-items: center;
        background: var(--tmd-surface, var(--card-background-color, #fff)); color: var(--tmd-text, var(--primary-text-color)); }
      .km-raffle-title { font-size: 1.5rem; font-weight: 800; }
      .km-raffle-prize { font-size: 1.1rem; color: var(--tmd-dim, var(--secondary-text-color)); }
      .km-raffle-wheel { display: flex; flex-direction: column; align-items: center; gap: 8px; padding: 18px 30px; border-radius: 22px; background: color-mix(in srgb, #8e44ad 12%, transparent); }
      .km-raffle-box.done .km-raffle-wheel { background: color-mix(in srgb, #f5b301 24%, transparent); }
      .km-raffle-name { font-size: 2rem; font-weight: 800; }
      .km-raffle-win { font-size: 1.6rem; font-weight: 800; }
      /* Boost windows */
      .km-boost-strip { display: flex; align-items: center; gap: 10px; padding: 9px 18px; font-weight: 700; color: #fff;
        background: linear-gradient(90deg, #ff7a00, #ffb300); }
      .km-boost-strip-text { flex: 1; min-width: 0; }
      .km-boost-strip-clock { font-family: ui-monospace, Menlo, monospace; font-size: 1.1rem; }
      .km-boost-x { background: #ff7a00; color: #fff; border-radius: 999px; padding: 1px 8px; font-weight: 800; font-size: .8rem; }
      .km-boost-take { position: absolute; inset: 0; z-index: 40; display: flex; flex-direction: column; align-items: center; justify-content: center;
        gap: 6px; padding: 24px; text-align: center; cursor: pointer; color: #fff;
        background: radial-gradient(circle at 50% 35%, #ffb300 0%, #ff7a00 55%, #d84b00 100%); animation: km-boost-in .45s ease-out; }
      .km-boost-bolt { font-size: clamp(3rem, 9cqw, 5rem); line-height: 1; animation: km-boost-pulse 1.2s ease-in-out infinite; filter: drop-shadow(0 6px 12px rgba(0,0,0,.25)); }
      .km-boost-title { font-size: clamp(2rem, 6cqw, 3rem); font-weight: 800; }
      .km-boost-mult { font: 900 clamp(3.5rem, 12cqw, 6rem)/1 sans-serif; text-shadow: 0 4px 0 rgba(0,0,0,.15); }
      .km-boost-sub { font-size: clamp(1.1rem, 2.6cqw, 1.5rem); max-width: 640px; }
      .km-boost-clock { font: 800 clamp(1.8rem, 5cqw, 2.6rem)/1 ui-monospace, Menlo, monospace; background: rgba(0,0,0,.18); padding: 10px 18px; border-radius: 14px; margin: 6px 0; }
      .km-boost-name { opacity: .85; }
      .km-boost-who { display: flex; gap: 12px; margin-top: 6px; }
      .km-boost-go { margin-top: 12px; background: #fff; color: #c24a00; border: 0; border-radius: 999px; padding: 14px 34px; font: 800 1.2rem sans-serif; cursor: pointer; box-shadow: 0 6px 16px rgba(0,0,0,.2); }
      @keyframes km-boost-pulse { 0%, 100% { transform: scale(1); } 50% { transform: scale(1.15); } }
      @keyframes km-boost-in { from { opacity: 0; transform: scale(.97); } to { opacity: 1; transform: none; } }
      @media (prefers-reduced-motion: reduce) { .km-boost-bolt, .km-boost-take { animation: none; } }
      /* The container lives on .km-cq, not the card: a container is the
         frame position: fixed measures from, and the popups and dialogs drawn
         after .km-cq must pin to the screen. */
      .km-cq {
        container-type: inline-size;
        container-name: km;
        position: relative;
        display: flex;
        flex-direction: column;
        flex: 1 1 auto;
        min-width: 0;
        /* Lets it shrink to a fixed card height (full screen) so the list
           inside can scroll; without it the flex item grows to its content. */
        min-height: 0;
      }
      ha-card.km {
        position: relative;
        overflow: hidden;
        display: flex;
        flex-direction: column;
        min-height: var(--km-min-height, 620px);
        font-family: var(--tmd-font-body, inherit);
        background: var(--tmd-bg, var(--ha-card-background, var(--card-background-color, #fff)));
        color: var(--tmd-text, var(--primary-text-color));
        border-radius: var(--tmd-radius, var(--ha-card-border-radius, 12px));
      }
      button { font-family: inherit; }

      /* Top banner — full colour in every design. */
      .km-top {
        display: flex; align-items: center; gap: 12px;
        padding: 12px 20px;
        background: var(--km-header);
        color: var(--tmd-hd-text, #fff);
      }
      .km-top-icon { --mdc-icon-size: 24px; opacity: 0.95; }
      .km-title {
        font-family: var(--tmd-font-display, inherit);
        font-weight: 700; font-size: 1.2rem; flex: 1; min-width: 0;
        white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
      }
      .km-clock { font-variant-numeric: tabular-nums; opacity: 0.9; white-space: nowrap; }
      .km-clock b { font-size: 1.15rem; margin-inline-end: 8px; }
      .km-icon-btn {
        background: rgba(var(--tmd-hd-ink, 255, 255, 255), 0.18); border: 0; color: inherit;
        width: 40px; height: 40px; border-radius: 50%;
        display: grid; place-items: center; cursor: pointer;
      }
      .km-main { flex: 1; position: relative; min-height: 0; display: flex; flex-direction: column; }

      /* Faces */
      .km-face {
        width: 128px; height: 128px; border-radius: 50%;
        background: var(--kc); color: #fff;
        display: grid; place-items: center;
        font-size: 60px; font-weight: 800;
        font-family: var(--tmd-font-display, inherit);
        box-shadow: 0 0 0 6px color-mix(in srgb, var(--kc) 25%, transparent);
      }
      .km-face ha-icon { --mdc-icon-size: 72px; }
      .km-face img { width: 100%; height: 100%; object-fit: cover; border-radius: inherit; }
      .km-face.big { width: 160px; height: 160px; font-size: 76px; }
      .km-face.big ha-icon { --mdc-icon-size: 90px; }
      .km-face.sm { width: 64px; height: 64px; font-size: 28px; border: 3px solid rgba(255,255,255,.6); }
      .km-face.sm ha-icon { --mdc-icon-size: 38px; }
      .km-face.head {
        width: 64px; height: 64px; font-size: 30px;
        color: var(--tmd-hd-text, #fff);
        background: rgba(var(--tmd-hd-ink, 255, 255, 255), 0.2);
        border: 3px solid rgba(var(--tmd-hd-ink, 255, 255, 255), 0.4);
        box-shadow: none;
      }
      .km-face.head ha-icon { --mdc-icon-size: 36px; }
      /* Avatar picker (#1112), as on the child card's header. */
      /* The picker hangs off the header, so it can never be wider than the card. */
      .km-head { position: relative; }
      .km-av-btn { position: relative; padding: 0; border: 0; background: none; color: inherit; cursor: pointer; border-radius: 50%; }
      .km-av-dot {
        position: absolute; inset-block-end: -2px; inset-inline-end: -2px;
        width: 24px; height: 24px; border-radius: 50%;
        background: var(--kc); border: 2px solid #fff;
        display: grid; place-items: center;
      }
      .km-av-dot ha-icon { --mdc-icon-size: 14px; color: #fff; }
      .km-av-picker {
        position: absolute; inset-block-start: calc(100% - 8px); inset-inline-start: 22px; z-index: 2;
        display: grid; grid-template-columns: repeat(4, minmax(0, 84px)); gap: 8px; padding: 12px;
        max-width: calc(100% - 44px); box-sizing: border-box; max-height: 60vh; overflow-y: auto;
        background: var(--tmd-surface, var(--card-background-color, #fff));
        color: var(--tmd-text, var(--primary-text-color));
        border: 1px solid var(--tmd-border, var(--divider-color, rgba(127, 127, 127, 0.3)));
        border-radius: var(--tmd-radius, 18px); box-shadow: 0 10px 30px rgba(0, 0, 0, 0.25);
      }
      .km-av-opt {
        display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 4px;
        min-height: 84px; padding: 6px; border-radius: 14px; cursor: pointer;
        border: 2px solid transparent; background: var(--tmd-surface-2, var(--secondary-background-color, rgba(127, 127, 127, 0.12)));
        color: inherit; font-size: 0.75rem; text-align: center; line-height: 1.15;
      }
      .km-av-opt ha-icon { --mdc-icon-size: 36px; }
      .km-av-opt.current { border-color: var(--kc); box-shadow: 0 0 0 2px var(--kc) inset; }
      .km-av-opt.locked { opacity: 0.45; cursor: not-allowed; }

      /* Picker */
      .km-picker {
        flex: 1; display: flex; flex-direction: column; align-items: center; justify-content: center;
        gap: 12px; padding: 28px 20px;
      }
      .km-picker h1 {
        margin: 0; font-size: 2.4rem; font-weight: 800;
        font-family: var(--tmd-font-display, inherit);
      }
      .km-sub { color: var(--tmd-dim, var(--secondary-text-color)); font-size: 1.1rem; margin-bottom: 16px; }
      .km-kids { display: flex; gap: 28px; flex-wrap: wrap; justify-content: center; }
      .km-kid {
        width: 230px;
        background: var(--tmd-surface, var(--secondary-background-color, rgba(127, 127, 127, 0.08)));
        color: inherit;
        border: 3px solid var(--tmd-border, transparent);
        border-radius: calc(var(--tmd-radius, 12px) + 12px);
        padding: 24px 18px 20px;
        display: flex; flex-direction: column; align-items: center; gap: 12px;
        cursor: pointer;
        box-shadow: var(--tmd-shadow, 0 6px 24px rgba(0, 0, 0, 0.18));
        transition: transform 0.12s ease, border-color 0.12s ease;
      }
      .km-kid:hover, .km-kid:focus-visible { transform: translateY(-3px); border-color: var(--kc); outline: none; }
      .km-kid.blocked { opacity: 0.6; }
      .km-kid:disabled { cursor: progress; }
      .km-face-wrap { position: relative; }
      .km-head .tm-season-badge { width: 28px; height: 28px; font-size: 18px; }
      .km-lock {
        position: absolute; inset-inline-end: 0; bottom: 4px;
        width: 40px; height: 40px; border-radius: 50%;
        display: grid; place-items: center;
        background: var(--tmd-surface-2, var(--card-background-color, #222));
        color: var(--tmd-text, var(--primary-text-color));
        border: 3px solid var(--tmd-surface, var(--card-background-color, #fff));
      }
      .km-lock ha-icon { --mdc-icon-size: 20px; }
      .km-name { font-size: 1.6rem; font-weight: 800; font-family: var(--tmd-font-display, inherit); }
      .km-kid-note { color: var(--tmd-dim, var(--secondary-text-color)); font-weight: 600; }
      .km-prog { width: 100%; display: flex; flex-direction: column; gap: 6px; align-items: center; }
      .km-prog small { color: var(--tmd-dim, var(--secondary-text-color)); font-size: 0.95rem; }
      .km-kid.all-done .km-prog small { color: var(--tmd-good, var(--success-color, #2e7d32)); font-weight: 700; }
      .km-bar {
        width: 100%; height: 12px; border-radius: 99px; overflow: hidden;
        background: var(--tmd-surface-2, var(--divider-color, rgba(127, 127, 127, 0.25)));
        border: 1px solid var(--tmd-border, transparent);
        box-sizing: border-box;
      }
      .km-bar > i { display: block; height: 100%; border-radius: 99px; background: var(--kc, var(--km-header)); }
      .km-kid.all-done .km-bar > i { background: var(--tmd-good, var(--success-color, #2ecc71)); }
      .km-pts {
        display: flex; align-items: center; gap: 6px;
        font-size: 1.25rem; font-weight: 800;
        color: var(--tmd-gold, #f39c12);
      }
      .km-error { color: var(--tmd-bad, var(--error-color, #c62828)); margin-top: 12px; }

      /* PIN */
      .km-pin {
        flex: 1; position: relative;
        display: grid; grid-template-columns: 1fr 1fr; align-items: center;
        padding: 64px 24px 24px;
      }
      .km-pin-back { position: absolute; inset-inline-start: 18px; top: 16px; }
      .km-pin-left { display: flex; flex-direction: column; align-items: center; gap: 12px; text-align: center; }
      .km-pin-left h2 { margin: 6px 0 0; font-size: 2rem; font-family: var(--tmd-font-display, inherit); }
      .km-pin-left p { margin: 0; color: var(--tmd-dim, var(--secondary-text-color)); font-size: 1.1rem; }
      .km-dots { display: flex; gap: 16px; margin-top: 6px; }
      .km-dots i {
        width: 22px; height: 22px; border-radius: 50%;
        border: 3px solid var(--tmd-dim, #8a939d); display: block; box-sizing: border-box;
      }
      .km-dots i.on { background: var(--kc); border-color: var(--kc); }
      .km-dots.shake { animation: km-shake 0.4s; }
      @keyframes km-shake { 20%, 60% { transform: translateX(-12px); } 40%, 80% { transform: translateX(12px); } }
      .km-pin-err { color: var(--tmd-bad, var(--error-color, #c62828)); font-weight: 700; min-height: 24px; }
      .km-pad { display: grid; grid-template-columns: repeat(3, 96px); gap: 16px; justify-self: center; }
      .km-key {
        width: 96px; height: 96px; border-radius: 50%; border: 1px solid var(--tmd-border, transparent);
        background: var(--tmd-surface-2, var(--secondary-background-color, rgba(127, 127, 127, 0.15)));
        color: var(--tmd-text, var(--primary-text-color));
        font-size: 2.2rem; font-weight: 600; cursor: pointer;
        display: grid; place-items: center;
      }
      .km-key:active { filter: brightness(0.9); }
      .km-key:disabled { opacity: 0.4; cursor: default; }
      .km-key.fn { background: transparent; border: 0; font-size: 1rem; color: var(--tmd-dim, var(--secondary-text-color)); }
      .km-key.fn ha-icon { --mdc-icon-size: 30px; }

      .km-ghost {
        display: inline-flex; align-items: center; gap: 4px;
        background: transparent; color: var(--tmd-text, var(--primary-text-color));
        border: 1px solid var(--tmd-border, var(--divider-color, rgba(127, 127, 127, 0.4)));
        border-radius: 10px; padding: 8px 14px; font-size: 1rem; cursor: pointer;
      }
      .km-primary {
        display: inline-flex; align-items: center; gap: 8px;
        background: var(--kc, var(--km-header)); color: #fff; border: 0;
        border-radius: 40px; padding: 16px 30px; font-size: 1.2rem; font-weight: 700; cursor: pointer;
      }

      /* Blocked */
      .km-blocked {
        flex: 1; display: flex; flex-direction: column; align-items: center; justify-content: center;
        gap: 12px; padding: 32px; text-align: center;
      }
      .km-blocked h2 { margin: 8px 0 0; font-size: 1.8rem; font-family: var(--tmd-font-display, inherit); }
      .km-blocked p { margin: 0 0 12px; max-width: 560px; color: var(--tmd-dim, var(--secondary-text-color)); font-size: 1.05rem; line-height: 1.5; }

      /* Child view */
      .km-child { flex: 1; position: relative; display: flex; flex-direction: column; min-height: 0; }
      .km-head {
        display: flex; align-items: center; gap: 16px;
        padding: 16px 22px; background: var(--kc); color: var(--tmd-hd-text, #fff);
      }
      .km-grow { flex: 1; min-width: 0; }
      .km-head-name { font-size: 1.8rem; font-weight: 800; line-height: 1.1; font-family: var(--tmd-font-display, inherit); }
      .km-level { display: flex; align-items: center; gap: 8px; margin-top: 6px; }
      /* The badge never wraps ("Lvl" over "29"); the track gives way instead. */
      .km-level-badge { font-size: 0.8rem; font-weight: 800; background: rgba(var(--tmd-hd-ink, 255, 255, 255), 0.25); padding: 2px 10px; border-radius: 99px; white-space: nowrap; }
      .km-level-track { flex: 0 1 120px; min-width: 24px; height: 6px; border-radius: 99px; background: rgba(var(--tmd-hd-ink, 255, 255, 255), 0.25); overflow: hidden; }
      .km-level-track i { display: block; height: 100%; background: var(--tmd-hd-text, #fff); }
      .km-pts-pill {
        display: flex; align-items: center; gap: 6px;
        background: rgba(var(--tmd-hd-ink, 255, 255, 255), 0.18); border: 1px solid rgba(var(--tmd-hd-ink, 255, 255, 255), 0.3);
        padding: 8px 16px; border-radius: 30px; font-weight: 800; font-size: 1.4rem; white-space: nowrap;
      }
      .km-switch {
        display: flex; align-items: center; gap: 10px;
        background: rgba(var(--tmd-hd-scrim, 0, 0, 0), 0.18); color: var(--tmd-hd-text, #fff);
        border: 2px solid rgba(var(--tmd-hd-ink, 255, 255, 255), 0.4); border-radius: 40px;
        padding-block: 6px; padding-inline: 16px 8px; font-size: 1rem; font-weight: 700; cursor: pointer;
      }
      /* Its number changes every second; strict containment keeps that from
         laying out the whole card again each time (#1126, old iPads). */
      .km-ring {
        width: 40px; height: 40px; border-radius: 50%; contain: strict;
        display: grid; place-items: center; font-size: 0.8rem; font-weight: 800; font-variant-numeric: tabular-nums;
        background: conic-gradient(var(--tmd-hd-text, #fff) calc(var(--p) * 360deg), rgba(var(--tmd-hd-ink, 255, 255, 255), 0.25) 0);
      }
      .km-ring span {
        width: 32px; height: 32px; border-radius: 50%; display: grid; place-items: center;
        background: color-mix(in srgb, var(--kc) 80%, #000);
      }
      .km-body {
        flex: 1; display: grid; grid-template-columns: 1fr 320px; gap: 20px;
        padding: 16px 22px 22px; min-height: 0;
      }
      /* Scrolls inside the card once its height is fixed (full screen). */
      .km-list { display: flex; flex-direction: column; gap: 10px; min-width: 0; min-height: 0; overflow-y: auto; }
      /* overflow-y: auto clips sideways too, which cut the accessible style's
         2px outer ring off the rows' edges. The padding keeps the ring inside
         the clip; the negative margin keeps the rows where they were. */
      .km-list { padding: 2px 4px; margin: -2px -4px; }
      .km-list h3, .km-side h3 {
        margin: 0 0 2px; font-size: 1.2rem; font-weight: 700; color: var(--kc);
        display: flex; align-items: center; gap: 8px; font-family: var(--tmd-font-display, inherit);
      }
      .km-phone-group { display: flex; flex-direction: column; gap: 10px; margin-top: 10px; }
      /* Combo chain strip: still, nothing here animates. */
      .km-combo { display: flex; align-items: center; gap: 14px; padding: 12px 16px; border-radius: 16px;
        border: 2px solid #f39c12; background: rgba(243, 156, 18, 0.16); }
      .km-combo-main { display: flex; flex-direction: column; flex: 1; min-width: 0; }
      .km-combo-title { font-weight: 800; font-size: 1.15rem; line-height: 1.25; }
      .km-combo-hint { font-weight: 600; opacity: 0.85; overflow-wrap: anywhere; }
      .km-combo-links { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: 6px; flex: none; max-width: 45%; }
      .km-combo-links i { width: 32px; height: 32px; border-radius: 50%; box-sizing: border-box; display: grid; place-items: center;
        font-style: normal; font-weight: 800; background: #f39c12; color: #3a2500; border: 2px solid #f39c12; }
      .km-combo-links i.off { background: transparent; color: inherit; opacity: 0.6; }
      .km-phone-group h3 { color: var(--tmd-dim, var(--secondary-text-color)); }
      .km-none { color: var(--tmd-dim, var(--secondary-text-color)); padding: 20px 4px; font-size: 1.1rem; }
      .km-celebrate {
        display: flex; align-items: center; gap: 12px;
        background: var(--tmd-good, #27ae60); color: #fff;
        border-radius: var(--tmd-radius, 16px); padding: 14px 18px; font-size: 1.1rem; font-weight: 700;
      }
      .km-celebrate ha-icon { --mdc-icon-size: 30px; }
      .km-row {
        display: flex; align-items: center; gap: 14px;
        padding-block: 10px; padding-inline: 14px 12px; min-height: 72px;
        background: var(--tmd-surface, var(--card-background-color, #fff));
        border: 2px solid color-mix(in srgb, var(--kc) 45%, var(--tmd-border, transparent));
        border-radius: var(--tmd-radius, 16px);
        box-shadow: var(--tmd-shadow, none);
      }
      /* The chore a printed QR code opened this page for: a still ring. */
      .km-row.tm-scanned { outline: 4px solid var(--tmd-accent, var(--primary-color, #03a9f4)); outline-offset: -4px; }
      .km-row.done { opacity: 0.72; }
      .km-row.done .km-row-name { text-decoration: line-through; text-decoration-thickness: 2px; }
      .km-row.elsewhere { opacity: 0.55; }
      .km-row.taken { opacity: 0.55; }
      .km-row.missed { opacity: 0.5; }
      /* A first-come chore: whoever finishes it first gets it. A dashed accent
         border and a tinted background set it apart from this child's own. */
      .km-row.grab {
        border-style: dashed;
        border-color: var(--tmd-warn, #e67e22);
        background: color-mix(in srgb, var(--tmd-warn, #e67e22) 14%, var(--tmd-surface, var(--card-background-color, #fff)));
        /* A still glow, never animated: the kiosk lays out every second and
           old iPads crash on looping effects (#1126). */
        box-shadow: 0 0 0 3px color-mix(in srgb, var(--tmd-warn, #e67e22) 22%, transparent),
                    0 0 16px color-mix(in srgb, var(--tmd-warn, #e67e22) 40%, transparent);
      }
      /* Tinted, not solid, like .km-tag: the design's own text colour on a
         warn tint passes 4.5:1 in every design (a fixed dark ink on a solid
         warn fill only reached 3.7:1 on Graphite). A stronger tint and a
         dashed border, matching the row's, tell it apart from "A grown-up
         will check" when both sit in the same row. */
      .km-tag.km-grab-tag {
        background: color-mix(in srgb, var(--tmd-warn, #e67e22) 28%, transparent);
        color: var(--tmd-text, var(--primary-text-color));
        border: 1.5px dashed var(--tmd-warn, #e67e22);
        padding: 1px 8px;
      }
      /* A mandatory chore (#1335): a red inline-start edge on the row. After
         .km-row.grab so, on a mandatory first-come chore, this edge wins and
         the grab dashes stay on the other three sides. */
      .km-row.mandatory {
        border-inline-start: 4px solid var(--tmd-bad, #c0392b);
      }
      /* Tinted like the grab tag, so the design's own text colour on it
         passes 4.5:1 in every design. */
      .km-tag.km-mandatory-tag {
        background: color-mix(in srgb, var(--tmd-bad, #c0392b) 22%, transparent);
        color: var(--tmd-text, var(--primary-text-color));
        border: 1.5px solid var(--tmd-bad, #c0392b);
        padding: 1px 8px;
      }
      /* "2 left today" on a race with a shared daily limit: the same tag,
         set off by a divider so it reads as a second fact. */
      .km-grab-left {
        font-variant-numeric: tabular-nums;
        padding-inline-start: 6px; margin-inline-start: 2px;
        border-inline-start: 1.5px solid color-mix(in srgb, var(--tmd-warn, #e67e22) 70%, transparent);
      }
      .km-row-icon {
        width: 50px; height: 50px; min-width: 50px; border-radius: 50%;
        display: grid; place-items: center; overflow: hidden;
        background: color-mix(in srgb, var(--kc) 18%, transparent); color: var(--kc);
      }
      .km-row-icon ha-icon { --mdc-icon-size: 28px; }
      .km-row-icon img { width: 100%; height: 100%; object-fit: cover; }
      /* The name column never drops below 120px beside the Done button or a
         note; the note gives way first (see .km-done.is-wait below). */
      .km-row-body { flex: 1 0 120px; min-width: 0; }
      /* A long name wraps onto up to three lines rather than being cut to a
         few letters ("Pack school …") beside the button. */
      .km-row-name {
        font-size: 1.3rem; font-weight: 700; line-height: 1.2;
        overflow: hidden; text-overflow: ellipsis; white-space: normal; overflow-wrap: break-word;
        display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 3;
        font-family: var(--tmd-font-display, inherit);
      }
      .km-row-meta { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin-top: 4px; }
      /* Set times (several times a day). */
      .km-st-sub { display: flex; gap: 6px; align-items: baseline; font-size: 0.95rem; color: var(--tmd-dim, var(--secondary-text-color)); margin-top: 2px; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
      .km-st-sub b { color: var(--tmd-text, var(--primary-text-color)); font-weight: 700; }
      .km-st-pills { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 6px; }
      .km-st-pill {
        display: inline-flex; align-items: center; gap: 6px; min-height: 40px; padding-block: 4px; padding-inline: 6px 12px;
        border-radius: 99px; border: 2px solid var(--tmd-border, var(--divider-color, #ddd));
        background: var(--tmd-surface, var(--card-background-color, #fff)); color: var(--tmd-text, var(--primary-text-color));
        font: inherit; font-weight: 700; font-size: 0.95rem; cursor: pointer;
      }
      .km-st-pill small { font-weight: 500; opacity: 0.75; }
      .km-st-pill:disabled { cursor: default; }
      .km-st-dot { width: 20px; height: 20px; border-radius: 50%; border: 2px solid currentColor; display: grid; place-items: center; font-size: 12px; }
      .km-st-pill.st-now { border-color: var(--tmd-accent, var(--primary-color)); color: var(--tmd-accent, var(--primary-color)); }
      .km-st-pill.st-later { opacity: 0.6; border-style: dashed; }
      .km-st-pill.st-missed { color: var(--tmd-bad, #c4282e); border-color: color-mix(in srgb, var(--tmd-bad, #c4282e) 45%, transparent); }
      .km-st-pill.st-done, .km-st-pill.st-pending { color: var(--tmd-good, #157a47); border-color: color-mix(in srgb, var(--tmd-good, #157a47) 50%, transparent); }
      .km-st-pill.st-done .km-st-dot { background: var(--tmd-good, #157a47); border-color: var(--tmd-good, #157a47); color: #fff; }
      .km-row.later { opacity: 0.7; }
      .km-row-pts { display: inline-flex; align-items: center; gap: 4px; color: var(--tmd-gold, #e67e22); font-weight: 700; }
      .km-row-pts ha-icon { --mdc-icon-size: 16px; }
      .km-tag {
        font-size: 0.75rem; font-weight: 700; padding: 2px 9px; border-radius: 99px;
        background: color-mix(in srgb, var(--tmd-warn, #f39c12) 18%, transparent);
        color: var(--tmd-text, var(--primary-text-color));
      }
      .km-undo {
        display: inline-flex; align-items: center; gap: 4px;
        background: transparent; color: var(--tmd-text, var(--primary-text-color));
        border: 2px solid var(--kc); border-radius: 99px;
        padding: 3px 12px; font-size: 0.85rem; font-weight: 700; cursor: pointer; min-height: 32px;
      }
      .km-undo ha-icon { --mdc-icon-size: 16px; }
      .km-done {
        min-width: 150px; height: 56px; border-radius: 18px; border: 0; box-sizing: border-box;
        font-size: 1.25rem; font-weight: 800; color: #fff;
        background: var(--tmd-good, #27ae60);
        display: flex; align-items: center; justify-content: center; gap: 8px; cursor: pointer;
        font-family: var(--tmd-font-display, inherit);
      }
      /* Dark ink on the designed styles' "good" colour, as the shared kit does. */
      :host([data-tm-design]:not([data-tm-design="classic"]):not([data-tm-design="graphite"])) button.km-done { color: #06301f; }
      /* Graphite keeps colour for meaning only: its primary action is ink. */
      :host([data-tm-design="graphite"]) button.km-done { background: var(--tmd-text); color: var(--tmd-surface); }
      .km-done:disabled { opacity: 0.55; cursor: default; }
      .km-done.is-done {
        background: transparent; color: var(--tmd-good, #27ae60);
        border: 3px solid var(--tmd-good, #27ae60); cursor: default;
      }
      /* A note ("Do this one on your phone", "Waiting for a grown-up") is
         as wide as its text, up to 300px, so it stays on one line in every
         style when the row has room; on a narrow row it narrows to 132px, its
         text wrapping, so the chore name beside it keeps room, and it grows
         taller rather than spill. */
      .km-done.is-wait, .km-done.is-elsewhere {
        background: transparent; cursor: default;
        font-size: 0.9rem; line-height: 1.15; text-align: start; padding: 4px 12px;
        flex: 0 1 auto; min-width: 132px; max-width: 300px; height: auto; min-height: 56px;
        color: var(--tmd-text, var(--primary-text-color));
      }
      .km-done.is-wait { border: 3px dashed var(--tmd-warn, #f39c12); }
      .km-done.is-elsewhere { border: 3px dashed var(--tmd-dim, #8a939d); }
      .km-side { display: flex; flex-direction: column; gap: 14px; }
      .km-pet { padding: 6px; }

      /* Bounties (#1054) */
      .km-bounty-group { display: flex; flex-direction: column; gap: 10px; margin-top: 10px; }
      .km-bounty-group h3 { color: var(--tmd-warn, #e67e22); }
      .km-row.km-bounty.mine {
        border-color: var(--tmd-warn, #e67e22);
        background: color-mix(in srgb, var(--tmd-warn, #e67e22) 8%, var(--tmd-surface, var(--card-background-color, #fff)));
      }
      .km-row.km-bounty.locked { opacity: 0.62; }
      .km-row.km-bounty .km-done.is-done {
        font-size: 0.9rem; line-height: 1.15; text-align: start; padding: 4px 12px;
        flex: 0 1 auto; min-width: 132px; max-width: 300px; height: auto; min-height: 56px;
      }
      .km-row.km-bounty .km-row-icon {
        background: color-mix(in srgb, var(--tmd-warn, #e67e22) 18%, transparent); color: var(--tmd-warn, #e67e22);
      }
      .km-row-desc {
        font-size: 0.95rem; color: var(--tmd-dim, var(--secondary-text-color)); margin-top: 2px;
        overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
      }
      .km-row-handover {
        margin-top: 4px; padding: 4px 8px; border-radius: 8px; font-size: 0.9rem; font-weight: 600; line-height: 1.3;
        overflow-wrap: anywhere; background: rgba(33, 150, 243, 0.12);
      }
      .km-row-meta .km-tag { display: inline-flex; align-items: center; gap: 4px; }
      .km-row-meta .km-tag ha-icon { --mdc-icon-size: 14px; }
      .km-row-meta .km-dim { font-size: 0.9rem; }
      .km-claim-left {
        display: inline-flex; align-items: center; gap: 4px;
        font-size: 0.9rem; font-weight: 700; color: var(--tmd-warn, #d68910);
      }
      .km-claim-left ha-icon { --mdc-icon-size: 16px; }
      button.km-done.km-claim { background: var(--tmd-warn, #e67e22); }
      :host([data-tm-design]:not([data-tm-design="classic"])) button.km-done.km-claim { color: #2b1700; }
      /* Rewards (#1248) */
      .km-reward-group { display: flex; flex-direction: column; gap: 10px; margin-top: 10px; }
      .km-reward-group h3 { color: var(--tmd-gold, #e67e22); }
      .km-row.km-reward .km-row-icon {
        background: color-mix(in srgb, var(--tmd-gold, #e67e22) 18%, transparent); color: var(--tmd-gold, #e67e22);
      }
      .km-row.km-reward.claim { border-color: var(--tmd-gold, #e67e22); }
      .km-row.km-reward.locked, .km-row.km-reward.limit { opacity: 0.62; }
      button.km-done.km-reward-claim { background: var(--tmd-gold, #e67e22); color: #2b1700; }
      :host([data-tm-design="graphite"]) button.km-done.km-reward-claim { background: var(--tmd-text); color: var(--tmd-surface); }
      .km-done.km-reward-save { flex-direction: column; align-items: stretch; justify-content: center; gap: 6px; }
      .km-done.km-reward-save .km-bar { height: 8px; }
      .km-done.km-reward-save .km-bar > i { background: var(--tmd-gold, #e67e22); }
      /* The overlay covers the screen (see .km-idle); a tall dialog scrolls
         inside it instead of running off the bottom. */
      .km-bdlg { z-index: 10; justify-content: flex-start; overflow-y: auto; }
      .km-bdlg-card {
        position: sticky; top: 15vh; margin-top: 12vh;
        max-width: 520px; display: flex; flex-direction: column; align-items: center; gap: 10px;
        background: var(--tmd-surface, var(--card-background-color, #fff));
        border: 1px solid var(--tmd-border, transparent);
        border-radius: calc(var(--tmd-radius, 16px) + 14px); padding: 30px 36px;
        box-shadow: 0 12px 40px rgba(0, 0, 0, 0.25);
      }
      .km-bdlg .km-bdlg-card h2 { font-size: 1.7rem; }
      .km-bdlg .km-bdlg-card p { max-width: 440px; }
      .km-bdlg-ic {
        width: 72px; height: 72px; border-radius: 50%; display: grid; place-items: center;
        background: color-mix(in srgb, var(--tmd-warn, #e67e22) 18%, transparent); color: var(--tmd-warn, #e67e22);
      }
      .km-bdlg-ic.good { background: color-mix(in srgb, var(--tmd-good, #27ae60) 18%, transparent); color: var(--tmd-good, #27ae60); }
      .km-bdlg-ic ha-icon { --mdc-icon-size: 40px; }
      .km-bdlg-acts { display: flex; gap: 12px; flex-wrap: wrap; justify-content: center; margin-top: 8px; }
      .km-bdlg-acts .km-ghost { padding: 14px 24px; font-size: 1.1rem; border-radius: 40px; }
      .km-primary:disabled, .km-ghost:disabled { opacity: 0.5; cursor: default; }
      .km-tile {
        background: var(--tmd-surface, var(--card-background-color, #fff));
        border: 1px solid var(--tmd-border, var(--divider-color, transparent));
        border-radius: var(--tmd-radius, 18px); padding: 16px;
        box-shadow: var(--tmd-shadow, none);
      }
      .km-center { text-align: center; }
      .km-center h3 { justify-content: center; }
      .km-big-ring {
        width: 150px; height: 150px; border-radius: 50%; margin: 6px auto 2px;
        display: grid; place-items: center;
        background: conic-gradient(var(--tmd-good, #2ecc71) calc(var(--p) * 360deg), var(--tmd-surface-2, rgba(127, 127, 127, 0.25)) 0);
      }
      .km-big-ring > div {
        width: 120px; height: 120px; border-radius: 50%;
        background: var(--tmd-surface, var(--card-background-color, #fff));
        display: grid; place-content: center; text-align: center;
      }
      .km-big-ring b { font-size: 2.2rem; font-weight: 800; line-height: 1; }
      .km-big-ring small { display: block; color: var(--tmd-dim, var(--secondary-text-color)); }
      .km-stat2 { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
      .km-stat2 .km-tile { text-align: center; padding: 12px; }
      .km-advent-grid { display: grid; grid-template-columns: repeat(8, minmax(0, 1fr)); gap: 4px; margin: 6px 0; }
      .km-door { border-radius: 6px; text-align: center; font-size: 12px; font-weight: 800; line-height: 24px; color: #fff; background: #c62828; }
      .km-door.o { background: #2e7d32; }
      .km-door.p { background: #f9a825; color: #3e2700; }
      .km-door.l { background: #b0bec5; color: #eceff1; }
      .km-door.m { background: transparent; color: #ef5350; box-shadow: inset 0 0 0 2px #ef5350; }
      .km-door.x { background: transparent; color: inherit; opacity: .4; }
      .km-door.t { box-shadow: 0 0 0 2px #ffd54f; }
      .km-stat2 b { display: flex; align-items: center; justify-content: center; gap: 5px; font-size: 1.5rem; font-weight: 800; }
      .km-stat2 b.gold { color: var(--tmd-gold, #f39c12); }
      .km-stat2 b.warm { color: var(--tmd-bad, #e67e22); }
      .km-stat2 small { color: var(--tmd-dim, var(--secondary-text-color)); }
      .km-reward-row { display: flex; align-items: center; gap: 10px; margin-bottom: 10px; }
      .km-reward-row ha-icon { color: var(--tmd-gold, #e67e22); }
      .km-dim { color: var(--tmd-dim, var(--secondary-text-color)); }
      .km-small { font-size: 0.85rem; margin-top: 8px; }
      /* Badges (#1112) */
      .km-badge-row { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; margin-top: 8px; }
      .km-badge {
        width: 40px; height: 40px; min-width: 40px; border-radius: 50%;
        display: grid; place-items: center;
        background: color-mix(in srgb, var(--t) 22%, transparent); border: 2px solid var(--t);
      }
      .km-badge ha-icon { --mdc-icon-size: 22px; color: var(--t); }
      .km-badge-more { font-weight: 700; }
      .km-next-badge { display: flex; align-items: center; gap: 12px; margin-top: 12px; }
      .km-next-badge .km-reward-row { margin-bottom: 6px; gap: 6px; }
      .km-next-name { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
      .km-next-badge .km-small { margin-top: 6px; }

      /* Idle countdown + celebration overlays */
      /* Pinned to the screen, not the card: a kiosk list taller than the
         screen would otherwise centre the popup off-screen below the fold. */
      .km-idle {
        position: fixed; inset: 0; z-index: 10;
        display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 16px;
        /* Frosted in the card's own background, so text stays readable in
           light and dark themes alike. */
        background: color-mix(in srgb, var(--tmd-bg, var(--ha-card-background, var(--card-background-color, #fff))) 88%, transparent);
        backdrop-filter: blur(3px); text-align: center; padding: 20px;
      }
      .km-idle h2 { margin: 0; font-size: 2rem; font-family: var(--tmd-font-display, inherit); }
      .km-idle p { margin: 0; color: var(--tmd-dim, var(--secondary-text-color)); font-size: 1.1rem; }
      .km-idle-n {
        width: 170px; height: 170px; border-radius: 50%;
        display: grid; place-items: center; font-size: 72px; font-weight: 800;
        background: conic-gradient(var(--kc) calc(var(--p) * 360deg), var(--tmd-surface-2, rgba(127, 127, 127, 0.3)) 0);
      }
      .km-idle-n span {
        width: 140px; height: 140px; border-radius: 50%; display: grid; place-items: center;
        background: var(--tmd-surface, var(--card-background-color, #15181c));
      }
      .km-cheer { font-size: 96px; line-height: 1; }

      /* Per-chore popup + confetti (#1039), after the child card's */
      .km-pop { cursor: pointer; animation: km-fade 0.3s ease; }
      .km-pop-card {
        background: var(--tmd-surface, var(--card-background-color, #fff));
        border-radius: calc(var(--tmd-radius, 16px) + 14px); padding: 36px 48px;
        box-shadow: 0 12px 40px rgba(0, 0, 0, 0.25);
        animation: km-pop-in 0.5s cubic-bezier(0.68, -0.55, 0.265, 1.55);
      }
      .km-pop-stars { font-size: 3.5rem; line-height: 1; margin-bottom: 12px; animation: km-star 0.6s ease infinite; }
      .km-pop h2 { color: var(--tmd-accent, #9b59b6); font-size: 2.4rem; }
      .km-pop p { margin: 8px 0 14px; }
      .km-pop-pts {
        display: flex; align-items: center; justify-content: center; gap: 8px;
        font-size: 1.8rem; font-weight: 800; color: var(--tmd-gold, #e67e22);
      }
      .km-pop-pts ha-icon { --mdc-icon-size: 28px; }
      /* Won a first-come race: the same dashed border and still glow as the
         "up for grabs" row it came from, and a medal that pops in once. */
      .km-pop-card.km-pop-won {
        border: 2px dashed var(--tmd-warn, #e67e22);
        box-shadow: 0 12px 40px rgba(0, 0, 0, 0.25), 0 0 0 4px color-mix(in srgb, var(--tmd-warn, #e67e22) 22%, transparent);
        max-inline-size: min(520px, 100%);
      }
      .km-pop-won h2 { color: var(--tmd-text, var(--primary-text-color)); text-wrap: balance; }
      .km-pop-medal {
        inline-size: 84px; block-size: 84px; margin: 0 auto 14px; border-radius: 50%;
        display: grid; place-items: center;
        background: color-mix(in srgb, var(--tmd-warn, #e67e22) 22%, transparent);
        border: 2px solid var(--tmd-warn, #e67e22);
        animation: km-star 0.6s ease 1;
      }
      .km-pop-medal ha-icon { --mdc-icon-size: 52px; color: var(--tmd-text, var(--primary-text-color)); }
      .km-confetti { position: absolute; inset: 0; pointer-events: none; overflow: hidden; z-index: 4; }
      @keyframes km-fade { from { opacity: 0; } to { opacity: 1; } }
      @keyframes km-pop-in { from { transform: scale(0); opacity: 0; } to { transform: scale(1); opacity: 1; } }
      @keyframes km-star { 0%, 100% { transform: scale(1) rotate(0deg); } 50% { transform: scale(1.2) rotate(10deg); } }
      @media (prefers-reduced-motion: reduce) {
        .km-confetti { display: none; }
        .km-pop, .km-pop-card, .km-pop-stars, .km-pop-medal { animation: none; }
      }

      .km-empty { flex: 1; display: flex; flex-direction: column; align-items: center; justify-content: center; padding: 40px; text-align: center; color: var(--tmd-dim, var(--secondary-text-color)); }
      .km-empty ha-icon { --mdc-icon-size: 56px; opacity: 0.5; }

      /* Two columns only once the chore list itself gets ~460px beside the
         320px side panel (460 + 20 gap + 320 + 44 padding = 844px). On a
         full-width 768-820px kiosk the list was ~380px, which left chore
         names a few letters wide and wrapped "A grown-up will check" onto
         three lines; one column gives every row the whole card instead. */
      @container km (max-width: 860px) {
        .km-body { grid-template-columns: 1fr; }
        :host(:fullscreen) .km-body { grid-template-rows: none; overflow-y: auto; overscroll-behavior: contain; }
        :host(:fullscreen) .km-list, :host(:fullscreen) .km-side { overflow: visible; min-height: auto; }
      }
      @container km (max-width: 760px) {
        .km-pin { grid-template-columns: 1fr; gap: 20px; }
        .km-pad { grid-template-columns: repeat(3, 76px); gap: 12px; }
        .km-key { width: 76px; height: 76px; font-size: 1.8rem; }
        .km-kid { width: 180px; }
        .km-face { width: 100px; height: 100px; font-size: 48px; }
        .km-face.big { width: 120px; height: 120px; }
        .km-clock { display: none; }
        .km-head { flex-wrap: wrap; }
        .km-switch span:first-child { display: none; }
      }

      /* Phones (#771 sweep). Side by side, the 150px Done button left a chore
         name a few letters wide and squeezed the approval note onto four
         lines. Below the name, the button gets the whole row and the name
         gets room to wrap. */
      @container km (max-width: 460px) {
        .km-row {
          display: grid; grid-template-columns: auto minmax(0, 1fr);
          column-gap: 12px; row-gap: 10px; padding-inline: 12px;
        }
        .km-row-icon { width: 44px; height: 44px; min-width: 44px; }
        .km-row-icon ha-icon { --mdc-icon-size: 24px; }
        .km-row-name {
          font-size: 1.15rem; white-space: normal; overflow-wrap: break-word;
          display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 3;
        }
        .km-row-desc { white-space: normal; display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 2; }
        .km-row > .km-done,
        .km-row.km-bounty > .km-done.is-done {
          grid-column: 1 / -1; width: 100%; min-width: 0; max-width: none; height: 52px;
        }
        .km-row > .km-done.is-wait,
        .km-row > .km-done.is-elsewhere,
        .km-row.km-bounty > .km-done.is-done { height: auto; min-height: 48px; padding-block: 6px; justify-content: center; }
        /* Name, level and points stacked beside the face; the timer stays put. */
        .km-head {
          display: grid; grid-template-columns: auto minmax(0, 1fr) auto;
          column-gap: 12px; row-gap: 6px; padding: 14px 16px;
        }
        .km-head > :first-child { grid-row: 1 / span 2; }
        .km-head > .km-grow { grid-column: 2; }
        .km-head > .km-pts-pill { grid-column: 2; grid-row: 2; justify-self: start; padding: 4px 12px; font-size: 1.15rem; }
        .km-head > .km-switch { grid-column: 3; grid-row: 1 / span 2; }
        .km-head-name { font-size: 1.5rem; overflow-wrap: break-word; }
        .km-body { padding: 12px 12px 16px; }
      }
    `;
    const tokens = window.__taskmate_design && window.__taskmate_design.styles
      ? window.__taskmate_design.styles() : null;
    return tokens ? [tokens, base] : base;
  }
}

customElements.define("taskmate-kiosk-card", TaskMateKioskCard);

// The card picker reads name and description each time it opens, so they
// are getters: the picker shows them in the user's language (English if
// the translations have not loaded).
const _tmPick = (key, en) => (window.__taskmate_picker_text ? window.__taskmate_picker_text(key, en) : en);
window.customCards = window.customCards || [];
window.customCards.push({
  type: "taskmate-kiosk-card",
  get name() { return _tmPick("kiosk.card_name", "TaskMate Kiosk"); },
  get description() { return _tmPick("kiosk.card_description", "Shared wall-tablet view: each child taps their face (optional PIN) to see and tick off their own chores"); },
  preview: false,
  getEntitySuggestion: (hass, entityId) =>
    window.__taskmate_suggest(hass, entityId, "taskmate-kiosk-card", "overview"),
});

// Version is injected by the HA resource URL (?v=x.x.x) and read from the DOM
const _tmVersion = new URLSearchParams(
  Array.from(document.querySelectorAll('script[src*="/taskmate-kiosk-card.js"]'))
    .map(s => s.src.split("?")[1]).find(Boolean) || ""
).get("v") || "?";
console.info(
  "%c TASKMATE KIOSK CARD %c v" + _tmVersion + " ",
  "background:#9b59b6;color:white;font-weight:bold;padding:2px 4px;border-radius:4px 0 0 4px;",
  "background:#2c3e50;color:white;font-weight:bold;padding:2px 4px;border-radius:0 4px 4px 0;"
);

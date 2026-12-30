
/**
 * TaskMate Child Card
 * A FUN, kid-friendly Lovelace card for completing chores!
 * Designed for children ages 5-10 with big buttons, bright colors, and celebrations!
 *
 * Version: 0.0.1 - Checkbox-style completion
 * Last Updated: 2026-01-01
 *
 * Features:
 * - Fun synthesized completion sounds (coin, levelup, fanfare, chime, powerup, undo)
 * - No external sound files needed - all sounds generated via Web Audio API
 * - Per-chore sound configuration
 * - Card-level default_sound and undo_sound config options
 * - Chore numbers with colorful, kid-friendly badges
 * - Clickable chore rows with checkbox visual indicator
 */

// HA's Lit base class, found through an element built on it. Dashboards
// always define hui-masonry-view; the admin panel also shows this card (View
// as child) and has no dashboard views, so fall back to elements every HA
// page defines (the sticker chart card's lookup, without its wait).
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
// Skill tracks: a chore that needs a level of its skill stays hidden until
// this child reaches it, as the backend refuses it until then. Levels come
// from approved completions (SKILL_LEVEL_STEPS in models.py), and a level a
// parent sets by hand is stored as that level's count, so the count decides.
const __TM_SKILL_STEPS = [5, 15, 30, 60, 100];
const __tmSkillLocked = (chore, child) => {
  const needs = Number(chore && chore.skill_level) || 0;
  if (!needs || !chore.skill_id) return false;
  const count = Number(((child && child.skills) || {})[chore.skill_id]) || 0;
  return __TM_SKILL_STEPS.filter((step) => count >= step).length < needs;
};
const __tmGreenBonus = (attrs, chore) => (attrs && attrs.green_now === true
  ? Math.max(0, Number(chore && chore.green_bonus_points) || 0) : 0);

// A picture for a chore that has none, guessed from its name (and icon id).
// Shared by the designed rows and the pre-reader tiles, so "Bins" and
// "Plants" get a bin and a plant on both instead of two identical clocks.
//
// Keywords cover every shipped locale and are written folded (see
// __tmFoldWords), so "Zähne", "Müll", "łóżko" and "Støvsuge" match "zahne",
// "mull", "lozk*" and "stovsug*". A keyword matches a whole word; a trailing *
// lets it match the start of a word (German and Dutch compounds, plurals).
// The first category that matches wins, so the specific ones sit before the
// catch-alls: cat before "feed", car before "clean" and "wash", laundry
// before "wash".
const __TM_CHORE_EMOJI = [
  ["🪥", "teeth, tooth*, brush*, zahn*, zahne*, dent*, tand*, taend*, tann*, tenner, tennene, zeby, zebow, zab"],
  ["🛏️", "bed, beds, sleep*, bett*, schlaf*, lit, dormir, sommeil, slap*, seng*, sove, sova, lozk*, posciel*, spac, cama*"],
  ["🐱", "cat, cats, kitten*, litter*, katze*, chat, chats, chaton*, litiere, kat, katten*, poes, katte*, katt, kot, kota, kotu, kotek, kuweta, gato*, gata*"],
  ["🐶", "dog*, pet, pets, puppy, feed*, hund*, futter*, haustier*, chien*, nourrir, animal, animaux, hond*, voer*, huisdier*, fodr*, kaeledyr*, kjaeledyr*, mate, mata, fore, psa, psem, psu, karm*, zwierz*, cao, caes, cachorro*, alimentar, racao"],
  ["🚗", "car, cars, auto*, wagen, voiture*, bil, bilen, bilvask*, samochod*, carro*"],
  ["🧹", "tidy*, clean*, sweep*, broom*, aufraum*, putz*, sauber*, fegen, kehren, ranger, rangement, nettoy*, balay*, menage, opruim*, schoonmak*, schoon*, vegen, ryd*, gor rent, rengor*, fej*, gjor rent, rengjor*, feie, feia, sprzat*, porzad*, zamiat*, arrum*, limpar*, limpeza, varrer"],
  ["🧺", "laundry, clothes, fold*, washing machine, wasche, waschmaschine*, kleidung*, falten, linge, vetement*, plier, was, wasgoed, kleren, kleding, vouw*, vasketoj, toj, folde, klaer, kler, klesvask*, pranie, pran*, ubrani*, sklada*, roupa*, lavandaria, dobrar"],
  ["🍽️", "dish*, wash*, plate*, geschirr*, abwasch*, spul*, teller, wasch*, vaisselle, assiette*, laver, afwas*, vaat*, borden, wassen, opvask*, tallerken*, vask*, oppvask*, naczyn*, zmywa*, talerz*, myc, louca, loica, prato*, lavar"],
  ["🗑️", "trash, bin, bins, rubbish, garbage, recycl*, mull*, abfall*, tonne*, poubelle*, dechet*, ordure*, afval*, vuilnis*, prullenbak*, kliko, skrald*, affald*, soppel*, boss, avfall*, smiec*, kosz*, lixo*, caixote*"],
  ["📚", "homework, study*, read, reading, book*, hausaufgabe*, lesen, buch, bucher, lern*, devoir*, lire, lecture, livre*, etud*, huiswerk*, lezen, boek*, studeren, leren, lektie*, laes*, bog, boger, lekse*, lese, lesa, lesing, bok, boker, lekcj*, czyta*, ksiazk*, nauk*, zadanie domowe, licao, licoes, trabalho de casa, dever de casa, tpc, estud*, ler, leitura, livro*"],
  ["🪴", "water*, plant*, garden*, flower*, pflanz*, blume*, garten*, giessen, plante*, arros*, jardin*, fleur*, tuin*, bloem*, vand, vande, vanding, blomst*, hage*, vann, vanne, vanna, rosli*, kwiat*, ogrod*, podlew*, planta*, jardim, flor, flores, regar"],
  ["🛁", "shower*, bath*, dusch*, bad, baden, badewanne*, douche*, bain*, bade*, brus*, dusj*, prysznic*, kapiel*, wanna, banho*, duche*, chuveiro*"],
  ["🍳", "cook*, food, kitchen*, koch*, kuche, essen, cuisin*, repas, kok*, keuken*, eten, mad, lav mad, lag mat, lage mat, laga mat, kjokken*, gotow*, kuchni*, jedzeni*, cozinh*, comida, refeic*"],
  ["🧸", "toy*, play*, spielzeug*, spiel*, jouet*, jouer, jeu, jeux, speelgoed*, spel*, spelen, legetoj*, lege, leik*, leke*, zabawk*, bawi*, brinquedo*, brincar"],
  ["🎵", "music*, practi*, piano*, guitar*, violin*, musik*, uben, klavier*, musique*, pratique, muziek*, oefenen, ove, ova, musikk*, muzyk*, pianin*, musica*, praticar"],
  ["🏃", "exercise*, run, running, sport*, workout*, lauf*, training*, joggen, courir, exercice*, rennen, hardlop*, oefening*, lob, lobe, traen*, lope, lop, trening*, bieg*, cwicz*, exercicio*, desporto*, esporte*, correr"],
  ["🧽", "vacuum*, hoover*, staubsaug*, saug*, aspirateur*, aspirer, stofzuig*, stovsug*, odkurz*, aspirar, aspirador*"],
].map(([emoji, words]) => [emoji, words.split(", ")]);

// The picture for a chore nothing matches. Deliberately not ⭐: that is what
// the points look like, so a starred chore read as "a star to collect".
const CHORE_EMOJI_FALLBACK = "📋";
// How long the first tap on a done pre-reader tile keeps undo armed.
const PRE_UNDO_ARM_MS = 3000;

/** Lower-case, accent-free, single-spaced words padded with a space each side. */
const __tmFoldWords = (text) => ` ${String(text || "").toLowerCase()
  .replace(/ß/g, "ss").replace(/æ/g, "ae").replace(/[øœ]/g, "o").replace(/ł/g, "l")
  .normalize("NFD").replace(/[̀-ͯ]/g, "")
  .replace(/[^a-z0-9]+/g, " ").trim()} `;

/** The guessed emoji for a chore's words, or null when nothing matches. */
const __tmGuessChoreEmoji = (text) => {
  const hay = __tmFoldWords(text);
  for (const [emoji, words] of __TM_CHORE_EMOJI) {
    for (const w of words) {
      if (w.endsWith("*") ? hay.includes(` ${w.slice(0, -1)}`) : hay.includes(` ${w} `)) return emoji;
    }
  }
  return null;
};

const LIT_HOST_TAGS = ["hui-masonry-view", "hui-view", "home-assistant-main", "ha-card"];

const findLitBase = () => {
  for (const tag of LIT_HOST_TAGS) {
    let C = customElements.get(tag);
    while (C && C.prototype && !Object.prototype.hasOwnProperty.call(C.prototype, "html")) {
      C = Object.getPrototypeOf(C);
    }
    if (C && C.prototype) return C;
  }
  return null;
};

const __tmPct = (hass, n) => (window.__taskmate_numbers && window.__taskmate_numbers.percent ? window.__taskmate_numbers.percent(hass, n) : `${n}%`);
const LitElement = findLitBase();
// The attr resolver defines window.__taskmate_badge_id, but on a cold load a
// card can render before that module has run; read the id directly then.
const _badgeId = (b) => (typeof window.__taskmate_badge_id === "function"
  ? window.__taskmate_badge_id(b) : String(b?.badge_id ?? b?.id ?? ""));
if (!LitElement) throw new Error("TaskMate Child Card: Home Assistant's Lit base class was not found");

const html = LitElement.prototype.html;
const css = LitElement.prototype.css;

// Per-child stage (#1262): what the card does by default at each stage. Only
// used for options the card's own YAML leaves unset, so explicit YAML always
// wins. Mirrors STAGE_CARD_ITEMS in coord_stages.py.
const STAGE_CARD_DEFAULTS = {
  "3_5": { pre_reader: true },
  "6_8": { pre_reader: false, show_description: true },
  "9_12": { pre_reader: false },
  "13_plus": { pre_reader: false, show_roulette: false, show_confetti: false },
};

// Handover notes: the server cuts a note to this length; the box stops there too.
const HANDOVER_NOTE_MAX = 140;
// Cut by character, as the server counts them: an emoji is one, and is never halved.
const cutNote = (text) => Array.from(text).slice(0, HANDOVER_NOTE_MAX).join("");

const _safeColor = (c, d) => (typeof c === "string" && /^#[0-9a-fA-F]{3,8}$/.test(c) ? c : d);
// Keeps number runs like "3 / 1" reading left to right in RTL text (#995);
// identity until the design layer has loaded (it is also what stamps dir).
const _ltrNums = (s) => (window.__taskmate_design && window.__taskmate_design.ltrNums ? window.__taskmate_design.ltrNums(s) : s);

// Training mode: where a child is with learning a chore, or null when they
// are not in training. The chores sensor carries `training` only on a chore
// somebody is still learning, and lists only those children:
// {times: N, done: {child_id: approved so far}, reference_image_url?}.
const _trainingOf = (chore, child) => {
  const t = chore && chore.training;
  const total = t ? Math.floor(Number(t.times)) : 0;
  if (!child || !(total > 0) || !t.done || typeof t.done !== "object") return null;
  if (!Object.prototype.hasOwnProperty.call(t.done, child.id)) return null;
  const done = Math.max(0, Math.floor(Number(t.done[child.id]) || 0));
  if (done >= total) return null;
  const ref = t.reference_image_url;
  return {
    n: done + 1,
    total,
    picture: typeof ref === "string" && ref.startsWith("/api/taskmate/image/") ? ref : "",
  };
};

class TaskMateChildCard extends LitElement {
  static get properties() {
    return {
      hass: { type: Object },
      config: { type: Object },
      _loading: { type: Object },
      _celebrating: { type: String },
      _confetti: { type: Array },
      _optimisticCompletions: { type: Object },
      _earnedBadges: { type: Array },
      _justEarnedBadge: { type: String },
      _avatarPickerOpen: { type: Boolean },
      _photoCapture: { type: Object },
      _extraCapture: { type: Object },
      _quantityCapture: { type: Object },
      _handoverCapture: { type: Object },
      _stepsSheet: { type: Object },
      _goalSheet: { type: Object },
      _helpSent: { type: Object },
      _moodSent: { type: Object },
      _inspCelebration: { type: Object },
      _showFinished: { type: Boolean },
    };
  }

  shouldUpdate(changedProps) {
    if (changedProps.has("hass")) {
      const flashed = this._trackEarnedBadges();
      const relevant = window.__taskmate_hasChanged
        ? window.__taskmate_hasChanged(changedProps.get("hass"), this.hass, this.config?.entity)
        : true;
      return flashed || relevant;
    }
    return true;
  }

  constructor() {
    super();
    this._loading = {};
    this._celebrating = null;
    this._celebrationWeeklyBonus = 0;
    this._confetti = [];
    // Optimistic completions: track chores that were just completed
    // These are used to immediately hide the DONE button before the server confirms
    this._optimisticCompletions = {};
    // Multipart chores (#1253): steps ticked/unticked here but not yet seen
    // on the chores sensor, {"<chore>_<child>": [step ids]}.
    this._stepOptimistic = {};
    // Audio context for generating sounds (lazy initialized)
    this._audioContext = null;
    // Timer intervals for live counters (timed tasks)
    this._timerInterval = null;
    this._timerTick = 0;
    // Badge strip state
    this._earnedBadges = [];
    this._justEarnedBadge = null;
    this._seenBadgeIds = null;
    this._justEarnedTimeout = null;
  }

  disconnectedCallback() {
    super.disconnectedCallback();
    this._stopTimerTick();
    clearInterval(this._earlyBirdInterval);
    this._earlyBirdInterval = null;
    clearInterval(this._comboInterval);
    this._comboInterval = null;
    clearTimeout(this._undoExpiryTimer);
    this._undoExpiryTimer = null;
    clearTimeout(this._settleTimer);
    this._settleTimer = null;
    clearTimeout(this._announceTimer);
    clearTimeout(this._preUndoTimer);
    this._preUndoTimer = null;
    this._preUndoArmed = null;
    if (this._justEarnedTimeout) {
      clearTimeout(this._justEarnedTimeout);
      this._justEarnedTimeout = null;
    }
    if (this._audioContext) {
      this._audioContext.close().catch(() => {});
      this._audioContext = null;
    }
  }

  updated(changedProperties) {
    super.updated(changedProperties);
    const attrs = (window.__taskmate_attrs && window.__taskmate_attrs(this.hass, this.config?.entity))
      || this.hass?.states?.[this.config?.entity]?.attributes || {};
    this._maybeBirthdayConfetti(attrs);
    this._maybeInspectionCelebration(attrs);
    this._maybeRecordConfetti(attrs);
    this._maybeBoostTakeover(attrs);
    this._scheduleUndoExpiry(attrs);
    this._revealScanned();
    const sessions = attrs.active_timed_sessions || [];
    const hasRunning = sessions.some(s => s.state === 'running' && s.child_id === this.config?.child_id);
    // A reactive chore's countdown (#674) has to keep ticking too, otherwise it
    // sits on a stale minute until the next coordinator push.
    const now = Date.now();
    const hasDeadline = (attrs.chores || []).some(c => {
      if (!c.deadline_at) return false;
      const at = new Date(c.deadline_at).getTime();
      return !Number.isNaN(at) && at > now;
    }) || this._inspectionsOf((attrs.children || []).find(c => c.id === this.config?.child_id))
      .some(i => i.status === "open")
      // Boost windows: the countdown and the moment a scheduled one begins.
      || (window.__taskmate_boosts ? window.__taskmate_boosts(attrs, this.config?.child_id).length > 0 : false);
    // An early-bird tag counts down by the minute and goes when its time
    // passes, with no coordinator push to say so. A slow tick of its own: the
    // one-second timer above is for live countdowns only.
    const hasEarlyBird = (attrs.chores || []).some(c => __tmEarlyBird(this.hass, c));
    if (hasEarlyBird && !this._earlyBirdInterval) {
      this._earlyBirdInterval = setInterval(() => this.requestUpdate(), 30000);
    } else if (!hasEarlyBird && this._earlyBirdInterval) {
      clearInterval(this._earlyBirdInterval);
      this._earlyBirdInterval = null;
    }
    // Combo chain: the strip's minutes are repainted in place by a slow tick
    // of its own, so a running chain never re-renders the card.
    if (this._combo && !this._comboInterval) {
      this._comboInterval = setInterval(() => this._comboTick(), 5000);
    } else if (!this._combo && this._comboInterval) {
      clearInterval(this._comboInterval);
      this._comboInterval = null;
    }
    if ((hasRunning || hasDeadline) && !this._timerInterval) {
      this._timerInterval = setInterval(() => { this._timerTick++; this.requestUpdate(); }, 1000);
    } else if (!hasRunning && !hasDeadline && this._timerInterval) {
      this._stopTimerTick();
    }
  }

  _stopTimerTick() {
    if (this._timerInterval) {
      clearInterval(this._timerInterval);
      this._timerInterval = null;
    }
  }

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

  /* Newly-earned badges are detected by diffing this child's badges sensor
     `earned` list across hass updates (#752). The card used to subscribe to the
     custom `taskmate_badge_earned` event, but Home Assistant refuses a
     custom-event subscription from a non-admin user — logging an error every
     time — so the strip never lit up for a child. `state_changed` is
     allowlisted for everyone, so the diff works for every user. */
  _trackEarnedBadges() {
    const attrs = (window.__taskmate_attrs && window.__taskmate_attrs(this.hass, this.config?.entity))
      || this.hass?.states?.[this.config?.entity]?.attributes || {};
    const child = (attrs.children || []).find(c => c.id === this.config?.child_id)
      || (!this.config?.child_id && (attrs.children || [])[0]);
    const earned = this._resolveBadgesEntity(child)?.attributes?.earned;
    if (!Array.isArray(earned)) return false;
    const ids = new Set(earned.map(b => _badgeId(b)).filter(Boolean));

    // First observation is the baseline — never flash a badge earned earlier.
    if (this._seenBadgeIds === null) {
      this._seenBadgeIds = ids;
      return false;
    }
    const fresh = [...ids].filter(id => !this._seenBadgeIds.has(id));
    this._seenBadgeIds = ids;
    if (!fresh.length) return false;

    this._justEarnedBadge = fresh[0];
    clearTimeout(this._justEarnedTimeout);
    this._justEarnedTimeout = setTimeout(() => {
      this._justEarnedBadge = null;
      this.requestUpdate();
    }, 1800);
    return true;
  }

  _tierColor(tier) {
    return {
      bronze: '#cd7f32',
      silver: '#c0c0c0',
      gold: '#f1c40f',
      platinum: '#67e8f9',
    }[tier] || '#888';
  }

  /** Badge disc fill for a designed style. Accessible draws every hue from
   *  Okabe-Ito, so its tiers map onto that set (vermillion, sky blue,
   *  orange, bluish green) instead of bronze/silver/gold/cyan. */
  _designTierColor(tier, design) {
    if (design !== 'accessible') return this._tierColor(tier);
    return {
      bronze: '#D55E00',
      silver: '#56B4E9',
      gold: '#E69F00',
      platinum: '#009E73',
    }[tier] || '#CC79A7';
  }

  /** Is this done chore still waiting for a grown-up to check it? Only the
   *  accessible names ask; the rule itself (_isAwaitingApproval) lives on
   *  feat/child-card-awaiting-approval, so without it nothing reads as waiting. */
  _awaitingForAria(chore, child, completions) {
    return typeof this._isAwaitingApproval === 'function' && !!this._isAwaitingApproval(chore, child, completions);
  }

  _badgeKeydown(e) {
    if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault();
      this._openBadgesView();
    }
  }

  _openBadgesView() {
    const slug = this.config?.child_id
      ? String(this.config.child_id).toLowerCase().replace(/\s+/g, '_')
      : '';
    window.history.pushState(null, '', `/taskmate-admin?section=badges${slug ? '&child=' + slug : ''}`);
    window.dispatchEvent(new PopStateEvent('popstate'));
  }

  _toggleAvatarPicker() {
    this._avatarPickerOpen = !this._avatarPickerOpen;
    this.requestUpdate();
  }

  _avatarKeydown(e) {
    if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault();
      this._toggleAvatarPicker();
    }
  }

  /**
   * Classic-header avatar: child's photo → MDI avatar → default.
   *
   * The picker below is unaffected: it still compares catalogue icons against
   * `child.avatar`, so a child shown with their photo keeps whichever MDI
   * avatar they unlocked, and gets it back by switching the photo off.
   */
  _avatarGlyph(child) {
    const face = window.__taskmate_child_visual(child);
    return face.kind === "image"
      ? html`<img class="tm-face-img" src="${face.url}" alt="" loading="lazy">`
      : html`<ha-icon icon="${face.kind === "icon" ? face.icon : "mdi:account-circle"}"></ha-icon>`;
  }

  // The server words an unlock requirement in English ("Level 5", "120 earned",
  // "7-day streak"; coord_avatars.py); say it in the child's language, as the
  // kiosk does.
  _avatarReq(req, opt) {
    // Newer backends send the rule as data; older ones only the English text.
    const t = opt && opt.unlock_type, v = opt && Number(opt.unlock_value);
    if (t && Number.isFinite(v)) {
      if (t === "level") return this._t("kiosk.avatar_req_level", { value: __tmNum(this.hass, v) });
      if (t === "points") return this._t("kiosk.avatar_req_points", { value: __tmNum(this.hass, v), pointsName: this._pointsNameFor() });
      if (t === "streak") return this._t(v === 1 ? "kiosk.avatar_req_streak_one" : "kiosk.avatar_req_streak", { value: __tmNum(this.hass, v) });
    }
    const s = String(req || "");
    let m = /^Level (\d+)$/.exec(s);
    if (m) return this._t("kiosk.avatar_req_level", { value: __tmNum(this.hass, Number(m[1])) });
    m = /^(\d+) earned$/.exec(s);
    if (m) return this._t("kiosk.avatar_req_points", { value: __tmNum(this.hass, Number(m[1])), pointsName: this._pointsNameFor() });
    m = /^(\d+)-day streak$/.exec(s);
    if (m) return this._t(Number(m[1]) === 1 ? "kiosk.avatar_req_streak_one" : "kiosk.avatar_req_streak", { value: __tmNum(this.hass, Number(m[1])) });
    return s;
  }

  _renderAvatarPicker(child, options) {
    return html`
      <div class="avatar-picker">
        ${options.map(o => html`
          <button class="avatar-opt ${o.unlocked ? '' : 'locked'} ${o.icon === child.avatar ? 'current' : ''}"
                  ?disabled=${!o.unlocked}
                  title="${o.unlocked ? (window.__taskmate_avatar_label ? window.__taskmate_avatar_label(this.hass, o) : (o.label || '')) : (o.requirement ? this._t('kiosk.avatar_locked_req', { requirement: this._avatarReq(o.requirement, o) }) : this._t('child.avatar_locked'))}"
                  @click=${o.unlocked ? () => this._chooseAvatar(child, o.icon) : null}>
            <ha-icon icon="${o.unlocked ? o.icon : 'mdi:lock'}"></ha-icon>
            ${o.label ? html`<span>${window.__taskmate_avatar_label ? window.__taskmate_avatar_label(this.hass, o) : o.label}</span>` : ''}
          </button>
        `)}
      </div>
    `;
  }

  async _chooseAvatar(child, icon) {
    this._avatarPickerOpen = false;
    this.requestUpdate();
    if (icon === child.avatar) return;
    try {
      await this.hass.callService('taskmate', 'choose_avatar', {
        child_id: this.config.child_id,
        icon,
      });
    } catch (err) {
      if (this.hass.callService) {
        this.hass.callService('persistent_notification', 'create', {
          title: 'TaskMate',
          message: this._t('child.avatar_change_failed'),
        });
      }
    }
  }

  /**
   * Play a completion sound.
   *
   * Delegates to the shared engine in taskmate-sounds.js — this card used to
   * carry its own copy of every synthesised sound, which drifted out of sync
   * with the other copy in taskmate-config-sounds.js.
   *
   * @param {string} soundName - built-in name, or "custom:<file>" (#856)
   */
  _playSound(soundName) {
    const engine = window.__taskmate_sounds;
    if (!engine) return;
    engine.play(soundName, this._customSounds());
  }

  /** Uploaded custom sounds (#856). Lives on the chores sensor; the attr
   *  resolver merges it in, so the card reads it off the primary entity. */
  _customSounds() {
    const attrs = (window.__taskmate_attrs && window.__taskmate_attrs(this.hass, this.config?.entity))
      || this.hass?.states?.[this.config?.entity]?.attributes || {};
    return attrs.custom_sounds || [];
  }

  static get styles() {
    const base = css`
      :host {
        display: block;
        --fun-pink: #ff6b9d;
        --fun-purple: #9b59b6;
        --fun-blue: #3498db;
        --fun-green: #2ecc71;
        --fun-yellow: #f1c40f;
        --fun-orange: #e67e22;
        --fun-red: #e74c3c;
        --fun-cyan: #1abc9c;
        /* Warning orange as text: raw it was 2.4:1 on a light card; half
           the theme's text colour takes it past 4.5:1 on light and dark.
           Designed styles redefine it from --tmd-warn below. */
        --tm-ink-warn: color-mix(in srgb, var(--fun-orange) 50%, var(--primary-text-color, #212121));
      }

      /* clip, not hidden: hidden makes the card a scroll container, and the
         sticky undo strip would then stick to the card instead of the screen.
         Browsers without clip (iOS 15) keep hidden and the strip just sits at
         the end of the card. */
      ha-card, ha-card.tmd { overflow: hidden; overflow: clip; }

      /* ── Set times (several times a day) — shared by every design. The
         tokens fall back to classic colours; designed styles supply --tmd-*. ── */
      .tm-st-line { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; margin-top: 3px; font-size: 0.82em; }
      .tm-st-name { font-weight: 600; }
      .tm-st-of { opacity: 0.75; }
      .tm-st-state { font-weight: 700; border-radius: 999px; padding: 1px 8px; font-size: 0.92em; }
      .tm-st-state.st-now { background: color-mix(in srgb, var(--tmd-accent, var(--primary-color, #0a76a6)) 16%, transparent); color: var(--tmd-accent, var(--primary-color, #0a76a6)); }
      .tm-st-state.st-later { background: color-mix(in srgb, currentColor 10%, transparent); }
      .tm-st-state.st-missed { background: color-mix(in srgb, var(--tmd-bad, #c4282e) 15%, transparent); color: var(--tmd-bad, #c4282e); }
      .tm-st-state.st-done, .tm-st-state.st-pending { background: color-mix(in srgb, var(--tmd-good, #157a47) 15%, transparent); color: var(--tmd-good, #157a47); }
      .tm-st-pills { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; margin-top: 6px; }
      .tm-st-count { font-size: 0.8em; opacity: 0.8; margin-inline-end: 2px; }
      .tm-st-pill {
        display: inline-flex; align-items: center; gap: 5px; min-height: 32px;
        border: 2px solid var(--tmd-border, var(--divider-color, rgba(0,0,0,0.15)));
        border-radius: 999px; padding-block: 3px; padding-inline: 5px 10px; background: var(--tmd-surface, var(--card-background-color, #fff));
        color: inherit; font: inherit; font-size: 0.8em; font-weight: 600; cursor: pointer;
      }
      .tm-st-pill small { font-weight: 400; opacity: 0.75; }
      .tm-st-pill:disabled { cursor: not-allowed; }
      .tm-st-dot { width: 18px; height: 18px; border-radius: 50%; border: 2px solid currentColor; display: grid; place-items: center; font-size: 11px; line-height: 1; opacity: 0.8; }
      .tm-st-pill.st-now { border-color: var(--tmd-accent, var(--primary-color, #0a76a6)); color: var(--tmd-accent, var(--primary-color, #0a76a6)); }
      .tm-st-pill.st-later { opacity: 0.65; border-style: dashed; }
      .tm-st-pill.st-missed { border-color: color-mix(in srgb, var(--tmd-bad, #c4282e) 45%, transparent); color: var(--tmd-bad, #c4282e); }
      .tm-st-pill.st-done, .tm-st-pill.st-pending { border-color: color-mix(in srgb, var(--tmd-good, #157a47) 50%, transparent); color: var(--tmd-good, #157a47); }
      .tm-st-pill.st-done .tm-st-dot { background: var(--tmd-good, #157a47); border-color: var(--tmd-good, #157a47); color: #fff; opacity: 1; }

      /* ── Header — matches overview/weekly/streak card style ── */
      .card-header {
        display: flex;
        align-items: center;
        justify-content: space-between;
        padding: 14px 18px;
        background: var(--taskmate-header-bg, #9b59b6);
        color: var(--tmd-hd-text, white);
        gap: 12px;
        min-width: 0;
      }

      .header-left {
        display: flex;
        align-items: center;
        gap: 12px;
        min-width: 0;
        flex: 1;
      }

      .avatar-container {
        width: 48px;
        height: 48px;
        min-width: 48px;
        border-radius: 50%;
        background: rgba(var(--tmd-hd-ink, 255,255,255), 0.15);
        border: 2px solid rgba(var(--tmd-hd-ink, 255,255,255), 0.3);
        display: flex;
        align-items: center;
        justify-content: center;
        flex-shrink: 0;
      }

      .avatar-container ha-icon {
        --mdc-icon-size: 30px;
        color: var(--tmd-hd-text, white);
      }

      .avatar-clickable { cursor: pointer; position: relative; }
      .avatar-edit-dot {
        position: absolute; bottom: -2px; inset-inline-end: -2px;
        width: 18px; height: 18px; border-radius: 50%;
        background: rgba(0,0,0,0.45); display: flex; align-items: center; justify-content: center;
      }

      /* Designed-header avatar wrapper: mirror of the classic avatar-container
         so the picker works under every design, not just classic. The picker
         itself (.avatar-picker) is absolute, so the header is the positioned
         anchor. Base styles here win over the shared kit's .tmd-hd because the
         card includes them after the kit in static styles(). */
      .tmd-hd { position: relative; }
      /* Header subtitle at full strength (at 85% white read 3.5-3.9:1 on the band),
         and no smaller than 12px. */
      :host([data-tm-design]) .tmd-hd .tt small { opacity: 1; }
      :host([data-tm-design]:not([data-tm-design="graphite"])) .tmd-hd .tt small { font-size: 12px; }
      /* Playroom's band faded toward white, taking white text to 3:1 at the
         light end; it fades to a deeper shade of the same colour instead. */
      :host([data-tm-design="playroom"]) .tmd-hd {
        background: linear-gradient(135deg, var(--hd, var(--tmd-accent)), color-mix(in srgb, var(--hd, var(--tmd-accent)) 80%, #000));
      }
      .tmd-av-wrap { position: relative; display: inline-flex; align-items: center; flex: none; }
      .tmd-av-wrap.avatar-clickable { cursor: pointer; }
      .tmd-av-edit {
        position: absolute; bottom: -2px; inset-inline-end: -2px;
        width: 15px; height: 15px; border-radius: 50%;
        background: var(--tmd-accent, #7c3aed); color: #fff;
        display: grid; place-items: center;
        box-shadow: 0 1px 3px rgba(0,0,0,0.3);
      }
      .tmd-av-edit ha-icon { --mdc-icon-size: 10px; color: #fff; }
      .avatar-edit-dot ha-icon { --mdc-icon-size: 12px; color: white; }
      .avatar-picker {
        position: absolute; z-index: 20; margin-top: 56px;
        background: var(--card-background-color, #fff);
        border: 1px solid var(--divider-color, rgba(0,0,0,0.12));
        border-radius: 12px; padding: 10px; box-shadow: 0 8px 24px rgba(0,0,0,0.18);
        display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px; max-width: 280px;
      }
      .avatar-opt {
        display: flex; flex-direction: column; align-items: center; gap: 2px;
        border: 1px solid var(--divider-color, rgba(0,0,0,0.12)); border-radius: 10px;
        background: var(--secondary-background-color, #f5f5f5);
        padding: 8px 4px; cursor: pointer; color: var(--primary-text-color, #222);
        font-size: 10px; line-height: 1.1;
      }
      .avatar-opt ha-icon { --mdc-icon-size: 24px; color: var(--primary-text-color, #222); }
      .avatar-opt.current { border-color: var(--primary-color, #9b59b6); box-shadow: 0 0 0 2px var(--primary-color, #9b59b6) inset; }
      .avatar-opt.locked { opacity: 0.45; cursor: not-allowed; }

      .child-name-container {
        min-width: 0;
        flex: 1;
        overflow: hidden;
      }

      .child-name {
        font-size: 1.15rem;
        font-weight: 700;
        color: var(--tmd-hd-text, white);
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
      }
      .child-level {
        display: flex;
        align-items: center;
        gap: 6px;
        margin-top: 4px;
      }
      /* A scrim of the opposite polarity to the header text (dark behind
         white, light behind dark ink): a scrim matching the text took
         "Lvl 29" down to 3:1. */
      .level-badge {
        font-size: 12px;
        font-weight: 800;
        letter-spacing: .03em;
        color: var(--tmd-hd-text, white);
        background: rgba(var(--tmd-hd-scrim, 0, 0, 0), 0.2);
        padding: 1px 8px;
        border-radius: 999px;
        white-space: nowrap;
      }
      .level-xp-track {
        flex: 1;
        max-width: 90px;
        height: 5px;
        border-radius: 999px;
        background: rgba(var(--tmd-hd-ink, 255, 255, 255), 0.25);
        overflow: hidden;
      }
      .level-xp-fill {
        height: 100%;
        border-radius: 999px;
        background: var(--tmd-hd-text, white);
        transition: width 0.4s ease;
      }

      /* Points pill — right side of header, compact like overview card */
      .points-display {
        display: flex;
        align-items: center;
        gap: 6px;
        background: rgba(var(--tmd-hd-scrim, 0,0,0), 0.15);
        border: 1px solid rgba(var(--tmd-hd-ink, 255,255,255), 0.25);
        padding: 6px 12px;
        border-radius: 20px;
        flex-shrink: 0;
        white-space: nowrap;
      }

      .stars-row {
        display: flex;
        align-items: center;
        gap: 6px;
      }

      .stars-section {
        display: flex;
        align-items: center;
        gap: 4px;
        min-width: 0;
        flex-shrink: 1;
      }

      .stars-value {
        font-size: 1.1rem;
        font-weight: 800;
        line-height: 1;
        display: flex;
        align-items: center;
        gap: 3px;
        white-space: nowrap;
        color: var(--tmd-hd-text, white);
      }

      .stars-value.my-stars { color: var(--tmd-hd-text, white); }

      .stars-value.waiting-stars {
        color: var(--tmd-hd-text, white);
        font-size: 0.9rem;
      }

      .stars-value ha-icon { --mdc-icon-size: 16px; flex-shrink: 0; }

      .stars-value.my-stars ha-icon { color: var(--fun-yellow); }
      .stars-value.waiting-stars ha-icon { color: var(--fun-orange); }

      .stars-label {
        font-size: 0.6rem;
        font-weight: 600;
        text-transform: uppercase;
        letter-spacing: 0.5px;
        white-space: nowrap;
        color: rgba(var(--tmd-hd-ink, 255,255,255), 0.7);
        display: none;
      }

      .stars-divider {
        width: 1px;
        height: 18px;
        background: rgba(var(--tmd-hd-ink, 255,255,255), 0.35);
        margin: 0 4px;
        flex-shrink: 0;
      }

      /* Chores container */
      .chores-container {
        padding: 16px;
        display: flex;
        flex-direction: column;
        gap: 10px;
        background: var(--card-background-color, #fff);
        min-height: 100px;
      }

      .section-title {
        font-size: 1.4rem;
        font-weight: 700;
        color: var(--fun-purple);
        /* Plain purple was 3.7:1 on a dark theme's card. */
        color: color-mix(in srgb, var(--fun-purple) 75%, var(--primary-text-color, #212121));
        display: flex;
        align-items: center;
        gap: 10px;
        margin-bottom: 12px;
        padding: 4px 0;
        /* A long countdown ("Neue Aufgaben in 23 Std. 26 Min.") drops under
           the title instead of running off the card's edge. */
        flex-wrap: wrap;
        row-gap: 4px;
      }

      .section-title ha-icon { --mdc-icon-size: 28px; }

      .section-title-text { flex: 1; }

      /* Practising chores (#1262): their own section first. */
      .tm-practising-head { color: var(--tmd-c3, #1abc9c); }
      .tm-practising-tag {
        font-size: 11px; font-weight: 700; line-height: 1.3; padding: 2px 8px; border-radius: 999px;
        background: color-mix(in srgb, currentColor 14%, transparent);
        color: color-mix(in srgb, currentColor 70%, var(--primary-text-color, #212121));
        font-family: inherit;
      }

      /* Individual chore card - optimized for tablet touch, ENTIRE ROW IS CLICKABLE */
      .chore-card {
        background: var(--card-background-color, #fff);
        border-radius: 20px;
        padding: 16px 18px;
        display: flex;
        flex-direction: row;
        align-items: center;
        justify-content: space-between;
        flex-wrap: nowrap;
        gap: 12px;
        box-shadow: 0 3px 10px rgba(0, 0, 0, 0.08);
        border: 3px solid transparent;
        transition: transform 0.15s ease, box-shadow 0.15s ease, background 0.15s ease;
        position: relative;
        overflow: hidden;
        min-height: 68px;
        -webkit-user-select: none;
        user-select: none;
        -webkit-tap-highlight-color: transparent;
        cursor: pointer;
        box-sizing: border-box;
      }

      /* nth-of-type, not nth-child: the span.tm-row-acts strip under a row
         must not shift the colour cycle (every other sibling here is a div). */
      .chore-card:nth-of-type(odd) {
        border-color: var(--fun-blue);
        background: var(--card-background-color, #fff);
        background: color-mix(in srgb, var(--fun-blue) 10%, var(--card-background-color, #fff));
      }

      .chore-card:nth-of-type(even) {
        border-color: var(--fun-pink);
        background: var(--card-background-color, #fff);
        background: color-mix(in srgb, var(--fun-pink) 10%, var(--card-background-color, #fff));
      }

      .chore-card:nth-of-type(3n) {
        border-color: var(--fun-green);
        background: var(--card-background-color, #fff);
        background: color-mix(in srgb, var(--fun-green) 10%, var(--card-background-color, #fff));
      }

      .chore-card:nth-of-type(4n) {
        border-color: var(--fun-orange);
        background: var(--card-background-color, #fff);
        background: color-mix(in srgb, var(--fun-orange) 10%, var(--card-background-color, #fff));
      }

      /* Touch/hover feedback - works for both touch and mouse */
      .chore-card:active {
        transform: scale(0.98);
        box-shadow: 0 2px 10px rgba(0, 0, 0, 0.1);
      }
      .chore-card:focus {
        outline: none;
      }
      .chore-card:focus-visible {
        outline: 2px solid var(--primary-color, #2196f3);
        outline-offset: 2px;
      }

      @media (hover: hover) {
        .chore-card:hover {
          transform: scale(1.02);
          box-shadow: 0 6px 20px rgba(0, 0, 0, 0.15);
        }
      }

      .chore-card.loading {
        opacity: 0.6;
        pointer-events: none;
      }

      .chore-card.celebrating {
        animation: celebrate-wiggle 0.5s ease-in-out;
      }

      @keyframes celebrate-wiggle {
        0%, 100% { transform: rotate(0deg); }
        25% { transform: rotate(-3deg); }
        75% { transform: rotate(3deg); }
      }

      .chore-info {
        display: flex;
        align-items: center;
        gap: 12px;
        flex: 1;
        min-width: 0;
        overflow: hidden;
      }

      /* Chore number wrapper — holds the number-or-picture badge */
      .chore-number-wrapper {
        display: flex;
        align-items: center;
        gap: 12px;
        position: relative;
      }

      /* Fun chore number badge */
      .chore-number-badge {
        width: 38px;
        height: 38px;
        min-width: 38px;
        border-radius: 50%;
        display: flex;
        align-items: center;
        justify-content: center;
        font-size: 1.3rem;
        font-weight: 800;
        color: white;
        text-shadow: 1px 1px 2px rgba(0, 0, 0, 0.2);
        box-shadow: 0 3px 8px rgba(0, 0, 0, 0.2), inset 0 2px 4px rgba(255, 255, 255, 0.3);
        transform: rotate(-5deg);
        transition: transform 0.2s ease;
        font-family: 'Comic Sans MS', 'Chalkboard SE', 'Marker Felt', sans-serif;
        flex-shrink: 0;
      }

      /* A chore picture sits where the digit would, so it has to carry the
         same white-on-colour weight the numeral gets from its text-shadow. */
      /* Uploaded chore pictures (#750). min-width/min-height:0 is load-bearing:
         grid and flex items default to min-*:auto, whose content-based minimum
         is the image's intrinsic aspect ratio, so without it a PORTRAIT photo
         overflows a square slot (measured 64x90 in a 64x64 pre-reader tile)
         because that minimum beats height:100%. Landscape photos hide it. */
      .chore-badge-img {
        width: 100%; height: 100%; min-width: 0; min-height: 0;
        object-fit: cover; border-radius: inherit; display: block;
      }
      .tmd-glyph-img {
        width: 1.4em; height: 1.4em; min-width: 0; min-height: 0;
        object-fit: cover; border-radius: 6px; display: block;
      }
      .pre-tile-icon img {
        width: 100%; height: 100%; min-width: 0; min-height: 0;
        object-fit: cover; border-radius: 12px; display: block;
      }

      .chore-number-badge ha-icon {
        --mdc-icon-size: 22px;
        color: #fff;
        filter: drop-shadow(1px 1px 2px rgba(0, 0, 0, 0.25));
      }

      .chore-card:hover .chore-number-badge {
        transform: rotate(5deg) scale(1.1);
      }

      /* Cycle through fun colors for number badges. Each fill is deep enough
         for its white digit to reach 4.5:1 at both gradient ends; yellow
         can't be, so it keeps its brightness and takes a dark digit. */
      .chore-number-badge.color-0 { background: linear-gradient(135deg, #bf5076 0%, #bf3061 100%); } /* Pink */
      .chore-number-badge.color-1 { background: linear-gradient(135deg, #2a7aaf 0%, #216694 100%); } /* Blue */
      .chore-number-badge.color-2 { background: linear-gradient(135deg, #1e8549 0%, #19713e 100%); } /* Green */
      .chore-number-badge.color-3 { background: linear-gradient(135deg, #ac5e1a 0%, #9e3f00 100%); } /* Orange */
      .chore-number-badge.color-4 { background: linear-gradient(135deg, #9b59b6 0%, #8e44ad 100%); } /* Purple */
      .chore-number-badge.color-5 { background: linear-gradient(135deg, #12846d 0%, #0f705d 100%); } /* Teal */
      .chore-number-badge.color-6 { background: linear-gradient(135deg, #f1c40f 0%, #f39c12 100%); color: #3d2c00; text-shadow: none; } /* Yellow */
      .chore-number-badge.color-7 { background: linear-gradient(135deg, #d04436 0%, #ad3327 100%); } /* Red */

      /* Completed state for number badge: muted, but the digit stays legible. */
      .chore-card.completed .chore-number-badge {
        filter: saturate(0.5);
      }

      /* Checkbox for chore completion */
      .chore-checkbox {
        width: 40px;
        height: 40px;
        min-width: 40px;
        border-radius: 10px;
        border: 3px solid var(--divider-color, #bdc3c7);
        background: var(--card-background-color, #fff);
        display: flex;
        align-items: center;
        justify-content: center;
        box-shadow: 0 2px 6px rgba(0, 0, 0, 0.1);
        transition: all 0.2s ease;
        flex-shrink: 0;
        align-self: center;
      }

      .chore-checkbox ha-icon {
        --mdc-icon-size: 24px;
        color: transparent;
        transition: all 0.2s ease;
      }

      /* Unchecked state - hover effect */
      .chore-card:not(.completed):hover .chore-checkbox {
        border-color: var(--fun-green);
        background: rgba(46, 204, 113, 0.1);
      }

      /* Checked state */
      .chore-card.completed .chore-checkbox {
        border-color: var(--fun-green);
        background: linear-gradient(135deg, #2ecc71 0%, #27ae60 100%);
        box-shadow: 0 3px 10px rgba(46, 204, 113, 0.4);
      }

      .chore-card.completed .chore-checkbox ha-icon {
        color: white;
      }

      .chore-details {
        display: flex;
        flex-direction: column;
        gap: 6px;
        flex: 1;
        min-width: 0; /* Allow text truncation */
      }

      .chore-name {
        font-size: 1.2rem;
        font-weight: 700;
        color: var(--primary-text-color);
        line-height: 1.2;
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
      }

      /* A standard row's name wraps to a second line before it clips, as the
         designed rows' names do, so "Empty the dishwasher and put…" still
         says which job it is. overflow-wrap breaks a long compound or a
         pasted link that has no space to wrap at. */
      .chore-card .chore-details > .chore-name {
        display: -webkit-box; -webkit-box-orient: vertical;
        -webkit-line-clamp: 2; line-clamp: 2;
        white-space: normal; text-overflow: clip; overflow-wrap: anywhere; line-height: 1.25;
      }

      .chore-description {
        font-size: max(12px, 0.82rem);
        color: var(--secondary-text-color);
        line-height: 1.3;
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
        margin-top: 1px;
      }

      .difficulty-badge {
        display: inline-block;
        align-self: flex-start;
        font-size: 12px;
        font-weight: 600;
        text-transform: capitalize;
        padding: 1px 8px;
        border-radius: 9px;
        margin-top: 2px;
      }
      .difficulty-easy { background: rgba(76, 175, 80, 0.16); color: #1b5e20; }
      .difficulty-hard { background: rgba(244, 67, 54, 0.16); color: #a31515; }
      .difficulty-medium { background: rgba(255, 152, 0, 0.16); color: #9a3f00; }

      .swap-section { margin-top: 14px; }
      .swap-row {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 10px;
        padding: 8px 12px;
        border: 1px dashed var(--divider-color, #e0e0e0);
        border-radius: 12px;
        margin-bottom: 6px;
      }
      .swap-info { min-width: 0; }
      .swap-info .chore-name { font-size: 1rem; }
      .swap-info .chore-points { font-size: 0.8rem; opacity: 0.8; }
      .swap-btn {
        flex-shrink: 0;
        border: none;
        border-radius: 10px;
        padding: 8px 14px;
        font-weight: 600;
        cursor: pointer;
        background: var(--primary-color, #9b59b6);
        color: #fff;
        display: inline-flex;
        align-items: center;
        gap: 4px;
      }
      .swap-btn[disabled] { opacity: 0.6; cursor: default; }
      .swap-btn.requested { background: var(--success-color, #4caf50); }

      /* Orange text on the tinted rows was 2.6:1; mixing in the theme's text
         colour deepens it on light themes and lifts it on dark ones. */
      .chore-points {
        display: flex;
        align-items: center;
        gap: 6px;
        font-size: 1rem;
        color: #8d5422;
        color: color-mix(in srgb, var(--fun-orange) 55%, var(--primary-text-color, #212121));
        font-weight: 600;
        margin-top: 2px;
      }

      .chore-points ha-icon {
        --mdc-icon-size: 18px;
        color: var(--fun-yellow);
      }

      @keyframes spin {
        from { transform: rotate(0deg); }
        to { transform: rotate(360deg); }
      }

      /* Chore not due today — dimmed/greyed */
      .chore-card.not-due-today {
        filter: grayscale(0.6);
        pointer-events: none;
      }

      /* Recurring chore not yet available — dimmed/greyed */
      .chore-card.recurrence-unavailable {
        filter: grayscale(0.6);
        pointer-events: none;
      }

      /* Time period elapsed without completion — dimmed/greyed */
      .chore-card.time-elapsed {
        filter: grayscale(0.6);
        pointer-events: none;
      }

      /* First-come chore claimed by a sibling today — dimmed/greyed, same
         treatment as recurrence-unavailable (first_come_claimed_mode: dim) */
      .chore-card.first-come-unavailable {
        filter: grayscale(0.6);
        pointer-events: none;
      }

      .first-come-label {
        display: inline-flex;
        align-items: center;
        gap: 3px;
        font-size: 12px;
        font-weight: 600;
        color: var(--secondary-text-color);
        color: color-mix(in srgb, var(--secondary-text-color, #727272) 50%, var(--primary-text-color, #212121));
        background: color-mix(in srgb, var(--primary-text-color, #212121) 8%, transparent);
        border-radius: 8px;
        padding: 1px 6px;
        margin-top: 3px;
      }

      .first-come-label ha-icon { --mdc-icon-size: 12px; }

      /* Teamwork chores (#928): joiners' avatars + "2 / 3 joined". Shared by
         the classic row, the designed rows (as a .tmd-tag) and pre-reader
         tiles, so every colour carries a classic fallback. */
      .tm-team {
        display: inline-flex; align-items: center; gap: 5px;
        font-size: 0.72rem; font-weight: 700;
        color: var(--secondary-text-color);
        max-width: 100%;
      }
      .tm-team.team-label {
        background: color-mix(in srgb, var(--primary-text-color, #212121) 8%, transparent);
        border-radius: 999px; padding-block: 2px; padding-inline: 3px 8px; margin-top: 3px;
      }
      .tm-team.mine { color: var(--tmd-good, #2e7d32); }
      .tm-team.tmd-tag { padding-block: 2px; padding-inline: 2px 7px; }
      .tm-team-avs { display: inline-flex; }
      .tm-team-avs:empty { display: none; }
      .tm-team-av {
        width: 18px; height: 18px; border-radius: 50%;
        display: inline-grid; place-items: center; overflow: hidden;
        background: var(--ac, #7e57c2); color: #fff;
        font-size: 10px; font-weight: 800; line-height: 1;
        border: 2px solid var(--card-background-color, #fff);
        margin-inline-start: -5px;
      }
      .tm-team-av:first-child { margin-inline-start: 0; }
      .tm-team-av img { width: 100%; height: 100%; object-fit: cover; }
      .tm-team-av ha-icon { --mdc-icon-size: 12px; }
      .tm-team-txt { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
      /* Joined but the team isn't full: a half-way state between the empty
         box and the solid green "done" one. */
      .chore-checkbox.team ha-icon { color: var(--secondary-text-color, #7f8c8d); }
      .chore-checkbox.team-joined { border-color: var(--fun-green); background: rgba(46, 204, 113, 0.16); }
      .chore-checkbox.team-joined ha-icon { color: var(--fun-green); }
      .pre-tile-team { justify-content: center; font-size: 0.7rem; }

      /* Locked preview — chore is visible but not yet claimable because its
         time-of-day window has not started. Dim with a padlock badge. */
      .chore-card.chore-locked {
        filter: grayscale(0.5);
        cursor: not-allowed;
      }
      .chore-card.chore-locked .chore-lock-icon {
        color: var(--secondary-text-color);
      }

      .recurrence-label {
        display: inline-flex;
        align-items: center;
        gap: 3px;
        font-size: 12px;
        font-weight: 600;
        color: var(--secondary-text-color);
        color: color-mix(in srgb, var(--secondary-text-color, #727272) 50%, var(--primary-text-color, #212121));
        background: color-mix(in srgb, var(--primary-text-color, #212121) 8%, transparent);
        border-radius: 8px;
        padding: 1px 6px;
        margin-top: 3px;
      }

      .recurrence-label ha-icon { --mdc-icon-size: 12px; }

      /* Dependency-blocked (#793). Under dim the row stays readable so a child
         can see what unlocks next; show leaves it looking normal, but either
         way the tap is refused in the handler. */
      .chore-card.dependency-blocked {
        filter: grayscale(0.5);
      }
      /* Locked rows stay visibly dimmed, but only the decoration fades (the
         number badge and the checkbox); the text keeps its full contrast. */
      .chore-card:is(.not-due-today, .recurrence-unavailable, .time-elapsed, .first-come-unavailable, .chore-locked, .dependency-blocked)
        :is(.chore-number-wrapper, .chore-checkbox, .chore-points ha-icon) { opacity: 0.45; }
      .dependency-label {
        display: inline-flex;
        align-items: center;
        gap: 3px;
        font-size: 12px;
        font-weight: 600;
        color: var(--secondary-text-color);
        color: color-mix(in srgb, var(--secondary-text-color, #727272) 50%, var(--primary-text-color, #212121));
      }
      .dependency-label ha-icon { --mdc-icon-size: 12px; }

      /* Surprise inspections (#981). Shared by every design: the tokens fall
         back to the classic colours, so classic renders them unchanged. */
      .tm-insp-banner {
        display: flex; align-items: center; gap: 12px;
        margin: 0 12px 10px; padding: 12px 14px;
        border-radius: var(--tmd-r, 16px);
        border: 2px solid var(--ib, #f39c12);
        background: color-mix(in srgb, var(--ib, #f39c12) 16%, var(--tmd-card, var(--card-background-color, #fff)));
        color: var(--tmd-ink, var(--primary-text-color));
      }
      .tm-insp-banner.designed { margin: 0 0 10px; }
      /* Combo chain strip: the running chain and what one more chore earns.
         Still, like the banners: nothing here animates. */
      .tm-combo {
        display: flex; align-items: center; gap: 12px;
        margin: 10px 12px; padding: 10px 14px;
        border-radius: var(--tmd-r, 16px);
        border: 2px solid #f39c12;
        background: rgba(243, 156, 18, 0.16);
        color: var(--tmd-ink, var(--primary-text-color));
      }
      .tm-combo.designed { margin: 0 0 10px; }
      .tm-combo-main { display: flex; flex-direction: column; flex: 1; min-width: 0; }
      .tm-combo-title { font-weight: 800; font-size: 1rem; line-height: 1.25; }
      .tm-combo-hint { font-size: 0.82rem; font-weight: 600; opacity: 0.85; overflow-wrap: anywhere; }
      .tm-combo-links { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: 4px; flex: none; max-width: 45%; }
      .tm-combo-links i {
        width: 24px; height: 24px; border-radius: 50%; box-sizing: border-box;
        display: grid; place-items: center;
        font-style: normal; font-size: 12px; font-weight: 800;
        background: #f39c12; color: #3a2500; border: 2px solid #f39c12;
      }
      .tm-combo-links i.off { background: transparent; color: inherit; opacity: 0.6; }
      .tm-insp-banner.is-open { --ib: #f39c12; }
      .tm-insp-banner.is-passed { --ib: var(--tmd-good, #2ecc71); }
      .tm-insp-banner.is-redo { --ib: #e67e22; }
      .tm-insp-banner.is-failed { --ib: var(--tmd-dim, #9aa3ad); border-width: 1px; }
      .tm-insp-bi {
        width: 40px; height: 40px; border-radius: 12px; flex: none;
        display: grid; place-items: center; color: #fff; background: var(--ib, #f39c12);
      }
      .tm-insp-bi ha-icon { --mdc-icon-size: 24px; }
      .tm-insp-bt { display: flex; flex-direction: column; min-width: 0; }
      .tm-insp-title { font-weight: 800; font-size: 1rem; line-height: 1.25; }
      .tm-insp-sub { font-size: 0.82rem; font-weight: 600; opacity: 0.85; overflow-wrap: anywhere; }
      .tm-insp-tag {
        display: inline-flex; align-items: center; gap: 3px; margin-block: 3px 0; margin-inline: 0 4px;
        padding: 1px 8px; border-radius: 999px; font-size: 0.7rem; font-weight: 800;
        color: #fff; background: #f39c12; white-space: nowrap; vertical-align: middle;
        width: fit-content; align-self: flex-start;
      }
      .tm-insp-tag ha-icon { --mdc-icon-size: 12px; }
      .tm-insp-tag.is-passed { background: #f1c40f; color: #5a4300; }
      .tm-insp-tag.is-redo { background: #e67e22; }
      .tm-insp-tag.is-failed { background: var(--tmd-dim, #7f8c8d); }
      .chore-card.tm-insp-row-open, .tm-insp-row-open { outline: 2px dashed #f39c12; outline-offset: -2px; }
      /* The chore a printed QR code opened this page for: a still ring, drawn
         inside the row so no clipping parent can cut it off. */
      .chore-card.tm-scanned, .tm-scanned {
        outline: 4px solid var(--tmd-accent, var(--primary-color, #03a9f4)); outline-offset: -4px;
      }
      .chore-card.tm-insp-row-passed, .tm-insp-row-passed { box-shadow: inset 0 0 0 2px #f1c40f; }
      .tm-insp-note {
        margin: 3px 0 2px; padding: 4px 8px; border-radius: 8px;
        font-size: 0.75rem; font-weight: 600; line-height: 1.3;
        white-space: normal; overflow-wrap: anywhere;
        background: rgba(230, 126, 34, 0.14); color: #b35900;
      }
      .tm-insp-note ha-icon { --mdc-icon-size: 13px; }
      .tm-insp-note.designed { color: var(--tmd-ink, #b35900); background: color-mix(in srgb, #e67e22 16%, transparent); }
      .tm-insp-cele {
        position: relative; text-align: center; color: #fff;
        padding: 28px 34px 22px; border-radius: 28px; max-width: 320px; margin: 16px;
        background: linear-gradient(160deg, #f5b301, #e67e22);
        box-shadow: 0 18px 50px rgba(0, 0, 0, 0.35);
        font-family: var(--tmd-font, inherit);
      }
      .tm-insp-cele-mag {
        width: 76px; height: 76px; margin: 0 auto 10px; border-radius: 50%;
        display: grid; place-items: center; background: rgba(255, 255, 255, 0.22);
      }
      .tm-insp-cele-mag ha-icon { --mdc-icon-size: 46px; }
      .tm-insp-cele-title { font-size: 1.7rem; font-weight: 900; }
      .tm-insp-cele-msg { font-size: 1rem; font-weight: 600; opacity: 0.92; margin-top: 2px; }
      .tm-insp-cele-big { font-size: 2.4rem; font-weight: 900; margin: 10px 0 4px; display: flex; align-items: center; justify-content: center; gap: 6px; }
      .tm-insp-cele-big ha-icon { --mdc-icon-size: 34px; }
      .tm-insp-cele-note { font-style: italic; font-weight: 600; background: rgba(255, 255, 255, 0.18); border-radius: 12px; padding: 8px 12px; overflow-wrap: anywhere; }
      .tm-insp-cele-btn {
        margin-top: 16px; padding: 10px 28px; border: 0; border-radius: 999px; cursor: pointer;
        font: inherit; font-weight: 800; font-size: 1rem; color: #fff; background: rgba(255, 255, 255, 0.28);
      }

      /* Reject reason (#976): a parent's "why" on a chore they sent back. */
      /* Handover note: what the last child left for whoever has the chore now. */
      .tm-handover-note {
        margin: 3px 0 2px;
        padding: 4px 8px;
        border-radius: 8px;
        font-size: 0.75rem;
        font-weight: 600;
        line-height: 1.3;
        white-space: normal;
        overflow-wrap: anywhere;
        background: rgba(33, 150, 243, 0.12);
        color: var(--tmd-ink, var(--primary-text-color, #33373d));
      }
      .tm-handover-note.pre { margin: 8px 0 0; font-size: 0.85rem; }
      .pre-tile-handover { font-size: 1rem; line-height: 1; }
      .tm-handover-count { text-align: end; font-size: 0.75rem; font-weight: 600; margin-top: 4px;
        color: var(--secondary-text-color, #6b6f76); font-variant-numeric: tabular-nums; }
      .tm-reject-note {
        margin: 3px 0 2px;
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

      /* Recurring chore not yet available — dimmed/greyed */
      .chore-card.recurrence-unavailable {
        filter: grayscale(0.6);
        pointer-events: none;
      }

      .recurrence-label {
        display: inline-flex;
        align-items: center;
        gap: 3px;
        font-size: 12px;
        font-weight: 600;
        color: var(--secondary-text-color);
        color: color-mix(in srgb, var(--secondary-text-color, #727272) 50%, var(--primary-text-color, #212121));
        background: color-mix(in srgb, var(--primary-text-color, #212121) 8%, transparent);
        border-radius: 8px;
        padding: 1px 6px;
        margin-top: 3px;
      }

      .recurrence-label ha-icon {
        --mdc-icon-size: 12px;
      }

      /* A reason that wraps ("Do Tidy bedroom first" on a phone) keeps its
         icon beside the first line rather than centred on the block, breaks
         an unbreakable name instead of overflowing, and \`pretty\` keeps a
         lone word off the last line where it can. */
      .dependency-label, .recurrence-label, .first-come-label {
        align-items: flex-start; line-height: 16px; max-width: 100%; box-sizing: border-box;
        overflow-wrap: anywhere; text-wrap: pretty; -webkit-hyphens: auto; hyphens: auto;
      }
      :is(.dependency-label, .recurrence-label, .first-come-label) > ha-icon { flex: none; margin-block-start: 2px; }

      /* Chore card in completed state - faded green styling */
      .chore-card.completed {
        border-style: dashed;
        border-color: var(--fun-green) !important;
        background: linear-gradient(135deg,
          rgba(46, 204, 113, 0.25) 0%,
          rgba(39, 174, 96, 0.35) 100%) !important;
        filter: saturate(0.7);
      }

      .chore-card.completed .chore-name {
        color: var(--primary-text-color);
      }

      .chore-card.completed .chore-points {
        color: var(--primary-text-color);
      }

      /* Done but waiting for a parent to approve: amber, not the paid green. */
      .chore-card.completed.awaiting {
        opacity: 1;
        filter: none;
        border-color: var(--warning-color, #ff9800) !important;
        background: color-mix(in srgb, var(--warning-color, #ff9800) 14%, var(--card-background-color, #fff)) !important;
      }
      .chore-card.completed.awaiting .chore-checkbox {
        border-color: var(--warning-color, #ff9800);
        background: var(--warning-color, #ff9800);
        box-shadow: none;
      }
      .chore-card.completed.awaiting .chore-checkbox ha-icon { color: #3a2600; }
      .awaiting-label {
        display: inline-flex;
        align-items: center;
        gap: 4px;
        align-self: flex-start;
        font-size: max(12px, 0.86rem);
        font-weight: 700;
        color: var(--primary-text-color);
        background: color-mix(in srgb, var(--warning-color, #ff9800) 22%, transparent);
        border-radius: 8px;
        padding: 2px 8px;
      }
      .awaiting-label ha-icon {
        --mdc-icon-size: 14px;
        color: color-mix(in srgb, var(--warning-color, #ff9800) 65%, var(--primary-text-color, #212121));
      }
      .empty-state.none ha-icon { color: var(--fun-yellow); }

      /* Bonus sub-task cards */
      .chore-card.bonus-subtask {
        margin-inline-start: 24px;
        border-inline-start: 3px solid var(--fun-amber, #f39c12);
        background: linear-gradient(135deg,
          rgba(243, 156, 18, 0.08) 0%,
          rgba(241, 196, 15, 0.12) 100%);
        padding: 8px 12px;
        min-height: unset;
      }

      .chore-card.bonus-subtask .bonus-badge {
        background: linear-gradient(135deg, #f39c12, #f1c40f) !important;
        width: 22px;
        height: 22px;
        min-width: 22px;
        display: flex;
        align-items: center;
        justify-content: center;
      }

      .chore-card.bonus-subtask .bonus-badge ha-icon {
        color: #fff;
      }

      .bonus-name {
        font-size: 0.88em;
      }

      .bonus-label {
        font-size: 0.65em;
        font-weight: 700;
        letter-spacing: 0.5px;
        color: #f39c12;
        background: rgba(243, 156, 18, 0.15);
        padding: 1px 5px;
        border-radius: 3px;
        margin-inline-start: 6px;
      }

      .chore-card.bonus-subtask.completed {
        border-color: var(--fun-green) !important;
        border-inline-start: 3px solid var(--fun-green);
      }

      /* Mandatory chores (#532): red border + tint + left spine + badge. */
      .chore-card.mandatory {
        border-color: var(--fun-red) !important;
        background: color-mix(in srgb, var(--fun-red) 9%, var(--card-background-color, #fff)) !important;
      }
      .chore-card.mandatory::before {
        content: "";
        position: absolute;
        inset-inline-start: 0;
        top: 0;
        bottom: 0;
        width: 6px;
        background: var(--fun-red);
      }
      /* Pre-reader mode (#683) — picture-only, huge targets.
         Colours, border, radius and font come from the --tmd-* tokens, so
         under a designed style the tiles look like that style (light and
         dark). The tokens only exist under a designed style; each fallback is
         the original classic value, so classic tiles are unchanged. */
      .pre-reader-grid {
        display: grid;
        grid-template-columns: repeat(auto-fill, minmax(128px, 1fr));
        gap: 14px;
        padding: 4px 0 8px;
      }
      .pre-tile {
        position: relative;
        display: flex; flex-direction: column;
        align-items: center; justify-content: center; gap: 8px;
        min-height: 140px; padding: 16px 10px;
        border: 3px solid var(--tmd-border, var(--divider-color, #e0e0e0));
        border-radius: var(--tmd-radius, 26px);
        background: var(--tmd-surface, var(--card-background-color, #fff));
        color: var(--tmd-text, var(--primary-text-color));
        box-shadow: var(--tmd-shadow, none);
        font-family: var(--tmd-font-display, inherit); cursor: pointer;
        transition: transform 0.12s ease, border-color 0.12s ease;
      }
      .pre-tile:active { transform: scale(0.96); }
      .pre-tile:focus-visible { outline: 4px solid var(--tmd-accent, var(--primary-color)); outline-offset: 3px; }
      .pre-tile-icon ha-icon { --mdc-icon-size: 64px; color: var(--tmd-accent, var(--primary-color)); }
      .pre-tile-stars { display: flex; gap: 2px; }
      .pre-tile-stars ha-icon { --mdc-icon-size: 18px; color: var(--tmd-gold, #f1c40f); }
      .pre-tile-points {
        display: flex; align-items: center; gap: 4px;
        font-size: 1.15rem; font-weight: 700; color: var(--tmd-text, var(--primary-text-color));
        font-variant-numeric: tabular-nums;
      }
      .pre-tile-points ha-icon { --mdc-icon-size: 20px; color: var(--tmd-gold, #f1c40f); }
      .pre-tile-label {
        font-size: 0.85rem; font-weight: 700; text-align: center;
        font-family: var(--tmd-font-body, inherit);
        color: var(--tmd-dim, var(--secondary-text-color)); line-height: 1.2;
      }
      .pre-tile.done {
        border-color: var(--tmd-good, var(--success-color, #2ecc71));
        background: color-mix(in srgb, var(--tmd-good, rgb(46, 204, 113)) 10%, var(--tmd-surface, transparent));
      }
      .pre-tile.done .pre-tile-icon ha-icon { opacity: 0.35; }
      .pre-tile.done .pre-tile-stars { opacity: 0.35; }
      .pre-tile.done .pre-tile-points { opacity: 0.35; }
      .pre-tile-tick, .pre-tile-undo {
        position: absolute; inset: 0;
        display: grid; place-items: center;
        pointer-events: none;
      }
      .pre-tile-tick ha-icon {
        --mdc-icon-size: 72px;
        color: var(--tmd-good, var(--success-color, #2ecc71));
      }
      .pre-tile-emoji { display: block; font-size: 60px; line-height: 64px; height: 64px; }
      .pre-tile.done .pre-tile-emoji { opacity: 0.35; }
      /* Corner badge: a padlock on a locked tile, a curved "back" arrow on a
         done tile a tap will undo. Pictures, so a child who can't read still
         sees why the tile is faded and what tapping a finished one does. */
      .pre-tile-badge {
        position: absolute; inset-block-start: 8px; inset-inline-end: 8px;
        display: grid; place-items: center;
        width: 34px; height: 34px; border-radius: 50%;
        pointer-events: none;
      }
      .pre-tile-badge ha-icon { --mdc-icon-size: 20px; }
      /* Same colour source as the tile itself, so the badge contrasts with
         the tile under every style and theme. */
      .pre-tile-badge.lock {
        background: var(--tmd-text, var(--primary-text-color, #212121));
        color: var(--tmd-surface, var(--card-background-color, #fff));
      }
      .pre-tile-badge.undo {
        background: var(--tmd-surface, var(--card-background-color, #fff));
        color: var(--tmd-good, var(--success-color, #2ecc71));
        border: 2px solid currentColor;
      }
      /* Undo armed (first tap on a done tile): the tick gives way to a big
         undo arrow in the accent colour; a second tap undoes. */
      .pre-tile.undo-armed {
        border-color: var(--tmd-accent, var(--primary-color, #03a9f4));
        background: color-mix(in srgb, var(--tmd-accent, var(--primary-color, #03a9f4)) 12%, var(--tmd-surface, var(--card-background-color, #fff)));
      }
      .pre-tile.undo-armed > :not(.pre-tile-undo) { opacity: 0.25; }
      .pre-tile-undo ha-icon {
        --mdc-icon-size: 76px;
        color: var(--tmd-accent, var(--primary-color, #03a9f4));
      }
      @media (prefers-reduced-motion: no-preference) {
        .pre-tile-undo { animation: tm-pre-undo-in 0.18s ease-out; }
      }
      @keyframes tm-pre-undo-in { from { opacity: 0; transform: scale(0.8); } }
      /* Locked: the picture stays recognisable (greyed, not faded away) and
         the padlock grows so it is the first thing a child sees. */
      .pre-tile.locked { cursor: default; border-style: dashed; }
      .pre-tile.locked > :not(.pre-tile-badge) { opacity: 0.6; filter: grayscale(1); }
      .pre-tile.locked .pre-tile-badge {
        width: 44px; height: 44px; inset-block-start: 6px; inset-inline-end: 6px;
        box-shadow: 0 0 0 3px var(--tmd-surface, var(--card-background-color, #fff));
      }
      .pre-tile.locked .pre-tile-badge ha-icon { --mdc-icon-size: 26px; }
      .pre-tile.done.awaiting {
        border-color: var(--warning-color, #ff9800);
        background: color-mix(in srgb, var(--warning-color, #ff9800) 12%, transparent);
      }
      /* Waiting: one hourglass disc, centred under the chore's picture and
         just overlapping its foot, over a picture that is only slightly
         dimmed. A non-reader still recognises the chore and sees it is
         waiting rather than finished; no full-tile tick, no corner hourglass. */
      .pre-tile.done.awaiting .pre-tile-icon > :is(ha-icon, img, .pre-tile-emoji) { opacity: 0.6; }
      .pre-tile.awaiting .pre-tile-icon { position: relative; }
      .pre-tile-wait {
        position: absolute; inset-inline: 0; inset-block-end: -16px;
        margin-inline: auto;
        width: 40px; height: 40px; border-radius: 50%;
        display: grid; place-items: center;
        background: var(--warning-color, #ff9800);
        box-shadow: 0 0 0 3px var(--card-background-color, #fff), 0 2px 6px rgba(0, 0, 0, 0.2);
        pointer-events: none;
      }
      .pre-tile.done .pre-tile-wait ha-icon { --mdc-icon-size: 24px; color: #3a2600; opacity: 1; }
      /* The corner undo arrow (fix/child-card-pre-reader-tiles) follows the
         waiting colour instead of the finished green. */
      .pre-tile.awaiting .pre-tile-badge.undo {
        color: color-mix(in srgb, var(--warning-color, #ff9800) 60%, var(--primary-text-color, #212121));
      }
      .pre-tile.loading { opacity: 0.6; }
      /* Pre-reader header progress: one dot per chore, filled when done. */
      .tm-pre-dots { display: flex; flex-wrap: wrap; gap: 5px; margin-top: 5px; }
      .tm-pre-dots i {
        width: 12px; height: 12px; border-radius: 50%; box-sizing: border-box;
        border: 2px solid currentColor; opacity: 0.85;
      }
      .tm-pre-dots i.on { background: currentColor; opacity: 1; }
      .child-name-container .tm-pre-dots { color: inherit; }
      /* Choice sets (#1259): "pick at least N of these". The set's chores
         sit only inside its group. Met = solid green; never the red
         mandatory look, since no single chore is owed. */
      .tm-cs { margin: 10px 0 14px; }
      .tm-cs-head {
        display: flex; align-items: center; gap: 10px; padding: 10px 12px;
        border-radius: var(--tmd-radius, 14px);
        background: color-mix(in srgb, var(--tm-child, var(--fun-purple)) 12%, var(--card-background-color, #fff));
        border: 2px dashed color-mix(in srgb, var(--tm-child, var(--fun-purple)) 55%, transparent);
        color: var(--primary-text-color);
      }
      .tm-cs.met .tm-cs-head {
        border-style: solid; border-color: var(--tmd-good, var(--fun-green));
        background: color-mix(in srgb, var(--tmd-good, var(--fun-green)) 12%, var(--card-background-color, #fff));
      }
      .tm-cs-head ha-icon { --mdc-icon-size: 26px; flex: none; color: var(--tm-child, var(--fun-purple)); }
      .tm-cs.met .tm-cs-head ha-icon { color: var(--tmd-good, var(--fun-green)); }
      .tm-cs-text { flex: 1; min-width: 0; }
      .tm-cs-name { font-size: 1.1rem; font-weight: 700; overflow-wrap: anywhere; }
      .tm-cs-sub { font-size: 0.86rem; color: var(--secondary-text-color); }
      .tm-cs-count { text-align: end; flex: none; }
      .tm-cs-count .tm-pre-dots { justify-content: flex-end; margin-top: 0; color: var(--tm-child, var(--fun-purple)); }
      .tm-cs.met .tm-cs-count .tm-pre-dots { color: var(--tmd-good, var(--fun-green)); }
      .tm-cs-group {
        display: flex; flex-direction: column; gap: 0; margin-top: 8px;
        padding-inline-start: 10px; margin-inline-start: 6px;
        border-inline-start: 3px solid color-mix(in srgb, var(--tm-child, var(--fun-purple)) 40%, transparent);
      }
      .tm-cs-other { font-size: 1.05rem; font-weight: 600; color: var(--secondary-text-color); margin: 6px 0 8px; }
      /* Pre-reader: badges as pictures only. The earned badges are rewards a
         child recognises by sight and the next badge is a filling bar, so
         both keep working without the words (aria-label/title keep them). */
      .badge-strip.pre .badge-strip-label, .badge-strip.pre .badge-strip-more,
      .next-badge.pre .next-badge-top, .next-badge.pre .next-badge-nudge,
      .tmd-badges.pre .lbl, .tmd-badges.pre .more,
      .tmd-next-badge.pre .top, .tmd-next-badge.pre .nudge { display: none; }
      .next-badge.pre .next-badge-bar, .tmd-next-badge.pre .bar { height: 10px; }
      /* Pre-reader, classic: with only the generic clock left (no real time
         of day to show), the section line has nothing to say to a child. */
      .section-title.pre-hidden { display: none; }
      .tmd-section.pre ha-icon { --mdc-icon-size: 26px; color: var(--tmd-accent); }

      /* Chore roulette (#677) */
      .roulette {
        display: flex; flex-direction: column; gap: 8px;
        margin: 4px 0 12px;
      }
      /* The --tmd-* tokens only resolve under a designed style; the fallbacks
         are the original classic values, so classic is unchanged. */
      .roulette-btn {
        display: inline-flex; align-items: center; justify-content: center; gap: 8px;
        background: var(--tmd-accent, linear-gradient(135deg, #8e44ad, #c0392b));
        color: #fff; border: 0;
        border-radius: var(--tmd-radius-sm, 14px);
        padding: 12px 16px;
        font-family: var(--tmd-font-display, inherit); font-size: 0.95rem;
        font-weight: 800; cursor: pointer; width: 100%;
      }
      .roulette-btn:disabled { opacity: 0.55; cursor: default; }
      .roulette-btn.is-spinning ha-icon { animation: tm-roulette-spin 0.6s linear infinite; }
      @keyframes tm-roulette-spin { to { transform: rotate(360deg); } }
      .roulette-result {
        display: flex; align-items: center; gap: 8px;
        background: color-mix(in srgb, var(--tmd-accent, #8e44ad) 12%, transparent);
        border: 1px solid color-mix(in srgb, var(--tmd-accent, #8e44ad) 35%, transparent);
        border-radius: var(--tmd-radius-sm, 12px); padding: 8px 12px;
      }
      .roulette-mult {
        background: var(--tmd-accent, #8e44ad); color: #fff;
        border-radius: var(--tmd-radius-sm, 8px); padding: 2px 8px;
        font-weight: 900; font-size: 0.85rem;
      }
      .roulette-name { flex: 1; font-weight: 700; font-size: 0.95rem; }
      .roulette-worth {
        display: inline-flex; align-items: center; gap: 4px;
        font-weight: 800; color: var(--tmd-accent, #8e44ad);
      }
      .roulette-worth ha-icon { --mdc-icon-size: 16px; }
      .roulette-spent {
        text-align: center; font-size: 0.8rem;
        color: var(--tmd-dim, var(--secondary-text-color)); opacity: 0.8;
      }

      /* Reactive-chore countdown (#674). Amber by default, red under 5 min.
         On its own line, not inline in .chore-name — that name ellipsises, and
         a long one clipped the badge down to just the bonus. */
      .deadline-badge {
        display: inline-flex;
        align-items: center;
        gap: 4px;
        margin-top: 4px;
        align-self: flex-start;
        background: rgba(255, 152, 0, 0.18);
        color: #9a4a00;
        font-size: 12px;
        font-weight: 800;
        letter-spacing: 0.02em;
        text-transform: uppercase;
        border-radius: 8px;
        padding: 2px 7px;
        white-space: nowrap;
        width: fit-content;
      }
      /* Early-bird bonus: on its own line like the deadline badge, in the
         card's own text colour on an amber tint so it reads in light and dark. */
      .early-bird-badge {
        display: inline-flex;
        align-items: center;
        gap: 4px;
        margin-top: 4px;
        align-self: flex-start;
        background: rgba(255, 179, 0, 0.24);
        color: var(--primary-text-color);
        font-size: 12px;
        font-weight: 800;
        border-radius: 8px;
        padding: 2px 7px;
        width: fit-content;
        max-width: 100%;
      }
      /* Green bonus: the same shape on a green tint. */
      .green-bonus-badge {
        display: inline-flex;
        align-items: center;
        gap: 4px;
        margin-top: 4px;
        align-self: flex-start;
        background: rgba(39, 174, 96, 0.24);
        color: var(--primary-text-color);
        font-size: 12px;
        font-weight: 800;
        border-radius: 8px;
        padding: 2px 7px;
        width: fit-content;
        max-width: 100%;
      }
      .deadline-badge.deadline-urgent {
        background: var(--fun-red);
        color: #fff;
      }
      .deadline-bonus {
        opacity: 0.85;
        font-weight: 900;
      }

      /* Mandatory and won-at-auction badges (#1335): on their own line under
         the name, like .deadline-badge. Inline in .chore-name they were cut off
         by its two-line clamp (one line in compact) on a phone. */
      .chore-badges {
        display: flex;
        flex-wrap: wrap;
        gap: 4px 6px;
        align-items: center;
      }
      /* Won at auction (#982): same shape as the mandatory badge, auction purple. */
      .auction-badge {
        display: inline-flex;
        align-items: center;
        gap: 4px;
        background: #7e57c2;
        color: #fff;
        font-size: 12px;
        font-weight: 800;
        letter-spacing: 0.02em;
        text-transform: uppercase;
        border-radius: 8px;
        padding: 2px 7px;
        white-space: nowrap;
        align-self: flex-start;
        width: fit-content;
      }
      /* Training mode: same shape as the mandatory badge, learning blue. */
      .training-badge {
        display: inline-flex;
        align-items: center;
        gap: 4px;
        background: #2471a3;
        color: #fff;
        font-size: 12px;
        font-weight: 800;
        letter-spacing: 0.02em;
        border-radius: 8px;
        padding: 2px 7px;
        align-self: flex-start;
        width: fit-content;
        max-width: 100%;
        overflow-wrap: anywhere;
      }
      /* What a child still learning a chore sees under its name: who checks
         it, the steps in order and the picture of the job done well. */
      .tm-training {
        display: flex;
        flex-direction: column;
        gap: 4px;
        margin-top: 4px;
        font-size: 12px;
        line-height: 1.35;
        color: var(--secondary-text-color);
        white-space: normal;
      }
      .tm-training-steps {
        display: flex;
        flex-wrap: wrap;
        gap: 2px 10px;
        margin: 0;
        padding: 0;
        list-style: none;
      }
      .tm-training-steps li { overflow-wrap: anywhere; }
      .tm-training-photo {
        display: block;
        width: auto;
        max-width: min(100%, 220px);
        max-height: 120px;
        border-radius: 8px;
        object-fit: cover;
      }
      :host([data-tm-design]:not([data-tm-design="classic"])) .tm-training { color: var(--tmd-dim); }
      .mandatory-badge {
        display: inline-flex;
        align-items: center;
        gap: 4px;
        background: #c0392b;
        color: #fff;
        font-size: 12px;
        font-weight: 800;
        letter-spacing: 0.02em;
        text-transform: uppercase;
        border-radius: 8px;
        padding: 2px 7px;
        white-space: nowrap;
        align-self: flex-start;
        width: fit-content;
      }

      /* Reset countdown — inline beside section title */
      .reset-countdown {
        display: inline-flex;
        align-items: center;
        gap: 4px;
        font-size: 12px;
        font-weight: 600;
        color: var(--secondary-text-color);
        background: var(--secondary-background-color, #f5f5f5);
        border-radius: 20px;
        padding-block: 2px; padding-inline: 6px 8px;
        white-space: nowrap;
        flex-shrink: 0;
        /* On its own line it can still be wider than a narrow card: then the
           text wraps inside the chip rather than being clipped. */
        max-width: 100%;
        box-sizing: border-box;
      }
      .reset-countdown > span { white-space: normal; min-width: 0; overflow-wrap: anywhere; }

      .reset-countdown ha-icon {
        --mdc-icon-size: 12px;
        flex-shrink: 0;
      }

      .reset-countdown.soon {
        color: var(--tm-ink-warn);
        background: rgba(230,126,34,0.12);
        font-weight: 700;
      }

      /* Empty state */
      .empty-state {
        display: flex;
        flex-direction: column;
        align-items: center;
        justify-content: center;
        padding: 40px 20px;
        text-align: center;
      }

      .empty-state ha-icon {
        --mdc-icon-size: 80px;
        color: var(--fun-green);
        margin-bottom: 16px;
        animation: bounce 0.7s cubic-bezier(0.16, 1, 0.3, 1);
      }

      /* One landing on arrival, then still: no loops on kiosk tablets. */
      @keyframes bounce {
        from { transform: translateY(-14px) scale(0.92); }
        to { transform: none; }
      }

      .empty-state .message {
        font-size: 1.6rem;
        font-weight: bold;
        color: var(--fun-purple);
        margin-bottom: 8px;
      }

      .empty-state .submessage {
        font-size: 1.1rem;
        color: var(--secondary-text-color);
      }

      /* Celebration overlay */
      .celebration-overlay {
        position: fixed;
        top: 0;
        inset-inline-start: 0;
        inset-inline-end: 0;
        bottom: 0;
        background: rgba(0, 0, 0, 0.5);
        display: flex;
        align-items: center;
        justify-content: center;
        z-index: 9999;
        animation: fade-in 0.3s ease;
      }

      /* ── Photo-evidence badge on chore rows ── */
      .photo-badge {
        display: inline-flex; align-items: center; gap: 4px;
        background: #ac5e1a; color: #fff;
        font-size: 12px; font-weight: 700;
        border-radius: 999px; padding: 2px 8px; white-space: nowrap;
      }

      /* ── Photo-evidence capture overlay ── */
      .photo-overlay {
        position: fixed; inset: 0; background: rgba(20, 20, 30, 0.72);
        display: flex; align-items: center; justify-content: center;
        z-index: 10000; padding: 18px; animation: fade-in 0.2s ease;
      }
      .photo-sheet {
        background: var(--card-background-color, #fff);
        border-radius: 22px; width: 100%; max-width: 330px;
        padding: 20px 18px 18px; text-align: center;
        box-shadow: 0 20px 60px rgba(0, 0, 0, 0.4);
        animation: pop-in 0.4s cubic-bezier(0.16, 1, 0.3, 1);
      }
      .photo-title { font-size: 1.15rem; font-weight: 800; color: var(--fun-purple); }
      .photo-for { font-size: 0.85rem; color: var(--secondary-text-color, #6b7280); margin: 2px 0 16px; }
      .photo-dropzone {
        border: 2px dashed var(--fun-purple); border-radius: 16px;
        padding: 26px 14px; cursor: pointer;
        background: color-mix(in srgb, var(--fun-purple) 6%, var(--card-background-color, #fff));
      }
      .photo-dropzone-icon { font-size: 2.6rem; line-height: 1; }
      .photo-dropzone-label { margin-top: 8px; font-weight: 700; color: var(--fun-purple); }
      .photo-dropzone-hint { font-size: 0.72rem; color: var(--secondary-text-color, #6b7280); margin-top: 4px; }
      .photo-preview {
        position: relative; border-radius: 14px; overflow: hidden;
        background: #000; aspect-ratio: 4 / 3;
        display: flex; align-items: center; justify-content: center;
      }
      .photo-preview img { width: 100%; height: 100%; object-fit: cover; display: block; }
      .photo-size-tag {
        position: absolute; bottom: 8px; inset-inline-end: 8px;
        background: rgba(0, 0, 0, 0.6); color: #fff;
        font-size: 0.66rem; padding: 3px 8px; border-radius: 999px;
      }
      .photo-btn-row { display: flex; gap: 10px; margin-top: 16px; }
      .photo-btn {
        flex: 1; border: none; border-radius: 14px; padding: 13px 10px;
        font-weight: 800; font-size: 0.95rem; cursor: pointer;
      }
      .photo-btn.ghost { background: var(--secondary-background-color, #f5f5f5); color: var(--primary-text-color, #33373d); }
      .photo-btn.primary { background: var(--fun-green); color: #fff; }
      .photo-cancel {
        background: none; border: none; cursor: pointer;
        color: var(--secondary-text-color, #9aa0a6); font-size: 0.85rem;
        margin-top: 10px; width: 100%; padding: 4px;
      }
      .photo-error {
        background: color-mix(in srgb, var(--fun-red) 12%, var(--card-background-color, #fff));
        color: var(--fun-red); border-radius: 12px; padding: 10px;
        font-size: 0.82rem; font-weight: 600; margin-top: 12px;
      }
      .photo-uploading { display: flex; flex-direction: column; align-items: center; gap: 12px; padding: 18px 0; }
      .photo-uploading-label { font-weight: 700; color: var(--fun-purple); }
      .photo-spinner {
        width: 42px; height: 42px; border-radius: 50%;
        border: 4px solid var(--secondary-background-color, #eee);
        border-top-color: var(--fun-purple); animation: photo-spin 1s linear infinite;
      }
      @keyframes photo-spin { to { transform: rotate(360deg); } }

      /* Open-ended submission sheet (#832) — shares the photo sheet's shell. */
      .extra-note, .extra-points {
        width: 100%; box-sizing: border-box; font: inherit;
        border-radius: 12px; padding: 10px 12px;
        border: 2px solid var(--divider-color, #e0e0e0);
        color: var(--primary-text-color, #33373d);
        background: var(--card-background-color, #fff);
      }
      .extra-note { resize: vertical; font-size: 0.95rem; }
      .tm-qty-row { display: flex; align-items: center; justify-content: center; gap: 14px; margin: 8px 0 4px; }
      .tm-qty-step { width: 52px; height: 52px; border-radius: 50%; border: none; font-size: 1.8rem; font-weight: 800;
        background: var(--secondary-background-color, #f0f0f0); color: var(--primary-text-color, #33373d); cursor: pointer; }
      .tm-qty-step:disabled { opacity: .35; cursor: default; }
      .tm-qty-input { width: 110px; text-align: center; font-size: 2.2rem; font-weight: 800; border: 2px solid var(--divider-color, #ddd);
        border-radius: 14px; padding: 6px; background: var(--card-background-color, #fff); color: var(--primary-text-color, #33373d); }
      .tm-qty-unit { text-align: center; font-weight: 700; opacity: .75; }
      .tm-qty-worth { text-align: center; font-size: 1.05rem; font-weight: 800; color: var(--fun-green, #2e9e5b); margin: 6px 0 2px; }
      .tm-minutes-left { white-space: nowrap; }
      /* Multipart chores (#1253): the checklist sheet and the row's progress. */
      .tm-steps-list { list-style: none; margin: 10px 0 4px; padding: 0; display: flex; flex-direction: column; gap: 8px;
        max-height: 55vh; overflow-y: auto; }
      .tm-step { display: flex; align-items: center; gap: 12px; width: 100%; box-sizing: border-box; text-align: start;
        padding: 10px 12px; border-radius: 14px; border: 2px solid var(--divider-color, #e0e0e0); cursor: pointer;
        background: var(--card-background-color, #fff); color: var(--primary-text-color, #33373d); font: inherit; font-size: 1rem; }
      .tm-step.done { border-color: var(--fun-green, #2e9e5b); }
      .tm-step.done .tm-step-name { text-decoration: line-through; opacity: .7; }
      .tm-step:disabled { cursor: progress; }
      .tm-step-box { flex: 0 0 auto; width: 36px; height: 36px; border-radius: 50%; display: inline-flex; align-items: center;
        justify-content: center; font-weight: 800; border: 2px solid var(--divider-color, #ccc); --mdc-icon-size: 22px; }
      .tm-step.done .tm-step-box { background: var(--fun-green, #2e9e5b); border-color: var(--fun-green, #2e9e5b); color: #fff; }
      .tm-step-name { flex: 1; min-width: 0; overflow-wrap: anywhere; }
      .tm-steps-sheet.pre .tm-step-box { width: 52px; height: 52px; font-size: 1.4rem; --mdc-icon-size: 30px; }
      .tm-steps-sheet.pre .tm-step { padding: 12px 14px; font-size: 1.1rem; }
      .pre-tile-steps { display: flex; justify-content: center; gap: 4px; flex-wrap: wrap; }
      .tm-step-dot { width: 8px; height: 8px; border-radius: 50%; border: 1.5px solid currentColor; opacity: .6; }
      .tm-step-dot.on { background: currentColor; opacity: 1; }
      .tm-tag-wrap { display: flex; flex-wrap: wrap; gap: 4px; margin-top: 4px; }
      .tm-help-btn { border: 0; cursor: pointer; font-family: inherit; line-height: inherit; }
      .tm-pts-count { font-size: max(12px, 0.8em); font-weight: 500; }
      /* Read by screen readers, never seen: the card's polite live region. */
      .tm-sr-only {
        position: absolute; width: 1px; height: 1px; margin: -1px; padding: 0; border: 0;
        overflow: hidden; clip: rect(0 0 0 0); clip-path: inset(50%); white-space: nowrap;
      }
      /* Keyboard focus: one deliberate ring on every control a child can
         reach, instead of each browser's default. White on the header band,
         inset on the full-width badge strips so the card edge can't clip it. */
      .avatar-clickable:focus-visible,
      .tm-day-tab:focus-visible,
      .tm-help-btn:focus-visible,
      .tmd-undochip:focus-visible,
      :is(.tmd-chore, .tmd-quest, .tmd-check) .btn:focus-visible {
        outline: 3px solid var(--tmd-accent, var(--primary-color, #03a9f4));
        outline-offset: 2px;
      }
      .badge-strip:focus-visible,
      .tmd-badges:focus-visible {
        outline: 3px solid var(--tmd-accent, var(--primary-color, #03a9f4));
        outline-offset: -3px;
      }
      .card-header .avatar-clickable:focus-visible,
      .tmd-hd .avatar-clickable:focus-visible { outline-color: var(--tmd-hd-text, #fff); border-radius: 50%; }
      :host([data-tm-design="graphite"]) :is(.tm-day-tab, .tm-help-btn, .tmd-undochip, .tmd-badges, .btn):focus-visible { outline-color: var(--tmd-text); }
      .tm-help-on { opacity: .85; }
      /* Touch targets: every control a child taps reaches 44x44 CSS px. Where
         a visibly bigger control would crowd the row, an invisible ::after
         grows the hit area to 44px around the centre instead (only on the
         axes where the control is smaller than 44px, so neighbours that sit
         far enough apart never share a tap). The selectors outrank the
         kit's pointer:coarse extenders in taskmate-design.js. */
      .tm-day-tab, .avatar-clickable, .tmd-chore .btn, .tmd-quest .btn, .tmd-check .btn,
      button.chip.tmd-undochip, .tm-row-acts .tm-help-btn, .tmd-meta .tm-help-btn { position: relative; }
      .tm-day-tab::after, .avatar-clickable::after, .tmd-chore .btn::after, .tmd-quest .btn::after,
      .tmd-check .btn::after, button.chip.tmd-undochip::after,
      .tm-row-acts button.tm-help-btn::after, .tmd-meta button.tm-help-btn::after {
        content: ""; position: absolute;
        inset-block: min(0px, calc(50% - 22px)); inset-inline: min(0px, calc(50% - 22px));
      }
      /* Classic: "I'm stuck" and the reminder bell live in their own strip just
         under the row, outside its tap-to-complete surface. The strip keeps
         2px clear of the row above and 14px of the next row below once each
         chip's hit area is grown to 44px. */
      /* Indented to the chore name's column and tucked 8px under its row
         (18px above the next one), so the strip reads as part of that row
         while staying outside the row's tap-to-complete area. */
      .tm-row-acts { display: flex; flex-wrap: wrap; gap: 12px 8px; margin-block: -2px 8px; padding-inline: 56px 14px; }
      /* Secondary, not a second call to action: an outlined chip in the
         card's quiet text colour, so the chore above stays the loudest thing
         in the row. The text never drops under 12px, even where the theme's
         root size is 14px and rem-based sizes shrink. */
      .tm-row-acts .photo-badge {
        min-block-size: 32px; min-inline-size: 44px; justify-content: center;
        padding-block: 0; padding-inline: 12px; font-size: max(12px, 0.86rem); font-weight: 600;
        background: transparent; color: var(--secondary-text-color, #5f6368);
        border: 1px solid color-mix(in srgb, var(--secondary-text-color, #5f6368) 55%, transparent);
        box-sizing: border-box;
      }
      /* "Help is on its way" is a status, not a button: no outline, and full
         opacity so the quiet colour keeps its AA contrast. */
      .tm-row-acts .tm-help-on { opacity: 1; border-color: transparent; }
      /* Designed rows: the bell and "I'm stuck" sit together and are drawn
         32px tall, so each grows only 6px up and down to reach 44px. The 12px
         row gap keeps a wrapped bell and chip from sharing a tap, and the 8px
         column gap beats the bell's 7px sideways growth (30px -> 44px). A
         translation too long for the whole line wraps inside its chip. */
      .tm-meta-acts { display: inline-flex; flex-wrap: wrap; align-items: center; gap: 12px 8px; max-inline-size: 100%; min-inline-size: 0; }
      .tmd-meta .tm-help-btn { min-block-size: 32px; justify-content: center; }
      .tmd-meta .tm-remind-btn { min-inline-size: 30px; }
      .tm-meta-acts .tm-help-btn:not(.tm-remind-btn) { white-space: normal; text-align: start; min-inline-size: 0; }
      /* Accessible: Done is the biggest primary button of any style (Console's
         is 62x32, Playroom's 59x32), drawn at the full 44px. */
      :host([data-tm-design="accessible"]) .tmd-check .btn { min-block-size: 44px; min-inline-size: 62px; padding-block: 0; padding-inline: 12px; font-size: 15px; }
      /* Secondary controls drawn small elsewhere in the card. */
      .tm-goal-change, .tm-goal-chip, .swap-btn, .roulette-btn, .tm-insp-cele-btn, .photo-cancel, .tm-advent-today button { min-block-size: 44px; }
      .tm-rate-star { min-block-size: 44px; min-inline-size: 44px; }
      .tm-care-wrap { display: flex; flex-direction: column; gap: 8px; margin: 8px 0 10px; }
      /* Season event packs: the advent calendar strip (Christmas pack). */
      .tm-advent { margin: 8px 16px 12px; border-radius: 14px; overflow: hidden; background: var(--secondary-background-color, #f3f3f3); color: var(--primary-text-color, #33373d); }
      .tm-advent.tmd { margin: 4px 0 12px; }
      .tm-advent-hd { display: flex; align-items: center; gap: 6px; padding: 8px 12px 0; font-size: .85rem; font-weight: 700; }
      .tm-advent-grid { display: grid; grid-template-columns: repeat(7, minmax(0, 1fr)); gap: 6px; padding: 8px 12px 12px; }
      .tm-door { position: relative; aspect-ratio: 1; border-radius: 8px; display: grid; place-items: center; font-weight: 800; font-size: .9rem;
        color: #fff; background: #c62828; line-height: 1; }
      .tm-door small { position: absolute; bottom: 3px; inset-inline: 0; text-align: center; font-size: .55rem; font-weight: 700; opacity: .92; }
      .tm-door.o { background: #2e7d32; }
      .tm-door.p { background: #f9a825; color: #3e2700; }
      .tm-door.l { background: #b0bec5; color: #eceff1; }
      .tm-door.m { background: transparent; color: #e53935; border: 2px dashed #e53935; }
      .tm-door.x { background: transparent; color: var(--secondary-text-color, #888); border: 1px dashed var(--divider-color, #ccc); }
      .tm-door.t { outline: 3px solid #ffd54f; outline-offset: 2px; }
      .tm-door.d24 { grid-column: span 2; aspect-ratio: auto; }
      .tm-advent-today { display: flex; align-items: center; gap: 12px; padding: 10px 12px; background: #fff8e1; color: #4e342e; border-top: 1px solid #ffe082; }
      .tm-advent-today .ic { font-size: 2rem; line-height: 1; }
      .tm-advent-today .bd { flex: 1; min-width: 0; font-size: .9rem; line-height: 1.3; }
      .tm-advent-today .bd small { display: block; opacity: .8; font-size: .8rem; }
      .tm-advent-today button { border: 0; border-radius: 10px; padding: 8px 14px; font: inherit; font-weight: 700; cursor: pointer;
        background: var(--primary-color, #03a9f4); color: var(--text-primary-color, #fff); min-height: 40px; }
      .tm-advent-today button:disabled { opacity: .5; cursor: default; }
      .tm-advent-ft { padding: 6px 12px 10px; font-size: .8rem; color: var(--secondary-text-color, #727272); }
      .tm-care-wrap.tmd { margin: 4px 0 10px; }
      /* Quests (#1307): one box per active quest, under the advent strip. */
      .tm-quests { display: grid; gap: 8px; margin: 0 16px 12px; }
      .tm-quests.tmd { margin: 0 0 12px; }
      .tm-quest { border-radius: 14px; overflow: hidden; background: var(--secondary-background-color, #f3f3f3); color: var(--primary-text-color, #33373d); }
      .tm-quest-hd { display: flex; align-items: center; gap: 8px; inline-size: 100%; min-block-size: 44px; padding: 8px 12px 0; border: 0; background: none; color: inherit; font: inherit; text-align: start; cursor: pointer; }
      .tm-quest-hd > ha-icon { --mdc-icon-size: 22px; flex: none; color: var(--tm-child, var(--primary-color, #03a9f4)); }
      .tm-quest-hd b { flex: 1; min-width: 0; font-size: .95rem; overflow-wrap: anywhere; }
      .tm-quest-bonus { flex: none; border-radius: 999px; padding: 2px 8px; font-size: .78rem; font-weight: 700; white-space: nowrap;
        background: color-mix(in srgb, var(--primary-color, #03a9f4) 16%, transparent); }
      .tm-quest-hd .chev { --mdc-icon-size: 20px; flex: none; color: var(--secondary-text-color, #727272); }
      .tm-quest-bar { display: flex; gap: 4px; padding: 8px 12px 0; }
      .tm-quest-bar i { flex: 1; block-size: 8px; border-radius: 4px; background: var(--divider-color, rgba(0,0,0,.12)); }
      .tm-quest-bar i.done { background: var(--success-color, #43a047); }
      .tm-quest-bar i.next { background: #f9a825; }
      .tm-quest-meta { padding: 4px 12px 10px; font-size: .8rem; color: var(--secondary-text-color, #727272); }
      .tm-quest-next { display: flex; align-items: center; gap: 12px; padding: 10px 12px; color: var(--primary-text-color, #33373d);
        background: color-mix(in srgb, #f9a825 16%, var(--card-background-color, var(--ha-card-background, #fff)));
        border-top: 1px solid color-mix(in srgb, #f9a825 45%, transparent); }
      .tm-quest-next > ha-icon { color: #f9a825; }
      .tm-quest-next > ha-icon { --mdc-icon-size: 28px; flex: none; }
      .tm-quest-next .bd { flex: 1; min-width: 0; font-size: .9rem; line-height: 1.3; overflow-wrap: anywhere; }
      .tm-quest-next .bd small { display: block; opacity: .8; font-size: .8rem; }
      .tm-quest-next button { flex: none; border: 0; border-radius: 10px; padding: 8px 14px; min-block-size: 44px; font: inherit; font-weight: 700; cursor: pointer;
        background: var(--primary-color, #03a9f4); color: var(--text-primary-color, #fff); }
      .tm-quest-next button:disabled { opacity: .5; cursor: default; }
      .tm-quest-trail { list-style: none; margin: 0; padding: 0 12px 10px; }
      .tm-quest-trail li { display: flex; align-items: center; gap: 10px; padding: 4px 0; font-size: .88rem; }
      .tm-quest-trail .n { flex: none; display: grid; place-items: center; inline-size: 26px; block-size: 26px; border-radius: 50%; font-size: .78rem; font-weight: 700;
        background: var(--divider-color, rgba(0,0,0,.12)); color: var(--secondary-text-color, #727272); }
      .tm-quest-trail .lbl { flex: 1; min-width: 0; overflow-wrap: anywhere; }
      .tm-quest-trail li.done .n { background: var(--success-color, #43a047); color: #fff; }
      .tm-quest-trail li.done .lbl { color: var(--secondary-text-color, #727272); text-decoration: line-through; }
      .tm-quest-trail li.next { font-weight: 700; }
      .tm-quest-trail li.next .n { background: #f9a825; color: #3e2723; }
      .tm-quest-trail li.later .lbl { color: var(--secondary-text-color, #727272); }
      .tm-quest-trail .go { flex: none; font-size: .75rem; font-weight: 700; }
      .tm-quest.finished { display: flex; align-items: center; gap: 10px; padding: 10px 12px; }
      .tm-quest.finished .ic { font-size: 1.6rem; line-height: 1; }
      .tm-quest.finished .bd { flex: 1; min-width: 0; font-size: .9rem; line-height: 1.3; }
      .tm-quest.finished .bd small { display: block; color: var(--secondary-text-color, #727272); font-size: .8rem; }
      .quest-step-label { display: inline-flex; align-items: center; gap: 3px; font-size: 12px; font-weight: 700; color: var(--primary-text-color, #212121); }
      .quest-step-label ha-icon { --mdc-icon-size: 12px; color: #f9a825; }
      .tm-care { display: flex; align-items: center; gap: 10px; padding: 10px 12px; border-radius: 14px; text-align: start;
        background: var(--secondary-background-color, #f3f3f3); color: var(--primary-text-color, #33373d); font: inherit; font-size: .9rem; line-height: 1.3; border: 0; }
      .tm-care .ic { font-size: 1.6rem; line-height: 1; }
      .tm-care-sick { background: #e8f1ff; color: #1e3a6e; }
      .tm-care-away { background: #f1e9fb; color: #46246e; }
      .tm-care-redeem { background: #fff4e0; color: #6b4200; }
      .tm-care-goal { background: #ecf8ef; color: #1d5b2c; }
      .tm-care-owed { background: #f3e9fb; color: #4a2070; }
      .tm-care-owed .ic ha-icon { --mdc-icon-size: 26px; color: #8e44ad; }
      .tm-care-owed .tm-owed-body { flex: 1; min-width: 0; }
      .tm-care-record { background: #fff6d6; color: #6b4e00; }
      .tm-care-screen { background: #e9f6fb; color: #0f4a60; }
      .tm-care-screen .tm-screen-body { flex: 1; min-width: 0; }
      .tm-care-screen.low { background: #fff4e0; color: #6b4200; }
      .tm-care-screen.out { background: #fdecec; color: #7a1f1f; }
      .tm-screen-allow { opacity: .85; }
      .tm-screen-save-chips { display: flex; gap: 6px; flex-wrap: wrap; margin-top: 8px; }
      .tm-screen-save-chips .tm-goal-chip { padding: 4px 12px; font-size: .85rem; }
      .tm-screen-jar { display: flex; flex-direction: column; gap: 4px; margin-top: 8px; font-size: .85rem; }
      .tm-screen-jar .tm-goal-bar i { background: #2a8fb5; }
      /* Reward extras: expiry warning, gifts, star rating, savings forecast */
      .tm-care-expiry { background: #fff4e0; color: #6b4200; }
      .tm-care-gift { background: #fde9f1; color: #6e1f45; }
      .tm-care-rate { background: #fff6d6; color: #6b4e00; }
      .tm-care-rate .tm-rate-body, .tm-care-forecast .tm-forecast-body { flex: 1; min-width: 0; }
      .tm-rate-stars { display: flex; gap: 2px; flex: none; }
      .tm-rate-star { border: 0; background: none; font-size: 1.6rem; line-height: 1; cursor: pointer; padding: 2px; color: #c9a200; }
      .tm-rate-star:disabled { opacity: .5; cursor: default; }
      .tm-care-forecast { background: #ecf3ff; color: #1e3a6e; }
      .tm-care-forecast .ic ha-icon { --mdc-icon-size: 26px; }
      .tm-reward-pic { width: 36px; height: 36px; border-radius: 10px; object-fit: cover; flex: none; display: block; }
      .tm-screen-live { width: 10px; height: 10px; border-radius: 50%; background: #e53935; flex: none; animation: tm-boost-pulse 1.6s ease-in-out 2; }
      .tm-care-appealable { background: #eef2ff; color: #2b3a7a; }
      .tm-care-appealable .tm-appeal-body { flex: 1; min-width: 0; }
      .tm-care-appeal { background: #eef2ff; color: #2b3a7a; }
      .tm-care-appeal.overturned { background: #ecf8ef; color: #1d5b2c; }
      .tm-care-appeal.upheld { background: #f4f6fa; color: #4b5468; }
      .tm-appeal-text { width: 100%; box-sizing: border-box; border-radius: 12px; border: 1px solid var(--divider-color, #ddd); padding: 10px; font: inherit; margin: 10px 0; resize: vertical; }
      /* Boost windows */
      ha-card { position: relative; }
      ha-card:has(.tm-boost-take) { min-height: 460px; }
      .tm-care-boost { position: relative; overflow: hidden; background: linear-gradient(120deg, #ffe2bf, #fff1c2); color: #4a2600; border: 1px solid #ffc778; }
      .tm-care-boost .tm-boost-body { flex: 1; min-width: 0; }
      .tm-boost-bolt { animation: tm-boost-pulse 1.6s ease-in-out 2; }
      .tm-boost-clock { font: 700 1.2rem/1 ui-monospace, Menlo, monospace; color: #b34f00; text-align: end; flex: none; }
      .tm-boost-clock small { display: block; font: 600 .62rem sans-serif; color: #8a5a2a; text-transform: uppercase; letter-spacing: .06em; margin-top: 3px; }
      .tm-boost-bar { position: absolute; inset-inline-start: 0; bottom: 0; height: 4px; background: #ff7a00; transition: width 1s linear; }
      .tm-care-boost-next { background: #f4f6fa; color: #4b5468; }
      .tm-boost-old { text-decoration: line-through; opacity: .6; }
      .tm-boost-new { color: #b34f00; }
      .tm-boost-x, .tm-boost-tag { background: #ff7a00 !important; color: #fff !important; border-radius: 999px; padding: 1px 7px; font-weight: 800; font-size: .75em; }
      @keyframes tm-boost-pulse { 0%, 100% { transform: scale(1); } 50% { transform: scale(1.15); } }
      .tm-boost-take { position: absolute; inset: 0; z-index: 30; display: flex; align-items: center; justify-content: center; padding: 20px; cursor: pointer;
        background: radial-gradient(circle at 50% 35%, #ffb300 0%, #ff7a00 55%, #d84b00 100%); color: #fff; text-align: center; border-radius: inherit; animation: tm-boost-in .4s ease-out; }
      .tm-boost-take-in { cursor: default; display: flex; flex-direction: column; align-items: center; gap: 4px; max-width: 360px; }
      .tm-boost-take-bolt { font-size: 4rem; line-height: 1; animation: tm-boost-pulse 1.2s ease-in-out 2; filter: drop-shadow(0 6px 12px rgba(0,0,0,.25)); }
      .tm-boost-take-title { font-size: 2rem; font-weight: 800; letter-spacing: .02em; }
      .tm-boost-take-mult { font: 900 3.6rem/1 sans-serif; text-shadow: 0 4px 0 rgba(0,0,0,.15); }
      .tm-boost-take-chips { display: flex; flex-wrap: wrap; gap: 6px; justify-content: center; margin-top: 4px; }
      .tm-boost-take-chips span { background: rgba(255,255,255,.22); border-radius: 999px; padding: 4px 11px; font-weight: 700; font-size: .9rem; }
      .tm-boost-take-sub { font-size: 1.05rem; }
      .tm-boost-take-clock { font: 800 2rem/1 ui-monospace, Menlo, monospace; background: rgba(0,0,0,.18); padding: 8px 16px; border-radius: 14px; margin: 8px 0 2px; }
      .tm-boost-take-name { opacity: .85; font-size: .9rem; }
      .tm-boost-take-go { margin-top: 12px; background: #fff; color: #c24a00; border: 0; border-radius: 999px; padding: 12px 28px; font: 800 1.05rem sans-serif; cursor: pointer; box-shadow: 0 6px 16px rgba(0,0,0,.2); }
      @keyframes tm-boost-in { from { opacity: 0; transform: scale(.96); } to { opacity: 1; transform: none; } }
      .tm-care-goal.reached { background: #d9f5df; }
      .tm-care-praise { background: #eaf7ff; color: #0f4060; }
      .tm-care-praise .tm-praise-body { flex: 1; min-width: 0; overflow-wrap: anywhere; }
      .tm-care-warning { background: #fff6cc; color: #5c4600; border: 1px solid #f2d24b; }
      .tm-care-check { background: #f1f0ff; color: #31296b; flex-wrap: wrap; }
      .tm-care-check .tm-check-body { flex: 1; min-width: 140px; }
      .tm-check-btns { display: inline-flex; gap: 6px; flex-wrap: wrap; }
      .tm-check-ok { background: #2e9e5b !important; color: #fff !important; font-weight: 700; }
      .tm-remind-btn { cursor: pointer; }
      .tm-remind-custom { display: flex; justify-content: center; margin: 8px 0; }
      .tm-remind-custom label { display: flex; align-items: center; gap: 8px; font-weight: 600; }
      .tm-remind-time { font: inherit; font-size: 1.1rem; padding: 6px 8px; border-radius: 10px; border: 2px solid var(--divider-color, #ddd);
        background: var(--card-background-color, #fff); color: var(--primary-text-color, #33373d); }
      .tm-day-tabs { display: flex; gap: 6px; margin: 4px 0 10px; padding: 4px; border-radius: 999px; background: var(--secondary-background-color, #f3f3f3); }
      .tm-day-tab { flex: 1; border: 0; background: transparent; color: inherit; font: inherit; font-weight: 700; padding: 7px 10px; border-radius: 999px; cursor: pointer; opacity: .7; }
      .tm-day-tab.on { background: var(--card-background-color, #fff); opacity: 1; box-shadow: 0 1px 3px rgba(0,0,0,.12); }
      :host([data-tm-design]:not([data-tm-design="classic"])) .tm-day-tabs { background: var(--tmd-surface-2); border: 1px solid var(--tmd-border); margin: 0 0 8px; }
      :host([data-tm-design]:not([data-tm-design="classic"])) .tm-day-tab.on { background: var(--tmd-surface); color: var(--tmd-text); box-shadow: inset 0 0 0 2px var(--tmd-accent); }
      .tm-tomorrow { display: flex; flex-direction: column; gap: 8px; }
      .tm-tomorrow-row { display: flex; align-items: center; gap: 10px; padding: 10px 12px; border-radius: 14px; opacity: .72;
        background: var(--secondary-background-color, #f3f3f3); border: 1px dashed var(--divider-color, #ccc); }
      :host([data-tm-design]:not([data-tm-design="classic"])) .tm-tomorrow-row { background: var(--tmd-surface-2); border-color: var(--tmd-border); color: var(--tmd-text); border-radius: var(--tmd-radius-sm, 12px); }
      .tm-tomorrow-glyph { font-size: 1.4rem; line-height: 1; width: 28px; text-align: center; }
      .tm-tomorrow-glyph img { width: 28px; height: 28px; object-fit: cover; border-radius: 8px; }
      .tm-tomorrow-mid { flex: 1; min-width: 0; display: flex; flex-direction: column; }
      .tm-tomorrow-name { font-weight: 700; }
      .tm-tomorrow-mid small { opacity: .8; }
      .tm-tomorrow-lock { --mdc-icon-size: 20px; opacity: .7; }
      .tm-tomorrow-hint { text-align: center; font-size: .82rem; opacity: .75; padding: 2px 0 4px; }
      .tm-goal-set { cursor: pointer; width: 100%; }
      .tm-goal-body { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 6px; }
      .tm-goal-bar { display: block; height: 8px; border-radius: 6px; background: rgba(0,0,0,.08); overflow: hidden; }
      .tm-goal-bar i { display: block; height: 100%; background: var(--tm-child, #2e9e5b); border-radius: 6px; }
      .tm-goal-change { border: 0; background: rgba(0,0,0,.06); color: inherit; border-radius: 10px; padding: 6px 10px; font: inherit; font-size: .8rem; cursor: pointer; }
      .tm-goal-chips { display: flex; gap: 8px; justify-content: center; flex-wrap: wrap; margin: 6px 0; }
      .tm-goal-chip { border: 2px solid var(--divider-color, #ddd); background: var(--card-background-color, #fff); color: var(--primary-text-color);
        border-radius: 999px; padding: 6px 14px; font: inherit; font-weight: 700; cursor: pointer; }
      .tm-goal-chip.on { border-color: #2e9e5b; background: #ecf8ef; color: #1d5b2c; }
      .tm-mood { margin: 12px 0 4px; padding: 12px; border-radius: 16px; background: var(--secondary-background-color, #f3f3f3); text-align: center; }
      .tm-mood .q { font-weight: 700; margin-bottom: 8px; }
      /* Five faces always share one row: a fixed 5-column grid whose columns
         shrink from 54px to the 44px target floor (never a 4+1 wrap). */
      .tm-mood .faces { display: grid; grid-template-columns: repeat(5, minmax(44px, 54px)); justify-content: center;
        column-gap: clamp(4px, 2.5%, 10px); }
      .tm-mood .face { font-size: 2rem; line-height: 1; border: 0; background: var(--card-background-color, #fff); border-radius: 50%;
        inline-size: 100%; block-size: auto; aspect-ratio: 1; min-block-size: 44px; padding: 0; cursor: pointer;
        box-shadow: 0 1px 3px rgba(0,0,0,.12); }
      .tm-mood .face:active { transform: scale(.92); }
      .tm-mood .face:focus-visible { outline: 2px solid var(--primary-color, currentColor); outline-offset: 2px; }
      .tm-mood.said { font-weight: 700; padding: 10px; }
      .tm-mood.classic { margin: 12px 16px 16px; }
      /* Narrow cards: smaller faces so the glyph fits the shrunken circle. */
      .tm-mood { container-type: inline-size; }
      @container (max-width: 260px) { .tm-mood .face { font-size: 1.6rem; } }
      /* Designed styles paint the check-in from their own tokens (light and
         dark): an inset surface-2 panel with token borders, radius and fonts. */
      .tm-mood.tmd { background: var(--tmd-surface-2); border: 1px solid var(--tmd-border); border-radius: var(--tmd-radius-sm);
        color: var(--tmd-text); font-family: var(--tmd-font-body); box-shadow: none; }
      .tm-mood.tmd .q { font-family: var(--tmd-font-display, inherit); }
      .tm-mood.tmd .face { background: var(--tmd-surface); border: 1px solid var(--tmd-border); box-shadow: none; color: inherit; }
      .tm-mood.tmd .face:focus-visible { outline-color: var(--tmd-accent); }
      :host([data-tm-design="accessible"]) .tm-mood.tmd, :host([data-tm-design="accessible"]) .tm-mood.tmd .face { border-width: 2px; }
      /* All-done moment: banner, then the mood check-in, then the fold. Classic
         keeps its own palette; the designed styles draw from their tokens. */
      .tm-alldone { display: flex; align-items: center; gap: 12px; padding: 14px 16px; border-radius: 16px;
        border: 2px solid var(--fun-green); color: var(--primary-text-color);
        background: color-mix(in srgb, var(--fun-green) 14%, var(--card-background-color, #fff)); }
      .tm-alldone-ic { --mdc-icon-size: 34px; flex: none; color: var(--fun-orange); }
      .tm-alldone-txt { min-width: 0; }
      .tm-alldone-title { font-size: 1.3rem; font-weight: 800; line-height: 1.2; overflow-wrap: anywhere; }
      .tm-alldone-sub { margin-block-start: 2px; font-size: 0.95rem; font-weight: 600; font-variant-numeric: tabular-nums; }
      .chores-container .tm-mood.classic { margin: 0; }
      .tm-alldone-toggle { display: flex; align-items: center; justify-content: center; gap: 6px; inline-size: 100%;
        min-block-size: 44px; padding: 8px 14px; border-radius: 12px; cursor: pointer; font: inherit; font-weight: 600;
        color: var(--primary-text-color); background: var(--secondary-background-color, #f3f3f3);
        border: 1px solid var(--divider-color, rgba(0, 0, 0, 0.12)); }
      .tm-alldone-toggle ha-icon { --mdc-icon-size: 20px; }
      .tm-alldone-toggle:focus-visible { outline: 2px solid currentColor; outline-offset: 2px; }
      .tmd .tm-alldone { margin-block-end: 10px; border: 1px solid color-mix(in srgb, var(--tmd-good) 45%, var(--tmd-border));
        border-radius: var(--tmd-radius-sm); color: var(--tmd-text); font-family: var(--tmd-font-body);
        background: color-mix(in srgb, var(--tmd-good) 14%, var(--tmd-surface)); }
      .tmd .tm-alldone-ic { color: var(--tmd-good); }
      .tmd .tm-alldone-title { font-family: var(--tmd-font-display, inherit); }
      .tmd .tm-alldone-toggle { margin-block: 10px; color: var(--tmd-text); background: var(--tmd-surface-2);
        border-color: var(--tmd-border); border-radius: var(--tmd-radius-sm); font-family: var(--tmd-font-body); }
      /* One short entrance on the change to all done; finite, and only when
         motion is welcome (the card's reduce block stays the only one). */
      @media (prefers-reduced-motion: no-preference) {
        .tm-alldone.enter { animation: tm-alldone-in 420ms cubic-bezier(0.16, 1, 0.3, 1); }
      }
      @keyframes tm-alldone-in {
        from { opacity: 0.4; transform: translateY(6px) scale(0.98); }
        to { opacity: 1; transform: none; }
      }
      /* Celebration overlay: names the chore, so the title wraps and scales
         instead of growing past the screen. Classic keeps its purple/orange;
         a designed style paints it from its own tokens, light and dark. */
      .celebration-content { box-sizing: border-box; max-inline-size: min(90vw, 440px); }
      .celebration-content .celebration-title { font-size: clamp(1.6rem, 7vw, 2.5rem); line-height: 1.15;
        overflow-wrap: anywhere; text-wrap: balance; }
      .tmd .celebration-content { color: var(--tmd-text); font-family: var(--tmd-font-body);
        border: 1px solid var(--tmd-border); border-radius: var(--tmd-radius); box-shadow: var(--tmd-shadow);
        background: linear-gradient(180deg, color-mix(in srgb, var(--tmd-accent) 14%, var(--tmd-surface)), var(--tmd-surface) 60%); }
      .tmd .celebration-content .celebration-title { font-family: var(--tmd-font-display, inherit); color: var(--tmd-text); }
      .tmd .celebration-message, .tmd .celebration-points, .tmd .celebration-weekly-bonus { color: var(--tmd-text); }
      .tmd .celebration-points { font-variant-numeric: tabular-nums; }
      .tmd .celebration-points ha-icon { color: var(--tmd-gold); }
      /* The pending note (feat/child-card-awaiting-approval) follows the style too. */
      .tmd .celebration-pending { color: var(--tmd-text); }
      .extra-points { font-size: 1.05rem; font-weight: 800; }
      .extra-note:focus, .extra-points:focus { outline: none; border-color: var(--fun-purple); }
      .extra-points-label {
        display: block; margin: 14px 0 6px; font-weight: 700; font-size: 0.85rem;
        color: var(--secondary-text-color, #6b7280);
      }

      @keyframes fade-in {
        from { opacity: 0; }
        to { opacity: 1; }
      }

      .celebration-content {
        background: var(--card-background-color, #fff);
        border-radius: 30px;
        padding: 40px 50px;
        text-align: center;
        animation: pop-in 0.5s cubic-bezier(0.16, 1, 0.3, 1);
        position: relative;
        overflow: hidden;
      }

      @keyframes pop-in {
        from {
          transform: scale(0);
          opacity: 0;
        }
        to {
          transform: scale(1);
          opacity: 1;
        }
      }

      .celebration-stars {
        font-size: 4rem;
        margin-bottom: 16px;
        animation: star-bounce 0.9s cubic-bezier(0.16, 1, 0.3, 1);
      }

      /* The celebration's one authored moment: the stars swing past and settle once. */
      @keyframes star-bounce {
        0% { transform: scale(0.6) rotate(-12deg); }
        55% { transform: scale(1.15) rotate(6deg); }
        100% { transform: none; }
      }

      .celebration-title {
        font-size: 2.5rem;
        font-weight: bold;
        color: var(--fun-purple);
        margin-bottom: 8px;
      }

      .celebration-message {
        font-size: 1.3rem;
        color: var(--secondary-text-color);
        margin-bottom: 16px;
      }

      .celebration-points {
        font-size: 1.8rem;
        font-weight: bold;
        color: var(--tm-ink-warn);
        display: flex;
        align-items: center;
        justify-content: center;
        gap: 8px;
      }

      .celebration-weekly-bonus {
        margin-top: 8px;
        font-size: 1.1rem;
        font-weight: bold;
        color: var(--fun-purple);
      }

      .celebration-points ha-icon {
        --mdc-icon-size: 28px;
        color: var(--fun-yellow);
      }
      .celebration-points.awaiting { opacity: 0.75; }
      .celebration-pending {
        display: flex;
        align-items: center;
        justify-content: center;
        gap: 6px;
        margin-top: 6px;
        font-size: 1rem;
        font-weight: 600;
        color: var(--primary-text-color);
      }
      .celebration-pending ha-icon {
        --mdc-icon-size: 18px;
        color: color-mix(in srgb, var(--warning-color, #ff9800) 65%, var(--primary-text-color, #212121));
      }

      /* Confetti */
      .confetti-container {
        position: fixed;
        top: 0;
        inset-inline-start: 0;
        width: 100%;
        height: 100%;
        pointer-events: none;
        z-index: 10000;
        overflow: hidden;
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

      /* ── Responsive — header and chore cards always stay horizontal ── */

      /* Small phones ≤380px */
      @media (max-width: 380px) {
        .card-header { padding: 10px 12px; gap: 8px; }
        .avatar-container { width: 36px; height: 36px; min-width: 36px; }
        .avatar-container ha-icon { --mdc-icon-size: 22px; }
        .chores-container { padding: 10px; gap: 8px; }
        .section-title { font-size: 1rem; margin-bottom: 4px; }
        .chore-card { padding: 10px 12px; gap: 8px; min-height: 54px; flex-wrap: nowrap; }
        .chore-info { flex: 1; min-width: 0; overflow: hidden; }
        .chore-number-badge { width: 30px; height: 30px; min-width: 30px; font-size: 1rem; }
        .chore-number-badge ha-icon { --mdc-icon-size: 18px; }
        .chore-name { font-size: 0.95rem; }
        .chore-points { font-size: max(12px, 0.82rem); }
        .chore-checkbox { width: 34px; height: 34px; min-width: 34px; border-radius: 8px; }
        .chore-checkbox ha-icon { --mdc-icon-size: 20px; }
      }

      /* Standard phones 381–600px */
      @media (min-width: 381px) and (max-width: 600px) {
        .card-header { padding: 12px 14px; gap: 10px; }
        .avatar-container { width: 40px; height: 40px; min-width: 40px; }
        .avatar-container ha-icon { --mdc-icon-size: 26px; }
        .chores-container { padding: 12px; gap: 9px; }
        .section-title { font-size: 1.05rem; margin-bottom: 6px; }
        .chore-card { padding: 12px 14px; gap: 10px; min-height: 58px; flex-wrap: nowrap; }
        .chore-info { flex: 1; min-width: 0; overflow: hidden; }
        .chore-number-badge { width: 34px; height: 34px; min-width: 34px; font-size: 1.1rem; }
        .chore-name { font-size: 1rem; }
        .chore-checkbox { width: 36px; height: 36px; min-width: 36px; }
        .chore-checkbox ha-icon { --mdc-icon-size: 22px; }
      }

      /* Landscape phones */
      @media (max-width: 900px) and (max-height: 500px) {
        .card-header { padding: 8px 14px; }
        .chores-container { padding: 8px; gap: 6px; }
        .chore-card { padding: 8px 12px; min-height: 48px; flex-wrap: nowrap; }
        .chore-name { font-size: 0.95rem; }
      }

      /* Tablets 601–1023px */
      @media (min-width: 601px) and (max-width: 1023px) {
        .chore-card { padding: 14px 16px; flex-wrap: nowrap; }
        .chore-name { font-size: 1.1rem; }
      }

      /* Desktop ≥1024px — keep compact, never inflate */
      @media (min-width: 1024px) {
        .chores-container { padding: 16px; gap: 10px; }
        .section-title { font-size: 1.2rem; }
        .chore-card { padding: 14px 18px; min-height: 62px; flex-wrap: nowrap; }
        .chore-number-badge { width: 36px; height: 36px; min-width: 36px; font-size: 1.15rem; }
        .chore-name { font-size: 1.05rem; }
        .chore-points { font-size: 0.92rem; }
        .chore-checkbox { width: 38px; height: 38px; min-width: 38px; border-radius: 9px; }
        .chore-checkbox ha-icon { --mdc-icon-size: 22px; }
      }

      /* ── Timed task card ─── */
      .timed-chore-card {
        border-radius: 20px;
        padding: 16px 18px;
        display: flex;
        flex-direction: column;
        gap: 12px;
        box-shadow: 0 3px 10px rgba(0, 0, 0, 0.08);
        border: 3px solid var(--fun-cyan);
        background: color-mix(in srgb, var(--fun-cyan) 10%, var(--card-background-color, #fff));
        transition: transform 0.15s ease, box-shadow 0.15s ease;
        -webkit-user-select: none;
        user-select: none;
      }
      .timed-chore-card.loading { opacity: 0.6; pointer-events: none; }

      /* A long timed title wraps rather than cutting off at "ZZ 771Y timed
         readin…" (#771). */
      .timed-chore-card .chore-name { white-space: normal; overflow-wrap: anywhere; text-overflow: clip; }
      .timed-top-row {
        display: flex;
        align-items: center;
        gap: 12px;
      }
      .timed-rate {
        margin-inline-start: auto;
        font-size: 0.8rem;
        font-weight: 700;
        color: var(--fun-cyan);
        background: rgba(26, 188, 156, 0.12);
        padding: 4px 10px;
        border-radius: 12px;
        white-space: nowrap;
      }
      .timer-display {
        display: flex;
        align-items: center;
        justify-content: center;
        gap: 12px;
        padding: 10px 16px;
        background: var(--secondary-background-color, rgba(0, 0, 0, 0.03));
        border-radius: 14px;
      }
      .timer-counter {
        font-family: 'SF Mono', 'Fira Code', 'Courier New', monospace;
        font-size: 2rem;
        font-weight: 700;
        color: var(--primary-text-color);
        letter-spacing: 0.05em;
        min-width: 100px;
        text-align: center;
      }
      .timer-counter.running { color: var(--fun-green); }
      .timer-counter.paused { color: var(--tm-ink-warn); }
      .timer-points-live {
        font-size: 1.1rem;
        font-weight: 700;
        color: var(--tm-ink-warn);
        display: flex;
        align-items: center;
        gap: 4px;
      }
      .timer-points-live ha-icon { --mdc-icon-size: 18px; color: var(--fun-yellow); }
      .recording-dot {
        width: 10px;
        height: 10px;
        border-radius: 50%;
        background: var(--fun-green);
        animation: pulse-dot 1.5s ease-in-out 2;
      }
      @keyframes pulse-dot {
        0%, 100% { opacity: 1; transform: scale(1); }
        50% { opacity: 0.4; transform: scale(0.7); }
      }
      .paused-badge {
        font-size: 0.7rem;
        font-weight: 700;
        text-transform: uppercase;
        color: var(--tm-ink-warn);
        background: rgba(230, 126, 34, 0.12);
        padding: 3px 8px;
        border-radius: 6px;
        letter-spacing: 0.03em;
      }
      .timer-actions {
        display: flex;
        gap: 10px;
        justify-content: center;
      }
      .timer-btn {
        border: none;
        border-radius: 14px;
        padding: 12px 24px;
        font-size: 1rem;
        font-weight: 700;
        cursor: pointer;
        display: flex;
        align-items: center;
        justify-content: center;
        gap: 8px;
        transition: transform 0.1s ease, box-shadow 0.15s ease;
        -webkit-user-select: none;
        user-select: none;
        -webkit-tap-highlight-color: transparent;
      }
      .timer-btn:active { transform: scale(0.95); }
      .timer-btn.start, .timer-btn.resume {
        background: linear-gradient(135deg, #2ecc71 0%, #27ae60 100%);
        color: white;
        box-shadow: 0 4px 12px rgba(46, 204, 113, 0.35);
        flex: 1;
      }
      .timer-btn.start:hover, .timer-btn.resume:hover {
        box-shadow: 0 6px 16px rgba(46, 204, 113, 0.5);
        transform: scale(1.02);
      }
      .timer-btn.pause {
        background: linear-gradient(135deg, #f39c12 0%, #e67e22 100%);
        color: white;
        box-shadow: 0 4px 12px rgba(243, 156, 18, 0.35);
        flex: 1;
      }
      .timer-btn.pause:hover {
        box-shadow: 0 6px 16px rgba(243, 156, 18, 0.5);
        transform: scale(1.02);
      }
      .timer-btn.stop {
        background: linear-gradient(135deg, #e74c3c 0%, #c0392b 100%);
        color: white;
        box-shadow: 0 4px 12px rgba(231, 76, 60, 0.35);
        padding: 12px 20px;
      }
      .timer-btn.stop:hover {
        box-shadow: 0 6px 16px rgba(231, 76, 60, 0.5);
        transform: scale(1.02);
      }
      /* A locked timed chore (#771): start/resume can't be pressed, so they
         must not look pressable. After the colour rules so it wins. */
      .timer-btn:disabled, .timer-btn:disabled:hover, .timer-btn:disabled:active {
        opacity: 0.45; cursor: default; box-shadow: none; transform: none;
      }
      /* The whole card dims like a locked standard row (#771); opacity and
         filter only, so every design's own colours still show through. */
      .timed-chore-card.tm-timed-locked { opacity: 0.55; filter: grayscale(0.5); }
      .tm-timed-lock-reason {
        display: flex; align-items: flex-start; gap: 4px; margin-top: 3px;
        font-size: 0.78rem; font-weight: 600; line-height: 18px;
        overflow-wrap: anywhere; text-wrap: pretty; -webkit-hyphens: auto; hyphens: auto;
        color: var(--tmd-dim, var(--secondary-text-color));
      }
      .tm-timed-lock-reason ha-icon { --mdc-icon-size: 14px; flex: none; margin-block-start: 2px; }
      .btn-icon { font-size: 1.2rem; }
      .daily-cap-bar {
        display: flex;
        align-items: center;
        gap: 8px;
        font-size: 0.75rem;
        color: var(--secondary-text-color);
        padding: 0 4px;
      }
      .cap-track {
        flex: 1;
        height: 6px;
        background: var(--divider-color, rgba(0, 0, 0, 0.06));
        border-radius: 3px;
        overflow: hidden;
      }
      .cap-fill {
        height: 100%;
        border-radius: 3px;
        background: linear-gradient(90deg, var(--fun-cyan), var(--fun-green));
        transition: width 0.3s ease;
      }
      .cap-fill.warning {
        background: linear-gradient(90deg, var(--fun-orange), var(--fun-red));
      }
      .cap-label {
        font-weight: 600;
        white-space: nowrap;
      }
      .cap-label.near-cap { color: var(--fun-red); font-weight: 700; }

      /* ── Badge strip ── */
      .badge-strip {
        display: flex;
        align-items: center;
        gap: 8px;
        padding: 10px 16px;
        cursor: pointer;
        border-bottom: 1px solid var(--divider-color, #e0e0e0);
      }
      .vacation-banner {
        display: flex;
        align-items: center;
        gap: 10px;
        padding: 12px 16px;
        background: linear-gradient(135deg, #ffe9b3, #ffd27f);
        color: #6b4e00;
        font-weight: 700;
        font-size: 1rem;
        border-bottom: 1px solid var(--divider-color, #e0e0e0);
      }
      .vacation-banner ha-icon { --mdc-icon-size: 24px; }
      .birthday-banner {
        display: flex;
        align-items: center;
        gap: 12px;
        padding: 12px 16px;
        background: linear-gradient(135deg, #ffd1e8, #e3c8ff);
        color: #5b1f6b;
        border-bottom: 1px solid var(--divider-color, #e0e0e0);
      }
      .birthday-banner ha-icon { --mdc-icon-size: 28px; flex-shrink: 0; }
      .bday-text { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
      .birthday-banner .bday-title { font-weight: 800; font-size: 1rem; }
      .birthday-banner .bday-sub { font-size: 0.85rem; font-weight: 600; opacity: 0.85; }
      /* Child undo strip (#918). The --tmd-* tokens only exist under a
         designed style, so classic falls through to the HA theme.
         It sits at the end of the card and sticks to the bottom of the
         screen while the card runs past it: appearing there moves no row,
         and it stays under the thumb on a long list. */
      .tm-child-undo {
        position: sticky;
        bottom: 0;
        z-index: 2;
        display: flex;
        flex-wrap: wrap;
        gap: 8px;
        padding: 10px 16px calc(10px + env(safe-area-inset-bottom, 0px));
        border-top: 1px solid var(--tmd-border, var(--divider-color, #e0e0e0));
        background: var(--tmd-surface, var(--ha-card-background, var(--card-background-color, #fff)));
      }
      .tmd-bd .tm-child-undo { margin-top: 12px; padding-inline: 0; }
      .tm-child-undo button {
        display: inline-flex;
        align-items: center;
        gap: 6px;
        min-height: 44px;
        padding: 6px 14px;
        border: 2px solid var(--tmd-accent, var(--primary-color, #03a9f4));
        border-radius: var(--tmd-radius-sm, 22px);
        background: var(--tmd-surface, var(--card-background-color, #fff));
        color: var(--tmd-text, var(--primary-text-color, #212121));
        font: inherit;
        font-weight: 700;
        cursor: pointer;
      }
      .tm-child-undo button ha-icon { --mdc-icon-size: 20px; color: var(--tmd-accent, var(--primary-color, #03a9f4)); }
      .tm-child-undo button:disabled { opacity: 0.5; cursor: default; }
      .tm-child-undo button:focus-visible { outline: 3px solid var(--tmd-accent, var(--primary-color, #03a9f4)); outline-offset: 2px; }
      .badge-strip:hover { background: var(--secondary-background-color, rgba(0,0,0,0.03)); }
      .badge-strip-label {
        font-size: 12px;
        color: var(--secondary-text-color);
        margin-inline-end: 2px;
        white-space: nowrap;
      }
      .badge-mini {
        width: 28px;
        height: 28px;
        border-radius: 50%;
        display: flex;
        align-items: center;
        justify-content: center;
        --mdc-icon-size: 16px;
        color: #1a1a1a;
        border: 2px solid var(--t);
        background: var(--t);
        flex-shrink: 0;
      }
      .badge-mini.just-earned { animation: badge-earn-pulse 1.6s ease-out; }
      @keyframes badge-earn-pulse {
        0%   { transform: scale(0.6); }
        50%  { transform: scale(1.15); box-shadow: 0 0 0 12px rgba(255,255,255,0.0); }
        100% { transform: scale(1); }
      }
      .badge-strip-more {
        font-size: 12px;
        color: var(--primary-color);
        color: color-mix(in srgb, var(--primary-color, #03a9f4) 60%, var(--primary-text-color, #212121));
        margin-inline-start: 2px;
        white-space: nowrap;
      }

      /* ── Next badge progress (#780) ── */
      .next-badge {
        display: flex;
        align-items: center;
        gap: 10px;
        padding: 10px 16px;
        cursor: pointer;
        border-bottom: 1px solid var(--divider-color, #e0e0e0);
      }
      .next-badge:hover { background: var(--secondary-background-color, rgba(0,0,0,0.03)); }
      .next-badge:focus-visible {
        outline: 2px solid var(--primary-color);
        outline-offset: -2px;
      }
      .next-badge-icon {
        width: 28px;
        height: 28px;
        border-radius: 50%;
        display: flex;
        align-items: center;
        justify-content: center;
        --mdc-icon-size: 16px;
        /* The theme's text colour: a fixed near-black vanished on dark themes. */
        color: var(--primary-text-color, #1a1a1a);
        border: 2px dashed var(--t);
        background: transparent;
        flex-shrink: 0;
        opacity: 0.85;
      }
      .next-badge-body { flex: 1; min-width: 0; }
      .next-badge-top {
        display: flex;
        align-items: baseline;
        gap: 6px;
        margin-bottom: 5px;
      }
      .next-badge-label {
        font-size: 12px;
        color: var(--secondary-text-color);
        white-space: nowrap;
      }
      .next-badge-name {
        font-size: 12.5px;
        font-weight: 700;
        color: var(--primary-text-color);
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
      }
      .next-badge-count {
        margin-inline-start: auto;
        font-size: 12px;
        font-weight: 700;
        color: var(--secondary-text-color);
        white-space: nowrap;
      }
      .next-badge-bar {
        height: 6px;
        border-radius: 3px;
        background: var(--divider-color, #e0e0e0);
        overflow: hidden;
      }
      .next-badge-bar i {
        display: block;
        height: 100%;
        border-radius: 3px;
        transition: width 0.4s ease;
      }
      .next-badge-nudge {
        margin-top: 5px;
        font-size: 12px;
        font-weight: 700;
        color: var(--primary-color);
        color: color-mix(in srgb, var(--primary-color, #03a9f4) 60%, var(--primary-text-color, #212121));
      }

      /* ══════════════════════════════════════════════════════════════════
         DESIGNED STYLES (playroom / console / cleanpro)
         Shared .tmd kit + tokens come from taskmate-design.js styles().
         Only card-specific layout classes live here.
         Ported from docs/design/redesigns/frag/03-child.html.
      ══════════════════════════════════════════════════════════════════ */
      .tmd-chores { display: grid; gap: 11px; }
      /* Status colours as text. Mint, gold and cyan on the light surfaces sat
         at 2-3:1; mixing in the style's text colour deepens them on light
         and lifts them on dark, keeping the hue. Accessible keeps its
         Okabe-Ito accent and draws the rest in its high-contrast ink;
         Graphite's accent is a near-black band colour, so it uses the ink. */
      :host([data-tm-design]:not([data-tm-design="classic"])) {
        --tm-ink-accent: color-mix(in srgb, var(--tmd-accent) 55%, var(--tmd-text));
        --tm-ink-good: color-mix(in srgb, var(--tmd-good) 45%, var(--tmd-text));
        --tm-ink-bad: color-mix(in srgb, var(--tmd-bad) 45%, var(--tmd-text));
        --tm-ink-gold: color-mix(in srgb, var(--tmd-gold) 50%, var(--tmd-text));
        /* Warn needs the most ink: Playroom's amber holds 4.9:1 at 40%. */
        --tm-ink-warn: color-mix(in srgb, var(--tmd-warn) 40%, var(--tmd-text));
      }
      :host([data-tm-design="accessible"]) {
        --tm-ink-accent: var(--tmd-accent);
        --tm-ink-good: var(--tmd-text); --tm-ink-bad: var(--tmd-text); --tm-ink-gold: var(--tmd-text);
      }
      :host([data-tm-design="graphite"]) { --tm-ink-accent: var(--tmd-text); }
      /* Done and locked rows read as finished / not yet by fading their
         decoration (picture, tick, disabled button), greying the number and
         the name. The row itself no longer fades: that took every word in it
         below 4.5:1. */
      :is(.tmd-chore, .tmd-quest, .tmd-check):is(.done, .dimmed) :is(.ch-emoji, .q-emoji, .c-emoji) { opacity: 0.5; }
      :is(.tmd-chore, .tmd-quest, .tmd-check).done :is(.num-badge, .q-num, .c-num) { opacity: 0.5; }
      :is(.tmd-chore, .tmd-quest, .tmd-check).dimmed .btn { opacity: 0.5; }
      /* A locked chore's Done button (#771 locks, dependencies, not due).
         Fading the coloured button left a dark label on a darker smear in
         the dark styles. It now reads as the same button, switched off: a
         flat neutral fill, a dashed dim edge, the dim ink (4.5:1 or better on
         every style), and no pointer. The row's lock tag and the button's
         aria-label still say why. The :host prefix outranks the per-style
         dark-mode label colours in the design kit. */
      :host([data-tm-design]) :is(.tmd-chore, .tmd-quest, .tmd-check) .btn.tm-btn-locked:disabled {
        opacity: 1;
        background: var(--tmd-surface);
        color: var(--tmd-dim);
        box-shadow: none;
        outline: 1px dashed var(--tmd-dim);
        outline-offset: -1px;
        cursor: not-allowed;
      }
      :is(.tmd-chore, .tmd-check).dimmed :is(.num-badge, .c-num) { --ac: color-mix(in srgb, var(--tmd-dim) 60%, var(--tmd-surface)); }
      .tmd-quest.dimmed .q-num { color: var(--tmd-dim); }
      :is(.tmd-chore, .tmd-quest, .tmd-check):is(.done, .dimmed) :is(.ch-name, .q-name, .c-name) { color: var(--tmd-dim); }
      /* The designed chore lists are one-column grids. An auto column sizes
         to the widest row's min-content, and a nowrap chore name makes that
         the whole name, so a long name pushed every row's Done button off a
         phone-width card (#916). minmax(0, 1fr) pins the column to the card
         width, and the name ellipsises instead. */
      .tmd-chores, .tmd-quests, .tmd-checklist { grid-template-columns: minmax(0, 1fr); }
      .tmd-chore {
        display: flex; align-items: center; gap: 10px;
        background: var(--tmd-surface-2);
        border-radius: 18px; padding: 11px 13px;
      }
      /* Number badges: a light wash of the row tone with a dark same-hue
         digit. White on the brighter tones (mint, gold, cyan) fell to 1.8:1;
         this holds 5:1 or better on every tone of every style. */
      .tmd-chore .num-badge {
        width: 30px; height: 30px; border-radius: 12px; flex: none;
        display: grid; place-items: center;
        font-family: var(--tmd-font-display); font-weight: 800;
        color: color-mix(in srgb, var(--ac, var(--tmd-accent)) 28%, #000);
        background: color-mix(in srgb, var(--ac, var(--tmd-accent)) 72%, #fff);
      }
      .tmd-chore .ch-emoji {
        font-size: 22px; flex: none;
        inline-size: 30px; display: grid; place-items: center;
      }
      .tmd-chore .ch-mid { flex: 1; min-width: 0; }
      .tmd-chore .ch-name {
        font-weight: 800; font-size: 15px;
      }
      .tmd-chore.done .ch-name { text-decoration: line-through; }
      .tmd-chore .done-chip {
        background: transparent; border-color: transparent; color: var(--tm-ink-good);
      }
      .tmd-chore .chip.soft { color: var(--tm-ink-accent); }

      /* Console — quest log rows */
      .tmd-quest {
        display: flex; align-items: center; gap: 10px;
        background: var(--tmd-surface-2); border: 1px solid var(--tmd-border);
        border-radius: 8px; padding: 10px 11px;
      }
      .tmd-quest .q-num { width: 22px; font-size: 14px; color: var(--tm-ink-accent); }
      .tmd-quest .q-emoji { font-size: 19px; flex: none; }
      .tmd-quest .q-mid { flex: 1; min-width: 0; }
      .tmd-quest .q-name {
        font-weight: 700;
      }
      .tmd-quest.done .q-name { text-decoration: line-through; }
      .tmd-quest .q-xp { font-size: 12px; color: var(--tm-ink-gold); }
      .tmd-quest .q-cleared { font-size: 12px; color: var(--tm-ink-good); }

      /* Clean Pro — tidy checklist */
      .tmd-checklist { display: grid; gap: 0; }
      .tmd-check {
        display: flex; align-items: center; gap: 10px; padding: 11px 2px;
      }
      .tmd-check + .tmd-check { border-top: 1px solid var(--tmd-border); }
      .tmd-check .c-num {
        width: 26px; height: 26px; border-radius: 8px; flex: none;
        display: grid; place-items: center; font-size: 12px;
        font-family: var(--tmd-font-display); font-weight: 800;
        color: color-mix(in srgb, var(--ac, var(--tmd-accent)) 28%, #000);
        background: color-mix(in srgb, var(--ac, var(--tmd-accent)) 72%, #fff);
      }
      .tmd-check .c-emoji { font-size: 18px; flex: none; }
      .tmd-check .c-mid { flex: 1; min-width: 0; }
      .tmd-check .c-name {
        font-weight: 600;
      }
      .tmd-check.done .c-name { text-decoration: line-through; }
      .tmd-check .c-pts { background: transparent; }
      /* Chore names wrap to two lines before they clip, so "Empty the
         dishwasher and…" still says which job it is. overflow-wrap breaks a
         long compound or a pasted link that has no space to wrap at. */
      .tmd-chore .ch-name, .tmd-quest .q-name, .tmd-check .c-name {
        display: -webkit-box; -webkit-box-orient: vertical;
        -webkit-line-clamp: 2; line-clamp: 2;
        overflow: hidden; overflow-wrap: anywhere; line-height: 1.25;
      }
      .tmd-check .c-done {
        background: transparent; border-color: transparent; color: var(--tm-ink-good);
      }

      /* Done, but a parent still has to approve it: the warn role and an
         hourglass instead of the paid green tick. The :host prefix outranks
         graphite's .tmd-check.done rules in taskmate-design.js. */
      :host([data-tm-design]:not([data-tm-design="classic"])) .tmd-chore.done.awaiting,
      :host([data-tm-design]:not([data-tm-design="classic"])) .tmd-quest.done.awaiting,
      :host([data-tm-design]:not([data-tm-design="classic"])) .tmd-check.done.awaiting { opacity: 1; }
      :host([data-tm-design]:not([data-tm-design="classic"])) .tmd-chore.done.awaiting .ch-name,
      :host([data-tm-design]:not([data-tm-design="classic"])) .tmd-quest.done.awaiting .q-name,
      :host([data-tm-design]:not([data-tm-design="classic"])) .tmd-check.done.awaiting .c-name { text-decoration: none; color: var(--tmd-text); }
      :host([data-tm-design]:not([data-tm-design="classic"])) .tmd-check.done.awaiting .c-num {
        background: var(--tmd-warn); border-color: var(--tmd-warn);
      }
      /* Amber as text: the raw warn token sits near 2:1 on the light
         surfaces, so mix in the style's text colour (deeper on light, lifted
         on dark) to keep the hue at 4.5:1 or better. */
      :host([data-tm-design]:not([data-tm-design="classic"])) {
        --tm-ink-warn: color-mix(in srgb, var(--tmd-warn) 40%, var(--tmd-text));
      }
      /* Undo chip: a tick (finished) or "⏳ Waiting" (a grown-up still has to
         check it), then the undo arrow behind a hairline so the chip reads as
         something to tap. */
      .tmd-undochip { display: inline-flex; align-items: center; gap: 5px; white-space: nowrap; flex: none; }
      .tmd-undochip .u-undo {
        padding-inline-start: 5px;
        border-inline-start: 1px solid color-mix(in srgb, currentColor 40%, transparent);
      }
      :host([data-tm-design]:not([data-tm-design="classic"])) .tmd-undochip:is(.done-chip, .c-done) {
        border-color: color-mix(in srgb, currentColor 40%, transparent);
      }
      :host([data-tm-design]:not([data-tm-design="classic"])) .tmd-undochip.waiting-chip {
        color: var(--tm-ink-warn);
        background: color-mix(in srgb, var(--tmd-warn) 14%, var(--tmd-surface));
        border-color: color-mix(in srgb, var(--tmd-warn) 55%, transparent);
        font-size: 13px; padding-inline: 8px;
      }
      .tmd-chore.awaiting .num-badge ha-icon,
      .tmd-check.awaiting .c-num ha-icon { --mdc-icon-size: 16px; color: #3a2600; }
      :host([data-tm-design="graphite"]:not([data-tm-dark])) .tmd-check.awaiting .c-num ha-icon { color: #fff; }
      .tmd-quest.awaiting .q-num ha-icon { --mdc-icon-size: 16px; }

      /* Designed: timed task card. The designed lists reuse the classic timed
         card (_designTimed -> _renderTimedChoreCard), so without these it kept
         its light cyan classic look inside every designed style, dark ones
         included (#771). Everything here comes from the shadow-scoped --tmd-*
         tokens, so each design and its dark variant follow automatically;
         classic is untouched (it carries no tokens and is excluded). The
         per-design rules repeat the :not(classic) guard only to match the
         shared rules' specificity, so source order lets them win. */
      :host([data-tm-design]:not([data-tm-design="classic"])) .timed-chore-card {
        background: var(--tmd-surface-2); color: var(--tmd-text);
        border: 1px solid var(--tmd-border); border-radius: var(--tmd-radius);
        box-shadow: none; font-family: var(--tmd-font-body);
      }
      :host([data-tm-design="accessible"]:not([data-tm-design="classic"])) .timed-chore-card { border-width: 2px; }
      :host([data-tm-design="console"]:not([data-tm-design="classic"])) .timed-chore-card { border-radius: 8px; }
      :host([data-tm-design]:not([data-tm-design="classic"])) .timed-chore-card .chore-name {
        color: var(--tmd-text); font-family: var(--tmd-font-display);
        /* The title wraps instead of cutting off at "ZZ 771X timed ru…" while
           space was left beside it on a phone (#771). */
        white-space: normal; overflow: visible; text-overflow: clip; overflow-wrap: anywhere;
      }
      /* The rate chip stays beside the title — a long title wraps next to it
         — and only drops to its own line when the row can't hold a readable
         title column next to it at all. */
      :host([data-tm-design]:not([data-tm-design="classic"])) .timed-top-row { align-items: flex-start; flex-wrap: wrap; row-gap: 6px; }
      :host([data-tm-design]:not([data-tm-design="classic"])) .timed-top-row .chore-details { flex: 1 1 0; min-width: 8em; }
      :host([data-tm-design]:not([data-tm-design="classic"])) .timed-top-row .chore-number-badge { flex: none; }
      :host([data-tm-design]:not([data-tm-design="classic"])) .timed-chore-card .chore-number-badge {
        background: var(--tmd-accent); color: #fff;
        border-radius: var(--tmd-radius-sm); box-shadow: none; text-shadow: none;
      }
      :host([data-tm-design]:not([data-tm-design="classic"])) .timed-rate {
        color: var(--tmd-accent);
        background: color-mix(in srgb, var(--tmd-accent) 14%, transparent);
      }
      :host([data-tm-design]:not([data-tm-design="classic"])) .timer-display {
        background: var(--tmd-surface); border: 1px solid var(--tmd-border);
        border-radius: var(--tmd-radius-sm);
      }
      :host([data-tm-design]:not([data-tm-design="classic"])) .timer-counter { color: var(--tmd-text); font-family: var(--tmd-font-mono); }
      :host([data-tm-design]:not([data-tm-design="classic"])) .timer-counter.running { color: var(--tmd-good); }
      :host([data-tm-design]:not([data-tm-design="classic"])) .timer-counter.paused { color: var(--tm-ink-warn); }
      :host([data-tm-design]:not([data-tm-design="classic"])) .timer-points-live { color: var(--tmd-gold); }
      :host([data-tm-design]:not([data-tm-design="classic"])) .timer-points-live ha-icon { color: var(--tmd-gold); }
      :host([data-tm-design]:not([data-tm-design="classic"])) .recording-dot { background: var(--tmd-good); }
      :host([data-tm-design]:not([data-tm-design="classic"])) .paused-badge {
        color: var(--tm-ink-warn);
        background: color-mix(in srgb, var(--tmd-warn) 16%, transparent);
      }
      :host([data-tm-design]:not([data-tm-design="classic"])) .timer-btn {
        font-family: var(--tmd-font-display); border-radius: var(--tmd-radius-sm);
        box-shadow: none;
      }
      :host([data-tm-design]:not([data-tm-design="classic"])) .timer-btn.start, :host([data-tm-design]:not([data-tm-design="classic"])) .timer-btn.resume { background: var(--tmd-good); color: #06301f; }
      :host([data-tm-design]:not([data-tm-design="classic"])) .timer-btn.pause { background: var(--tmd-warn); color: #3a2600; }
      :host([data-tm-design]:not([data-tm-design="classic"])) .timer-btn.stop { background: var(--tmd-bad); color: #3a0d0d; }
      /* Console's primary action is its accent gradient, as on its Done button. */
      :host([data-tm-design="console"]:not([data-tm-design="classic"])) .timer-btn.start,
      :host([data-tm-design="console"]:not([data-tm-design="classic"])) .timer-btn.resume {
        color: #06101c;
        background: linear-gradient(135deg, var(--tmd-accent), color-mix(in srgb, var(--tmd-accent) 80%, var(--tmd-accent2)));
      }
      /* Graphite: actions are near-black on light / near-white on dark, colour
         is kept for meaning only — Done (stop) reads as the primary confirm. */
      :host([data-tm-design="graphite"]:not([data-tm-design="classic"])) .timer-btn.start,
      :host([data-tm-design="graphite"]:not([data-tm-design="classic"])) .timer-btn.resume,
      :host([data-tm-design="graphite"]:not([data-tm-design="classic"])) .timer-btn.stop {
        background: var(--tmd-text); color: var(--tmd-surface);
        font-family: var(--tmd-font-body); font-weight: 500;
      }
      /* Graphite dark keeps --tmd-accent a dark grey (header bands), so text
         drawn in it would vanish on the dark surface — use the text colour. */
      :host([data-tm-design="graphite"]:not([data-tm-design="classic"])) .timed-rate {
        color: var(--tmd-text); background: var(--tmd-surface);
        border: 1px solid var(--tmd-border);
      }
      /* Console's accent is a bright cyan: dark digits, as on its buttons. */
      :host([data-tm-design="console"]:not([data-tm-design="classic"])) .timed-chore-card .chore-number-badge { color: #06101c; }
      :host([data-tm-design="graphite"]:not([data-tm-design="classic"])) .timer-btn.pause {
        background: transparent; color: var(--tmd-text); border: 1px solid var(--tmd-border);
      }
      :host([data-tm-design]:not([data-tm-design="classic"])) .daily-cap-bar { color: var(--tmd-dim); }
      :host([data-tm-design]:not([data-tm-design="classic"])) .cap-track { background: var(--tmd-surface); border: 1px solid var(--tmd-border); }
      :host([data-tm-design]:not([data-tm-design="classic"])) .cap-fill { background: var(--tmd-accent); }
      :host([data-tm-design]:not([data-tm-design="classic"])) .cap-fill.warning { background: var(--tmd-bad); }
      :host([data-tm-design]:not([data-tm-design="classic"])) .cap-label.near-cap { color: var(--tmd-bad); }

      /* Designed: shared chore meta (mandatory / photo / description / dim states) */
      .tmd-meta { display: flex; flex-wrap: wrap; align-items: center; gap: 5px; margin-top: 3px; }
      /* A tag whose text wraps on a narrow card ("🕒 Every 3 days · Next:
         Friday") keeps a clean rounded box: a fixed radius instead of a
         999px pill, which pinched a two-line tag into a lozenge, and room
         between the lines (#771). One line looks the same as before. */
      .tmd-tag {
        display: inline-flex; align-items: center; gap: 3px;
        font-size: 12px; font-weight: 800; line-height: 1.25;
        padding: 2px 7px; border-radius: 9px;
        max-width: 100%; overflow-wrap: anywhere;
        background: var(--tmd-surface-2); color: var(--tmd-dim);
        border: 1px solid var(--tmd-border);
      }
      /* Lock reasons (_designWhyTag): the icon sits on the first line and the
         words wrap under each other, never under the icon; \`pretty\` keeps a
         lone last word off its own line where it can. */
      .tmd-why { align-items: flex-start; text-wrap: pretty; }
      .tmd-why-ic { flex: none; }
      .tmd-why-tx { min-width: 0; -webkit-hyphens: auto; hyphens: auto; }
      .tmd-tag.mandatory { background: color-mix(in srgb, var(--tmd-bad) 16%, transparent); color: var(--tm-ink-bad); border-color: transparent; }
      .tmd-tag.tm-early-bird { background: color-mix(in srgb, var(--tmd-warn, #f39c12) 24%, transparent); color: var(--tmd-text); border-color: transparent; }
      .tmd-tag.tm-green-bonus { background: color-mix(in srgb, var(--tmd-good, #27ae60) 24%, transparent); color: var(--tmd-text); border-color: transparent; }
      .tmd-tag.training { background: color-mix(in srgb, #2471a3 16%, transparent); color: color-mix(in srgb, #2471a3 70%, var(--tmd-text)); border-color: transparent; },       .tmd-tag.tm-early-bird { background: color-mix(in srgb, var(--tmd-warn, #f39c12) 24%, transparent); color: var(--tmd-text); border-color: transparent; }
      .tmd-tag.auction { background: color-mix(in srgb, #7e57c2 18%, transparent); color: color-mix(in srgb, #7e57c2 70%, var(--tmd-text)); border-color: transparent; }
      .tmd-tag.photo { background: color-mix(in srgb, var(--tmd-accent) 14%, transparent); color: var(--tm-ink-accent); border-color: transparent; }
      .tmd-desc { font-size: 12px; color: var(--tmd-dim); margin-top: 3px; white-space: normal; line-height: 1.3; }
      .tmd-reject {
        margin-top: 4px; padding: 4px 8px; border-radius: 8px;
        font-size: 12px; font-weight: 700; line-height: 1.3;
        white-space: normal; overflow-wrap: anywhere;
        background: color-mix(in srgb, var(--tmd-bad) 14%, transparent); color: var(--tm-ink-bad);
      }
      .tmd-chore.mandatory, .tmd-quest.mandatory, .tmd-check.mandatory {
        box-shadow: inset 3px 0 0 0 var(--tmd-bad);
        padding-inline-start: 20px;
      }
      /* Clickable done-state chips (tap to undo) */
      .tmd-undochip { cursor: pointer; font: inherit; font-weight: 800; line-height: 1; }
      .tmd-undochip:hover { filter: brightness(0.97); }
      .tmd-undochip[disabled] { opacity: 0.6; cursor: default; }
      .q-undo { background: var(--tmd-surface-2); color: var(--tmd-dim); border: 1px solid var(--tmd-border); padding: 7px 10px; font-size: 14px; }

      /* Designed: an explicit chore picture in the glyph slot. The emoji it
         replaces is sized by font-size, which an ha-icon ignores, so each row
         type restates its own size. Inherits the row accent so the icon reads
         as part of the style rather than a pasted-in glyph. */
      .tmd-glyph-icon { color: var(--ac, var(--tmd-accent)); display: block; }
      .tmd-chore .ch-emoji .tmd-glyph-icon { --mdc-icon-size: 22px; }
      .tmd-quest .q-emoji .tmd-glyph-icon { --mdc-icon-size: 19px; }
      .tmd-check .c-emoji .tmd-glyph-icon { --mdc-icon-size: 18px; }

      /* Designed: pending-points + countdown chips on the header/section */
      .tmd-freeze {
        margin-inline-start: auto; display: inline-flex; align-items: center; gap: 3px;
        font-size: 12px; font-weight: 800; padding: 4px 9px; border-radius: 999px;
        background: rgba(var(--tmd-hd-scrim, 0,0,0), .18); color: var(--tmd-hd-text, #fff); white-space: nowrap;
      }
      .tmd-freeze + .tmd-pending { margin-inline-start: 6px; }
      .tmd-pending {
        margin-inline-start: auto; display: inline-flex; align-items: center; gap: 4px;
        font-size: 12px; font-weight: 800; padding: 4px 9px; border-radius: 999px;
        background: rgba(var(--tmd-hd-scrim, 0,0,0), .18); color: var(--tmd-hd-text, #fff);
      }
      /* Designed: the child's balance on the header's end edge, with any
         points awaiting approval stacked under it so the title keeps its
         room on a phone. */
      .tmd-hd-end {
        margin-inline-start: auto; flex: none;
        display: flex; flex-direction: column; align-items: flex-end; gap: 3px;
      }
      .tmd-hd-end .tmd-pending {
        margin-inline-start: 0; padding: 2px 8px; gap: 3px; white-space: nowrap;
        font-variant-numeric: tabular-nums;
      }
      .tmd-hd-end .tmd-pending ha-icon { --mdc-icon-size: 13px; }
      .tmd-bal {
        display: inline-flex; align-items: center; gap: 4px;
        font-family: var(--tmd-font-display); font-size: 15px; font-weight: 800;
        padding: 5px 11px; border-radius: 999px;
        /* A deeper shade of the header colour, not a white wash: white text
           on a 25% white tint measured 2-3:1. Opaque, so a Playroom gradient
           or season band under it can't lighten it; 45% header + black keeps
           white text at 4.5:1 or better even on a white or yellow header.
           The rgba line covers old WebKit without color-mix. */
        background: rgba(0,0,0,.45);
        background: color-mix(in srgb, var(--hd, var(--tmd-accent)) 45%, #000);
        color: #fff; white-space: nowrap;
        font-variant-numeric: tabular-nums;
      }
      .tmd-bal ha-icon { --mdc-icon-size: 18px; }
      /* Clean Pro / Graphite: an open-ended chore has no price chip; say who
         sets it under the name instead of "+0". */
      .tmd-check .c-oe { font-size: 12px; font-weight: 600; color: var(--tmd-dim); margin-top: 2px; }
      .tmd-section {
        display: flex; align-items: center; gap: 8px; margin-bottom: 8px;
        flex-wrap: wrap; row-gap: 4px;
        font-family: var(--tmd-font-display); font-weight: 800; font-size: 14px; color: var(--tmd-text);
      }
      .tmd-countdown {
        margin-inline-start: auto; display: inline-flex; align-items: center; gap: 4px;
        font-size: 12px; font-weight: 700; color: var(--tmd-dim);
        max-width: 100%; min-width: 0;
      }
      .tmd-countdown.soon { color: var(--tm-ink-warn); }
      /* Chores first: the countdown is a quiet note on the title row. */
      .tmd-countdown { font-weight: 600; font-variant-numeric: tabular-nums; }
      .tmd-countdown ha-icon { --mdc-icon-size: 13px; }
      /* Done/total under the section title: finished in good, waiting for
         a grown-up in warn, the rest is track. */
      .tmd-progress {
        flex: 1 0 100%; display: flex; block-size: 4px; margin-top: 4px;
        border-radius: 999px; overflow: hidden; background: var(--tmd-border);
      }
      .tmd-progress i { display: block; block-size: 100%; }
      .tmd-progress .fin { background: var(--tmd-good); }
      .tmd-progress .wait { background: var(--tmd-warn); }
      /* "Show N finished" at the end of a long list. */
      .tmd-finished-toggle {
        display: flex; align-items: center; justify-content: center; gap: 6px;
        inline-size: 100%; min-block-size: 44px; margin-top: 10px; padding: 8px 12px;
        border: 1px dashed var(--tmd-border); border-radius: var(--tmd-radius-sm, 12px);
        background: transparent; color: var(--tmd-dim);
        font: inherit; font-weight: 700; font-size: 14px; cursor: pointer;
      }
      .tmd-finished-toggle ha-icon { --mdc-icon-size: 20px; }
      .tmd-finished-toggle:focus-visible { outline: 3px solid var(--tmd-accent); outline-offset: 2px; }
      .tmd-finished { margin-top: 10px; }
      .tmd-goals > * { margin: 12px 0 0; }

      /* Designed: badge strip */
      .tmd-badges {
        display: flex; align-items: center; gap: 7px; flex-wrap: wrap;
        padding: 9px 11px; margin-bottom: 11px;
        background: var(--tmd-surface-2); border: 1px solid var(--tmd-border);
        border-radius: var(--tmd-radius-sm); cursor: pointer;
      }
      .tmd-badges .lbl { font-size: 12px; font-weight: 800; color: var(--tmd-dim); text-transform: uppercase; letter-spacing: .04em; }
      .tmd-badge-mini {
        width: 26px; height: 26px; border-radius: 50%; display: grid; place-items: center;
        background: var(--t, var(--tmd-accent)); color: #fff;
      }
      .tmd-badge-mini ha-icon { --mdc-icon-size: 16px; color: #fff; }
      /* Accessible's Okabe-Ito discs are light (white on orange was 2.3:1),
         so the glyph goes dark and a solid ring holds the disc's edge. */
      :host([data-tm-design="accessible"]) .tmd-badge-mini { box-sizing: border-box; border: 1.5px solid var(--tmd-border); }
      :host([data-tm-design="accessible"]) .tmd-badge-mini ha-icon { color: #111; }
      .tmd-badges .more { font-size: 12px; font-weight: 800; color: var(--tm-ink-accent); }

      /* Designed: next badge progress (#780) */
      .tmd-next-badge {
        display: flex; align-items: center; gap: 9px;
        padding: 9px 11px; margin-bottom: 11px;
        background: var(--tmd-surface-2); border: 1px solid var(--tmd-border);
        border-radius: var(--tmd-radius-sm); cursor: pointer;
      }
      .tmd-next-badge:focus-visible { outline: 2px solid var(--tmd-accent); outline-offset: 1px; }
      .tmd-next-badge .ic {
        width: 26px; height: 26px; border-radius: 50%; display: grid; place-items: center;
        border: 2px dashed var(--t, var(--tmd-accent)); color: var(--tmd-dim); flex-shrink: 0;
      }
      .tmd-next-badge .ic ha-icon { --mdc-icon-size: 15px; }
      .tmd-next-badge .bd { flex: 1; min-width: 0; }
      .tmd-next-badge .top { display: flex; align-items: baseline; gap: 6px; margin-bottom: 5px; }
      .tmd-next-badge .lbl {
        font-size: 12px; font-weight: 800; color: var(--tmd-dim);
        text-transform: uppercase; letter-spacing: .04em; white-space: nowrap;
      }
      .tmd-next-badge .nm {
        font-size: 12.5px; font-weight: 700; color: var(--tmd-text);
        overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
      }
      .tmd-next-badge .cnt {
        margin-inline-start: auto; font-size: 12px; font-weight: 800;
        color: var(--tmd-dim); white-space: nowrap;
      }
      .tmd-next-badge .bar {
        height: 6px; border-radius: 999px; background: var(--tmd-border); overflow: hidden;
      }
      .tmd-next-badge .bar i {
        display: block; height: 100%; border-radius: 999px; transition: width .4s ease;
      }
      .tmd-next-badge .nudge {
        margin-top: 5px; font-size: 12px; font-weight: 800; color: var(--tm-ink-accent);
      }
      /* Playroom is chunkier, console squares everything off, accessible needs
         a solid ring rather than a dashed one to stay legible. */
      :host([data-tm-design="playroom"]) .tmd-next-badge .bar { height: 8px; }
      :host([data-tm-design="console"]) .tmd-next-badge .bar,
      :host([data-tm-design="console"]) .tmd-next-badge .bar i { border-radius: 0; }
      :host([data-tm-design="accessible"]) .tmd-next-badge .ic { border-style: solid; }
      :host([data-tm-design="accessible"]) .tmd-next-badge .bar { height: 10px; }
      :host([data-tm-design="accessible"]) .tmd-next-badge .nm,
      :host([data-tm-design="accessible"]) .tmd-next-badge .cnt { font-size: 14px; }
      :host([data-tm-design="accessible"]) .tmd-next-badge .nudge { font-size: 13px; }

      /* Designed: vacation banner + swappable section */
      .tmd-vacation {
        display: flex; align-items: center; gap: 7px; padding: 9px 11px; margin-bottom: 11px;
        background: color-mix(in srgb, var(--tmd-warn) 16%, transparent); color: var(--tm-ink-warn);
        border-radius: var(--tmd-radius-sm); font-weight: 700; font-size: 12.5px;
      }
      .tmd-birthday {
        display: flex; align-items: center; gap: 10px; padding: 10px 12px; margin-bottom: 11px;
        background: color-mix(in srgb, var(--tmd-accent) 16%, transparent); color: var(--tmd-text);
        border: 1px solid color-mix(in srgb, var(--tmd-accent) 40%, transparent);
        border-radius: var(--tmd-radius-sm);
      }
      .tmd-birthday ha-icon { --mdc-icon-size: 26px; color: var(--tmd-accent); flex-shrink: 0; }
      .tmd-birthday .bday-title { font-weight: 800; font-size: 14px; }
      .tmd-birthday .bday-sub { font-size: 12px; font-weight: 600; color: var(--tmd-dim); }
      .tmd-swaps { margin-top: 12px; }
      .tmd .bar > i { background: var(--tm-child, var(--tmd-bar, var(--tmd-accent))); }
      .avatar-container, .tmd-av-wrap { position: relative; }

      /* ── Care strips in dark mode ──
         Same meaning per strip, dark ground, light text (all past 4.5:1).
         The first rule catches a strip with no dark variant of its own. */
      .tm-care-wrap.dark .tm-care { background: #232831; color: #e6eaf1; border: 1px solid #3a414d; }
      .tm-care-wrap.dark .tm-care-sick { background: #1d2b44; color: #bcd3ff; border-color: #2f4570; }
      .tm-care-wrap.dark .tm-care-away { background: #2d2140; color: #dcc8f7; border-color: #4a3568; }
      .tm-care-wrap.dark .tm-care-redeem,
      .tm-care-wrap.dark .tm-care-screen.low { background: #3a2a12; color: #ffd699; border-color: #5c4220; }
      .tm-care-wrap.dark .tm-care-goal,
      .tm-care-wrap.dark .tm-care-appeal.overturned { background: #173323; color: #b6e8c4; border-color: #285a3c; }
      .tm-care-wrap.dark .tm-care-goal.reached { background: #1d4029; }
      .tm-care-wrap.dark .tm-care-owed { background: #2c2038; color: #e2c9f7; border-color: #4a3260; }
      .tm-care-wrap.dark .tm-care-owed .ic ha-icon { color: #c99be8; }
      .tm-care-wrap.dark .tm-care-record { background: #3a3110; color: #ffe08a; border-color: #5c4c1a; }
      .tm-care-wrap.dark .tm-care-expiry { background: #3a2a12; color: #ffd699; border-color: #5c4220; }
      .tm-care-wrap.dark .tm-care-gift { background: #3a1a2b; color: #ffc6df; border-color: #5e2a45; }
      .tm-care-wrap.dark .tm-care-rate { background: #3a3110; color: #ffe08a; border-color: #5c4c1a; }
      .tm-care-wrap.dark .tm-care-forecast { background: #1d2b44; color: #bcd3ff; border-color: #2f4570; }
      .tm-care-wrap.dark .tm-care-check { background: #24214a; color: #d3ceff; border-color: #3b3672; }
      .tm-care-wrap.dark .tm-care-praise { background: #12313d; color: #b3e3f2; border-color: #1f4f60; }
      .tm-care-wrap.dark .tm-care-warning { background: #3a3510; color: #fff0a0; border-color: #5c541a; }
      .tm-care-wrap.dark .tm-care-screen { background: #12313d; color: #b3e3f2; border-color: #1f4f60; }
      .tm-care-wrap.dark .tm-care-screen.out { background: #3d1a1a; color: #ffc4c4; border-color: #632a2a; }
      .tm-care-wrap.dark .tm-care-appeal,
      .tm-care-wrap.dark .tm-care-appealable { background: #1f2547; color: #c7d0ff; border-color: #343d70; }
      .tm-care-wrap.dark .tm-care-appeal.upheld,
      .tm-care-wrap.dark .tm-care-boost-next { background: #232831; color: #c9d0dc; border-color: #3a414d; }
      .tm-care-wrap.dark .tm-care-boost { background: linear-gradient(120deg, #3d2610, #3a3010); color: #ffd9a8; border-color: #7a4a12; }
      .tm-care-wrap.dark .tm-boost-clock,
      .tm-care-wrap.dark .tm-boost-new { color: #ffb35c; }
      .tm-care-wrap.dark .tm-boost-clock small { color: #e0b080; }
      .tm-care-wrap.dark .tm-goal-bar { background: rgba(255,255,255,.14); }
      .tm-care-wrap.dark .tm-goal-bar i { background: var(--tm-child, #4cc77a); }
      .tm-care-wrap.dark .tm-goal-change { background: rgba(255,255,255,.12); }

      /* ── Compact density (density: compact) ──
         Smaller header, one line per chore, smaller tick boxes. Classic rules
         first, then each designed row type. */
      .compact .card-header { padding: 10px 14px; gap: 10px; }
      .compact .avatar-container { width: 30px; height: 30px; min-width: 30px; }
      .compact .avatar-container ha-icon { --mdc-icon-size: 19px; }
      .compact .avatar-edit-dot { width: 14px; height: 14px; bottom: -3px; inset-inline-end: -3px; }
      .compact .avatar-edit-dot ha-icon { --mdc-icon-size: 9px; }
      .compact .child-name { font-size: 15px; }
      .compact .child-level { margin-top: 2px; }
      .compact .points-display { padding: 4px 10px; }
      .compact .stars-value { font-size: 0.95rem; }
      .compact .chores-container { padding: 8px 10px; gap: 5px; }
      .compact .section-title { font-size: 1rem; margin-bottom: 2px; padding: 0; gap: 6px; }
      .compact .section-title ha-icon { --mdc-icon-size: 18px; }
      .compact .chore-card { padding: 6px 10px; min-height: 0; gap: 8px; border-width: 2px; border-radius: 12px; box-shadow: none; }
      .compact .chore-info { gap: 8px; }
      .compact .chore-number-badge { width: 24px; height: 24px; min-width: 24px; font-size: 0.8rem; transform: none; box-shadow: none; }
      .compact .chore-number-badge ha-icon { --mdc-icon-size: 15px; }
      .compact .chore-details { flex-direction: row; flex-wrap: wrap; align-items: center; gap: 2px 10px; }
      .compact .chore-name, .compact .chore-card .chore-details > .chore-name { display: block; flex: 1 1 auto; min-width: 0; font-size: 0.95rem; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
      .compact .chore-points { font-size: max(12px, 0.8rem); }
      .compact .chore-description { display: none; }
      .compact .chore-checkbox { width: 22px; height: 22px; min-width: 22px; border-width: 2px; border-radius: 6px; box-shadow: none; }
      .compact .chore-checkbox ha-icon { --mdc-icon-size: 15px; }
      .compact .tmd-hd { padding: 9px 12px; gap: 9px; }
      .compact .tmd-hd .tt { font-size: 14px; }
      .compact .tmd-bd { padding: 10px; }
      .compact .tmd-section { margin-bottom: 6px; font-size: 13px; }
      .compact .tmd-chores, .compact .tmd-quests { gap: 5px; }
      .compact .tmd-chore, .compact .tmd-quest { padding: 5px 9px; border-radius: 10px; gap: 8px; }
      .compact .tmd-check { padding: 5px 2px; gap: 8px; }
      .compact .tmd-chore .num-badge, .compact .tmd-check .c-num { width: 22px; height: 22px; border-radius: 7px; font-size: 11px; }
      .compact .tmd-chore .ch-emoji, .compact .tmd-quest .q-emoji, .compact .tmd-check .c-emoji { font-size: 15px; }
      .compact .tmd-chore .ch-emoji { inline-size: 22px; }
      .compact .tmd-chore .ch-name, .compact .tmd-check .c-name, .compact .tmd-quest .q-name { font-size: 14px; }
      .compact .ch-mid, .compact .q-mid, .compact .c-mid { display: flex; align-items: center; flex-wrap: wrap; gap: 2px 8px; }
      .compact .ch-mid .ch-name, .compact .q-mid .q-name, .compact .c-mid .c-name { flex: 0 1 auto; min-width: 0; }
      .compact .ch-mid .chip { margin-top: 0 !important; padding: 2px 7px; }
      .compact .tmd-meta { margin-top: 0; }
      .compact .tmd-desc { display: none; }
      .compact .tmd .btn, .compact .tmd-chore .btn, .compact .tmd-quest .btn, .compact .tmd-check .btn { padding: 5px 9px; font-size: 12px; }
      .compact .tmd-undochip { padding: 3px 8px; font-size: 12px; }
      .compact .tmd-chore.mandatory, .compact .tmd-quest.mandatory, .compact .tmd-check.mandatory { padding-inline-start: 12px; }
      /* Graphite restates its row sizes at a higher specificity. */
      :host([data-tm-design="graphite"]) .compact .tmd-check { min-height: 0; padding: 5px 10px; }
      :host([data-tm-design="graphite"]) .compact .tmd-check .c-name { font-size: 14px; }
      :host([data-tm-design="graphite"]) .compact .tmd-check + .tmd-check::before { inset-inline-start: 40px; }
      :host([data-tm-design="accessible"]) .compact .tmd-check .c-name { font-size: 15px; }
      /* Reduced motion: the card's only reduce block. It sits last so it beats
         every earlier animation and transition rule of equal specificity. */
      @media (prefers-reduced-motion: reduce) {
        .tm-boost-bolt, .tm-boost-take-bolt, .tm-boost-take, .tm-screen-live { animation: none; }
        .empty-state ha-icon, .celebration-stars, .chore-card.celebrating,
        .badge-mini.just-earned, .recording-dot { animation: none; }
        /* Busy spinners stop rotating; the loading icon and label stay. */
        .photo-spinner, .roulette-btn.is-spinning ha-icon,
        ha-icon[icon="mdi:loading"] { animation: none !important; }
        /* Sheets fade in without the scale-up. */
        .photo-sheet, .celebration-content { animation-name: fade-in; }
        /* Colour and shadow feedback stay; movement snaps instead of sliding. */
        .chore-card, .chore-number-badge, .pre-tile, .timed-chore-card, .timer-btn {
          transition-property: box-shadow, background, border-color;
        }
        .chore-checkbox, .chore-checkbox ha-icon { transition-property: background, border-color, color, box-shadow; }
        .level-xp-fill, .cap-fill, .next-badge-bar i, .tmd-next-badge .bar i, .tm-boost-bar { transition: none; }
        .tm-mood .face:active { transform: none; }
      }
    `;
    const tokens = window.__taskmate_design && window.__taskmate_design.styles
      ? window.__taskmate_design.styles() : null;
    return tokens ? [tokens, base] : base;
  }

  setConfig(config) {
    if (!config.entity) {
      throw new Error(this._t("child.error.entity_required"));
    }
    if (!config.child_id) {
      throw new Error(this._t("child.error.child_id_required"));
    }
    // An explicit header_color beats the child's own colour; the default
    // merged in below must not count as one.
    this._explicitHeader = typeof config.header_color === "string" && config.header_color !== "";
    // The YAML as written, so the child's stage (#1262) can fill only the
    // options it leaves unset.
    this._userConfig = config;
    this._stageApplied = null;
    this._configDefaults = {
      time_category: "anytime",
      include_anytime_chores: true,  // false hides the Anytime bucket from every filter
      debug: false,
      default_sound: "coin",
      undo_sound: "undo",
      due_days_mode: "hide",         // "hide" = hide chores not due today, "dim" = show greyed out
      elapsed_time_mode: "dim",      // "dim" | "hide" | "show" — chores whose time period has passed without completion
      sort_available_first: true,    // what can be done now first; later, missed, then finished chores below (#1231)
      show_countdown: true,          // Show midnight reset countdown below section title
      show_due_days_only: true,      // Whether to apply due_days filtering at all
      show_badges: true,             // Show badge strip between points and chores
      show_next_badge: true,         // Show progress toward the closest unearned badge
      show_badge_nudge: true,        // Encouraging line when one away from that badge
            header_color: '#9b59b6',
    };
    this.config = { ...this._configDefaults, ...config };
  }

  /** The card config with the child's stage defaults (#1262) under the YAML. */
  static stageConfig(defaults, userConfig, stage) {
    return { ...defaults, ...(STAGE_CARD_DEFAULTS[stage] || {}), ...userConfig };
  }

  // Runs before every render, so both render paths see it: re-merge the
  // config when the child's stage changes.
  willUpdate(changed) {
    if (super.willUpdate) super.willUpdate(changed);
    this._syncStageConfig();
  }

  _syncStageConfig() {
    if (!this.hass || !this._userConfig) return;
    const entity = this._userConfig.entity;
    const attrs = (window.__taskmate_attrs && window.__taskmate_attrs(this.hass, entity))
      || this.hass.states?.[entity]?.attributes || {};
    const child = (attrs.children || []).find(c => c.id === this._userConfig.child_id);
    const stage = (child && child.age_group) || "";
    if (stage === this._stageApplied) return;
    this._stageApplied = stage;
    this.config = TaskMateChildCard.stageConfig(this._configDefaults, this._userConfig, stage);
  }

  getCardSize() {
    return 4;
  }

  static async getConfigElement() {
    // The editor ships as its own module so dashboards never parse it.
    await Promise.all([
      import(`./editors/taskmate-child-card-editor.js${new URL(import.meta.url).search}`),
      window.__taskmate_loadTranslations?.(null, ["editor"]),
    ]);
    return document.createElement("taskmate-child-card-editor");
  }

  static getStubConfig() {
    return {
      entity: "sensor.taskmate_overview",
      child_id: "",
      time_category: "morning",
    };
  }

  render() {
    if (!this.hass || !this.config) {
      return html``;
    }
    this._syncStageConfig();
    // Set again by _renderCombo when this render shows a chain.
    this._combo = null;

    const design = window.__taskmate_design
      ? window.__taskmate_design.apply(this, this.hass, this.config, this.config.entity)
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

    // Get child info
    const attrs = (window.__taskmate_attrs && window.__taskmate_attrs(this.hass, this.config.entity)) || entity.attributes || {};
    const children = attrs.children || [];
    const child = children.find(c => c.id === this.config.child_id)
      || (!this.config.child_id && children[0]);

    if (!child) {
      return html`
        <ha-card>
          <div class="error-state">
            <ha-icon icon="mdi:account-alert"></ha-icon>
            <div>${this._t('child.child_not_found', { child_id: this.config.child_id })}<br>${this._t('child.child_not_found_hint')}</div>
          </div>
        </ha-card>
      `;
    }

    // Get chores for this child and time category
    const allChores = attrs.chores || [];

    // Log raw data for debugging assignment issues

    // DEBUG: Create debug info object for visible debugging
    const debugInfo = {
      configChildId: this.config.child_id,
      foundChildId: child.id,
      foundChildName: child.name,
      totalChores: allChores.length,
      sampleChores: allChores.slice(0, 3).map(c => ({
        name: c.name,
        assigned_to: c.assigned_to,
        assigned_to_type: typeof c.assigned_to,
        isArray: Array.isArray(c.assigned_to)
      }))
    };

    const childChores = this._withoutAdventDoor(this._filterAndSortChores(allChores, child), child, attrs);

    // Log the filtering result

    // Store debug info for rendering
    this._debugInfo = {
      ...debugInfo,
      filteredCount: childChores.length
    };

    const pointsIcon = attrs.points_icon || "mdi:star";
    const pointsName = attrs.points_name || this._t('common.stars');

    // Resolve badges sensor entity for this child
    const badgesEntity = this._resolveBadgesEntity(child);
    const earnedBadges = (badgesEntity?.attributes?.earned) || [];
    const showBadges = this.config.show_badges !== false && earnedBadges.length > 0;
    const nextBadge = this._nextBadge(badgesEntity);

    // Get pending points for this child
    const pendingPoints = child.pending_points || 0;

    // Get today's completions for this child (with timezone-aware filtering as fallback)
    // The backend provides todays_completions, but we also apply client-side filtering
    // to ensure timezone correctness matches the HA frontend timezone
    const allCompletions = attrs.todays_completions || attrs.completions || [];
    const todaysCompletions = this._filterCompletionsForToday(allCompletions);
    const look = this._look(child, attrs, "classic", "#9b59b6");
    this._headerInk(look, "classic");
    const allDone = this._allDoneView(childChores, child, todaysCompletions, allChores);
    const [classicPrac, classicRest] = this._splitPractising(allDone.list, child);
    const classicOrder = this._displayOrder(child, classicPrac, classicRest);
    const classicRow = (chore, index) => html`
                  ${chore.task_type === 'timed'
                    ? this._renderTimedChoreCard(chore, child, pointsIcon, todaysCompletions, index)
                    : html`
                      ${this._renderChoreCard(chore, child, pointsIcon, todaysCompletions, index)}
                      ${chore._setTime ? '' : this._renderBonusSubtasks(chore, child, pointsIcon, todaysCompletions)}
                    `}
                `;

    return html`
      <ha-card class="${this._compact() ? "compact" : ""}" style="${look.tint ? `--tm-child:${look.tint}` : ""}">
        <style>:host { --taskmate-header-bg: ${look.season ? look.season.grad : look.hd}; }</style>
        <div class="card-header">
          <div class="header-left">
            ${(() => {
              const opts = child.avatar_options || [];
              const unlocked = opts.filter(o => o.unlocked);
              const canChange = this.config.allow_avatar_change !== false && unlocked.length > 1;
              const face = html`
                  ${this._avatarGlyph(child)}
                  ${canChange ? html`<span class="avatar-edit-dot"><ha-icon icon="mdi:pencil"></ha-icon></span>` : ''}
                  ${look.season ? html`<span class="tm-season-badge" aria-hidden="true">${look.season.emoji}</span>` : ''}`;
              return html`
                ${canChange ? html`
                <div class="avatar-container avatar-clickable" role="button" tabindex="0"
                     aria-label="${this._t('child.avatar_change')}" aria-expanded="${this._avatarPickerOpen ? 'true' : 'false'}"
                     @click=${() => this._toggleAvatarPicker()}
                     @keydown=${(e) => this._avatarKeydown(e)}
                     title="${this._t('child.avatar_change')}">${face}
                </div>` : html`<div class="avatar-container">${face}</div>`}
                ${canChange && this._avatarPickerOpen ? this._renderAvatarPicker(child, opts) : ''}
              `;
            })()}
            <div class="child-name-container">
              <div class="child-name">${child.name}</div>
              ${this.config.pre_reader === true ? this._renderPreReaderDots(childChores, child, todaysCompletions) : ''}
              ${child.level ? html`
                <div class="child-level" title="${_ltrNums(`${__tmNum(this.hass, child.level_progress || 0)} / ${__tmNum(this.hass, child.level_target || 100)}`)} ${this._t("common.xp")}">
                  <span class="level-badge">${this._t('child.level_label', { level: child.level })}</span>
                  <div class="level-xp-track">
                    <div class="level-xp-fill" style="width: ${Math.max(0, Math.min(100, Math.round(((child.level_progress || 0) / (child.level_target || 100)) * 100)))}%"></div>
                  </div>
                  ${this._renderFreezeBadge(child, "level-badge freeze-badge")}
                </div>
              ` : child.streak_freezes > 0 ? html`
                <div class="child-level">${this._renderFreezeBadge(child, "level-badge freeze-badge")}</div>
              ` : ''}
            </div>
          </div>
          <div class="points-display">
            <div class="stars-row">
              <div class="stars-section">
                <div class="stars-value my-stars">
                  ${look.season ? html`<span aria-hidden="true">${look.season.emoji}</span>` : html`<ha-icon icon="${pointsIcon}"></ha-icon>`}
                  ${__tmNum(this.hass, child.points)}
                </div>
                <div class="stars-label my-stars">${pointsName}</div>
              </div>
              ${pendingPoints > 0 ? html`
                <div class="stars-divider"></div>
                <div class="stars-section">
                  <div class="stars-value waiting-stars">
                    <ha-icon icon="mdi:timer-sand"></ha-icon>
                    +${__tmNum(this.hass, pendingPoints)}
                  </div>
                  <div class="stars-label waiting-stars">${this._t('common.pending')}</div>
                </div>
              ` : ''}
            </div>
          </div>
        </div>

        ${this._renderBirthdayBanner(child, false)}
        ${this._renderInspectionBanners(child, false, pointsName)}

        ${attrs.vacation_active ? html`
          <div class="vacation-banner">
            <ha-icon icon="mdi:palm-tree"></ha-icon>
            <span>${this._t('child.on_vacation')}${attrs.vacation_name ? ` · ${attrs.vacation_name}` : ''}</span>
          </div>
        ` : ''}

        ${showBadges ? html`
          <div class="badge-strip${this.config.pre_reader === true ? ' pre' : ''}" role="button" tabindex="0" aria-label="${this._t('badges.label')}"
            @click=${() => this._openBadgesView()} @keydown=${(e) => this._badgeKeydown(e)} title="${this._t('badges.label')}">
            <span class="badge-strip-label">${this._t('badges.label')}</span>
            ${earnedBadges.slice(0, 5).map(b => html`
              <div class="badge-mini tier-${b.tier} ${this._justEarnedBadge === _badgeId(b) ? 'just-earned' : ''}"
                style="--t: ${this._tierColor(b.tier)}">
                <ha-icon icon="${b.icon || 'mdi:medal'}"></ha-icon>
              </div>
            `)}
            ${earnedBadges.length > 5 ? html`<span class="badge-strip-more">+${__tmNum(this.hass, earnedBadges.length - 5)} ${this.getAttribute?.("dir") === "rtl" ? "←" : "→"}</span>` : ''}
          </div>
        ` : ''}

        ${nextBadge ? html`
          <div class="next-badge${this.config.pre_reader === true ? ' pre' : ''}" role="button" tabindex="0"
            aria-label="${this._t('badges.next_up')} — ${nextBadge.name} ${nextBadge.label}"
            @click=${() => this._openBadgesView()}
            @keydown=${(e) => this._badgeKeydown(e)}>
            <div class="next-badge-icon" style="--t: ${this._tierColor(nextBadge.badge.tier)}">
              <ha-icon icon="${nextBadge.badge.icon || 'mdi:trophy-outline'}"></ha-icon>
            </div>
            <div class="next-badge-body">
              <div class="next-badge-top">
                <span class="next-badge-label">${this._t('badges.next_up')}</span>
                <span class="next-badge-name">${nextBadge.name}</span>
                <span class="next-badge-count">${nextBadge.label}</span>
              </div>
              <div class="next-badge-bar" role="progressbar"
                aria-valuenow="${nextBadge.pct}" aria-valuemin="0" aria-valuemax="100">
                <i style="width: ${nextBadge.pct}%; background: ${this._tierColor(nextBadge.badge.tier)}"></i>
              </div>
              ${this._badgeNudgeText(nextBadge)
                ? html`<div class="next-badge-nudge">${this._badgeNudgeText(nextBadge)}</div>`
                : ''}
            </div>
          </div>
        ` : ''}

        ${this._renderCareBlocks(child, "classic")}
        ${this._renderAdvent(child, attrs, allChores, "classic")}
        ${this._renderQuests(child, allChores, childChores, todaysCompletions, "classic")}
        ${this._renderCombo(child, "classic")}
        <div class="chores-container">
          ${this._renderDayTabs(child, allChores, "classic")}
          ${this._showingTomorrow(child, allChores)
            ? this._renderTomorrow(child, allChores, "classic")
            : childChores.length === 0
            ? this._renderEmptyState(this._emptyIsAllDone(child, todaysCompletions, allChores))
            : html`
                ${allDone.banner ? this._renderAllDone(child, childChores, todaysCompletions, "classic") : ""}
                ${classicPrac.length ? html`${this._renderPractisingHead("classic")}${classicPrac.map((chore, i) => classicRow(chore, i))}` : ""}
                ${allDone.collapsed ? "" : html`<div class="section-title ${this.config.pre_reader === true && this._getTimeCategoryIcon(this._effectiveTimeCategory()) === 'mdi:clock-outline' ? 'pre-hidden' : ''}">
                  <ha-icon icon="${this._getTimeCategoryIcon(this._effectiveTimeCategory())}"></ha-icon>
                  ${this.config.pre_reader === true ? '' : html`
                  <span class="section-title-text">${this._getDynamicTitle()}</span>
                  ${this._renderMinutesLeft(childChores, child, todaysCompletions, 'reset-countdown tm-minutes-left')}`}
                  ${this.config.show_countdown !== false && this.config.pre_reader !== true ? (() => {
                    const countdown = this._getMidnightCountdown();
                    return countdown ? html`
                      <div class="reset-countdown ${countdown.soon ? 'soon' : ''}">
                        <ha-icon icon="mdi:clock-outline"></ha-icon>
                        <span>${countdown.label}</span>
                      </div>
                    ` : '';
                  })() : ''}
                </div>
                ${this._renderRoulette(child, childChores, pointsIcon)}`}
                ${this.config.pre_reader === true ? this._renderChoiceSetGroups(child, childChores, (list) => html`
                  <div class="pre-reader-grid">
                    ${list.map((chore) =>
                      this._renderPreReaderTile(chore, child, pointsIcon, todaysCompletions))}
                  </div>${this._renderPreReaderHandover(list, child, todaysCompletions)}
                `) : this._renderChoiceSetGroups(child, classicRest, (list) => list.map((chore) => classicRow(chore, classicOrder.indexOf(chore))))}
              `}
        </div>

        ${allDone.banner ? "" : this._renderMoodStrip(child, ...this._moodCounts(childChores, child, todaysCompletions), "classic")}
        ${this._renderSwappable(allChores, child, pointsIcon)}
        ${this._renderChildUndo(child, todaysCompletions)}

        ${this._celebrating ? this._renderCelebration() : ""}
        <div class="tm-sr-only tm-live" role="status" aria-live="polite" aria-atomic="true"></div>
        ${this._renderInspectionCelebration(pointsIcon)}${this._renderBoostTakeover()}
        ${this._confetti.length > 0 ? this._renderConfetti() : ""}
        ${this._renderPhotoCapture()}
        ${this._renderExtraCapture()}
        ${this._renderHandoverCapture()}
        ${this._renderQuantityCapture()}
        ${this._renderStepsSheet()}
        <input type="file" id="tm-photo-input" accept="image/*" capture="environment"
               style="display:none" @change="${this._onPhotoSelected}">
        ${this._renderTour(child, attrs, "classic")}

        ${this.config.debug === true ? html`
          <!-- DEBUG PANEL -->
          <div style="margin-top: 20px; padding: 10px; background: #333; color: #0f0; font-family: monospace; font-size: 11px; border-radius: 8px;">
            <div><strong>DEBUG INFO:</strong></div>
            <div>Config child_id: "${this.config.child_id}"</div>
            <div>Found child.id: "${this._debugInfo?.foundChildId}"</div>
            <div>Found child.name: "${this._debugInfo?.foundChildName}"</div>
            <div>Total chores: ${this._debugInfo?.totalChores}</div>
            <div>Filtered chores: ${this._debugInfo?.filteredCount}</div>
            <div style="margin-top: 5px;"><strong>Sample chores assigned_to:</strong></div>
            ${(this._debugInfo?.sampleChores || []).map(c => html`
              <div>- ${c.name}: ${JSON.stringify(c.assigned_to)} (isArray: ${c.isArray})</div>
            `)}
          </div>
        ` : ""}
      </ha-card>
    `;
  }

  /* ══════════════════════════════════════════════════════════════════════
     DESIGNED STYLES (playroom / console / cleanpro) — see taskmate-design.js
     Ported from docs/design/redesigns/frag/03-child.html.
     Reuses the real chore data + the existing complete/undo handlers, and the
     classic sub-renderers for timed chores, bonus subtasks, celebration,
     confetti and photo capture — so sounds/timers/photo/swap/badges all run in
     designed mode too. Honours every setConfig + editor option.
  ══════════════════════════════════════════════════════════════════════ */

  // The per-child badges sensor is entity-id'd from the child NAME
  // ("TaskMate <Name> Badges" → sensor.taskmate_<name>_badges), NOT the
  // child_id — so resolve it robustly or the badge strip never finds it.
  _resolveBadgesEntity(child) {
    if (!this.hass || !child) return null;
    // The real id from the overview's entity map (#1018) — the guesses below
    // miss an area-prefixed or renamed sensor.
    const mapped = window.__taskmate_badges_state && window.__taskmate_badges_state(this.hass, child.id);
    if (mapped) return mapped;
    const slug = (s) => String(s || "").toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "");
    const nameSlug = slug(child.name);
    const candidates = [
      `sensor.taskmate_${nameSlug}_badges`,
      `sensor.taskmate_badges_${slug(this.config.child_id)}`,
    ];
    for (const id of candidates) if (this.hass.states[id]) return this.hass.states[id];
    if (nameSlug) {
      for (const eid in this.hass.states) {
        if (/^sensor\.taskmate_.*_badges$/.test(eid) && eid.includes(nameSlug)) return this.hass.states[eid];
      }
    }
    return null;
  }

  /* The single closest unearned badge (#780) — the kid-facing "next up" line.
     `available[]` is already sorted by nothing in particular, so pick the
     highest progress_pct. Badges nobody has started (0%) are skipped: a bar
     stuck at zero is noise, not motivation. Returns null when there is
     nothing worth showing. */
  _nextBadge(badgesEntity) {
    if (this.config.show_next_badge === false) return null;
    const available = badgesEntity?.attributes?.available || [];
    let best = null;
    for (const b of available) {
      const pct = Math.max(0, Math.min(100, Number(b.progress_pct) || 0));
      if (pct <= 0) continue;
      if (!best || pct > best.pct) best = { badge: b, pct };
    }
    if (!best) return null;
    const c = best.badge.closest_criterion;
    // Older backends (and criteria-free, manual-award badges) have no
    // closest_criterion — fall back to the percentage.
    best.label = c && c.target ? _ltrNums(`${__tmNum(this.hass, c.current)} / ${__tmNum(this.hass, c.target)}`) : __tmPct(this.hass, best.pct);
    best.name = _ltrNums(this._badgeName(best.badge));
    return best;
  }

  /* "Nearly there" (#890) — the line of encouragement under the next-badge bar.

     It fires on the last remaining unit and nothing else, measured in the
     criterion's own units rather than percent: 90% of a ten-week badge is one
     week away, 90% of a hundred-point badge is ten points away. Rare on
     purpose — a line that shows for half the climb has stopped meaning
     anything by the time it matters. Manual-award badges carry no criterion
     and so never nudge. */
  _badgeNudgeText(nextBadge) {
    if (this.config.show_badge_nudge === false) return "";
    const c = nextBadge?.badge?.closest_criterion;
    if (!c) return "";
    return Number(c.target) - Number(c.current) === 1 ? this._t("badges.one_more") : "";
  }

  // Built-in badge names arrive from the sensor in English; the shared helper
  // (taskmate-localize.js) reads their translation from badge.name_<suffix>.
  _badgeName(b) {
    return window.__taskmate_badge_name ? window.__taskmate_badge_name(this.hass, b) : (b && b.name) || "";
  }

  _designTone(i) { return `var(--tmd-c${(i % 6) + 1})`; }

  _av(child, tone, size) {
    const face = window.__taskmate_child_visual(child);
    const inner = face.kind === "icon"
      ? html`<ha-icon icon="${face.icon}"></ha-icon>`
      : face.kind === "image"
        ? html`<img src="${face.url}" alt="${child.name}">`
        : window.__taskmate_initials(child.name, 2);
    return html`<div class="av" style="--av:${size}px;--ac:${tone}">${inner}</div>`;
  }

  // Teamwork chores (#928). The backend emits `team` only on a teamwork chore:
  // {size, joined?: [child ids who have joined today], split?}. Null for every
  // other chore, so callers can gate on it.
  _teamState(chore, child) {
    const team = chore && chore.team;
    const size = team ? Number(team.size) || 0 : 0;
    if (size < 2) return null;
    const joined = Array.isArray(team.joined) ? team.joined.map(String) : [];
    return { size, joined, mine: joined.includes(String(child?.id || "")) };
  }

  /** "2 / 3 joined" with the joiners' avatars. Shared by every render path —
   *  the classic row, the designed rows (via _designChoreMeta) and the
   *  pre-reader tile — so the progress can't go missing on one of them. */
  _renderTeamProgress(team, cls = "") {
    const attrs = (window.__taskmate_attrs && window.__taskmate_attrs(this.hass, this.config.entity))
      || this.hass?.states?.[this.config.entity]?.attributes || {};
    const kids = attrs.children || [];
    const fallback = ["#ff7043", "#42a5f5", "#66bb6a", "#ab47bc", "#ffa726", "#26c6da"];
    const label = _ltrNums(this._t("child.team_progress", { joined: team.joined.length, size: team.size }));
    return html`<span class="tm-team ${cls} ${team.mine ? "mine" : ""}" aria-label="${label}">
      <span class="tm-team-avs">${team.joined.map((id) => {
        const i = kids.findIndex((k) => String(k.id) === id);
        const kid = kids[i] || { name: "?" };
        // The shared face helper: the child's photo, else their MDI avatar.
        const face = window.__taskmate_child_visual ? window.__taskmate_child_visual(kid) : { kind: "none" };
        const tone = `var(--tmd-c${((i < 0 ? 0 : i) % 6) + 1}, ${fallback[(i < 0 ? 0 : i) % 6]})`;
        return html`<span class="tm-team-av" style="--ac:${tone}" title="${kid.name || ""}">${face.kind === "icon"
          ? html`<ha-icon icon="${face.icon}"></ha-icon>`
          : face.kind === "image" ? html`<img src="${face.url}" alt="">` : (window.__taskmate_initials ? window.__taskmate_initials(kid.name) : Array.from(String(kid.name || "?"))[0].toUpperCase())}</span>`;
      })}</span>
      <span class="tm-team-txt">👥 ${label}${team.mine ? html` · ${this._t("child.team_you_joined")}` : ""}</span>
    </span>`;
  }

  /** A teamwork Done tap: join (no completion yet) or, if already in, leave. */
  async _handleTeamTap(chore, child, team, photoUrl = null) {
    if (this._loading[chore.id]) return;
    this._loading = { ...this._loading, [chore.id]: true };
    this.requestUpdate();
    try {
      if (team.mine) {
        await this.hass.callService("taskmate", "leave_team_chore", { chore_id: chore.id, child_id: child.id });
      } else {
        await this.hass.callService("taskmate", "complete_chore", {
          chore_id: chore.id,
          child_id: child.id,
          ...(photoUrl ? { photo_url: photoUrl } : {}),
        });
      }
    } catch (error) {
      console.error("Failed to update teamwork chore:", error);
    } finally {
      this._loading = { ...this._loading, [chore.id]: false };
      this.requestUpdate();
    }
  }

  _choreEmoji(chore) {
    return this._choreEmojiGuess(chore) || CHORE_EMOJI_FALLBACK;
  }

  /** The keyword guess alone (null when nothing matches), so the pre-reader
   *  tile can fall back to its time-of-day picture instead of a star. */
  _choreEmojiGuess(chore) {
    return __tmGuessChoreEmoji(`${chore.name || ""} ${chore.icon || ""}`);
  }

  /** What a designed chore row shows in its glyph slot.
   *
   * An explicit picture wins over the keyword guess (#745) — otherwise
   * choosing mdi:watering-can changed nothing, because _choreEmoji only ever
   * matched on words. The guess stays as the fallback so chores with no
   * picture, which is all of them until someone sets one, look as they did.
   * The icon inherits the row's accent so it reads as part of the style.
   */
  _choreGlyph(chore) {
    const v = window.__taskmate_chore_visual(chore);
    if (v.kind === "image") {
      return html`<img class="tmd-glyph-img" src="${v.url}" alt="" loading="lazy">`;
    }
    if (v.kind === "icon") {
      return html`<ha-icon icon="${v.icon}" class="tmd-glyph-icon"></ha-icon>`;
    }
    return this._choreEmoji(chore);
  }

  /** Mirror of _renderChoreCard's "completed today" detection, designed branch only. */
  // How many times this chore can still be ticked TODAY.
  //
  // Normally the chore's own daily_limit (first_come included: the pool
  // shares it, see _firstComeSharedCount).
  // A weekly target (#883) clamps it again: once the week's quota is full there
  // is no allowance left, so a chore with daily_limit 5 and 2/2 done reads as
  // finished rather than staying tappable — the tap would only be one
  // complete_chore refuses (#805). Only applied once the child has ticked it
  // today; a quota filled on earlier days leaves the row locked instead, so a
  // green "done" row never appears with no completion behind it to undo.
  _effectiveDailyLimit(chore, child, countToday) {
    const limit = chore.daily_limit || 1;
    const target = Number(chore.weekly_target) || 0;
    if (target <= 0 || countToday <= 0) return limit;
    const doneThisWeek = Number((child?.weekly_chore_progress || {})[chore.id] || 0);
    return Math.min(limit, countToday + Math.max(0, target - doneThisWeek));
  }

  // first_come shares its daily_limit across the pool (#1159): every completion
  // today counts, whoever made it, as does a pool-wide "Parent did it" (one for
  // a single child, #1096, never fills the race). This child's own optimistic
  // ticks are added so the shared count moves the moment they tap.
  _firstComeSharedCount(chore, child, todaysCompletions) {
    const comps = (todaysCompletions || []).filter(
      (c) => c.chore_id === chore.id && !c.bonus_subtask_id
        && (c.child_id !== "__parent__" || !c.for_child_id)
    );
    let count = comps.length;
    const opt = this._optimisticCompletions && this._optimisticCompletions[`${chore.id}_${child.id}`];
    if (opt) {
      const ownTs = comps.filter(c => c.child_id === child.id)
        .map(c => c.completed_at ? new Date(c.completed_at).getTime() : 0);
      for (const t of (opt.timestamps || [opt.timestamp || Date.now()])) {
        if (!ownTs.some(a => Math.abs(a - t) < 2000)) count += 1;
      }
    }
    return count;
  }

  // first_come done state (#1159): finished once the shared count fills the
  // limit (or this child's weekly quota is full) — but only for a child who
  // took part. A sibling who didn't falls through to the locked row instead
  // (chore._isFirstComeLocked), so a pool-wide parent dismissal never paints
  // a green row with a live undo chip for a chore nobody here did.
  _firstComeDone(chore, child, ownCount, shared) {
    if (ownCount <= 0) return false;
    return shared >= (chore.daily_limit || 1) || ownCount >= this._effectiveDailyLimit(chore, child, ownCount);
  }

  // A "Parent did it" completion covers this child: either the whole pool,
  // or this child alone when for_child_id is set (#1096).
  _parentDidItFor(comp, childId) {
    return comp.child_id === "__parent__"
      && (!comp.for_child_id || String(comp.for_child_id) === String(childId));
  }

  _isChoreDone(chore, child, todaysCompletions) {
    // async_parent_complete_chore writes child_id="__parent__" to dismiss a
    // chore for the WHOLE pool with zero points — it never credits a specific
    // child. Every other assignment mode treats that as "done for whoever is
    // looking", which is the intended behavior. first_come is exclusive: a
    // pool-wide dismissal means nobody actually completed it, so it must not
    // read as this child's own done state (green row + live undo chip) for
    // anyone — it should fall through to the locked/dimmed row instead
    // (chore._isFirstComeLocked, set in _filterAndSortChores).
    const isFirstCome = chore.assignment_mode === "first_come";
    const childCompletionsToday = (todaysCompletions || []).filter(
      (comp) => comp.chore_id === chore.id
        && (comp.child_id === child.id || (!isFirstCome && this._parentDidItFor(comp, child.id)))
        && !comp.bonus_subtask_id
    );
    let count = childCompletionsToday.length;
    const optimisticKey = `${chore.id}_${child.id}`;
    const opt = this._optimisticCompletions && this._optimisticCompletions[optimisticKey];
    if (opt) {
      const actualTs = childCompletionsToday.map(c => c.completed_at ? new Date(c.completed_at).getTime() : 0);
      const optTs = opt.timestamps || [opt.timestamp || Date.now()];
      for (const t of optTs) {
        if (!actualTs.some(a => Math.abs(a - t) < 2000)) count += 1;
      }
    }
    if (isFirstCome) {
      const shared = this._firstComeSharedCount(chore, child, todaysCompletions);
      return { done: this._firstComeDone(chore, child, count, shared), completions: childCompletionsToday, shared };
    }
    const done = count >= this._effectiveDailyLimit(chore, child, count);
    return { done, completions: childCompletionsToday };
  }

  // Whether a completion of this chore by this child goes to a parent rather
  // than paying at once. Mirrors the backend's auto_approve rule: a grown-up's
  // own tick, or a chore that skips approval with no photo, no open-ended
  // description and no uncapped quantity, pays straight away.
  _needsApproval(chore, child) {
    if (!chore || child?.is_adult) return false;
    const uncappedQuantity = !!chore.quantity_unit && !(Number(chore.quantity_max) > 0);
    return chore.requires_approval !== false || !!chore.require_photo || !!chore.open_ended || uncappedQuantity;
  }

  // A done row whose completion still waits for a parent. Today's completions
  // carry `approved`; a tap still in flight has no completion yet, so it is
  // judged by the chore's own approval rule until the sensor catches up.
  _isAwaitingApproval(chore, child, completions) {
    const mine = completions || [];
    if (mine.some((c) => c.approved === false)) return true;
    const opt = this._optimisticCompletions?.[`${chore.id}_${child.id}`];
    if (!opt) return false;
    const actual = mine.map((c) => (c.completed_at ? new Date(c.completed_at).getTime() : 0));
    const inFlight = (opt.timestamps || [opt.timestamp || Date.now()])
      .some((t) => !actual.some((a) => Math.abs(a - t) < 2000));
    return inFlight && this._needsApproval(chore, child);
  }

  /** The card's `rooms` option: true when it is unset or lists this chore's room. */
  _inRooms(chore) {
    return window.__taskmate_chore_in_rooms ? window.__taskmate_chore_in_rooms(chore, this.config) : true;
  }

  // An empty chore list is "All done" only when the child ticked something
  // today; with nothing ticked there was simply nothing to do. On a card for
  // chosen rooms, only something ticked in those rooms counts.
  _emptyIsAllDone(child, todaysCompletions, allChores) {
    const byId = new Map((allChores || []).map((c) => [c.id, c]));
    return (todaysCompletions || []).some((c) => !c.bonus_subtask_id
      && this._inRooms(byId.get(c.base_chore_id || c.chore_id))
      && (c.child_id === child.id || this._parentDidItFor(c, child.id)));
  }

  _designEmpty(child) {
    const attrs = (window.__taskmate_attrs && window.__taskmate_attrs(this.hass, this.config.entity))
      || this.hass?.states?.[this.config.entity]?.attributes || {};
    const todays = this._filterCompletionsForToday(attrs.todays_completions || attrs.completions || []);
    return this._emptyIsAllDone(child, todays, attrs.chores)
      ? html`<div class="tmd-empty">${this._t("child.all_done")}</div>`
      : html`<div class="tmd-empty tmd-empty-none">${this._t("child.nothing_to_do")}</div>`;
  }

  _renderDesigned(design) {
    const entity = this.hass.states[this.config.entity];
    const hd = _safeColor(this.config.header_color, "#ff7043");

    const header = (title, sub, pill) => html`
      <div class="tmd-hd">
        ${pill || ""}
        <span class="ic">🧒</span>
        <span class="tt">${title}${sub ? html`<small>${sub}</small>` : ""}</span>
      </div>`;

    if (!entity) {
      return html`<ha-card class="tmd" style="--hd:${hd}">
        ${header(this._t("common.entity_not_found", { entity: this.config.entity }))}
        <div class="tmd-bd"><div class="tmd-empty">${this._t("common.entity_not_found", { entity: this.config.entity })}</div></div>
      </ha-card>`;
    }

    const attrs = (window.__taskmate_attrs && window.__taskmate_attrs(this.hass, this.config.entity)) || entity.attributes || {};
    const children = attrs.children || [];
    const child = children.find(c => c.id === this.config.child_id) || (!this.config.child_id && children[0]);

    if (!child) {
      return html`<ha-card class="tmd" style="--hd:${hd}">
        ${header(this._t("child.todays_chores"))}
        <div class="tmd-bd"><div class="tmd-empty">${this._t("child.child_not_found", { child_id: this.config.child_id })}<br>${this._t("child.child_not_found_hint")}</div></div>
      </ha-card>`;
    }

    const allChores = attrs.chores || [];
    const childChores = this._withoutAdventDoor(this._filterAndSortChores(allChores, child), child, attrs);
    const allCompletions = attrs.todays_completions || attrs.completions || [];
    const todaysCompletions = this._filterCompletionsForToday(allCompletions);
    const pointsIcon = attrs.points_icon || "mdi:star";
    const look = this._look(child, attrs, this.getAttribute?.("data-tm-design") || design, hd);
    this._headerInk(look, design);

    const dueDaysMode = this.config.due_days_mode || "hide";
    const elapsedTimeMode = this.config.elapsed_time_mode || "dim";
    const dependencyMode = this.config.dependency_mode || "hide";
    const recurrenceDoneMode = this.config.recurrence_done_mode || "dim";
    const firstComeClaimedMode = this.config.first_come_claimed_mode || "hide";

    // Annotate each chore with done-state + handlers, preserving the classic path's logic.
    const rows = childChores.map((chore, i) => {
      const { done, completions, shared } = this._isChoreDone(chore, child, todaysCompletions);
      const loading = !!this._loading[chore.id];
      // Blocked chores only reach here under dim/show — hide is filtered
      // upstream. Either way the tap must be refused (#793).
      const blocked = !!chore._isDependencyBlocked && !done;
      // Recurring chore still inside its cooldown. Excluded when done so the
      // undo chip stays live, exactly as on the classic row.
      const recLocked = !!chore._isRecurrenceLocked && !done;
      // First-come chore claimed by a different pool member (first_come_claimed_mode
      // dim/show only — hide is filtered upstream same as recurrence). Never true
      // for the winner's own row: _isFirstComeLocked is only set on siblings.
      const firstComeLocked = !!chore._isFirstComeLocked && !done;
      // Weekly quota filled — nothing owed until Monday, so the tap is refused
      // the same way a recurrence window refuses one.
      const weeklyDone = !!chore._weeklyTargetMet && !done;
      // Set times: not open yet, or closed undone — the tap is refused.
      const stLocked = !!chore._setTimeLocked && !done;
      // Every reason the classic row refuses a tap — including a chore before
      // its period, past its window or not due today, which used to be only
      // greyed out here while Done still completed it (#771). A done row
      // keeps its undo chip live, as it always has on the designed styles.
      const { locked } = this._choreLocks(chore, done);
      const onAct = () => {
        if (loading || (locked && !done)) return;
        if (done) this._handleUndo(chore, child, completions);
        else this._handleComplete(chore, child);
      };
      // Mirror the classic chore card's dim states (due-days "dim" / elapsed "dim" /
      // locked preview). "hide" modes are already filtered out upstream.
      const notDueToday = chore._hasDueDays && !chore._isDueToday;
      const dimmed = !done && (
        (notDueToday && dueDaysMode === "dim") ||
        (chore._isTimeElapsed && elapsedTimeMode === "dim") ||
        (blocked && dependencyMode === "dim") ||
        (chore._isRecurrenceLocked && recurrenceDoneMode === "dim") ||
        (chore._isFirstComeLocked && firstComeClaimedMode === "dim") ||
        weeklyDone ||
        chore._isLockedPreview === true ||
        stLocked
      );
      return {
        chore, child, done, loading, onAct, index: i, dimmed, blocked, recLocked, firstComeLocked, weeklyDone, stLocked, locked, shared,
        awaiting: done && this._isAwaitingApproval(chore, child, completions),
        tone: this._designTone(i),
        glyph: this._choreGlyph(chore),
        // A picture the chore really has: its own image or icon, or an emoji
        // the name matched. The generic ⭐ fallback does not count.
        // A real picture, not the fallback. _choreEmojiGuess (fix/child-card-pre-reader-tiles)
        // returns null when nothing matched; without it, the fallback is ⭐.
        hasPicture: window.__taskmate_chore_visual(chore).kind !== "none"
          || (typeof this._choreEmojiGuess === "function" ? !!this._choreEmojiGuess(chore) : this._choreEmoji(chore) !== "⭐"),
        completions,
        points: this._boostPoints(chore, child),
        boost: this._boostMult(chore, child),
        timed: chore.task_type === "timed",
        mandatory: chore.mandatory === true,
        photo: chore.require_photo === true,
        openEnded: chore.open_ended === true,
        auction: !!(chore.auction && chore.auction.child_id),
        team: this._teamState(chore, child),
        pointsIcon,
        todaysCompletions,
      };
    });

    const remaining = rows.filter(r => !r.done).length;
    const tone = this._designTone(children.indexOf(child));
    const allDone = this._allDoneView(childChores, child, todaysCompletions, allChores);

    // Long lists: a slim done/total bar under the section title, and past
    // eight rows the finished ones fold into a "Show N finished" disclosure
    // at the end. A row still waiting for a grown-up is not finished, so it
    // never folds away. _isAwaitingApproval lives on
    // feat/child-card-awaiting-approval; without it, read the completion's
    // own approved flag.
    const isWaiting = (r) => r.done && (typeof this._isAwaitingApproval === "function"
      ? this._isAwaitingApproval(r.chore, r.child, r.completions)
      : (r.completions || []).some(c => c.approved === false));
    const waitingCount = rows.filter(isWaiting).length;
    const finishedRows = rows.filter(r => r.done && !isWaiting(r));
    // The all-done banner (feat/child-card-all-done) already folds every
    // finished row behind its own disclosure, so the long-list fold stays off.
    const foldFinished = !allDone.collapsed && this.config.pre_reader !== true && rows.length > 8 && finishedRows.length > 0;
    const listRows = allDone.collapsed ? rows.filter(r => r.openEnded)
      : foldFinished ? rows.filter(r => !finishedRows.includes(r)) : rows;
    const progressLabel = waitingCount > 0
      ? this._t("child.list_progress_waiting", { done: __tmNum(this.hass, finishedRows.length), total: __tmNum(this.hass, rows.length), waiting: __tmNum(this.hass, waitingCount) })
      : this._t("child.list_progress", { done: __tmNum(this.hass, finishedRows.length), total: __tmNum(this.hass, rows.length) });
    const pct = (n) => (rows.length ? Math.round((n / rows.length) * 1000) / 10 : 0);

    // Badge strip (show_badges) — resolve the per-child badges sensor like classic.
    const badgesEntity = this._resolveBadgesEntity(child);
    const earnedBadges = (badgesEntity?.attributes?.earned) || [];
    const showBadges = this.config.show_badges !== false && earnedBadges.length > 0;
    const nextBadge = this._nextBadge(badgesEntity);
    // Accessible draws every hue from Okabe-Ito; the tier colours (platinum is
    // cyan) aren't in that set, so its ring and bar take the style's accent.
    const nextTier = nextBadge
      ? (design === "accessible" ? "var(--tmd-accent)" : this._tierColor(nextBadge.badge.tier)) : "";
    const pendingPoints = child.pending_points || 0;
    const preReader = this.config.pre_reader === true;
    const countdown = this.config.show_countdown !== false && !preReader ? this._getMidnightCountdown() : null;

    // Chores first: on the designed styles today's list leads the body. The
    // section line is one slim row (title + quiet countdown), and the badge
    // strip and next-badge goal sit in .tmd-goals under the list.
    // Pre-reader: no words around the tiles. The section line keeps only a
    // real time-of-day picture (a sun, a moon); the generic clock says
    // nothing to a child, so then the line is left out altogether.
    const preIcon = preReader ? this._getTimeCategoryIcon(this._effectiveTimeCategory()) : "";
    const sectionLine = rows.length === 0 || allDone.collapsed ? "" : preReader
      ? (preIcon && preIcon !== "mdi:clock-outline" ? html`
      <div class="tmd-section pre" role="img" aria-label="${this._getDynamicTitle()}">
        <ha-icon icon="${preIcon}"></ha-icon>
      </div>` : "")
      : html`
      <div class="tmd-section">
        <span>${this._getDynamicTitle()}</span>
        ${this._renderMinutesLeft(childChores, child, todaysCompletions, "tmd-countdown tm-minutes-left")}
        ${countdown ? html`<span class="tmd-countdown ${countdown.soon ? "soon" : ""}">
          <ha-icon icon="mdi:clock-outline"></ha-icon>${countdown.label}</span>` : ""}
        <div class="tmd-progress" role="progressbar" aria-label="${progressLabel}"
          aria-valuemin="0" aria-valuemax="${rows.length}" aria-valuenow="${finishedRows.length}">
          <i class="fin" style="inline-size:${pct(finishedRows.length)}%"></i><i class="wait" style="inline-size:${pct(waitingCount)}%"></i>
        </div>
      </div>`;

    // Pre-reader mode replaces the chore list with picture tiles. It has to be
    // handled here as well as in the classic path, or `pre_reader: true` is
    // silently ignored under every designed style — including accessible,
    // which is the one a child who needs picture tiles is most likely on.
    // The tiles keep the designed shell (header, tokens) around them.
    const [pracRaw, restRaw] = this._splitPractising(listRows, child, r => r.chore);
    const shown = new Map(this._displayOrder(child, pracRaw, restRaw, r => r.chore).map((r, i) => [r, { ...r, index: i }]));
    const pracRows = pracRaw.map(r => shown.get(r));
    const restRows = restRaw.map(r => shown.get(r));
    const renderList = (list) =>
      design === "playroom" ? this._designPlayroom(child, list, remaining, tone) :
      design === "console"  ? this._designConsole(child, list, remaining, tone) :
                              this._designCleanpro(child, list, remaining, tone);
    const body = this.config.pre_reader === true && childChores.length === 0
      ? this._designEmpty(child)
      : this.config.pre_reader === true
      ? this._renderChoiceSetGroups(child, childChores, (list) => html`
        <div class="pre-reader-grid">
          ${list.map((chore) =>
            this._renderPreReaderTile(chore, child, pointsIcon, todaysCompletions))}
        </div>${this._renderPreReaderHandover(list, child, todaysCompletions)}`)
      : allDone.collapsed && listRows.length === 0 ? ""
      : html`${pracRows.length ? html`${this._renderPractisingHead("tmd")}${renderList(pracRows)}` : ""}${restRows.length || !pracRows.length ? this._renderChoiceSetGroups(child, restRows, renderList, (r) => r.chore) : ""}${foldFinished ? html`
        <button type="button" class="tmd-finished-toggle" aria-expanded="${this._showFinished ? "true" : "false"}"
          @click=${() => { this._showFinished = !this._showFinished; }}>
          <ha-icon icon="${this._showFinished ? "mdi:chevron-up" : "mdi:chevron-down"}"></ha-icon>
          <span>${this._showFinished
            ? this._t("child.hide_finished")
            : this._t("child.show_finished", { count: __tmNum(this.hass, finishedRows.length) })}</span>
        </button>
        ${this._showFinished ? html`<div class="tmd-finished">${renderList(finishedRows)}</div>` : ""}` : ""}`;

    return html`<ha-card class="tmd ${this._compact() ? "compact" : ""}" style="--hd:${look.hd}${look.tint ? `;--tm-child:${look.tint}` : ""}">
      ${this._designHeaderFull(child, design, remaining, rows.length, tone, pendingPoints, look.season,
        preReader ? this._renderPreReaderDots(childChores, child, todaysCompletions) : null)}
      <div class="tmd-bd">
        ${this._renderBirthdayBanner(child, true)}
        ${this._renderInspectionBanners(child, true, attrs.points_name || this._t("common.stars"))}
        ${attrs.vacation_active ? html`
          <div class="tmd-vacation">
            <ha-icon icon="mdi:palm-tree"></ha-icon>
            <span>${this._t("child.on_vacation")}${attrs.vacation_name ? ` · ${attrs.vacation_name}` : ""}</span>
          </div>` : ""}
        ${this._renderCareBlocks(child, "tmd")}
        ${this._renderAdvent(child, attrs, allChores, "tmd")}
        ${this._renderQuests(child, allChores, childChores, todaysCompletions, "tmd")}
        ${this._renderCombo(child, "tmd")}
        ${this._renderDayTabs(child, allChores, "tmd")}
        ${this._showingTomorrow(child, allChores)
          ? this._renderTomorrow(child, allChores, "tmd")
          : html`${allDone.banner ? this._renderAllDone(child, childChores, todaysCompletions, "tmd") : ""}
        ${sectionLine}
        ${allDone.collapsed ? "" : this._renderRoulette(child, childChores, pointsIcon)}
        ${body}`}
        ${allDone.banner ? "" : this._renderMoodStrip(child, ...this._moodCounts(childChores, child, todaysCompletions), "tmd")}
        ${this._renderSwappable(allChores, child, pointsIcon)}
        <div class="tmd-goals">
        ${showBadges ? html`
          <div class="tmd-badges${preReader ? " pre" : ""}" role="button" tabindex="0" aria-label="${this._t("badges.label")}"
            @click=${() => this._openBadgesView()} @keydown=${(e) => this._badgeKeydown(e)} title="${this._t("badges.label")}">
            <span class="lbl">${this._t("badges.label")}</span>
            ${earnedBadges.slice(0, 5).map(b => html`
              <div class="tmd-badge-mini ${this._justEarnedBadge === _badgeId(b) ? "just-earned" : ""}"
                style="--t:${this._designTierColor(b.tier, design)}">
                <ha-icon icon="${b.icon || "mdi:medal"}"></ha-icon>
              </div>`)}
            ${earnedBadges.length > 5 ? html`<span class="more">+${__tmNum(this.hass, earnedBadges.length - 5)} ${this.getAttribute?.("dir") === "rtl" ? "←" : "→"}</span>` : ""}
          </div>` : ""}
        ${nextBadge ? html`
          <div class="tmd-next-badge${preReader ? " pre" : ""}" role="button" tabindex="0"
            aria-label="${this._t("badges.next_up")} — ${nextBadge.name} ${nextBadge.label}"
            @click=${() => this._openBadgesView()}
            @keydown=${(e) => this._badgeKeydown(e)}>
            <div class="ic" style="--t:${nextTier}">
              <ha-icon icon="${nextBadge.badge.icon || "mdi:trophy-outline"}"></ha-icon>
            </div>
            <div class="bd">
              <div class="top">
                <span class="lbl">${this._t("badges.next_up")}</span>
                <span class="nm">${nextBadge.name}</span>
                <span class="cnt">${nextBadge.label}</span>
              </div>
              <div class="bar" role="progressbar"
                aria-valuenow="${nextBadge.pct}" aria-valuemin="0" aria-valuemax="100">
                <i style="width:${nextBadge.pct}%;background:${nextTier}"></i>
              </div>
              ${this._badgeNudgeText(nextBadge)
                ? html`<div class="nudge">${this._badgeNudgeText(nextBadge)}</div>`
                : ""}
            </div>
          </div>` : ""}
        </div>
        ${this._renderChildUndo(child, todaysCompletions)}
      </div>
      ${this._celebrating ? this._renderCelebration() : ""}
      <div class="tm-sr-only tm-live" role="status" aria-live="polite" aria-atomic="true"></div>
      ${this._renderInspectionCelebration(pointsIcon)}${this._renderBoostTakeover()}
      ${this._confetti.length > 0 ? this._renderConfetti() : ""}
      ${this._renderPhotoCapture()}
      ${this._renderExtraCapture()}
      ${this._renderHandoverCapture()}
      ${this._renderQuantityCapture()}
      ${this._renderStepsSheet()}
      <input type="file" id="tm-photo-input" accept="image/*" capture="environment"
             style="display:none" @change="${this._onPhotoSelected}">
      ${this._renderTour(child, attrs, design)}
    </ha-card>`;
  }

  /**
   * Streak-freeze tokens (#925): "❄️ N" in the header, once the child holds
   * at least one. Called from the classic header AND _designHeaderFull, so
   * every design shows it (the two-render-paths rule).
   */
  _renderFreezeBadge(child, cls) {
    const n = child.streak_freezes;
    if (typeof n !== "number" || n <= 0) return "";
    return html`<span class="${cls}" title="${this._t("streak.freezes_tooltip")}"
      aria-label="${this._t(n === 1 ? "streak.freezes_aria_one" : "streak.freezes_aria", { count: n })}">❄️ ${n}</span>`;
  }

  /** Designed header: avatar/title, remaining pill, pending-points chip. */
  _designHeaderFull(child, design, remaining, total, tone, pendingPoints, season = null, preDots = null) {
    const choresTitle = this._t("child.chores_title", { name: child.name });
    const title = design === "console" ? choresTitle.toUpperCase() : choresTitle;
    // Everything done reads as a win ("All 5 done"), not "0 of 5 left".
    const allDone = total > 0 && remaining === 0
      ? this._t(total === 1 ? "child.remaining_all_done_one" : "child.remaining_all_done", { total: __tmNum(this.hass, total) })
      : "";
    const count = total > 0
      ? (allDone || (design === "console"
        ? this._t("child.console_active", { count: __tmNum(this.hass, remaining) })
        : _ltrNums(this._t("child.remaining_of_total", { remaining: __tmNum(this.hass, remaining), total: __tmNum(this.hass, total) }))))
      : "";
    const sub = design === "console" && child.level
      ? [this._t("child.level_label", { level: child.level }), count].filter(Boolean).join(" · ")
      : count;
    // Avatar picker: classic makes the avatar tappable; the designed header
    // must too, or the picker only ever works on classic. Same eligibility
    // rule (allow_avatar_change + more than one unlocked option).
    const opts = child.avatar_options || [];
    const canChange = this.config.allow_avatar_change !== false
      && opts.filter(o => o.unlocked).length > 1;
    const avFace = html`
          ${this._av(child, tone, this._compact() ? 28 : 34)}
          ${canChange ? html`<span class="tmd-av-edit"><ha-icon icon="mdi:pencil"></ha-icon></span>` : ""}
          ${season ? html`<span class="tm-season-badge" aria-hidden="true">${season.emoji}</span>` : ""}`;
    // A season dresses the band as a gradient — inline, so it wins over each
    // design's own header background without touching the --hd colour.
    return html`
      <div class="tmd-hd" style="${season ? `background:${season.grad}` : ""}">
        ${canChange ? html`
        <div class="tmd-av-wrap avatar-clickable" role="button" tabindex="0"
             aria-label="${this._t("child.avatar_change")}" aria-expanded="${this._avatarPickerOpen ? "true" : "false"}"
             @click=${() => this._toggleAvatarPicker()}
             @keydown=${(e) => this._avatarKeydown(e)}
             title="${this._t("child.avatar_change")}">${avFace}
        </div>` : html`<div class="tmd-av-wrap">${avFace}</div>`}
        <span class="tt">${title}${preDots || sub ? html`<small>${preDots || sub}</small>` : ""}</span>
        ${remaining === 0 && total > 0 ? html`<span class="pill">🎉</span>` : ""}
        ${this._renderFreezeBadge(child, "tmd-freeze")}
        <span class="tmd-hd-end">
          <span class="tmd-bal" role="img" title="${this._pointsNameFor()}"
                aria-label="${__tmNum(this.hass, child.points || 0)} ${this._pointsNameFor()}">
            <ha-icon icon="${this._pointsIcon()}"></ha-icon>${__tmNum(this.hass, child.points || 0)}</span>
          ${pendingPoints > 0 ? html`<span class="tmd-pending" role="img"
            aria-label="${this._t("child.pending_points_aria", { count: __tmNum(this.hass, pendingPoints), points_name: this._pointsNameFor() })}">
            <ha-icon icon="mdi:timer-sand"></ha-icon>+${__tmNum(this.hass, pendingPoints)}</span>` : ""}
        </span>
        ${canChange && this._avatarPickerOpen ? this._renderAvatarPicker(child, opts) : ""}
      </div>`;
  }

  /** Designed rows: the reminder bell and "I'm stuck" side by side (see .tm-meta-acts). */
  _designMetaActs(r) {
    const bell = this._choreReminderBtn(r.chore, r.child, r.done, "tmd-tag");
    const help = r.done ? "" : this._renderHelp(r.chore, r.child, "tmd-tag");
    return bell || help ? html`<span class="tm-meta-acts">${bell}${help}</span>` : "";
  }

  /** Shared meta tags (mandatory / photo / description) for a designed chore row. */
  _designChoreMeta(r) {
    const showDesc = this.config.show_description === true && r.chore.description;
    // A blocked chore says what unlocks it here too — the classic row carries
    // the same label, and a dimmed row with no reason is just confusing (#793).
    const depNames = r.blocked ? (r.chore._dependencyNames || []) : [];
    // Same reason label the classic row carries, so a dimmed designed row is
    // not just mysteriously grey (#803).
    const recLabel = r.recLocked
      ? this._recurrenceLabel(r.chore)
      : "";
    // Same idea as recLabel, but for a first-come chore a sibling already
    // claimed today — name it when we know who, otherwise a generic label.
    const firstComeLabel = r.firstComeLocked
      ? (r.chore._firstComeCompletedByName
          ? this._t("child.claimed_by_another", { name: r.chore._firstComeCompletedByName })
          : this._t("child.claimed_by_another_generic"))
      : "";
    // Weekly target (#883): shown from the first tick so the child can see
    // where they are, not only once the quota is full.
    // first_come with a shared limit (#1159): the pool's progress, the same
    // "n/N" the classic row shows. Absent for a classic single-winner race.
    const sharedLabel = r.shared !== undefined && (r.chore.daily_limit || 1) > 1 && !r.firstComeLocked
      ? `${Math.min(r.shared, r.chore.daily_limit)}/${r.chore.daily_limit}`
      : "";
    const questStep = r.done ? null : this._questStepOf(r.chore, r.child);
    // Early-bird bonus: only on a row that can still earn it.
    const earlyBird = !r.done && !r.dimmed && !r.locked && !(r.completions || []).length
      ? this._renderEarlyBirdTag(r.chore, "tmd-tag") : "";
    // Green bonus: the same rows, while the green window is open.
    const greenBonus = !r.done && !r.dimmed && !r.locked && !(r.completions || []).length
      ? this._renderGreenBonusTag(r.chore, "tmd-tag") : "";
    const weeklyLabel = r.chore._weeklyTarget > 0
      ? this._t("child.weekly_target_progress", { done: r.chore._weeklyProgress, target: __tmNum(this.hass, r.chore._weeklyTarget) })
      : "";
    // A row waiting for a grown-up says so once, on its "⏳ Waiting" undo
    // chip (whose name reads "{chore}, waiting for a grown-up. Undo"), so
    // there is no second note here squeezing the name.
    return html`
      ${(r.boost && !r.done) || r.mandatory || r.auction || r.photo || r.openEnded || depNames.length || this._trainingOf(r.chore, r.child)
        || (!r.done && this._choreSteps(r.chore).length) || recLabel || firstComeLabel || sharedLabel || weeklyLabel || (r.team && !r.done) || questStep
        || earlyBird || greenBonus
        || this._hasStreakOrReminder(r.chore, r.child, r.done)
        || (!r.done && (r.chore.estimated_minutes || r.chore.quantity_unit || this._helpEnabled())) ? html`
        <div class="tmd-meta">
          ${r.boost && !r.done ? html`<span class="tmd-tag tm-boost-tag">⚡ ×${this._fmtMult(r.boost)}</span>` : ""}
          ${earlyBird}
          ${greenBonus}
          ${this._choreStreakTag(r.chore, r.child, "tmd-tag")}
          ${this._designMetaActs(r)}
          ${this._choreExtraTags(r.chore, r.done, "tmd-tag")}
          ${r.mandatory ? html`<span class="tmd-tag mandatory">⚠ ${this._t("child.mandatory")}</span>` : ""}
          ${this._renderTrainingTag(r.chore, r.child, "tmd-tag training")}
          ${r.auction ? html`<span class="tmd-tag auction">🔨 ${this._t("child.won_at_auction")}</span>` : ""}
          ${r.photo ? html`<span class="tmd-tag photo">📷 ${this._t("child.photo_needed")}</span>` : ""}
          ${r.openEnded ? html`<span class="tmd-tag photo">✍️ ${this._t("child.open_ended_tag")}</span>` : ""}
          ${depNames.length ? this._designWhyTag("🔒", this._t("child.blocked_by_dependency", { chores: depNames.join(", ") })) : ""}
          ${recLabel ? this._designWhyTag("🕒", recLabel) : ""}
          ${firstComeLabel ? this._designWhyTag("✅", firstComeLabel) : ""}
          ${sharedLabel ? html`<span class="tmd-tag tm-shared-limit">👥 ${sharedLabel}</span>` : ""}
          ${weeklyLabel ? html`<span class="tmd-tag">📅 ${weeklyLabel}</span>` : ""}
          ${questStep ? html`<span class="tmd-tag tm-quest-tag">🗺️ ${_ltrNums(this._t("child.quest_step_tag", { step: __tmNum(this.hass, questStep.step), total: __tmNum(this.hass, questStep.total) }))}</span>` : ""}
          ${r.team && !r.done ? this._renderTeamProgress(r.team, "tmd-tag") : ""}
          ${this._renderStepsTag(r.chore, r.child, r.done, "tmd-tag")}
        </div>` : ""}
      ${this._renderSetTimeInfo(r.chore, r.child, "designed")}
      ${this._renderTrainingHelp(r.chore, r.child, r.done)}
      ${showDesc ? html`<div class="tmd-desc">${r.chore.description}</div>` : ""}
      ${r.done ? "" : this._renderRejectNote(r.chore, r.child, "tmd-reject")}
      ${r.done ? "" : this._renderHandoverNote(r.chore, r.child)}
      ${this._renderInspectionTag(r.chore, r.child)}
      ${r.done ? "" : this._renderInspectionNote(r.chore, r.child, "tm-insp-note designed")}`;
  }

  /**
   * A lock reason on a designed row ("🔒 Do Tidy bedroom first"): the icon
   * and the words are separate boxes, so a reason that wraps keeps its icon
   * on the first line and the words wrap under each other, not under it.
   */
  _designWhyTag(icon, text) {
    return html`<span class="tmd-tag tmd-why"><span class="tmd-why-ic">${icon}</span><span class="tmd-why-tx">${text}</span></span>`;
  }

  /**
   * Reject reasons (#976): why a parent sent this chore back. The overview
   * sensor carries at most a few per child, and drops one as soon as the
   * child has another go. Called from the classic chore card, the timed card
   * AND _designChoreMeta, so every design shows it (two-render-paths rule).
   */
  _renderRejectNote(chore, child, cls) {
    const rej = ((child && child.rejections) || []).find(r => r.kind === "chore" && r.id === chore.id);
    if (!rej || !rej.reason) return "";
    return html`<div class="${cls}" role="note">↩️ ${this._t("child.rejected_note", { reason: rej.reason })}</div>`;
  }

  _designHeader(child, tt, sub, tone, pillText) {
    return html`
      <div class="tmd-hd">
        ${this._av(child, tone, 34)}
        <span class="tt">${tt}${sub ? html`<small>${sub}</small>` : ""}</span>
        ${pillText ? html`<span class="pill">${pillText}</span>` : ""}
      </div>`;
  }

  _designDoneBtn(r, label, cls) {
    // Teamwork (#928): one place relabels the button for every design.
    if (r.team) {
      label = r.team.mine ? this._t("child.team_leave") : `${r.photo ? "📷 " : ""}${this._t("child.team_join")}`;
      cls = `${cls || ""} ${r.team.mine ? "tm-team-leave" : ""}`;
    }
    // Every row's button reads "Done" — name the chore so a screen reader
    // hears which one; a locked row also says why it can't be done yet.
    const name = r.team
      ? this._t("child.action_chore_aria", { action: r.team.mine ? this._t("child.team_leave") : this._t("child.team_join"), chore: r.chore.name })
      : this._t("child.done_chore_aria", { chore: r.chore.name });
    const why = r.locked ? this._lockReason(r.chore, this._choreLocks(r.chore, r.done)) : "";
    return html`<button class="btn ${cls || ""} ${r.locked && !r.done ? "tm-btn-locked" : ""}"
      ?disabled=${r.loading || r.locked}
      aria-label="${why ? `${name}. ${why}` : name}"
      @click=${(e) => { e.stopPropagation(); r.onAct(); }}>${label}</button>`;
  }

  // Done-state chip is CLICKABLE so a completed chore can be undone (parity
  // with the classic card, where tapping a done chore undoes it). r.onAct()
  // calls _handleUndo when the chore is done.
  _designUndoChip(r, label, cls) {
    // Chore, then its state, then what a tap does: "Make bed, done. Undo".
    const awaiting = r.awaiting ?? this._awaitingForAria(
      r.chore, r.child, this._isChoreDone(r.chore, r.child, r.todaysCompletions).completions);
    const name = this._t(awaiting ? "child.undo_waiting_aria" : "child.undo_done_aria", { chore: r.chore.name });
    return html`<button class="chip ${cls || (r.awaiting ? "done-chip waiting-chip" : "done-chip")} tmd-undochip"
      ?disabled=${r.loading}
      title="${this._t("child.tap_to_undo")}"
      aria-label="${name}"
      @click=${(e) => { e.stopPropagation(); r.onAct(); }}>${label}</button>`;
  }

  _undoArrow() {
    return this.getAttribute?.("dir") === "rtl" ? "↪" : "↩";
  }

  // What the undo chip on a finished row says. "Done" is the open row's
  // action word, so it never doubles as the state: a tick for a finished
  // chore, "⏳ Waiting" for one a grown-up still has to check, and the undo
  // arrow on both so it's clear a tap takes it back.
  _designUndoLabel(r) {
    const arrow = html`<span class="u-undo">${this._undoArrow()}</span>`;
    return r.awaiting
      ? html`<span class="u-state">⏳ ${this._t("child.waiting_chip")}</span>${arrow}`
      : html`<span class="u-state">✓</span>${arrow}`;
  }

  /** Render a timed chore inside designed mode, reusing the classic timed card +
   *  its full start/pause/stop/celebration/sound/cap logic. */
  _designTimed(r) {
    return this._renderTimedChoreCard(r.chore, r.child, r.pointsIcon, r.todaysCompletions, r.index);
  }

  /** Bonus subtasks for a designed chore (reuses classic renderer + handlers). */
  _designBonus(r) {
    if (r.chore._setTime) return "";
    return this._renderBonusSubtasks(r.chore, r.child, r.pointsIcon, r.todaysCompletions);
  }

  _designPlayroom(child, rows, _remaining, _tone) {
    if (rows.length === 0) return this._designEmpty(child);
    return html`<div class="tmd-chores">
      ${rows.map(r => r.timed ? this._designTimed(r) : html`
        <div class="tmd-chore ${r.done ? "done" : ""} ${r.awaiting ? "awaiting" : ""} ${r.mandatory ? "mandatory" : ""} ${r.dimmed ? "dimmed" : ""} ${this._inspectionRowClass(r.chore, r.child)} ${this._scanClass(r.chore)}" style="--ac:${r.tone}">
          ${r.hasPicture
            ? html`<span class="ch-emoji">${r.glyph}</span>`
            : html`<div class="num-badge" style="${r.awaiting ? "--ac:var(--tmd-warn)" : r.done ? "--ac:var(--tmd-good)" : ""}">${r.awaiting ? html`<ha-icon icon="mdi:timer-sand"></ha-icon>` : r.done ? "✓" : r.index + 1}</div>`}
          <div class="ch-mid">
            <div class="ch-name">${r.chore.name}</div>
            ${r.done ? "" : r.openEnded ? html`<div class="chip soft" style="margin-top:3px">${this._t("child.open_ended_points")}</div>` : html`<div class="chip soft" style="margin-top:3px">+${__tmNum(this.hass, r.points)} <ha-icon style="--mdc-icon-size:1.1em;vertical-align:-0.15em" icon="${this._pointsIcon()}"></ha-icon></div>`}
            ${this._designChoreMeta(r)}
          </div>
          ${r.done
            ? this._designUndoChip(r, this._designUndoLabel(r))
            : this._designDoneBtn(r, r.photo ? `📷 ${this._t("child.done") || "DONE"}` : (this._t("child.done") || "DONE"), "good")}
        </div>
        ${this._designBonus(r)}`)}
    </div>`;
  }

  _designConsole(child, rows, _remaining, _tone) {
    if (rows.length === 0) return this._designEmpty(child);
    return html`<div class="grid tmd-quests">
      ${rows.map(r => r.timed ? this._designTimed(r) : html`
        <div class="tmd-quest ${r.done ? "done" : ""} ${r.awaiting ? "awaiting" : ""} ${r.mandatory ? "mandatory" : ""} ${r.dimmed ? "dimmed" : ""} ${this._inspectionRowClass(r.chore, r.child)} ${this._scanClass(r.chore)}" style="--ac:${r.tone}">
          <div class="num q-num" style="${r.awaiting ? "color:var(--tmd-warn)" : r.done ? "color:var(--tmd-good)" : ""}">${r.awaiting ? html`<ha-icon icon="mdi:timer-sand"></ha-icon>` : r.done ? "✓" : String(r.index + 1).padStart(2, "0")}</div>
          <span class="q-emoji">${r.glyph}</span>
          <div class="q-mid">
            <div class="q-name">${r.chore.name}</div>
            ${r.awaiting ? "" : r.done
              ? html`<div class="num q-cleared">${this._t("child.console_cleared")}</div>`
              : r.openEnded
                ? html`<div class="num q-xp">${this._t("child.open_ended_points")}</div>`
                : html`<div class="num q-xp">+${__tmNum(this.hass, r.points)} ${this._pointsNameFor()}</div>`}
            ${this._designChoreMeta(r)}
          </div>
          ${r.done
            ? this._designUndoChip(r, r.awaiting ? this._designUndoLabel(r) : this._undoArrow(), r.awaiting ? "q-undo waiting-chip" : "q-undo")
            : this._designDoneBtn(r, r.photo ? `📷 ${this._t("child.done") || "Done"}` : (this._t("child.done") || "Done"))}
        </div>
        ${this._designBonus(r)}`)}
    </div>`;
  }

  _designCleanpro(child, rows, _remaining, _tone) {
    if (rows.length === 0) return this._designEmpty(child);
    return html`<div class="tmd-checklist">
      ${rows.map(r => r.timed ? this._designTimed(r) : html`
        <div class="tmd-check ${r.done ? "done" : ""} ${r.awaiting ? "awaiting" : ""} ${r.mandatory ? "mandatory" : ""} ${r.dimmed ? "dimmed" : ""} ${this._inspectionRowClass(r.chore, r.child)} ${this._scanClass(r.chore)}" style="--ac:${r.tone}">
          <div class="c-num" style="${r.awaiting ? "--ac:var(--tmd-warn)" : r.done ? "--ac:var(--tmd-good)" : ""}"
            aria-hidden="${this.getAttribute?.("data-tm-design") === "graphite" ? "true" : "false"}">${r.awaiting ? html`<ha-icon icon="mdi:timer-sand"></ha-icon>` : r.done ? "✓" : r.index + 1}</div>
          <span class="c-emoji">${r.glyph}</span>
          <div class="c-mid">
            <div class="c-name">${r.chore.name}</div>
            ${r.openEnded && !r.done ? html`<div class="c-oe">${this._t("child.open_ended_points")}</div>` : ""}
            ${this._designChoreMeta(r)}
          </div>
          ${r.done
            ? this._designUndoChip(r, this._designUndoLabel(r), r.awaiting ? "c-done waiting-chip" : "c-done")
            : html`${r.openEnded ? "" : html`<span class="chip c-pts">+${__tmNum(this.hass, r.points)}</span>`}
                ${this._designDoneBtn(r, r.photo ? `📷 ${this._t("child.done") || "Done"}` : (this._t("child.done") || "Done"), "sm")}`}
        </div>
        ${this._designBonus(r)}`)}
    </div>`;
  }

  _renderSwappable(allChores, child, pointsIcon) {
    // Rotation chores whose turn belongs to another child today, that this
    // child is in the pool for — the child can ask a parent to swap them in.
    if (this.config.show_swaps === false) return "";
    // "Rotation" chores = single-assignee rotating modes. Mirror the backend
    // (async_request_swap): everything except everyone/unassigned is swappable.
    // We only surface ones currently assigned to another child today that this
    // child is in the pool for.
    const swappable = (allChores || []).filter(c =>
      this._inRooms(c) &&
      !["everyone", "unassigned"].includes(c.assignment_mode || "everyone") &&
      c.enabled !== false &&
      !c.auction &&
      c.assignment_current_child_id &&
      c.assignment_current_child_id !== child.id &&
      (!Array.isArray(c.assigned_to) || c.assigned_to.length === 0 || c.assigned_to.includes(child.id))
    );
    if (swappable.length === 0) return "";
    if (!this._swapRequested) this._swapRequested = new Set();
    return html`
      <div class="swap-section">
        <div class="section-title">
          <ha-icon icon="mdi:swap-horizontal"></ha-icon>
          <span class="section-title-text">${this._t('child.swap_section_title') || 'Take over a chore'}</span>
        </div>
        ${swappable.map(c => {
          const key = `swap_${c.id}`;
          const loading = this._loading[key];
          const requested = this._swapRequested.has(c.id);
          return html`
            <div class="swap-row">
              <div class="swap-info">
                <div class="chore-name">${c.name}</div>
                <div class="chore-points"><ha-icon icon="${pointsIcon}"></ha-icon>+${__tmNum(this.hass, c.effective_points ?? c.points)}</div>
              </div>
              <button class="swap-btn ${requested ? 'requested' : ''}"
                      ?disabled=${loading || requested}
                      @click=${() => this._handleRequestSwap(c, child)}>
                ${requested
                  ? html`<ha-icon icon="mdi:check"></ha-icon> ${this._t('child.swap_requested') || 'Requested'}`
                  : (this._t('child.swap_request') || 'Request')}
              </button>
            </div>
          `;
        })}
      </div>
    `;
  }

  async _handleRequestSwap(chore, child) {
    const key = `swap_${chore.id}`;
    if (this._loading[key]) return;
    this._loading = { ...this._loading, [key]: true };
    this.requestUpdate();
    try {
      await this.hass.callService('taskmate', 'request_swap', {
        chore_id: chore.id,
        requester_id: child.id,
      });
      if (!this._swapRequested) this._swapRequested = new Set();
      this._swapRequested.add(chore.id);
    } catch (error) {
      console.error('Failed to request swap:', error);
    } finally {
      this._loading = { ...this._loading, [key]: false };
      this.requestUpdate();
    }
  }

  _filterAndSortChores(chores, child) {
    // "Later" chores (#1262) are kept off this child's card altogether.
    const marks = (child && child.chore_stage) || {};
    const base = this._filterAndSortChoresBase(chores, child).filter(c => marks[c.id] !== "later");
    // Kept so a pill can rebuild the row for any of the chore's times.
    this._setTimeBase = {};
    for (const c of base) if (Array.isArray(c.times) && c.times.length) this._setTimeBase[c.id] = c;
    const expanded = this._expandSetTimeChores(base, child);
    const sorted = this.config.sort_available_first === false ? expanded : this._availableFirst(expanded, child);
    return this._practisingFirst(sorted, child);
  }

  // ── Practising chores (#1262) ───────────────────────────────────────────
  // A chore the child is still practising goes first, in its own section, in
  // every design (both render paths read _splitPractising). Pre-reader mode
  // keeps the order and drops the words.
  _isPractising(chore, child) {
    const marks = (child && child.chore_stage) || {};
    return marks[chore._baseId || chore.id] === "practising";
  }

  _practisingFirst(chores, child) {
    if (!child || !child.chore_stage) return chores;
    const first = chores.filter(c => this._isPractising(c, child));
    if (!first.length) return chores;
    return [...first, ...chores.filter(c => !this._isPractising(c, child))];
  }

  /** [practising, the rest] — the practising half is empty in pre-reader mode. */
  _splitPractising(list, child, chorOf = (x) => x) {
    if (this.config.pre_reader === true) return [[], list];
    // A practising chore inside a choice set (#1259) stays in its set.
    const inSet = new Set(((child && child.choice_sets) || []).flatMap(s => s.chore_ids || []));
    const prac = list.filter(x => this._isPractising(chorOf(x), child) && !inSet.has((chorOf(x) || {}).id));
    return prac.length ? [prac, list.filter(x => !prac.includes(x))] : [[], list];
  }

  _renderPractisingHead(kind) {
    return html`<div class="${kind === "tmd" ? "tmd-section" : "section-title"} tm-practising-head">
      <ha-icon icon="mdi:sprout"></ha-icon>
      <span class="${kind === "tmd" ? "" : "section-title-text"}">${this._t("child.practising_title")}</span>
      <span class="tm-practising-tag">${this._t("child.practising_tag")}</span>
    </div>`;
  }

  // ── Available first (#1231) ─────────────────────────────────────────────
  // What a child can do right now goes to the top, so nobody scrolls past
  // the evening's chores in the morning. Then the chores still to come today,
  // then the ones whose time has passed, and last the finished ones. The
  // order inside each group is untouched (the family sort or the child's own
  // order), and both render paths read this list, so every design gets it.
  //
  // A finished chore stays where it is while it can still be taken back (the
  // child undo window) and for a few seconds after the tap, so the row the
  // child just ticked does not jump away under their finger.
  static get AVAILABLE_FIRST_SETTLE_MS() { return 8000; }

  _availableFirst(chores, child) {
    if (chores.length < 2) return chores;
    const entity = this.hass?.states?.[this.config.entity];
    const attrs = (window.__taskmate_attrs && window.__taskmate_attrs(this.hass, this.config.entity)) || entity?.attributes || {};
    const todays = this._filterCompletionsForToday(attrs.todays_completions || attrs.completions || []);
    const now = Date.now();
    let settleAt = Infinity;
    const tierOf = (chore) => {
      const baseId = chore._baseId || chore.id;
      const done = chore._setTime
        ? chore._setTimeState === "done" || chore._setTimeState === "pending"
        : this._isChoreDone(chore, child, todays).done;
      if (done) {
        const mine = todays.filter(c => c.chore_id === baseId && c.child_id === child.id && !c.bonus_subtask_id);
        if (mine.some(c => this._childCanUndo(c, now))) return 0;
        // A tap still in flight counts from the moment it was made.
        const opt = this._optimisticCompletions?.[`${baseId}_${child.id}`];
        const optTimes = opt ? (opt.timestamps || [opt.timestamp || now]) : [];
        // A stamp ahead of this browser's clock (server clock skew) counts as
        // made just now, so the settle timer never waits longer than the
        // settle window itself.
        const latest = Math.min(now, Math.max(0, ...mine.map(c => Date.parse(c.completed_at || "") || 0), ...optTimes));
        if (latest && now - latest < this.constructor.AVAILABLE_FIRST_SETTLE_MS) {
          settleAt = Math.min(settleAt, latest + this.constructor.AVAILABLE_FIRST_SETTLE_MS);
          return 0;
        }
        return 3;
      }
      if (chore._isRecurrenceLocked || chore._isFirstComeLocked || chore._weeklyTargetMet) return 3;
      if (chore._isTimeElapsed) return 2;
      if (chore._isLockedPreview || chore._isDependencyBlocked) return 1;
      return 0;
    };
    const ranked = chores.map((chore, i) => ({ chore, i, tier: tierOf(chore) }));
    ranked.sort((a, b) => a.tier - b.tier || a.i - b.i);
    clearTimeout(this._settleTimer);
    this._settleTimer = null;
    if (Number.isFinite(settleAt)) {
      this._settleTimer = setTimeout(() => {
        this._settleTimer = null;
        this.requestUpdate();
      }, Math.max(50, settleAt - now + 50));
    }
    return ranked.map(r => r.chore);
  }

  _filterAndSortChoresBase(chores, child) {
    const childId = String(child.id || "");
    const choreOrder = child.chore_order || [];

    // Get today's day of week from sensor (set by backend) or compute client-side
    const entity = this.hass?.states?.[this.config.entity];
    const attrs = (window.__taskmate_attrs && window.__taskmate_attrs(this.hass, this.config.entity)) || entity?.attributes || {};
    const todayDow = entity?.attributes?.today_day_of_week ||
      new Date().toLocaleDateString('en-US', { weekday: 'long' }).toLowerCase();

    const dueDaysMode = this.config.due_days_mode || 'hide';
    const showDueDaysOnly = this.config.show_due_days_only !== false;
    const elapsedTimeMode = this.config.elapsed_time_mode || 'dim';
    // Hide by default: the backend simply reports a dependency-blocked chore
    // as unavailable, so hiding is what matches it (#793).
    const dependencyMode = this.config.dependency_mode || 'hide';
    const recurrenceDoneMode = this.config.recurrence_done_mode || 'dim';
    const firstComeClaimedMode = this.config.first_come_claimed_mode || 'hide';
    const allCompletionsToday = attrs.todays_completions || [];
    // Availability comes from the backend's own matrix (#803). The card cannot
    // work a recurrence window out for itself: last_completed is not exposed,
    // `recurrence` is omitted from the payload when it is the default weekly,
    // and the maths is calendar-month aware. A missing matrix (older backend,
    // or a sensor that hasn't published yet) has to read as available, or the
    // card would blank itself.
    const availability = attrs.chore_availability || {};
    const nextOpen = attrs.chore_next_open || {};
    // "current" resolves to the live period; anytime chores are opt-out (#847).
    const isCurrentMode = this.config.time_category === 'current';
    const effectiveCategory = this._effectiveTimeCategory();
    const includeAnytime = this.config.include_anytime_chores !== false;

    // First, filter chores for this child and time category
    const filteredChores = chores.filter(chore => {
      if (!this._inRooms(chore)) return false;
      // Penalty amends: an open offer to earn a penalty back makes its chore
      // this child's job today, whatever its rota says (the backend agrees).
      const redeemOffer = (child.redemptions || []).some(o => o.chore_id === chore.id);
      // Sick day or a scheduled away day (home and away): nothing is owed
      // today. What was already ticked stays listed, so it can still be undone.
      if ((child.sick_today || child.away_today) && !allCompletionsToday.some(c => c.chore_id === chore.id
          && String(c.child_id) === childId && !c.bonus_subtask_id)) return false;
      // Check if chore is disabled (one-shot chores that are completed or expired)
      if (chore.enabled === false) return false;
      if (__tmSkillLocked(chore, child)) return false;
      const disabledFor = chore.disabled_for || [];
      if (disabledFor.includes(childId)) return false;

      // Anytime chores match every filter, so opting out has to be an early
      // return: _isChoreInClaimWindow() reports "anytime" as always in-window,
      // and a clause inside matchesCardFilter would be bypassed below.
      if (!includeAnytime && chore.time_category === "anytime") return false;

      // Check time category. The card's configured filter matches as before;
      // on top of that, chores currently in their claim window (including the
      // post-period grace) and any future-period chores are let through so
      // they can render as locked previews or keep claimable during grace.
      const isLockedPreview = this._isChorePreviewLocked(chore);
      const inClaimWindow = this._isChoreInClaimWindow(chore);
      // In "current" mode a future chore must not survive as a dimmed preview
      // either, so the flag is cleared rather than just filtered around.
      chore._isLockedPreview = isCurrentMode ? false : isLockedPreview;
      const matchesCardFilter =
        effectiveCategory === "all" ||
        chore.time_category === effectiveCategory ||
        chore.time_category === "anytime";
      // "current" drops the future-preview pass-through; the claim window stays
      // so a chore inside its post-period grace is still tappable, and past
      // periods keep being governed by elapsed_time_mode.
      const matchesTime = isCurrentMode
        ? matchesCardFilter || inClaimWindow
        : matchesCardFilter || isLockedPreview || inClaimWindow;

      // Check assignment
      let assignedTo = chore.assigned_to;
      if (!Array.isArray(assignedTo)) assignedTo = [];
      const assignedToStrings = assignedTo.map(id => String(id));
      const isAssignedToAll = assignedToStrings.length === 0;
      let isAssignedToChild = isAssignedToAll || assignedToStrings.includes(childId);
      // Won at auction (#982): today's occurrence belongs to the winner alone,
      // whatever the assignment mode — "everyone" chores included.
      const auctionWin = chore.auction && chore.auction.child_id ? String(chore.auction.child_id) : "";
      if (auctionWin) isAssignedToChild = auctionWin === String(childId);

      // Dynamic assignment. Rotation modes (alternating / random / balanced):
      // only the currently-active child sees the chore — the backend caches
      // today's pick in assignment_current_child_id. first_come is competitive:
      // the whole pool sees it (there is no single active child) until one
      // member wins the race. Either way, once any eligible pool member has
      // completed the chore today (e.g. a parent credited the off-rotation
      // child), the chore is done for the whole pool and should disappear for
      // everyone — including today's active child.
      const assignmentMode = chore.assignment_mode || 'everyone';
      if (assignmentMode !== 'everyone' && isAssignedToChild) {
        const activeId = auctionWin || (chore.assignment_current_child_id ? String(chore.assignment_current_child_id) : '');
        if (assignmentMode !== 'first_come' && !auctionWin) {
          isAssignedToChild = activeId !== '' && activeId === String(childId);
        }
        if (isAssignedToChild) {
          const poolIds = assignedToStrings.length > 0
            ? assignedToStrings
            : (attrs.children || []).map(c => String(c.id));
          const poolSet = new Set(poolIds);
          // The pool shares the limit — first_come included (#1159).
          const dailyLimit = chore.daily_limit || 1;
          const allTodayCompletions = attrs.todays_completions || [];
          const poolCompletionsToday = allTodayCompletions.filter(
            comp => comp.chore_id === chore.id && (poolSet.has(String(comp.child_id)) || comp.child_id === "__parent__") && !comp.bonus_subtask_id
          ).length;
          if (poolCompletionsToday >= dailyLimit) {
            // Bonus sub-tasks render inside the parent card; if the active
            // child still has any pending, keep the chore visible so they
            // remain reachable. Only applies to single-active-child rotation
            // modes (mirrors the backend, which guards this on active_child_id).
            const bonusSubtasks = activeId ? (chore.bonus_subtasks || []) : [];
            const completedBonusIds = new Set(
              allTodayCompletions
                .filter(c => c.chore_id === chore.id && String(c.child_id) === activeId && c.bonus_subtask_id)
                .map(c => c.bonus_subtask_id)
            );
            const hasPendingBonus = bonusSubtasks.some(b => b && b.id && !completedBonusIds.has(b.id));
            if (!hasPendingBonus) {
              // first_come_claimed_mode (#first-come-visibility): by default a
              // claimed first-come chore disappears for the whole pool,
              // winner included — unchanged from prior behaviour. Under
              // dim/show it stays in the list instead: the winner's own row
              // still renders as done via _isChoreDone below, and every
              // other pool member is flagged locked so the render layer can
              // grey it out and refuse taps (the backend rejects the
              // completion anyway).
              if (assignmentMode === 'first_come' && firstComeClaimedMode !== 'hide') {
                const completedByThisChild = allTodayCompletions.some(
                  (comp) => comp.chore_id === chore.id
                    && String(comp.child_id) === childId
                    && !comp.bonus_subtask_id
                );
                chore._isFirstComeLocked = !completedByThisChild;
                if (chore._isFirstComeLocked) {
                  // Everyone who filled the shared limit (#1159), in the order
                  // they did it — one name for a classic single-winner race.
                  const names = [];
                  for (const comp of allTodayCompletions) {
                    if (comp.chore_id !== chore.id || comp.bonus_subtask_id) continue;
                    const kid = (attrs.children || []).find(c => String(c.id) === String(comp.child_id));
                    const name = kid ? kid.name : (comp.child_id === '__parent__' ? this._t('child.parent') : '');
                    if (name && !names.includes(name)) names.push(name);
                  }
                  chore._firstComeCompletedByName = names.join(', ');
                }
              } else {
                isAssignedToChild = false;
              }
            }
          }
        }
      }

      if (redeemOffer) isAssignedToChild = true;

      // Check visibility_entity — if set, chore is only visible if entity matches visibility_state
      // Supports exact match, numeric comparisons, and attributes
      const visibilityEntity = chore.visibility_entity || '';
      const visibilityState = chore.visibility_state || 'on';
      const visibilityOperator = chore.visibility_operator || 'equals';
      let visibilityOK = true;
      if (visibilityEntity) {
        const entityState = this.hass?.states?.[visibilityEntity];
        if (entityState) {
          const state = entityState.state;
          let matched = false;

          // Check numeric comparisons if operator is not "equals"
          if (visibilityOperator !== 'equals') {
            try {
              const threshold = parseFloat(visibilityState);
              const value = parseFloat(state);
              if (!isNaN(value) && !isNaN(threshold)) {
                if (visibilityOperator === 'gte') matched = value >= threshold;
                else if (visibilityOperator === 'lte') matched = value <= threshold;
                else if (visibilityOperator === 'gt') matched = value > threshold;
                else if (visibilityOperator === 'lt') matched = value < threshold;
                else if (visibilityOperator === 'not_equals') matched = value !== threshold;
                visibilityOK = matched;
              }
            } catch (e) {
              // Fall through to string matching
            }
          }

          if (!matched) {
            // Check state (case-insensitive matching)
            const stateMatches = state.toLowerCase() === visibilityState.toLowerCase();

            // For not_equals, we want the opposite of equality
            if (visibilityOperator === 'not_equals') {
              visibilityOK = !stateMatches;
            } else {
              // For equals and other operators, match is success
              visibilityOK = stateMatches;
            }

            if (!visibilityOK && visibilityOperator !== 'not_equals') {
              // Check attributes for a matching value (only for equals operator)
              if (entityState.attributes) {
                for (const attrValue of Object.values(entityState.attributes)) {
                  if (String(attrValue).toLowerCase() === visibilityState.toLowerCase()) {
                    visibilityOK = true;
                    break;
                  }
                }
              }
            }
          }
        } else {
          visibilityOK = true; // Entity doesn't exist, default to visible
        }
      }
      chore._visibilityEntity = visibilityEntity;
      chore._visibilityOK = visibilityOK;

      // Check due_days — if chore has due_days set and today isn't one of them.
      // A calendar move/removal (#977) settles today outright: occ_today is
      // false when today's occurrence was moved away or removed, true when one
      // was moved onto today, and absent otherwise. A one-off chore dated for
      // another day carries occ_today false too (#992).
      if (chore.occ_today === false && !redeemOffer) return false;
      const dueDays = chore.due_days || [];
      const hasDueDays = dueDays.length > 0;
      const isDueToday = redeemOffer || chore.occ_today === true || !hasDueDays || dueDays.includes(todayDow);

      // If due_days filtering is on and mode is "hide", exclude not-due chores
      if (showDueDaysOnly && hasDueDays && !isDueToday && dueDaysMode === 'hide') {
        return false;
      }

      // Store due status on chore object for rendering
      chore._isDueToday = isDueToday;
      chore._hasDueDays = hasDueDays;

      // Chore dependencies (#793). Mirrors is_chore_available_for_child():
      // a prerequisite counts as satisfied only when this same child has an
      // approved, non-bonus completion of it today. todays_completions is
      // already scoped to today, so the date check is implicit. A looser rule
      // here would unlock a chore the backend then refuses to complete.
      const dependsOn = Array.isArray(chore.depends_on) ? chore.depends_on : [];
      chore._isDependencyBlocked = dependsOn.length > 0 && !dependsOn.every(
        (depId) => allCompletionsToday.some(
          (comp) => comp.chore_id === depId
            && String(comp.child_id) === childId
            && comp.approved
            && !comp.bonus_subtask_id
        )
      );
      chore._dependencyNames = chore._isDependencyBlocked
        ? dependsOn
            .map((depId) => (chores.find((c) => c.id === depId) || {}).name)
            .filter(Boolean)
        : [];
      if (chore._isDependencyBlocked && dependencyMode === 'hide') return false;

      // Recurring chores in their cooldown window (#803). Both of these are
      // read by the render path, which until now found them undefined.
      chore._isRecurring = (chore.schedule_mode || 'specific_days') === 'recurring';
      const availableNow = (availability[chore.id] || {})[childId] !== false;
      // Completing a recurring chore makes it unavailable at once, so hiding on
      // availability alone would vanish it the instant it is ticked — no done
      // state, no way to undo. The mode is about the days *after* that.
      const completedToday = allCompletionsToday.some(
        (comp) => comp.chore_id === chore.id
          && (String(comp.child_id) === childId || this._parentDidItFor(comp, childId))
          && !comp.bonus_subtask_id
      );
      // A chore resting after this child's last go (#1267, minimum days
      // between completions) is locked the same way, whatever its schedule:
      // the backend only lists it in chore_next_open while it is resting.
      const resting = Number(chore.min_days_between) > 1 && !!(nextOpen[chore.id] || {})[childId];
      chore._isRecurrenceLocked = (chore._isRecurring || resting) && !availableNow && !completedToday;
      // When the cooldown ends, from the backend's own window maths (#771).
      chore._recurrenceNextOpen = chore._isRecurrenceLocked ? ((nextOpen[chore.id] || {})[childId] || "") : "";
      if (chore._isRecurrenceLocked && recurrenceDoneMode === 'hide') return false;

      // Weekly target (#883): the child picks which days, so the chore keeps
      // being offered until the week's quota is filled. The count comes from
      // the per-child map on the overview sensor — the card only ever sees
      // today's completions, so it can't total a week by itself. Excluding
      // completedToday keeps the row live for an undo when today's tick was
      // the one that filled it, exactly as the recurrence lock does.
      chore._weeklyTarget = Number(chore.weekly_target) || 0;
      chore._weeklyProgress = chore._weeklyTarget > 0
        ? Number((child.weekly_chore_progress || {})[chore.id] || 0)
        : 0;
      chore._weeklyTargetMet = chore._weeklyTarget > 0
        && chore._weeklyProgress >= chore._weeklyTarget
        && !completedToday;

      // Mark whether this chore's time period has elapsed (grace-aware).
      chore._isTimeElapsed = this._isTimePeriodElapsed(chore);

      // If elapsed_time_mode is "hide", exclude elapsed-and-incomplete chores at filter stage.
      // Completed chores are handled at render time so we can't check here — use a sentinel.
      if (elapsedTimeMode === 'hide' && chore._isTimeElapsed) {
        return false;
      }

      // Only return chore if visibility entity allows it
      return matchesTime && isAssignedToChild && visibilityOK;
    });

    // Debug: Log the filtered results

    // If no custom order is set, return filtered chores as-is
    if (choreOrder.length === 0) {
      return filteredChores;
    }

    // Sort by the child's custom chore order
    // Chores in the order list appear first, in their specified order
    // Chores not in the order list appear after, in their default order
    return filteredChores.sort((a, b) => {
      const indexA = choreOrder.indexOf(a.id);
      const indexB = choreOrder.indexOf(b.id);

      // If both are in the order list, sort by their position
      if (indexA !== -1 && indexB !== -1) {
        return indexA - indexB;
      }

      // If only one is in the order list, it comes first
      if (indexA !== -1) return -1;
      if (indexB !== -1) return 1;

      // If neither is in the order list, maintain original order
      return 0;
    });
  }

  // Resolves the configured time_category. "current" is dynamic: it tracks
  // whichever period is active right now, so a wall dashboard shows only the
  // chores that are actually due (#847). Everything else passes through.
  // _getCurrentTimePeriod() reads the user's own time_periods, so custom
  // periods work here without any extra mapping.
  _effectiveTimeCategory() {
    const configured = this.config?.time_category;
    return configured === 'current' ? this._getCurrentTimePeriod() : configured;
  }

  _getTimeCategoryIcon(category) {
    const period = this._getTimePeriods().find(p => p.id === category);
    if (period) return period.icon;
    const icons = {
      morning: "mdi:weather-sunset-up",
      afternoon: "mdi:weather-sunny",
      evening: "mdi:weather-sunset-down",
      night: "mdi:weather-night",
      anytime: "mdi:clock-outline",
      all: "mdi:clock-outline",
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
      all: 'common.all',
    };
    return keyMap[category] ? this._t(keyMap[category]) : category;
  }

  _getDynamicTitle() {
    const category = this._effectiveTimeCategory();
    const period = this._getTimePeriods().find(p => p.id === category);
    if (period && period.label) return period.label;
    const keyMap = {
      morning: 'child.morning_chores',
      afternoon: 'child.afternoon_chores',
      evening: 'child.evening_chores',
      night: 'child.night_chores',
      anytime: 'child.todays_chores',
      all: 'child.todays_chores',
    };
    return keyMap[category] ? this._t(keyMap[category]) : this._t('child.todays_chores');
  }

  _getTimezone() {
    // Get timezone from Home Assistant config, fallback to browser timezone
    return this.hass?.config?.time_zone || Intl.DateTimeFormat().resolvedOptions().timeZone;
  }

  // Ordered list of user-defined periods: [{id, label, icon, start, end}]
  // with start/end as decimal hours. Falls back to the legacy fixed four
  // when the integration hasn't published time_periods yet.
  _getTimePeriods() {
    const attrs = (window.__taskmate_attrs && window.__taskmate_attrs(this.hass, this.config?.entity))
      || this.hass?.states?.[this.config?.entity]?.attributes || {};
    if (Array.isArray(attrs.time_periods) && attrs.time_periods.length) {
      return attrs.time_periods
        .filter(p => p && p.id)
        .map(p => ({
          id: p.id,
          label: p.label || "",
          icon: p.icon || "mdi:clock-outline",
          start: this._parseHHMM(p.start, 0, 0),
          end: this._parseHHMM(p.end, 23, 59),
        }))
        .sort((a, b) => a.start - b.start);
    }
    const tb = attrs.time_boundaries || {};
    return [
      { id: "morning",   label: "", icon: "mdi:weather-sunset-up",   start: this._parseHHMM(tb.morning_start, 6, 0),    end: this._parseHHMM(tb.morning_end, 12, 0) },
      { id: "afternoon", label: "", icon: "mdi:weather-sunny",       start: this._parseHHMM(tb.afternoon_start, 12, 0), end: this._parseHHMM(tb.afternoon_end, 17, 0) },
      { id: "evening",   label: "", icon: "mdi:weather-sunset-down", start: this._parseHHMM(tb.evening_start, 17, 0),   end: this._parseHHMM(tb.evening_end, 21, 0) },
      { id: "night",     label: "", icon: "mdi:weather-night",       start: this._parseHHMM(tb.night_start, 21, 0),     end: this._parseHHMM(tb.night_end, 23, 59) },
    ];
  }

  _getTimeBoundaries() {
    const boundaries = {};
    for (const p of this._getTimePeriods()) boundaries[p.id] = [p.start, p.end];
    return boundaries;
  }

  _parseHHMM(str, defH, defM) {
    if (!str) return defH + defM / 60;
    const [h, m] = str.split(':').map(Number);
    if (isNaN(h)) return defH + defM / 60;
    return h + (m || 0) / 60;
  }

  _getCurrentTimePeriod() {
    if (this.config.debug_time_period) return this.config.debug_time_period;
    const tz = this._getTimezone();
    const parts = new Intl.DateTimeFormat('en-US', {
      timeZone: tz, hour: 'numeric', minute: 'numeric', hour12: false,
    }).formatToParts(new Date());
    let hour = parseInt(parts.find(p => p.type === 'hour')?.value, 10);
    const minute = parseInt(parts.find(p => p.type === 'minute')?.value, 10) || 0;
    if (isNaN(hour)) hour = 0;
    if (hour === 24) hour = 0;
    const now = hour + minute / 60;
    const periods = this._getTimePeriods();
    for (let i = periods.length - 1; i >= 0; i--) {
      if (now >= periods[i].start) return periods[i].id;
    }
    // Before the first period starts (e.g. 02:00) we treat it as the first
    // period of the day, matching the legacy pre-morning behaviour.
    return periods[0]?.id || 'morning';
  }

  _getPeriodHours(period) {
    const b = this._getTimeBoundaries();
    const range = b[period];
    if (!range) return null;
    return [range[0], range[1]];
  }

  // Current {hour, minute} in HA timezone. Honours debug_time_period by
  // pinning to the period's start so preview/grace logic remains deterministic.
  _getCurrentHourMinute() {
    if (this.config.debug_time_period) {
      const hours = this._getPeriodHours(this.config.debug_time_period);
      if (hours) return { hour: Math.floor(hours[0]), minute: Math.round((hours[0] % 1) * 60) };
    }
    const tz = this._getTimezone();
    const parts = new Intl.DateTimeFormat('en-US', {
      timeZone: tz, hour: 'numeric', minute: 'numeric', hour12: false,
    }).formatToParts(new Date());
    let hour = parseInt(parts.find(p => p.type === 'hour')?.value, 10);
    const minute = parseInt(parts.find(p => p.type === 'minute')?.value, 10) || 0;
    if (isNaN(hour)) hour = 0;
    if (hour === 24) hour = 0;
    return { hour, minute };
  }

  // True iff the chore's period is strictly later than the current period
  // (any future period today, not just the immediately next one). Never true
  // for "anytime"; no cross-midnight preview.
  _isChorePreviewLocked(chore) {
    const cat = chore?.time_category;
    if (!cat || cat === 'anytime') return false;
    const order = this._getTimePeriods().map(p => p.id);
    const choreIndex = order.indexOf(cat);
    const currentIndex = order.indexOf(this._getCurrentTimePeriod());
    if (choreIndex < 0 || currentIndex < 0) return false;
    return choreIndex > currentIndex;
  }

  // True iff the current HA-local time is within the chore's claim window,
  // i.e. between period start and (period end + claim_allowance_minutes),
  // capped at midnight for night-period chores.
  _isChoreInClaimWindow(chore) {
    const cat = chore?.time_category;
    if (!cat) return false;
    if (cat === 'anytime') return true;
    const hours = this._getPeriodHours(cat);
    if (!hours) return false;
    const [startH, endH] = hours;
    const allowance = Math.max(0, parseInt(chore.claim_allowance_minutes, 10) || 0);
    const startMinutes = startH * 60;
    const endMinutes = Math.min(24 * 60, endH * 60 + allowance);
    const { hour, minute } = this._getCurrentHourMinute();
    const nowMinutes = hour * 60 + minute;
    return nowMinutes >= startMinutes && nowMinutes < endMinutes;
  }

  // Returns true when the chore's time_category period has passed without completion.
  // "anytime" chores never elapse. A chore still inside its claim grace window is
  // not considered elapsed. Already-completed chores are handled at the call site.
  _isTimePeriodElapsed(choreOrCategory) {
    const cat = typeof choreOrCategory === 'string'
      ? choreOrCategory
      : choreOrCategory?.time_category;
    if (!cat || cat === 'anytime') return false;
    const order = {};
    this._getTimePeriods().forEach((p, i) => { order[p.id] = i; });
    const choreIndex = order[cat];
    if (choreIndex === undefined) return false;
    const currentIndex = order[this._getCurrentTimePeriod()];
    if (currentIndex === undefined || currentIndex <= choreIndex) return false;
    if (typeof choreOrCategory === 'object' && this._isChoreInClaimWindow(choreOrCategory)) {
      return false;
    }
    return true;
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

  _isToday(date) {
    const now = new Date();
    const todayParts = this._getDatePartsInTimezone(now);
    const dateParts = this._getDatePartsInTimezone(date);

    return (
      dateParts.year === todayParts.year &&
      dateParts.month === todayParts.month &&
      dateParts.day === todayParts.day
    );
  }

  _filterCompletionsForToday(completions) {
    // Filter completions to only include those completed today (in HA timezone)
    const today = completions.filter(comp => {
      if (!comp.completed_at) return false;
      const completedDate = new Date(comp.completed_at);
      return this._isToday(completedDate);
    });
    return this._remapSetTimeCompletions(today);
  }

  /* Set times (several times a day). Each time of a chore with `times` is
     drawn as its own row whose id is "<chore id>@<time id>", so every per-row
     lookup (done state, loading, optimistic ticks, undo) works unchanged.
     A completion that ticked a time is re-keyed to that row; a parent's
     "done for today" (no time) covers every time of the chore. */
  _remapSetTimeCompletions(completions) {
    const attrs = (window.__taskmate_attrs && window.__taskmate_attrs(this.hass, this.config?.entity))
      || this.hass?.states?.[this.config?.entity]?.attributes || {};
    const timed = {};
    for (const c of attrs.chores || []) {
      if (Array.isArray(c.times) && c.times.length) timed[c.id] = c.times;
    }
    if (!Object.keys(timed).length) return completions;
    const out = [];
    for (const comp of completions) {
      const times = timed[comp.chore_id];
      if (!times || comp.bonus_subtask_id) { out.push(comp); continue; }
      if (comp.time_id) out.push({ ...comp, chore_id: `${comp.chore_id}@${comp.time_id}`, base_chore_id: comp.chore_id });
      else for (const t of times) out.push({ ...comp, chore_id: `${comp.chore_id}@${t.id}`, base_chore_id: comp.chore_id });
    }
    return out;
  }

  /** The decimal-hour period a set time starts in, for the card's time filter. */
  _setTimePeriodId(t) {
    const [h, m] = String(t.start || "0:0").split(":").map(Number);
    const at = (h || 0) + (m || 0) / 60;
    const periods = this._getTimePeriods() || [];
    const hit = periods.find(p => at >= p.start && at < p.end);
    return hit ? hit.id : "anytime";
  }

  _setTimeLayout() {
    const attrs = (window.__taskmate_attrs && window.__taskmate_attrs(this.hass, this.config?.entity))
      || this.hass?.states?.[this.config?.entity]?.attributes || {};
    return window.__taskmate_set_times ? window.__taskmate_set_times.layout(attrs, this.config) : "rows";
  }

  /** One row for one set time: a copy of the chore keyed "<chore>@<time>". */
  _setTimeVirtual(chore, entry, all) {
    const t = entry.time;
    const doneish = entry.state === "done" || entry.state === "pending";
    return Object.assign({}, chore, {
      id: `${chore.id}@${t.id}`,
      _baseId: chore.id,
      _setTime: t,
      _setTimeState: entry.state,
      _setTimeEntry: entry,
      _setTimeAll: all,
      _setTimeIndex: all.indexOf(entry),
      name: chore.name,
      points: Number(t.points) || 0,
      effective_points: undefined,
      daily_limit: 1,
      time_category: this._setTimePeriodId(t),
      _isLockedPreview: entry.state === "later" && !doneish,
      _isTimeElapsed: entry.state === "missed",
      _setTimeLocked: entry.state === "later" || entry.state === "missed",
      // The mandatory warning is for a time still owed or already missed;
      // a done or pending time looks done, one to come looks like any other.
      mandatory: !!chore.mandatory && (entry.state === "now" || entry.state === "missed"),
    });
  }

  _expandSetTimeChores(chores, child) {
    const helper = window.__taskmate_set_times;
    if (!helper || !chores.some(c => Array.isArray(c.times) && c.times.length)) return chores;
    const layout = this._setTimeLayout();
    const category = this._effectiveTimeCategory();
    const elapsedHide = (this.config.elapsed_time_mode || "dim") === "hide";
    const out = [];
    for (const chore of chores) {
      if (!(Array.isArray(chore.times) && chore.times.length)) { out.push(chore); continue; }
      const entries = helper.states(chore, child.id, this.hass);
      if (layout === "pills") {
        const focus = helper.focus(entries);
        if (focus) out.push(this._setTimeVirtual(chore, focus, entries));
        continue;
      }
      for (const entry of entries) {
        const v = this._setTimeVirtual(chore, entry, entries);
        if (elapsedHide && entry.state === "missed") continue;
        if (category && category !== "all" && v.time_category !== category && v.time_category !== "anytime"
            && entry.state !== "now") continue;
        out.push(v);
      }
    }
    return out;
  }

  /** "Lunch · open until 13:30" (rows) or the pill strip (pills). Called from
   *  the classic row AND _designChoreMeta, so every design shows it. */
  _renderSetTimeInfo(chore, child, cls) {
    if (!chore || !chore._setTime) return "";
    const entry = chore._setTimeEntry;
    const all = chore._setTimeAll || [entry];
    const stateText = (e) => e.state === "now"
      ? this._t("child.set_time_open_until", { time: __tmClock(this.hass, e.closes) })
      : e.state === "later" ? this._t("child.set_time_opens", { time: __tmClock(this.hass, e.opens) })
      : e.state === "missed" ? this._t("child.set_time_missed")
      : e.state === "pending" ? this._t("child.set_time_waiting")
      : this._t("child.set_time_done");
    if (this._setTimeLayout() === "pills") {
      const doneCount = all.filter(e => e.state === "done" || e.state === "pending").length;
      return html`<div class="tm-st-pills ${cls || ""}" role="group" aria-label="${chore.name}">
        <span class="tm-st-count">${_ltrNums(this._t("child.set_time_count", { done: doneCount, total: __tmNum(this.hass, all.length) }))}</span>
        ${all.map(e => html`<button type="button"
            class="tm-st-pill st-${e.state}"
            title="${e.time.name || __tmClock(this.hass, e.opens)} · ${stateText(e)}"
            ?disabled=${e.state === "later" || e.state === "missed"}
            @click=${(ev) => { ev.stopPropagation(); this._handleSetTimePill(chore, child, e); }}>
          <span class="tm-st-dot">${e.state === "done" ? "✓" : e.state === "pending" ? "…" : e.state === "missed" ? "✕" : ""}</span>
          ${e.time.name || __tmClock(this.hass, e.opens)}
          ${e.state === "later" ? html`<small>${__tmClock(this.hass, e.opens)}</small>` : e.state === "now" ? html`<small>${this._t("child.set_time_now")}</small>` : ""}
        </button>`)}
      </div>`;
    }
    return html`<div class="tm-st-line ${cls || ""}">
      <span class="tm-st-name">🕑 ${entry.time.name || __tmClock(this.hass, entry.opens)}</span>
      <span class="tm-st-of">${_ltrNums(this._t("child.set_time_of", { n: chore._setTimeIndex + 1, total: __tmNum(this.hass, all.length) }))}</span>
      <span class="tm-st-state st-${entry.state}">${stateText(entry)}</span>
    </div>`;
  }

  /** A pill acts on its own time: tick it while open, undo it once ticked. */
  _handleSetTimePill(chore, child, entry) {
    if (entry.state === "later" || entry.state === "missed") return;
    const base = (this._setTimeBase && this._setTimeBase[chore._baseId]) || chore;
    const v = this._setTimeVirtual(base, entry, chore._setTimeAll || [entry]);
    const attrs = (window.__taskmate_attrs && window.__taskmate_attrs(this.hass, this.config.entity))
      || this.hass?.states?.[this.config.entity]?.attributes || {};
    const comps = this._filterCompletionsForToday(attrs.todays_completions || []);
    const { done, completions } = this._isChoreDone(v, child, comps);
    if (done) this._handleUndo(v, child, completions);
    else this._handleComplete(v, child);
  }

  /** Wall-clock parts of `date` in `tz`, as a UTC timestamp (ms). */
  _wallClockMs(date, tz) {
    const parts = Object.fromEntries(
      new Intl.DateTimeFormat("en-US", {
        timeZone: tz, hourCycle: "h23",
        year: "numeric", month: "numeric", day: "numeric",
        hour: "numeric", minute: "numeric", second: "numeric",
      }).formatToParts(date).map(p => [p.type, Number(p.value)])
    );
    return Date.UTC(parts.year, parts.month - 1, parts.day, parts.hour, parts.minute, parts.second);
  }

  _getMidnightCountdown(now = new Date()) {
    // Everything happens in HA's zone (#948): parsing a "YYYY-MM-DDT00:00" string
    // would land on the browser's midnight instead, hours off when they differ.
    const tz = this._getTimezone();
    const wall = this._wallClockMs(now, tz);
    const d = new Date(wall);
    const nextMidnightWall = Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate() + 1);
    // Turn that wall-clock midnight into an instant using HA's UTC offset at
    // midnight itself, so a DST change during the day is counted correctly.
    let tomorrow = nextMidnightWall - (wall - now.getTime());
    tomorrow = nextMidnightWall - (this._wallClockMs(new Date(tomorrow), tz) - tomorrow);
    const diffMs = tomorrow - now.getTime();
    if (diffMs <= 0) return null;

    const totalMins = Math.floor(diffMs / 60000);
    const hours = Math.floor(totalMins / 60);
    const mins = totalMins % 60;

    const soon = totalMins <= 60; // less than 1 hour
    let label;
    if (hours > 0) {
      label = this._t('child.chores_reset_hours_mins', { hours, mins });
    } else if (mins > 0) {
      label = this._t('child.chores_reset_mins', { mins });
    } else {
      label = this._t('child.chores_resetting_soon');
    }
    return { label, soon };
  }

  _renderEmptyState(allDone = true) {
    // "All Done!" is earned: it shows only when the child finished something
    // today. With nothing ticked, the list was simply empty.
    if (!allDone) {
      return html`
        <div class="empty-state none">
          <ha-icon icon="mdi:weather-sunny"></ha-icon>
          <div class="message">${this._t('child.nothing_to_do')}</div>
          <div class="submessage">${this._t('child.nothing_to_do_sub')}</div>
        </div>
      `;
    }
    return html`
      <div class="empty-state">
        <ha-icon icon="mdi:party-popper"></ha-icon>
        <div class="message">${this._t('child.all_done')}</div>
        <div class="submessage">${this._t('child.no_chores_right_now')}</div>
      </div>
    `;
  }

  /**
   * Combo chain strip ("Combo: 2 of 3 🔥 / One more in 18 min for +5"), from
   * the overview sensor's per-child `combo_chains` block. Nothing when the
   * feature is off, no chain is running or its clock has run out. Called
   * from the classic render AND _renderDesigned, so every design shows it
   * (two-render-paths rule). The minutes are kept fresh by _comboTick.
   */
  _renderCombo(child, mode) {
    const combo = __tmCombo(this._attrsNow(), child && child.id);
    if (!combo) return '';
    this._combo = combo;
    const links = [];
    for (let i = 1; i <= combo.length; i++) {
      links.push(html`<i class="${i <= combo.count ? '' : 'off'}">${__tmNum(this.hass, i)}</i>`);
    }
    return html`
      <div class="tm-combo ${mode === 'tmd' ? 'designed' : ''}" role="status">
        <div class="tm-combo-main">
          <span class="tm-combo-title">${_ltrNums(this._t('child.combo_title', { count: __tmNum(this.hass, combo.count), length: __tmNum(this.hass, combo.length) }))} 🔥</span>
          <span class="tm-combo-hint">${this._comboHint(combo, combo.minsLeft)}</span>
        </div>
        <div class="tm-combo-links" aria-hidden="true">${links}</div>
      </div>`;
  }

  /** "One more in 18 min for +5": the plural form follows the language. */
  _comboHint(combo, minsLeft) {
    const more = combo.length - combo.count;
    const lang = this.hass?.language === 'pt' ? 'pt-PT' : this.hass?.language || 'en';
    let one;
    try { one = new Intl.PluralRules(lang).select(more) === 'one'; } catch (_e) { one = more === 1; }
    return _ltrNums(this._t(one ? 'child.combo_hint_one' : 'child.combo_hint', {
      count: __tmNum(this.hass, more), mins: __tmNum(this.hass, minsLeft), points: __tmNum(this.hass, combo.bonus),
    }));
  }

  /**
   * Keep the strip's minutes right without rendering the card: every few
   * seconds, rewrite the hint's own text node when the minute has changed.
   * When the clock runs out, one render takes the strip away (and with it
   * this timer, in updated()).
   */
  _comboTick() {
    const combo = this._combo;
    if (!combo) return;
    const now = Date.now();
    if (now >= combo.endsMs) { this.requestUpdate(); return; }
    const hint = this.shadowRoot && this.shadowRoot.querySelector('.tm-combo-hint');
    if (!hint) return;
    const text = this._comboHint(combo, Math.ceil((combo.endsMs - now) / 60000));
    const node = Array.from(hint.childNodes).find((n) => n.nodeType === 3);
    if (!node) { this.requestUpdate(); return; }
    if (node.data !== text) node.data = text;
  }

  /**
   * Early-bird bonus tag ("🐦 +3 before 08:00"): shown while the bonus can
   * still be had, so until its time passes on Home Assistant's clock and not
   * once the child has ticked the chore today. In the last hour it also says
   * how long is left. Called from the classic row AND _designChoreMeta, so
   * every design shows it (two-render-paths rule).
   */
  _renderEarlyBirdTag(chore, cls) {
    const bird = __tmEarlyBird(this.hass, chore);
    if (!bird) return '';
    const text = this._t('child.early_bird_tag', { points: __tmNum(this.hass, bird.points), time: __tmClock(this.hass, bird.time) });
    const left = bird.minsLeft <= 60 ? ` · ${this._t('child.deadline_minutes', { mins: bird.minsLeft })}` : '';
    return html`<span class="${cls} tm-early-bird">🐦 ${_ltrNums(text + left)}</span>`;
  }

  /**
   * Green bonus tag ("🌱 +4 now"): shown only while the family's green source
   * says green (the chores sensor's green_now flag), on a chore with a green
   * bonus the child has not ticked yet today. Called from the classic row AND
   * _designChoreMeta, like the early-bird tag.
   */
  _renderGreenBonusTag(chore, cls) {
    const points = __tmGreenBonus(this._attrsNow(), chore);
    if (!points) return '';
    const n = __tmNum(this.hass, points);
    return html`<span class="${cls} tm-green-bonus" title="${this._t('child.green_bonus_title', { points: n })}">🌱 ${_ltrNums(this._t('child.green_bonus_tag', { points: n }))}</span>`;
  }

  /**
   * Countdown badge for a reactive chore (#674) — "empty the washing machine
   * within 30 minutes". Reads the deadline fresh on every render, so it ticks
   * down with the coordinator's updates. Hidden once the chore is done.
   */
  _renderDeadlineBadge(chore, isCompletedForToday) {
    if (!chore.deadline_at || isCompletedForToday) return '';
    const deadline = new Date(chore.deadline_at);
    if (Number.isNaN(deadline.getTime())) return '';
    const msLeft = deadline.getTime() - Date.now();
    if (msLeft <= 0) return '';

    const minsLeft = Math.ceil(msLeft / 60000);
    const label = minsLeft >= 60
      ? this._t('child.deadline_hours', { hours: Math.floor(minsLeft / 60), mins: minsLeft % 60 })
      : this._t('child.deadline_minutes', { mins: minsLeft });
    // Under five minutes is the point at which it's worth shouting about.
    const urgent = minsLeft <= 5;
    const bonus = chore.speed_bonus_points || 0;

    return html`
      <span class="deadline-badge ${urgent ? 'deadline-urgent' : ''}"
            title="${this._t('child.deadline_title')}">
        ⏱ ${label}${bonus ? html` <span class="deadline-bonus">+${__tmNum(this.hass, bonus)}</span>` : ''}
      </span>
    `;
  }

  /**
   * Chore roulette (#677) — an opt-in nudge for the child who has stalled.
   * Only renders when the parent enabled it in settings AND the card opts in,
   * so an existing dashboard never sprouts a new button unasked.
   */
  _renderRoulette(child, childChores, pointsIcon) {
    if (this.config.show_roulette !== true) return '';
    const roulette = child.roulette;
    if (!roulette) return '';  // switched off in settings

    const picked = roulette.chore_id
      ? childChores.find(c => String(c.id) === String(roulette.chore_id))
      : null;
    const spinsLeft = roulette.spins_left ?? 0;
    const multiplier = roulette.multiplier || 2;
    const spinning = this._spinning === child.id;

    return html`
      <div class="roulette">
        ${picked ? html`
          <div class="roulette-result">
            <span class="roulette-mult">×${multiplier}</span>
            <span class="roulette-name">${picked.name}</span>
            <span class="roulette-worth">
              <ha-icon icon="${pointsIcon}"></ha-icon>
              ${Math.round((picked.effective_points ?? picked.points ?? 0) * multiplier)}
            </span>
          </div>
        ` : ''}
        ${spinsLeft > 0 ? html`
          <button class="roulette-btn ${spinning ? 'is-spinning' : ''}"
                  ?disabled=${spinning || childChores.length === 0}
                  @click=${() => this._spinRoulette(child)}>
            <ha-icon icon="mdi:dice-multiple"></ha-icon>
            ${picked
              ? this._t('child.roulette_respin', { count: spinsLeft })
              : this._t('child.roulette_spin', { multiplier })}
          </button>
        ` : html`
          <div class="roulette-spent">${this._t('child.roulette_no_spins')}</div>
        `}
      </div>
    `;
  }

  async _spinRoulette(child) {
    if (this._spinning) return;
    this._spinning = child.id;
    this.requestUpdate();
    try {
      await this.hass.callService('taskmate', 'spin_roulette', { child_id: child.id });
    } catch (err) {
      // "No spins left" / "Nothing left to spin for" arrive here as
      // ServiceValidationError — show them rather than failing silently.
      this.dispatchEvent(new CustomEvent('hass-notification', {
        detail: { message: this._errText(err) || String(err) }, bubbles: true, composed: true,
      }));
    } finally {
      this._spinning = null;
      this.requestUpdate();
    }
  }

  /**
   * Pre-reader mode (#683): a picture-only tile for children who can't read
   * yet. No chore name, no numbers — a big icon, a row of stars for the
   * points, and a huge tick when it's done.
   *
   * `pre_reader_points` (#795) swaps the stars for the value itself, for
   * families whose children can already read a number and who found the
   * rounded star count contradicted the balance on the rest of the dashboard.
   */
  _renderPreReaderTile(chore, child, pointsIcon, todaysCompletions = []) {
    const { isDone, childCompletionsToday } = this._preReaderDone(chore, child, todaysCompletions);
    const isAwaiting = isDone && this._isAwaitingApproval(chore, child, childCompletionsToday);
    const isLoading = this._loading[chore.id];
    // The same locks the classic row refuses a tap for — a recurring chore in
    // its cooldown, a later period, a missed window, a sibling's first-come
    // claim, a filled weekly quota, a prerequisite, a set time that isn't
    // open. The tile used to read a flag nothing ever set, so a chore in its
    // cooldown stayed tappable here (#771).
    const locks = this._choreLocks(chore, isDone);
    const available = !locks.locked;
    // The tile is a picture, so its name carries the state the picture shows:
    // done, waiting for a grown-up, or locked and why.
    const awaiting = isDone && this._awaitingForAria(chore, child, childCompletionsToday);
    const lockWhy = available ? "" : this._lockReason(chore, locks);
    const state = awaiting ? this._t('child.awaiting_approval')
      : isDone ? this._t('child.done')
      : available ? ""
      : lockWhy ? `${this._t('child.chore_locked')}. ${lockWhy}` : this._t('child.chore_locked');
    const tileLabel = state ? `${chore.name}, ${state}` : chore.name;

    // Stars, not digits: a 4-year-old can count pictures, not read "+3".
    // The count is deliberately lossy — it rounds and clamps to 1..5 — which
    // is why showing the number instead is opt-in rather than a second row.
    const points = chore.effective_points ?? chore.points ?? 0;
    const stars = Math.max(1, Math.min(5, Math.round(points / 2) || 1));
    const showPoints = this.config.pre_reader_points === true;

    // The same picture order as the designed rows (_choreGlyph): the chore's
    // own picture or icon, then the keyword guess, and only then the
    // time-of-day icon. Going straight to time of day drew "Bins" and
    // "Plants" as two identical clocks.
    const v = window.__taskmate_chore_visual(chore);
    const emoji = v.kind === "image" || v.kind === "icon" ? null : this._choreEmojiGuess(chore);
    // Nothing guessable: a real time of day (a sun, a moon) still tells a
    // child something, but the generic "anytime" clock does not, so that one
    // gives way to the same neutral clipboard the designed rows fall back to.
    const periodIcon = this._getTimeCategoryIcon(chore.time_category);
    const fallbackEmoji = !emoji && v.kind !== "image" && v.kind !== "icon"
      && (!periodIcon || periodIcon === "mdi:clock-outline") ? CHORE_EMOJI_FALLBACK : null;
    const icon = (v.kind === "icon" ? v.icon : "") || periodIcon || 'mdi:checkbox-marked-circle-outline';
    const picture = emoji || fallbackEmoji;
    // A tap on a done tile can undo it. Show that as a picture, but only
    // when the tap will actually undo: always for a parent, and for a child
    // only inside their undo window (_handleUndo refuses it otherwise).
    const canUndo = isDone && !isLoading && (this._isParent()
      || this._childCanUndo(this._latestCompletion(childCompletionsToday)));
    // Undo is two taps here: the first only arms it (a big undo arrow over
    // the tile for a few seconds), the second undoes. A child who pats a
    // finished tile again should not lose it to one stray tap.
    const armed = canUndo && this._preUndoArmed === chore.id;

    return html`
      <button
        class="pre-tile ${isDone ? 'done' : ''} ${isAwaiting ? 'awaiting' : ''} ${armed ? 'undo-armed' : ''} ${isLoading ? 'loading' : ''} ${available ? '' : 'locked'} ${this._scanClass(chore)}"
        ?disabled=${isLoading || !available}
        aria-label="${armed ? this._t("child.pre_reader_undo_confirm", { name: chore.name }) : tileLabel}"
        title="${isAwaiting ? `${chore.name}, ${this._t('child.awaiting_approval')}` : chore.name}"
        @click=${() => {
          if (isLoading || !available) return;
          if (!isDone) this._handleComplete(chore, child);
          else if (canUndo && !armed) this._armPreUndo(chore.id);
          else {
            this._disarmPreUndo();
            this._handleUndo(chore, child, childCompletionsToday);
          }
        }}
      >
        <div class="pre-tile-icon">
          ${v.kind === "image"
            ? html`<img src="${v.url}" alt="" loading="lazy">`
            : picture
              ? html`<span class="pre-tile-emoji" aria-hidden="true">${picture}</span>`
              : html`<ha-icon icon="${icon}"></ha-icon>`}
          ${isAwaiting ? html`<span class="pre-tile-wait"><ha-icon icon="mdi:timer-sand"></ha-icon></span>` : ''}
        </div>
        ${isDone && !isAwaiting && !armed ? html`<div class="pre-tile-tick"><ha-icon icon="mdi:check-bold"></ha-icon></div>` : ''}
        ${armed ? html`<div class="pre-tile-undo" aria-hidden="true"><ha-icon class="tm-rtl-flip" icon="mdi:undo-variant"></ha-icon></div>` : ''}
        ${!available
          ? html`<span class="pre-tile-badge lock" aria-hidden="true"><ha-icon icon="mdi:lock"></ha-icon></span>`
          : canUndo && !armed
            ? html`<span class="pre-tile-badge undo" aria-hidden="true"><ha-icon class="tm-rtl-flip" icon="mdi:undo-variant"></ha-icon></span>`
            : ''}
        ${showPoints
          ? html`
            <div class="pre-tile-points">
              <ha-icon icon="${pointsIcon}"></ha-icon>+${__tmNum(this.hass, points)}
            </div>`
          : html`
            <div class="pre-tile-stars">
              ${Array.from({ length: stars }, () => html`<ha-icon icon="mdi:star"></ha-icon>`)}
            </div>`}
        ${this.config.pre_reader_labels === true
          ? html`<div class="pre-tile-label">${chore.name}</div>` : ''}
        ${!isDone && this._teamState(chore, child)
          ? this._renderTeamProgress(this._teamState(chore, child), 'pre-tile-team') : ''}
        ${this._renderStepsTag(chore, child, isDone, 'pre-tile-steps')}
        ${!isDone && this._handoverNote(chore, child) ? html`<div class="pre-tile-handover" aria-hidden="true">📝</div>` : ''}
      </button>
    `;
  }

  /** Whether a pre-reader tile is finished, counted the same way the
   *  standard row does: pending completions hold a place too, and a parent
   *  completing on behalf lands under "__parent__". Shared by the tile and
   *  the header's progress dots so the two can never disagree. */
  _preReaderDone(chore, child, todaysCompletions = []) {
    const childCompletionsToday = todaysCompletions.filter(
      (comp) => comp.chore_id === chore.id
        && (comp.child_id === child.id || this._parentDidItFor(comp, child.id))
        && !comp.bonus_subtask_id
    );
    const isDone = chore.assignment_mode === "first_come"
      ? this._isChoreDone(chore, child, todaysCompletions).done
      : childCompletionsToday.length >= (chore.daily_limit || 1);
    return { isDone, childCompletionsToday };
  }

  /** First tap on a done pre-reader tile: arm the undo for a few seconds.
   *  Only one tile is armed at a time; it disarms itself if not tapped. */
  _armPreUndo(choreId) {
    clearTimeout(this._preUndoTimer);
    this._preUndoArmed = choreId;
    this._preUndoTimer = setTimeout(() => this._disarmPreUndo(), PRE_UNDO_ARM_MS);
    this.requestUpdate();
  }

  _disarmPreUndo() {
    clearTimeout(this._preUndoTimer);
    this._preUndoTimer = null;
    if (this._preUndoArmed == null) return;
    this._preUndoArmed = null;
    this.requestUpdate();
  }

  /** Pre-reader header progress: one dot per chore, filled when it's done.
   *  The words stay in the aria-label for the grown-up's screen reader. */
  _renderPreReaderDots(childChores, child, todaysCompletions, cls = "") {
    if (!childChores.length) return "";
    const done = childChores.map((c) => this._preReaderDone(c, child, todaysCompletions).isDone);
    const n = done.filter(Boolean).length;
    return html`<span class="tm-pre-dots ${cls}" role="img"
      aria-label="${_ltrNums(this._t("child.pre_reader_progress", { done: __tmNum(this.hass, n), total: __tmNum(this.hass, done.length) }))}">${
      done.map((d) => html`<i class="${d ? "on" : ""}"></i>`)}</span>`;
  }

  /** Choice sets (#1259): split a list into each set's members and the rest.
   *  `choreOf` reads the chore from an item (a chore, or a designed row).
   *  Member chores appear only inside their set, never twice. Sets with no
   *  member in this list are left out. */
  _choiceSetSplit(child, items, choreOf = (x) => x) {
    const sets = (child && Array.isArray(child.choice_sets)) ? child.choice_sets : [];
    if (!sets.length) return { groups: [], rest: items };
    const owner = new Map();
    sets.forEach((s) => (s.chore_ids || []).forEach((id) => { if (!owner.has(id)) owner.set(id, s.set_id); }));
    const bySet = new Map();
    const rest = [];
    items.forEach((it) => {
      const sid = owner.get((choreOf(it) || {}).id);
      if (!sid) { rest.push(it); return; }
      if (!bySet.has(sid)) bySet.set(sid, []);
      bySet.get(sid).push(it);
    });
    const groups = sets.filter((s) => bySet.has(s.set_id)).map((s) => ({ set: s, items: bySet.get(s.set_id) }));
    return { groups, rest };
  }

  /** One set's head: name, "Pick at least N", dots and "x of N".
   *  Pre-reader mode keeps the dots only (the words go to the aria-label). */
  _renderChoiceSetHead(set) {
    const min = Math.max(0, Number(set.min) || 0);
    const done = Math.max(0, Number(set.done) || 0);
    const met = min > 0 && set.fulfilled === true;
    const pre = this.config.pre_reader === true;
    const sub = min === 0
      ? this._t("child.choice_set_optional")
      : met ? this._t("child.choice_set_done")
      : this._t("child.choice_set_pick", { count: __tmNum(this.hass, min) });
    const progress = _ltrNums(this._t("child.choice_set_progress", { done: __tmNum(this.hass, Math.min(done, min)), min: __tmNum(this.hass, min) }));
    const dots = min > 0 ? html`<span class="tm-pre-dots" role="img" aria-label="${progress}">${
      Array.from({ length: min }, (_, i) => html`<i class="${i < done ? "on" : ""}"></i>`)}</span>` : "";
    return html`<div class="tm-cs-head" aria-label="${pre ? `${set.name}: ${sub}` : ""}">
      <ha-icon icon="${met ? "mdi:check-circle" : (set.icon || "mdi:hand-heart-outline")}"></ha-icon>
      <div class="tm-cs-text">
        ${pre ? "" : html`<div class="tm-cs-name">${set.name}</div><div class="tm-cs-sub">${sub}</div>`}
      </div>
      ${min > 0 ? html`<div class="tm-cs-count">${dots}${pre ? "" : html`<div class="tm-cs-sub">${progress}</div>`}</div>` : ""}
    </div>`;
  }

  /** Every set group then the other chores, each list drawn by `renderItems`.
   *  The "Other chores" line shows only when a set came first. */
  /** Rows in the order they are drawn: practising first (#1262), then each
   *  choice set's chores (#1259), then the rest. Numbers follow this order so
   *  no two visible rows share one. */
  _displayOrder(child, prac, rest, choreOf = (x) => x) {
    const { groups, rest: loose } = this._choiceSetSplit(child, rest, choreOf);
    return [...prac, ...groups.flatMap((g) => g.items), ...loose];
  }

  _renderChoiceSetGroups(child, items, renderItems, choreOf = (x) => x) {
    const { groups, rest } = this._choiceSetSplit(child, items, choreOf);
    if (!groups.length) return renderItems(items);
    const pre = this.config.pre_reader === true;
    return html`
      ${groups.map((g) => html`<div class="tm-cs ${g.set.min > 0 && g.set.fulfilled === true ? "met" : ""}" data-set="${g.set.set_id}">
        ${this._renderChoiceSetHead(g.set)}
        <div class="tm-cs-group">${renderItems(g.items)}</div>
      </div>`)}
      ${rest.length ? html`${pre ? "" : html`<div class="tm-cs-other">${this._t("child.choice_set_other_chores")}</div>`}${renderItems(rest)}` : ""}`;
  }

  /** The coloured badge at the head of a chore row.
   *
   * A chore's picture takes the digit's place when one is set (#745) — the
   * number is only positional, whereas the icon is what a child actually
   * recognises. Chores with no picture keep their number, which is every
   * chore that predates the field. Shared by the standard and timed rows so
   * a picture can't work on one and be invisible on the other.
   */
  _choreNumberBadge(chore, colorClass, choreNumber) {
    const v = window.__taskmate_chore_visual(chore);
    return html`
      <div class="chore-number-badge ${colorClass}">
        ${v.kind === "image"
          ? html`<img class="chore-badge-img" src="${v.url}" alt="" loading="lazy">`
          : v.kind === "icon"
            ? html`<ha-icon icon="${v.icon}"></ha-icon>`
            : choreNumber}
      </div>`;
  }

  /**
   * Every reason a chore row refuses a tap right now, as the classic row has
   * always applied them. The single source for the classic row, the designed
   * rows (playroom/console/cleanpro/accessible/graphite) and the pre-reader
   * tiles, so a chore that is locked on one is locked on all of them —
   * re-deriving the rules per path is how the designed Done button stayed
   * live before a chore's period, after its window and on a day it isn't due
   * (#771). `done` is whether the chore is already finished for today: most
   * locks lift then, so the undo stays reachable. `locked` is the OR of all.
   */
  _choreLocks(chore, done) {
    // Not due today, under due_days_mode "dim" (hide filters it upstream;
    // "show" leaves the row live on purpose).
    const notDueToday = !!(chore._hasDueDays && !chore._isDueToday) && this.config.due_days_mode === 'dim';
    // The tap is refused whenever the chore is locked: async_complete_chore
    // no-ops a recurring chore inside its window, so a clickable row under
    // `show` would just swallow the tap (#805). Only the dim STYLING is
    // mode-gated. Same split dependency_mode uses.
    const recurrenceLocked = !!chore._isRecurrenceLocked && !done;
    // First-come chore claimed by a sibling today (first_come_claimed_mode
    // dim/show — hide is filtered upstream). Never true on the winner's own
    // row: _isFirstComeLocked is only set for the other pool members.
    const firstComeLocked = !!chore._isFirstComeLocked && !done;
    // Weekly quota filled (#883). Dimmed and non-interactive: the backend
    // would refuse the completion, so a live row would just swallow the tap.
    const weeklyDone = !!chore._weeklyTargetMet && !done;
    // Elapsed: only dim incomplete chores — completed ones keep their green "done" style
    const elapsedTimeMode = this.config.elapsed_time_mode || 'dim';
    const timeElapsed = !!chore._isTimeElapsed && !done && elapsedTimeMode === 'dim';
    // A later period's chore shown as a preview: not claimable until it opens.
    const isLockedPreview = !!chore._isLockedPreview && !done;
    // Under dim/show the blocked chore is still on screen, so the tap has to be
    // refused here — the backend would reject the completion anyway (#793).
    const depBlocked = !!chore._isDependencyBlocked && !done;
    // Set times: a time that hasn't opened or has closed can't be ticked,
    // whatever the elapsed/preview modes say (the backend refuses it).
    const setTimeLocked = !!chore._setTimeLocked && !done;
    const locked = notDueToday || recurrenceLocked || firstComeLocked || weeklyDone
      || timeElapsed || isLockedPreview || depBlocked || setTimeLocked;
    return {
      notDueToday, recurrenceLocked, firstComeLocked, weeklyDone,
      timeElapsed, isLockedPreview, depBlocked, setTimeLocked, locked,
    };
  }

  _renderChoreCard(chore, child, pointsIcon, todaysCompletions = [], choreIndex = 0) {
    const isLoading = this._loading[chore.id];
    const isCelebrating = this._celebrating === chore.id;

    // Check how many times this chore was completed today by this child
    // Both pending (awaiting approval) AND approved completions count toward the daily limit.
    // Exception: async_parent_complete_chore's child_id="__parent__" dismisses a
    // first_come chore for the whole pool with zero points and no winner — it must
    // not read as THIS child's own done state (green row + live undo chip) for
    // anyone, or every sibling gets a completed chip for a chore none of them did.
    // It should fall through to the locked/dimmed row instead (chore._isFirstComeLocked
    // below). Every other assignment mode keeps the existing __parent__-counts-for-
    // everyone behavior, which is intentional there.
    const isFirstCome = chore.assignment_mode === "first_come";
    const childCompletionsToday = todaysCompletions.filter(
      (comp) => comp.chore_id === chore.id && (comp.child_id === child.id || (!isFirstCome && this._parentDidItFor(comp, child.id))) && !comp.bonus_subtask_id
    );
    let completionsToday = childCompletionsToday.length;
    const dailyLimit = this._effectiveDailyLimit(chore, child, completionsToday);

    // Check for optimistic completions (chores just completed but not yet confirmed by HA)
    const optimisticKey = `${chore.id}_${child.id}`;
    const optimisticData = this._optimisticCompletions && this._optimisticCompletions[optimisticKey];
    const hasOptimisticCompletion = !!optimisticData;

    // If we have an optimistic completion, always count it toward the limit
    // This is defensive - we'd rather show "completed" incorrectly than allow double-completions
    // The optimistic completion will be cleaned up once we verify the server state reflects it
    if (hasOptimisticCompletion) {

      // Get timestamps from actual completions for this chore/child today
      const actualTimestamps = childCompletionsToday.map(comp =>
        comp.completed_at ? new Date(comp.completed_at).getTime() : 0
      );

      // Count how many of our optimistic completions are NOT yet reflected in the data
      // An optimistic completion is "reflected" if there's an actual completion within 2 seconds of it
      const optimisticTimestamps = optimisticData.timestamps || [optimisticData.timestamp || Date.now()];
      let unreflectedOptimistic = 0;
      for (const optTs of optimisticTimestamps) {
        const isReflected = actualTimestamps.some(actTs => Math.abs(actTs - optTs) < 2000);
        if (!isReflected) {
          unreflectedOptimistic += 1;
        }
      }

      completionsToday += unreflectedOptimistic;
    }

    // first_come (#1159): the pool shares the limit, so the "(n/N)" counter and
    // the done state follow the shared count — see _firstComeDone.
    const sharedToday = isFirstCome ? this._firstComeSharedCount(chore, child, todaysCompletions) : 0;
    const isCompletedForToday = isFirstCome
      ? this._firstComeDone(chore, child, completionsToday, sharedToday)
      : completionsToday >= dailyLimit;
    // Done, but a parent still has to check it: the row says so instead of
    // looking exactly like a paid one. Undo works the same either way.
    const isAwaiting = isCompletedForToday && this._isAwaitingApproval(chore, child, childCompletionsToday);
    const questStep = this._questStepOf(chore, child);

    // Chore number (1-indexed for display) and color class (cycle through 8 colors)
    const choreNumber = choreIndex + 1;
    const colorClass = `color-${choreIndex % 8}`;

    // Click handler for the entire row
    // Why the row can't be ticked now — shared with every other render path
    // (designed rows, pre-reader tiles) so they all refuse the same taps.
    const locks = this._choreLocks(chore, isCompletedForToday);
    const {
      notDueToday, recurrenceLocked, firstComeLocked, weeklyDone,
      timeElapsed, isLockedPreview, depBlocked, setTimeLocked,
    } = locks;
    const recurrenceDoneMode = this.config.recurrence_done_mode || 'dim';
    const notAvailableRecurrence = recurrenceLocked && recurrenceDoneMode === 'dim';
    const firstComeClaimedMode = this.config.first_come_claimed_mode || 'hide';
    const notAvailableFirstCome = firstComeLocked && firstComeClaimedMode === 'dim';
    // Only `dim` greys a blocked chore out; `show` is meant to look untouched.
    const depDimmed = depBlocked && (this.config.dependency_mode || 'hide') === 'dim';
    const periodStartHour = isLockedPreview
      ? (this._getPeriodHours(chore.time_category)?.[0] ?? null)
      : null;
    const lockedUntilLabel = chore._setTime && isLockedPreview
      ? this._t('child.chore_locked_until', { time: __tmClock(this.hass, chore._setTime.start) })
      : isLockedPreview && periodStartHour !== null
      ? this._t('child.chore_locked_until', { time: __tmClock(this.hass, `${String(Math.floor(periodStartHour)).padStart(2, '0')}:${String(Math.round((periodStartHour % 1) * 60)).padStart(2, '0')}`) })
      : '';
    const handleRowClick = () => {
      if (isLoading) return;
      if (setTimeLocked) return;
      if (notDueToday) return;  // Dim mode — not interactive
      if (recurrenceLocked) return;  // Recurrence window not open — not interactive
      if (isLockedPreview) return;  // Next-period preview — not yet claimable
      if (depBlocked) return;  // Prerequisite chore not approved yet
      if (timeElapsed) return;  // Time period passed — not interactive
      if (firstComeLocked) return;  // Claimed by another child today — not interactive
      if (weeklyDone) return;  // Weekly target already met — nothing owed until Monday
      if (isCompletedForToday) {
        this._handleUndo(chore, child, childCompletionsToday);
      } else {
        this._handleComplete(chore, child);
      }
    };
    const isInteractive = !(isLoading || notDueToday || recurrenceLocked || isLockedPreview || depBlocked || timeElapsed || firstComeLocked || weeklyDone || setTimeLocked);
    // Why a locked row can't be ticked. The row's own labels already say it
    // for a prerequisite, a cooldown, a sibling's claim and a set time; the
    // rest only ever lived in title=, which touch and screen readers miss.
    const lockText = locks.locked ? this._lockReason(chore, locks) : '';
    const showLockText = lockText && (isLockedPreview || notDueToday || timeElapsed || weeklyDone);
    // The row is one big button, so its name carries the state too —
    // including a tick a grown-up still has to check.
    const awaitingAria = isCompletedForToday && this._awaitingForAria(chore, child, childCompletionsToday);
    const rowLabel = [
      awaitingAria ? `${chore.name}, ${this._t('child.awaiting_approval')}` : chore.name,
      chore.mandatory ? this._t('child.mandatory') : '',
      isCompletedForToday ? (awaitingAria ? '' : this._t('child.done')) : lockText,
    ].filter(Boolean).join('. ');
    const handleRowKeyDown = (e) => {
      if (e.key === 'Enter' || e.key === ' ') {
        e.preventDefault();
        handleRowClick();
      }
    };

    const team = isCompletedForToday ? null : this._teamState(chore, child);
    const titleText = isLockedPreview
      ? (lockedUntilLabel || this._t('child.chore_locked_until_generic'))
      : depBlocked
        ? this._t('child.blocked_by_dependency', { chores: (chore._dependencyNames || []).join(', ') })
      : notDueToday
        ? this._t('child.not_scheduled_for_today')
        : setTimeLocked && chore._setTimeState === 'missed'
          ? this._t('child.set_time_missed')
        : timeElapsed
          ? this._timeElapsedReason(chore)
          : firstComeLocked
            ? (chore._firstComeCompletedByName
                ? this._t('child.claimed_by_another', { name: chore._firstComeCompletedByName })
                : this._t('child.claimed_by_another_generic'))
          : weeklyDone
            ? this._t('child.weekly_target_done')
          // A recurring chore still in its cooldown is refused like every
          // other lock, so its tooltip must not invite a tap (#771).
          : recurrenceLocked
            ? (chore._recurrenceNextOpen
              ? this._t('child.recurrence_back_on', { day: this._dayLabel(chore._recurrenceNextOpen) })
              : this._t('child.recurrence_locked'))
          : setTimeLocked
            ? (chore._setTimeEntry && chore._setTimeEntry.opens
                ? this._t('child.set_time_opens', { time: __tmClock(this.hass, chore._setTimeEntry.opens) })
                : '')
          : isCompletedForToday
            ? this._t('child.tap_to_undo')
          : team
            ? this._t(team.mine ? 'child.team_tap_to_leave' : 'child.team_tap_to_join')
            : this._t('child.tap_to_complete');

    return html`
      <div
        class="chore-card ${chore._setTime ? `tm-set-time st-row-${chore._setTimeState}` : ""} ${setTimeLocked && chore._setTimeState === 'missed' ? "time-elapsed" : ""} ${chore.mandatory ? "mandatory" : ""} ${isLoading ? "loading" : ""} ${isCelebrating ? "celebrating" : ""} ${isCompletedForToday ? "completed" : ""} ${isAwaiting ? "awaiting" : ""} ${notDueToday ? "not-due-today" : ""} ${notAvailableRecurrence || weeklyDone ? "recurrence-unavailable" : ""} ${notAvailableFirstCome ? "first-come-unavailable" : ""} ${timeElapsed ? "time-elapsed" : ""} ${isLockedPreview ? "chore-locked" : ""} ${depDimmed ? "dependency-blocked" : ""} ${this._inspectionRowClass(chore, child)} ${this._scanClass(chore)}"
        role="button"
        tabindex="${isInteractive ? '0' : '-1'}"
        aria-disabled="${isInteractive ? 'false' : 'true'}"
        aria-label="${rowLabel}"
        @click="${handleRowClick}"
        @keydown="${handleRowKeyDown}"
        title="${titleText}"
      >
        <div class="chore-info">
          <div class="chore-number-wrapper">
            ${this._choreNumberBadge(chore, colorClass, choreNumber)}
          </div>
          <div class="chore-details">
            <div class="chore-name">${chore.name}</div>
            ${chore.mandatory || (chore.auction && chore.auction.child_id) || this._trainingOf(chore, child) ? html`<div class="chore-badges">${chore.mandatory ? html`<span class="mandatory-badge">⚠ ${this._t('child.mandatory')}</span>` : ''}${this._renderTrainingTag(chore, child, 'training-badge')}${chore.auction && chore.auction.child_id ? html`<span class="auction-badge">🔨 ${this._t('child.won_at_auction')}</span>` : ''}</div>` : ''}
            ${this._renderTrainingHelp(chore, child, isCompletedForToday)}
            ${isAwaiting ? html`
              <div class="awaiting-label">
                <ha-icon icon="mdi:timer-sand"></ha-icon>
                ${this._t('child.awaiting_approval')}
              </div>
            ` : ''}
            ${this._renderDeadlineBadge(chore, isCompletedForToday)}
            ${!isCompletedForToday && isInteractive && completionsToday === 0 ? this._renderEarlyBirdTag(chore, 'early-bird-badge') : ''}
            ${!isCompletedForToday && isInteractive && completionsToday === 0 ? this._renderGreenBonusTag(chore, 'green-bonus-badge') : ''}
            ${this._renderSetTimeInfo(chore, child, 'classic')}
            ${isCompletedForToday ? '' : this._renderRejectNote(chore, child, 'tm-reject-note')}
            ${isCompletedForToday ? '' : this._renderHandoverNote(chore, child)}
            ${this._renderInspectionTag(chore, child)}
            ${isCompletedForToday ? '' : this._renderInspectionNote(chore, child, 'tm-insp-note')}
            ${chore.difficulty ? html`<span class="difficulty-badge difficulty-${chore.difficulty}">${this._t('child.difficulty_' + chore.difficulty) || chore.difficulty}</span>` : ''}
            ${this.config.show_description && chore.description ? html`
              <div class="chore-description">${chore.description}</div>
            ` : ''}
            ${!isCompletedForToday && questStep ? html`
              <div class="quest-step-label">
                <ha-icon icon="mdi:map-marker-path"></ha-icon>
                ${_ltrNums(this._t('child.quest_step_tag', { step: __tmNum(this.hass, questStep.step), total: __tmNum(this.hass, questStep.total) }))}
              </div>
            ` : ''}
            ${depBlocked && (chore._dependencyNames || []).length ? html`
              <div class="dependency-label">
                <ha-icon icon="mdi:lock-outline"></ha-icon>
                ${this._t('child.blocked_by_dependency', { chores: chore._dependencyNames.join(', ') })}
              </div>
            ` : ''}
            ${chore._isRecurrenceLocked ? html`
              <div class="recurrence-label">
                <ha-icon icon="mdi:clock-outline"></ha-icon>
                ${this._recurrenceLabel(chore)}
              </div>
            ` : ''}
            ${firstComeLocked ? html`
              <div class="first-come-label">
                <ha-icon icon="mdi:check-circle-outline"></ha-icon>
                ${chore._firstComeCompletedByName
                  ? this._t('child.claimed_by_another', { name: chore._firstComeCompletedByName })
                  : this._t('child.claimed_by_another_generic')}
              </div>
            ` : ''}
            ${showLockText ? html`
              <div class="recurrence-label tm-lock-reason">
                <ha-icon icon="mdi:lock-outline"></ha-icon>
                ${lockText}
              </div>
            ` : ''}
            <div class="chore-points">
              <ha-icon icon="${pointsIcon}"></ha-icon>
              ${isCompletedForToday ? html`+${__tmNum(this.hass, chore.effective_points ?? chore.points)}` : chore.open_ended ? this._t('child.open_ended_points') : this._boostedPoints(chore, child)}
              ${isFirstCome && (chore.daily_limit || 1) > 1
                ? html`<span class="tm-pts-count">(${Math.min(sharedToday, chore.daily_limit)}/${chore.daily_limit})</span>`
                : dailyLimit > 1 ? html`<span class="tm-pts-count">(${completionsToday}/${dailyLimit})</span>` : ''}
              ${chore._weeklyTarget > 0 ? html`<span class="tm-pts-count">${this._t('child.weekly_target_progress', { done: chore._weeklyProgress, target: __tmNum(this.hass, chore._weeklyTarget) })}</span>` : ''}
            </div>
            ${chore.require_photo && !isCompletedForToday ? html`
              <div class="recurrence-label">
                <span class="photo-badge">📷 ${this._t('child.photo_needed')}</span>
              </div>
            ` : ''}
            ${chore.open_ended && !isCompletedForToday ? html`
              <div class="recurrence-label">
                <span class="photo-badge">✍️ ${this._t('child.open_ended_tag')}</span>
              </div>
            ` : ''}
            ${(() => {
              const streak = this._choreStreakTag(chore, child, 'photo-badge');
              return streak ? html`<div class="tm-tag-wrap">${streak}</div>` : '';
            })()}
            ${(chore.estimated_minutes || chore.quantity_unit) && !isCompletedForToday ? html`
              <div class="tm-tag-wrap">${this._choreExtraTags(chore, false, 'photo-badge')}</div>
            ` : ''}
            ${team ? html`<div>${this._renderTeamProgress(team, 'team-label')}</div>` : ''}
            ${this._choreSteps(chore).length && !isCompletedForToday
              ? html`<div class="tm-tag-wrap">${this._renderStepsTag(chore, child, false, 'photo-badge')}</div>` : ''}
          </div>
        </div>
        <div class="chore-checkbox ${team ? 'team' : ''} ${team?.mine ? 'team-joined' : ''}">
          ${isLoading
            ? html`<ha-icon icon="mdi:loading" style="animation: spin 1s linear infinite; color: var(--fun-purple);"></ha-icon>`
            : isLockedPreview
              ? html`<ha-icon icon="mdi:lock-clock" class="chore-lock-icon"></ha-icon>`
              : team
                ? html`<ha-icon icon="${team.mine ? 'mdi:account-multiple-minus' : 'mdi:account-multiple-plus'}"></ha-icon>`
                : html`<ha-icon icon="${isAwaiting ? 'mdi:timer-sand' : 'mdi:check-bold'}"></ha-icon>`}
        </div>
      </div>
      ${this._classicRowActions(chore, child, isCompletedForToday)}
    `;
  }

  /**
   * Whether a locked row is drawn dimmed: the same mode split the standard
   * rows use — recurrence, first-come and dependency locks only dim under
   * their "dim" mode (under "show" they look normal but still refuse the tap);
   * every other lock always dims.
   */
  _lockDimmed(locks) {
    return locks.notDueToday || locks.weeklyDone || locks.timeElapsed || locks.isLockedPreview || locks.setTimeLocked
      || (locks.recurrenceLocked && (this.config.recurrence_done_mode || 'dim') === 'dim')
      || (locks.firstComeLocked && (this.config.first_come_claimed_mode || 'hide') === 'dim')
      || (locks.depBlocked && (this.config.dependency_mode || 'hide') === 'dim');
  }

  /** Why a locked chore can't be started now, in the words the standard rows use. */
  _lockReason(chore, locks) {
    // Stored "17:00" times in HA's time format ("05:00 PM" on a 12-hour
    // profile) once the shared clock helper is loaded (#771).
    const clk = (t) => (window.__taskmate_dates && window.__taskmate_dates.clock ? window.__taskmate_dates.clock(this.hass, t) : t);
    if (locks.isLockedPreview) {
      if (chore._setTime) return this._t('child.chore_locked_until', { time: clk(chore._setTime.start) });
      const start = this._getPeriodHours(chore.time_category)?.[0];
      return start === undefined || start === null
        ? this._t('child.chore_locked_until_generic')
        : this._t('child.chore_locked_until', { time: clk(`${String(Math.floor(start)).padStart(2, '0')}:${String(Math.round((start % 1) * 60)).padStart(2, '0')}`) });
    }
    if (locks.depBlocked) return this._t('child.blocked_by_dependency', { chores: (chore._dependencyNames || []).join(', ') });
    if (locks.notDueToday) return this._t('child.not_scheduled_for_today');
    if (locks.setTimeLocked) {
      return chore._setTimeState === 'missed'
        ? this._t('child.set_time_missed')
        : chore._setTimeEntry && chore._setTimeEntry.opens
          ? this._t('child.set_time_opens', { time: clk(chore._setTimeEntry.opens) })
          : '';
    }
    if (locks.timeElapsed) return this._timeElapsedReason(chore);
    if (locks.firstComeLocked) {
      return chore._firstComeCompletedByName
        ? this._t('child.claimed_by_another', { name: chore._firstComeCompletedByName })
        : this._t('child.claimed_by_another_generic');
    }
    if (locks.weeklyDone) return this._t('child.weekly_target_done');
    // The translated cadence once fix/recurrence-label-i18n is in (#771).
    if (locks.recurrenceLocked) {
      if (this._recurrenceLabel) return this._recurrenceLabel(chore);
      return chore.recurrence ? chore.recurrence.replace(/_/g, ' ') : this._t('child.recurring');
    }
    return '';
  }

  /**
   * Why a past period's chore can't be ticked any more: "Too late for today —
   * closed at 12:00", from the period's end plus any claim allowance (the same
   * window _isChoreInClaimWindow uses). Without a known end, "Too late for today".
   */
  _timeElapsedReason(chore) {
    const hours = this._getPeriodHours(chore?.time_category);
    if (!hours) return this._t('child.time_has_passed');
    const allowance = Math.max(0, parseInt(chore.claim_allowance_minutes, 10) || 0);
    const end = Math.round(hours[1] * 60) + allowance;
    if (!(end > 0 && end < 24 * 60)) return this._t('child.time_has_passed');
    const hhmm = `${String(Math.floor(end / 60)).padStart(2, '0')}:${String(end % 60).padStart(2, '0')}`;
    return this._t('child.time_closed_at', { time: __tmClock(this.hass, hhmm) });
  }

  _renderTimedChoreCard(chore, child, pointsIcon, todaysCompletions, choreIndex) {
    const attrs = (window.__taskmate_attrs && window.__taskmate_attrs(this.hass, this.config.entity))
      || this.hass?.states?.[this.config.entity]?.attributes || {};
    const timedSessions = attrs.active_timed_sessions || [];
    const session = timedSessions.find(s => s.chore_id === chore.id && s.child_id === child.id);
    const state = session ? session.state : 'idle';
    const isLoading = this._loading[`timed_${chore.id}`];

    const colorClass = `color-${choreIndex % 8}`;
    const choreNumber = choreIndex + 1;
    // A blocked timed chore must not be startable under dim/show (#793).
    // Pause/stop stay live so a session already running can still be ended.
    // Start/resume obey every lock the classic row does (#771): cooldown,
    // first-come claim, a later period, a passed window, not due today, a
    // filled weekly target, a prerequisite, a set time that isn't open.
    const timedLocks = this._choreLocks(chore, this._isChoreDone(chore, child, todaysCompletions || []).done);
    const startLocked = timedLocks.locked;
    // A locked chore with no session running is dimmed and says why, as the
    // standard rows do (#771). A running or paused session stays at full
    // strength: Pause / Done are still live on it.
    const lockedIdle = startLocked && state === 'idle';
    const timedDimmed = lockedIdle && this._lockDimmed(timedLocks);
    const lockReason = startLocked ? this._lockReason(chore, timedLocks) : '';

    // Calculate elapsed seconds
    let elapsed = session ? (session.total_seconds_today || 0) : 0;
    if (state === 'running' && session && session.current_segment_start) {
      const startMs = new Date(session.current_segment_start).getTime();
      const nowMs = Date.now();
      elapsed += Math.max(0, Math.floor((nowMs - startMs) / 1000));
    }

    // Calculate earned points
    const rateSeconds = (chore.timed_rate_minutes || 5) * 60;
    const ratePoints = chore.timed_rate_points || 10;
    const earnedPoints = Math.floor(elapsed / rateSeconds) * ratePoints;

    // Format time as MM:SS
    const minutes = Math.floor(elapsed / 60);
    const seconds = elapsed % 60;
    const timeStr = `${String(minutes).padStart(2, '0')}:${String(seconds).padStart(2, '0')}`;

    // Rate display
    const pointsName = attrs.points_name || this._t('common.stars');
    const rateLabel = chore.timed_rate_minutes === 1
      ? `${__tmNum(this.hass, ratePoints)} ${this._t('child.pts_per_min', {pointsName})}`
      : `${__tmNum(this.hass, ratePoints)} ${this._t('child.pts_per_n_min', {count: chore.timed_rate_minutes, pointsName})}`;

    // Daily cap info
    const maxMin = chore.timed_max_daily_minutes || 0;
    const usedMin = Math.floor(elapsed / 60);
    const capPct = maxMin > 0 ? Math.min(100, (elapsed / (maxMin * 60)) * 100) : 0;
    const nearCap = maxMin > 0 && capPct >= 85;

    const handleStart = (e) => {
      if (startLocked) { e.stopPropagation(); return; }
      e.stopPropagation();
      if (isLoading) return;
      this._loading = { ...this._loading, [`timed_${chore.id}`]: true };
      this.hass.callService('taskmate', 'start_timed_task', {
        chore_id: chore.id, child_id: child.id
      }).then(() => {
        this._loading = { ...this._loading, [`timed_${chore.id}`]: false };
      }).catch(() => {
        this._loading = { ...this._loading, [`timed_${chore.id}`]: false };
      });
    };

    const handlePause = (e) => {
      e.stopPropagation();
      if (isLoading) return;
      this._loading = { ...this._loading, [`timed_${chore.id}`]: true };
      this.hass.callService('taskmate', 'pause_timed_task', {
        chore_id: chore.id, child_id: child.id
      }).then(() => {
        this._loading = { ...this._loading, [`timed_${chore.id}`]: false };
      }).catch(() => {
        this._loading = { ...this._loading, [`timed_${chore.id}`]: false };
      });
    };

    const handleStop = (e) => {
      e.stopPropagation();
      if (isLoading) return;
      this._celebrationPoints = earnedPoints;
      this._loading = { ...this._loading, [`timed_${chore.id}`]: true };
      this.hass.callService('taskmate', 'stop_timed_task', {
        chore_id: chore.id, child_id: child.id
      }).then(() => {
        this._loading = { ...this._loading, [`timed_${chore.id}`]: false };
        // Under a minute is a timer opened by mistake: it isn't recorded.
        if (elapsed < 60) { this.requestUpdate(); return; }
        const sound = chore.completion_sound || this.config.default_sound || 'coin';
        this._playSound(sound);
        this._celebrating = chore.id;
        this._spawnConfetti(child.celebration_style);
        this._announceCompleted(chore, earnedPoints, child);
        setTimeout(() => { this._celebrating = null; this._celebrationPoints = null; this.requestUpdate(); }, 2000);
      }).catch(() => {
        this._loading = { ...this._loading, [`timed_${chore.id}`]: false };
      });
    };

    return html`
      <div class="timed-chore-card ${state} ${isLoading ? 'loading' : ''} ${timedDimmed ? 'tm-timed-locked' : ''} ${this._scanClass(chore)}"
        title="${lockReason}">
        <div class="timed-top-row">
          <div class="chore-number-wrapper">
            ${this._choreNumberBadge(chore, colorClass, choreNumber)}
          </div>
          <div class="chore-details">
            <div class="chore-name">${chore.name}</div>
            ${state === 'idle' ? this._renderRejectNote(chore, child, 'tm-reject-note') : ''}
            ${state === 'idle' ? this._renderHandoverNote(chore, child) : ''}
            ${lockReason ? html`<div class="tm-timed-lock-reason">
              <ha-icon icon="${timedLocks.isLockedPreview || timedLocks.setTimeLocked ? 'mdi:lock-clock' : 'mdi:lock-outline'}"></ha-icon>
              ${lockReason}</div>` : ''}
          </div>
          <div class="timed-rate">${rateLabel}</div>
        </div>

        ${state !== 'idle' ? html`
          <div class="timer-display">
            ${state === 'running' ? html`<div class="recording-dot"></div>` : ''}
            ${state === 'paused' ? html`<div class="paused-badge">${this._t('child.paused') || 'PAUSED'}</div>` : ''}
            <div class="timer-counter ${state}">${timeStr}</div>
            <div class="timer-points-live">
              <ha-icon icon="${pointsIcon}"></ha-icon>
              ${__tmNum(this.hass, earnedPoints)}
            </div>
          </div>
        ` : ''}

        <div class="timer-actions">
          ${state === 'idle' ? html`
            <button class="timer-btn start" @click="${handleStart}" ?disabled="${isLoading || startLocked}">
              <span class="btn-icon">&#9654;</span>
              ${this._t('child.start') || 'START'}
            </button>
          ` : ''}
          ${state === 'running' ? html`
            <button class="timer-btn pause" @click="${handlePause}" ?disabled="${isLoading}">
              <span class="btn-icon">&#9208;</span>
              ${this._t('child.pause') || 'PAUSE'}
            </button>
            <button class="timer-btn stop" @click="${handleStop}" ?disabled="${isLoading}">
              <span class="btn-icon">&#9209;</span>
              ${this._t('child.done') || 'DONE'}
            </button>
          ` : ''}
          ${state === 'paused' ? html`
            <button class="timer-btn resume" @click="${handleStart}" ?disabled="${isLoading || startLocked}">
              <span class="btn-icon">&#9654;</span>
              ${this._t('child.resume') || 'RESUME'}
            </button>
            <button class="timer-btn stop" @click="${handleStop}" ?disabled="${isLoading}">
              <span class="btn-icon">&#9209;</span>
              ${this._t('child.done') || 'DONE'}
            </button>
          ` : ''}
        </div>

        ${maxMin > 0 ? html`
          <div class="daily-cap-bar">
            <span class="cap-label ${nearCap ? 'near-cap' : ''}">${_ltrNums(this._t('child.timed_cap_label', {used: usedMin, max: __tmNum(this.hass, maxMin)}))}</span>
            <div class="cap-track">
              <div class="cap-fill ${nearCap ? 'warning' : ''}" style="width: ${capPct}%"></div>
            </div>
          </div>
        ` : ''}
      </div>
    `;
  }

  _renderBonusSubtasks(chore, child, pointsIcon, todaysCompletions) {
    const subtasks = chore.bonus_subtasks;
    if (!subtasks || subtasks.length === 0) return '';

    // Check if parent chore is completed today (including optimistic)
    const parentCompletions = todaysCompletions.filter(
      c => c.chore_id === chore.id && (c.child_id === child.id || this._parentDidItFor(c, child.id)) && !c.bonus_subtask_id
    );
    const optimisticKey = `${chore.id}_${child.id}`;
    const hasOptimistic = this._optimisticCompletions && this._optimisticCompletions[optimisticKey];
    const parentDone = parentCompletions.length > 0 || hasOptimistic;

    if (!parentDone) return '';

    return html`${subtasks.map(subtask => {
      const bonusKey = `${chore.id}_bonus_${subtask.id}_${child.id}`;
      const bonusOptimistic = this._optimisticCompletions && this._optimisticCompletions[bonusKey];
      const bonusDone = todaysCompletions.some(
        c => c.chore_id === chore.id && c.child_id === child.id && c.bonus_subtask_id === subtask.id
      ) || bonusOptimistic;
      const isLoading = this._loading[bonusKey];

      const handleClick = () => {
        if (isLoading) return;
        if (bonusDone) {
          this._handleUndoBonusSubtask(chore, subtask, child, todaysCompletions);
        } else {
          this._handleCompleteBonusSubtask(chore, subtask, child);
        }
      };

      return html`
        <div
          class="chore-card bonus-subtask ${bonusDone ? 'completed' : ''} ${isLoading ? 'loading' : ''}"
          role="button"
          tabindex="0"
          @click="${handleClick}"
          title="${bonusDone ? this._t('child.tap_to_undo') : this._t('child.bonus_tooltip', {name: subtask.name})}"
        >
          <div class="chore-info">
            <div class="chore-number-wrapper">
              <div class="chore-number-badge bonus-badge">
                <ha-icon icon="mdi:star-plus" style="--mdc-icon-size:14px"></ha-icon>
              </div>
            </div>
            <div class="chore-details">
              <div class="chore-name bonus-name">${subtask.name}</div>
              <div class="chore-points">
                <ha-icon icon="${pointsIcon}"></ha-icon>
                +${__tmNum(this.hass, subtask.points)}
                <span class="bonus-label">${this._t('child.bonus_label')}</span>
              </div>
            </div>
          </div>
          <div class="chore-checkbox">
            ${isLoading
              ? html`<ha-icon icon="mdi:loading" style="animation: spin 1s linear infinite; color: var(--fun-purple);"></ha-icon>`
              : html`<ha-icon icon="mdi:check-bold"></ha-icon>`}
          </div>
        </div>
      `;
    })}`;
  }

  async _handleCompleteBonusSubtask(chore, subtask, child) {
    const bonusKey = `${chore.id}_bonus_${subtask.id}_${child.id}`;
    this._loading = { ...this._loading, [bonusKey]: true };
    this.requestUpdate();

    // Optimistic completion
    if (!this._optimisticCompletions) this._optimisticCompletions = {};
    this._optimisticCompletions[bonusKey] = { timestamp: Date.now(), count: 1 };

    try {
      await this.hass.callService("taskmate", "complete_bonus_subtask", {
        chore_id: chore.id,
        bonus_subtask_id: subtask.id,
        child_id: child.id,
      });
      this._playSound(chore.completion_sound || this.config.default_sound || "chime");
    } catch (err) {
      delete this._optimisticCompletions[bonusKey];
    }

    this._loading = { ...this._loading, [bonusKey]: false };
    this.requestUpdate();

    // Clear optimistic after 30s
    setTimeout(() => {
      if (this._optimisticCompletions && this._optimisticCompletions[bonusKey]) {
        delete this._optimisticCompletions[bonusKey];
        this.requestUpdate();
      }
    }, 30000);
  }

  /**
   * Undo a completed bonus sub-task (second click on its checkbox). Each
   * sub-task completion carries its own completion_id, so rejecting it reverses
   * only that sub-task's points — the parent chore stays done. Mirrors the
   * parent-only admin gate and reject_chore path used by _handleUndo.
   */
  async _handleUndoBonusSubtask(chore, subtask, child, todaysCompletions) {
    const bonusKey = `${chore.id}_bonus_${subtask.id}_${child.id}`;
    if (this._loading[bonusKey]) return;

    // Undoing removes already-awarded points, so it is parent-only — short-circuit
    // for non-parents with one friendly message instead of a doomed service call.
    // The one exception is a child's own tick still inside the undo window
    // (#918), which goes through the restricted undo_chore service.
    if (!this._isParent()) {
      const own = (todaysCompletions || []).find(
        c => c.chore_id === chore.id && c.child_id === child.id && c.bonus_subtask_id === subtask.id
      );
      if (this._childCanUndo(own)) {
        await this._childUndo(own, chore, child);
        return;
      }
      this._notifyUndo(this._undoDeniedMessage());
      return;
    }

    const clearOptimistic = () => {
      if (this._optimisticCompletions && this._optimisticCompletions[bonusKey]) {
        const next = { ...this._optimisticCompletions };
        delete next[bonusKey];
        this._optimisticCompletions = next;
      }
    };

    // Find the persisted completion record for this sub-task.
    const completion = (todaysCompletions || []).find(
      c => c.chore_id === chore.id && c.child_id === child.id && c.bonus_subtask_id === subtask.id
    );
    const completionId = completion?.completion_id || completion?.id;

    // Only an optimistic tick and nothing on the server yet — just roll back the
    // optimistic state; there is no completion to reject.
    if (!completionId) {
      clearOptimistic();
      this.requestUpdate();
      return;
    }

    this._loading = { ...this._loading, [bonusKey]: true };
    this.requestUpdate();

    try {
      await this.hass.callService("taskmate", "reject_chore", {
        completion_id: completionId,
      });
      this._playSound(this.config.undo_sound || "undo");
      clearOptimistic();
    } catch (error) {
      console.error("Failed to undo bonus sub-task completion:", error);
      const message = this._isUnauthorized(error)
        ? this._undoDeniedMessage()
        : this._t("child.error_undo", { message: this._errText(error) });
      this._notifyUndo(message);
    } finally {
      this._loading = { ...this._loading, [bonusKey]: false };
      this.requestUpdate();
    }
  }

  /**
   * Speak a short message through the card's polite live region, so a screen
   * reader hears what a tap did (complete, undo, help) without moving focus.
   * The region is static markup Lit never rewrites, so it is set directly.
   */
  _announce(msg) {
    const el = msg && this.renderRoot && this.renderRoot.querySelector(".tm-live");
    if (!el) return;
    // Cleared first so the same message twice in a row is still read out.
    el.textContent = "";
    clearTimeout(this._announceTimer);
    this._announceTimer = setTimeout(() => { el.textContent = msg; }, 120);
  }

  /** "Make bed done! +5 Stars": the celebration, in words. A chore a grown-up
   *  still has to check is announced as pending, not earned, once the
   *  awaiting-approval rule (_needsApproval) is present on the card. */
  _announceCompleted(chore, points, child) {
    const pending = typeof this._needsApproval === "function" && this._needsApproval(chore, child);
    this._announce(this._t(pending ? "child.sr_completed_pending" : "child.sr_completed", {
      chore: chore.name, points: __tmNum(this.hass, points ?? 0), points_name: this._pointsNameFor(),
    }));
  }

  _renderCelebration() {
    const attrs = (window.__taskmate_attrs && window.__taskmate_attrs(this.hass, this.config.entity)) || this.hass?.states?.[this.config.entity]?.attributes || {};
    const pointsIcon = attrs.points_icon || "mdi:star";
    // A set-time row celebrates as "<chore>@<time>". The chores list and
    // today's completions key on the base chore id, with the time in time_id.
    const celebratingId = String(this._celebrating || "");
    const at = celebratingId.indexOf("@");
    const baseId = at >= 0 ? celebratingId.slice(0, at) : celebratingId;
    const timeId = at >= 0 ? celebratingId.slice(at + 1) : "";
    const celebratingChore = (attrs.chores || []).find(
      c => c.id === this._celebrating
    );
    const baseChore = celebratingChore
      || (attrs.chores || []).find(c => c.id === baseId);
    const completions = attrs.todays_completions || [];
    const isSetTime = !!timeId && !celebratingChore;
    const latestCompletion = completions.filter(
      c => (isSetTime
        ? c.chore_id === baseId && c.time_id === timeId
        : c.chore_id === this._celebrating) && c.child_id === this.config.child_id
    ).pop();
    const setTimePoints = isSetTime
      ? Number((baseChore?.times || []).find(t => String(t.id) === timeId)?.points) || 0
      : null;
    const points = (this._celebrationPoints != null)
      ? this._celebrationPoints
      : (latestCompletion && latestCompletion.points != null)
        ? latestCompletion.points
        : (setTimePoints != null)
          ? setTimePoints
          : (celebratingChore?.points || 0);
    // A chore a parent still has to approve hasn't paid yet, so the overlay
    // must not say it has. Auto-approved chores keep the plain "+N".
    const child = (attrs.children || []).find(c => c.id === this.config.child_id);
    // A set-time row celebrates as "<chore>@<time>"; the rule lives on the chore.
    const approvalChore = baseChore;
    const awaiting = approvalChore ? this._needsApproval(approvalChore, child) : false;

    return html`
      <div class="celebration-overlay" role="img"
        aria-label="${typeof this._celebrationTitle === "function"
          ? this._celebrationTitle(attrs.chores, this._celebrating)
          : this._t('child.celebration_title')} +${__tmNum(this.hass, points)} ${this._pointsNameFor()}"
        @click="${this._closeCelebration}">
        <div class="celebration-content" @click="${(e) => e.stopPropagation()}">
          <div class="celebration-stars">&#127775;&#127775;&#127775;</div>
          <div class="celebration-title">${this._celebrationTitle(attrs.chores, this._celebrating)}</div>
          <div class="celebration-message">${this._t('child.celebration_message')}</div>
          <div class="celebration-points ${awaiting ? "awaiting" : ""}">
            <ha-icon icon="${pointsIcon}"></ha-icon>
            +${__tmNum(this.hass, points)}
          </div>
          ${awaiting ? html`
            <div class="celebration-pending">
              <ha-icon icon="mdi:timer-sand"></ha-icon>
              ${this._t('child.celebration_pending_note')}
            </div>
          ` : ''}
          ${this._celebrationWeeklyBonus ? html`
            <div class="celebration-weekly-bonus">${this._t('child.weekly_target_bonus_reached', { points: __tmNum(this.hass, this._celebrationWeeklyBonus) })}</div>
          ` : ''}
        </div>
      </div>
    `;
  }

  // The pieces come from the shared engine in taskmate-design.js, so the
  // kiosk card plays exactly the same effects.
  _renderConfetti() {
    const fx = window.__taskmate_fx;
    const effect = this._fxEffect || "confetti";
    return html`
      <div class="confetti-container tm-fx tm-fx-${effect}" aria-hidden="true">
        ${fx ? fx.render(html, { effect, pieces: this._confetti }, { tint: this._fxTint, label: this._t("child.fx_stamp") }) : ""}
      </div>
    `;
  }

  async _handleComplete(chore, child, photoUrl = null, extra = null) {
    const key = `${chore.id}_${child.id}`;
    const dailyLimit = chore.daily_limit || 1;

    // Check if already loading for this chore (prevent double-clicks during loading)
    if (this._loading[chore.id]) {
      return;
    }

    // Multipart chores (#1253): until every step is ticked, a tap opens the
    // checklist instead. Ticking the last step there comes back here, so the
    // photo, note and quantity prompts and the celebration below all still
    // run. Gated here so every render path (classic, designed, pre-reader)
    // opens the same checklist.
    if (this._stepsOutstanding(chore, child)) {
      this._openStepsSheet(chore, child);
      return;
    }

    // Photo-evidence chores can't be completed with a plain tap — open the
    // capture overlay first. The overlay uploads the photo and then calls back
    // into this method with a photoUrl, which takes the service path below.
    // Open-ended chores can't be completed with a plain tap either — the
    // child's description IS the chore, so collect it first. Gating here
    // rather than on the button covers every design's render path at once,
    // and the sheet calls back in with `extra` filled.
    if (chore.open_ended && !extra) {
      this._openExtraCapture(chore, child);
      return;
    }
    // Quantity chores ("read 20 pages"): ask how many first. Gated here for
    // the same reason — every render path goes through this method.
    if (chore.quantity_unit && !(extra && extra.quantity)) {
      this._openQuantityCapture(chore, child, extra);
      return;
    }

    // Teamwork (#928): a child already in the team taps to leave — no photo
    // needed for that. Gated here, like open-ended, so every render path
    // (classic, designed, pre-reader) behaves the same.
    const team = this._teamState(chore, child);
    if (team && team.mine) {
      await this._handleTeamTap(chore, child, team);
      return;
    }

    // Handover notes: on a chore that passes between children, offer the
    // optional note for whoever has it next before the chore is sent. Gated
    // here so every design asks the same way. A pre-reader card never asks:
    // its child can't type one, and the tap completes as it always did.
    if (chore.handover === true && !team && this.config.pre_reader !== true && !(extra && extra.handover_asked)) {
      this._openHandoverCapture(chore, child, photoUrl, extra);
      return;
    }

    if (chore.require_photo && !photoUrl) {
      this._openPhotoCapture(chore, child, extra);
      return;
    }

    // A join that doesn't fill the team records nothing yet, so it skips the
    // optimistic "done" state and the celebration below. The join that DOES
    // fill it completes the chore for this child like any other tap.
    if (team && team.joined.length + 1 < team.size) {
      await this._handleTeamTap(chore, child, team, photoUrl);
      return;
    }

    // Get current completion count including optimistic completions
    const attrs = (window.__taskmate_attrs && window.__taskmate_attrs(this.hass, this.config.entity)) || this.hass?.states?.[this.config.entity]?.attributes || {};
    const allCompletions = attrs.todays_completions || [];
    const todaysCompletions = this._filterCompletionsForToday(allCompletions);
    const actualCompletionsToday = todaysCompletions.filter(
      (comp) => comp.chore_id === chore.id && comp.child_id === child.id
    ).length;

    // Count existing optimistic completions for this chore/child
    const existingData = this._optimisticCompletions[key];
    const existingOptimisticCount = existingData?.count || 0;

    // Calculate total completions (actual + optimistic)
    // This is a simplified count - we're being defensive and not trying to dedupe
    const totalCompletions = actualCompletionsToday + existingOptimisticCount;

    // Guard: If daily limit already reached, don't allow another completion.
    // first_come's limit is shared by the pool (#1159).
    const sharedFull = chore.assignment_mode === "first_come"
      && this._firstComeSharedCount(chore, child, todaysCompletions) >= dailyLimit;
    if (totalCompletions >= dailyLimit || sharedFull) {
      this.requestUpdate(); // Force re-render to show completed state
      return;
    }

    // IMMEDIATELY set optimistic completion BEFORE making the service call
    // This prevents double-clicks even if the button hasn't re-rendered yet
    const now = Date.now();
    const existingTimestamps = existingData?.timestamps || [];
    this._optimisticCompletions = {
      ...this._optimisticCompletions,
      [key]: {
        timestamp: now,
        timestamps: [...existingTimestamps, now],
        count: existingOptimisticCount + 1,
      },
    };

    // Weekly target bonus (#1044): this tap fills the week's quota, and the
    // chore pays without approval, so the bonus lands right now — say so in
    // the celebration. Read before the call, while progress is still pre-tap.
    const weeklyTarget = Number(chore.weekly_target) || 0;
    const weeklyBonus = Number(chore.weekly_target_bonus) || 0;
    const weeklyProgress = Number((child.weekly_chore_progress || {})[chore.id] || 0);
    this._celebrationWeeklyBonus = weeklyTarget > 0 && weeklyBonus > 0
      && chore.requires_approval === false && !chore.require_photo && !chore.open_ended
      && weeklyProgress + 1 === weeklyTarget
      ? weeklyBonus : 0;

    this._loading = { ...this._loading, [chore.id]: true };
    this.requestUpdate();

    let cleanupTimeout;
    try {
      // Prefer pressing the per-child/per-chore button entity so HA
      // state-trigger automations on button.taskmate_<child>_complete_<chore>
      // fire. Falls back to the service call if the entity isn't registered
      // yet (e.g. right after HA restart).
      // A photo-evidence completion MUST go through the service so it can carry
      // photo_url — a button-entity press cannot. Other chores prefer the button
      // entity so HA state-trigger automations fire.
      // A photo or an open-ended note can only travel on the service call, so
      // either one rules out the button-entity shortcut.
      // A set time names its time on the call, which a button press can't.
      // "No note" on the handover sheet leaves nothing to carry, so that tap
      // still goes through the button.
      const carries = extra && (extra.note || extra.suggested_points || extra.quantity || extra.handover_note);
      const buttonEntityId = (photoUrl || carries || chore._setTime) ? null : (window.__taskmate_find_button
        && window.__taskmate_find_button(this.hass, child.id, "complete", chore.id));
      if (buttonEntityId) {
        await this.hass.callService("button", "press", { entity_id: buttonEntityId });
      } else {
        await this.hass.callService("taskmate", "complete_chore", {
          chore_id: chore._baseId || chore.id,
          child_id: child.id,
          ...(chore._setTime ? { time_id: chore._setTime.id } : {}),
          ...(photoUrl ? { photo_url: photoUrl } : {}),
          ...(extra && extra.note ? { note: extra.note } : {}),
          ...(extra && extra.suggested_points ? { suggested_points: extra.suggested_points } : {}),
          ...(extra && extra.quantity ? { quantity: extra.quantity } : {}),
          ...(extra && extra.handover_note ? { handover_note: extra.handover_note } : {}),
        });
      }

      // Trigger celebration! The child's own tick-off animation.
      this._celebrating = chore.id;
      this._spawnConfetti(child.celebration_style);
      this._announceCompleted(chore, this._boostPoints(chore, child), child);

      // Play completion sound!
      // Use the chore's completion_sound, fall back to config default, then to 'coin'
      const soundToPlay = chore.completion_sound || this.config.default_sound || 'coin';
      this._playSound(soundToPlay);

      this.requestUpdate();

      // Auto-close celebration after 2.5 seconds
      setTimeout(() => {
        this._closeCelebration();
      }, 2500);

      // Clean up optimistic completion after 30 seconds (by then HA state should be updated)
      cleanupTimeout = setTimeout(() => {
        const newOptimistic = { ...this._optimisticCompletions };
        delete newOptimistic[key];
        this._optimisticCompletions = newOptimistic;
        this.requestUpdate();
      }, 30000);

    } catch (error) {
      console.error("Failed to complete chore:", error);

      // Cancel the 30-second cleanup timer since we're handling cleanup now
      if (cleanupTimeout) {
        clearTimeout(cleanupTimeout);
      }

      // Remove the optimistic completion since the service call failed
      const newOptimistic = { ...this._optimisticCompletions };
      const currentData = newOptimistic[key];
      if (currentData) {
        // Remove the timestamp we just added
        const newTimestamps = currentData.timestamps.filter(ts => ts !== now);
        if (newTimestamps.length === 0) {
          delete newOptimistic[key];
        } else {
          newOptimistic[key] = {
            ...currentData,
            timestamps: newTimestamps,
            count: newTimestamps.length,
          };
        }
        this._optimisticCompletions = newOptimistic;
      }

      // Show error notification
      if (this.hass.callService) {
        this.hass.callService("persistent_notification", "create", {
          title: this._t('child.error_title'),
          message: this._t('child.error_complete', { message: this._errText(error) }),
          notification_id: `taskmate_error_${chore.id}`,
        });
      }
    } finally {
      this._loading = { ...this._loading, [chore.id]: false };
      this.requestUpdate();
    }
  }

  // ── Photo-evidence capture ────────────────────────────────────────────────

  _openPhotoCapture(chore, child, extra = null) {
    this._photoCapture = {
      chore, child, extra, step: "pick", previewUrl: "", blob: null,
      sizeKb: 0, error: "",
    };
    this.requestUpdate();
    // Open the picker straight away (still inside the user's tap gesture).
    this.updateComplete.then(() => this._triggerPhotoPicker());
  }

  _triggerPhotoPicker() {
    const input = this.renderRoot && this.renderRoot.querySelector("#tm-photo-input");
    if (input) {
      input.value = "";
      input.click();
    }
  }

  _onPhotoSelected(e) {
    const file = e.target.files && e.target.files[0];
    e.target.value = "";
    if (!file || !this._photoCapture) return;
    if (!file.type || !file.type.startsWith("image/")) {
      this._photoCapture = { ...this._photoCapture, step: "pick",
        error: this._t("child.photo_not_image") };
      this.requestUpdate();
      return;
    }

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
      canvas.toBlob((blob) => {
        if (!blob || !this._photoCapture) {
          this._photoCapture = { ...this._photoCapture, step: "pick",
            error: this._t("child.photo_process_failed") };
          this.requestUpdate();
          return;
        }
        if (this._photoCapture.previewUrl) URL.revokeObjectURL(this._photoCapture.previewUrl);
        this._photoCapture = {
          ...this._photoCapture, step: "preview", blob,
          previewUrl: URL.createObjectURL(blob),
          sizeKb: Math.round(blob.size / 1024), error: "",
        };
        this.requestUpdate();
      }, "image/jpeg", 0.8);
    };
    img.onerror = () => {
      URL.revokeObjectURL(url);
      this._photoCapture = { ...this._photoCapture, step: "pick",
        error: this._t("child.photo_process_failed") };
      this.requestUpdate();
    };
    img.src = url;
  }

  async _confirmPhoto() {
    const cap = this._photoCapture;
    if (!cap || !cap.blob) return;
    this._photoCapture = { ...cap, step: "uploading", error: "" };
    this.requestUpdate();

    // POST the blob with a Bearer token, refreshing the (short-lived) access
    // token if expired. A 401 means the cached token went stale mid-session, so
    // force a refresh and retry once before giving up.
    const postPhoto = async () => {
      const token = this.hass && this.hass.auth && this.hass.auth.data
        && this.hass.auth.data.access_token;
      const fd = new FormData();
      fd.append("file", cap.blob, "evidence.jpg");
      return fetch("/api/taskmate/photo", {
        method: "POST",
        headers: token ? { Authorization: `Bearer ${token}` } : {},
        body: fd,
      });
    };

    try {
      if (this.hass && this.hass.auth && this.hass.auth.expired
        && this.hass.auth.refreshAccessToken) {
        try { await this.hass.auth.refreshAccessToken(); } catch (e) { /* surfaced below */ }
      }
      let resp = await postPhoto();
      if (resp.status === 401 && this.hass && this.hass.auth
        && this.hass.auth.refreshAccessToken) {
        await this.hass.auth.refreshAccessToken();
        resp = await postPhoto();
      }
      if (!resp.ok) throw await this._uploadError(resp);
      const { photo_url: photoUrl } = await resp.json();
      if (!photoUrl) throw new Error("no photo_url in response");

      const { chore, child, extra } = cap;
      this._closePhotoCapture();
      await this._handleComplete(chore, child, photoUrl, extra);
    } catch (err) {
      // Keep the overlay open on the preview so the child can retry.
      // A refusal the server explains (storage full, too large, ...) shows
      // in the user's language; anything else keeps the generic wording.
      if (this._photoCapture) {
        this._photoCapture = { ...this._photoCapture, step: "preview",
          error: err && err.translation_key ? this._errText(err) : this._t("child.photo_upload_failed") };
        this.requestUpdate();
      }
    }
  }

  _retakePhoto() {
    if (!this._photoCapture) return;
    if (this._photoCapture.previewUrl) URL.revokeObjectURL(this._photoCapture.previewUrl);
    this._photoCapture = { ...this._photoCapture, step: "pick",
      previewUrl: "", blob: null, sizeKb: 0, error: "" };
    this.requestUpdate();
    this._triggerPhotoPicker();
  }

  _closePhotoCapture() {
    if (this._photoCapture && this._photoCapture.previewUrl) {
      URL.revokeObjectURL(this._photoCapture.previewUrl);
    }
    this._photoCapture = null;
    this.requestUpdate();
  }

  // ── Open-ended submission ("I did something extra", #832) ────────────────
  //
  // The two inputs are deliberately uncontrolled and read from the DOM on
  // submit: binding .value would re-render on every keystroke and fight the
  // caret. Lit reuses the same elements across re-renders, so the typed text
  // survives the error-state update below.

  _openExtraCapture(chore, child) {
    this._extraCapture = { chore, child, error: "" };
    this.requestUpdate();
    this.updateComplete.then(() => {
      const note = this.renderRoot && this.renderRoot.querySelector("#tm-extra-note");
      if (note) note.focus();
    });
  }

  _closeExtraCapture() {
    this._extraCapture = null;
    this.requestUpdate();
  }

  async _submitExtraCapture() {
    const cap = this._extraCapture;
    if (!cap) return;
    const root = this.renderRoot;
    const note = ((root && root.querySelector("#tm-extra-note")?.value) || "").trim();
    if (!note) {
      this._extraCapture = { ...cap, error: this._t("child.extra_needs_desc") };
      this.requestUpdate();
      return;
    }
    const raw = Number((root && root.querySelector("#tm-extra-points")?.value) || 0);
    const suggested = Math.min(Math.max(0, Math.round(raw) || 0), 999);
    const { chore, child } = cap;
    this._closeExtraCapture();
    await this._handleComplete(chore, child, null, { note, suggested_points: suggested });
  }

  _renderExtraCapture() {
    const cap = this._extraCapture;
    if (!cap) return "";
    const chore = cap.chore || {};
    const stop = (e) => e.stopPropagation();
    return html`
      <div class="photo-overlay" @click="${() => this._closeExtraCapture()}">
        <div class="photo-sheet" @click="${stop}">
          <div class="photo-title">✍️ ${this._t("child.extra_title")}</div>
          <div class="photo-for">${chore.name || ""}</div>
          <div class="photo-dropzone-hint" style="margin:0 0 10px">${this._t("child.extra_hint")}</div>

          <textarea id="tm-extra-note" class="extra-note" rows="3"
                    maxlength="200"
                    placeholder="${this._t("child.extra_desc_placeholder")}"></textarea>

          <label class="extra-points-label" for="tm-extra-points">
            ${this._t("child.extra_points_label")}
          </label>
          <input id="tm-extra-points" class="extra-points" type="number"
                 min="0" max="999" inputmode="numeric" placeholder="0">

          ${cap.error ? html`<div class="photo-error">${cap.error}</div>` : ""}

          <div class="photo-btn-row">
            <button class="photo-btn ghost" @click="${() => this._closeExtraCapture()}">
              ${this._t("child.photo_cancel")}
            </button>
            <button class="photo-btn primary" @click="${() => this._submitExtraCapture()}">
              ✓ ${this._t("child.extra_submit")}
            </button>
          </div>
        </div>
      </div>
    `;
  }

  // ── Handover note ───────────────────────────────────────────────────────
  //
  // A chore that passes between children (rotation or first-come) can carry
  // one short note from the child who finished it to whoever has it next.
  // The server owns the rules (140 characters, plain text, one per chore);
  // the card only shows the note and offers the box. Everything is drawn
  // through Lit text bindings, so a note can never be read as markup.

  /** The note waiting on `chore` for `child`, or null. Never the child's own. */
  _handoverNote(chore, child) {
    const note = chore && chore.handover === true ? chore.handover_note : null;
    if (!note || typeof note.text !== "string" || !note.text.trim()) return null;
    if (!child || String(note.from) === String(child.id)) return null;
    const author = (this._attrsNow().children || []).find(c => String(c.id) === String(note.from));
    if (!author) return null;
    return { text: cutNote(note.text), from: author.name || "" };
  }

  _renderHandoverNote(chore, child, cls = "tm-handover-note") {
    const note = this._handoverNote(chore, child);
    if (!note) return "";
    return html`<div class="${cls}" role="note">📝 ${this._t("child.handover_from", { name: note.from, note: note.text })}</div>`;
  }

  /** Picture-only cards: the notes sit under the tiles, named by chore, for
   *  whoever is helping the child. */
  _renderPreReaderHandover(chores, child, todaysCompletions = []) {
    return (chores || []).map((chore) => {
      if (this._preReaderDone(chore, child, todaysCompletions).isDone) return "";
      const note = this._handoverNote(chore, child);
      if (!note) return "";
      return html`<div class="tm-handover-note pre" role="note">📝 <b>${chore.name}</b> · ${this._t("child.handover_from", { name: note.from, note: note.text })}</div>`;
    });
  }

  /** Who gets the chore after `child` when that is known: only a plain
   *  alternating rotation has a fixed order. "" otherwise. */
  _handoverNextName(chore, child) {
    if (!chore || chore.assignment_mode !== "alternating") return "";
    const kids = this._attrsNow().children || [];
    const ids = kids.map(k => String(k.id));
    let pool = (Array.isArray(chore.assigned_to) ? chore.assigned_to : []).map(String).filter(id => ids.includes(id));
    if (!pool.length) pool = ids;
    const at = pool.indexOf(String(child.id));
    if (at < 0 || pool.length < 2) return "";
    const next = kids.find(k => String(k.id) === pool[(at + 1) % pool.length]);
    return (next && next.name) || "";
  }

  _openHandoverCapture(chore, child, photoUrl = null, extra = null) {
    this._handoverCapture = { chore, child, photoUrl, extra, count: 0 };
    this.requestUpdate();
  }

  _closeHandoverCapture() {
    this._handoverCapture = null;
    this.requestUpdate();
  }

  async _submitHandoverCapture() {
    const cap = this._handoverCapture;
    if (!cap) return;
    const root = this.renderRoot;
    const typed = (root && root.querySelector("#tm-handover-note")?.value) || "";
    const text = cutNote(typed.replace(/\s+/g, " ").trim());
    const { chore, child, photoUrl, extra } = cap;
    this._closeHandoverCapture();
    await this._handleComplete(chore, child, photoUrl, {
      ...(extra || {}), handover_asked: true, ...(text ? { handover_note: text } : {}),
    });
  }

  _renderHandoverCapture() {
    const cap = this._handoverCapture;
    if (!cap) return "";
    const chore = cap.chore || {};
    const next = this._handoverNextName(chore, cap.child);
    const label = next ? this._t("child.handover_label_named", { name: next }) : this._t("child.handover_label");
    const stop = (e) => e.stopPropagation();
    // Uncontrolled like the open-ended sheet: only the counter re-renders.
    const onInput = (e) => { this._handoverCapture = { ...cap, count: e.target.value.length }; };
    return html`
      <div class="photo-overlay" @click="${() => this._closeHandoverCapture()}">
        <div class="photo-sheet" role="dialog" aria-modal="true" aria-label="${this._t("child.handover_title")}" @click="${stop}">
          <div class="photo-title">📝 ${this._t("child.handover_title")}</div>
          <div class="photo-for">${chore.name || ""}</div>
          <label class="extra-points-label" for="tm-handover-note">${label}</label>
          <textarea id="tm-handover-note" class="extra-note" rows="2"
                    maxlength="${HANDOVER_NOTE_MAX}" @input="${onInput}"
                    placeholder="${this._t("child.handover_placeholder")}"></textarea>
          <div class="tm-handover-count" aria-hidden="true">${__tmNum(this.hass, cap.count || 0)}/${__tmNum(this.hass, HANDOVER_NOTE_MAX)}</div>
          <div class="photo-btn-row">
            <button class="photo-btn ghost" @click="${() => this._closeHandoverCapture()}">
              ${this._t("child.photo_cancel")}
            </button>
            <button class="photo-btn primary" @click="${() => this._submitHandoverCapture()}">
              ✓ ${this._t("child.done")}
            </button>
          </div>
        </div>
      </div>
    `;
  }

  // ── Quantity chores ("read 20 pages") ───────────────────────────────────
  //
  // A big number with − / + so a young child can do it without a keyboard;
  // the input still takes typing. The chore's points are per unit, so the
  // sheet shows what this many is worth before it is sent.

  _openQuantityCapture(chore, child, extra = null) {
    const start = Math.max(1, Math.min(Number(chore.quantity_max) || 10000, 1));
    this._quantityCapture = { chore, child, extra, value: start, error: "" };
    this.requestUpdate();
  }

  _closeQuantityCapture() {
    this._quantityCapture = null;
    this.requestUpdate();
  }

  _setQuantity(value) {
    const cap = this._quantityCapture;
    if (!cap) return;
    const max = Number(cap.chore.quantity_max) || 10000;
    const n = Math.max(0, Math.min(max, Math.round(Number(value) || 0)));
    this._quantityCapture = { ...cap, value: n, error: "" };
    this.requestUpdate();
  }

  async _submitQuantityCapture() {
    const cap = this._quantityCapture;
    if (!cap) return;
    if (!(cap.value >= 1)) {
      this._quantityCapture = { ...cap, error: this._t("child.quantity_needs_number", { unit: cap.chore.quantity_unit }) };
      this.requestUpdate();
      return;
    }
    const { chore, child, extra, value } = cap;
    this._closeQuantityCapture();
    await this._handleComplete(chore, child, null, { ...(extra || {}), quantity: value });
  }

  _renderQuantityCapture() {
    const cap = this._quantityCapture;
    if (!cap) return "";
    const chore = cap.chore || {};
    const unit = chore.quantity_unit || "";
    const per = Number(chore.unit_points ?? chore.effective_points ?? chore.points) || 0;
    const max = Number(chore.quantity_max) || 0;
    const stop = (e) => e.stopPropagation();
    return html`
      <div class="photo-overlay" @click="${() => this._closeQuantityCapture()}">
        <div class="photo-sheet tm-qty-sheet" @click="${stop}" role="dialog" aria-modal="true"
             aria-label="${this._t("child.quantity_title", { unit })}">
          <div class="photo-title">🔢 ${this._t("child.quantity_title", { unit })}</div>
          <div class="photo-for">${chore.name || ""}</div>
          <div class="tm-qty-row">
            <button class="tm-qty-step" aria-label="−" ?disabled="${cap.value <= 1}"
                    @click="${() => this._setQuantity(cap.value - 1)}">−</button>
            <input class="tm-qty-input" type="number" inputmode="numeric" min="1" max="${max || 10000}"
                   aria-label="${this._t("child.quantity_title", { unit })}"
                   .value="${String(cap.value)}" @input="${(e) => this._setQuantity(e.target.value)}">
            <button class="tm-qty-step" aria-label="+" ?disabled="${max && cap.value >= max}"
                    @click="${() => this._setQuantity(cap.value + 1)}">+</button>
          </div>
          <div class="tm-qty-unit">${unit}</div>
          <div class="tm-qty-worth">${this._t("child.quantity_worth", { points: Math.max(0, Math.round(cap.value * per)) })}</div>
          ${max ? html`<div class="photo-dropzone-hint">${this._t("child.quantity_max_hint", { max, unit })}</div>` : ""}
          ${cap.error ? html`<div class="photo-error">${cap.error}</div>` : ""}
          <div class="photo-btn-row">
            <button class="photo-btn ghost" @click="${() => this._closeQuantityCapture()}">
              ${this._t("child.photo_cancel")}
            </button>
            <button class="photo-btn primary" @click="${() => this._submitQuantityCapture()}">
              ✓ ${this._t("child.quantity_submit")}
            </button>
          </div>
        </div>
      </div>
    `;
  }

  // ── Multipart chores (#1253) ──────────────────────────────────────────────

  /** The chore's required steps, in order ([] for an ordinary chore). */
  _choreSteps(chore) {
    return chore && Array.isArray(chore.steps) ? chore.steps.filter(s => s && s.id) : [];
  }

  /** Ids of the steps this child has ticked on the current go: the card's
   *  own unconfirmed taps first, else the chores sensor's step_done. */
  _stepsDone(chore, child) {
    const steps = this._choreSteps(chore);
    if (!steps.length || !child) return [];
    const key = `${chore.id}_${child.id}`;
    const local = this._stepOptimistic && this._stepOptimistic[key];
    const ticked = new Set(local || ((chore.step_done || {})[child.id] || []));
    return steps.filter(s => ticked.has(s.id)).map(s => s.id);
  }

  _stepsOutstanding(chore, child) {
    const steps = this._choreSteps(chore);
    return steps.length > 0 && this._stepsDone(chore, child).length < steps.length;
  }

  /**
   * "2/4 steps" on a chore row that still has steps to tick. A pre-reader
   * tile gets one dot per step instead of words. Called from the classic
   * row, _designChoreMeta and the pre-reader tile (two-render-paths rule).
   */
  _renderStepsTag(chore, child, done, cls) {
    const steps = this._choreSteps(chore);
    if (!steps.length || done) return "";
    const n = this._stepsDone(chore, child).length;
    const label = this._t("child.steps_progress", { done: __tmNum(this.hass, n), total: __tmNum(this.hass, steps.length) });
    if (cls === "pre-tile-steps") {
      return html`<div class="pre-tile-steps" role="img" aria-label="${_ltrNums(label)}">${steps.map((s, i) =>
        html`<span class="tm-step-dot ${i < n ? "on" : ""}"></span>`)}</div>`;
    }
    return html`<span class="${cls} tm-steps-tag">☑️ ${_ltrNums(label)}</span>`;
  }

  // ── Training mode ─────────────────────────────────────────────────────────

  _trainingOf(chore, child) {
    return _trainingOf(chore, child);
  }

  /** "🎓 Learning 1 of 3". Called from the classic row and _designChoreMeta
   *  (two-render-paths rule). */
  _renderTrainingTag(chore, child, cls) {
    const t = this._trainingOf(chore, child);
    if (!t) return "";
    const label = this._t("child.training_tag", { n: __tmNum(this.hass, t.n), total: __tmNum(this.hass, t.total) });
    return html`<span class="${cls}">🎓 ${_ltrNums(label)}</span>`;
  }

  /** Under a chore still being learned: who checks it, the steps in order
   *  and the picture of the job done well. Gone once the go is ticked. */
  _renderTrainingHelp(chore, child, done) {
    const t = this._trainingOf(chore, child);
    if (!t || done) return "";
    const steps = this._choreSteps(chore);
    return html`
      <div class="tm-training">
        <span>${this._t("child.training_hint")}</span>
        ${steps.length ? html`<ol class="tm-training-steps">${steps.map((s, i) =>
          html`<li>${__tmNum(this.hass, i + 1)}. ${s.name}</li>`)}</ol>` : ""}
        ${t.picture ? html`<img class="tm-training-photo" src="${t.picture}" loading="lazy"
          alt="${this._t("child.training_reference_alt")}">` : ""}
      </div>`;
  }

  _openStepsSheet(chore, child) {
    this._stepsSheet = { chore, child, error: "" };
    this.requestUpdate();
  }

  _closeStepsSheet() {
    this._stepsSheet = null;
    this.requestUpdate();
  }

  /** Tick or untick one step. Ticking the last one completes the chore
   *  through _handleComplete, the same path as a plain tap. */
  async _toggleStep(chore, child, step) {
    const key = `${chore.id}_${child.id}`;
    if (this._loading[`${key}_steps`]) return;
    const before = this._stepsDone(chore, child);
    const wasDone = before.includes(step.id);
    const after = wasDone ? before.filter(id => id !== step.id) : [...before, step.id];
    this._stepOptimistic = { ...this._stepOptimistic, [key]: after };
    this._loading = { ...this._loading, [`${key}_steps`]: true };
    if (this._stepsSheet) this._stepsSheet = { ...this._stepsSheet, error: "" };
    this.requestUpdate();
    let ok = false;
    try {
      await this.hass.callService("taskmate", "set_chore_step", {
        chore_id: chore.id, child_id: child.id, step_id: step.id, done: !wasDone,
      });
      ok = true;
    } catch (error) {
      this._stepOptimistic = { ...this._stepOptimistic, [key]: before };
      if (this._stepsSheet) {
        this._stepsSheet = { ...this._stepsSheet, error: this._t("child.error_complete", { message: this._errText(error) }) };
      }
    } finally {
      this._loading = { ...this._loading, [`${key}_steps`]: false };
      this.requestUpdate();
    }
    if (!ok) return;
    // The sensor catches up a moment later; drop our copy once it has.
    setTimeout(() => {
      if (this._stepOptimistic[key] === after) {
        const next = { ...this._stepOptimistic };
        delete next[key];
        this._stepOptimistic = next;
        this.requestUpdate();
      }
    }, 5000);
    if (!wasDone && after.length >= this._choreSteps(chore).length) {
      this._closeStepsSheet();
      await this._handleComplete(chore, child);
    }
  }

  _renderStepsSheet() {
    const sheet = this._stepsSheet;
    if (!sheet) return "";
    const { chore, child } = sheet;
    const steps = this._choreSteps(chore);
    const done = new Set(this._stepsDone(chore, child));
    const busy = !!this._loading[`${chore.id}_${child.id}_steps`];
    const pre = this.config.pre_reader === true;
    const stop = (e) => e.stopPropagation();
    const progress = this._t("child.steps_progress", { done: __tmNum(this.hass, done.size), total: __tmNum(this.hass, steps.length) });
    return html`
      <div class="photo-overlay" @click="${() => this._closeStepsSheet()}">
        <div class="photo-sheet tm-steps-sheet ${pre ? "pre" : ""}" @click="${stop}" role="dialog" aria-modal="true"
             aria-label="${chore.name || ""}">
          <div class="photo-title">${chore.name || ""}</div>
          <div class="photo-for tm-steps-count">${_ltrNums(progress)}</div>
          ${pre ? "" : html`<div class="photo-dropzone-hint">${this._t("child.steps_hint")}</div>`}
          <ol class="tm-steps-list">
            ${steps.map((s, i) => {
              const isDone = done.has(s.id);
              const n = __tmNum(this.hass, i + 1);
              return html`<li>
                <button class="tm-step ${isDone ? "done" : ""}" ?disabled=${busy}
                        role="checkbox" aria-checked="${isDone ? "true" : "false"}"
                        aria-label="${this._t("child.step_aria", { n, name: s.name })}"
                        @click="${() => this._toggleStep(chore, child, s)}">
                  <span class="tm-step-box" aria-hidden="true">${isDone
                    ? html`<ha-icon icon="mdi:check-bold"></ha-icon>` : n}</span>
                  <span class="tm-step-name">${s.name}</span>
                </button>
              </li>`;
            })}
          </ol>
          ${sheet.error ? html`<div class="photo-error">${sheet.error}</div>` : ""}
          <div class="photo-btn-row">
            <button class="photo-btn ghost" @click="${() => this._closeStepsSheet()}">
              ${this._t("child.steps_close")}
            </button>
          </div>
        </div>
      </div>
    `;
  }

  /**
   * Minutes of today's outstanding chores that carry an estimate, or 0.
   * Feeds the "about N minutes of jobs left" line on every design.
   */
  _minutesLeft(chores, child, todaysCompletions) {
    let total = 0;
    for (const chore of chores || []) {
      const mins = Number(chore.estimated_minutes) || 0;
      if (!mins) continue;
      if (chore._hasDueDays && !chore._isDueToday) continue;
      if (chore._isLockedPreview || chore._isRecurrenceLocked || chore._isFirstComeLocked || chore._weeklyTargetMet) continue;
      const done = (todaysCompletions || []).filter(c => c.chore_id === chore.id && c.child_id === child.id && !c.bonus_subtask_id).length;
      const used = chore.assignment_mode === "first_come"
        ? this._firstComeSharedCount(chore, child, todaysCompletions)
        : done;
      const left = Math.max(0, (Number(chore.daily_limit) || 1) - used);
      total += mins * left;
    }
    return total;
  }

  _renderMinutesLeft(chores, child, todaysCompletions, cls) {
    if (this.config.show_minutes_left === false) return "";
    const mins = this._minutesLeft(chores, child, todaysCompletions);
    if (!mins) return "";
    return html`<span class="${cls}" title="${this._t("child.minutes_left", { minutes: mins })}">
      <ha-icon icon="mdi:timer-sand"></ha-icon>${this._t("child.minutes_left", { minutes: mins })}</span>`;
  }

  /** "~10 min" and "2 per page" tags, shared by the classic and designed rows. */
  _choreExtraTags(chore, done, cls) {
    const mins = Number(chore.estimated_minutes) || 0;
    const unit = chore.quantity_unit || "";
    if (!(mins || unit)) return "";
    return html`
      ${unit && !done ? html`<span class="${cls}">🔢 ${this._t("child.quantity_rate", { points: chore.effective_points ?? chore.points, unit })}</span>` : ""}
      ${mins && !done ? html`<span class="${cls}">⏱ ${this._t("child.minutes_tag", { minutes: mins })}</span>` : ""}`;
  }

  // ── Help, mood, sick day, weekly goal, make it right ─────────────────────

  _helpEnabled() {
    if (this.config.show_help_button === false) return false;
    // Family style (#1260): under Team style the help button is part of the
    // card even in Pre-Reader Mode, unless the YAML says otherwise.
    if (this.config.show_help_button === undefined && window.__taskmate_family_style
      && window.__taskmate_family_style(this.hass) === "team") return true;
    return this.config.pre_reader !== true;
  }

  /** Done for today: completions (incl. optimistic ones) reach the daily limit. */
  _isDoneForToday(chore, child, todaysCompletions) {
    const done = (todaysCompletions || []).filter(c => c.chore_id === chore.id && c.child_id === child.id && !c.bonus_subtask_id).length;
    const optimistic = (this._optimisticCompletions || {})[`${chore.id}_${child.id}`]?.count || 0;
    if (chore.assignment_mode === "first_come") {
      return this._firstComeSharedCount(chore, child, todaysCompletions) >= (Number(chore.daily_limit) || 1);
    }
    return done + optimistic >= (Number(chore.daily_limit) || 1);
  }

  /** "🙋 I'm stuck" on an outstanding chore, or "help is on its way" once asked. */
  _renderHelp(chore, child, cls) {
    if (!this._helpEnabled()) return "";
    const asked = (child.help || []).includes(chore.id) || (this._helpSent || {})[`${chore.id}_${child.id}`];
    if (asked) return html`<span class="${cls} tm-help-on">🙋 ${this._t("child.help_on_way")}</span>`;
    // Not on a row the child can't do right now (#771) — a later part of the
    // day, a passed window (whatever elapsed_time_mode shows), a cooldown, a
    // sibling's claim, a prerequisite… The server refuses those requests too.
    if (this._choreLocks(chore, false).locked || chore._isTimeElapsed) return "";
    // Every row's button reads "I'm stuck"; the name says which chore.
    return html`<button type="button" class="${cls} tm-help-btn"
      aria-label="${this._t("child.help_ask_aria", { chore: chore.name })}"
      @click=${(e) => { e.stopPropagation(); this._askForHelp(chore, child); }}>🙋 ${this._t("child.help_ask")}</button>`;
  }

  async _askForHelp(chore, child) {
    const key = `${chore.id}_${child.id}`;
    this._helpSent = { ...(this._helpSent || {}), [key]: true };
    this.requestUpdate();
    try {
      await this.hass.callService("taskmate", "request_help", { child_id: child.id, chore_id: chore.id });
      this._announce(this._t("child.sr_help_sent", { chore: chore.name }));
    } catch (err) {
      // "Already on its way" is fine to swallow; anything else un-marks the row.
      // The backend now sends a translated message, so match its key; the
      // English text match stays as a fallback for older backends.
      const alreadyOnItsWay = err?.translation_key === "help_already_on_its_way"
        || /on its way/i.test(String(err?.message || err));
      if (!alreadyOnItsWay) {
        this._helpSent = { ...this._helpSent, [key]: false };
        this.requestUpdate();
      }
    }
  }

  /** Sick-day banner, make-it-right offers and the weekly goal, above the chores. */
  _screenTime(mins) {
    if (mins < 60) return this._t("child.screen_time_minutes", { m: mins });
    return this._t("child.screen_time_hours", { h: Math.floor(mins / 60), m: mins % 60 });
  }

  /** "Saturday 08:00" for the jar's opening; Monday is day 0, as in Python. */
  _jarOpens(jar) {
    const day = Math.max(0, Math.min(6, Number(jar.day) || 0));
    const d = new Date(2024, 0, 1 + day);
    const name = d.toLocaleDateString(...__tmDateArgs(this.hass, { weekday: "long" }));
    return `${name} ${jar.at ? __tmClock(this.hass, jar.at) : ""}`.trim();
  }

  async _saveScreenTime(child, minutes) {
    const key = `screen_save_${child.id}`;
    if (this._loading[key]) return;
    this._loading = { ...this._loading, [key]: true };
    this.requestUpdate();
    try {
      await this.hass.callService("taskmate", "save_screen_time", { child_id: child.id, minutes });
      this._screenSave = null;
    } catch (err) {
      console.error("save_screen_time failed", err);
    } finally {
      this._loading = { ...this._loading, [key]: false };
      this.requestUpdate();
    }
  }

  /**
   * Season event packs: the Christmas pack's advent calendar. The overview
   * sensor sends `advent` (today's door) and, per child, 24 letters (o opened,
   * p waiting, m missed, t today, l locked, - not theirs). Called from the
   * classic render() AND _renderDesigned (the two-render-paths rule).
   */
  _adventFor(child, attrs) {
    const adv = attrs && attrs.advent;
    const doors = child && child.advent;
    if (!adv || typeof doors !== "string" || doors.length !== 24) return null;
    return { adv, doors };
  }

  /** Today's door is the strip's own action, so it leaves the chore list. */
  _withoutAdventDoor(chores, child, attrs) {
    const info = this._adventFor(child, attrs);
    const id = info && info.adv.chore;
    return id ? chores.filter(c => c.id !== id) : chores;
  }

  _renderAdvent(child, attrs, allChores, mode) {
    const info = this._adventFor(child, attrs);
    if (!info) return "";
    const { adv, doors } = info;
    const today = Number(adv.door) || 0;
    const chore = adv.chore ? (allChores || []).find(c => c.id === adv.chore) : null;
    const todayLetter = today ? doors[today - 1] : "";
    const counted = doors.split("").filter(l => l === "o" || l === "p" || l === "m" || l === "t");
    const opened = doors.split("").filter(l => l === "o").length;
    const stateLabel = l => this._t(`child.advent_state_${l === "-" ? "l" : l}`);
    const door = (n) => {
      const l = doors[n - 1];
      const cls = `tm-door ${l === "-" ? "x" : l}${n === 24 ? " d24" : ""}`;
      const mark = l === "o" ? "✓" : l === "m" ? this._t("child.advent_state_m") : l === "p" ? "⏳" : "";
      return html`<div class="${cls}" role="listitem" aria-label="${this._t("child.advent_door_aria", { n, state: stateLabel(l) })}">${n}${n === 24 ? " 🎁" : ""}${mark ? html`<small>${mark}</small>` : ""}</div>`;
    };
    const loading = chore ? !!this._loading[chore.id] : false;
    const points = chore ? `${__tmNum(this.hass, chore.points)} ${this._pointsNameFor()}` : "";
    const badgeLine = adv.goal && adv.badge && opened < adv.goal
      ? ` · ${this._t("child.advent_badge", { goal: adv.goal, badge: adv.badge })}` : "";
    return html`
      <div class="tm-advent ${mode === "tmd" ? "tmd" : ""}">
        <div class="tm-advent-hd"><span aria-hidden="true">🎄</span>${this._t("child.advent_title")}</div>
        <div class="tm-advent-grid" role="list">${Array.from({ length: 24 }, (_, i) => door(i + 1))}</div>
        ${chore && todayLetter && todayLetter !== "-" ? html`
          <div class="tm-advent-today">
            <span class="ic" aria-hidden="true">🎁</span>
            <div class="bd"><b>${chore.name}</b>
              <small>${todayLetter === "o" ? this._t("child.advent_today_open")
                : todayLetter === "p" ? this._t("child.advent_waiting")
                : this._t("child.advent_worth_approval", { points })}</small></div>
            ${todayLetter === "t" ? html`<button type="button" ?disabled=${loading}
              @click=${() => { if (!loading) this._handleComplete(chore, child); }}>${this._t("child.done")} ✓</button>` : ""}
          </div>` : ""}
        <div class="tm-advent-ft">${_ltrNums(this._t("child.advent_opened", { done: opened, total: __tmNum(this.hass, counted.length) }))}${badgeLine}</div>
      </div>`;
  }

  /**
   * Quests (#1307): the active quests this child is on, from the overview
   * sensor's per-child `quests`. A quest finished today stays as a one-line
   * "Quest complete" until the day ends; the Trophy Cabinet keeps it after.
   */
  _questsFor(child) {
    if (this.config.show_quests === false) return [];
    const d = new Date();
    const today = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
    return ((child && child.quests) || []).filter(q => q && Number(q.total_steps) > 0
      && (!q.done || q.last_completed === today));
  }

  /** The quest step this chore is for this child right now, if any: {step, total}. */
  _questStepOf(chore, child) {
    const q = this._questsFor(child).find(x => !x.done && x.next_chore_id && x.next_chore_id === chore.id);
    return q ? { step: Number(q.step) + 1, total: Number(q.total_steps) } : null;
  }

  /**
   * Whether the quest box can offer Done for its next step: the chore is on
   * today's list for this child, not done yet, and nothing locks it (the same
   * locks every row uses). Otherwise the box only names it.
   */
  _questCanDo(chore, child, childChores, todaysCompletions) {
    const row = chore && (childChores || []).find(c => c.id === chore.id);
    if (!row) return false;
    if ((todaysCompletions || []).some(c => c.chore_id === chore.id && c.child_id === child.id)) return false;
    if (this._optimisticCompletions && this._optimisticCompletions[`${chore.id}_${child.id}`]) return false;
    return !this._choreLocks(row, false).locked;
  }

  _toggleQuest(id, open) {
    this._questOpen = { ...(this._questOpen || {}), [id]: !open };
    this.requestUpdate();
  }

  /** Called from the classic render() AND _renderDesigned (the two-render-paths rule). */
  _renderQuests(child, allChores, childChores, todaysCompletions, mode) {
    const quests = this._questsFor(child);
    if (!quests.length) return "";
    const byId = new Map((allChores || []).map(c => [c.id, c]));
    const trailDefault = this.config.quest_layout === "trail";
    const pointsName = this._pointsNameFor();
    const quest = (q) => {
      const bonus = this._t("child.quest_bonus", { points: __tmNum(this.hass, q.bonus_points || 0), points_name: pointsName });
      if (q.done) {
        return html`<div class="tm-quest finished" role="status">
          <span class="ic" aria-hidden="true">🏆</span>
          <div class="bd"><b>${this._t("child.quest_complete", { name: q.name })}</b><small>${bonus}</small></div>
        </div>`;
      }
      const total = Number(q.total_steps);
      const step = Math.min(Number(q.step) || 0, total - 1);
      const stepText = _ltrNums(this._t("child.quest_step", { step: __tmNum(this.hass, step + 1), total: __tmNum(this.hass, total) }));
      const next = byId.get(q.next_chore_id);
      const open = this._questOpen && q.quest_id in this._questOpen ? this._questOpen[q.quest_id] : trailDefault;
      const steps = Array.isArray(q.steps) ? q.steps : [];
      const canDo = this._questCanDo(next, child, childChores, todaysCompletions);
      const loading = next ? !!this._loading[next.id] : false;
      const trailId = `tm-quest-${q.quest_id}`;
      const stateWord = (i) => this._t(i < step ? "child.quest_state_done" : i === step ? "child.quest_state_next" : "child.quest_state_later");
      return html`<div class="tm-quest">
        <button type="button" class="tm-quest-hd" aria-expanded="${open ? "true" : "false"}" aria-controls="${trailId}"
          @click=${() => this._toggleQuest(q.quest_id, open)}>
          <ha-icon icon="${q.icon || "mdi:map-marker-path"}"></ha-icon>
          <b>${q.name}</b>
          <span class="tm-quest-bonus">${bonus}</span>
          ${steps.length ? html`<ha-icon class="chev" icon="${open ? "mdi:chevron-up" : "mdi:chevron-down"}"></ha-icon>` : ""}
        </button>
        <div class="tm-quest-bar" role="progressbar" aria-label="${stepText}"
          aria-valuemin="0" aria-valuemax="${total}" aria-valuenow="${step}">
          ${Array.from({ length: total }, (_, i) => html`<i class="${i < step ? "done" : i === step ? "next" : ""}"></i>`)}
        </div>
        <div class="tm-quest-meta">${stepText}</div>
        ${open && steps.length ? html`<ol class="tm-quest-trail" id="${trailId}">
          ${steps.map((id, i) => {
            const c = byId.get(id);
            const cls = i < step ? "done" : i === step ? "next" : "later";
            return html`<li class="${cls}" aria-label="${`${i + 1}. ${c ? c.name : "…"}: ${stateWord(i)}`}">
              <span class="n" aria-hidden="true">${i < step ? "✓" : i > step ? "🔒" : __tmNum(this.hass, i + 1)}</span>
              <span class="lbl" aria-hidden="true">${c ? c.name : "…"}</span>
              ${i === step ? html`<span class="go" aria-hidden="true">${this._t("child.quest_do_next")}</span>` : ""}
            </li>`;
          })}
        </ol>` : ""}
        ${next ? html`<div class="tm-quest-next">
          <ha-icon icon="${next.icon || q.icon || "mdi:map-marker-path"}" aria-hidden="true"></ha-icon>
          <div class="bd">${this._t("child.quest_next_label")} <b>${next.name}</b>
            <small>${this._t("child.quest_move_on")} · +${__tmNum(this.hass, next.points || 0)}</small></div>
          ${canDo ? html`<button type="button" ?disabled=${loading}
            @click=${() => { if (!loading) this._handleComplete(next, child); }}>${this._t("child.done")} ✓</button>` : ""}
        </div>` : ""}
      </div>`;
    };
    return html`<div class="tm-quests ${mode === "tmd" ? "tmd" : ""}">${quests.map(quest)}</div>`;
  }

  _renderCareBlocks(child, mode) {
    const parts = [];
    // Praise notes sent with today's approvals ("Dad: Great job!").
    if (this.config.show_praise !== false) {
      for (const p of child.praise || []) {
        parts.push(html`<div class="tm-care tm-care-praise" role="note">
          <span class="ic">💬</span><span class="tm-praise-body"><b>${p.by || this._t("child.praise_grown_up")}:</b> ${p.note}<br><small>${p.chore_name}</small></span></div>`);
      }
    }
    // Warning first: the yellow card before a penalty's points go.
    for (const w of child.penalty_warnings || []) {
      parts.push(html`<div class="tm-care tm-care-warning" role="status">
        <span class="ic">🟨</span><span><b>${this._t("child.penalty_warning_title", { name: w.name })}</b><br>${this._t("child.penalty_warning_body", { points: __tmNum(this.hass, w.points), points_name: this._pointsNameFor() })}</span></div>`);
    }
    // Sibling checks: a brother or sister's chore this child may check.
    const bonus = Number(this._attrsNow().sibling_check_bonus) || 0;
    for (const c of child.sibling_checks || []) {
      const busy = !!this._loading[`check_${c.completion_id}`];
      parts.push(html`<div class="tm-care tm-care-check" role="group" aria-label="${this._t("child.sibling_check_title", { name: c.child_name })}">
        <span class="ic">👀</span>
        <span class="tm-check-body"><b>${this._t("child.sibling_check_title", { name: c.child_name })}</b><br>${c.chore_name} · ${this._clockTime(c.completed_at)}${c.photo ? " · 📷" : ""}</span>
        <span class="tm-check-btns">
          <button type="button" class="tm-goal-change tm-check-ok" ?disabled=${busy} @click=${() => this._siblingCheck(child, c, "done")}>${bonus
            ? this._t("child.sibling_check_done_bonus", { bonus }) : this._t("child.sibling_check_done")}</button>
          <button type="button" class="tm-goal-change" ?disabled=${busy} @click=${() => this._siblingCheck(child, c, "not_yet")}>${this._t("child.sibling_check_not_yet")}</button>
        </span>
      </div>`);
    }
    // Boost windows: a live boost's countdown banner, else the next one coming.
    const boosts = this._boosts(child);
    const live = boosts.find(b => b.status === "active");
    if (live) {
      const total = Math.max(1, live.endsMs - live.startsMs);
      const left = Math.max(0, live.endsMs - Date.now());
      parts.push(html`<div class="tm-care tm-care-boost" role="status">
        <span class="ic tm-boost-bolt">⚡</span>
        <span class="tm-boost-body"><b>${live.name ? this._t("child.boost_title_named", { multiplier: this._fmtMult(live.multiplier), name: live.name }) : this._t("child.boost_title", { multiplier: this._fmtMult(live.multiplier) })}</b><br>${this._boostWhat(live)}</span>
        <span class="tm-boost-clock">${this._clock(left)}<small>${this._t("child.boost_left")}</small></span>
        <i class="tm-boost-bar" style="width:${Math.round((left / total) * 100)}%"></i>
      </div>`);
    } else if (boosts.length) {
      const next = boosts[0];
      parts.push(html`<div class="tm-care tm-care-boost-next" role="note">
        <span class="ic">🕘</span><span>${this._t("child.boost_next", { time: this._boostStart(next), multiplier: this._fmtMult(next.multiplier), what: this._boostWhat(next) })}</span></div>`);
    }
    // Screen-time bank: the balance, ticking down while a device is on.
    const st = child.screen_time;
    if (st && this.config.show_screen_time !== false) {
      const mins = Math.max(0, Number(st.minutes) || 0);
      const cls = mins <= 0 ? "out" : st.low ? "low" : "";
      const title = mins <= 0 ? this._t("child.screen_time_out") : this._t("child.screen_time_left", { time: this._screenTime(mins) });
      // Weekend jar: unused minutes can be put away until it opens.
      const jar = st.jar && typeof st.jar === "object" ? st.jar : null;
      const saved = jar ? Math.max(0, Number(jar.minutes) || 0) : 0;
      const cap = jar ? Math.max(1, Number(jar.cap) || 1) : 1;
      const saveable = jar ? Math.min(mins, cap - saved) : 0;
      const sub = st.active && mins > 0 ? this._t("child.screen_time_watching")
        : mins <= 0 ? this._t("child.screen_time_earn")
        : saveable > 0 ? this._t("child.screen_time_save_hint") : this._t("child.screen_time_hint");
      const allowance = Math.min(mins, Math.max(0, Number(st.allowance) || 0));
      const pct = Math.min(100, Math.round((saved / cap) * 100));
      const choosing = this._screenSave === child.id && saveable > 0;
      parts.push(html`<div class="tm-care tm-care-screen ${cls}" role="status">
        <span class="ic">📺</span>
        <span class="tm-screen-body"><b>${title}</b><br>${sub}${allowance > 0
          ? html`<span class="tm-screen-allow"> · ${this._t("child.screen_time_allowance_part", { time: this._screenTime(allowance) })}</span>` : ""}
          ${choosing ? html`<span class="tm-screen-save-chips">
            ${[10, 30].filter(m => m < saveable).map(m => html`<button type="button" class="tm-goal-chip"
              @click=${() => this._saveScreenTime(child, m)}>${this._screenTime(m)}</button>`)}
            <button type="button" class="tm-goal-chip on" @click=${() => this._saveScreenTime(child, saveable)}>${this._t("child.screen_time_save_all", { time: this._screenTime(saveable) })}</button>
          </span>` : ""}
          ${jar ? html`<span class="tm-screen-jar">
            <span>🫙 ${_ltrNums(this._t("child.screen_time_jar", { saved, cap }))} · ${this._t("child.screen_time_jar_opens", { when: this._jarOpens(jar) })}</span>
            <span class="tm-goal-bar" role="progressbar" aria-valuenow="${pct}" aria-valuemin="0" aria-valuemax="100"><i style="width:${pct}%"></i></span>
          </span>` : ""}
        </span>
        ${st.active && mins > 0 ? html`<span class="tm-screen-live" aria-hidden="true"></span>` : ""}
        ${saveable > 0 ? html`<button type="button" class="tm-goal-change tm-screen-save" aria-expanded="${choosing}"
          ?disabled=${this._loading[`screen_save_${child.id}`]}
          @click=${() => { this._screenSave = choosing ? null : child.id; this.requestUpdate(); }}>${this._t("child.screen_time_save")}</button>` : ""}
      </div>`);
    }
    parts.push(...this._rewardExtraBlocks(child));
    if (child.sick_today) {
      parts.push(html`<div class="tm-care tm-care-sick" role="status">
        <span class="ic">🤒</span><span><b>${this._t("child.sick_title")}</b><br>${this._t("child.sick_body")}</span></div>`);
    }
    // Home and away: away today, with the day they are back.
    if (child.away_today) {
      const back = this._awayBackText(typeof child.away_today === "string" ? child.away_today : "");
      parts.push(html`<div class="tm-care tm-care-away" role="status">
        <span class="ic">🧳</span><span><b>${this._t("child.away_title")}</b>${back ? html`<br>${back}` : ""}</span></div>`);
    }
    for (const offer of child.redemptions || []) {
      parts.push(html`<div class="tm-care tm-care-redeem" role="note">
        <span class="ic">🤝</span><span><b>${this._t("child.redeem_title")}</b><br>${this._t("child.redeem_body", {
          chore: offer.chore_name, points: __tmNum(this.hass, offer.points), date: this._shortDate(offer.expires) })}</span></div>`);
    }
    // Reward fulfilment (#1098): what this child is still owed, with "Got it!".
    for (const o of child.owed_rewards || []) {
      const n = Number(o.days_owed) || 0;
      const since = n <= 0 ? this._t("child.owed_today") : this._t(n === 1 ? "child.owed_days_one" : "child.owed_days", { count: n });
      parts.push(html`<div class="tm-care tm-care-owed" role="note">
        <span class="ic"><ha-icon icon="${o.reward_icon || "mdi:gift"}"></ha-icon></span>
        <span class="tm-owed-body"><b>${o.from_name ? this._t("child.gift_title", { name: o.from_name, reward: o.reward_name }) : this._t("child.owed_title")}</b><br>${o.from_name ? since : html`${o.reward_name} · ${since}`}</span>
        <button type="button" class="tm-goal-change tm-owed-got" ?disabled=${this._loading[`owed_${o.claim_id}`]}
          @click=${() => this._gotReward(child, o)}>${this._t("child.owed_got_it")}</button>
      </div>`);
    }
    // Appeals: what this child may ask a second look at, and how it went.
    if (this.config.show_appeals !== false) {
      for (const a of child.appeals || []) {
        const key = a.status === "open" ? "child.appeal_waiting" : a.status === "overturned" ? "child.appeal_overturned" : "child.appeal_upheld";
        parts.push(html`<div class="tm-care tm-care-appeal ${a.status}" role="status">
          <span class="ic">⚖️</span><span><b>${this._t(key, { name: a.item_name })}</b>${a.note ? html`<br>“${a.note}”` : ""}</span></div>`);
      }
      for (const item of child.appealable || []) {
        parts.push(html`<div class="tm-care tm-care-appealable" role="note">
          <span class="ic">⚖️</span>
          <span class="tm-appeal-body"><b>${this._t(`child.appeal_item_${item.kind}`, { name: item.name, points: __tmNum(this.hass, item.points) })}</b><br>${this._t("child.appeal_hint")}</span>
          <button type="button" class="tm-goal-change" @click=${() => this._openAppealSheet(child, item)}>${this._t("child.appeal_button")}</button>
        </div>`);
      }
    }
    // Personal bests (#1099): records beaten today, for the rest of the day.
    const bests = child.personal_bests;
    if (bests && this.config.show_personal_bests !== false && Array.isArray(bests.new_today) && bests.new_today.length) {
      const pointsName = this._pointsNameFor(child);
      const lines = bests.new_today.map((key) => {
        const rec = bests[key] || {};
        return `${this._t(`child.record_${key}`, { points_name: pointsName })}: ${rec.value}`;
      });
      parts.push(html`<div class="tm-care tm-care-record" role="status">
        <span class="ic">🏆</span><span><b>${this._t("child.record_title")}</b><br>${lines.join(" · ")}</span></div>`);
    }
    const goal = child.weekly_goal;
    if (goal && this.config.show_weekly_goal !== false) {
      if (!goal.target) {
        parts.push(html`<button type="button" class="tm-care tm-care-goal tm-goal-set" @click=${() => this._openGoalSheet(child)}>
          <span class="ic">🎯</span><span><b>${this._t("child.goal_set_title")}</b><br>${goal.bonus
            ? this._t("child.goal_set_body", { bonus: __tmNum(this.hass, goal.bonus) }) : this._t("child.goal_set_body_plain")}</span></button>`);
      } else {
        const pct = Math.min(100, Math.round(((goal.earned || 0) / goal.target) * 100));
        parts.push(html`<div class="tm-care tm-care-goal ${goal.reached ? "reached" : ""}">
          <span class="ic">🎯</span>
          <span class="tm-goal-body">
            <b>${goal.reached ? (goal.bonus ? this._t("child.goal_reached", { bonus: __tmNum(this.hass, goal.bonus) }) : this._t("child.goal_reached_plain")) : _ltrNums(this._t("child.goal_progress", { earned: __tmNum(this.hass, goal.earned || 0), target: __tmNum(this.hass, goal.target) }))}</b>
            <span class="tm-goal-bar" role="progressbar" aria-valuenow="${pct}" aria-valuemin="0" aria-valuemax="100"><i style="width:${pct}%"></i></span>
          </span>
          <button type="button" class="tm-goal-change" @click=${() => this._openGoalSheet(child)}>${this._t("child.goal_change")}</button>
        </div>`);
      }
    }
    // The reminder sheet opens from a chore row, so it renders even with no strips.
    if (!parts.length) return this._renderReminderSheet();
    // The strips carry fixed light colours, so dark mode swaps in a dark set.
    // Checked here rather than through data-tm-dark, which classic never gets.
    const dark = !!(window.__taskmate_design && window.__taskmate_design.isDark && window.__taskmate_design.isDark(this.hass, this));
    return html`<div class="tm-care-wrap ${mode} ${dark ? "dark" : ""}">${parts}</div>${this._renderGoalSheet()}${this._renderAppealSheet()}${this._renderReminderSheet()}`;
  }

  _clockTime(iso) {
    const d = iso ? new Date(iso) : null;
    if (!d || isNaN(d)) return "";
    return d.toLocaleTimeString(...__tmDateArgs(this.hass, { hour: "2-digit", minute: "2-digit" }, "time"));
  }

  async _siblingCheck(child, check, verdict) {
    const key = `check_${check.completion_id}`;
    if (this._loading[key]) return;
    this._loading = { ...this._loading, [key]: true };
    this.requestUpdate();
    try {
      await this.hass.callService("taskmate", "sibling_check", { child_id: child.id, completion_id: check.completion_id, verdict });
    } catch (err) {
      console.error("sibling_check failed", err);
      this._loading = { ...this._loading, [key]: false };
    }
    this.requestUpdate();
  }

  /* ── Per-chore streaks and child-chosen reminders ───────────────────── */

  _remindersOn() {
    return !!this._attrsNow().chore_reminders && this.config.show_reminders !== false && this.config.pre_reader !== true;
  }

  _hasStreakOrReminder(chore, child, done) {
    if ((Number((child.chore_streaks || {})[chore.id]) || 0) >= 2) return true;
    return !done && this._remindersOn();
  }

  /** "🔥 4 days" on a chore row — shared by the classic and designed rows. */
  _choreStreakTag(chore, child, cls) {
    const streak = Number((child.chore_streaks || {})[chore.id]) || 0;
    return streak >= 2 ? html`<span class="${cls} tm-streak-tag" title="${this._t("child.chore_streak_title", { count: streak })}">🔥 ${this._t("child.chore_streak_days", { count: streak })}</span>` : "";
  }

  /** "🔔 17:30" on an outstanding chore row — shared by the classic and designed rows. */
  _choreReminderBtn(chore, child, done, cls) {
    if (done || !this._remindersOn()) return "";
    const time = (child.reminders || {})[chore.id] || "";
    return html`<button type="button" class="${cls} tm-help-btn tm-remind-btn"
      aria-label="${this._t("child.reminder_title", { chore: chore.name })}"
      @click=${(e) => { e.stopPropagation(); this._openReminderSheet(chore, child); }}>🔔${time ? ` ${__tmClock(this.hass, time)}` : ""}</button>`;
  }

  /**
   * Classic: the reminder bell and "I'm stuck" in a strip of their own under
   * the row. Inside the row they sat on its tap-to-complete surface, so a
   * near miss completed the chore. A span, so the rows' colour cycle holds.
   */
  _classicRowActions(chore, child, done) {
    if (done) return "";
    const bell = this._choreReminderBtn(chore, child, done, "photo-badge");
    const help = this._renderHelp(chore, child, "photo-badge");
    return bell || help ? html`<span class="tm-row-acts">${bell}${help}</span>` : "";
  }

  _toMinutes(hhmm) {
    const m = /^(\d{1,2}):(\d{2})$/.exec(hhmm || "");
    return m ? Number(m[1]) * 60 + Number(m[2]) : null;
  }

  _fromMinutes(mins) {
    return `${String(Math.floor(mins / 60)).padStart(2, "0")}:${String(mins % 60).padStart(2, "0")}`;
  }

  /** On-the-hour times between the parent's bounds (every two hours on a long span). */
  _reminderPresets(bounds) {
    const lo = this._toMinutes(bounds.earliest) ?? 900;
    const hi = this._toMinutes(bounds.latest) ?? 1200;
    const step = hi - lo > 360 ? 120 : 60;
    const out = [];
    for (let m = Math.ceil(lo / 60) * 60; m <= hi && out.length < 6; m += step) out.push(this._fromMinutes(m));
    return out.length ? out : [this._fromMinutes(lo)];
  }

  _openReminderSheet(chore, child) {
    const bounds = this._attrsNow().chore_reminders || {};
    const current = (child.reminders || {})[chore.id] || "";
    this._reminderSheet = { chore, child, current, custom: current || bounds.earliest || "17:00" };
    this.requestUpdate();
  }

  _renderReminderSheet() {
    const sheet = this._reminderSheet;
    if (!sheet) return "";
    const bounds = this._attrsNow().chore_reminders || {};
    const close = () => { this._reminderSheet = null; this.requestUpdate(); };
    return html`
      <div class="photo-overlay" @click=${close}>
        <div class="photo-sheet tm-remind-sheet" role="dialog" aria-modal="true" aria-label="${this._t("child.reminder_title", { chore: sheet.chore.name })}" @click=${(e) => e.stopPropagation()}>
          <div class="photo-title">🔔 ${this._t("child.reminder_title", { chore: sheet.chore.name })}</div>
          <div class="photo-dropzone-hint">${this._t("child.reminder_hint", { earliest: bounds.earliest ? __tmClock(this.hass, bounds.earliest) : "", latest: bounds.latest ? __tmClock(this.hass, bounds.latest) : "" })}</div>
          <div class="tm-goal-chips">
            ${this._reminderPresets(bounds).map(t => html`<button type="button" class="tm-goal-chip ${t === sheet.current ? "on" : ""}"
              ?disabled=${sheet.saving} @click=${() => this._saveReminder(t)}>${__tmClock(this.hass, t)}</button>`)}
          </div>
          <div class="tm-remind-custom">
            <label>${this._t("child.reminder_pick")}
              <input type="time" class="tm-remind-time" .value=${sheet.custom} min="${bounds.earliest || ""}" max="${bounds.latest || ""}"
                     @input=${(e) => { sheet.custom = e.target.value; }}>
            </label>
          </div>
          <div class="photo-btn-row">
            ${sheet.current ? html`<button class="photo-btn ghost" ?disabled=${sheet.saving} @click=${() => this._saveReminder("")}>${this._t("child.reminder_clear")}</button>`
              : html`<button class="photo-btn ghost" @click=${close}>${this._t("child.photo_cancel")}</button>`}
            <button class="photo-btn primary" ?disabled=${sheet.saving} @click=${() => this._saveReminder(sheet.custom)}>🔔 ${this._t("child.reminder_save")}</button>
          </div>
        </div>
      </div>`;
  }

  async _saveReminder(time) {
    const sheet = this._reminderSheet;
    if (!sheet || sheet.saving) return;
    sheet.saving = true;
    this.requestUpdate();
    try {
      await this.hass.callService("taskmate", "set_chore_reminder", { child_id: sheet.child.id, chore_id: sheet.chore.id, time: time || "" });
      this._reminderSheet = null;
    } catch (err) {
      console.error("set_chore_reminder failed", err);
      sheet.saving = false;
      sheet.error = this._errText(err) || String(err);
    }
    this.requestUpdate();
  }

  /* ── Tomorrow preview ────────────────────────────────────────────────── */

  /** Tomorrow's chores, from the backend's own schedule maths. */
  _tomorrowChores(child, allChores) {
    if (this.config.show_tomorrow === false || this.config.pre_reader === true) return [];
    const byId = new Map((allChores || []).map(c => [c.id, c]));
    return (child.tomorrow || []).map(id => byId.get(id)).filter(c => c && this._inRooms(c));
  }

  _showingTomorrow(child, allChores) {
    return this._dayTab === "tomorrow" && this._tomorrowChores(child, allChores).length > 0;
  }

  _renderDayTabs(child, allChores, mode) {
    if (!this._tomorrowChores(child, allChores).length) return "";
    const on = this._showingTomorrow(child, allChores);
    const day = new Date(Date.now() + 86400000).toLocaleDateString(...__tmDateArgs(this.hass, { weekday: "short" }, "now"));
    const pick = (tab) => { this._dayTab = tab; this.requestUpdate(); };
    return html`<div class="tm-day-tabs ${mode}" role="tablist">
      <button type="button" role="tab" class="tm-day-tab ${on ? "" : "on"}" aria-selected="${on ? "false" : "true"}" @click=${() => pick("today")}>${this._t("child.tab_today")}</button>
      <button type="button" role="tab" class="tm-day-tab ${on ? "on" : ""}" aria-selected="${on ? "true" : "false"}" @click=${() => pick("tomorrow")}>${this._t("child.tab_tomorrow", { day })}</button>
    </div>`;
  }

  /** Tomorrow's chores, read-only: nothing here can be ticked until the day. */
  _renderTomorrow(child, allChores, mode) {
    const chores = this._tomorrowChores(child, allChores);
    return html`<div class="tm-tomorrow ${mode}" role="tabpanel">
      ${chores.map(c => html`
        <div class="tm-tomorrow-row" aria-disabled="true" title="${this._t("child.tomorrow_locked")}">
          <span class="tm-tomorrow-glyph">${this._choreGlyph(c)}</span>
          <span class="tm-tomorrow-mid"><span class="tm-tomorrow-name">${c.name}</span>
            <small>+${__tmNum(this.hass, c.effective_points ?? c.points)}${(child.reminders || {})[c.id] ? ` · 🔔 ${__tmClock(this.hass, child.reminders[c.id])}` : ""}</small></span>
          <ha-icon class="tm-tomorrow-lock" icon="mdi:lock-outline"></ha-icon>
        </div>`)}
      <div class="tm-tomorrow-hint">🔒 ${this._t("child.tomorrow_locked")}</div>
    </div>`;
  }

  /* ── Boost windows ──────────────────────────────────────────────────── */

  _attrsNow() {
    return (window.__taskmate_attrs && window.__taskmate_attrs(this.hass, this.config?.entity))
      || this.hass?.states?.[this.config?.entity]?.attributes || {};
  }

  _boosts(child) {
    return window.__taskmate_boosts && child ? window.__taskmate_boosts(this._attrsNow(), child.id) : [];
  }

  _boostMult(chore, child) {
    if (!chore || chore.task_type === "timed" || (chore.auction && chore.auction.child_id)) return 0;
    // Nothing to multiply on an open-ended (0-point) chore.
    if (!(Number(chore.effective_points ?? chore.points) > 0)) return 0;
    const m = window.__taskmate_boost_for ? window.__taskmate_boost_for(this._boosts(child), chore.id) : 0;
    return m > 1 ? m : 0;
  }

  _boostPoints(chore, child) {
    const base = chore.effective_points ?? chore.points;
    const m = this._boostMult(chore, child);
    return m && Number(base) > 0 ? Math.round(Number(base) * m) : base;
  }

  /** Classic row: "+5" or, while boosted, "~~+5~~ +10 ×2". */
  _boostedPoints(chore, child) {
    const base = chore.effective_points ?? chore.points;
    const m = this._boostMult(chore, child);
    if (!m || !(Number(base) > 0)) return html`+${__tmNum(this.hass, base)}`;
    return html`<span class="tm-boost-old">+${__tmNum(this.hass, base)}</span> <b class="tm-boost-new">+${__tmNum(this.hass, Math.round(Number(base) * m))}</b> <span class="tm-boost-x">×${this._fmtMult(m)}</span>`;
  }

  _fmtMult(m) {
    return String(__tmNum(this.hass, Math.round(Number(m) * 10) / 10));
  }

  _clock(ms) {
    return window.__taskmate_clock ? window.__taskmate_clock(ms) : `${Math.ceil(ms / 60000)}m`;
  }

  _boostWhat(boost) {
    const names = boost.chore_names || [];
    if (!names.length) return this._t("child.boost_all_chores");
    return names.length > 2
      ? this._t("child.boost_some_chores", { first: names.slice(0, 2).join(", "), count: names.length - 2 })
      : names.join(", ");
  }

  _boostStart(boost) {
    const d = new Date(boost.startsMs);
    const time = d.toLocaleTimeString(...__tmDateArgs(this.hass, { hour: "2-digit", minute: "2-digit" }, "time"));
    if (d.toDateString() === new Date().toDateString()) return time;
    return `${d.toLocaleDateString(...__tmDateArgs(this.hass, { weekday: "long" }))} ${time}`;
  }

  /* The takeover plays once per device per boost, then the banner carries on. */
  _maybeBoostTakeover(attrs) {
    if (this.config?.show_boost_alert === false || !window.__taskmate_boosts) return;
    const child = (attrs.children || []).find(c => c.id === this.config?.child_id);
    if (!child) return;
    const live = window.__taskmate_boosts(attrs, child.id).find(b => b.status === "active");
    if (this._boostTake && (!live || live.id !== this._boostTake.id)) { this._boostTake = null; this.requestUpdate(); }
    if (!live || this._boostTake || (window.__taskmate_boost_seen && window.__taskmate_boost_seen(live.id))) return;
    this._boostTake = live;
    this.requestUpdate();
  }

  _dismissBoostTakeover() {
    if (this._boostTake && window.__taskmate_boost_mark) window.__taskmate_boost_mark(this._boostTake.id);
    this._boostTake = null;
    this.requestUpdate();
  }

  _renderBoostTakeover() {
    const b = this._boostTake;
    if (!b) return "";
    const names = b.chore_names || [];
    return html`
      <div class="tm-boost-take" role="dialog" aria-modal="true" aria-label="${this._t("child.boost_takeover_title")}" @click=${() => this._dismissBoostTakeover()}>
        <div class="tm-boost-take-in" @click=${(e) => e.stopPropagation()}>
          <div class="tm-boost-take-bolt">⚡</div>
          <div class="tm-boost-take-title">${this._t("child.boost_takeover_title")}</div>
          <div class="tm-boost-take-mult">×${this._fmtMult(b.multiplier)}</div>
          ${names.length ? html`<div class="tm-boost-take-chips">${names.slice(0, 4).map(n => html`<span>${n}</span>`)}${names.length > 4 ? html`<span>+${__tmNum(this.hass, names.length - 4)}</span>` : ""}</div>` : ""}
          <div class="tm-boost-take-sub">${names.length ? this._t("child.boost_takeover_some", { multiplier: this._fmtMult(b.multiplier) }) : this._t("child.boost_takeover_all", { multiplier: this._fmtMult(b.multiplier) })}</div>
          <div class="tm-boost-take-clock">${this._clock(b.endsMs - Date.now())}</div>
          ${b.name ? html`<div class="tm-boost-take-name">${b.name}</div>` : ""}
          <button type="button" class="tm-boost-take-go" @click=${() => this._dismissBoostTakeover()}>${this._t("child.boost_takeover_go")}</button>
        </div>
      </div>`;
  }

  _openAppealSheet(child, item) {
    this._appealSheet = { child, item, message: "" };
    this.requestUpdate();
  }

  _renderAppealSheet() {
    const sheet = this._appealSheet;
    if (!sheet) return "";
    const close = () => { this._appealSheet = null; this.requestUpdate(); };
    return html`
      <div class="photo-overlay" @click=${close}>
        <div class="photo-sheet tm-appeal-sheet" role="dialog" aria-modal="true" aria-label="${this._t("child.appeal_sheet_title")}" @click=${(e) => e.stopPropagation()}>
          <div class="photo-title">⚖️ ${this._t("child.appeal_sheet_title")}</div>
          <div class="photo-dropzone-hint">${this._t(`child.appeal_item_${sheet.item.kind}`, { name: sheet.item.name, points: __tmNum(this.hass, sheet.item.points) })}</div>
          <textarea class="tm-appeal-text" maxlength="200" rows="3" placeholder="${this._t("child.appeal_placeholder")}"
                    .value=${sheet.message} @input=${(e) => { sheet.message = e.target.value; }}></textarea>
          <div class="photo-btn-row">
            <button class="photo-btn ghost" @click=${close}>${this._t("child.photo_cancel")}</button>
            <button class="photo-btn primary" ?disabled=${sheet.sending} @click=${() => this._sendAppeal()}>⚖️ ${this._t("child.appeal_send")}</button>
          </div>
        </div>
      </div>`;
  }

  async _sendAppeal() {
    const sheet = this._appealSheet;
    if (!sheet || sheet.sending) return;
    sheet.sending = true;
    this.requestUpdate();
    try {
      await this.hass.callService("taskmate", "appeal", {
        child_id: sheet.child.id, kind: sheet.item.kind, target_id: sheet.item.target_id, message: (sheet.message || "").trim(),
      });
      this._appealSheet = null;
    } catch (err) {
      console.error("appeal failed", err);
      sheet.sending = false;
    }
    this.requestUpdate();
  }

  _pointsNameFor() {
    const attrs = (window.__taskmate_attrs && window.__taskmate_attrs(this.hass, this.config?.entity))
      || this.hass?.states?.[this.config?.entity]?.attributes || {};
    return attrs.points_name || this._t("common.points");
  }

  /* ── Reward extras ──────────────────────────────────────────────────── */

  /** Points about to expire, gifts from a sibling, a reward to rate and the savings forecast. */
  _rewardExtraBlocks(child) {
    const out = [];
    const exp = child.points_expiry;
    if (exp && exp.points > 0) {
      out.push(html`<div class="tm-care tm-care-expiry" role="status">
        <span class="ic">⏳</span><span><b>${_ltrNums(this._t("child.expiry_title", { points: __tmNum(this.hass, exp.points), points_name: this._pointsNameFor(child), day: this._dayLabel(exp.date) }))}</b><br>${this._t("child.expiry_body")}</span></div>`);
    }
    for (const g of child.gifts || []) {
      out.push(html`<div class="tm-care tm-care-gift" role="note">
        <span class="ic">🎁</span><span><b>${this._t("child.gift_title", { name: g.from_name, reward: g.reward_name })}</b><br>${this._t("child.gift_body")}</span></div>`);
    }
    const rate = (child.rate_rewards || [])[0];
    if (rate) {
      const busy = !!this._loading[`rate_${rate.claim_id}`];
      out.push(html`<div class="tm-care tm-care-rate" role="group" aria-label="${this._t("child.rate_title", { reward: rate.reward_name })}">
        <span class="ic"><ha-icon icon="${rate.reward_icon || "mdi:gift"}"></ha-icon></span>
        <span class="tm-rate-body"><b>${this._t("child.rate_title", { reward: rate.reward_name })}</b></span>
        <span class="tm-rate-stars">${[1, 2, 3].map((n) => html`<button type="button" class="tm-rate-star" ?disabled=${busy}
          aria-label="${this._t("child.rate_stars", { count: n })}" @click=${() => this._rateReward(child, rate, n)}>☆</button>`)}</span>
      </div>`);
    }
    const next = this.config.show_savings_forecast !== false ? this._savingsForecast(child) : null;
    if (next) {
      const r = next.reward;
      // Only a picture uploaded through TaskMate's own image endpoint is shown.
      const pic = typeof r.image_url === "string" && r.image_url.startsWith("/api/taskmate/image/") ? r.image_url : "";
      out.push(html`<div class="tm-care tm-care-forecast" role="note">
        <span class="ic">${pic ? html`<img class="tm-reward-pic" src="${pic}" alt="">` : html`<ha-icon icon="${r.icon || "mdi:gift"}"></ha-icon>`}</span>
        <span class="tm-forecast-body"><b>${r.name} · ${_ltrNums(`${__tmNum(this.hass, next.have)}/${__tmNum(this.hass, next.cost)}`)}</b><br>📈 ${_ltrNums(this._t("child.forecast_body", { rate: next.rate, day: this._dayLabel(next.date) }))}</span>
      </div>`);
    }
    return out;
  }

  /** "Thursday" within the week, else "12 Nov". Accepts an ISO date or a Date. */
  /**
   * A recurring chore's cadence in the child's language — "Every 3 days",
   * "Weekly", "Monthly" — plus when it opens again if the backend knows
   * ("Every 3 days · Next: Friday"), rather than the raw "every 3 days" key
   * (#771). The sensor omits `recurrence` when it is the default weekly.
   */
  _recurrenceLabel(chore) {
    // A chore on set days resting between goes (#1267) has no cadence to
    // name, only the day it is back.
    if (chore._isRecurring === false && chore._recurrenceNextOpen) {
      return this._t("child.recurrence_next", { day: this._dayLabel(chore._recurrenceNextOpen) });
    }
    const rec = chore.recurrence || "weekly";
    const n = /^every_(\d+)_days$/.exec(rec);
    const fixed = { weekly: "weekly", every_2_weeks: "every_2_weeks", monthly: "monthly",
      every_3_months: "every_3_months", every_6_months: "every_6_months" }[rec];
    const cadence = n ? this._t("child.recurrence_every_n_days", { count: Number(n[1]) })
      : fixed ? this._t(`child.recurrence_${fixed}`)
      : this._t("child.recurring");
    return chore._recurrenceNextOpen
      ? `${cadence} · ${this._t("child.recurrence_next", { day: this._dayLabel(chore._recurrenceNextOpen) })}`
      : cadence;
  }

  _dayLabel(when) {
    const d = when instanceof Date ? when : new Date(`${when}T12:00:00`);
    if (isNaN(d)) return String(when || "");
    const days = Math.round((new Date(d).setHours(12, 0, 0, 0) - new Date().setHours(12, 0, 0, 0)) / 86400000);
    return days >= 0 && days <= 6
      ? d.toLocaleDateString(...__tmDateArgs(this.hass, { weekday: "long" }))
      : d.toLocaleDateString(...__tmDateArgs(this.hass, { day: "numeric", month: "short" }));
  }

  /**
   * "At your pace you'll have it on …": the cheapest reward this child can
   * claim but can't afford yet, and when their last fortnight's average
   * earning gets them there. Nothing when they earn ~0 or it's over 60 days off.
   */
  _savingsForecast(child) {
    const rate = Number(child.earn_rate) || 0;
    if (rate < 0.5) return null;
    const have = Math.max(0, Number(child.spendable_balance ?? child.points) || 0);
    const id = String(child.id);
    let best = null;
    for (const r of this._attrsNow().rewards || []) {
      if (r.is_jackpot || r.pool_enabled || r.streak_freeze || r.is_available === false) continue;
      const assigned = Array.isArray(r.assigned_to) ? r.assigned_to.map(String) : [];
      if (assigned.length && !assigned.includes(id)) continue;
      const cost = Number(r.calculated_costs?.[id] ?? r.cost) || 0;
      if (cost <= have) continue;
      if (!best || cost < best.cost) best = { reward: r, cost };
    }
    if (!best) return null;
    const days = Math.ceil((best.cost - have) / rate);
    if (days > 60) return null;
    const date = new Date();
    date.setDate(date.getDate() + days);
    return { ...best, have, rate: Math.max(1, Math.round(rate)), date };
  }

  async _rateReward(child, item, stars) {
    const key = `rate_${item.claim_id}`;
    if (this._loading[key]) return;
    this._loading = { ...this._loading, [key]: true };
    this.requestUpdate();
    try {
      await this.hass.callService("taskmate", "rate_reward", { child_id: child.id, claim_id: item.claim_id, stars });
    } catch (err) {
      console.error("rate_reward failed", err);
    } finally {
      this._loading = { ...this._loading, [key]: false };
      this.requestUpdate();
    }
  }

  async _gotReward(child, owed) {
    const key = `owed_${owed.claim_id}`;
    if (this._loading[key]) return;
    this._loading = { ...this._loading, [key]: true };
    this.requestUpdate();
    try {
      await this.hass.callService("taskmate", "mark_reward_delivered", { claim_id: owed.claim_id, child_id: child.id });
    } catch (err) {
      console.error("mark_reward_delivered failed", err);
    } finally {
      this._loading = { ...this._loading, [key]: false };
      this.requestUpdate();
    }
  }

  /* Personal bests (#1099): confetti the first time this device sees a record
     beaten today — once per child, record and day, shared across cards. */
  _maybeRecordConfetti(attrs) {
    const child = (attrs.children || []).find(c => c.id === this.config?.child_id);
    const fresh = child && child.personal_bests && child.personal_bests.new_today;
    if (!Array.isArray(fresh) || !fresh.length || this.config?.show_personal_bests === false) return;
    const KEY = "taskmate_records_celebrated";
    let seen;
    try { seen = JSON.parse(window.localStorage.getItem(KEY) || "[]") || []; } catch (e) { seen = []; }
    if (!Array.isArray(seen)) seen = [];
    // Also remembered in memory: where storage is blocked (some private modes)
    // the write below fails, and without this every update replayed it.
    const mem = (window.__taskmate_records_seen ||= new Set());
    const ids = fresh.map((k) => `${child.id}:${k}:${(child.personal_bests[k] || {}).date || ""}`)
      .filter((id) => !seen.includes(id) && !mem.has(id));
    if (!ids.length) return;
    ids.forEach((id) => mem.add(id));
    seen.push(...ids);
    try { window.localStorage.setItem(KEY, JSON.stringify(seen.slice(-60))); } catch (e) { /* private mode: once per page load */ }
    this._spawnConfetti();
  }

  // "Back tomorrow", "Back on Friday" within the week, else "Back on 3 Jan".
  _awayBackText(iso) {
    const d = iso ? new Date(`${iso}T12:00:00`) : null;
    if (!d || isNaN(d)) return "";
    const now = new Date();
    const noon = new Date(now.getFullYear(), now.getMonth(), now.getDate(), 12);
    const days = Math.round((d - noon) / 86400000);
    if (days <= 0) return "";
    if (days === 1) return this._t("child.away_back_tomorrow");
    const opts = days < 7 ? { weekday: "long" } : { day: "numeric", month: "short" };
    return this._t("child.away_back_on", { day: d.toLocaleDateString(...__tmDateArgs(this.hass, opts)) });
  }

  _shortDate(iso) {
    const d = iso ? new Date(`${iso}T12:00:00`) : null;
    if (!d || isNaN(d)) return iso || "";
    const today = new Date();
    if (d.toDateString() === today.toDateString()) return this._t("child.redeem_today");
    return d.toLocaleDateString(...__tmDateArgs(this.hass, { weekday: "long" }));
  }

  _openGoalSheet(child) {
    const goal = child.weekly_goal || {};
    const avail = Number(child.week_points_available) || 0;
    this._goalSheet = { child, value: goal.target || (avail ? Math.max(10, Math.round(avail * 0.6 / 10) * 10) : 50), avail };
    this.requestUpdate();
  }

  _renderGoalSheet() {
    const sheet = this._goalSheet;
    if (!sheet) return "";
    const close = () => { this._goalSheet = null; this.requestUpdate(); };
    const set = (v) => { this._goalSheet = { ...sheet, value: Math.max(0, Math.min(100000, Math.round(Number(v) || 0))) }; this.requestUpdate(); };
    const base = sheet.avail || 100;
    const chips = [...new Set([0.25, 0.5, 0.75, 1].map(f => Math.max(5, Math.round(base * f / 5) * 5)))];
    const save = () => this._saveGoalSheet();
    return html`
      <div class="photo-overlay" @click=${close}>
        <div class="photo-sheet tm-goal-sheet" role="dialog" aria-modal="true" aria-label="${this._t("child.goal_sheet_title")}" @click=${(e) => e.stopPropagation()}>
          <div class="photo-title">🎯 ${this._t("child.goal_sheet_title")}</div>
          <div class="photo-dropzone-hint">${sheet.avail ? this._t("child.goal_sheet_hint", { available: sheet.avail }) : ""}</div>
          <div class="tm-goal-chips">
            ${chips.map(v => html`<button type="button" class="tm-goal-chip ${v === sheet.value ? "on" : ""}" @click=${() => set(v)}>${v}</button>`)}
          </div>
          <div class="tm-qty-row">
            <button class="tm-qty-step" aria-label="−" @click=${() => set(sheet.value - 5)}>−</button>
            <input class="tm-qty-input" type="number" min="0" inputmode="numeric" .value=${String(sheet.value)}
                   aria-label="${this._t("child.goal_sheet_title")}" @input=${(e) => set(e.target.value)}>
            <button class="tm-qty-step" aria-label="+" @click=${() => set(sheet.value + 5)}>+</button>
          </div>
          <div class="photo-btn-row">
            <button class="photo-btn ghost" @click=${close}>${this._t("child.photo_cancel")}</button>
            <button class="photo-btn primary" @click=${save}>✓ ${this._t("child.goal_save")}</button>
          </div>
        </div>
      </div>`;
  }

  async _saveGoalSheet() {
    const sheet = this._goalSheet;
    if (!sheet) return;
    this._goalSheet = null;
    this.requestUpdate();
    try {
      await this.hass.callService("taskmate", "set_weekly_goal", { child_id: sheet.child.id, target: sheet.value });
    } catch (err) { console.error("set_weekly_goal failed", err); }
  }

  /**
   * [total, remaining] for the mood check-in's "all done" test. An open-ended
   * placeholder ("I did something extra") is never finished, and a chore not
   * due today or not open yet isn't owed, so neither holds the check-in back.
   */
  _moodCounts(chores, child, todaysCompletions) {
    const owed = (chores || []).filter(c => !c.open_ended && !c._isLockedPreview
      && !(c._hasDueDays && !c._isDueToday) && !c._isRecurrenceLocked && !c._isFirstComeLocked);
    return [owed.length, owed.filter(c => !this._isDoneForToday(c, child, todaysCompletions)).length];
  }

  /* ── All-done moment ─────────────────────────────────────────────────
     Every chore owed today is ticked off: a banner names the child and
     today's total, and the finished rows fold under one disclosure. Zero
     chores owed is "nothing to do", never "all done". Not owed: the
     open-ended "something extra" row, a chore not due today, one in its
     cooldown, one a sibling claimed first, or one already at its weekly
     target. A chore from a later part of the day (locked preview) or one not
     open yet still counts, so the banner never shows with more to come.
     A sick day hides the open chores, so it never reads as all done. */
  _allDoneToday(chores, child, todaysCompletions) {
    if (child?.sick_today || child?.away_today) return false;
    const owed = (chores || []).filter(c => !c.open_ended
      && !(c._hasDueDays && !c._isDueToday) && !c._isRecurrenceLocked
      && !c._isFirstComeLocked && !c._weeklyTargetMet);
    return owed.length > 0
      && owed.every(c => this._isChoreDone(c, child, todaysCompletions).done);
  }

  /** Today's points for this child: paid already, and still with a grown-up. */
  _pointsToday(child, todaysCompletions) {
    let earned = 0;
    let pending = 0;
    for (const c of todaysCompletions || []) {
      if (String(c.child_id) !== String(child.id)) continue;
      const pts = Number(c.points) || 0;
      if (c.approved === false) pending += pts;
      else earned += pts;
    }
    return { earned, pending };
  }

  /* Whether the banner shows and the list folds. The entrance plays only on
     the change from not-done to done while the card is open, never on a
     page load or a re-render, and never under reduced motion. Pre-reader
     tiles stay out: a child who can't read can't use a "Show" button. */
  _allDoneView(chores, child, todaysCompletions, allChores) {
    const done = this._allDoneToday(chores, child, todaysCompletions);
    if (!done) {
      this._allDoneOpen = false;
      this._allDoneEnter = false;
    } else if (this._allDoneWas === false) {
      this._allDoneEnter = true;
    }
    this._allDoneWas = done;
    const banner = done && !this._showingTomorrow(child, allChores);
    const collapsed = banner && !this._allDoneOpen && this.config.pre_reader !== true;
    return { banner, collapsed, list: collapsed ? (chores || []).filter(c => c.open_ended) : chores };
  }

  /** "All done, Mia!" + today's total, the mood check-in, then the disclosure. */
  _renderAllDone(child, chores, todaysCompletions, mode) {
    const { earned, pending } = this._pointsToday(child, todaysCompletions);
    const pointsName = this._pointsNameFor();
    const open = !!this._allDoneOpen;
    const toggle = () => { this._allDoneOpen = !this._allDoneOpen; this.requestUpdate(); };
    return html`
      <div class="tm-alldone ${mode} ${this._allDoneEnter ? "enter" : ""}" role="status">
        <ha-icon class="tm-alldone-ic" icon="mdi:party-popper" aria-hidden="true"></ha-icon>
        <div class="tm-alldone-txt">
          <div class="tm-alldone-title">${child.name
            ? this._t("child.all_done_name", { name: child.name })
            : this._t("child.all_done")}</div>
          ${earned > 0 ? html`<div class="tm-alldone-sub">${this._t("child.all_done_earned",
            { points: __tmNum(this.hass, earned), points_name: pointsName })}</div>` : ""}
          ${pending > 0 ? html`<div class="tm-alldone-sub">${this._t("child.all_done_pending",
            { points: __tmNum(this.hass, pending), points_name: pointsName })}</div>` : ""}
        </div>
      </div>
      ${this._renderMoodStrip(child, ...this._moodCounts(chores, child, todaysCompletions), mode)}
      ${this.config.pre_reader === true ? "" : html`
        <button type="button" class="tm-alldone-toggle ${mode}" aria-expanded="${open ? "true" : "false"}"
          @click=${toggle}>
          <span>${this._t(open ? "child.all_done_hide" : "child.all_done_show")}</span>
          <ha-icon icon="${open ? "mdi:chevron-up" : "mdi:chevron-down"}" aria-hidden="true"></ha-icon>
        </button>`}`;
  }

  /** "Make bed done!": the overlay names the chore it celebrates. A set-time
   *  row celebrates as "<chore>@<time>", so it falls back to the chore id. */
  _celebrationTitle(chores, celebratingId) {
    const id = String(celebratingId ?? "");
    const list = chores || [];
    const chore = list.find(c => String(c.id) === id)
      || list.find(c => String(c.id) === id.split("@")[0]);
    return chore && chore.name
      ? this._t("child.celebration_chore_done", { chore: chore.name })
      : this._t("child.celebration_title");
  }

  /** End-of-day mood check-in, once everything's done (or once said). */
  _renderMoodStrip(child, total, remaining, mode) {
    if (this.config.show_mood === false) return "";
    const said = child.mood_today || (this._moodSent || {})[child.id];
    if (!said && !(total > 0 && remaining === 0)) return "";
    const moods = [["great", "😄"], ["good", "🙂"], ["ok", "😐"], ["sad", "😢"], ["upset", "😠"]];
    if (said) {
      const face = (moods.find(m => m[0] === said) || [])[1] || "🙂";
      return html`<div class="tm-mood ${mode} said">${this._t("child.mood_said", { face })}</div>`;
    }
    const pick = async (mood) => {
      this._moodSent = { ...(this._moodSent || {}), [child.id]: mood };
      this.requestUpdate();
      try {
        await this.hass.callService("taskmate", "log_mood", { child_id: child.id, mood });
      } catch (err) {
        this._moodSent = { ...this._moodSent, [child.id]: "" };
        this.requestUpdate();
      }
    };
    return html`<div class="tm-mood ${mode}" role="group" aria-label="${this._t("child.mood_question")}">
      <div class="q">${this._t("child.mood_question")}</div>
      <div class="faces">${moods.map(([m, f]) => html`<button type="button" class="face" title="${this._t(`child.mood_${m}`)}"
        aria-label="${this._t(`child.mood_${m}`)}" @click=${() => pick(m)}>${f}</button>`)}</div>
    </div>`;
  }

  _renderPhotoCapture() {
    const cap = this._photoCapture;
    if (!cap) return "";
    const chore = cap.chore || {};
    const stop = (e) => e.stopPropagation();
    return html`
      <div class="photo-overlay" @click="${() => this._closePhotoCapture()}">
        <div class="photo-sheet" @click="${stop}">
          <div class="photo-title">📷 ${this._t("child.photo_required_title")}</div>
          <div class="photo-for">${chore.name || ""}</div>

          ${cap.step === "pick" ? html`
            <div class="photo-dropzone" @click="${() => this._triggerPhotoPicker()}">
              <div class="photo-dropzone-icon">📸</div>
              <div class="photo-dropzone-label">${this._t("child.photo_take")}</div>
              <div class="photo-dropzone-hint">${this._t("child.photo_hint")}</div>
            </div>
            ${cap.error ? html`<div class="photo-error">${cap.error}</div>` : ""}
            <button class="photo-cancel" @click="${() => this._closePhotoCapture()}">
              ${this._t("child.photo_cancel")}
            </button>
          ` : ""}

          ${cap.step === "preview" ? html`
            <div class="photo-preview">
              <img src="${cap.previewUrl}" alt="">
              <span class="photo-size-tag">${this._t("child.photo_size_kb", { size: __tmNum(this.hass, cap.sizeKb) })}</span>
            </div>
            <div class="photo-btn-row">
              <button class="photo-btn ghost" @click="${() => this._retakePhoto()}">
                ↺ ${this._t("child.photo_retake")}
              </button>
              <button class="photo-btn primary" @click="${() => this._confirmPhoto()}">
                ✓ ${this._t("child.photo_confirm")}
              </button>
            </div>
            ${cap.error ? html`<div class="photo-error">${cap.error}</div>` : ""}
            <button class="photo-cancel" @click="${() => this._closePhotoCapture()}">
              ${this._t("child.photo_cancel")}
            </button>
          ` : ""}

          ${cap.step === "uploading" ? html`
            <div class="photo-uploading">
              <div class="photo-spinner"></div>
              <div class="photo-uploading-label">${this._t("child.photo_uploading")}</div>
            </div>
          ` : ""}
        </div>
      </div>
    `;
  }

  /** Show a brief, friendly popup (HA snackbar) instead of a raw error. */
  _notifyUndo(message) {
    this.dispatchEvent(new CustomEvent("hass-notification", {
      detail: { message },
      bubbles: true,
      composed: true,
    }));
  }

  /**
   * Parent-only controls are shown to admins and TaskMate parents unless the
   * card sets show_parent_actions: false (#1032) — for a shared kids' dashboard
   * where a parent account stays signed in. The card then behaves exactly as it
   * does for a child. Display only; the services keep their own permission checks.
   */
  _isParent() {
    return this.config?.show_parent_actions !== false && window.__taskmate_is_parent(this.hass);
  }

  /**
   * Why a tap on a done chore was refused. A parent on a card with
   * show_parent_actions: false (the dashboard wizard's "Hide parent buttons",
   * on by default) is told the card has parent buttons off — never "only a
   * parent can undo", which reads as a broken permission to a parent (#1243).
   */
  _undoDeniedMessage() {
    const hidden = this.config?.show_parent_actions === false
      && window.__taskmate_is_parent && window.__taskmate_is_parent(this.hass);
    return this._t(hidden ? "child.undo_parent_actions_hidden" : "child.undo_not_allowed");
  }

  /** True if an error from reject_chore is an authorization/admin rejection. */
  _isUnauthorized(error) {
    const text = `${error?.message || ""} ${error?.code || ""}`.toLowerCase();
    return text.includes("unauthorized") || text.includes("not authorized");
  }

  // ── Child undo (#918) ───────────────────────────────────────────────────
  // The server marks each of today's completions a child may still take back:
  // child_undo_pending (a submission no parent has reviewed) or
  // child_undo_until (an auto-approved one, until that instant). Neither is
  // ever set while the window is 0, so the card then behaves exactly as
  // before. The backend re-checks everything; this only decides what to show.

  _childCanUndo(completion, now = Date.now()) {
    if (!completion || !(completion.completion_id || completion.id)) return false;
    if (completion.child_undo_pending === true) return true;
    const until = Date.parse(completion.child_undo_until || "");
    return Number.isFinite(until) && until > now;
  }

  _latestCompletion(completions) {
    return [...(completions || [])].sort(
      (a, b) => new Date(b.completed_at || 0) - new Date(a.completed_at || 0)
    )[0];
  }

  /** This child's completions that can still be undone, newest first. */
  _childUndoCandidates(child, todaysCompletions, now = Date.now()) {
    if (!child) return [];
    return (todaysCompletions || [])
      .filter(c => c.child_id === child.id && this._childCanUndo(c, now))
      .sort((a, b) => new Date(b.completed_at || 0) - new Date(a.completed_at || 0));
  }

  /** Re-render when the soonest undo window closes, so its button goes away. */
  _scheduleUndoExpiry(attrs) {
    clearTimeout(this._undoExpiryTimer);
    this._undoExpiryTimer = null;
    const childId = this.config?.child_id || attrs?.children?.[0]?.id;
    const now = Date.now();
    const deadlines = (attrs?.todays_completions || [])
      .filter(c => c.child_id === childId)
      .map(c => Date.parse(c.child_undo_until || ""))
      .filter(t => Number.isFinite(t) && t > now);
    if (!deadlines.length) return;
    // setTimeout overflows past ~24.8 days; the window tops out at an hour.
    const wait = Math.min(Math.min(...deadlines) - now + 50, 2 ** 31 - 1);
    this._undoExpiryTimer = setTimeout(() => {
      this._undoExpiryTimer = null;
      this.requestUpdate();
    }, wait);
  }

  /** The "Undo <chore>" strip, shown on every design and in picture mode. */
  _renderChildUndo(child, todaysCompletions) {
    const candidates = this._childUndoCandidates(child, todaysCompletions);
    if (!candidates.length) return "";
    return html`
      <div class="tm-child-undo" role="group" aria-label="${this._t("child.undo_recent")}">
        ${candidates.map(c => html`
          <button type="button" class="tm-child-undo-btn"
            ?disabled=${!!this._loading[`undo_${c.completion_id || c.id}`]}
            @click=${() => this._childUndo(c)}>
            <ha-icon class="tm-rtl-flip" icon="mdi:undo-variant"></ha-icon>
            ${this._t("child.undo_named", { name: c.chore_name || "" })}
          </button>`)}
      </div>`;
  }

  /**
   * Take back one of the child's own completions through taskmate.undo_chore.
   * The service reads the child from the stored completion, so nothing here
   * can point it at a sibling.
   */
  async _childUndo(completion, chore = null, child = null) {
    const completionId = completion?.completion_id || completion?.id;
    if (!completionId) return;
    const key = `undo_${completionId}`;
    if (this._loading[key]) return;
    const rowKey = chore ? (completion.bonus_subtask_id ? `${chore.id}_bonus_${completion.bonus_subtask_id}_${child?.id}` : chore.id) : null;
    this._loading = { ...this._loading, [key]: true, ...(rowKey ? { [rowKey]: true } : {}) };
    this.requestUpdate();
    try {
      await this.hass.callService("taskmate", "undo_chore", { completion_id: completionId });
      this._playSound(this.config.undo_sound || "undo");
      const undoneName = (chore && chore.name) || completion.chore_name;
      if (undoneName) this._announce(this._t("child.sr_undone", { chore: undoneName }));
      // Drop any optimistic tick for what was just undone. A main chore takes
      // its bonus sub-tasks with it; a bonus undo leaves the main chore alone.
      const choreId = completion.chore_id;
      const childId = completion.child_id;
      const next = { ...this._optimisticCompletions };
      if (completion.bonus_subtask_id) {
        delete next[`${choreId}_bonus_${completion.bonus_subtask_id}_${childId}`];
      } else {
        delete next[`${choreId}_${childId}`];
        for (const k of Object.keys(next)) {
          if (k.startsWith(`${choreId}_bonus_`) && k.endsWith(`_${childId}`)) delete next[k];
        }
      }
      this._optimisticCompletions = next;
    } catch (error) {
      console.error("Failed to undo chore completion:", error);
      const message = this._isUnauthorized(error)
        ? this._undoDeniedMessage()
        : this._t("child.error_undo", { message: this._errText(error) });
      this._notifyUndo(message);
    } finally {
      this._loading = { ...this._loading, [key]: false, ...(rowKey ? { [rowKey]: false } : {}) };
      this.requestUpdate();
    }
  }

  async _handleUndo(chore, child, childCompletionsToday) {
    // Check if already loading for this chore (prevent double-clicks during loading)
    if (this._loading[chore.id]) {
      return;
    }

    // Undoing a completion removes already-awarded points, so it is parent-only
    // (this mirrors the parent gate on the reject_chore service). For a non-parent
    // user the call always fails with a raw "Unauthorized" — HA shows its own
    // snackbar and we used to add an error notification on top. Short-circuit
    // with one clear, friendly message and never fire the doomed call.
    // The one exception is a child's own completion still inside the undo
    // window (#918), which goes through the restricted undo_chore service.
    if (!this._isParent()) {
      const latest = this._latestCompletion(childCompletionsToday);
      if (this._childCanUndo(latest)) {
        await this._childUndo(latest, chore, child);
        return;
      }
      this._notifyUndo(this._undoDeniedMessage());
      return;
    }

    // Find the most recent completion for this chore/child to undo
    // Sort by completed_at descending to get the most recent
    const sortedCompletions = [...childCompletionsToday].sort((a, b) => {
      const dateA = new Date(a.completed_at || 0);
      const dateB = new Date(b.completed_at || 0);
      return dateB - dateA;
    });

    const completionToUndo = sortedCompletions[0];
    // Check for completion_id (from sensor) or id (fallback)
    const completionId = completionToUndo?.completion_id || completionToUndo?.id;
    if (!completionToUndo || !completionId) {
      return;
    }

    this._loading = { ...this._loading, [chore.id]: true };
    this.requestUpdate();

    try {
      // Call the reject_chore service to remove the completion
      await this.hass.callService("taskmate", "reject_chore", {
        completion_id: completionId,
      });

      // Play undo sound (sad/descending tone)
      const undoSoundToPlay = this.config.undo_sound || 'undo';
      this._playSound(undoSoundToPlay);
      this._announce(this._t("child.sr_undone", { chore: chore.name }));

      // Clear any optimistic completion data for this chore/child (including bonus sub-tasks)
      const key = `${chore.id}_${child.id}`;
      const newOptimistic = { ...this._optimisticCompletions };
      delete newOptimistic[key];
      // Also clear bonus sub-task optimistic completions
      const bonusPrefix = `${chore.id}_bonus_`;
      const bonusSuffix = `_${child.id}`;
      for (const k of Object.keys(newOptimistic)) {
        if (k.startsWith(bonusPrefix) && k.endsWith(bonusSuffix)) delete newOptimistic[k];
      }
      this._optimisticCompletions = newOptimistic;

    } catch (error) {
      console.error("Failed to undo chore completion:", error);

      // Fallback for the rare case an undo still fails (e.g. a parent hit a
      // genuine error). Show a single transient popup, not a sticky bell
      // notification. An auth rejection gets the same friendly wording as the
      // pre-check above.
      const message = this._isUnauthorized(error)
        ? this._undoDeniedMessage()
        : this._t("child.error_undo", { message: this._errText(error) });
      this._notifyUndo(message);
    } finally {
      this._loading = { ...this._loading, [chore.id]: false };
      this.requestUpdate();
    }
  }

  /* Surprise inspections (#981). The overview sensor carries a child's
     inspections for today (`child.inspections`): an open one only when the
     child was told, a pass / fail / redo decided today. Every helper below is
     called from BOTH render paths (classic render() and _renderDesigned /
     _designChoreMeta / the designed row builders), and the pass celebration
     is triggered from updated(), which runs for every design. */
  _inspectionsOf(child) {
    return (child && Array.isArray(child.inspections)) ? child.inspections : [];
  }

  _inspectionFor(chore, child) {
    return this._inspectionsOf(child).find(i => i.chore_id === chore.id) || null;
  }

  _inspLeft(iso) {
    const ms = new Date(iso).getTime() - Date.now();
    if (!Number.isFinite(ms)) return "";
    const mins = Math.max(0, Math.ceil(ms / 60000));
    // "1 h 5 min" in the child's language (the screen-time duration words).
    return this._screenTime(mins);
  }

  _renderInspectionBanners(child, designed, pointsName) {
    const items = this._inspectionsOf(child);
    if (!items.length) return "";
    return html`${items.map(i => {
      const name = i.name || "";
      let icon = "mdi:magnify-scan";
      let title;
      let sub;
      if (i.status === "open") {
        title = this._t("inspection.coming_title");
        sub = this._t("inspection.coming_sub", { name, time: this._inspLeft(i.until), bonus: __tmNum(this.hass, i.bonus), points_name: pointsName });
      } else if (i.status === "passed") {
        icon = "mdi:check-decagram";
        title = this._t("inspection.passed_title", { bonus: __tmNum(this.hass, i.bonus), points_name: pointsName });
        sub = i.note
          ? this._t("inspection.passed_sub_note", { name, note: i.note })
          : this._t("inspection.passed_sub", { name });
      } else if (i.status === "redo") {
        icon = "mdi:restore";
        title = this._t("inspection.redo_title", { name });
        sub = this._t("inspection.redo_sub", { points: __tmNum(this.hass, i.points || 0), points_name: pointsName });
      } else {
        title = this._t("inspection.nope_title");
        sub = this._t("inspection.nope_sub", { name });
      }
      return html`
        <div class="tm-insp-banner ${designed ? "designed" : ""} is-${i.status}" role="status">
          <span class="tm-insp-bi"><ha-icon icon="${icon}"></ha-icon></span>
          <div class="tm-insp-bt">
            <span class="tm-insp-title">${title}</span>
            <span class="tm-insp-sub">${sub}</span>
          </div>
        </div>`;
    })}`;
  }

  /** Extra class for the chore a printed QR code opened this page for (see
   *  __taskmate_scanned_chore). It only points the chore out: the child still
   *  taps Done. Empty on a page that was not opened from a code. */
  _scanClass(chore) {
    const id = window.__taskmate_scanned_chore ? window.__taskmate_scanned_chore() : "";
    return id && chore && chore.id === id ? "tm-scanned" : "";
  }

  /** Bring the scanned chore into view, once, the first time it is drawn. */
  _revealScanned() {
    if (this._scanShown || !window.__taskmate_scanned_chore || !window.__taskmate_scanned_chore()) return;
    const row = this.renderRoot && this.renderRoot.querySelector && this.renderRoot.querySelector(".tm-scanned");
    if (!row) return;
    this._scanShown = true;
    try { row.scrollIntoView({ block: "center" }); } catch (_e) { /* old WebView */ }
  }

  /** Extra class for a chore row under inspection (dashed amber / gold). */
  _inspectionRowClass(chore, child) {
    const i = this._inspectionFor(chore, child);
    if (!i) return "";
    return i.status === "open" ? "tm-insp-row-open" : i.status === "passed" ? "tm-insp-row-passed" : "";
  }

  _pointsIcon() {
    const attrs = (window.__taskmate_attrs && window.__taskmate_attrs(this.hass, this.config?.entity))
      || this.hass?.states?.[this.config?.entity]?.attributes || {};
    return attrs.points_icon || "mdi:star";
  }

  _renderInspectionTag(chore, child) {
    const i = this._inspectionFor(chore, child);
    if (!i) return "";
    const tags = {
      open: ["mdi:magnify-scan", this._t("inspection.tag_open")],
      passed: [this._pointsIcon(), this._t("inspection.tag_passed", { bonus: __tmNum(this.hass, i.bonus) })],
      redo: ["mdi:restore", this._t("inspection.tag_redo")],
      failed: ["mdi:magnify-scan", this._t("inspection.tag_failed")],
    };
    const [icon, label] = tags[i.status] || tags.failed;
    return html`<span class="tm-insp-tag is-${i.status}"><ha-icon icon="${icon}"></ha-icon>${label}</span>`;
  }

  /** The parent's "what needs fixing" under a chore sent back to redo. */
  _renderInspectionNote(chore, child, cls) {
    const i = this._inspectionFor(chore, child);
    if (!i || i.status !== "redo" || !i.note) return "";
    return html`<div class="${cls}" role="note"><ha-icon icon="mdi:information-outline"></ha-icon> “${i.note}”</div>`;
  }

  /* The pass celebration plays once per inspection on this device — the next
     time the card loads after the pass, not on every hass update. */
  _maybeInspectionCelebration(attrs) {
    const child = (attrs.children || []).find(c => c.id === this.config?.child_id);
    const passed = this._inspectionsOf(child).filter(i => i.status === "passed" && i.id);
    if (!passed.length || this._inspCelebration) return;
    const KEY = "taskmate_inspections_celebrated";
    let seen;
    try { seen = JSON.parse(window.localStorage.getItem(KEY) || "[]") || []; } catch (e) { seen = []; }
    if (!Array.isArray(seen)) seen = [];
    const next = passed.find(i => !seen.includes(i.id));
    if (!next) return;
    seen.push(next.id);
    try { window.localStorage.setItem(KEY, JSON.stringify(seen.slice(-50))); } catch (e) { /* private mode: plays each load */ }
    this._inspCelebration = next;
    this._spawnConfetti();
  }

  _renderInspectionCelebration(pointsIcon) {
    const i = this._inspCelebration;
    if (!i) return "";
    const close = () => { this._inspCelebration = null; this.requestUpdate(); };
    return html`
      <div class="celebration-overlay tm-insp-cele-ov" @click=${close}>
        <div class="tm-insp-cele" role="dialog" aria-label="${this._t("inspection.celebrate_title")}" @click=${(e) => e.stopPropagation()}>
          <div class="tm-insp-cele-mag"><ha-icon icon="mdi:magnify-scan"></ha-icon></div>
          <div class="tm-insp-cele-title">${this._t("inspection.celebrate_title")}</div>
          <div class="tm-insp-cele-msg">${this._t("inspection.celebrate_sub", { name: i.name || "" })}</div>
          <div class="tm-insp-cele-big">+${__tmNum(this.hass, i.bonus || 0)} <ha-icon icon="${pointsIcon || "mdi:star"}"></ha-icon></div>
          ${i.note ? html`<div class="tm-insp-cele-note">“${i.note}”</div>` : ""}
          <button class="tm-insp-cele-btn" @click=${close}>${this._t("inspection.celebrate_ok")}</button>
        </div>
      </div>`;
  }

  /* Birthday mode (#924). The backend only sends `child.birthday` on the day
     ({multiplier, age?, chores_off?}). Confetti is fired from updated(), which
     runs for every design, and the banner helper is called from BOTH render
     paths — the classic branch alone would leave it invisible on the others. */
  _maybeBirthdayConfetti(attrs) {
    const child = (attrs.children || []).find(c => c.id === this.config?.child_id);
    if (!child || !child.birthday) return;
    const once = window.__taskmate_birthday_once;
    if (once && once(this.hass, child.id)) this._spawnConfetti();
  }

  _renderBirthdayBanner(child, designed) {
    const b = child && child.birthday;
    if (!b) return "";
    const greeting = b.age != null
      ? this._t("birthday.banner_age", { name: child.name, age: b.age })
      : this._t("birthday.banner", { name: child.name });
    const mult = Number(b.multiplier) || 1;
    const details = [
      mult > 1 ? this._t("birthday.multiplier", { multiplier: mult }) : "",
      b.chores_off ? this._t("birthday.day_off") : "",
    ].filter(Boolean).join(" · ");
    return html`
      <div class="${designed ? "tmd-birthday" : "birthday-banner"}" role="status">
        <ha-icon icon="mdi:cake-variant"></ha-icon>
        <div class="bday-text">
          <span class="bday-title">${greeting}</span>
          ${details ? html`<span class="bday-sub">${details}</span>` : ""}
        </div>
      </div>`;
  }

  /**
   * How this child's card is dressed. Header: an explicit header_color wins,
   * else the child's own colour (#1078), else `fallback`; the colour is made
   * legible under white text for the design. `tint` is the child's colour when
   * it applies (progress bars, confetti). A season (on in Settings, not opted
   * out with `seasonal: false`) lays its gradient over the header.
   */
  /**
   * Banner ink for the band _look() paints: the season's gradient or the
   * header colour. Called from BOTH render paths. Playroom's band here fades
   * to a deeper shade, not toward white, so it is judged as painted.
   */
  _headerInk(look, design) {
    const d = window.__taskmate_design;
    if (d && d.headerInk) d.headerInk(this, look.season ? look.season.grad : look.hd, design === "playroom" ? "" : design);
  }

  _look(child, attrs, design, fallback) {
    const d = window.__taskmate_design;
    const own = !this._explicitHeader && child && child.color && d && d.childColour
      ? d.childColour(child.color, design) : "";
    const season = window.__taskmate_season ? window.__taskmate_season(attrs, this.config) : null;
    return { hd: own || _safeColor(this.config?.header_color, fallback), tint: own, season };
  }

  /* ── Kid onboarding tour ────────────────────────────────────────────────
     Called from BOTH render paths (classic render() and _renderDesigned), so
     every design gets it. The tour itself is the shared <taskmate-tour>
     element (taskmate-tour.js); this card only says which of its own
     elements each step points at, for every design's markup. */
  _tourAnchor(key) {
    const TICK_ROWS = '.chore-card:not(.bonus-subtask):not(.completed)[aria-disabled="false"], '
      + ".timed-chore-card:not(.loading), "
      + ".tmd-chore:not(.done):not(.dimmed), .tmd-quest:not(.done):not(.dimmed), .tmd-check:not(.done):not(.dimmed)";
    const root = this.shadowRoot;
    if (!root) return null;
    // Only something actually on screen counts: a hidden element would
    // spotlight an empty box.
    const vis = (sel) => {
      const el = root.querySelector(sel);
      return el && el.getClientRects && el.getClientRects().length ? el : null;
    };
    const first = (sel, ok) => {
      for (const el of root.querySelectorAll(sel)) {
        if (el.getClientRects && el.getClientRects().length && ok(el)) return el;
      }
      return null;
    };
    const rewards = ".tm-care-forecast, .tm-care-goal";
    switch (key) {
      case "hello":
        return vis(".card-header, .tmd-hd");
      case "tick":
        // The first chore the child can tick RIGHT NOW, read off the control
        // the card rendered rather than re-deriving the rules: the classic
        // row is itself the button (aria-disabled), a designed row must not
        // be dimmed (preview, elapsed, not due today) and must carry an
        // enabled Done button, a timed card an enabled start/resume. With no
        // such chore the step is skipped, never pointed at a locked row.
        return first(TICK_ROWS, (el) => el.classList.contains("chore-card")
          || !!el.querySelector("button.btn:not([disabled]), .timer-btn.start:not([disabled]), .timer-btn.resume:not([disabled])"));
      case "pre_tick":
        return first(".pre-tile:not(.done):not([disabled])", () => true);
      case "points":
      case "pre_points":
        // Classic shows the balance in the header; the designed headers
        // don't, so there it's the first chore's "+N" instead.
        return vis(".points-display")
          || vis(".pre-tile-stars, .pre-tile-points, .tmd-chore .chip.soft, .q-xp, .c-pts");
      case "streak":
        return vis(".tm-streak-tag, .freeze-badge, .tmd-freeze");
      case "rewards":
      case "pre_rewards":
        return vis(rewards);
      default:
        return null;
    }
  }

  _renderTour(child, attrs, design) {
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
      preReader: this.config.pre_reader === true,
      resolve: (k) => this._tourAnchor(k),
      t: (k, p) => this._t(k, p),
      params: { name: child.name, points_name: attrs.points_name || this._t("common.stars") },
      pointsIcon: attrs.points_icon || "mdi:star",
      speak: !!tour.speak,
      autoRead: !!tour.auto,
      design: (this.getAttribute && this.getAttribute("data-tm-design")) || design,
      dark: !!(d && d.isDark && d.isDark(this.hass, this)),
      // Step aside while the card celebrates, so the popup isn't drawn over
      // a second dark layer; the tour comes back on the same step. The same
      // while a multipart chore's checklist sheet (#1253) is open, so the
      // bubble never sits on top of the steps the child is ticking.
      paused: !!(this._celebrating || this._inspCelebration || (this._confetti && this._confetti.length)
        || this._stepsSheet),
      onSpeak: (k) => T.speak(this.hass, childId, k),
      onFinish: (status, step) => this._finishTour(childId, status, step),
    }}></taskmate-tour>`;
  }

  _finishTour(childId, status, step) {
    const T = window.__taskmate_tour;
    this._tourClosed = { ...(this._tourClosed || {}), [childId]: true };
    this._tourFor = null;
    if (T) {
      // This browser first, so a shared tablet won't replay it even if the
      // write below is slow or the connection is down.
      T.writeFlag(childId, status, step);
      T.mark(this.hass, childId, status, step);
    }
    this.requestUpdate();
  }

  /** `density: compact` slims the rows so more fit on a phone. */
  _compact() {
    return this.config?.density === "compact";
  }

  /* `style` is the child's own tick-off animation (celebration_style); every
     other celebration passes none and gets the season's effect or confetti. */
  _spawnConfetti(style) {
    // show_confetti: false (or the "Taking ownership" stage, #1262) keeps
    // tick-offs calm: no burst at all.
    if (this.config && this.config.show_confetti === false) return;
    const fx = window.__taskmate_fx;
    const attrs = this._attrsNow ? this._attrsNow() : {};
    const child = (attrs.children || []).find(c => c.id === this.config?.child_id);
    const look = this._look(child, attrs, this.getAttribute?.("data-tm-design") || "classic", "");
    this._fxTint = look.tint;
    if (fx) {
      const burst = fx.spawn(fx.pick(style, look.season));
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

    // Clear confetti after animation
    setTimeout(() => {
      this._confetti = [];
      this.requestUpdate();
    }, 3500);
  }

  _closeCelebration() {
    this._celebrating = null;
    this._celebrationWeeklyBonus = 0;
    this.requestUpdate();
  }
}

// Register the cards
customElements.define("taskmate-child-card", TaskMateChildCard);

// Register with Home Assistant
// The card picker reads name and description each time it opens, so they
// are getters: the picker shows them in the user's language (English if
// the translations have not loaded).
const _tmPick = (key, en) => (window.__taskmate_picker_text ? window.__taskmate_picker_text(key, en) : en);
window.customCards = window.customCards || [];
window.customCards.push({
  type: "taskmate-child-card",
  get name() { return _tmPick("child.card_name", "TaskMate Child Card"); },
  get description() { return _tmPick("child.card_description", "A fun, kid-friendly card for children to complete their chores!"); },
  preview: true,
  getEntitySuggestion: (hass, entityId) =>
    window.__taskmate_suggest(hass, entityId, "taskmate-child-card", "overview"),
});

// Version is injected by the HA resource URL (?v=x.x.x) and read from the DOM
const _tmVersion = new URLSearchParams(
  Array.from(document.querySelectorAll('script[src*="/taskmate-child-card.js"]'))
    .map(s => s.src.split("?")[1]).find(Boolean) || ""
).get("v") || "?";
console.info(
  "%c TASKMATE CHILD CARD %c v" + _tmVersion + " ",
  "background:#9b59b6;color:white;font-weight:bold;padding:2px 4px;border-radius:4px 0 0 4px;",
  "background:#2c3e50;color:white;font-weight:bold;padding:2px 4px;border-radius:0 4px 4px 0;"
);

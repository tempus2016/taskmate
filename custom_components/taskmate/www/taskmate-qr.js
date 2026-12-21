/**
 * TaskMate QR code encoder: draws the codes on the printable QR chore sheet.
 *
 * Written for this project, with no outside service, no CDN and no library:
 * the sheet has to print on a Home Assistant that has no internet at all.
 *
 * Deliberately small. It does the one job the sheet needs:
 *   - byte mode only (the text is a web address, encoded as UTF-8),
 *   - error correction level M only,
 *   - versions 1 to 13 (up to 331 bytes; a chore link is about 100).
 *
 * Follows ISO/IEC 18004: data codewords, Reed-Solomon error correction,
 * block interleaving, function patterns, the eight masks with the standard
 * penalty score, and the BCH-protected format and version information.
 *
 * Exposed as window.__taskmate_qr (pure functions, unit-tested in node
 * against matrices from an independent encoder). No ES module imports, like
 * the other shared layers.
 */
(function () {
  const g = typeof window !== "undefined" ? window : globalThis;
  if (g.__taskmate_qr) return;

  const MAX_VERSION = 13;

  // Level M block layout per version: [error correction codewords per block,
  // blocks in group 1, data codewords in each, blocks in group 2, data
  // codewords in each]. Index 0 is unused.
  const BLOCKS_M = [
    null,
    [10, 1, 16, 0, 0],
    [16, 1, 28, 0, 0],
    [26, 1, 44, 0, 0],
    [18, 2, 32, 0, 0],
    [24, 2, 43, 0, 0],
    [16, 4, 27, 0, 0],
    [18, 4, 31, 0, 0],
    [22, 2, 38, 2, 39],
    [22, 3, 36, 2, 37],
    [26, 4, 43, 1, 44],
    [30, 1, 50, 4, 51],
    [22, 6, 36, 2, 37],
    [22, 8, 37, 1, 38],
  ];

  // Centres of the alignment patterns per version.
  const ALIGNMENT = [
    null, [], [6, 18], [6, 22], [6, 26], [6, 30], [6, 34],
    [6, 22, 38], [6, 24, 42], [6, 26, 46], [6, 28, 50], [6, 30, 54], [6, 32, 58], [6, 34, 62],
  ];

  // GF(256) tables for Reed-Solomon, primitive polynomial x^8+x^4+x^3+x^2+1.
  const EXP = new Uint8Array(512);
  const LOG = new Uint8Array(256);
  (function () {
    let x = 1;
    for (let i = 0; i < 255; i++) {
      EXP[i] = x;
      LOG[x] = i;
      x <<= 1;
      if (x & 0x100) x ^= 0x11d;
    }
    for (let i = 255; i < 512; i++) EXP[i] = EXP[i - 255];
  })();

  const gfMul = (a, b) => (a === 0 || b === 0 ? 0 : EXP[LOG[a] + LOG[b]]);

  /** Generator polynomial of the given degree, highest power first, without the leading 1. */
  function rsGenerator(degree) {
    let poly = [1];
    for (let i = 0; i < degree; i++) {
      const next = new Array(poly.length + 1).fill(0);
      for (let j = 0; j < poly.length; j++) {
        next[j] ^= poly[j];
        next[j + 1] ^= gfMul(poly[j], EXP[i]);
      }
      poly = next;
    }
    return poly.slice(1);
  }

  /** The error correction codewords for one block of data. */
  function rsRemainder(data, degree) {
    const gen = rsGenerator(degree);
    const rem = new Array(degree).fill(0);
    for (const byte of data) {
      const factor = byte ^ rem.shift();
      rem.push(0);
      for (let i = 0; i < degree; i++) rem[i] ^= gfMul(gen[i], factor);
    }
    return rem;
  }

  /** UTF-8 bytes of a string, without TextEncoder (absent on very old WebViews). */
  function utf8(text) {
    const out = [];
    const s = String(text == null ? "" : text);
    for (let i = 0; i < s.length; i++) {
      let c = s.codePointAt(i);
      if (c > 0xffff) i++;
      // A lone surrogate cannot be encoded: use the replacement character.
      if (c >= 0xd800 && c <= 0xdfff) c = 0xfffd;
      if (c < 0x80) out.push(c);
      else if (c < 0x800) out.push(0xc0 | (c >> 6), 0x80 | (c & 63));
      else if (c < 0x10000) out.push(0xe0 | (c >> 12), 0x80 | ((c >> 6) & 63), 0x80 | (c & 63));
      else out.push(0xf0 | (c >> 18), 0x80 | ((c >> 12) & 63), 0x80 | ((c >> 6) & 63), 0x80 | (c & 63));
    }
    return out;
  }

  const dataCodewords = (version) => {
    const b = BLOCKS_M[version];
    return b[1] * b[2] + b[3] * b[4];
  };

  /** How many bytes of text a version holds (mode and length headers taken off). */
  function capacity(version) {
    const bits = dataCodewords(version) * 8 - 4 - (version < 10 ? 8 : 16);
    return Math.floor(bits / 8);
  }

  /** The smallest version that holds `byteLength` bytes, or 0 when none does. */
  function versionFor(byteLength) {
    for (let v = 1; v <= MAX_VERSION; v++) if (byteLength <= capacity(v)) return v;
    return 0;
  }

  /** Data codewords for the text: header, bytes, terminator and padding. */
  function buildData(bytes, version) {
    const total = dataCodewords(version);
    const bits = [];
    const push = (value, length) => {
      for (let i = length - 1; i >= 0; i--) bits.push((value >> i) & 1);
    };
    push(4, 4); // byte mode
    push(bytes.length, version < 10 ? 8 : 16);
    for (const b of bytes) push(b, 8);
    push(0, Math.min(4, total * 8 - bits.length));
    while (bits.length % 8) bits.push(0);
    const out = [];
    for (let i = 0; i < bits.length; i += 8) {
      let byte = 0;
      for (let j = 0; j < 8; j++) byte = (byte << 1) | bits[i + j];
      out.push(byte);
    }
    for (let pad = 0xec; out.length < total; pad ^= 0xec ^ 0x11) out.push(pad);
    return out;
  }

  /** Split into blocks, add error correction, and interleave into the final stream. */
  function interleave(data, version) {
    const [ecLen, n1, k1, n2, k2] = BLOCKS_M[version];
    const blocks = [];
    let at = 0;
    for (let i = 0; i < n1 + n2; i++) {
      const size = i < n1 ? k1 : k2;
      const block = data.slice(at, at + size);
      at += size;
      blocks.push({ data: block, ec: rsRemainder(block, ecLen) });
    }
    const out = [];
    const longest = Math.max(k1, k2);
    for (let i = 0; i < longest; i++) {
      for (const b of blocks) if (i < b.data.length) out.push(b.data[i]);
    }
    for (let i = 0; i < ecLen; i++) {
      for (const b of blocks) out.push(b.ec[i]);
    }
    return out;
  }

  /** BCH remainder used by the format and version information. */
  function bch(value, poly) {
    const polyBits = 32 - Math.clz32(poly);
    let rem = value << (polyBits - 1);
    while (32 - Math.clz32(rem) >= polyBits) rem ^= poly << (32 - Math.clz32(rem) - polyBits);
    return rem;
  }

  const MASKS = [
    (r, c) => (r + c) % 2 === 0,
    (r) => r % 2 === 0,
    (_r, c) => c % 3 === 0,
    (r, c) => (r + c) % 3 === 0,
    (r, c) => (Math.floor(r / 2) + Math.floor(c / 3)) % 2 === 0,
    (r, c) => ((r * c) % 2) + ((r * c) % 3) === 0,
    (r, c) => (((r * c) % 2) + ((r * c) % 3)) % 2 === 0,
    (r, c) => (((r + c) % 2) + ((r * c) % 3)) % 2 === 0,
  ];

  /** Empty grid with every function pattern drawn; `reserved` marks cells data may not use. */
  function baseGrid(version) {
    const size = version * 4 + 17;
    const modules = Array.from({ length: size }, () => new Array(size).fill(false));
    const reserved = Array.from({ length: size }, () => new Array(size).fill(false));
    const set = (r, c, dark) => {
      if (r < 0 || c < 0 || r >= size || c >= size) return;
      modules[r][c] = !!dark;
      reserved[r][c] = true;
    };

    // Finder patterns with their light separators.
    for (const [r0, c0] of [[0, 0], [0, size - 7], [size - 7, 0]]) {
      for (let r = -1; r <= 7; r++) {
        for (let c = -1; c <= 7; c++) {
          const ring = Math.max(Math.abs(r - 3), Math.abs(c - 3));
          set(r0 + r, c0 + c, ring !== 2 && ring <= 3);
        }
      }
    }

    // Alignment patterns, except where a finder pattern already sits.
    const centres = ALIGNMENT[version];
    for (const r0 of centres) {
      for (const c0 of centres) {
        if (reserved[r0][c0]) continue;
        for (let r = -2; r <= 2; r++) {
          for (let c = -2; c <= 2; c++) set(r0 + r, c0 + c, Math.max(Math.abs(r), Math.abs(c)) !== 1);
        }
      }
    }

    // Timing patterns.
    for (let i = 8; i < size - 8; i++) {
      if (!reserved[6][i]) set(6, i, i % 2 === 0);
      if (!reserved[i][6]) set(i, 6, i % 2 === 0);
    }

    // Format information cells (filled in once the mask is known) and the dark module.
    for (let i = 0; i < 9; i++) {
      if (!reserved[8][i]) set(8, i, false);
      if (!reserved[i][8]) set(i, 8, false);
    }
    for (let i = 0; i < 8; i++) {
      set(8, size - 1 - i, false);
      set(size - 1 - i, 8, false);
    }
    set(size - 8, 8, true);

    // Version information, from version 7 up.
    if (version >= 7) {
      const info = (version << 12) | bch(version, 0x1f25);
      for (let i = 0; i < 18; i++) {
        const dark = ((info >> i) & 1) === 1;
        const a = Math.floor(i / 3);
        const b = size - 11 + (i % 3);
        set(a, b, dark);
        set(b, a, dark);
      }
    }
    return { size, modules, reserved };
  }

  /** Lay the codeword stream into the grid in the standard zigzag. */
  function placeData(grid, stream) {
    const { size, modules, reserved } = grid;
    let bit = 0;
    const totalBits = stream.length * 8;
    let upward = true;
    for (let right = size - 1; right >= 1; right -= 2) {
      if (right === 6) right = 5; // the vertical timing column is skipped
      for (let step = 0; step < size; step++) {
        const r = upward ? size - 1 - step : step;
        for (let k = 0; k < 2; k++) {
          const c = right - k;
          if (reserved[r][c]) continue;
          // Cells past the end of the stream are the remainder bits: light.
          modules[r][c] = bit < totalBits ? ((stream[bit >> 3] >> (7 - (bit & 7))) & 1) === 1 : false;
          bit++;
        }
      }
      upward = !upward;
    }
    return bit;
  }

  function applyMask(grid, mask) {
    const { size, modules, reserved } = grid;
    const out = modules.map((row) => row.slice());
    const fn = MASKS[mask];
    for (let r = 0; r < size; r++) {
      for (let c = 0; c < size; c++) {
        if (!reserved[r][c] && fn(r, c)) out[r][c] = !out[r][c];
      }
    }
    // Format information: level M is 00, then the mask number.
    const data = mask; // (0b00 << 3) | mask
    const bits = ((data << 10) | bch(data, 0x537)) ^ 0x5412;
    const at = (i) => ((bits >> i) & 1) === 1;
    for (let i = 0; i <= 5; i++) out[8][i] = at(14 - i);
    out[8][7] = at(8);
    out[8][8] = at(7);
    out[7][8] = at(6);
    for (let i = 0; i <= 5; i++) out[5 - i][8] = at(5 - i);
    for (let i = 0; i <= 6; i++) out[size - 1 - i][8] = at(14 - i);
    for (let i = 0; i <= 7; i++) out[8][size - 8 + i] = at(7 - i);
    out[size - 8][8] = true;
    return out;
  }

  /** The standard four-rule penalty score; the mask with the lowest wins. */
  function penalty(m) {
    const size = m.length;
    let score = 0;

    // Rule 1: runs of five or more of one colour, in rows and in columns.
    const runs = (get) => {
      for (let a = 0; a < size; a++) {
        let run = 1;
        for (let b = 1; b <= size; b++) {
          if (b < size && get(a, b) === get(a, b - 1)) {
            run++;
          } else {
            if (run >= 5) score += run - 2;
            run = 1;
          }
        }
      }
    };
    runs((a, b) => m[a][b]);
    runs((a, b) => m[b][a]);

    // Rule 2: 2x2 blocks of one colour.
    for (let r = 0; r < size - 1; r++) {
      for (let c = 0; c < size - 1; c++) {
        const v = m[r][c];
        if (v === m[r][c + 1] && v === m[r + 1][c] && v === m[r + 1][c + 1]) score += 3;
      }
    }

    // Rule 3: the finder-like 1:1:3:1:1 pattern with four light cells on either side.
    const P1 = [true, false, true, true, true, false, true, false, false, false, false];
    const P2 = [false, false, false, false, true, false, true, true, true, false, true];
    const matches = (get, a, b, p) => {
      for (let i = 0; i < 11; i++) if (get(a, b + i) !== p[i]) return false;
      return true;
    };
    const row = (a, b) => m[a][b];
    const col = (a, b) => m[b][a];
    for (let a = 0; a < size; a++) {
      for (let b = 0; b <= size - 11; b++) {
        if (matches(row, a, b, P1)) score += 40;
        if (matches(row, a, b, P2)) score += 40;
        if (matches(col, a, b, P1)) score += 40;
        if (matches(col, a, b, P2)) score += 40;
      }
    }

    // Rule 4: how far the share of dark cells is from half.
    let dark = 0;
    for (const line of m) for (const v of line) if (v) dark++;
    const percent = (dark * 100) / (size * size);
    score += Math.floor(Math.abs(percent - 50) / 5) * 10;
    return score;
  }

  /**
   * Encode `text` as a QR code.
   *
   * Returns {version, size, mask, modules} where `modules[row][col]` is true
   * for a dark cell, or null when the text is too long for version 13.
   * `opts.mask` (0-7) forces a mask; left out, the best one is chosen.
   * `opts.minVersion` asks for at least that version.
   */
  function encode(text, opts = {}) {
    const bytes = utf8(text);
    let version = versionFor(bytes.length);
    if (!version) return null;
    const min = Number(opts.minVersion) || 0;
    if (min > version && min <= MAX_VERSION) version = min;

    const grid = baseGrid(version);
    placeData(grid, interleave(buildData(bytes, version), version));

    let mask = Number.isInteger(opts.mask) && opts.mask >= 0 && opts.mask <= 7 ? opts.mask : -1;
    let modules = null;
    if (mask >= 0) {
      modules = applyMask(grid, mask);
    } else {
      let best = Infinity;
      for (let i = 0; i < 8; i++) {
        const candidate = applyMask(grid, i);
        const score = penalty(candidate);
        if (score < best) {
          best = score;
          mask = i;
          modules = candidate;
        }
      }
    }
    return { version, size: grid.size, mask, modules };
  }

  /**
   * The code as a standalone SVG string: one path, crisp edges, with the
   * four-cell quiet zone scanners need. Sized by the caller with CSS.
   */
  function toSvg(code, opts = {}) {
    if (!code || !code.modules) return "";
    const quiet = Number.isFinite(opts.quiet) ? Math.max(0, opts.quiet) : 4;
    const span = code.size + quiet * 2;
    let d = "";
    for (let r = 0; r < code.size; r++) {
      let c = 0;
      while (c < code.size) {
        if (!code.modules[r][c]) { c++; continue; }
        let end = c;
        while (end + 1 < code.size && code.modules[r][end + 1]) end++;
        d += `M${c + quiet} ${r + quiet}h${end - c + 1}v1h-${end - c + 1}z`;
        c = end + 1;
      }
    }
    return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${span} ${span}" shape-rendering="crispEdges" role="img">`
      + `<rect width="${span}" height="${span}" fill="#fff"/><path d="${d}" fill="#000"/></svg>`;
  }

  // ---- The chore sheet ---------------------------------------------------

  /** The query parameter a chore link carries; the Child card and Kiosk read it. */
  const CHORE_PARAM = "taskmate_chore";
  const PER_PAGE = [6, 12];

  /**
   * The link one code holds: the family's own Home Assistant address, the
   * dashboard page with the Child card or Kiosk on it, and the chore to open.
   * Returns {url} or {error: "address" | "path" | "long"}.
   */
  function choreLink(base, path, choreId) {
    const origin = String(base || "").trim().replace(/\/+$/, "");
    if (!/^https?:\/\/[^\s/?#]+$/i.test(origin)) return { error: "address" };
    const page = String(path || "").trim();
    if (!/^\/[^\s#]*$/.test(page) || page.startsWith("//")) return { error: "path" };
    const url = `${origin}${page}${page.includes("?") ? "&" : "?"}${CHORE_PARAM}=${encodeURIComponent(String(choreId || ""))}`;
    if (!versionFor(utf8(url).length)) return { error: "long" };
    return { url };
  }

  const escapeHtml = (value) => String(value == null ? "" : value)
    .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;").replace(/'/g, "&#39;");

  /**
   * The printable sheet as a standalone HTML document: A4 pages of 6 or 12
   * codes, each with the chore's name under it. No scripts and nothing
   * fetched: every code is an inline SVG.
   *
   * `items` is [{name, sub, url}]; one whose link is too long to encode is
   * left out. `title` heads each page and `footer` closes it.
   */
  function sheetHtml(opts = {}) {
    const perPage = PER_PAGE.includes(Number(opts.perPage)) ? Number(opts.perPage) : PER_PAGE[0];
    const cells = [];
    for (const item of opts.items || []) {
      const code = encode(item.url);
      if (!code) continue;
      cells.push(
        `<div class="cell"><div class="qr">${toSvg(code)}</div>`
        + `<div class="txt"><b>${escapeHtml(item.name)}</b>${item.sub ? `<span>${escapeHtml(item.sub)}</span>` : ""}</div></div>`,
      );
    }
    const pages = [];
    for (let i = 0; i < cells.length; i += perPage) pages.push(cells.slice(i, i + perPage));
    if (!pages.length) pages.push([]);
    const title = escapeHtml(opts.title || "TaskMate");
    const footer = escapeHtml(opts.footer || "");
    const body = pages.map((page, i) => `
<section class="page">
  <header><h1>${title}</h1>${pages.length > 1 ? `<span class="num"><bdi dir="ltr">${i + 1} / ${pages.length}</bdi></span>` : ""}</header>
  <div class="grid">${page.join("")}</div>
  <footer>${footer}</footer>
</section>`).join("");

    return `<!DOCTYPE html>
<html lang="${escapeHtml(opts.lang || "en")}" dir="${opts.dir === "rtl" ? "rtl" : "ltr"}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>${title}</title>
<style>
  /* Sized for a sheet of paper, not a screen: these get cut up and stuck on things. */
  @page { size: A4 portrait; margin: 10mm; }
  * { box-sizing: border-box; }
  body {
    margin: 0; padding: 12px;
    font-family: system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
    color: #000; background: #fff;
  }
  .page { break-after: page; page-break-after: always; margin-bottom: 24px; }
  .page:last-child { break-after: auto; page-break-after: auto; margin-bottom: 0; }
  header { display: flex; align-items: baseline; justify-content: space-between; height: 10mm; }
  h1 { font-size: 18px; margin: 0; }
  .num { font-size: 11px; color: #444; }
  .grid { display: grid; grid-template-columns: repeat(2, 1fr); grid-auto-rows: 84mm; }
  .per-12 .grid { grid-template-columns: repeat(3, 1fr); grid-auto-rows: 62mm; }
  /* Dashed edges are the cutting guide. */
  .cell {
    display: flex; flex-direction: column; align-items: center; justify-content: center;
    gap: 2mm; padding: 3mm; border: 1px dashed #999; margin: -0.5px;
    overflow: hidden; break-inside: avoid; page-break-inside: avoid;
  }
  .qr { width: 56mm; height: 56mm; flex: 0 0 auto; }
  .per-12 .qr { width: 38mm; height: 38mm; }
  .qr svg { display: block; width: 100%; height: 100%; }
  .txt { text-align: center; max-width: 100%; }
  .txt b {
    display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 2; overflow: hidden;
    font-size: 15px; line-height: 1.2; overflow-wrap: anywhere;
  }
  .per-12 .txt b { font-size: 12.5px; }
  .txt span { display: block; margin-top: 1mm; font-size: 11px; color: #333; }
  .per-12 .txt span { font-size: 9.5px; }
  footer { height: 6mm; padding-top: 2mm; font-size: 10px; color: #444; }
  /* Never carry a stray background or the screen padding into print. */
  @media print { body { padding: 0; } .page { margin-bottom: 0; } }
</style>
</head>
<body class="per-${perPage}">${body}
</body>
</html>`;
  }

  g.__taskmate_qr = {
    MAX_VERSION, CHORE_PARAM, PER_PAGE,
    encode, toSvg, capacity, versionFor, utf8, penalty,
    choreLink, sheetHtml,
  };
})();

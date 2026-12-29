/* Reads the words printed on an item (labels, laces, prints) on the phone.
   PaddleOCR: text detector (PP-OCRv3) + English recogniser (PP-OCRv5), see vendor/README.md.
   No DOM here, so the same code runs in Node for the test (ingest/tests/words.test.mjs).
   An image is {data: RGBA bytes, width, height}. */

/* where the text is: probability map -> connected blobs -> smallest rotated box around each blob */
export function textBoxes(P, W, H, max = 16) {
  const seen = new Uint8Array(W * H), out = [], st = new Int32Array(W * H);
  for (let i0 = 0; i0 < W * H; i0++) {
    if (seen[i0] || P[i0] < .3) continue;
    let n = 0, sum = 0, cnt = 0; const edge = [];
    st[n++] = i0; seen[i0] = 1;
    while (n) {
      const i = st[--n], x = i % W, y = (i / W) | 0; cnt++; sum += P[i]; let e = false;
      for (const [dx, dy] of [[1, 0], [-1, 0], [0, 1], [0, -1]]) {
        const a = x + dx, b = y + dy; if (a < 0 || b < 0 || a >= W || b >= H) { e = true; continue }
        const j = b * W + a; if (P[j] < .3) { e = true; continue } if (!seen[j]) { seen[j] = 1; st[n++] = j }
      }
      if (e) edge.push([x, y]);
    }
    if (cnt < 24 || sum / cnt < .5) continue;
    let best = null;
    for (let d = 0; d < 90; d += 3) {
      const c = Math.cos(d * Math.PI / 180), s = Math.sin(d * Math.PI / 180); let a0 = 1e9, a1 = -1e9, b0 = 1e9, b1 = -1e9;
      for (const [x, y] of edge) { const u = x * c + y * s, v = y * c - x * s; if (u < a0) a0 = u; if (u > a1) a1 = u; if (v < b0) b0 = v; if (v > b1) b1 = v }
      const w = a1 - a0 + 1, h = b1 - b0 + 1; if (!best || w * h < best.ar) best = { ar: w * h, w, h, a: d, u: (a0 + a1) / 2, v: (b0 + b1) / 2, c, s };
    }
    const arc = arcOf(edge, best);
    let { w, h, a } = best; const cx = best.u * best.c - best.v * best.s, cy = best.u * best.s + best.v * best.c;
    const g = w * h * 1.6 / (w + h); w += g; h += g;          // the detector marks the core of a word: grow it back
    if (h > w) { [w, h] = [h, w]; a -= 90 }                     // text runs along the long side
    if (h < 5) continue;
    out.push({ cx, cy, w, h, a, ar: w * h, arc });
  }
  return out.sort((p, q) => q.ar - p.ar).slice(0, max);
}

/* Lettering set in an arch ("AMERICAN BRAT" across a hoodie): the middle line of the blob as a parabola
   v = A*u^2 + B*u + C in the box's own axes, or null when the line is straight. */
function arcOf(edge, b) {
  if (b.w < b.h * 1.2) return null;
  const N = 24, lo = new Array(N).fill(1e9), hi = new Array(N).fill(-1e9), u0 = b.u - b.w / 2;
  for (const [x, y] of edge) { const u = x * b.c + y * b.s, v = y * b.c - x * b.s, i = Math.min(N - 1, Math.max(0, ((u - u0) / b.w * N) | 0)); if (v < lo[i]) lo[i] = v; if (v > hi[i]) hi[i] = v }
  const m = [[0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]], th = [];
  for (let i = 0; i < N; i++) {
    if (hi[i] < lo[i]) continue; const u = ((i + .5) / N - .5) * 2, p = [u * u, u, 1], v = (lo[i] + hi[i]) / 2; th.push(hi[i] - lo[i] + 1);
    for (let j = 0; j < 3; j++) { for (let k = 0; k < 3; k++) m[j][k] += p[j] * p[k]; m[j][3] += p[j] * v }
  }
  if (th.length < 12) return null;
  for (let j = 0; j < 3; j++) { const d = m[j][j]; if (Math.abs(d) < 1e-9) return null; for (let k = j; k < 4; k++) m[j][k] /= d; for (let i = 0; i < 3; i++) if (i !== j) { const q = m[i][j]; for (let k = j; k < 4; k++) m[i][k] -= q * m[j][k] } }
  const [A, B, C] = m.map(q => q[3]), t = th.sort((p, q) => p - q)[th.length >> 1];
  return Math.abs(A) > t * .3 ? { A, B, C, t, half: b.w / 2, u: b.u, c: b.c, s: b.s } : null;
}

/* the same as cutLine, but walking along the arch */
function cutArc(im, { A, B, C, t, half, u: mid, c, s }, k, turn) {
  const pt = q => [mid + q * half, A * q * q + B * q + C], len = [0], Q = [], n0 = 96;
  for (let i = 0; i <= n0; i++) { Q.push((i / n0 - .5) * 2); if (i) { const [a, b] = pt(Q[i - 1]), [d, e] = pt(Q[i]); len.push(len[i - 1] + Math.hypot(d - a, e - b)) } }
  const g = len[n0] * t * 1.6 / (len[n0] + t), L = len[n0] + g, h = t + g, H = 48, W = Math.max(48, Math.min(480, Math.round(H * L / h))), f = new Float32Array(3 * H * W), D = im.data;
  for (let x = 0; x < W; x++) {
    const X0 = turn ? W - 1 - x : x, l = (X0 + .5) / W * L - g / 2; let i = 1; while (i < n0 && len[i] < l) i++;
    const q = Q[i - 1] + (Q[i] - Q[i - 1]) * (l - len[i - 1]) / (len[i] - len[i - 1]), [pu, pv] = pt(q), sl = (2 * A * q + B) / half, z = Math.hypot(1, sl);
    for (let y = 0; y < H; y++) {
      const e = (((turn ? H - 1 - y : y) + .5) / H - .5) * h, u = pu - sl / z * e, v = pv + e / z;
      const X = Math.min(im.width - 1.01, Math.max(0, (u * c - v * s) * k)) | 0, Y = Math.min(im.height - 1.01, Math.max(0, (u * s + v * c) * k)) | 0, o = (Y * im.width + X) * 4;
      for (let ch = 0; ch < 3; ch++) f[(2 - ch) * H * W + y * W + x] = D[o + ch] / 127.5 - 1;
    }
  }
  return { f, W };
}

/* one text line, straightened to 48 px height */
function cutLine(im, b, k, turn) {
  const H = 48, W = Math.max(48, Math.min(480, Math.round(H * b.w / b.h))), f = new Float32Array(3 * H * W), D = im.data;
  const r = (b.a + turn) * Math.PI / 180, c = Math.cos(r), s = Math.sin(r);
  for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) {
    const u = ((x + .5) / W - .5) * b.w, v = ((y + .5) / H - .5) * b.h;
    const X = Math.min(im.width - 1.01, Math.max(0, (b.cx + u * c - v * s) * k)), Y = Math.min(im.height - 1.01, Math.max(0, (b.cy + u * s + v * c) * k));
    const x0 = X | 0, y0 = Y | 0, dx = X - x0, dy = Y - y0, o = (y0 * im.width + x0) * 4, n = im.width * 4;
    for (let ch = 0; ch < 3; ch++) {
      const t = (D[o + ch] * (1 - dx) + D[o + 4 + ch] * dx) * (1 - dy) + (D[o + n + ch] * (1 - dx) + D[o + n + 4 + ch] * dx) * dy;
      f[(2 - ch) * H * W + y * W + x] = t / 127.5 - 1;
    }
  }
  return { f, W };
}

function decode(d, T, C, chars) {
  let t = '', last = 0, s = 0, n = 0;
  for (let i = 0; i < T; i++) { let m = 0; const o = i * C; for (let j = 1; j < C; j++) if (d[o + j] > d[o + m]) m = j; if (m && m !== last) { t += chars[m] || ''; s += d[o + m]; n++ } last = m }
  return { t: t.trim(), p: n ? s / n : 0 };
}

/* small: sides divisible by 32, for finding text; big: the same picture, sharper, for reading it */
export async function readText(small, big, { ort, det, rec, chars }) {
  const W = small.width, H = small.height, x = new Float32Array(3 * W * H), M = [.485, .456, .406], S = [.229, .224, .225];
  for (let i = 0; i < W * H; i++) for (let c = 0; c < 3; c++) x[c * W * H + i] = (small.data[i * 4 + 2 - c] / 255 - M[c]) / S[c];
  const r = await det.run({ [det.inputNames[0]]: new ort.Tensor('float32', x, [1, 3, H, W]) });
  const boxes = textBoxes(r[det.outputNames[0]].data, W, H), k = big.width / W, out = [];
  const one = async (b, turn, arc) => { const l = arc ? cutArc(big, arc, k, turn) : cutLine(big, b, k, turn), q = await rec.run({ [rec.inputNames[0]]: new ort.Tensor('float32', l.f, [1, 3, 48, l.W]) }), o = q[rec.outputNames[0]]; return decode(o.data, o.dims[1], o.dims[2], chars) };
  for (const b of boxes) {
    let a = await one(b, 0); if (a.p < .8) { const c = await one(b, 180); if (c.p > a.p + .05) a = c }
    if (b.arc && a.p < .95) for (const turn of [0, 180]) { const c = await one(b, turn, b.arc); if (c.t.length > 2 && c.p > a.p) a = c }
    if (a.t && a.p >= .45) out.push({ t: a.t, p: a.p, y: b.cy, x: b.cx, h: b.h });
  }
  return out.sort((a, b) => a.y - b.y);
}

const clean = s => s.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase().replace(/&/g, 'and').replace(/[^a-z0-9]/g, '');
/* letters the reader mixes up cost less than a real difference */
const MIX = ['it1l', 'o0qdc', 'ao', 's5z', 'b8', 'uv', 'vy', 'nh', 'mn', 'ce', 'gq6', 'rn', 'ft', 'ec'];
const sub = (a, b) => a === b ? 0 : MIX.some(m => m.includes(a) && m.includes(b)) ? .6 : 1;
/* cheapest way to find the word somewhere inside the line */
export function findIn(word, line, max) {
  let p = new Array(line.length + 1).fill(0);
  for (let i = 1; i <= word.length; i++) { const c = [i]; let m = i; for (let j = 1; j <= line.length; j++) { c[j] = Math.min(p[j] + 1, c[j - 1] + 1, p[j - 1] + sub(word[i - 1], line[j - 1])); if (c[j] < m) m = c[j] } if (m > max) return 9; p = c }
  return Math.min(...p);
}

/* lines read on the item -> brands with a 0..1 score.
   words: [[letters, brand number, weight]] from lex.json; weight is low for everyday words ("palace"). */
export function brandsInText(lines, words) {
  const L = lines.map(l => ({ c: clean(l.t), w: l.t.split(/[^\p{L}\p{N}&]+/u).map(clean).filter(Boolean), p: l.p })).filter(l => l.c.length > 1);
  const all = L.map(l => l.c).join(''), hit = new Map();
  const add = (b, s, t) => { const h = hit.get(b) || { s: 0, t: '', best: 0 }; h.s = 1 - (1 - h.s) * (1 - Math.min(.97, s)); if (s > h.best) { h.best = s; h.t = t } hit.set(b, h) };
  // letters already explained by a full name are not guessed again ("American Brat" is not Emerica)
  for (const l of L) { let m = ''; for (const [k, , w] of words) if (k.length > m.length && k.length >= 7 && w >= .7 && l.c.includes(k)) m = k; l.r = m ? l.c.replace(m, '') : l.c }
  for (const [k, b, w] of words) {
    const n = k.length; let any = false;
    for (const l of L) {
      const whole = l.c === k || l.w.includes(k); let s = 0;
      if (whole) s = n >= 4 ? 1 : n === 3 ? .7 : .3;
      else if (n >= 7 && l.c.includes(k)) s = .9;
      else if (n >= 5 && w >= .6 && l.r.length >= n - 1) { const mx = n * .2, d = findIn(k, l.r, mx); if (d <= mx) s = (.8 - d / n * 2) * (l.c.length > n + 4 ? .7 : 1) * (d === 0 ? .4 : k.startsWith(l.c) ? .5 : 1) }   // "former" is not Forme, "butter" is not Buttero
      if (s > 0) { any = true; add(b, s * w * l.p * Math.min(1, .55 + n * .07), k) }
    }
    if (!any && n >= 8 && L.length > 1 && all.includes(k)) add(b, .85 * w, k);     // a name split over two lines
  }
  return [...hit].map(([b, h]) => ({ b, s: h.s, t: h.t })).sort((p, q) => q.s - p.s);
}

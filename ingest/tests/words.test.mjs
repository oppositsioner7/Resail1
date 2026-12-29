// node --test ingest/tests/words.test.mjs   (no network, no models: only the matching of read words to brands)
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { brandsInText, textBoxes } from '../../prototype/ocr.js';

const lex = JSON.parse(fs.readFileSync(new URL('../../prototype/lex.json', import.meta.url)));
const top = (...lines) => { const r = brandsInText(lines.map(t => ({ t, p: .9 })), lex.words)[0]; return r ? [lex.brands[r.b], r.s] : ['', 0] };

test('misread laces still name the brand', () => assert.equal(top('CATOSHI', 'OSHI', 'SaTOSH')[0], 'Satoshi Nakamoto'));
test('a name split over two lines', () => assert.equal(top('CHROME', 'HEARTS')[0], 'Chrome Hearts'));
test('a slogan names the brand', () => assert.equal(top('love kills slowly')[0], 'Ed Hardy'));
test('similar everyday words are not proof', () => { for (const w of ['former', 'butter', 'hello', 'next time']) assert.ok(top(w)[1] < .6, w + ' ' + top(w)) });
test('letters of a full name are not guessed as another brand', () => { const r = brandsInText([{ t: 'AMERICAN BRAT', p: 1 }], lex.words); assert.equal(lex.brands[r[0].b], 'American Brat'); assert.ok(!r.some(x => lex.brands[x.b] === 'Emerica')) });
test('lettering in an arch is noticed', () => {
  const W = 160, H = 96, P = new Float32Array(W * H); for (let x = 20; x < 140; x++) { const m = 30 + ((x - 80) / 60) ** 2 * 30; for (let y = m - 6; y < m + 6; y++) P[(y | 0) * W + x] = .9 }
  assert.ok(textBoxes(P, W, H)[0].arc); const Q = new Float32Array(W * H); for (let y = 40; y < 52; y++) for (let x = 20; x < 140; x++) Q[y * W + x] = .9; assert.equal(textBoxes(Q, W, H)[0].arc, null);
});
test('every brand number exists', () => assert.ok(lex.words.every(([, i]) => lex.brands[i])));
test('one blob of text gives one box', () => {
  const W = 64, H = 32, P = new Float32Array(W * H); for (let y = 12; y < 20; y++) for (let x = 10; x < 50; x++) P[y * W + x] = .9;
  const b = textBoxes(P, W, H); assert.equal(b.length, 1); assert.ok(b[0].w > 40 && Math.abs(b[0].a) < 5);
});

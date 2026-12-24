/*
 * Model pack background and logo (ui/js/pack.js), the part without a page: where the
 * logo goes on each picture and video frame (the same pixels as the engine's
 * placement in engine/pack_brand.py), how the background picture is cropped to each
 * shape, and what the card remembers between runs.
 */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const test = require('node:test');
const i18n = require('../ui/js/i18n.js');     // English, as the window starts

const source = fs.readFileSync(path.join(__dirname, '../ui/js/pack.js'), 'utf8');
const context = vm.createContext({ window: { t: i18n.t, meshwrightI18n: i18n }, console });
vm.runInContext(source, context);
const { logic } = context.window.meshwrightPack;
const plain = v => JSON.parse(JSON.stringify(v));
const same = (actual, expected, msg) => assert.deepEqual(plain(actual), plain(expected), msg);

const TABLE = JSON.parse(fs.readFileSync(path.join(__dirname, 'fixtures/pack_brand_placement.json'), 'utf8')).cases;

/* ---------------------------------------------------------------- the logo's place */

test('the logo lands on the same pixels as the engine puts it', () => {
    assert.ok(TABLE.length >= 10);
    for (const { args, expect } of TABLE) {
        const p = logic.placement(...args);
        same([p.x, p.y, p.w, p.h], expect, args.join(', '));
    }
});

test('the numbers the engine was checked with', () => {
    same(logic.placement(1920, 1080, 400, 200, 'top-right', 0.24), { x: 1629, y: 32, w: 259, h: 130 });
    const p = logic.placement(3840, 2160, 300, 300, 'bottom-right', 0.12);
    assert.equal(p.w, 259);
    assert.equal(p.h, 259);
});

test('halves round to the even number, as Python does', () => {
    assert.equal(logic.pyRound(0.5), 0);
    assert.equal(logic.pyRound(1.5), 2);
    assert.equal(logic.pyRound(2.5), 2);
    assert.equal(logic.pyRound(4.5), 4);
    assert.equal(logic.pyRound(40.5), 40);
    assert.equal(logic.pyRound(13.5), 14);
    assert.equal(logic.pyRound(2.4999), 2);
    assert.equal(logic.pyRound(2.5001), 3);
    assert.equal(logic.pyRound(7), 7);
    // 150 px short side: the gap is 4.5 px, which Math.round would make 5.
    assert.equal(logic.placement(250, 150, 333, 111, 'top-left', 0.12).x, 4);
});

test('the logo keeps its shape and the same size on a wide and a tall picture', () => {
    const wide = logic.placement(1920, 1080, 600, 200, 'top-left', 0.2);
    const tall = logic.placement(1080, 1920, 600, 200, 'top-left', 0.2);
    same(wide, tall);
    assert.equal(wide.w, 216);
    assert.equal(wide.h, 72);
});

test('each corner is the same distance in from its two edges', () => {
    const W = 1920, H = 1080;
    const at = c => logic.placement(W, H, 100, 100, c, 0.1);
    const tl = at('top-left'), tr = at('top-right'), bl = at('bottom-left'), br = at('bottom-right');
    assert.equal(tl.x, tl.y);
    assert.equal(W - (tr.x + tr.w), tr.y);
    assert.equal(bl.x, H - (bl.y + bl.h));
    assert.equal(W - (br.x + br.w), H - (br.y + br.h));
    assert.equal(tl.x, 32);
});

test('an unknown corner goes bottom right, like the engine', () => {
    assert.equal(logic.corner('Top Left'), 'top-left');
    assert.equal(logic.corner('top_right'), 'top-right');
    assert.equal(logic.corner('middle'), 'bottom-right');
    assert.equal(logic.corner(''), 'bottom-right');
    assert.equal(logic.corner(null), 'bottom-right');
    same(logic.placement(1920, 1080, 100, 100, 'middle', 0.1), logic.placement(1920, 1080, 100, 100, 'bottom-right', 0.1));
});

test('a tiny logo is never drawn smaller than a pixel', () => {
    const p = logic.placement(100, 100, 1000, 1, 'top-left', 0.04);
    assert.equal(p.w, 4);
    assert.equal(p.h, 1);
});

/* ---------------------------------------------------------------- the background crop */

test('a wide picture behind a tall frame is cropped from the middle, nothing squashed', () => {
    const r = logic.cover(4000, 2000, 1080, 1920);
    assert.equal(r.sh, 2000);
    assert.ok(Math.abs(r.sw - 2000 * 1080 / 1920) < 1e-9);
    assert.ok(Math.abs(r.sx - (4000 - r.sw) / 2) < 1e-9);
    assert.equal(r.sy, 0);
    assert.ok(Math.abs(r.sw / r.sh - 1080 / 1920) < 1e-9, 'the crop has the frame\'s shape');
});

test('a tall picture behind a wide frame keeps its full width', () => {
    const r = logic.cover(1000, 3000, 3840, 2160);
    assert.equal(r.sx, 0);
    assert.equal(r.sw, 1000);
    assert.ok(Math.abs(r.sh - 1000 * 2160 / 3840) < 1e-9);
    assert.ok(Math.abs(r.sy - (3000 - r.sh) / 2) < 1e-9);
});

test('a picture the same shape as the frame is used whole, larger or smaller', () => {
    same(logic.cover(1920, 1080, 3840, 2160), { sx: 0, sy: 0, sw: 1920, sh: 1080 });
    same(logic.cover(7680, 4320, 1920, 1080), { sx: 0, sy: 0, sw: 7680, sh: 4320 });
});

test('a picture with no size does not divide by nothing', () => {
    const r = logic.cover(0, 0, 1920, 1080);
    for (const v of Object.values(r)) assert.ok(Number.isFinite(v));
});

/* ---------------------------------------------------------------- the settings */

test('the logo settings stay inside the ranges the engine accepts', () => {
    same(logic.cleanLogo(null), { corner: 'bottom-right', size: 0.12, opacity: 0.6 });
    same(logic.cleanLogo({ corner: 'top-left', size: 0.2, opacity: 0.9 }), { corner: 'top-left', size: 0.2, opacity: 0.9 });
    same(logic.cleanLogo({ corner: 'nowhere', size: 9, opacity: 0.01 }), { corner: 'bottom-right', size: 0.35, opacity: 0.1 });
    same(logic.cleanLogo({ size: 'big', opacity: '' }), { corner: 'bottom-right', size: 0.12, opacity: 0.6 });
    same(logic.cleanLogo({ size: '0.05', opacity: 0 }), { corner: 'bottom-right', size: 0.05, opacity: 0.6 },
        'nought means "not set", as set_pack_logo reads it');
});

test('the remembered background choice is read safely', () => {
    same(logic.readChoices(null), { background: 'light', transparent: true });
    same(logic.readChoices({ background: 'picture', transparent: false }), { background: 'picture', transparent: false });
    same(logic.readChoices({ background: 'dark' }), { background: 'dark', transparent: true });
    same(logic.readChoices({ background: 'plaid', transparent: 'no' }), { background: 'light', transparent: true });
    same(logic.readChoices('junk'), { background: 'light', transparent: true });
});

test('"Picture" shows only while there is a picture to show', () => {
    assert.equal(logic.background('picture', true), 'picture');
    assert.equal(logic.background('picture', false), 'light');
    assert.equal(logic.background('black', true), 'black');
    assert.equal(logic.background('toString', false), 'light');
});

test('what is drawn behind the pictures and the turntable, and whether the logo goes on', () => {
    same(logic.plan('picture', false, { background: true, logo: true }), { pictures: 'picture', video: 'picture', logo: true });
    same(logic.plan('picture', true, { background: true, logo: true }), { pictures: 'none', video: 'picture', logo: true },
        'see-through pictures still get the logo, but no background');
    same(logic.plan('dark', false, { background: true, logo: false }), { pictures: 'colour', video: 'colour', logo: false },
        'a remembered picture is not used when a colour is chosen');
    same(logic.plan('picture', false, { background: false }), { pictures: 'colour', video: 'colour', logo: false });
});

test('the note under the preview says what the files will look like', () => {
    assert.equal(logic.previewNote('light', false, true, {}), '');
    assert.match(logic.previewNote('picture', false, true, {}), /Choose a picture/);
    assert.match(logic.previewNote('dark', true, true, { logo: true }), /see-through with the logo/);
    assert.match(logic.previewNote('dark', true, true, {}), /see-through; the turntable/);
    assert.equal(logic.previewNote('dark', true, false, {}), '', 'no pictures, nothing to say about them');
    assert.equal(logic.percent(0.12), '12%');
    assert.equal(logic.percent(1), '100%');
});

/*
 * The resource monitor's closed tab (ui/js/resources.js): which colour it takes, and
 * what it says in words. The level is the worst of four measures, each judged against
 * the THRESHOLDS table; a missing or unavailable measure must never count as "fine"
 * on its own, and with nothing measured the tab stays neutral.
 */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const test = require('node:test');

const source = fs.readFileSync(path.join(__dirname, '../ui/js/resources.js'), 'utf8');
const { t } = require('../ui/js/i18n.js');
const context = vm.createContext({ window: {}, document: { addEventListener() {} }, console, t, setTimeout, clearTimeout });
vm.runInContext(source, context);
const logic = context.window.meshwrightResources.logic;
const T = logic.THRESHOLDS;

const GB = 1024 ** 3;

/* A reading shaped like engine/resources.py's, light on every measure. */
function reading(over = {}) {
    const base = {
        success: true, ready: true, available: true, processes: 6,
        cpu: { percent: 3, sustained: 4, system_percent: 12, cores: 8 },
        ram: { bytes: 0.6 * GB, system_total: 16 * GB, system_available: 9 * GB, system_used: 7 * GB },
        gpu: { available: true, percent: 2, in_use: true, engine: '3D', adapter: 'Test card' },
        vram: { available: true, bytes: 0.3 * GB, total: 8 * GB, share: 0.3 / 8, system_bytes: 1 * GB,
            shared_memory_card: false },
        model: null,
        cost: { ms: 3, cpu_ms: 1, cpu_percent: 0.1 },
    };
    for (const [k, v] of Object.entries(over)) base[k] = (v && typeof v === 'object' && !Array.isArray(v)) ? { ...base[k], ...v } : v;
    return base;
}

test('the thresholds are in one table, amber before red, and frozen', () => {
    for (const key of ['ramShare', 'vramShare', 'cpuSustained']) assert.ok(T[key].warn < T[key].bad, key);
    assert.ok(T.ramLeft.warn > T.ramLeft.bad, 'free memory: lower is worse');
    assert.ok(Object.isFrozen(T) && Object.isFrozen(T.ramShare));
});

test('no reading, a reading not ready yet, or one that failed is neutral', () => {
    assert.equal(logic.level(null).level, 'none');
    assert.equal(logic.level({ success: true, ready: false }).level, 'none');
    const failed = { success: true, ready: true, available: false, reason: 'psutil is missing.' };
    assert.equal(logic.level(failed).level, 'none');
    assert.match(logic.describe(failed), /not measured yet\. psutil is missing\./);
});

test('an ordinary session is green', () => {
    const judged = logic.level(reading());
    assert.equal(judged.level, 'ok');
    assert.equal(judged.word, 'light');
    assert.deepEqual([...judged.measures.map(m => m.key)].sort(), ['cpuSustained', 'ramLeft', 'ramShare', 'vramShare']);
});

test('each measure turns the tab amber, then red, on its own', () => {
    const total = 16 * GB;
    const cases = [
        ['ramShare', s => reading({ ram: { bytes: s * total } })],
        ['vramShare', s => reading({ vram: { share: s, bytes: s * 8 * GB } })],
        ['cpuSustained', s => reading({ cpu: { sustained: s } })],
    ];
    for (const [key, make] of cases) {
        const lines = T[key];
        const below = key === 'cpuSustained' ? lines.warn - 1 : lines.warn - 0.01;
        const nudge = key === 'cpuSustained' ? 1 : 0.01;
        assert.equal(logic.level(make(below)).level, 'ok', `${key} below amber`);
        assert.equal(logic.level(make(lines.warn)).level, 'warn', `${key} at amber`);
        assert.equal(logic.level(make(lines.bad - nudge)).level, 'warn', `${key} just under red`);
        assert.equal(logic.level(make(lines.bad)).level, 'bad', `${key} at red`);
    }
});

test('little free memory on the computer counts, lower being worse', () => {
    const total = 16 * GB;
    const free = share => reading({ ram: { system_available: share * total } });
    assert.equal(logic.level(free(0.5)).level, 'ok');
    assert.equal(logic.level(free(T.ramLeft.warn)).level, 'warn');
    assert.equal(logic.level(free(T.ramLeft.bad)).level, 'bad');
    const judged = logic.level(free(0.08));
    assert.equal(judged.measures[0].key, 'ramLeft');
    assert.match(logic.describe(free(0.08), judged), /This computer has 8% of its memory free/);
});

test('the worst measure sets the level, and the words name it', () => {
    const r = reading({ cpu: { sustained: 60 }, vram: { share: 0.9 } });
    const judged = logic.level(r);
    assert.equal(judged.level, 'bad');
    assert.equal(judged.measures[0].key, 'vramShare');
    const words = logic.describe(r, judged);
    assert.match(words, /^Resource use: very heavy\./);
    assert.match(words, /graphics card's memory/);
    assert.doesNotMatch(words, /processor 60% busy/, 'only the measures at the worst level are named');
    assert.match(words, /Click to show resource use\.$/);
});

test('graphics that cannot be measured are left out, not read as zero', () => {
    const r = reading({ vram: { available: false, share: null, bytes: null, reason: 'Not reported.' },
        gpu: { available: false } });
    const judged = logic.level(r);
    assert.equal(judged.level, 'ok');
    assert.ok(!judged.measures.some(m => m.key === 'vramShare'));
    assert.doesNotMatch(logic.describe(r, judged), /graphics memory/);
});

test('integrated graphics do not judge by their small carve-out of memory', () => {
    const r = reading({ vram: { share: 0.95, total: 0.5 * GB, shared_memory_card: true } });
    assert.equal(logic.level(r).level, 'ok');
});

test('the tooltip gives the key numbers in words', () => {
    const words = logic.describe(reading());
    assert.match(words, /^Resource use: light\./);
    assert.match(words, /processor 3%/);
    assert.match(words, /memory 614 MB \(3\.8% of this computer\)/, 'the same share the open panel shows');
    assert.match(words, /graphics memory 307 MB of 8\.0 GB/);
});

test('an amber or red level says what helps, beside what is heavy', () => {
    for (const key of Object.keys(T)) assert.ok(logic.advice(key).length > 10, key);
    const r = reading({ ram: { system_available: 0.05 * 16 * GB } });
    const judged = logic.level(r);
    assert.equal(logic.headline(judged),
        'This computer has 5% of its memory free. Closing other programs frees memory for Meshwright.');
    assert.match(logic.describe(r, judged), /Closing other programs/);
    assert.equal(logic.headline(logic.level(reading())), '', 'nothing to fix when it is light');
    const vram = logic.level(reading({ vram: { share: 0.6 } }));
    assert.match(logic.headline(vram), /Lowering Detail/);
});

test('graphics engines and shares read in plain words', () => {
    assert.equal(logic.engineWords('3D'), 'mostly 3D drawing');
    assert.equal(logic.engineWords('Copy'), 'mostly copying data');
    assert.equal(logic.engineWords('VideoDecode'), 'mostly video');
    assert.equal(logic.engineWords('Compute_1'), 'mostly calculating');
    assert.equal(logic.engineWords(null), '');
    assert.equal(logic.share(0.045), '4.5%');
    assert.equal(logic.share(0.25), '25%');
    assert.equal(logic.share(undefined), '–');
});

test('memory reads in the units Windows uses', () => {
    assert.equal(logic.bytes(512 * 1024), '< 1 MB');
    assert.equal(logic.bytes(300 * 1048576), '300 MB');
    assert.equal(logic.bytes(1.5 * GB), '1.5 GB');
    assert.equal(logic.bytes(24 * GB), '24 GB');
    assert.equal(logic.bytes(null), '–');
    assert.equal(logic.bytes(NaN), '–');
});

test('sparklines span the last minute and skip missing values', () => {
    assert.equal(logic.sparkPoints([0], [50], 100), '', 'one point is not a line');
    const pts = logic.sparkPoints([-60, -30, -15, 0], [0, null, 100, 50], 100, 100, 20).split(' ');
    assert.equal(pts.length, 3);
    assert.equal(pts[0], '0.0,19.5');
    assert.equal(pts[1], '75.0,0.5');
    assert.equal(pts[2], '100.0,10.0');
    assert.equal(logic.sparkPoints([-1, 0], [5, 5], 0), '', 'no scale, no line');
    const old = logic.sparkPoints([-120, 0], [10, 10], 100, 100, 20).split(' ');
    assert.equal(old[0].split(',')[0], '0.0', 'older than the box is pinned to its left edge');
});

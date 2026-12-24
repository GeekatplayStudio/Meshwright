/*
 * My printers (ui/js/myprinters.js, with Print check in ui/js/printer.js): the list
 * grouped with mine first, the star beside the Model box, what "Add to My printers" and
 * the form send to save_my_printer, what is refused before anything is sent (in words
 * that say what to type), and Print check itself driven on a small stand-in page:
 * My printers at the top of the Maker box, one chosen by id, a removed one falling back
 * to the catalogue printer it was, and an answer kept when the same printer is read again.
 */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const test = require('node:test');
const i18n = require('../ui/js/i18n.js');     // English, as the window starts

const read = name => fs.readFileSync(path.join(__dirname, '..', name), 'utf8');
const source = read('ui/js/myprinters.js');
const context = vm.createContext({ window: { t: i18n.t, meshwrightI18n: i18n }, console });
vm.runInContext(source, context);
const { logic } = context.window.meshwrightMyPrinters;
const plain = v => JSON.parse(JSON.stringify(v));   // out of the vm context, so arrays compare as arrays
const same = (actual, expected, msg) => assert.deepEqual(plain(actual), plain(expected), msg);

// list_printers as the engine sends it (engine/printers.py catalogue), cut down.
const K1 = { id: 'creality|k1', maker: 'Creality', model: 'K1', technology: 'fdm', nozzle_mm: 0.4, layer_mm: 0.2,
    build_mm: [220, 220, 250], slots: { type: 'single', kit: 1, max_filaments: 1 }, status: 'verified' };
const A1 = { id: 'bambu lab|a1 mini', maker: 'Bambu Lab', model: 'A1 mini', technology: 'fdm', nozzle_mm: 0.4, layer_mm: 0.2,
    build_mm: [180, 180, 180], installed: true, colour_system: 'AMS lite', filaments: 4 };
const P1 = { id: 'anycubic|photon p1', maker: 'AnyCubic', model: 'Anycubic Photon P1', technology: 'resin', pixel_um: 16.8,
    resolution: [13312, 5120], build_mm: [223.6, 126, 230], layer_mm: 0.05 };
const MY_K1 = { ...K1, id: 'my|7a2f3687', maker: 'My printers', model: 'Bench K1', mine: true, based_on: 'creality|k1',
    based_on_name: 'Creality K1', status: 'own' };
const MY_BOX = { id: 'my|508cafbb', maker: 'My printers', model: 'Box', technology: 'resin', mine: true, based_on: '',
    based_on_name: '', status: 'own', build_mm: [100, 60, 150], pixel_um: 22, layer_mm: 0.05 };
const LIST = [MY_K1, MY_BOX, A1, K1, P1];
const MINE = ['my|7a2f3687', 'my|508cafbb'];

// list_my_printers' entry for Bench K1.
const ENTRY = { id: '7a2f3687', printer_id: 'creality|k1', nickname: 'Bench K1', technology: 'fdm', price_per_kg: 22,
    time_factor: 1, spools: [{ hex: '#FF0000', material: 'PLA', price: 20 }, { hex: '#1A1A1A' }],
    machine_id: 'my|7a2f3687', machine: 'Creality K1', build_mm: [220, 220, 250], nozzle_mm: 0.6, layer_mm: 0.28 };

/* ---------------------------------------------------------------- the list */
test('a printer of mine is told by its my| id or its flag', () => {
    assert.ok(logic.isMine(MY_K1));
    assert.ok(logic.isMine('my|abc'));
    assert.ok(logic.isMine({ id: 'MY|abc' }));
    assert.ok(!logic.isMine(K1));
    assert.ok(!logic.isMine(null));
    assert.equal(logic.entryId('my|7a2f3687'), '7a2f3687');
    assert.equal(logic.entryId('7a2f3687'), '7a2f3687');
    assert.equal(logic.machineId('7a2f3687'), 'my|7a2f3687');
});

test('the Maker box starts with My printers, then every maker A to Z', () => {
    same(logic.makerOptions(LIST), [
        { value: 'My printers', label: '★ My printers' },
        { value: 'AnyCubic', label: 'AnyCubic' },
        { value: 'Bambu Lab', label: 'Bambu Lab' },
        { value: 'Creality', label: 'Creality' },
    ]);
    same(logic.makerOptions([A1, K1]).map(o => o.value), ['Bambu Lab', 'Creality'], 'no heading with none of mine');
});

test('under My printers: each by nickname, with the machine it is', () => {
    same(logic.modelOptions(LIST, 'My printers', MINE), [
        { value: 'my|7a2f3687', label: 'Bench K1 — Creality K1' },
        { value: 'my|508cafbb', label: 'Box — Your own design' },
    ]);
    const kept = { ...MY_K1, model: 'Creality K1' };
    same(logic.modelOptions([kept], 'My printers'), [{ value: 'my|7a2f3687', label: 'Creality K1' }],
        'kept under the machine\'s own name: said once');
    same(logic.modelOptions([{ ...kept, model: 'Creality K1 (2)' }], 'My printers'),
        [{ value: 'my|7a2f3687', label: 'Creality K1 (2) — Creality K1' }]);
    same(logic.modelOptions(LIST, 'Bambu Lab'), [{ value: 'bambu lab|a1 mini', label: 'A1 mini — on this PC' }]);
    same(logic.modelOptions(LIST, 'Creality'), [{ value: 'creality|k1', label: 'K1' }], 'mine never shows under its maker');
});

test('mine keep the order they are kept in, whatever the list order', () => {
    same(logic.mine(LIST, ['my|508cafbb', 'my|7a2f3687']).map(m => m.id), ['my|508cafbb', 'my|7a2f3687']);
    same(logic.mine(LIST).map(m => m.id), MINE, 'as listed without an order');
});

test('chips: one per printer of mine, the chosen one pressed', () => {
    const chips = logic.chips(LIST, 'my|508cafbb', MINE);
    same(chips.map(c => [c.id, c.name, c.machine, c.pressed]), [
        ['my|7a2f3687', 'Bench K1', 'Creality K1', false],
        ['my|508cafbb', 'Box', 'Your own design', true],
    ]);
    assert.equal(chips[0].title, 'Bench K1: Creality K1, 0.4 mm nozzle, plate 220 × 220 × 250 mm');
    assert.equal(chips[1].title, 'Box: Your own design, 22 µm pixels, plate 100 × 60 × 150 mm');
    assert.equal(logic.chips([{ ...MY_K1, model: 'Creality K1' }])[0].machine, '', 'no small text that repeats the name');
    same(logic.chips([A1, K1], 'creality|k1'), []);
});

/* ---------------------------------------------------------------- the star */
test('the star: add a catalogue printer, or show it is mine already', () => {
    same(logic.star(null, LIST), { state: 'none' });
    same(logic.star(A1, LIST, MINE), { state: 'add' });
    same(logic.star(MY_K1, LIST, MINE), { state: 'mine', id: 'my|7a2f3687', nickname: 'Bench K1' });
    same(logic.star(K1, LIST, MINE), { state: 'owned', twin: { id: 'my|7a2f3687', nickname: 'Bench K1' } },
        'the catalogue K1 points at the one of mine it already is');
});

test('Add to My printers sends the printer, and only the tuning that differs from it', () => {
    same(logic.addPayload(K1, { unit: '0.4', layer: '0.2' }), { printer_id: 'creality|k1', nickname: '' });
    same(logic.addPayload(K1, { unit: '0,6', layer: '0.28' }),
        { printer_id: 'creality|k1', nickname: '', nozzle_mm: 0.6, layer_mm: 0.28 });
    same(logic.addPayload(K1, { unit: '4', layer: '3' }), { printer_id: 'creality|k1', nickname: '' },
        'a nozzle or layer the engine would refuse is left to the printer\'s own');
    same(logic.addPayload(P1, { unit: '20', layer: '0.05' }), { printer_id: 'anycubic|photon p1', nickname: '' },
        'a catalogue resin printer keeps its own pixel');
    assert.equal(logic.addPayload(MY_K1, {}), null, 'one of mine is not added again');
    assert.equal(logic.addPayload(null), null);
});

/* ---------------------------------------------------------------- which one is chosen */
test('Print check starts on the one asked for, then stays, then falls back', () => {
    assert.equal(logic.startId(LIST, { choose: 'my|508cafbb', current: 'creality|k1' }), 'my|508cafbb');
    assert.equal(logic.startId(LIST, { current: 'creality|k1', remembered: 'my|508cafbb' }), 'creality|k1');
    assert.equal(logic.startId(LIST, { current: 'my|gone', fallback: 'creality|k1', remembered: 'my|508cafbb' }),
        'creality|k1', 'a removed one of mine gives way to the printer it was');
    assert.equal(logic.startId(LIST, { remembered: 'my|gone' }), 'my|7a2f3687', 'then the first of mine');
    assert.equal(logic.startId([K1, A1, P1], {}), 'bambu lab|a1 mini', 'then one this PC\'s slicer knows');
    assert.equal(logic.startId([K1, P1], {}), 'creality|k1');
    assert.equal(logic.startId([], {}), null);
});

test('the same printer with the same sizes is the same answer', () => {
    assert.ok(logic.sameTuning(MY_K1, { ...MY_K1 }));
    assert.ok(!logic.sameTuning(MY_K1, { ...MY_K1, nozzle_mm: 0.6 }), 'a new nozzle is a new question');
    assert.ok(!logic.sameTuning(MY_K1, { ...MY_K1, build_mm: [220, 220, 300] }));
    assert.ok(!logic.sameTuning(K1, MY_K1), 'another id');
    assert.ok(!logic.sameTuning(null, K1));
});

/* ---------------------------------------------------------------- the form */
test('the form for one of mine: every value as typed, the time factor carried', () => {
    const f = logic.formFrom(ENTRY, { ...MY_K1, layer_mm: 0.28 });
    same({ ...f, spools: undefined }, {
        id: '7a2f3687', printer_id: 'creality|k1', technology: 'fdm', machine: 'Creality K1', nickname: 'Bench K1',
        nozzle: '0.6', pixel: '', layer: '0.28', width: '220', depth: '220', height: '250',
        price: '22', time: '1', usualLayer: 0.28,
    });
    same(f.spools, [{ hex: '#FF0000', material: 'PLA', price: '20' }, { hex: '#1A1A1A', material: '', price: '' }]);
});

test('editing one of mine sends back every field the engine keeps', () => {
    const f = logic.formFrom(ENTRY, MY_K1);
    f.nickname = '  Bench K1  ';
    f.spools.push({ hex: 'f80', material: ' PETG ', price: '18,5' });
    f.price = '24.99';
    const out = logic.validate(f);
    same(out, { ok: true, payload: {
        printer_id: 'creality|k1', nickname: 'Bench K1', id: '7a2f3687', nozzle_mm: 0.6, layer_mm: 0.28,
        spools: [{ hex: '#FF0000', material: 'PLA', price: 20 }, { hex: '#1A1A1A' }, { hex: '#FF8800', material: 'PETG', price: 18.5 }],
        price_per_kg: 24.99, price_per_litre: null, time_factor: 1,
    } });
    f.time = '';
    assert.ok(!('time_factor' in logic.validate(f).payload), 'no factor kept, none sent: the engine keeps 1');
    const typed = logic.formFrom(ENTRY, MY_K1);
    typed.layer = '';
    typed.price = '';
    const cleared = logic.validate(typed).payload;
    assert.equal(cleared.layer_mm, null, 'an emptied layer goes back to the usual one');
    assert.equal(cleared.price_per_kg, null);
});

test('create your own: name, kind, build size and nozzle or pixel', () => {
    const f = logic.blankForm('fdm');
    Object.assign(f, { nickname: 'Workshop Ender', width: '235', depth: '235', height: '250', nozzle: '0.4', layer: '' });
    same(logic.validate(f), { ok: true, payload: {
        printer_id: '', nickname: 'Workshop Ender', technology: 'fdm', build_mm: [235, 235, 250], nozzle_mm: 0.4,
        layer_mm: null, spools: [], price_per_kg: null, price_per_litre: null,
    } });
    const r = logic.blankForm('resin');
    Object.assign(r, { nickname: 'Box', width: '100', depth: '60', height: '150', pixel: '22', layer: '0.05', price: '35' });
    r.spools = [{ hex: '#FFFFFF' }];
    same(logic.validate(r).payload, {
        printer_id: '', nickname: 'Box', technology: 'resin', build_mm: [100, 60, 150], pixel_um: 22,
        layer_mm: 0.05, spools: [], price_per_kg: null, price_per_litre: 35,
    }, 'resin: a pixel, no nozzle, no spools, the price per litre');
});

test('what is refused before sending says which box and what to type', () => {
    const own = over => Object.assign(logic.blankForm('fdm'),
        { nickname: 'Kit', width: '200', depth: '200', height: '200' }, over);
    const refused = (form, field, pattern) => {
        const out = logic.validate(form);
        assert.equal(out.ok, false, field);
        assert.equal(out.field, field);
        assert.match(out.error, pattern);
    };
    refused(own({ nickname: '  ' }), 'nickname', /^Give your printer a name/);
    refused(own({ nickname: 'x'.repeat(41) }), 'nickname', /40 characters or fewer/);
    refused(own({ width: '' }), 'width', /^Type the build width in millimetres, from 1 to 5000\./);
    refused(own({ height: '9000' }), 'height', /build height/);
    refused(own({ depth: 'big' }), 'depth', /build depth/);
    refused(own({ nozzle: '3' }), 'nozzle', /^Type the nozzle fitted in millimetres, from 0\.1 to 2\. Most printers come with 0\.4\.$/);
    refused(own({ layer: '1.5' }), 'layer', /or leave it empty for the usual one/);
    refused(own({ price: '-1' }), 'price', /from 0 to 100000, or leave it empty/);
    refused(own({ technology: 'resin', pixel: '' }), 'pixel', /pixel size in µm, from 5 to 500/);
    refused(own({ spools: [{ hex: '#FF0000' }, { hex: 'red' }] }), 'spool-1-hex', /^Spool 2: type its colour as a hex code such as #FF8800/);
    refused(own({ spools: [{ hex: '#FF0000', price: 'lots' }] }), 'spool-0-price', /^Spool 1: type its price/);
    refused(own({ spools: Array.from({ length: 33 }, () => ({ hex: '#FFFFFF' })) }), 'spools', /Up to 32 spools/);
    // A catalogue printer needs no name (the engine names it) and no build size.
    const cat = logic.formFrom({ ...ENTRY, nickname: '' }, MY_K1);
    assert.equal(logic.validate(cat).ok, true);
});

test('hex colours as the engine keeps them', () => {
    assert.equal(logic.hex('#ff8800'), '#FF8800');
    assert.equal(logic.hex('ff8800'), '#FF8800');
    assert.equal(logic.hex(' F80 '), '#FF8800');
    assert.equal(logic.hex('#ff88'), '');
    assert.equal(logic.hex('orange'), '');
    assert.equal(logic.hex(null), '');
});

test('a new spool takes a colour not loaded yet', () => {
    same(logic.newSpool([]), { hex: '#FFFFFF', material: 'PLA', price: '' });
    assert.equal(logic.newSpool([{ hex: '#ffffff' }, { hex: '#1A1A1A' }]).hex, '#D7322D');
});

test('the line under each printer in the list', () => {
    assert.equal(logic.summary(ENTRY, '£'), 'Creality K1 · 0.6 mm nozzle · 0.28 mm layers · 2 spools · £22 a kg');
    assert.equal(logic.summary({ printer_id: '', technology: 'resin', build_mm: [100, 60, 150], pixel_um: 22,
        price_per_litre: 35, time_factor: 1.2 }, '₽'), 'Your own design, 100 × 60 × 150 mm · 22 µm pixels · ₽35 a litre',
        'no time factor shown: Match my slicer is where that is set');
    assert.equal(logic.summary({ printer_id: 'creality|k1', machine: 'Creality K1', technology: 'fdm', nozzle_mm: 0.4,
        spools: [{ hex: '#FFFFFF' }] }, '$'), 'Creality K1 · 0.4 mm nozzle · 1 spool');
});

test('removing asks first, in words that say it cannot be undone', () => {
    assert.equal(logic.removeQuestion('Bench K1'), 'Remove Bench K1 from My printers?');
    assert.match(logic.removeDetail(), /cannot be undone/);
    assert.match(logic.removeDetail(), /stays in the printer list/);
    assert.match(logic.removeDetail(true), /you made yourself/);
    assert.doesNotMatch(logic.removeDetail(true), /add it again/);
});

test('the price kept for Cost and time, when there is one', () => {
    same(logic.priceFor(ENTRY), { value: 22, nickname: 'Bench K1', id: 'my|7a2f3687' });
    same(logic.priceFor({ id: 'b', nickname: 'Box', technology: 'resin', price_per_litre: 35, price_per_kg: 9 }),
        { value: 35, nickname: 'Box', id: 'my|b' });
    assert.equal(logic.priceFor({ id: 'c', technology: 'fdm' }), null);
    assert.equal(logic.priceFor(null), null);
});

/* ---------------------------------------------------------------- the page */
test('every box the script looks for is on the page, loaded after Print check', () => {
    const html = read('ui/index.html');
    const ids = new Set([...source.matchAll(/\$\('([A-Za-z0-9_]+)'\)/g)].map(m => m[1]));
    for (const id of ids) assert.ok(html.includes(`id="${id}"`), `#${id} is on the page`);
    const at = name => html.indexOf(`<script src="js/${name}"></script>`);
    assert.ok(at('printer.js') > 0 && at('myprinters.js') > at('printer.js'));
    assert.ok(html.indexOf('id="myPrinters"') < html.indexOf('id="modal"'),
        'the dialog comes before #modal, so "Remove …?" shows on top of it');
    assert.match(html, /Used by Cost and time when its price box is empty\./);
    assert.ok(!/id="mypTime"/.test(html), 'no time factor box: Match my slicer does that');
});

test('My printers calls are about no model: tabs pass them through', () => {
    const ctx = vm.createContext({ window: {}, console });
    vm.runInContext(read('ui/js/tabs.js'), ctx);
    const tabs = ctx.window.meshwrightTabs.logic;
    for (const name of ['list_my_printers', 'save_my_printer', 'remove_my_printer']) assert.ok(tabs.isGlobal(name), name);
});

test('Colour printing and Cost name one of mine by its nickname', () => {
    const ctx = vm.createContext({ window: {}, console });
    vm.runInContext(read('ui/js/filaments.js'), ctx);
    const fl = ctx.window.meshwrightFilaments.logic;
    assert.equal(fl.displayName(MY_K1), 'Bench K1');
    assert.equal(fl.displayName(K1), 'Creality K1');
});

/* A stand-in page for Print check: the selects take <option> HTML and choose by value. */
function fakePage() {
    const nodes = new Map();
    const node = (id, tag = 'div') => {
        const listeners = {};
        const classes = new Set();
        let options = [];
        let value = '';
        const n = {
            id, tagName: tag.toUpperCase(), dataset: {}, style: {}, title: '', disabled: false, textContent: '', step: '',
            classList: {
                add: c => classes.add(c), remove: c => classes.delete(c), contains: c => classes.has(c),
                toggle: (c, on) => { const want = on === undefined ? !classes.has(c) : !!on; if (want) classes.add(c); else classes.delete(c); return want; },
            },
            get innerHTML() { return n._html || ''; },
            set innerHTML(html) {
                n._html = html;
                options = [...String(html).matchAll(/<option value="([^"]*)">([^<]*)<\/option>/g)]
                    .map(m => ({ value: m[1].replace(/&amp;/g, '&').replace(/&#39;/g, "'").replace(/&quot;/g, '"'), textContent: m[2] }));
                value = options.length ? options[0].value : '';
            },
            get options() { return options; },
            get value() { return value; },
            set value(v) { value = tag === 'select' ? (options.some(o => o.value === String(v)) ? String(v) : '') : String(v); },
            get selectedOptions() { return options.filter(o => o.value === value); },
            addEventListener(type, fn) { (listeners[type] = listeners[type] || []).push(fn); },
            fire(type) { for (const fn of listeners[type] || []) fn({ type, target: n }); },
            appendChild(kid) { return kid; }, focus() {}, scrollIntoView() {},
        };
        return n;
    };
    for (const id of ['printerMaker', 'printerModel']) nodes.set(id, node(id, 'select'));
    for (const id of ['printerSpec', 'printerUnitLabel', 'printResult', 'btnPrintCheck', 'chkThorough']) nodes.set(id, node(id));
    for (const id of ['printerUnit', 'printerLayer']) nodes.set(id, node(id, 'input'));
    const listeners = {};
    const events = [];
    const document = {
        getElementById: id => nodes.get(id) || null,
        createElement: tag => node('', tag),
        addEventListener(type, fn) { (listeners[type] = listeners[type] || []).push(fn); },
        dispatchEvent(e) { events.push(e); for (const fn of listeners[e.type] || []) fn(e); return true; },
        fire(type) { for (const fn of listeners[type] || []) fn({ type }); },
    };
    return { nodes, document, events };
}

// What check_printability answers, as much of it as Print check shows.
const REPORT = name => ({ printer: { name, basis: '0.4 mm nozzle', min_feature_mm: 0.4, technology: 'fdm', unit_mm: 0.4 },
    verdict: 'Every detail will print.', printable: true, issues: [], doubts: [] });

function drivePrintCheck(lists, remembered = null) {
    const page = fakePage();
    const store = new Map(remembered ? [['meshwright.printer', remembered]] : []);
    let call = 0;
    const api = { list_printers: async () => ({ success: true, ...lists[Math.min(call++, lists.length - 1)] }) };
    const window = { t: i18n.t, meshwrightI18n: i18n, pywebview: { api } };
    class CustomEvent { constructor(type, init) { this.type = type; this.detail = init && init.detail; } }
    const ctx = vm.createContext({
        window, document: page.document, console, CustomEvent,
        setInterval: () => 0, clearInterval() {}, setTimeout, clearTimeout,
        localStorage: { getItem: k => (store.has(k) ? store.get(k) : null), setItem: (k, v) => store.set(k, String(v)) },
    });
    vm.runInContext(source, ctx);          // myprinters.js first, for its logic (no DOMContentLoaded needed)
    vm.runInContext(read('ui/js/printer.js'), ctx);
    page.document.fire('DOMContentLoaded');
    return { page, window, printer: window.meshwrightPrinter, $: id => page.nodes.get(id), store };
}

test('Print check: My printers at the top, the first of them chosen, both boxes following', async () => {
    const { printer, $, page } = drivePrintCheck([{ machines: LIST, mine: MINE }]);
    assert.equal(await printer.reload(), true);
    same($('printerMaker').options.map(o => o.textContent), ['★ My printers', 'AnyCubic', 'Bambu Lab', 'Creality']);
    assert.equal($('printerMaker').value, 'My printers');
    same($('printerModel').options.map(o => o.textContent), ['Bench K1 — Creality K1', 'Box — Your own design']);
    assert.equal(printer.current().id, 'my|7a2f3687');
    assert.equal(printer.current().mine, true);
    assert.equal(printer.current().based_on_name, 'Creality K1');
    assert.equal($('printerSpec').textContent.startsWith('Creality K1 · 0.4 mm nozzle'), true);
    const listed = page.events.find(e => e.type === 'meshwright:printer-list');
    same(listed.detail.mine, MINE, 'My printers hears the list, in its order');

    assert.equal(printer.choose('my|508cafbb'), true, 'one click on a chip');
    assert.equal($('printerMaker').value, 'My printers');
    assert.equal($('printerModel').value, 'my|508cafbb');
    assert.equal($('printerUnitLabel').textContent, 'Pixel (µm)');
    assert.match($('printerSpec').textContent, /^Your own design · 22 µm per pixel · finest detail about 0\.044 mm · plate 100 × 60 × 150 mm$/,
        'a resin printer of their own has no screen size, and says so by leaving it out');
    assert.equal(printer.choose('nobody|nothing'), false);
});

test('a remembered printer wins over the first of mine; a removed one of mine gives way to its machine', async () => {
    const after = { machines: [MY_BOX, A1, K1, P1], mine: ['my|508cafbb'] };
    const { printer, $ } = drivePrintCheck([{ machines: LIST, mine: MINE }, after], 'creality|k1');
    await printer.reload();
    assert.equal(printer.current().id, 'creality|k1');
    assert.equal($('printerMaker').value, 'Creality');
    printer.choose('my|7a2f3687');
    await printer.reload();                       // Bench K1 removed
    assert.equal(printer.current().id, 'creality|k1', 'back to the Creality K1 it was');
});

test('reading the list again keeps the answer on screen for the same printer; a new nozzle drops it', async () => {
    const changed = { machines: [{ ...MY_K1, nozzle_mm: 0.6 }, MY_BOX, A1, K1, P1], mine: MINE };
    const { printer, $ } = drivePrintCheck([{ machines: LIST, mine: MINE }, { machines: LIST, mine: MINE }, changed]);
    await printer.reload();
    const report = REPORT('Bench K1');
    printer.restore(report);
    assert.equal(printer.snapshot(), report);
    await printer.reload();
    assert.equal(printer.snapshot(), report, 'same printer, same sizes: still the answer');
    await printer.reload();
    assert.equal(printer.snapshot(), null, 'its nozzle changed: the answer was about another');
    assert.equal($('printResult').innerHTML, '');
});

test('adding the printer chosen keeps its answer (keepReport), as it is the same machine', async () => {
    const before = { machines: [A1, K1, P1], mine: [] };
    const { printer } = drivePrintCheck([before, { machines: LIST, mine: MINE }], 'creality|k1');
    await printer.reload();
    const report = REPORT('Creality K1');
    printer.restore(report);
    await printer.reload({ choose: 'my|7a2f3687', keepReport: true });
    assert.equal(printer.current().id, 'my|7a2f3687');
    assert.equal(printer.snapshot(), report);
});

test('a printer nobody picked is a guess; one asked for, one of mine or the only one installed is not', () => {
    assert.equal(logic.startIsGuess([K1, P1], {}), true);
    assert.equal(logic.startIsGuess([K1, P1], { remembered: 'gone' }), true);
    assert.equal(logic.startIsGuess([K1, P1], { remembered: 'creality|k1' }), false);
    assert.equal(logic.startIsGuess([K1, A1, P1], {}), false, 'this PC\'s slicer knows just one');
    assert.equal(logic.startIsGuess([K1, A1, { ...P1, installed: true }], {}), true,
        'a slicer\'s whole list of machines says nothing about the one they own');
    assert.equal(logic.startIsGuess(LIST, {}), false, 'one of mine');
});

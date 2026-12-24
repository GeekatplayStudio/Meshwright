/*
 * Pick the right filament, in Before you print (ui/js/pickfilament.js): every short answer
 * leads to a page of the guide, and the words fit the printer and the spools known.
 */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const test = require('node:test');
// The window's words: English, as in the window with no other language chosen.
const i18n = require('../ui/js/i18n.js');

const root = path.join(__dirname, '..');
const source = fs.readFileSync(path.join(root, 'ui/js/pickfilament.js'), 'utf8');
const html = fs.readFileSync(path.join(root, 'ui/index.html'), 'utf8');
const context = vm.createContext({ window: { t: i18n.t, meshwrightI18n: i18n }, console });
vm.runInContext(source, context);
const { logic } = context.window.meshwrightPickFilament;
const kinds = JSON.parse(fs.readFileSync(path.join(root, 'engine/data/knowledge/types.json'), 'utf8'));
const types = Object.fromEntries((Array.isArray(kinds) ? kinds : kinds.types).map(t => [t.id, t]));

const FDM = { technology: 'fdm' }, RESIN = { technology: 'resin' };

test('every answer is a kind in the guide, under the name the guide gives it', () => {
    for (const [want, kind, name, note] of [...logic.FILAMENT, ...logic.RESIN, logic.FINE]) {
        assert.ok(types[kind], kind);
        assert.equal(types[kind].name, name);
        assert.ok(want && note);
    }
    assert.ok(logic.FILAMENT.every(a => types[a[1]].form === 'filament'));
    assert.ok([...logic.RESIN, logic.FINE].every(a => types[a[1]].form === 'resin'));
});

test('a resin printer is offered resins; any other, filaments and the way to fine detail', () => {
    assert.ok(logic.needs(RESIN).every(a => types[a[1]].form === 'resin'));
    assert.equal(logic.title(RESIN), 'Pick the right resin');
    for (const printer of [FDM, null]) {
        const offered = logic.needs(printer);
        assert.equal(offered.at(-1)[3], 'Needs a resin printer.');
        assert.ok(offered.slice(0, -1).every(a => types[a[1]].form === 'filament'));
        assert.equal(logic.title(printer), 'Pick the right filament');
    }
});

test('what is said about the spools is true for each printer', () => {
    const spools = [{ hex: '#D7322D', material: 'PLA' }];
    assert.equal(logic.spoolsButton(null, []), 'Choose your printer');
    assert.equal(logic.spoolsButton({ mine: false }, []), 'Add to My printers');
    assert.equal(logic.spoolsButton({ mine: true }, []), 'Add my spools…');
    assert.equal(logic.spoolsButton({ mine: true }, spools), 'Change my spools…');
    assert.match(logic.spoolsHint({ mine: true }, spools), /^Loaded on this printer/);
    assert.match(logic.spoolsHint({ mine: true }, []), /^No spools/);
    assert.equal(logic.spoolName({ hex: '#d7322d', material: 'PLA' }, 2), 'Spool 2: PLA #D7322D');
});

test('the card is on the page right after Print check, with everything it uses', () => {
    for (const id of new Set([...source.matchAll(/\$\('([A-Za-z0-9_]+)'\)/g)].map(m => m[1]))) {
        assert.match(html, new RegExp(`id="${id}"`), `#${id}`);
    }
    assert.match(html, /<script src="js\/pickfilament\.js"><\/script>/);
    assert.match(html, /name="colourWay" value="filaments"/);
    const at = ['cardPrinter', 'cardFilament', 'cardStand'].map(id => html.indexOf(`id="${id}"`));
    assert.ok(html.indexOf('Before you print') < at[0] && at[0] < at[1] && at[1] < at[2]);
});

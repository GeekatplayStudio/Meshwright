/*
 * pywebview's bridge object arrives before its functions. A start-up wait that stops at the
 * object asks too early, gets an error and never asks again: the printer list stayed empty.
 */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');

const folder = path.join(__dirname, '../ui/js');

test('no start-up wait stops at the bridge object alone', () => {
    for (const name of fs.readdirSync(folder).filter(n => n.endsWith('.js'))) {
        const code = fs.readFileSync(path.join(folder, name), 'utf8');
        for (const [wait] of code.matchAll(/const ready = setInterval\([\s\S]*?\}, 300\);/g)) {
            assert.doesNotMatch(wait, /if \(!?api\(\)\)/, `${name}: wait for a function, not for api()`);
        }
    }
});

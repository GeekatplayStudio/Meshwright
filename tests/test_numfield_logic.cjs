// The − and + buttons of every number field (ui/js/numfield.js): where a step lands.
const test = require('node:test');
const assert = require('node:assert/strict');
const { stepped } = require('../ui/js/numfield.js');

test('one step up or down, at the step the field has', () => {
    assert.equal(stepped('5', 1, 0.5, 1, 200, ''), '5.5');
    assert.equal(stepped('5', -1, 0.5, 1, 200, ''), '4.5');
    assert.equal(stepped('0.45', 1, 0.01, 0.2, 1.5, ''), '0.46');
    assert.equal(stepped('0.2', 1, 0.05, 0, 1, ''), '0.25', 'no 0.25000000000000006');
});

test('Shift moves ten steps', () => {
    assert.equal(stepped('6', 10, 0.1, 0.2, 30, ''), '7');
    assert.equal(stepped('100000', -10, 1000, 20, NaN, ''), '90000');
});

test('the limits hold', () => {
    assert.equal(stepped('199.5', 10, 0.5, 1, 200, ''), '200');
    assert.equal(stepped('1', -1, 0.5, 1, 200, ''), '1');
    assert.equal(stepped('0.3', -10, 0.1, 0.1, 5, ''), '0.1');
});

test('the value keeps the decimals it was typed with', () => {
    assert.equal(stepped('1.25', 1, 1, 0, 10, ''), '2.25');
    assert.equal(stepped('10', 1, 1, 0.01, 1000, ''), '11', 'a step of "any" given as data-step 1');
});

test('an empty box starts from its hint, or from its lowest value', () => {
    assert.equal(stepped('', 1, 0.05, 0, 1, '0.2'), '0.25');
    assert.equal(stepped('', -1, 0.1, 0.8, 20, '1.2'), '1.1');
    assert.equal(stepped('', 1, 0.5, 0, 20, 'Auto'), '0', 'a word hint: the lowest value');
    assert.equal(stepped('', 1, 1, NaN, NaN, 'optional'), '0');
});

test('a comma typed as the decimal mark still counts', () => {
    assert.equal(stepped('3,5', 1, 0.5, 0, 10, ''), '4');
});

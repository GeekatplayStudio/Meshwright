/*
 * The binary preview transport, page side (ui/js/preview_transport.js): reading the body
 * the engine serves back into the arrays the base64 form carried, and never leaving the
 * view without its model when the quick way is blocked. docs/design/MODEL_TABS.md §5g.
 */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const vm = require('node:vm');
const path = require('node:path');
const test = require('node:test');
const { spawnSync } = require('node:child_process');

const root = path.join(__dirname, '..');
const source = fs.readFileSync(path.join(root, 'ui/js/preview_transport.js'), 'utf8');
const { t } = require('../ui/js/i18n.js');

/* A fresh page: its own module state, a fetch of the test's choosing, a log to read. */
function page({ fetch, origin = 'http://127.0.0.1:42001' } = {}) {
    const said = [];
    const context = vm.createContext({
        window: { meshwright: { log: (m, level) => said.push({ m, level }) } },
        console: { warn() {}, log() {} },
        t, setTimeout, clearTimeout, AbortController,
        location: { origin },
        fetch,
    });
    vm.runInContext(source, context);
    return { transport: context.window.meshwrightPreview, said, context };
}

const same = (actual, expected, msg) => assert.deepEqual(JSON.parse(JSON.stringify(actual)), expected, msg);

/* A body laid out as engine/preview.py binary_layout does: each array on a 16-byte boundary. */
function body(arrays, fields = {}) {
    const entries = [];
    let at = 0;
    for (const [name, dtype, values] of arrays) {
        const Type = { float32: Float32Array, uint32: Uint32Array, uint8: Uint8Array }[dtype];
        at = Math.ceil(at / 16) * 16;
        entries.push({ name, dtype, offset: at, count: values.length, shape: [values.length], Type, values });
        at += values.length * Type.BYTES_PER_ELEMENT;
    }
    const buffer = new ArrayBuffer(at);
    for (const e of entries) new e.Type(buffer, e.offset, e.count).set(e.values);
    const layout = { id: 7, tab: 't1', bytes: at, fields,
        arrays: entries.map(({ name, dtype, offset, count, shape }) => ({ name, dtype, offset, count, shape })) };
    return { buffer, layout };
}

const SAMPLE = [
    ['vertices', 'float32', [0, 1, 2, 3.5, -4, 5, 6, 7, 8.25]],
    ['faces', 'uint32', [0, 1, 2]],
    ['boundary_edges', 'uint32', []],
    ['uvs', 'float32', [0, 0, 1, 0, 0.5, 1]],
    ['paint_slots', 'uint8', [1, 2, 3]],
];

/* ---------------------------------------------------------------- reading the body */
test('the body is read back into the arrays and fields of the preview', () => {
    const { transport } = page();
    const { buffer, layout } = body(SAMPLE, { face_count: 1, detail: { reduced: false, fraction: 1 } });
    const p = transport.logic.decode(buffer, layout);
    same(Array.from(p.vertices), [0, 1, 2, 3.5, -4, 5, 6, 7, 8.25]);
    same(Array.from(p.faces), [0, 1, 2]);
    assert.equal(p.boundary_edges.length, 0);
    same(Array.from(p.uvs), [0, 0, 1, 0, 0.5, 1]);
    same(Array.from(p.paint_slots), [1, 2, 3]);
    assert.equal(p.vertices.constructor.name, 'Float32Array');
    assert.equal(p.faces.constructor.name, 'Uint32Array');
    assert.equal(p.paint_slots.constructor.name, 'Uint8Array');
    assert.equal(p.vertices.buffer, buffer, 'viewed in place, not copied');
    same(p.detail, { reduced: false, fraction: 1 });
    assert.equal(p.face_count, 1);
});

test('a body that does not add up is refused, not drawn wrong', () => {
    const { transport } = page();
    const { buffer, layout } = body(SAMPLE);
    assert.throws(() => transport.logic.decode(buffer.slice(0, buffer.byteLength - 1), layout), /expected/);
    const shifted = JSON.parse(JSON.stringify(layout));
    shifted.arrays[0].offset = 2;
    assert.throws(() => transport.logic.decode(buffer, shifted), /does not fit/);
    const past = JSON.parse(JSON.stringify(layout));
    past.arrays[1].count = 1000;
    assert.throws(() => transport.logic.decode(buffer, past), /does not fit/);
    const odd = JSON.parse(JSON.stringify(layout));
    odd.arrays[0].dtype = 'float64';
    assert.throws(() => transport.logic.decode(buffer, odd), /Unknown array type/);
    assert.throws(() => transport.logic.decode(null, layout), /No preview body/);
    assert.throws(() => transport.logic.decode(buffer, {}), /No preview layout/);
});

test('the wait for a body grows with its size', () => {
    const { transport } = page();
    assert.equal(transport.logic.timeoutMs(0), 8000);
    assert.ok(transport.logic.timeoutMs(40e6) >= 10000);
});

/* ---------------------------------------------------------------- the engine's own bytes */
test('bytes the engine lays out decode to exactly its base64 arrays', (t) => {
    const python = [path.join(root, '.venv', 'Scripts', 'python.exe'), path.join(root, '.venv', 'bin', 'python')]
        .find((p) => fs.existsSync(p));
    if (!python) { t.skip('no project Python'); return; }
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'mw-p7-'));
    const script = path.join(dir, 'make.py');
    fs.writeFileSync(script, [
        'import json, sys',
        `sys.path.insert(0, ${JSON.stringify(root)})`,
        'import numpy as np, trimesh',
        'from engine import preview as PV',
        'mesh = trimesh.creation.icosphere(subdivisions=2, radius=10.0)',
        'slots = (np.arange(len(mesh.faces)) % 3).astype(np.uint8)',
        'uv = np.random.default_rng(1).random((len(mesh.faces), 3, 2)).astype(np.float32)',
        'b64 = PV.build_mesh_preview(mesh, uv, face_slots=slots)',
        'with PV.raw_arrays():',
        '    raw = PV.build_mesh_preview(mesh, uv, face_slots=slots)',
        'arrays, layout = PV.binary_layout(raw)',
        'with open(sys.argv[1], "wb") as f:',
        '    at = 0',
        '    for offset, arr in arrays:',
        '        f.write(b"\\0" * (offset - at)); f.write(arr.tobytes()); at = offset + arr.nbytes',
        'print(json.dumps({"layout": layout, "b64": b64}))',
    ].join('\n'));
    const bin = path.join(dir, 'body.bin');
    const run = spawnSync(python, [script, bin], { encoding: 'utf8' });
    try {
        assert.equal(run.status, 0, run.stderr);
        const { layout, b64 } = JSON.parse(run.stdout);
        const file = fs.readFileSync(bin);
        const buffer = file.buffer.slice(file.byteOffset, file.byteOffset + file.byteLength);
        const { transport } = page();
        const p = transport.logic.decode(buffer, layout);
        const types = { vertices: Float32Array, faces: Uint32Array, boundary_edges: Uint32Array, uvs: Float32Array, paint_slots: Uint8Array };
        for (const [name, Type] of Object.entries(types)) {
            assert.ok(b64[name] !== undefined, `${name} is in the base64 form`);
            const raw = Buffer.from(b64[name], 'base64');
            const expected = new Type(raw.buffer.slice(raw.byteOffset, raw.byteOffset + raw.byteLength));
            assert.equal(p[name].length, expected.length, name);
            assert.deepEqual(Array.from(p[name]), Array.from(expected), name);
        }
        assert.equal(p.face_count, b64.face_count);
        same(p.detail, b64.detail);
    } finally {
        fs.rmSync(dir, { recursive: true, force: true });
    }
});

/* ---------------------------------------------------------------- answers through the wrapper */
function okFetch(buffer, seen) {
    return async (url, opts) => {
        if (seen) seen.push({ url, opts });
        return { ok: true, status: 200, arrayBuffer: async () => buffer };
    };
}

test('an answer naming a preview URL comes back with its preview', async () => {
    const { buffer, layout } = body(SAMPLE, { face_count: 1 });
    const seen = [];
    const { transport } = page({ fetch: okFetch(buffer, seen) });
    const engine = async () => ({ success: true, state_id: 3, gpu_key: [3, null], preview_url: 'http://127.0.0.1:5/preview/t1/7?t=x', preview_layout: layout });
    const res = await transport.wrap(engine, 'undo')();
    assert.equal(seen.length, 1);
    assert.equal(seen[0].opts.credentials, 'omit');
    assert.equal(res.preview_url, undefined, 'the URL is not passed on');
    assert.equal(res.preview_layout, undefined);
    same(Array.from(res.preview.faces), [0, 1, 2]);
    assert.equal(res.preview.face_count, 1);
    same(res.gpu_key, [3, null]);
});

test('answers without a URL, and the engine\'s own preview calls, are left alone', async () => {
    let fetched = 0;
    const { transport } = page({ fetch: async () => { fetched++; throw new Error('no'); } });
    const plain = { success: true, preview: { vertices: 'AAAA' } };
    assert.equal(await transport.wrap(async () => plain, 'undo')(), plain);
    const omitted = { success: true, preview_omitted: true };
    assert.equal(await transport.wrap(async () => omitted, 'tab_switch')(), omitted, 'a kept GPU copy: nothing fetched');
    const fb = async () => 1;
    assert.equal(transport.wrap(fb, 'preview_base64'), fb);
    const once = transport.wrap(async () => 2, 'undo');
    assert.equal(transport.wrap(once, 'undo'), once, 'never wrapped twice');
    assert.equal(fetched, 0);
});

test('a blocked fetch falls back to base64 at once, and twice gives the quick way up for good', async () => {
    const { buffer, layout } = body(SAMPLE);
    let fetches = 0;
    const { transport, said } = page({ fetch: async () => { fetches++; throw new TypeError('Failed to fetch'); } });
    const asked = [], switched = [];
    const api = {
        preview_base64: async (tab, id, key) => { asked.push([tab, id, key]); return { success: true, preview: { vertices: 'b64', faces: 'b64' } }; },
        preview_transport: async (on, origin) => { switched.push([on, origin]); return { success: true, binary: !!on }; },
    };
    transport.install(api);
    assert.equal(await transport.hello(), 'binary');
    same(switched, [[true, 'http://127.0.0.1:42001']], 'the page names its own origin');
    assert.equal(await transport.hello(), 'binary', 'said once per page');
    assert.equal(switched.length, 1);

    const answer = () => ({ success: true, gpu_key: [4, null], preview_url: 'http://127.0.0.1:5/x', preview_layout: layout });
    const first = await transport.wrap(async () => answer(), 'repair')();
    same(first.preview, { vertices: 'b64', faces: 'b64' }, 'drawn regardless, the old way');
    same(asked, [['t1', 7, [4, null]]]);
    assert.equal(transport.mode, 'binary', 'one failure is not yet a pattern');
    assert.equal(said.length, 0);

    const second = await transport.wrap(async () => answer(), 'undo')();
    assert.ok(second.preview);
    assert.equal(transport.mode, 'base64');
    same(switched[1], [false, ''], 'the engine stops offering URLs');
    assert.equal(said.length, 1, 'one plain line in the log');
    assert.match(said[0].m, /firewall or antivirus/);
    assert.equal(fetches, 2);

    await transport.wrap(async () => answer(), 'redo')();
    assert.equal(said.length, 1, 'and only once');
    assert.ok(buffer.byteLength > 0);
});

test('a broken body or an error status falls back too', async () => {
    const { buffer, layout } = body(SAMPLE);
    for (const fetch of [
        async () => ({ ok: false, status: 403, arrayBuffer: async () => new ArrayBuffer(0) }),
        okFetch(buffer.slice(0, 8)),
    ]) {
        const { transport } = page({ fetch });
        transport.install({ preview_base64: async () => ({ success: true, preview: { vertices: 'b64' } }) });
        const res = await transport.wrap(async () => ({ success: true, preview_url: 'u', preview_layout: layout }), 'undo')();
        same(res.preview, { vertices: 'b64' });
    }
});

test('a fallback for a model that has moved on leaves the newer answer to draw it', async () => {
    const { layout } = body(SAMPLE);
    const { transport } = page({ fetch: async () => { throw new Error('blocked'); } });
    transport.install({ preview_base64: async () => ({ success: false, stale: true, error: '' }) });
    const res = await transport.wrap(async () => ({ success: true, preview_url: 'u', preview_layout: layout }), 'undo')();
    assert.equal(res.preview, undefined);
    assert.equal(res.preview_superseded, true);
});

test('a page whose origin the engine refuses keeps base64', async () => {
    const { transport } = page({ fetch: okFetch(new ArrayBuffer(0)), origin: 'null' });
    const switched = [];
    transport.install({ preview_transport: async (on, origin) => { switched.push(origin); return { success: true, binary: false }; } });
    assert.equal(await transport.hello(), 'off');
    same(switched, ['null']);
});

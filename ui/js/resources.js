/*
 * The resource monitor: what Meshwright is using on this computer.
 *
 * A column of its own at the left edge of the workspace, under the top bar. Closed it
 * is a thin tab whose colour says how heavily Meshwright is loading the machine;
 * open, the 3D view gets narrower to make room (it never slides over anything).
 *
 * The numbers come from engine/resources.py through api().resource_usage(open). A
 * background thread there takes the readings, so asking costs nothing; asking is
 * also what keeps it going. Open, this asks every 1.5 s; closed, every 5 s, only for
 * the colour; with the window minimised, not at all.
 *
 * The level logic is pure and exposed as window.meshwrightResources.logic for
 * tests/test_resources.cjs.
 */
(function () {
    'use strict';

    const $ = id => document.getElementById(id);
    const api = () => (window.pywebview && window.pywebview.api) || null;
    const REMEMBER = 'meshwright.resources.open';
    const OPEN_POLL_MS = 1500;
    const CLOSED_POLL_MS = 5000;

    /* ---------- how heavy is heavy ----------
       The closed tab's colour is the worst of four measures, each with an amber
       ("warn") and a red ("bad") line. One place for all of them, and why:

       ramShare     Meshwright's own share of all the computer's memory. Open and
                    idle it holds 0.3-0.8 GB, a few per cent of an 8-16 GB machine; a
                    big model with its undo history can take several GB. At a quarter
                    the rest of the computer starts to feel it; at a half, with Windows
                    and a browser alongside, the machine is close to swapping to disk.
       ramLeft      Memory the whole computer still has free (lower is worse). Windows
                    starts compressing and paging memory below about a fifth free and
                    slows badly below a tenth. Not always Meshwright's doing, but it
                    decides whether the next big model opens, so it counts, and the
                    tooltip says which measure set the colour.
       vramShare    Meshwright's share of the graphics card's own memory. Past half,
                    the 3D view is competing with games and other programs for it;
                    past 80 % Windows starts moving it out to system memory, drawing
                    slows sharply and the 3D view can be lost. Not counted for
                    integrated graphics, whose "own" memory is a small slice of system
                    memory (ramShare and ramLeft cover them).
       cpuSustained Meshwright's share of the whole processor, averaged over 15 s so a
                    short burst while a repair starts does not flash the tab. Half the
                    processor for that long slows everything else visibly; above 85 %
                    the machine has nothing left to give. */
    const THRESHOLDS = Object.freeze({
        ramShare: Object.freeze({ warn: 0.25, bad: 0.50 }),
        ramLeft: Object.freeze({ warn: 0.20, bad: 0.10 }),
        vramShare: Object.freeze({ warn: 0.50, bad: 0.80 }),
        cpuSustained: Object.freeze({ warn: 50, bad: 85 }),
    });
    const RANK = { none: 0, ok: 1, warn: 2, bad: 3 };
    const WORDS = { none: 'not measured yet', ok: 'light', warn: 'heavy', bad: 'very heavy' };

    const finite = v => typeof v === 'number' && Number.isFinite(v);
    const pct = (share, digits = 0) => `${(share * 100).toFixed(digits)}%`;

    const logic = {
        THRESHOLDS,

        /* Memory in the units Windows shows: MB below a gigabyte, GB above. */
        bytes(n) {
            if (!finite(n) || n < 0) return '–';
            const mb = n / 1048576;
            if (mb < 1) return '< 1 MB';
            if (mb < 1024) return `${Math.round(mb)} MB`;
            const gb = mb / 1024;
            return `${gb < 10 ? gb.toFixed(1) : Math.round(gb)} GB`;
        },

        /* One measure against its lines. `lowerIsWorse` for free memory. */
        grade(value, lines, lowerIsWorse = false) {
            if (!finite(value)) return 'none';
            if (lowerIsWorse) return value <= lines.bad ? 'bad' : value <= lines.warn ? 'warn' : 'ok';
            return value >= lines.bad ? 'bad' : value >= lines.warn ? 'warn' : 'ok';
        },

        /* The level for a reading from resource_usage(): 'none', 'ok', 'warn' or 'bad',
           with every measure that could be judged and what it said, worst first. */
        level(reading, thresholds = THRESHOLDS) {
            if (!reading || !reading.ready || reading.available === false || !reading.ram) {
                return { level: 'none', word: WORDS.none, measures: [] };
            }
            const ram = reading.ram || {}, cpu = reading.cpu || {}, vram = reading.vram || {};
            const measures = [];
            const add = (key, value, text, lowerIsWorse) => {
                const level = logic.grade(value, thresholds[key], lowerIsWorse);
                if (level !== 'none') measures.push({ key, level, value, text });
            };
            if (finite(ram.bytes) && finite(ram.system_total) && ram.system_total > 0) {
                const share = ram.bytes / ram.system_total;
                add('ramShare', share, `Meshwright is using ${pct(share)} of this computer's memory`);
            }
            if (finite(ram.system_available) && finite(ram.system_total) && ram.system_total > 0) {
                const left = ram.system_available / ram.system_total;
                add('ramLeft', left, `this computer has ${pct(left)} of its memory free`, true);
            }
            if (vram.available && !vram.shared_memory_card && finite(vram.share)) {
                add('vramShare', vram.share, `Meshwright is using ${pct(vram.share)} of the graphics card's memory`);
            }
            if (finite(cpu.sustained)) {
                add('cpuSustained', cpu.sustained,
                    `Meshwright has kept the processor ${Math.round(cpu.sustained)}% busy for the last 15 seconds`);
            }
            if (!measures.length) return { level: 'none', word: WORDS.none, measures };
            measures.sort((a, b) => RANK[b.level] - RANK[a.level]);
            const level = measures[0].level;
            return { level, word: WORDS[level], measures };
        },

        /* What helps, for the measure that set an amber or red level. */
        advice(key) {
            return {
                ramShare: 'Simplifying the model, or closing the models you have finished with (the × on their tab), frees memory.',
                ramLeft: 'Closing other programs frees memory for Meshwright.',
                vramShare: 'Lowering Detail in the 3D view\'s toolbar uses less graphics memory.',
                cpuSustained: 'This eases when the current job finishes.',
            }[key] || '';
        },

        /* The sentence for an amber or red level: what is heavy, and what helps. */
        headline(judged) {
            if (!judged || judged.level === 'none' || judged.level === 'ok') return '';
            const worst = judged.measures.filter(m => m.level === judged.level);
            const what = worst.map(m => m.text).join('; ').replace(/^./, c => c.toUpperCase());
            return `${what}. ${logic.advice(worst[0].key)}`.trim();
        },

        /* The words for the closed tab's tooltip and aria-label: the level, why, the key
           numbers, and what clicking does. Colour is never the only signal. */
        describe(reading, judged = logic.level(reading)) {
            if (judged.level === 'none') {
                const why = reading && reading.available === false && reading.reason ? ` ${reading.reason}` : '';
                return `Resource use: ${judged.word}.${why} Click to show resource use.`;
            }
            const parts = [`Resource use: ${judged.word}.`];
            if (judged.level !== 'ok') parts.push(logic.headline(judged));
            const cpu = reading.cpu || {}, ram = reading.ram || {}, vram = reading.vram || {};
            const facts = [];
            if (finite(cpu.percent)) facts.push(`processor ${Math.round(cpu.percent)}%`);
            if (finite(ram.bytes)) {
                facts.push(`memory ${logic.bytes(ram.bytes)}`
                    + (finite(ram.system_total) && ram.system_total > 0 ? ` (${logic.share(ram.bytes / ram.system_total)} of this computer)` : ''));
            }
            if (vram.available && finite(vram.bytes)) {
                facts.push(`graphics memory ${logic.bytes(vram.bytes)}` + (finite(vram.total) ? ` of ${logic.bytes(vram.total)}` : ''));
            }
            if (facts.length) parts.push(`Meshwright: ${facts.join(', ')}.`);
            parts.push('Click to show resource use.');
            return parts.join(' ');
        },

        /* What the graphics card's busiest part is doing, in words. Windows names its
           engines 3D, Copy, VideoDecode, Compute_0 and so on. */
        engineWords(engine) {
            const e = String(engine || '').toLowerCase();
            if (!e) return '';
            if (e === '3d' || e.startsWith('graphics')) return 'mostly 3D drawing';
            if (e.startsWith('copy')) return 'mostly copying data';
            if (e.startsWith('video') || e.includes('codec')) return 'mostly video';
            if (e.startsWith('compute')) return 'mostly calculating';
            return `mostly ${engine}`;
        },

        /* A share as a percentage: one decimal below 10 %, where it still means something. */
        share(s) {
            return finite(s) ? pct(s, s < 0.1 ? 1 : 0) : '–';
        },

        /* "All open models", from api().workspace_memory(): how many, how many are put
           away on disk, what the ones in memory hold, and how many are kept ready.
           Null with fewer than two models (the "This model" figures say it all then). */
        allModels(memory) {
            const tabs = memory && memory.success !== false && Array.isArray(memory.tabs) ? memory.tabs : [];
            if (tabs.length < 2) return null;
            const parked = tabs.filter(t => t.status === 'parked').length;
            const held = tabs.reduce((sum, t) => sum + (t.status === 'parked' ? 0 : Number(t.bytes) || 0), 0);
            const count = parked ? `${tabs.length} (${parked} put away on disk)` : `${tabs.length}`;
            const ready = Number(memory.max_hot) || 0;
            const budget = Number(memory.hot_budget) || 0;
            const note = ready
                ? `Up to ${ready} models stay ready in memory${budget ? `, the ones not on screen using at most ${logic.bytes(budget)}` : ''}. `
                  + 'The rest are put away on disk and come back in a moment when their tab is clicked.'
                : '';
            return { count, memory: held < 1048576 ? 'under 1 MB' : `about ${logic.bytes(held)}`, note };
        },

        /* A sparkline as SVG polyline points, in a w x h box. `t` holds seconds before
           the newest reading (0 or less); the box spans `span` seconds. Missing values
           are left out rather than drawn as zero. */
        sparkPoints(t, values, max, w = 100, h = 20, span = 60) {
            if (!Array.isArray(t) || !Array.isArray(values) || !(max > 0)) return '';
            const out = [];
            for (let i = 0; i < values.length && i < t.length; i++) {
                const v = values[i];
                if (!finite(v) || !finite(t[i])) continue;
                const x = w + (Math.max(-span, t[i]) / span) * w;
                const y = h - Math.min(1, Math.max(0, v / max)) * (h - 1) - 0.5;
                out.push(`${x.toFixed(1)},${y.toFixed(1)}`);
            }
            return out.length > 1 ? out.join(' ') : '';
        },
    };

    /* ---------- the column ---------- */
    let isOpen = false;
    let timer = null;
    let asking = false;
    let workspace = null;           // the last api().workspace_memory(), while the panel is open
    let workspaceAt = 0;

    function setOpen(open, remember = true) {
        isOpen = !!open;
        const box = $('resMonitor'), tab = $('resTab'), panel = $('resPanel');
        if (!box) return;
        box.classList.toggle('open', isOpen);
        tab.setAttribute('aria-expanded', isOpen ? 'true' : 'false');
        // Closed, nothing inside can take the keyboard focus or be read out.
        if (isOpen) panel.removeAttribute('inert'); else panel.setAttribute('inert', '');
        if (remember) {
            try { localStorage.setItem(REMEMBER, isOpen ? '1' : '0'); } catch { /* a preference, not a requirement */ }
        }
        schedule(0);
    }

    function schedule(ms) {
        clearTimeout(timer);
        timer = null;
        if (document.hidden) return;            // minimised: ask again when it is back
        timer = setTimeout(poll, ms);
    }

    async function poll() {
        timer = null;
        const bridge = api();
        if (!bridge || typeof bridge.resource_usage !== 'function') { schedule(1000); return; }
        if (asking) return;
        asking = true;
        let reading = null;
        try {
            reading = await bridge.resource_usage(isOpen);
        } catch {
            reading = null;
        } finally {
            asking = false;
        }
        if (reading && reading.success === false) reading = null;
        // Every open model's figures, every few seconds while the panel shows them.
        if (isOpen && typeof bridge.workspace_memory === 'function' && Date.now() - workspaceAt > 4000) {
            workspaceAt = Date.now();
            try {
                const m = await bridge.workspace_memory();
                workspace = m && m.success ? m : null;
            } catch {
                workspace = null;
            }
        }
        render(reading);
        // The engine's first reading comes half a second after it is first asked.
        const first = reading && reading.ready === false;
        schedule(first ? 700 : isOpen ? OPEN_POLL_MS : CLOSED_POLL_MS);
    }

    /* ---------- showing a reading ---------- */
    function set(id, value) {
        const el = $(id);
        if (el && el.textContent !== value) el.textContent = value;
    }

    function spark(id, t, values, max) {
        const line = document.querySelector(`#${id} polyline`);
        if (line) line.setAttribute('points', logic.sparkPoints(t, values, max));
    }

    function row(id, available) {
        const el = $(id);
        if (el) el.classList.toggle('resmon-na', !available);
    }

    function renderTab(reading) {
        const tab = $('resTab');
        if (!tab) return;
        const judged = logic.level(reading);
        const words = logic.describe(reading, judged);
        tab.dataset.level = judged.level;
        if (tab.title !== words) tab.title = words;
        if (tab.getAttribute('aria-label') !== words) tab.setAttribute('aria-label', words);
        return judged;
    }

    function render(reading) {
        const judged = renderTab(reading);
        if (!isOpen) return;

        if (!reading || !reading.ready) {
            set('resLevel', reading ? 'Measuring…' : 'Waiting for Meshwright to answer…');
            return;
        }
        if (reading.available === false) {
            set('resLevel', `Not available. ${reading.reason || ''}`.trim());
            return;
        }
        const level = $('resLevel');
        level.dataset.level = judged.level;
        set('resLevel', judged.level === 'none' ? 'Measuring…'
            : judged.level === 'ok' ? 'Light: Meshwright is not straining this computer.'
                : `${judged.word[0].toUpperCase()}${judged.word.slice(1)}. ${logic.headline(judged)}`);

        const h = reading.history || null;
        const cpu = reading.cpu || {}, ram = reading.ram || {}, gpu = reading.gpu || {}, vram = reading.vram || {};
        const total = ram.system_total || 0;

        // Processor
        set('resCpu', `${Math.round(cpu.percent || 0)}%`);
        set('resCpuNote', `of the whole processor (${cpu.cores || '?'} cores) · ${reading.processes || 1} `
            + `${reading.processes === 1 ? 'process' : 'processes'}`);
        if (h) spark('resCpuSpark', h.t, h.cpu, 100);

        // Memory
        set('resRam', logic.bytes(ram.bytes));
        set('resRamNote', total ? `${logic.share(ram.bytes / total)} of this computer's ${logic.bytes(total)}` : '');
        if (h) spark('resRamSpark', h.t, h.ram, Math.max(...h.ram.filter(finite), 1) * 1.25);

        // Graphics card
        row('resRowGpu', gpu.available);
        if (gpu.available) {
            set('resGpu', `${Math.round(gpu.percent || 0)}%`);
            const doing = logic.engineWords(gpu.engine);
            set('resGpuNote', !gpu.in_use ? 'The 3D view is not drawing on the graphics card right now.'
                : [gpu.adapter, doing].filter(Boolean).join(', ') || '');
        } else {
            set('resGpu', 'Not available');
            set('resGpuNote', gpu.reason || '');
        }
        if (h) spark('resGpuSpark', h.t, h.gpu, 100);

        // Graphics memory
        row('resRowVram', vram.available);
        if (vram.available) {
            set('resVram', logic.bytes(vram.bytes));
            set('resVramNote', vram.shared_memory_card
                ? 'This graphics chip uses the computer\'s own memory, so watch Memory (RAM) instead.'
                : finite(vram.total) ? `${logic.share(vram.share || 0)} of the card's ${logic.bytes(vram.total)}`
                    : 'The card\'s total memory is not known.');
        } else {
            set('resVram', 'Not available');
            set('resVramNote', vram.reason || '');
        }
        if (h) spark('resVramSpark', h.t, h.vram, finite(vram.total) && vram.total > 0
            ? vram.total : Math.max(...h.vram.filter(finite), 1) * 1.25);

        // The whole computer, for comparison
        set('resSysCpu', finite(cpu.system_percent) ? `${Math.round(cpu.system_percent)}%` : '–');
        set('resSysRam', total ? `${logic.bytes(ram.system_used)} of ${logic.bytes(total)}` : '–');
        set('resSysVram', !vram.available ? 'Not available'
            : finite(vram.system_bytes) ? `${logic.bytes(vram.system_bytes)}${finite(vram.total) ? ` of ${logic.bytes(vram.total)}` : ''}`
                : '–');

        // The open model
        const m = reading.model;
        $('resModel').classList.toggle('hidden', !m);
        if (m) {
            set('resModelFaces', Number(m.faces).toLocaleString());
            set('resModelVerts', Number(m.vertices).toLocaleString());
            set('resModelMem', m.bytes < 1048576 ? 'under 1 MB' : `about ${logic.bytes(m.bytes)}`);
            set('resModelVersions', m.versions > 1 ? `including ${m.versions - 1} undo ${m.versions === 2 ? 'step' : 'steps'}` : 'no undo steps yet');
        }

        // Every open model, when there are several
        const all = logic.allModels(workspace);
        const box = $('resTabs');
        if (box) {
            box.classList.toggle('hidden', !all);
            if (all) {
                set('resTabsCount', all.count);
                set('resTabsMem', all.memory);
                set('resTabsNote', all.note);
            }
        }

        // What watching costs
        const c = reading.cost || {};
        set('resCost', finite(c.ms)
            ? `Measuring takes about ${c.ms.toFixed(1)} ms per reading, `
              + `${c.cpu_percent < 0.1 ? 'under 0.1' : c.cpu_percent.toFixed(1)}% of one processor core.`
            : '');
    }

    /* ---------- start ---------- */
    function start() {
        const tab = $('resTab');
        if (!tab) return;
        tab.addEventListener('click', () => setOpen(!isOpen));
        const hide = $('resClose');
        if (hide) hide.addEventListener('click', () => { setOpen(false); tab.focus(); });
        $('resPanel').addEventListener('keydown', e => {
            if (e.key === 'Escape') { e.stopPropagation(); setOpen(false); tab.focus(); }
        });
        // Minimised: schedule() stops asking, and the engine's thread stops itself soon after.
        document.addEventListener('visibilitychange', () => schedule(0));
        let saved = null;
        try { saved = localStorage.getItem(REMEMBER); } catch { /* no memory, no matter */ }
        // No transition for the state the window opens in: it should simply be there.
        const box = $('resMonitor');
        box.classList.add('resmon-still');
        setOpen(saved === '1', false);
        requestAnimationFrame(() => requestAnimationFrame(() => box.classList.remove('resmon-still')));
    }

    if (typeof document !== 'undefined' && document.readyState !== undefined && document.readyState !== 'loading') start();
    else if (typeof document !== 'undefined') document.addEventListener('DOMContentLoaded', start);

    window.meshwrightResources = { logic, open: () => setOpen(true), close: () => setOpen(false), refresh: () => schedule(0) };
})();

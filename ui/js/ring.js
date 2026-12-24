/*
 * The jewellery panel: measuring a ring, and putting it right.
 *
 * Shut by default. Almost nobody printing miniatures wants ring sizes in their way,
 * and the few who do want them every time — so the card remembers being opened and
 * stays that way.
 *
 * The work is split across two programs and the panel says so plainly, because when
 * Blender is missing the person needs to know that is what is wrong. Meshwright
 * measures; Blender cuts the bore and takes the edges off. Nothing is claimed that
 * was not measured afterwards: the size reported is read back off the corrected
 * ring, not the size that was asked for.
 */
(function () {
    'use strict';

    const $ = id => document.getElementById(id);
    const api = () => (window.pywebview && window.pywebview.api) || null;
    const app = () => window.meshwright || {};
    const REMEMBER = 'meshwright.ring.open';

    let blenderReady = false;

    const text = s => String(s == null ? '' : s).replace(/[&<>"']/g,
        c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
    const mm = v => (v == null ? '–' : window.meshwrightI18n.mm(Number(v), 2));
    /* A number as it comes, with the language's own decimal mark: "54,4" in Russian. */
    const local = v => String(v).replace('.', window.meshwrightI18n.number(1.5, 1).charAt(1));

    /* ---------- Blender ---------- */
    async function refreshBlender() {
        if (!api()) return;
        let state;
        try {
            state = await api().blender_status();
        } catch (e) {
            return;
        }
        const label = $('ringBlenderState');
        blenderReady = !!(state && state.found);
        if (blenderReady) {
            label.textContent = window.t('ring.blender_found', { name: state.path.split(/[\\/]/).pop() });
            label.title = state.path;
            label.className = 'ring-blender-state ok';
        } else {
            label.textContent = window.t('ring.blender_missing');
            label.title = (state && state.reason) || '';
            label.className = 'ring-blender-state missing';
        }
        updateButtons();
    }

    function updateButtons() {
        const has = !!app().hasModel;
        $('btnRingMeasure').disabled = !has;
        $('btnRingFix').disabled = !has || !blenderReady;
        $('btnRingFix').title = blenderReady ? '' : window.t('ring.needs_blender');
    }

    /* ---------- showing what was measured ---------- */
    function showMeasurement(ring, into, scalePercent) {
        // When the model has been scaled for shrinkage, what is on screen is the wax,
        // not the ring. Reporting the wax's size as the finger size is how somebody
        // ends up with a ring half a size too big and no idea why.
        const scale = Number(scalePercent || 100);
        const cast = Math.abs(scale - 100) > 0.001
            ? { iso: +(ring.circumference_mm / (scale / 100)).toFixed(1),
                us: +(7 + (ring.circumference_mm / (scale / 100) - 54.4) / 2.55).toFixed(2) }
            : null;
        const rows = [
            [window.t('ring.bore'), `${mm(ring.bore_min_mm)} – ${mm(ring.bore_max_mm)}`],
            [cast ? window.t('ring.size_printed') : window.t('ring.size'), `ISO ${local(ring.iso_size)} · US ${local(ring.us_size)}`],
            [window.t('ring.band_width'), mm(ring.band_width_mm)],
            [window.t('ring.outer'), mm(ring.outer_diameter_mm)],
            [window.t('ring.thinnest_wall'), ring.thinnest_wall_mm == null
                ? window.t('ring.wall_unmeasurable') : mm(ring.thinnest_wall_mm)],
        ];
        if (cast) rows.splice(2, 0, [window.t('ring.size_cast'), `ISO ${local(cast.iso)} · US ${local(cast.us)}`]);
        const trouble = [];
        if (ring.out_of_round) {
            trouble.push(window.t('ring.out_of_round', { mm: mm(ring.ovality_mm) }));
        }
        if (ring.too_thin) {
            trouble.push(window.t('ring.too_thin', { mm: mm(ring.thinnest_wall_mm),
                min: mm(ring.rules && ring.rules.band_min_mm || 1.0) }));
        }
        if (ring.thinnest_wall_mm == null) {
            trouble.push(window.t('ring.wall_not_measured'));
        }

        into.innerHTML =
            `<div class="ring-verdict ${trouble.length ? 'warn' : 'good'}">`
            + (trouble.length ? window.t('ring.not_ready') : window.t('ring.wearable')) + '</div>'
            + `<table class="ring-facts">${rows.map(([k, v]) =>
                `<tr><td>${k}</td><td>${v}</td></tr>`).join('')}</table>`
            + trouble.map(t => `<div class="ring-note">${t}</div>`).join('');
    }

    async function measure() {
        const button = $('btnRingMeasure');
        button.disabled = true;
        const was = button.textContent;
        button.textContent = window.t('ring.measuring');
        try {
            const res = await api().measure_ring();
            if (res && res.stale) return;          // finished after its tab was left: tabs.js keeps it there
            if (!res || !res.success) {
                $('ringReport').innerHTML = `<div class="ring-note">${text((res && res.error)
                    || window.t('ring.measure_failed'))}</div>`;
                return;
            }
            showMeasurement(res.ring, $('ringReport'), 100);
            // Offer back the size it already is, so "just make it round" is one click.
            if ($('ringSizeSystem').value === 'us') $('ringSize').value = res.ring.us_size;
            else $('ringSize').value = res.ring.iso_size;
        } catch (e) {
            $('ringReport').innerHTML = `<div class="ring-note">${text(e.message)}</div>`;
        } finally {
            button.textContent = was;
            updateButtons();
        }
    }

    async function fix() {
        const button = $('btnRingFix');
        button.disabled = true;
        const was = button.textContent;
        button.textContent = window.t('ring.fixing');
        const system = $('ringSizeSystem').value;
        const size = parseFloat($('ringSize').value) || 0;
        try {
            const res = await api().fix_ring(
                system === 'iso' ? size : 0,
                system === 'us' ? size : 0,
                $('ringComfort').checked,
                parseFloat($('ringBevel').value) || 0,
                parseFloat($('ringMinWall').value) || 0,
                parseFloat($('ringScale').value) || 100,
                $('ringRepairFirst').checked);
            if (res && res.stale) return;          // finished after its tab was left: tabs.js keeps it there
            if (!res || !res.success) {
                $('ringResult').innerHTML = `<div class="ring-note">${text((res && res.error)
                    || window.t('ring.fix_failed'))}</div>`;
                return;
            }
            if (app().showModel) app().showModel(res);
            showMeasurement(res.ring, $('ringResult'), parseFloat($('ringScale').value) || 100);

            const asked = system === 'iso' ? size : null;
            const got = res.ring;
            const extra = [];
            if (got.out_of_round) {
                extra.push(window.t('ring.still_oval', { mm: mm(got.ovality_mm),
                    iso: local(got.round_from_iso), us: local(got.round_from_us) }));
            }
            const scale = parseFloat($('ringScale').value) || 100;
            if (Math.abs(scale - 100) > 0.001) {
                const finished = (got.circumference_mm / (scale / 100)).toFixed(1);
                extra.push(window.t('ring.wax_note', { scale: local(scale), iso: local(got.iso_size), finished: local(finished) }));
            }
            if (extra.length) {
                $('ringResult').innerHTML += extra.map(t =>
                    `<div class="ring-note">${t}</div>`).join('');
            }
            if (app().setStatus) app().setStatus(window.t('ring.corrected', { iso: local(got.iso_size) }), 'ok', 4000);
        } catch (e) {
            $('ringResult').innerHTML = `<div class="ring-note">${text(e.message)}</div>`;
        } finally {
            button.textContent = was;
            updateButtons();
        }
    }

    /* ---------- wiring ---------- */
    document.addEventListener('DOMContentLoaded', () => {
        const fold = $('ringFold');
        try {
            if (localStorage.getItem(REMEMBER) === '1') fold.open = true;
        } catch (e) { /* no memory, no matter */ }
        fold.addEventListener('toggle', () => {
            try { localStorage.setItem(REMEMBER, fold.open ? '1' : '0'); } catch (e) { /* fine */ }
            if (fold.open) refreshBlender();
        });

        const sizeLabel = () => {
            $('ringSizeLabel').textContent = $('ringSizeSystem').value === 'iso'
                ? window.t('ring.inner_circumference') : window.t('ring.us_size');
        };
        sizeLabel();             // the page writes it in English
        $('ringSizeSystem').addEventListener('change', () => {
            const iso = $('ringSizeSystem').value === 'iso';
            sizeLabel();
            const box = $('ringSize');
            box.step = iso ? 0.5 : 0.25;
            box.min = iso ? 35 : 1;
            box.max = iso ? 90 : 20;
            box.value = iso ? 54 : 7;
        });

        $('btnFindBlender').addEventListener('click', async () => {
            if (!api()) return;
            const path = await api().pick_blender_dialog();
            if (!path) return;
            const res = await api().set_blender_path(path);
            if (res && res.success === false) {
                $('ringBlenderState').textContent = res.error;
                $('ringBlenderState').className = 'ring-blender-state missing';
                return;
            }
            refreshBlender();
        });

        $('btnRingMeasure').addEventListener('click', measure);
        $('btnRingFix').addEventListener('click', fix);

        const ready = setInterval(() => {
            if (!api() || typeof api().blender_status !== 'function') return;
            clearInterval(ready);
            refreshBlender();
        }, 300);
    });

    window.meshwrightRing = {
        refresh: updateButtons,
        clear: () => { $('ringReport').innerHTML = ''; $('ringResult').innerHTML = ''; },
        // Each model tab keeps its own measurement and fix (tabs.js). Plain text and
        // tables, nothing clickable, so the cards' contents are what is kept.
        snapshot: () => ({ report: $('ringReport').innerHTML, result: $('ringResult').innerHTML }),
        restore: saved => {
            if (saved && saved.report && typeof saved.report === 'object') {
                showMeasurement(saved.report, $('ringReport'), 100);       // a measurement kept as data
                return;
            }
            $('ringReport').innerHTML = (saved && typeof saved.report === 'string') ? saved.report : '';
            $('ringResult').innerHTML = (saved && typeof saved.result === 'string') ? saved.result : '';
        },
    };
})();

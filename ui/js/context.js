/*
 * Right-click on the model.
 *
 * A model made of separate pieces usually needs different things done to different
 * parts of it — the figure kept and the base thinned, two halves fused, an arm moved
 * clear before printing — and until now every one of those went through the panel on
 * the right, which meant finding the piece in a list rather than pointing at it.
 *
 * So the menu is built around what is under the cursor. Right-clicking a piece that
 * is not selected selects it first, because acting on something other than the thing
 * you just pointed at is the one behaviour nobody expects. Shift-right-click adds to
 * the selection instead, matching what shift-click already does.
 *
 * Every entry does something to the pieces named at the top of the menu, and the
 * menu says how many that is, so there is no doubt about the scope of what follows.
 */
/* global t */   // i18n.js: the window's words in the language in use
(function () {
    'use strict';

    const $ = id => document.getElementById(id);
    const api = () => (window.pywebview && window.pywebview.api) || null;
    const app = () => window.meshwright || {};
    const pieces = () => (app().pieces) || null;

    let menu = null;
    let moving = false;

    const text = s => String(s == null ? '' : s).replace(/[&<>"']/g,
        c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
    const count = n => (window.meshwrightI18n ? window.meshwrightI18n.number(Number(n || 0)) : Number(n || 0).toLocaleString());

    function close() {
        if (menu) menu.remove();
        menu = null;
    }

    /* ---------- the actions ---------- */
    async function run(label, work, done) {
        close();
        const status = app().setStatus || (() => {});
        status(t('context.busy', { label }));
        try {
            const res = await work();
            if (res && res.stale) { status('', 'ok'); return; }   // finished after its tab was left: tabs.js keeps it there
            if (!res || !res.success) {
                status((res && res.error) || t('context.failed', { label }), 'error', 7000);
                return;
            }
            if (res.unchanged) { status(t('context.unchanged'), 'ok', 2500); return; }
            if (app().showModel) app().showModel(res);
            status(done || t('context.done', { label }), 'ok', 3000);
        } catch (e) {
            status(t('context.failed_because', { label, error: e.message }), 'error', 7000);
        }
    }

    function startMove(selected) {
        close();
        if (!window.viewer) return;
        const status = app().setStatus || (() => {});
        moving = true;
        const ok = window.viewer.beginMove(selected, async offset => {
            window.viewer.endMove();
            moving = false;
            if (!offset || offset.every(v => Math.abs(v) < 1e-6)) return;
            await run(t('context.moving'), () => api().move_pieces([...selected], offset),
                      t('context.moved', { count: selected.size }));
        });
        if (!ok) { moving = false; return; }
        status(t('context.move_hint'), 'busy');
    }

    function cancelMove() {
        // The viewer's own state decides, not the flag here. A handle can be put on
        // the model by anything, and an Escape that tidies up only what this file
        // started would leave the other cases stuck with a handle and no way out.
        const attached = !!(window.viewer && window.viewer.moveHandle);
        if (!moving && !attached) return;
        moving = false;
        window.viewer.endMove();
        // The viewport was nudged about while dragging; rebuilding it from the
        // engine is the only honest way back to what the model actually is.
        if (app().refreshViewport) app().refreshViewport();
        (app().setStatus || (() => {}))(t('context.move_cancelled'), 'ok', 2500);
    }

    /* ---------- building the menu ---------- */
    function entries(selected, piece) {
        const n = selected.size;
        const many = n > 1;
        const total = pieces() ? pieces().all().length : 0;
        const list = [...selected];
        const rows = [];

        if (n) {
            rows.push({ label: t('context.move'), hint: t('context.move_how'), act: () => startMove(selected) });
            rows.push({
                label: t('context.simplify'), submenu: [0.5, 0.25, 0.1].map(keep => ({
                    label: t('context.keep_percent', { percent: Math.round(keep * 100) }),
                    act: () => run(t('context.simplifying', { count: n }),
                                   () => api().optimize_pieces(list, keep),
                                   t('context.simplified')),
                })),
            });
            if (many) {
                rows.push({ label: t('context.merge'), hint: t('context.pieces', { count: n }),
                            act: () => run(t('context.merging', { count: n }), () => api().merge_pieces(list)) });
                // The same panel as Weld selected in Separate pieces, for the pieces named above.
                if (window.meshwrightWeld) {
                    rows.push({ label: t('context.weld'), hint: t('context.weld_how'),
                                act: () => { close(); window.meshwrightWeld.open(); } });
                }
            }
            rows.push({ separator: true });
            if (total > n) {
                rows.push({ label: t('context.keep_only'), hint: t('context.drops', { count: total - n, n: count(total - n) }),
                            act: () => run(t('context.isolating'), () => api().isolate_pieces(list)) });
                rows.push({ label: t('context.remove'), danger: true, hint: n === 1 ? '' : t('context.pieces', { count: n }),
                            act: () => run(t('context.removing', { count: n }),
                                           () => api().remove_shells(list)) });
            }
            rows.push({ separator: true });
        }

        if (total > 1) {
            rows.push({ label: t('context.select_all'), hint: count(total),
                        act: () => { close(); pieces().choose(pieces().all()); } });
        }
        if (n) rows.push({ label: t('context.clear'), act: () => { close(); pieces().choose([]); } });
        rows.push({ label: t('context.fit'), hint: 'F', act: () => { close(); window.viewer.fit(); } });
        return rows;
    }

    function build(rows, x, y) {
        close();
        menu = document.createElement('div');
        menu.className = 'ctx-menu';
        for (const row of rows) {
            if (row.separator) {
                menu.appendChild(Object.assign(document.createElement('div'), { className: 'ctx-sep' }));
                continue;
            }
            const item = document.createElement('button');
            item.className = 'ctx-item' + (row.danger ? ' danger' : '') + (row.submenu ? ' has-sub' : '');
            item.innerHTML = `<span>${text(row.label)}</span>`
                + (row.hint ? `<span class="ctx-hint">${text(row.hint)}</span>` : '')
                + (row.submenu ? '<span class="ctx-arrow">&rsaquo;</span>' : '');
            if (row.submenu) {
                const sub = document.createElement('div');
                sub.className = 'ctx-sub';
                for (const child of row.submenu) {
                    const button = document.createElement('button');
                    button.className = 'ctx-item';
                    button.innerHTML = `<span>${text(child.label)}</span>`;
                    button.addEventListener('click', child.act);
                    sub.appendChild(button);
                }
                item.appendChild(sub);
            } else if (row.act) {
                item.addEventListener('click', row.act);
            }
            menu.appendChild(item);
        }
        document.body.appendChild(menu);

        // Keep it on screen: a menu opened near the right or bottom edge flips back
        // over the cursor rather than running off where it cannot be read.
        const box = menu.getBoundingClientRect();
        const left = x + box.width > window.innerWidth - 8 ? Math.max(8, x - box.width) : x;
        const top = y + box.height > window.innerHeight - 8 ? Math.max(8, y - box.height) : y;
        menu.style.left = `${left}px`;
        menu.style.top = `${top}px`;
    }

    function header(selected, piece) {
        if (!selected.size) return null;
        if (selected.size === 1) {
            const info = pieces() && pieces().info([...selected][0]);
            return info
                ? t('context.header_piece', { index: info.index + 1, count: info.faces, triangles: count(info.faces) })
                : t('context.header_one');
        }
        return t('context.header_many', { count: selected.size, n: count(selected.size) });
    }

    /* ---------- wiring ---------- */
    document.addEventListener('DOMContentLoaded', () => {
        const zone = $('dropZone');
        if (!zone) return;

        zone.addEventListener('contextmenu', event => {
            if (!window.viewer || !window.viewer.mesh || !pieces()) return;
            event.preventDefault();
            if (moving) { cancelMove(); return; }

            const piece = window.viewer.pieceAt(event.clientX, event.clientY);
            let selected = pieces().selected();
            if (piece !== null && !selected.has(piece)) {
                // Point at something, get something: acting on a different piece
                // than the one under the cursor is what nobody expects.
                selected = window.viewer.constructor.pickSelection(selected, piece, event.shiftKey);
                pieces().choose([...selected]);
            }
            const rows = entries(selected, piece);
            build(rows, event.clientX, event.clientY);
            const caption = header(selected, piece);
            if (caption && menu) {
                const title = document.createElement('div');
                title.className = 'ctx-title';
                title.textContent = caption;
                menu.insertBefore(title, menu.firstChild);
            }
        });

        window.addEventListener('pointerdown', e => {
            if (menu && !menu.contains(e.target)) close();
        }, true);
        window.addEventListener('blur', close);
        window.addEventListener('resize', close);
        document.addEventListener('keydown', e => {
            if (e.key !== 'Escape') return;
            if (menu) { e.stopPropagation(); close(); return; }
            // cancelMove guards itself on the viewer's state, so no second opinion here.
            if (moving || (window.viewer && window.viewer.moveHandle)) {
                e.stopPropagation();
                cancelMove();
            }
        }, true);
    });

    window.meshwrightContext = { close, cancelMove };
})();

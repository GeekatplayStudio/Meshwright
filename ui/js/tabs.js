/* Meshwright — model tabs (docs/design/MODEL_TABS.md §4.5, §7)

   Several models open at once, one tab each, in a strip along the top of the 3D view.
   Only the model on screen is drawn: switching asks the engine for the other model and
   draws it afresh, then puts back how that model was being looked at (camera, shading,
   chosen pieces, the panels' results). GPU copies that make switching instant are P4.

   The one rule that keeps several models safe in one window: nothing about model A is
   ever drawn while model B is on screen. Every call from the page that is about a model
   is wrapped here (guardApi). The call remembers which tab was on screen when it was
   made; when its answer comes back for a tab that is no longer on screen (a Repair that
   finished after the person moved on), the answer is kept with that tab, the tab is
   marked "updated", a toast says so, and the caller gets a quiet "stale" answer
   ({success:false, stale:true, canceled:true, error:''}) that every panel already
   treats as "nothing to show". app.js's showModel checks `tab_id` too, as a second line.

   window.meshwrightTabs.logic is the part without a page (tests/test_tabs_logic.cjs). */
/* global t */   // i18n.js: the window's words in the language in use
(() => {
    const $ = (id) => document.getElementById(id);
    const bridge = () => (window.pywebview && window.pywebview.api) || null;
    const app = () => window.meshwright || {};
    const viewer = () => window.viewer || null;

    /* ---------------------------------------------------------------- the logic */

    // Calls that are not about the model on screen: dialogs, settings, the browser,
    // the batch, updates, the tabs themselves, and the opening/closing flows, which
    // place their result themselves. They are passed through untouched.
    const GLOBAL_PREFIXES = ['browse_', 'batch_', 'update_', 'mcp_', 'tab_', 'tabs_', 'select_', 'preview_'];
    const GLOBAL = new Set([
        'about_info', 'open_url', 'detect_comfyui', 'install_comfyui_nodes', 'pick_blender_dialog',
        'set_blender_path', 'blender_status', 'list_printers', 'list_slicers', 'resource_usage', 'workspace_memory',
        // My printers: kept in settings for every model, never one model's.
        'list_my_printers', 'save_my_printer', 'remove_my_printer',
        'recoverable_sessions', 'recover_session', 'discard_session', 'open_folder', 'inspect_model_parts',
        'load_model_file', 'load_demo_model', 'close_model', 'pack_choose_folder',
        // Taking the models out of a ZIP, and downloading a link: they come before any
        // model is opened, and a download can outlast several switches of tab.
        'unpack_zip', 'fetch_link', 'fetch_cancel',
        // A watched folder and Send to Meshwright: about the window, not any one model.
        'watch_status', 'watch_start', 'watch_stop', 'receive_set',
        // Forgets what a slicer said for a printer: about the printer, not any model.
        'reset_cost_calibration',
        // Stops Make printable on whichever model it is running, on screen or not.
        'cancel_make_printable',
        // The model pack's background picture and logo: kept for every pack, not one model's.
        'pack_brand', 'set_pack_background', 'set_pack_logo', 'clear_pack_brand',
        // What each tool of a printer holds for Full colour: about the printer, kept for every model.
        'cmyk_tools', 'set_cmyk_tools',
        // A card of test tiles for those tools: made from no model, so it belongs to none.
        'mixing_card',
        // Calibrating to that card: about the printer and its filaments, never one model.
        'read_mixing_card', 'fit_mixing_calibration', 'mixing_calibration', 'forget_mixing_calibration',
        // A fit test strip is made from no model, and its answer is about the printer.
        'fit_strip', 'fit_strip_current', 'fit_strip_answer',
        // What this engine can do with a curved cut: the same for every model.
        'loop_features',
        // The window's language: about the window, never one model.
        'i18n', 'set_language',
    ]);

    // Quick looks that change nothing, which the card asks for again whenever its tab is
    // shown (Cost and time, the Full colour preview in Colour printing, the cut sheet and
    // Fit your printer in Cut, the overhangs and the ways up in Stand for printing; the saving
    // worked out in Hollow, the parts shown in Skins and inside and the printers in Compare printers are simply asked for again,
    // or shown from what that card keeps for the tab; the places Split a figure finds are
    // dropped with their tab, so there is nothing to go back to; the cuts drawn in Draw cuts
    // are kept with it, and looked at again when it is shown). An answer that
    // comes back after its tab was left is dropped without a word: no toast, and the
    // tab is not marked as changed.
    const QUIET = new Set(['estimate_cost', 'mix_preview', 'cut_preview', 'fit_plan', 'overhang_map', 'orient_options',
        'hollow_preview', 'material_preview', 'fur_preview', 'compare_printers', 'parts_overview', 'figure_cuts',
        'cut_from_line', 'cut_from_loop', 'suggest_cuts', 'open_cuts', 'preview_cuts', 'cuts_savings', 'check_motion']);

    // What a finished call was, in words, for the "finished in another tab" toast.
    // Calls not listed here finish silently unless they changed the model.
    const DOING = {
        auto_fix_mesh: 'Repair', fix_sliver_faces: 'Fixing slivers', smooth_surface: 'Smoothing', retopologize: 'Simplify',
        reduce_mesh_quality: 'Simplify', remove_shells: 'Removing pieces', merge_pieces: 'Merging pieces',
        optimize_pieces: 'Simplifying pieces', isolate_pieces: 'Keeping the chosen pieces',
        weld_pieces: 'Welding pieces', cut_plane: 'Cutting', cut_flat_bottom: 'Cutting a flat bottom',
        cut_to_fit: 'Cutting to fit the printer', lay_out: 'Laying out the parts',
        figure_cuts: 'Finding the head, arms and legs', split_figure: 'Splitting the figure',
        suggest_cuts: 'Suggesting cuts', make_cuts: 'Making the cuts', save_cuts: 'Saving the cuts',
        move_pieces: 'Moving pieces', unwrap_model_uvs: 'UV unwrap', generate_pbr_maps: 'Making texture maps',
        reload_texture_folder: 'Reloading the textures', export_model_file: 'Export',
        export_stl_file: 'Export', export_baked_glb: 'Saving the textured GLB',
        export_texture_folder: 'Saving the textures', export_report: 'Saving the report',
        export_full_colour: 'Saving the full-colour 3MF',
        export_by_printer: 'Saving one file per printer',
        apply_fur: 'Applying fur areas',
        export_fur: 'Saving fur and hair',
        export_materials: 'Saving the skins and the inside',
        full_colour: 'Full colour',
        open_in_slicer: 'Opening in the slicer', calibrate_cost: 'Matching your slicer',
        reduce_colours: 'Colour reduction', colours_from_picture: 'Colours from a picture',
        thicken_walls: 'Thickening the walls', wall_check: 'Wall check',
        check_printability: 'Printer check', measure_ring: 'Ring measurement', fix_ring: 'Ring fix',
        fix_scale: 'Size fix', set_size: 'Resize', revert_to_original: 'Revert', undo: 'Undo', redo: 'Redo',
        make_printable: 'Make printable',
        overhang_map: 'Finding overhangs', orient_options: 'Trying ways to stand it',
        orient_for_print: 'Standing it for printing',
        add_plinth: 'Adding the plinth',
        hollow_model: 'Hollowing the model',
        add_drain_hole: 'Drilling the drain hole',
    };

    /* DOING's words in the language in use (DOING itself is the English, and the list of
       what is announced at all). */
    const doingWords = name => {
        const I = (typeof window !== 'undefined' && window.meshwrightI18n) || null;
        const key = `tabs.doing.${name}`;
        return I && I.language() !== 'en' && I.has(key) ? t(key) : DOING[name];
    };
    // English writes its numbers as it always has; another language through i18n.js.
    const words = () => (typeof window !== 'undefined' && window.meshwrightI18n) || null;
    const english = () => !words() || words().language() === 'en';
    const whole = n => (english() ? Number(n).toLocaleString() : words().number(n));

    const UNITS = ['mm', 'cm', 'in'];
    const REMEMBER_UNITS = 'meshwright.tab-units';
    const UNITS_MAX = 60;        // tabs whose unit is remembered: the latest ones

    const logic = {
        GLOBAL, DOING, QUIET,

        /* What one unit of a tab's model is: its own choice in Export's "Model made in", or,
           while it has none, what the box says (a model just opened starts with that). */
        unitOf(own, box) {
            return UNITS.includes(own) ? own : UNITS.includes(box) ? box : 'mm';
        },

        /* The units kept for next time, as [{id, file, unit}]; whatever is not one is left out. */
        readUnits(text) {
            let raw = null;
            try { raw = JSON.parse(text || 'null'); } catch { /* not ours: start afresh */ }
            return (Array.isArray(raw) ? raw : []).filter(e => e && UNITS.includes(e.unit) && typeof e.file === 'string')
                .map(e => ({ id: String(e.id), file: e.file, unit: e.unit }));
        },

        fileOf(info) { return String((info && (info.file_path || info.name)) || ''); },

        /* The kept list with these open tabs ([{id, file, unit}]) first. */
        keepUnits(kept, open) {
            const mine = new Set(open.map(e => JSON.stringify([e.id, e.file])));
            return [...open, ...kept.filter(e => !mine.has(JSON.stringify([e.id, e.file])))].slice(0, UNITS_MAX);
        },

        /* The unit a tab had before the page was loaded again, or before Meshwright was closed,
           when the tabs come back numbered afresh: its own entry, else the latest for its file. */
        recallUnit(kept, info) {
            const file = logic.fileOf(info);
            const of = kept.filter(e => file && e.file === file);
            const found = of.find(e => e.id === String(info.id)) || of[0];
            return found ? found.unit : '';
        },

        /* What closing a tab would lose, in words; '' when nothing. `cuts`: drawn in Draw cuts
           and not made. */
        closeLoses(info, cuts = 0) {
            const out = [];
            if (logic.needsConfirm(info)) {
                out.push(info.undone ? t('tabs.loses.redo') : t('tabs.loses.changes'));
            }
            if (cuts > 0) {
                out.push(cuts === 1 ? t('tabs.loses.cut') : t('tabs.loses.cuts', { count: cuts }));
            }
            return out;
        },

        isGlobal(name) {
            return GLOBAL.has(name) || GLOBAL_PREFIXES.some(p => String(name).startsWith(p));
        },

        /* Where an answer belongs. `resultTab`: the tab the engine stamped on it (only
           answers that carry a state have one); `startTab`: the tab on screen when the
           call was made; `activeTab`: the one on screen now; `waitingTab`: a tab on
           screen whose model is still busy (its own answers are kept, and the tab is
           fetched whole once it is free). 'pass' lets the caller draw it; 'stale' keeps
           it out of the view. */
        route({ resultTab = null, startTab = null, activeTab = null, waitingTab = null } = {}) {
            const tab = resultTab || startTab;
            if (!tab) return 'pass';              // nothing was open when it was asked
            if (tab !== activeTab) return 'stale';
            if (waitingTab && tab === waitingTab) return 'stale';
            return 'pass';
        },

        /* The order after moving `id` to position `to` (counted without it). */
        reorder(order, id, to) {
            const rest = order.filter(x => x !== id);
            if (rest.length === order.length) return order.slice();
            const at = Math.max(0, Math.min(rest.length, Math.round(Number(to) || 0)));
            rest.splice(at, 0, id);
            return rest;
        },

        /* Where a dragged tab lands: how many of the other tabs' centres lie left of
           the pointer. `centres` are the other tabs' centres, left to right. */
        dropIndex(centres, x) {
            let n = 0;
            for (const c of centres) if (x > c) n++;
            return n;
        },

        /* A tab dragged this far above or below the strip (or out of the window) is torn
           off into a window of its own when it is let go. `box`: the strip's rectangle;
           `view`: the page's width and height. */
        tornOff(box, x, y, view) {
            if (!box) return false;
            const out = x < 0 || y < 0 || (view && (x >= view.w || y >= view.h));
            return out || y < box.top - 40 || y > box.bottom + 70;
        },

        /* Which tab is on screen after `closing` closes; the engine's rule
           (Workspace.close_tab): the one to its right, else the one to its left. */
        nextActive(order, closing, active) {
            const at = order.indexOf(closing);
            if (at < 0) return active;
            const rest = order.filter(x => x !== closing);
            if (!rest.length) return null;
            if (closing !== active) return active;
            return rest[Math.min(at, rest.length - 1)];
        },

        /* Ctrl+Tab / Ctrl+Shift+Tab: the next or previous tab, round the end. */
        neighbour(order, active, step) {
            if (!order.length) return null;
            const at = order.indexOf(active);
            if (at < 0) return order[0];
            return order[(at + step + order.length) % order.length];
        },

        /* Ctrl+1…8 the nth tab, Ctrl+9 the last (as browsers do); null if there is none. */
        byNumber(order, n) {
            if (!order.length || !(n >= 1 && n <= 9)) return null;
            if (n === 9) return order[order.length - 1];
            return order[n - 1] || null;
        },

        /* The tab shortcuts, from a keydown: {action, n?} or null. */
        shortcut(e) {
            if (!e) return null;
            const ctrl = !!(e.ctrlKey || e.metaKey);
            if (!ctrl || e.altKey) return null;
            const key = String(e.key || '');
            const k = key.toLowerCase();
            if (key === 'Tab') return { action: e.shiftKey ? 'prev' : 'next' };
            if (e.key === 'PageDown' && !e.shiftKey) return { action: 'next' };
            if (e.key === 'PageUp' && !e.shiftKey) return { action: 'prev' };
            if (e.shiftKey) return null;
            if (k === 'w') return { action: 'close' };
            if (k === 'n') return { action: 'new' };
            if (k === 't') return { action: 'new' };
            // The digit row, read from the key's position so a keyboard layout that
            // puts something else on it (AZERTY) still works.
            const code = String(e.code || '');
            const digit = /^Digit([1-9])$/.exec(code) || /^Numpad([1-9])$/.exec(code) || /^([1-9])$/.exec(key);
            if (digit) return { action: 'nth', n: Number(digit[1]) };
            return null;
        },

        /* Whether closing asks first (and the tab shows its dot): anything done to the
           model since it was opened, as the engine reads it from the history. Never the
           state number: a file opened in place of an untouched tab starts at state #2. */
        needsConfirm(info) {
            return !!(info && info.modified);
        },

        /* The strip's scroll arrows: which ones have somewhere to go. */
        overflow(scrollLeft, scrollWidth, clientWidth) {
            const room = Math.max(0, (Number(scrollWidth) || 0) - (Number(clientWidth) || 0));
            const at = Math.max(0, Number(scrollLeft) || 0);
            return { scrolls: room > 1, left: room > 1 && at > 1, right: room > 1 && at < room - 1 };
        },

        /* The scroll position that shows a tab whole (with a margin), moving as little as possible. */
        scrollFor(tabLeft, tabRight, viewLeft, viewWidth, margin = 24) {
            const left = Number(viewLeft) || 0, width = Number(viewWidth) || 0;
            if (tabLeft - margin < left) return Math.max(0, tabLeft - margin);
            if (tabRight + margin > left + width) return Math.max(0, tabRight + margin - width);
            return left;
        },

        /* How wide each tab is: shared out, between a floor and a ceiling. Below the
           floor the strip scrolls instead of squeezing names to nothing. */
        tabWidth(count, room, min = 110, max = 220) {
            if (!(count > 0)) return max;
            const share = Math.floor((Number(room) || 0) / count);
            return Math.max(min, Math.min(max, share));
        },

        /* Whether an answer that finished away from its tab is put aside for the panel
           that shows it once the tab is back: the results of the checks, and a saved
           full-colour 3MF, whose slicer steps are shown nowhere else in the window. */
        keeps(name, res) {
            if (!res || typeof res !== 'object' || !res.success) return false;
            return !!(res.report || res.ring || res.flow) || name === 'export_full_colour';
        },

        /* A result without its geometry: what a tab keeps of an answer it did not draw. */
        strip(res) {
            if (!res || typeof res !== 'object') return res;
            const out = { ...res };
            delete out.preview;
            delete out.preview_url;
            delete out.preview_layout;
            if (out.uv_layout) delete out.uv_layout;
            return out;
        },

        /* The words for a tab's tooltip card. `info` is the engine's tabs_list entry. */
        describe(info, pending) {
            if (pending) return { lines: [t('tabs.card.opening')], status: 'opening' };
            if (!info) return { lines: [], status: '' };
            const lines = [];
            if (info.faces) lines.push(t('tabs.card.triangles', { count: Number(info.faces), n: whole(info.faces) }));
            if (info.busy) lines.push(t('tabs.card.busy'));
            if (info.status === 'parked') {
                lines.push(t('tabs.card.parked'));
            } else if (info.status === 'restoring') {
                lines.push(t('tabs.card.restoring'));
            } else if (info.status === 'parking') {
                lines.push(t('tabs.card.parking'));
            } else if (Number(info.bytes) > 0) {
                const b = Number(info.bytes);
                lines.push(b < 1024 * 1024 ? t('tabs.card.memory_tiny') : t('tabs.card.memory', { amount: logic.bytes(b) }));
            }
            // Undone all the way back: as it was opened, but Redo still has the changes.
            lines.push(!logic.needsConfirm(info) ? t('tabs.card.as_opened')
                : info.undone ? t('tabs.card.as_opened_redo') : t('tabs.card.changed'));
            return { lines, status: info.status || '' };
        },

        /* A progress toast's title, naming the model when it may not be the one on
           screen: "Repairing mesh in big.stl". Left alone when it names it already. */
        jobTitle(label, name, show) {
            const text = String(label || '');
            if (!show || !name || !text || text.includes(name)) return text;
            const dots = /…$/.test(text);
            return t(dots ? 'tabs.job_in_dots' : 'tabs.job_in', { label: text.replace(/…$/, ''), name });
        },

        /* A file's name and the folder it is in, for the tab's card. */
        pathParts(path) {
            const text = String(path || '');
            const cut = Math.max(text.lastIndexOf('\\'), text.lastIndexOf('/'));
            if (cut < 0) return { name: text, folder: '' };
            return { name: text.slice(cut + 1), folder: text.slice(0, cut) || text.slice(0, cut + 1) };
        },

        bytes(n) {
            const v = Number(n) || 0;
            if (v < 1024 * 1024) return t('tabs.bytes_tiny');
            if (v < 1024 ** 3) return t('resources.mb', { value: english() ? String(Math.round(v / 1024 ** 2)) : words().number(Math.round(v / 1024 ** 2)) });
            return t('resources.gb', { value: english() ? (v / 1024 ** 3).toFixed(1) : words().number(v / 1024 ** 3, 1) });
        },

        /* A toast's key for a progress event. The same operation can run (or wait) for
           two models at once, so each model's gets its own toast; the page's own load
           events carry no tab and keep the plain key. */
        progressKey(ev) {
            const op = (ev && ev.operation) || 'job';
            return ev && ev.tab_id ? `${op}@${ev.tab_id}` : op;
        },

        /* The sessions a recovery offer brings back together: the newest run's (one per
           model it had open, in the order they were opened), and the older ones, which
           are discarded as before. Session folders are named <date>-<time>-<pid>[-<tab>]. */
        sessionGroups(sessions) {
            const list = Array.isArray(sessions) ? sessions.filter(s => s && s.session) : [];
            if (!list.length) return { now: [], older: [] };
            const parse = name => {
                const m = /^(\d{8}-\d{6})-(\d+)(?:-t(\d+))?$/.exec(String(name));
                return m ? { run: m[2], tab: m[3] ? Number(m[3]) : 0 } : { run: String(name), tab: 0 };
            };
            const first = parse(list[0].session).run;
            const now = list.filter(s => parse(s.session).run === first)
                .sort((a, b) => parse(a.session).tab - parse(b.session).tab);
            const older = list.filter(s => parse(s.session).run !== first);
            return { now, older };
        },

        /* What the window says after the tabs of last time came back at start
           (Workspace.restore_previous, docs/design/MODEL_TABS.md §5f). After a normal
           quit or an update, only the status line: the tabs are simply there, as a
           browser's are. After a crash, a toast, because the person may not expect them.
           A tab that could not come back gets an error toast naming its file each.
           Returns {status: {text, kind, ms} | null, toasts: [{key, kind, title, body, ms}]}. */
        restoreNotice(info) {
            const out = { status: null, toasts: [] };
            if (!info || typeof info !== 'object') return out;
            const n = Math.max(0, Number(info.restored) || 0);
            if (n) {
                const one = n === 1;
                if (info.reason === 'crash') {
                    out.toasts.push({
                        key: 'restored', kind: 'info', ms: 15000,
                        title: t('tabs.restore.crash_title'),
                        body: one ? t('tabs.restore.crash_body_one') : t('tabs.restore.crash_body', { count: n }),
                    });
                    out.status = { text: one ? t('tabs.restore.crash_status_one') : t('tabs.restore.crash_status', { count: n }), kind: 'ok', ms: 4000 };
                } else if (info.reason === 'update') {
                    out.status = { text: one ? t('tabs.restore.update_status_one') : t('tabs.restore.update_status', { count: n }), kind: 'ok', ms: 5000 };
                } else {
                    out.status = { text: one ? t('tabs.restore.quit_status_one') : t('tabs.restore.quit_status', { count: n }), kind: 'ok', ms: 4000 };
                }
            }
            const skipped = Array.isArray(info.skipped) ? info.skipped : [];
            skipped.forEach((s, i) => {
                const name = (s && s.name) || t('tabs.restore.a_model');
                const why = String((s && s.why) || t('tabs.restore.unreadable'));
                const reason = why.charAt(0).toUpperCase() + why.slice(1);
                out.toasts.push({
                    key: `restore-skip-${i}`, kind: 'error', ms: 30000,
                    title: t('tabs.restore.skipped_title', { name }),
                    body: s && s.kept && s.folder ? t('tabs.restore.skipped_kept', { reason, folder: s.folder }) : reason,
                });
            });
            return out;
        },
    };

    /* ---------------------------------------------------------------- the page */
    if (typeof document === 'undefined' || !document.getElementById) {
        window.meshwrightTabs = { logic };
        return;
    }

    const views = new Map();     // id -> {id, name, info, view, last, updated, inflight, thumb, pending}
    let order = [];              // tab ids, left to right, as the engine has them
    let active = null;           // the tab on screen
    let waiting = null;          // a tab on screen whose model is busy: drawn once it is free
    let waitTimer = null;
    let restoring = 0;           // switches under way (the model buttons wait)
    let queue = Promise.resolve();  // switches, opens and closes, one after another
    let pendingSeq = 0;
    let listTimer = null;
    let shownBefore = 0;         // how many tabs the strip last had (their widths follow it)
    let onScreen = null;         // the tab whose model the viewer holds now (may lag `active`)
    // Models of tabs not on screen, kept on the graphics card (slots.js, MODEL_TABS.md §4.5).
    const slots = window.meshwrightSlots
        ? new window.meshwrightSlots.SlotCache({ dispose: s => { if (window.ModelViewer) window.ModelViewer.disposeSlot(s); } })
        : null;
    let strip = null, track = null, plus = null, arrowL = null, arrowR = null, card = null;
    // In a model's own window (index.html sets it from #detached=<id>): the id of its one tab.
    const DETACHED = window.meshwrightDetached || null;
    const isDetached = id => { const v = views.get(id); return !!(v && v.info && v.info.detached); };
    // Tabs the main window can show: not opening, not in a window of their own.
    const docked = () => order.filter(x => views.has(x) && !views.get(x).pending && !isDetached(x));
    const els = new Map();       // id -> tab element, reused (a strip rebuilt on every click loses the clicks)

    const STALE = () => ({ success: false, stale: true, canceled: true, error: '' });

    function nameOf(id) {
        const v = views.get(id);
        return (v && v.name) || t('tabs.another_model');
    }

    function toast(key, opts) { if (app().toast) app().toast(key, opts); }
    function status(text, kind, ms) { if (app().setStatus) app().setStatus(text, kind, ms); }

    function serial(job) {
        const run = queue.then(job, job);
        queue = run.catch(() => {});
        return run;
    }

    /* ---------- what one unit of each model is ---------- */
    /* Export's "Model made in" is one box on the page, and every size in millimetres is
       worked out from it (the fit, the joins, the base, the cost, the saved file). It belongs
       to the model, not to the window: it is kept with the tab, and put back with it. */
    let unitMoved = false;       // the box says something else than the cards last worked with

    const unitShown = () => ($('selUnit') ? $('selUnit').value : 'mm');

    /* The tab on screen is `id` from here on: the box says its unit before anything about it
       is asked or drawn. The cards are told once its model is there (tellUnit). */
    function putUnit(id) {
        const v = views.get(id), box = $('selUnit');
        if (!v || !box) return;
        v.unit = logic.unitOf(v.unit, box.value);
        if (box.value === v.unit) return;
        box.value = v.unit;
        unitMoved = true;
    }

    /* As if it had been chosen by hand: whatever shows a size works it out again. */
    function tellUnit() {
        const box = $('selUnit');
        if (!unitMoved || !box) return;
        unitMoved = false;
        box.dispatchEvent(new Event('change', { bubbles: true }));
    }

    /* Chosen by hand: it is the tab on screen's. */
    function unitChosen() {
        const v = active && views.get(active);
        if (v) v.unit = logic.unitOf(unitShown(), v.unit);
        saveUnits();
    }

    /* Kept with the page's other small things, so the tabs have them again after the page is
       loaded again or Meshwright is started again. */
    function keptUnits() {
        try { return logic.readUnits(localStorage.getItem(REMEMBER_UNITS)); } catch { return []; }
    }

    function saveUnits() {
        const open = order.map(id => views.get(id)).filter(v => v && !v.pending && v.info && UNITS.includes(v.unit) && logic.fileOf(v.info))
            .map(v => ({ id: v.id, file: logic.fileOf(v.info), unit: v.unit }));
        if (!open.length) return;
        try { localStorage.setItem(REMEMBER_UNITS, JSON.stringify(logic.keepUnits(keptUnits(), open))); } catch { /* a convenience, not a requirement */ }
    }

    /* A file does not say what it is made in, so a new one takes what the box says. Said when
       that is not the usual millimetres: nothing else on screen would show it. */
    function sayUnit() {
        const box = $('selUnit');
        if (!box || box.value === 'mm') return;
        const label = box.options && box.options[box.selectedIndex] ? box.options[box.selectedIndex].textContent : box.value;
        toast('opened-unit', { kind: 'info', ms: 12000, title: t('tabs.unit_title', { unit: label.trim().toLowerCase() }),
            body: t('tabs.unit_body') });
    }

    /* ---------- what the strip can do right now ---------- */
    function lockReason() {
        const kind = lockKind();
        if (kind === 'pack') return t('tabs.lock.pack');
        if (kind === 'batch') return t('tabs.lock.batch');
        return '';
    }

    /* What holds the view: 'pack', 'batch', or '' (said in words by lockReason). */
    function lockKind() {
        const pack = $('btnPack');
        if (window.meshwrightPack && window.meshwrightPack.busy) return 'pack';
        if (pack && pack.dataset && pack.dataset.running) return 'pack';      // pack.js sets it while it runs
        const cover = $('batchCover');
        if (cover && !cover.classList.contains('hidden')) return 'batch';
        return '';
    }

    const dialogOpen = () => !!document.querySelector('.modal:not(.hidden)');

    function explainLock() {
        const why = lockReason();
        if (why) toast('tabs-locked', { kind: 'info', title: t('tabs.lock.title'), body: why, ms: 6000 });
        return !!why;
    }

    /* ---------- the guard on every call about a model ---------- */
    function guardApi() {
        const a = bridge();
        // Not ready until the engine's functions are there (the object comes first).
        if (!a || typeof a.tab_switch !== 'function') return false;
        // Innermost, on every function: an answer's preview is fetched over the binary
        // transport (preview_transport.js) before this guard or any caller sees it.
        const transport = window.meshwrightPreview || null;
        if (transport) transport.install(a);
        for (const name of Object.keys(a)) {
            const raw = a[name];
            if (typeof raw !== 'function' || raw.__mwTabs) continue;
            const fn = transport ? transport.wrap(raw, name) : raw;
            if (logic.isGlobal(name)) {
                fn.__mwTabs = true;
                a[name] = fn;
                continue;
            }
            const guarded = function (...args) {
                const start = active;
                begin(start);
                let promise;
                try {
                    promise = fn.apply(this, args);
                } catch (e) {
                    end(start);
                    throw e;
                }
                return Promise.resolve(promise).then(res => {
                    end(start);
                    return settle(name, start, res);
                }, err => {
                    end(start);
                    throw err;
                });
            };
            guarded.__mwTabs = true;
            a[name] = guarded;
        }
        // Every function is wrapped now: the engine may start sending preview URLs.
        if (transport) transport.hello();
        return true;
    }

    function begin(tab) {
        const v = tab && views.get(tab);
        if (!v) return;
        v.inflight = (v.inflight || 0) + 1;
        paint(tab);
    }

    function end(tab) {
        const v = tab && views.get(tab);
        if (!v) return;
        v.inflight = Math.max(0, (v.inflight || 0) - 1);
        // Listed as busy while this ran, and nothing else may ask again: a quick look leaves no word of its own.
        if (!v.inflight && v.info && v.info.busy) scheduleList(400);
        paint(tab);
    }

    function settle(name, start, res) {
        const resultTab = res && typeof res === 'object' && res.tab_id ? String(res.tab_id) : null;
        const verdict = logic.route({ resultTab, startTab: start, activeTab: active, waitingTab: waiting });
        const tab = resultTab || start;
        if (verdict === 'pass') {
            if (res && res.success && res.state_id != null && tab) noted(tab, res);
            return res;
        }
        keep(tab, name, res);
        return STALE();
    }

    /* An answer for a model that is not on screen: kept with its tab, said in a toast. */
    function keep(tab, name, res) {
        if (QUIET.has(name)) { paint(tab); return; }
        const v = views.get(tab);
        if (v && res && typeof res === 'object') {
            if (res.success && res.state_id != null) {
                v.last = logic.strip(res);
                v.updated = true;
                follow(v, res);
            }
            if (logic.keeps(name, res)) {
                v.kept = v.kept || [];
                v.kept.push({ name, res: logic.strip(res) });
                if (v.kept.length > 8) v.kept.shift();
            }
        }
        paint(tab);
        scheduleList();
        if (!res || typeof res !== 'object' || res.canceled) return;
        const what = DOING[name] ? doingWords(name) : undefined;
        const who = nameOf(tab);
        const here = tab === waiting && tab === active;
        if (res.success === false && res.error) {
            toast(`tab-done-${tab}`, {
                kind: 'error', ms: 12000,
                title: what ? t('tabs.done.failed', { what, name: who }) : t('tabs.done.failed_that', { name: who }),
                body: res.error,
            });
            return;
        }
        if (!res.success || (!what && res.state_id == null)) return;
        const file = res.result && res.result.filename ? res.result.filename
            : (name === 'export_full_colour' && res.path
                ? String(res.path).split(/[\\/]/).pop()
                // A file per printer: the first one names them, the rest are beside it.
                : (name === 'export_by_printer' && Array.isArray(res.files) && res.files.length
                    ? (res.files.length > 1 ? t('tabs.done.and_rest', { file: String(res.files[0].filename || '') })
                        : String(res.files[0].filename || ''))
                    : ''));
        toast(`tab-done-${tab}`, {
            kind: 'ok', ms: 9000,
            title: what ? t('tabs.done.finished', { what, name: who }) : t('tabs.done.finished_change', { name: who }),
            body: here ? (file ? t('tabs.done.saved_here', { file }) : t('tabs.done.here'))
                : (file ? t('tabs.done.saved_away', { file }) : t('tabs.done.away')),
        });
    }

    /* An answer drawn on screen: the tab's own record follows it. */
    function noted(tab, res) {
        const v = views.get(tab);
        if (!v) return;
        v.last = logic.strip(res);
        follow(v, res);
        paint(tab);
        scheduleList();
    }

    /* The tab's record takes the engine's word from an answer: its state, and whether
       the model has been changed since it was opened. */
    function follow(v, res) {
        if (!v || !res || typeof res !== 'object' || res.state_id == null) return;
        v.info = v.info || {};
        v.info.state_id = res.state_id;
        if (typeof res.modified === 'boolean') v.info.modified = res.modified;
        if (typeof res.undone === 'boolean') v.info.undone = res.undone;
    }

    /* showModel's question (app.js): may this result be drawn? */
    function accepts(res) {
        if (!res || typeof res !== 'object' || !res.tab_id) return true;
        const tab = String(res.tab_id);
        if (tab === active && tab !== waiting) return true;
        if (!views.has(tab)) return tab === active;
        keep(tab, 'showModel', res);
        return false;
    }

    /* ---------- the engine's list ---------- */
    function scheduleList(ms = 250) {
        clearTimeout(listTimer);
        listTimer = setTimeout(refreshList, ms);
    }

    async function refreshList() {
        const a = bridge();
        if (!a || typeof a.tabs_list !== 'function') return null;
        let res;
        try { res = await a.tabs_list(); } catch { return null; }
        if (!res || !res.success || !Array.isArray(res.tabs)) return null;
        const seen = new Set();
        let units = null;
        for (const info of res.tabs) {
            seen.add(info.id);
            let v = views.get(info.id);
            if (!v) {
                units = units || keptUnits();
                v = { id: info.id, inflight: 0, unit: logic.recallUnit(units, info) || unitShown() };
                views.set(info.id, v);
            }
            v.info = info;
            v.name = info.name || v.name;
        }
        for (const id of [...views.keys()]) {
            const v = views.get(id);
            if (!seen.has(id) && !v.pending) { views.delete(id); forget(id); }
        }
        const pendings = order.filter(id => views.has(id) && views.get(id).pending);
        order = res.tabs.map(t => t.id);
        // An opening tab sits where it will appear: after the tab that was on screen.
        for (const p of pendings) {
            const after = views.get(p).after;
            const at = after && order.includes(after) ? order.indexOf(after) + 1 : order.length;
            order.splice(at, 0, p);
        }
        render();
        return res;
    }

    /* The engine pushes these when a tab opens, closes, is put away or comes back. */
    function onEvent(ev) {
        if (!ev || !ev.tab_id) return;
        const v = views.get(ev.tab_id);
        if (ev.status === 'closed') {
            if (v && !v.pending) { views.delete(ev.tab_id); order = order.filter(x => x !== ev.tab_id); render(); }
            forget(ev.tab_id);
            return;
        }
        if (ev.status === 'docked' && !DETACHED) {
            // Its own window closed: the model is back here, and on screen.
            if (v && v.info) v.info.detached = false;
            refreshList().then(() => { if (views.has(ev.tab_id) && !isDetached(ev.tab_id)) switchTo(ev.tab_id); });
            return;
        }
        if (v) {
            if (ev.name) v.name = ev.name;
            if (v.info && ev.status && ev.status !== 'opened') v.info.status = ev.status;
            paint(ev.tab_id);
        }
        scheduleList(ev.status === 'opened' ? 0 : 300);
    }

    /* ---------- the graphics card: models kept for tabs not on screen ---------- */
    /* Take the model on screen off the viewer and keep it, under its tab, before
       anything else is drawn; `except`: the tab about to be shown (its own model stays). */
    function stash(except) {
        const vw = viewer();
        const owner = onScreen;
        if (!vw || !owner || owner === except || !vw.mesh || !vw.detachModel) return;
        onScreen = null;
        if (!views.has(owner) || !slots) return;        // closed: the next draw frees it
        const texture = window.meshwrightTexture && window.meshwrightTexture.current
            ? window.meshwrightTexture.current() : null;
        const slot = vw.detachModel();
        if (!slot) return;
        // The maps on the materials are this tab's only if the texture panel says so.
        slot.texture = texture && texture.tab === owner && texture.maps ? texture : null;
        const kept = slots.put(owner, slot.key, slot, slot.bytes);
        const v = views.get(owner);
        if (v) v.onCard = kept;
    }

    /* A tab closed, or the copy it kept is of no more use. */
    function forget(id) {
        if (slots) slots.drop(id);
        const v = views.get(id);
        if (v) v.onCard = false;
        if (onScreen === id) onScreen = null;
    }

    /* ---------- leaving a tab: what to come back to ---------- */
    function leave(id, opts = {}) {
        const v = views.get(id);
        const vw = viewer();
        // Half-done things belong to the model they were started on.
        try { if (window.meshwrightColour && window.meshwrightColour.leave) window.meshwrightColour.leave(); } catch { /* go on */ }
        try { if (window.meshwrightContext) { window.meshwrightContext.close(); window.meshwrightContext.cancelMove(); } } catch { /* go on */ }
        try { if (window.meshwrightMarquee) window.meshwrightMarquee.cancel(); } catch { /* go on */ }
        try { if (window.meshwrightCut) window.meshwrightCut.leave(); } catch { /* go on */ }
        try { if (window.meshwrightFigureSplit && window.meshwrightFigureSplit.leave) window.meshwrightFigureSplit.leave(); } catch { /* go on */ }
        try { if (window.meshwrightDrawCuts && window.meshwrightDrawCuts.leave) window.meshwrightDrawCuts.leave(); } catch { /* go on */ }
        try { if (window.meshwrightStand) window.meshwrightStand.leave(); } catch { /* go on */ }
        if (!v || !vw || !vw.mesh || !app().hasModel) return;
        const snap = fn => { try { return fn(); } catch { return null; } };
        v.view = {
            pose: snap(() => vw.viewPose()),
            mode: vw.mode,
            app: snap(() => app().viewState.get()),
            fur: snap(() => window.meshwrightFur?.snapshot()),
            colour: snap(() => window.meshwrightColour && window.meshwrightColour.snapshot && window.meshwrightColour.snapshot()),
            texture: snap(() => window.meshwrightTexture && window.meshwrightTexture.snapshot && window.meshwrightTexture.snapshot()),
            printer: snap(() => window.meshwrightPrinter && window.meshwrightPrinter.snapshot && window.meshwrightPrinter.snapshot()),
            ring: snap(() => window.meshwrightRing && window.meshwrightRing.snapshot && window.meshwrightRing.snapshot()),
            flow: snap(() => window.meshwrightFlow && window.meshwrightFlow.snapshot && window.meshwrightFlow.snapshot()),
            stateId: v.info ? v.info.state_id : null,
        };
        // A small picture for the tab's card, taken right after a frame of its own.
        if (opts.picture === false) return;
        const picture = snap(() => vw.thumbnail(160, 120, 0.7));
        if (picture) {
            v.thumb = picture;
            const a = bridge();
            if (a && typeof a.tab_thumbnail === 'function') Promise.resolve(a.tab_thumbnail(id, picture)).catch(() => {});
        }
    }

    /* ---------- coming back to a tab ---------- */
    async function present(id, res, slot = null) {
        const v = views.get(id);
        const saved = v && v.view;
        if (window.meshwrightBrowser && window.meshwrightBrowser.otherModel) window.meshwrightBrowser.otherModel();
        // The model that was on screen goes to the graphics card's keeping first.
        stash(id);
        const vw0 = viewer();
        let drawn;
        if (slot && vw0 && vw0.attachModel(slot)) {
            // Back from the graphics card: nothing to build. Its maps are already on it.
            if (slot.texture && window.meshwrightTexture && window.meshwrightTexture.adopt) {
                window.meshwrightTexture.adopt(id, slot.texture.version, slot.texture.maps);
            }
            onScreen = id;
            drawn = app().showModel ? app().showModel(res, { tabSwitch: true, attached: true, detail: slot.detail }) : false;
        } else {
            if (slot && window.ModelViewer) window.ModelViewer.disposeSlot(slot);
            if (slots) slots.drop(id);       // a copy still kept for it is not what comes now
            if (res.preview_omitted && !res.preview) {
                // The kept copy could not be put back after all: the geometry, then.
                const a = bridge();
                const full = a ? await a.tab_switch(id, null) : null;
                if (!full || !full.success || full.busy || active !== id) return;
                res = full;
            }
            // Framed afresh (plate, light and clipping sized for this model), then the
            // camera goes back to where it was when this tab was left.
            drawn = app().showModel ? app().showModel(res, { fresh: true, tabSwitch: true }) : false;
            if (drawn !== false) onScreen = id;
        }
        if (v) v.onCard = false;
        if (drawn === false) return;
        if (v) { v.last = logic.strip(res); v.updated = false; }
        const kept = (v && v.kept) || [];
        if (v) v.kept = [];
        const quiet = fn => { try { fn(); } catch (e) { console.warn('Restoring the tab view:', e); } };
        const vw = viewer();
        if (saved) {
            if (saved.pose && vw) quiet(() => vw.setViewPose(saved.pose));
            quiet(() => app().viewState.set(saved.app, res));
            quiet(() => { if (saved.colour && window.meshwrightColour.restore) window.meshwrightColour.restore(saved.colour); });
            // A result of a check describes the model as it was checked: kept only if it
            // is still that model (nothing was done to it while away).
            const same = saved.stateId != null && saved.stateId === res.state_id;
            if (same && saved.fur) quiet(() => window.meshwrightFur?.restore(saved.fur));
            quiet(() => { if (window.meshwrightPrinter && window.meshwrightPrinter.restore) window.meshwrightPrinter.restore(same ? saved.printer : null); });
            quiet(() => { if (window.meshwrightRing && window.meshwrightRing.restore) window.meshwrightRing.restore(same ? saved.ring : null); });
            quiet(() => { if (window.meshwrightFlow && window.meshwrightFlow.restore) window.meshwrightFlow.restore(same ? saved.flow : null); });
        }
        // Answers that finished while the tab was not on screen, shown where they belong.
        for (const k of kept) {
            quiet(() => {
                if (k.res.report && (k.name === 'auto_fix_mesh' || k.name === 'showModel') && app().showReport) app().showReport(k.res.report);
                if (k.res.report && k.name === 'check_printability' && window.meshwrightPrinter.restore) window.meshwrightPrinter.restore(k.res.report);
                if (k.res.ring && k.name === 'measure_ring' && window.meshwrightRing.restore) window.meshwrightRing.restore({ report: k.res.ring });
                if (k.res.flow && k.name === 'make_printable' && window.meshwrightFlow) window.meshwrightFlow.restore(k.res.flow);
                if (k.name === 'export_full_colour' && window.meshwrightColour && window.meshwrightColour.exportedFull) {
                    window.meshwrightColour.exportedFull(k.res, id);
                }
                if (k.name === 'colours_from_picture' && k.res.picture && window.meshwrightColour
                    && window.meshwrightColour.keptPicture) {
                    window.meshwrightColour.keptPicture(k.res.picture);
                }
            });
        }
        if (!saved) return;
        // Map pictures arrive a moment after the geometry, and new maps switch the view
        // to PBR: the tab's own shading mode and texture settings go back after them.
        // Not waited for here: the next switch must not queue behind the pictures.
        const textures = window.meshwrightTexture && window.meshwrightTexture.whenReady
            ? window.meshwrightTexture.whenReady() : null;
        const finish = () => {
            if (active !== id || waiting === id) return;
            const now = viewer();
            if (saved.mode && now && saved.mode !== now.mode) quiet(() => app().viewState.mode(saved.mode));
            quiet(() => { if (saved.texture && window.meshwrightTexture.restore) window.meshwrightTexture.restore(saved.texture); });
        };
        if (textures) Promise.race([textures, new Promise(r => setTimeout(r, 4000))]).then(finish, finish);
        else finish();
    }

    function setWaiting(id, why) {
        waiting = id;
        clearTimeout(waitTimer);
        // Nothing of the model left behind may stay on screen under this tab's name
        // (kept on the graphics card for its own tab, though).
        stash(id);
        onScreen = null;
        if (app().clearWorkspace) app().clearWorkspace({ waiting: true });
        const box = $('tabWait');
        if (box) {
            $('tabWaitText').textContent = why || t('tabs.wait', { name: nameOf(id) });
            box.classList.remove('hidden');
        }
        document.body.classList.add('tabs-waiting');
        const poll = async () => {
            if (waiting !== id) return;
            const res = await refreshList();
            if (waiting !== id) return;
            const info = views.get(id) && views.get(id).info;
            if (res && info && !info.busy) { serial(() => fetchTab(id)); return; }
            waitTimer = setTimeout(poll, 700);
        };
        waitTimer = setTimeout(poll, 700);
    }

    function stopWaiting() {
        waiting = null;
        clearTimeout(waitTimer);
        const box = $('tabWait');
        if (box) box.classList.add('hidden');
        document.body.classList.remove('tabs-waiting');
    }

    function holdButtons(on) {
        restoring = Math.max(0, restoring + (on ? 1 : -1));
        document.body.classList.toggle('tabs-restoring', restoring > 0);
    }

    /* Ask the engine for a tab and draw it. Runs inside `serial`. */
    async function fetchTab(id, opts = {}) {
        const a = bridge();
        if (!a || active !== id) return;
        holdButtons(true);
        paint(id);
        // A copy still on the graphics card is named, and the engine leaves the geometry
        // out of its answer if that copy is still the model's current state.
        const kept = !opts.fresh && slots ? slots.peek(id) : null;
        const key = kept ? kept.key : null;
        let res;
        const ask = async gpu => {
            try {
                return await a.tab_switch(id, gpu);
            } catch (e) {
                return { success: false, error: e && e.message ? e.message : String(e) };
            }
        };
        let slot = null;
        try {
            res = await ask(key);
            if (res && res.success && !res.busy) {
                if (res.preview_omitted) {
                    slot = slots ? slots.take(id, key) : null;
                    if (!slot) res = await ask(null);      // let go of meanwhile: the geometry after all
                } else if (kept) {
                    forget(id);                              // the model has moved on: that copy is old
                }
            }
        } finally {
            holdButtons(false);
        }
        if (active !== id) {
            if (slot && slots) slots.put(id, key, slot, slot.bytes);   // not shown after all: keep it
            return;
        }
        if (!res || !res.success) {
            stopWaiting();
            toast('tab-switch', { kind: 'error', title: t('tabs.show_failed', { name: nameOf(id) }), body: (res && res.error) || t('tabs.show_try_again'), ms: 9000 });
            await resync();
            return;
        }
        if (res.busy) { setWaiting(id); paint(id); return; }
        stopWaiting();
        await present(id, res, slot);
        tellUnit();
        render();
        revealActive();
        scheduleList(400);
    }

    function switchTo(id) {
        if (!id || !views.has(id) || views.get(id).pending) return Promise.resolve();
        if (isDetached(id) && !DETACHED) { focusWindow(id); return Promise.resolve(); }
        if (explainLock()) return Promise.resolve();
        return serial(async () => {
            if (!views.has(id)) return;
            if (id === active && waiting !== id) return;
            if (active && active !== id && waiting !== active) leave(active);
            if (waiting && waiting !== id) stopWaiting();
            active = id;
            putUnit(id);
            render();
            revealActive();
            await fetchTab(id);
        });
    }

    /* After something went wrong: take the engine's word for what is open and shown. */
    async function resync() {
        const res = await refreshList();
        if (!res) return;
        if (!res.active || !order.length) {
            active = null;
            onScreen = null;
            stopWaiting();
            if (app().clearWorkspace) app().clearWorkspace();
            render();
            return;
        }
        if (res.active !== active) {
            active = res.active;
            putUnit(active);
            render();
            await fetchTab(res.active);
        }
    }

    /* ---------- opening: a tab that appears as soon as the open starts ---------- */
    function beginOpen(label) {
        const id = `pending-${++pendingSeq}`;
        views.set(id, { id, name: label || 'Opening…', pending: true, after: active, inflight: 1 });
        const at = active && order.includes(active) ? order.indexOf(active) + 1 : order.length;
        order.splice(at, 0, id);
        render();
        return id;
    }

    function endOpen(id) {
        if (!id || !views.has(id)) return;
        views.delete(id);
        order = order.filter(x => x !== id);
        render();
    }

    /* A model the engine has just opened (or switched to, for a file already open)
       becomes the tab on screen. `draw` puts it on screen. Runs after any switch
       still under way, so two models are never drawn over each other. `unit`: what the
       file is made in, where that is known (a fit test strip is always in millimetres).
       `file`: where a model recovered after a crash came from; it takes the unit it had. */
    function adopt(res, draw, { unit = '', file = '' } = {}) {
        return serial(async () => {
            const id = res && res.tab_id ? String(res.tab_id) : null;
            if (!id) { if (draw) await draw(); return; }
            if (active && active !== id && waiting !== active && views.has(active)) leave(active);
            if (waiting) stopWaiting();
            let v = views.get(id);
            if (file && !unit) unit = logic.recallUnit(keptUnits(), { id, file_path: file });
            if (!v) { v = { id, inflight: 0, name: res.analysis && res.analysis.stats ? res.analysis.stats.filename : id }; views.set(id, v); }
            if (!order.includes(id)) {
                const at = active && order.includes(active) ? order.indexOf(active) + 1 : order.length;
                order.splice(at, 0, id);
            }
            active = id;
            // A file just opened starts with what the box says; one already open has its own.
            if (!res.focused_existing) v.unit = logic.unitOf(unit, unitShown());
            putUnit(id);
            if (!res.focused_existing && !unit) sayUnit();
            if (res.focused_existing) {
                await present(id, res);
                tellUnit();
            } else {
                // A file opened into this tab: whatever view the tab had was of another model.
                v.view = null;
                v.kept = [];
                v.thumb = null;
                v.updated = false;
                v.last = logic.strip(res);
                // Another file may have taken this tab's place: nothing of the old one's
                // record stays (tabs_list brings the rest a moment later).
                const fileName = res.analysis && res.analysis.stats && res.analysis.stats.filename;
                if (fileName) v.name = fileName;
                if (v.info) v.info = { name: v.name, status: v.info.status };
                follow(v, res);
                stash(id);
                forget(id);                  // any copy kept for this tab is of the old file
                if (draw) await draw();
                onScreen = id;
                tellUnit();
            }
            render();
            revealActive();
            await refreshList();
            saveUnits();
        });
    }

    /* ---------- closing ---------- */
    function close(id, force = false) {
        id = id || active;
        const v = id && views.get(id);
        if (!v || v.pending) return;
        if (explainLock()) return;
        const info = v.info || {};
        if (info.busy || (v.inflight > 0 && id === waiting)) {
            toast('tab-close', { kind: 'info', title: t('tabs.close_busy', { name: v.name }),
                body: t('tabs.close_busy_body'), ms: 7000 });
            return;
        }
        const name = v.name || t('tabs.this_model');
        const drawn = window.meshwrightDrawCuts;
        const loses = logic.closeLoses(info, drawn && drawn.unmade ? drawn.unmade(id, info.state_id) : 0);
        if (!loses.length && !force) { serial(() => doClose(id)); return; }
        const esc = s => String(s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
        app().openModal(loses.length ? t('tabs.close_title', { name }) : t('tabs.close_title_plain'),
            `<p>${t('tabs.close_will', { name: `<strong>${esc(name)}</strong>` })}</p>
             ${(loses.length ? loses : [t('tabs.close_nothing_lost')]).map(line => `<p>${line}</p>`).join('')}`,
            [{ label: t('tabs.keep_working') }, { label: t('tabs.close_it'), primary: true, action: () => serial(() => doClose(id)) }]);
    }

    async function doClose(id) {
        const a = bridge();
        if (!a || !views.has(id)) return;
        const wasActive = id === active;
        const real = order.filter(x => views.has(x) && !views.get(x).pending);
        const next = logic.nextActive(real, id, active);
        // As when switching: from here on the engine may already have another model active, and
        // nothing still on the page may act on that one.
        const left = wasActive && waiting !== id;
        if (left) leave(id, { picture: false });
        let res;
        try { res = await a.tab_close(id); } catch (e) { res = { success: false, error: e.message }; }
        if (!res || res.success === false) {
            toast('tab-close', { kind: 'error', title: t('tabs.close_failed', { name: nameOf(id) }), body: (res && res.error) || t('tabs.try_again'), ms: 9000 });
            await resync();
            if (left && active === id) await fetchTab(id);      // still here after all: as it was
            return;
        }
        const name = nameOf(id);
        views.delete(id);
        forget(id);
        order = order.filter(x => x !== id);
        const els1 = els.get(id);
        if (els1) { els1.remove(); els.delete(id); }
        if (!docked().length || (wasActive && res.active === null && !DETACHED)) {
            active = null;
            onScreen = null;
            if (slots) slots.clear();
            stopWaiting();
            if (app().clearWorkspace) app().clearWorkspace();
            if (!order.length) status(t('tabs.cleared'), 'ok', 3000);
            render();
            return;
        }
        if (wasActive) {
            if (waiting === id) stopWaiting();
            active = res.active && views.has(res.active) ? res.active : next;
            putUnit(active);
            render();
            revealActive();
            await fetchTab(active);
        } else {
            render();
        }
        status(t('tabs.closed', { name }), 'ok', 2500);
    }

    /* ---------- new / open ---------- */
    function openNew() {
        if (explainLock()) return;
        const load = app().load;
        if (!load) return;
        const pick = (path, opts) => load(path, 'new_tab', opts && opts.model ? { model: opts.model } : {});
        if (window.meshwrightBrowser) window.meshwrightBrowser.open(pick);
        else {
            const a = bridge();
            if (a) Promise.resolve(a.select_file_dialog()).then(p => { if (p) pick(p); });
        }
    }

    /* ---------- shortcuts ---------- */
    function shortcut(e) {
        const s = logic.shortcut(e);
        if (!s) return false;
        if (dialogOpen()) return false;          // the dialog keeps its keys
        e.preventDefault();
        if (DETACHED) {
            // One model here: Ctrl+W puts it back in the main window; the rest are the main window's.
            if (s.action === 'close') dockBack();
            return true;
        }
        if (s.action === 'new') { openNew(); return true; }
        const real = docked();
        if (s.action === 'close') { if (active) close(active); return true; }
        let to = null;
        if (s.action === 'next') to = logic.neighbour(real, active, 1);
        else if (s.action === 'prev') to = logic.neighbour(real, active, -1);
        else if (s.action === 'nth') to = logic.byNumber(real, s.n);
        if (to && to !== active) switchTo(to);
        return true;
    }

    /* ---------- drawing the strip ---------- */
    function build() {
        strip = $('tabStrip');
        if (!strip) return false;
        strip.innerHTML = '';
        arrowL = document.createElement('button');
        arrowL.type = 'button';
        arrowL.className = 'tabs-arrow left hidden';
        arrowL.title = t('tabs.strip.left');
        arrowL.setAttribute('aria-label', t('tabs.strip.left'));
        arrowL.textContent = '‹';
        track = document.createElement('div');
        track.className = 'tabs-track';
        track.setAttribute('role', 'tablist');
        track.setAttribute('aria-label', t('chrome.tabs_label'));
        arrowR = document.createElement('button');
        arrowR.type = 'button';
        arrowR.className = 'tabs-arrow right hidden';
        arrowR.title = t('tabs.strip.right');
        arrowR.setAttribute('aria-label', t('tabs.strip.right'));
        arrowR.textContent = '›';
        plus = document.createElement('button');
        plus.type = 'button';
        plus.className = 'tabs-new';
        plus.title = t('tabs.strip.new_tip');
        plus.setAttribute('aria-label', t('tabs.strip.new'));
        plus.textContent = '+';
        strip.append(arrowL, track, arrowR, plus);

        plus.addEventListener('click', openNew);
        arrowL.addEventListener('click', () => track.scrollBy({ left: -Math.max(120, track.clientWidth * 0.6), behavior: 'smooth' }));
        arrowR.addEventListener('click', () => track.scrollBy({ left: Math.max(120, track.clientWidth * 0.6), behavior: 'smooth' }));
        track.addEventListener('scroll', () => { arrows(); hideCard(); }, { passive: true });
        // A mouse wheel over the strip scrolls it sideways.
        track.addEventListener('wheel', e => {
            if (track.scrollWidth <= track.clientWidth) return;
            e.preventDefault();
            track.scrollLeft += (Math.abs(e.deltaX) > Math.abs(e.deltaY) ? e.deltaX : e.deltaY);
        }, { passive: false });
        wirePointer();
        // The strip narrows when the Resources panel opens or the side panel is dragged:
        // the tab on screen stays in view.
        if (window.ResizeObserver) new ResizeObserver(() => { sizeTabs(); arrows(); revealActive(true); }).observe(strip);

        card = document.createElement('div');
        card.className = 'tab-card hidden';
        card.id = 'tabCard';
        card.setAttribute('role', 'tooltip');
        document.body.appendChild(card);
        return true;
    }

    function element(id) {
        let el = els.get(id);
        if (el) return el;
        el = document.createElement('div');
        el.className = 'tab';
        el.dataset.id = id;
        el.setAttribute('role', 'tab');
        el.tabIndex = -1;
        const attr = s => String(s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
        el.innerHTML = '<span class="tab-spin" aria-hidden="true"></span>'
            + `<span class="tab-park" aria-hidden="true" title="${attr(t('tabs.strip.parked_tip'))}">&#8681;</span>`
            + '<span class="tab-name"></span>'
            + '<span class="tab-dot" aria-hidden="true"></span>'
            + `<button type="button" class="tab-pop" tabindex="-1" aria-label="${attr(t('tabs.strip.pop'))}">&#10697;</button>`
            + `<button type="button" class="tab-x" tabindex="-1" aria-label="${attr(t('common.close'))}">&times;</button>`;
        els.set(id, el);
        return el;
    }

    function paint(id) {
        const el = els.get(id);
        const v = views.get(id);
        if (!el || !v) return;
        const info = v.info || {};
        const name = v.name || info.name || t('tabs.model');
        const nameEl = el.querySelector('.tab-name');
        if (nameEl.textContent !== name) nameEl.textContent = name;
        const busy = !!v.pending || (v.inflight || 0) > 0 || !!info.busy || id === waiting
            || info.status === 'restoring' || info.status === 'parking' || (id === active && restoring > 0);
        el.classList.toggle('active', id === active);
        el.classList.toggle('busy', busy);
        el.classList.toggle('pending', !!v.pending);
        el.classList.toggle('modified', logic.needsConfirm(info));
        el.classList.toggle('parked', info.status === 'parked');
        el.classList.toggle('updated', !!v.updated && id !== active);
        el.classList.toggle('detached', !!info.detached);
        const pop = el.querySelector('.tab-pop');
        if (pop) {
            const words = info.detached ? t('tabs.strip.show_window', { name }) : t('tabs.strip.pop_tip', { name });
            pop.title = words;
            pop.setAttribute('aria-label', words);
        }
        el.setAttribute('aria-selected', id === active ? 'true' : 'false');
        el.tabIndex = id === active ? 0 : -1;
        const x = el.querySelector('.tab-x');
        x.title = t('tabs.strip.close_tip', { name });
        x.setAttribute('aria-label', t('tabs.strip.close', { name }));
        const words = logic.describe(info, v.pending).lines.join('. ');
        el.setAttribute('aria-label', `${name}${info.detached ? t('tabs.strip.in_window') : ''}${words ? `. ${words}` : ''}`);
    }

    function render() {
        if (!strip && !build()) return;
        const shown = order.filter(id => views.has(id));
        // Elements of tabs that are gone.
        for (const [id, el] of els) {
            if (!shown.includes(id)) { el.remove(); els.delete(id); }
        }
        // In order, moving only what is out of place (a node being dragged stays put).
        let prev = null;
        for (const id of shown) {
            const el = element(id);
            const want = prev ? prev.nextSibling : track.firstChild;
            if (want !== el && !el.classList.contains('dragging')) track.insertBefore(el, want);
            paint(id);
            prev = el;
        }
        const any = shown.length > 0 && !DETACHED;
        strip.classList.toggle('hidden', !any);
        document.querySelector('.viewport') && document.querySelector('.viewport').classList.toggle('has-tabs', any);
        const why = lockReason();
        strip.classList.toggle('locked', !!why);
        strip.title = why;
        // The old file name line, kept for anything that still reads it.
        const fileName = $('fileName');
        if (fileName) {
            const v = active && views.get(active);
            fileName.textContent = v ? (v.name || '') : '';
            fileName.title = fileName.textContent;
            // A model's own window: the page's title is the model's, as the window's is.
            if (DETACHED && fileName.textContent) document.title = `${fileName.textContent} — Meshwright™ Studio`;
        }
        sizeTabs();
        arrows();
        // A tab more or fewer changes every tab's width: the one on screen stays in view.
        if (shown.length !== shownBefore) { shownBefore = shown.length; revealActive(true); }
    }

    function sizeTabs() {
        if (!strip || !track) return;
        const count = order.filter(id => views.has(id)).length;
        const room = strip.clientWidth - (plus ? plus.offsetWidth : 32) - 8;
        strip.style.setProperty('--tab-w', `${logic.tabWidth(count, room)}px`);
    }

    function arrows() {
        if (!track) return;
        const o = logic.overflow(track.scrollLeft, track.scrollWidth, track.clientWidth);
        arrowL.classList.toggle('hidden', !o.scrolls);
        arrowR.classList.toggle('hidden', !o.scrolls);
        arrowL.disabled = !o.left;
        arrowR.disabled = !o.right;
        strip.classList.toggle('overflowing', o.scrolls);
    }

    /* Scroll the strip so the tab on screen is whole in view. Measured on screen and
       turned into the track's own scroll units, so it holds whatever the strip's padding,
       arrows or width. `instant` while the strip is being resized (a smooth scroll
       started on every frame of the Resources panel sliding out never arrives). */
    function revealActive(instant = false) {
        const el = active && els.get(active);
        if (!el || !track || !el.isConnected) return;
        const box = el.getBoundingClientRect(), view = track.getBoundingClientRect();
        const left = box.left - view.left + track.scrollLeft;
        const to = logic.scrollFor(left, left + box.width, track.scrollLeft, track.clientWidth);
        if (Math.abs(to - track.scrollLeft) > 1) track.scrollTo({ left: to, behavior: instant ? 'auto' : 'smooth' });
    }

    /* ---------- the card under a tab ---------- */
    let cardTimer = null, cardFor = null;
    function showCardSoon(id, el) {
        if (cardFor === id) return;
        hideCard();
        cardFor = id;
        cardTimer = setTimeout(() => showCard(id, el), 450);
    }

    function showCard(id, el) {
        const v = views.get(id);
        if (!card || !v || !el.isConnected || drag) return;
        const d = logic.describe(v.info, v.pending);
        card.innerHTML = '';
        if (v.thumb && id !== active) {
            const img = document.createElement('img');
            img.src = v.thumb;
            img.alt = '';
            card.appendChild(img);
        }
        // The file's name, then its folder (smaller, cut at the start if it is long).
        const where = logic.pathParts(v.info && v.info.file_path);
        const title = document.createElement('strong');
        title.textContent = where.name || v.name || '';
        card.appendChild(title);
        if (where.folder) {
            const folder = document.createElement('span');
            folder.className = 'tab-card-folder';
            // rtl keeps the end of the path in view; the marks keep its slashes in order.
            folder.textContent = `‎${where.folder}‎`;
            folder.title = where.folder;
            card.appendChild(folder);
        }
        for (const line of d.lines) {
            const p = document.createElement('span');
            p.textContent = line;
            card.appendChild(p);
        }
        if (v.updated && id !== active) {
            const p = document.createElement('span');
            p.className = 'tab-card-new';
            p.textContent = t('tabs.card.updated');
            card.appendChild(p);
        }
        const r = el.getBoundingClientRect();
        card.classList.remove('hidden');
        const w = card.offsetWidth;
        card.style.left = `${Math.max(8, Math.min(window.innerWidth - w - 8, r.left))}px`;
        card.style.top = `${r.bottom + 6}px`;
        // Fresh figures for next time (memory, parked or not).
        scheduleList(0);
    }

    function hideCard() {
        clearTimeout(cardTimer);
        cardFor = null;
        if (card) card.classList.add('hidden');
    }

    /* ---------- the mouse on the strip: click, middle-click, drag ---------- */
    let drag = null;
    function wirePointer() {
        track.addEventListener('pointerdown', e => {
            const el = e.target.closest('.tab');
            if (!el) return;
            hideCard();
            const id = el.dataset.id;
            if (e.button === 1) { e.preventDefault(); drag = { id, el, middle: true }; return; }
            if (e.button !== 0) return;
            const onX = !!e.target.closest('.tab-x, .tab-pop');
            const onPop = !!e.target.closest('.tab-pop');
            drag = { id, el, x: e.clientX, y: e.clientY, onX, onPop, moved: false, pointer: e.pointerId };
            // Captured, a drag keeps going outside the strip; not on the ×, so letting go
            // anywhere but on it does not close the tab.
            if (!onX) { try { el.setPointerCapture(e.pointerId); } catch { /* fine without */ } }
        });
        track.addEventListener('pointermove', e => {
            if (!drag || drag.middle || drag.onX) return;
            const dx = e.clientX - drag.x;
            const dy = e.clientY - drag.y;
            if (!drag.moved && Math.abs(dx) < 6 && Math.abs(dy) < 6) return;
            if (!drag.moved) {
                if (lockReason() || views.get(drag.id).pending) return;
                drag.moved = true;
                drag.el.classList.add('dragging');
                strip.classList.add('reordering');
            }
            // Far enough above or below the strip: let go there and it opens in a window of its own.
            const sb = strip.getBoundingClientRect();
            drag.out = !!(views.get(drag.id) && views.get(drag.id).info && !isDetached(drag.id))
                && logic.tornOff(sb, e.clientX, e.clientY, { w: window.innerWidth, h: window.innerHeight });
            drag.el.classList.toggle('tearing', drag.out);
            drag.el.style.transform = `translateX(${dx}px)`;
            const box = drag.el.getBoundingClientRect();
            const centre = box.left + box.width / 2;
            const others = [...track.querySelectorAll('.tab')].filter(t => t !== drag.el && !t.classList.contains('pending'));
            const centres = others.map(t => { const r = t.getBoundingClientRect(); return r.left + r.width / 2; });
            drag.to = logic.dropIndex(centres, centre);
            others.forEach((t, i) => t.classList.toggle('drop-before', i === drag.to));
            track.classList.toggle('drop-end', drag.to === others.length);
        });
        const finish = e => {
            const d = drag;
            drag = null;
            if (!d) return;
            if (d.middle) {
                if (e.type === 'pointerup' && e.button === 1 && e.target.closest('.tab') === d.el) close(d.id);
                return;
            }
            try { d.el.releasePointerCapture(d.pointer); } catch { /* fine */ }
            if (d.moved) {
                d.el.classList.remove('dragging', 'tearing');
                d.el.style.transform = '';
                strip.classList.remove('reordering');
                track.classList.remove('drop-end');
                track.querySelectorAll('.drop-before').forEach(t => t.classList.remove('drop-before'));
                if (e.type === 'pointerup' && d.out) { undock(d.id, e.screenX, e.screenY); return; }
                if (e.type === 'pointerup' && d.to != null) moveTab(d.id, d.to);
                return;
            }
            if (e.type !== 'pointerup') return;
            if (d.onPop) { if (e.target.closest('.tab-pop')) undock(d.id); return; }
            if (d.onX) { if (e.target.closest('.tab-x')) close(d.id); return; }
            switchTo(d.id);
        };
        track.addEventListener('pointerup', finish);
        track.addEventListener('pointercancel', finish);
        track.addEventListener('lostpointercapture', e => { if (drag && !drag.middle && e.type === 'lostpointercapture' && drag.moved) finish({ type: 'pointercancel' }); });
        // No browser auto-scroll circle on a middle press.
        track.addEventListener('mousedown', e => { if (e.button === 1) e.preventDefault(); });
        track.addEventListener('auxclick', e => { if (e.button === 1) e.preventDefault(); });
        // Keyboard: the strip is a tab list; Enter or Space on a focused tab opens it.
        track.addEventListener('click', e => {
            if (e.detail !== 0) return;          // mouse clicks are handled on pointerup
            const el = e.target.closest('.tab');
            if (!el) return;
            if (e.target.closest('.tab-x')) close(el.dataset.id);
            else if (e.target.closest('.tab-pop')) undock(el.dataset.id);
            else switchTo(el.dataset.id);
        });
        track.addEventListener('keydown', e => {
            const el = e.target.closest('.tab');
            if (!el) return;
            const real = order.filter(x => views.has(x) && !views.get(x).pending);
            if (e.key === 'ArrowDown' && e.altKey) {
                // Alt+Down on a tab: into a window of its own (as dragging it down out of the strip).
                e.preventDefault();
                e.stopPropagation();
                undock(el.dataset.id);
                return;
            }
            if (e.key === 'ArrowRight' || e.key === 'ArrowLeft') {
                e.preventDefault();
                e.stopPropagation();
                const to = logic.neighbour(real, el.dataset.id, e.key === 'ArrowRight' ? 1 : -1);
                const next = to && els.get(to);
                if (next) next.focus();
            } else if (e.key === 'Enter' || e.key === ' ') {
                e.preventDefault();
                e.stopPropagation();
                switchTo(el.dataset.id);
            } else if (e.key === 'Delete') {
                e.preventDefault();
                e.stopPropagation();
                close(el.dataset.id);
            }
        });
        track.addEventListener('pointerover', e => {
            const el = e.target.closest('.tab');
            if (el && !drag) showCardSoon(el.dataset.id, el);
        });
        track.addEventListener('pointerleave', hideCard);
    }

    /* ---------- a model in a window of its own ---------- */
    function focusWindow(id) {
        const a = bridge();
        if (a && typeof a.tab_focus_window === 'function') {
            Promise.resolve(a.tab_focus_window(id)).then(res => {
                if (res && res.success === false) scheduleList(0);
            }).catch(() => {});
        }
    }

    /* Into a window of its own; `sx`, `sy`: where it was let go after a drag (screen). */
    function undock(id, sx, sy) {
        if (DETACHED) return Promise.resolve();
        const v = views.get(id);
        if (!v || v.pending) return Promise.resolve();
        if (isDetached(id)) { focusWindow(id); return Promise.resolve(); }
        if (explainLock()) return Promise.resolve();
        return serial(async () => {
            const a = bridge();
            if (!a || typeof a.tab_undock !== 'function' || !views.has(id)) return;
            const wasActive = id === active;
            if (wasActive && waiting !== id) leave(id);
            let res;
            const at = Number.isFinite(sx) && Number.isFinite(sy) ? [Math.round(sx), Math.round(sy)] : [null, null];
            try { res = await a.tab_undock(id, at[0], at[1]); } catch (e) { res = { success: false, error: e.message }; }
            if (!res || !res.success) {
                toast('tab-undock', { kind: 'error', title: t('tabs.undock_failed', { name: nameOf(id) }),
                    body: (res && res.error) || t('tabs.try_again'), ms: 9000 });
                await resync();
                return;
            }
            if (v.info) v.info.detached = true;
            forget(id);                           // its own window draws it now
            status(t('tabs.undocked', { name: nameOf(id) }), 'ok', 5000);
            if (!wasActive) { render(); return; }
            if (waiting === id) stopWaiting();
            if (res.active && views.has(res.active)) {
                onScreen = null;                  // not kept on the card: it belongs to the other window
                active = res.active;
                putUnit(active);
                render();
                revealActive();
                await fetchTab(active);
            } else {
                active = null;
                onScreen = null;
                if (app().clearWorkspace) app().clearWorkspace();
                render();
            }
        });
    }

    /* In a model's own window: back to the main window (this window closes). */
    function dockBack() {
        const a = bridge();
        if (a && typeof a.tab_dock === 'function') Promise.resolve(a.tab_dock()).catch(() => {});
    }

    async function moveTab(id, to) {
        const real = order.filter(x => views.has(x) && !views.get(x).pending);
        const wanted = logic.reorder(real, id, to);
        if (wanted.join() === real.join()) { render(); return; }
        const before = order.slice();
        order = wanted.concat(order.filter(x => !wanted.includes(x)));   // a tab still opening stays at the end
        render();
        const a = bridge();
        if (!a || typeof a.tab_reorder !== 'function') return;
        let res;
        try { res = await a.tab_reorder(wanted); } catch (e) { res = { success: false, error: e.message }; }
        if (!res || !res.success) {
            order = before;
            render();
            toast('tab-move', { kind: 'warn', title: t('tabs.move_failed'), body: (res && res.error) || t('tabs.try_again'), ms: 6000 });
            scheduleList(0);
        }
    }

    /* ---------- start ---------- */
    function start() {
        build();
        render();
        if (DETACHED) {
            const dock = $('btnDock');
            if (dock) dock.addEventListener('click', dockBack);
            const fileName = $('fileName');
            if (fileName) fileName.removeAttribute('aria-hidden');
        }
        if ($('selUnit')) $('selUnit').addEventListener('change', unitChosen);
        // Once the engine is there: its tabs, and if the page was reloaded with models
        // already open (F5), the one the engine has on screen is drawn again.
        let greeted = false;
        const greet = async () => {
            if (greeted || !guardApi()) return;
            greeted = true;
            sizeSlots();
            const res = await refreshList();
            if (res && res.active && !active && views.has(res.active)
                && !order.some(id => views.get(id) && views.get(id).pending)) {
                active = res.active;
                putUnit(active);
                render();
                serial(() => fetchTab(res.active));
            }
        };
        greet();
        window.addEventListener('pywebviewready', () => { guardApi(); greet(); scheduleList(0); });
        const ready = setInterval(() => { if (guardApi()) { clearInterval(ready); greet(); } }, 300);
        // The strip pauses while a model pack or a batch has the view.
        const watch = () => render();
        const pack = $('btnPack'), cover = $('batchCover');
        if (window.MutationObserver) {
            if (pack) new MutationObserver(watch).observe(pack, { attributes: true, childList: true, characterData: true, subtree: true });
            if (cover) new MutationObserver(watch).observe(cover, { attributes: true, attributeFilter: ['class'] });
        }
        window.addEventListener('resize', () => { hideCard(); sizeTabs(); arrows(); revealActive(true); });
        watchGraphics();
    }

    /* How many models the graphics card keeps, from the computer's memory (§4.4). */
    async function sizeSlots() {
        const a = bridge();
        if (!slots || !a || typeof a.workspace_memory !== 'function') return;
        try {
            const res = await a.workspace_memory();
            if (res && res.success && res.total) slots.setLimits(window.meshwrightSlots.logic.limits(res.total));
        } catch { /* the middle row stays */ }
    }

    /* The graphics card took the view back and gave it again: everything it kept is
       gone, so the copies are forgotten and the model on screen is drawn afresh. */
    function watchGraphics() {
        const hook = () => {
            const vw = viewer();
            if (!vw) { setTimeout(hook, 200); return; }
            vw.onContextLost = () => {
                if (slots) slots.clear();
                for (const v of views.values()) v.onCard = false;
                status(t('tabs.gpu_lost'), 'busy');
            };
            vw.onContextRestored = () => {
                if (!active) { status('', 'ok'); return; }
                const id = active;
                serial(async () => {
                    if (active !== id || waiting === id) return;
                    leave(id, { picture: false });
                    await fetchTab(id, { fresh: true });
                    status(t('tabs.gpu_back'), 'ok', 3000);
                });
            };
        };
        hook();
    }

    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start);
    else start();

    window.meshwrightTabs = {
        logic,
        get active() { return active; },
        get waiting() { return waiting; },
        get busy() { return restoring > 0 || !!waiting; },
        count: () => order.filter(id => views.has(id) && !views.get(id).pending).length,
        nameOf,
        info: id => { const v = views.get(id || active); return v ? (v.info || null) : null; },
        accepts, switchTo, close, openNew, shortcut, onEvent, beginOpen, endOpen, adopt, undock, dockBack,
        detached: DETACHED,
        // A job's toast title: the model named when it is not on screen or several are open.
        jobTitle: ev => {
            const id = ev && ev.tab_id ? String(ev.tab_id) : null;
            const v = id && views.get(id);
            const several = order.filter(x => views.has(x) && !views.get(x).pending).length > 1;
            return logic.jobTitle(ev && ev.label, v && v.name, !!v && (id !== active || several));
        },
        refresh: () => scheduleList(0),
        locked: () => !!lockReason(),
        // Why tabs are paused, in words, or '': for waiting quietly (incoming.js) rather than saying so.
        lockReason,
        explainLock,
        lockKind,
        guard: guardApi,
        // What the graphics card keeps for tabs not on screen (for checks and the console).
        slots: () => (slots ? slots.stats() : null),
    };
})();

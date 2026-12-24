/* Meshwright — 2D UV Unfold & PBR Material Controls */
(() => {
    const $ = (id) => document.getElementById(id);
    const api = () => (window.pywebview && window.pywebview.api) || null;
    // Numbers as the language in use writes them.
    const I18N = () => window.meshwrightI18n;
    const fixed = (x, digits) => (I18N() ? I18N().number(x, digits) : Number(x).toFixed(digits));
    const grouped = x => (I18N() ? I18N().number(x, 0) : Number(x).toLocaleString());
    const mmText = x => (I18N() ? I18N().mm(x, 1) : `${Number(x).toFixed(1)} mm`);
    const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g,
        c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

    let uvData = null;
    let textureMaps = null;
    let activeChannel = 'none';
    let channelImages = {};

    // The maps are megabytes of base64, so the backend sends a version number with
    // every operation and we only re-fetch the pixels when it moves. The UV
    // wireframe is fetched when the 2D view actually opens.
    let mapsVersion = -1;
    let uvStateId = -1;
    let hasUv = false;
    // With model tabs the version alone does not say whose maps are on screen: they are
    // keyed on (tab, version). The last few sets are kept, so going back to a tab does
    // not fetch megabytes of pictures again (GPU copies of them are Phase 4).
    let mapsTab = '';
    const mapsCache = new Map();          // `${tab}:${version}` -> maps, oldest first
    const MAPS_KEPT = 3;
    let lastApply = Promise.resolve();
    const tabNow = () => (window.meshwrightTabs && window.meshwrightTabs.active) || '';

    // 2D UV Canvas Pan & Zoom
    let uvZoom = 1.0;
    let uvPan = { x: 0, y: 0 };
    let isDragging = false;
    let dragStart = { x: 0, y: 0 };
    let btnOpenUv = null;

    function init() {
        bindToolbarModes();
        bindTextureControls();
        bindUvModal();
    }

    function bindToolbarModes() {
        document.querySelectorAll('#segPbrModes button').forEach(btn => {
            btn.addEventListener('click', () => {
                document.querySelectorAll('.viewport-tools button[data-mode]').forEach(b => b.classList.remove('active'));
                btn.classList.add('active');
                const mode = btn.dataset.mode;
                if (window.viewer) window.viewer.setMode(mode);
            });
        });

        btnOpenUv = $('btnOpenUv');
        if (btnOpenUv) btnOpenUv.addEventListener('click', openUvModal);
    }

    function bindTextureControls() {
        const btnUnwrap = $('btnUnwrapUV');
        const btnViewUv = $('btnViewUV');
        const btnLoadTex = $('btnLoadTexture');
        const btnExportTex = $('btnExportTex');
        const btnReloadTex = $('btnReloadTex');
        const btnBakeGLB = $('btnBakeGLB');

        const slNormal = $('pbrNormalStr');
        const slRoughness = $('pbrRoughness');
        const slMetallic = $('pbrMetallic');
        const chkOpenGL = $('chkOpenGLNormal');
        const chkTileable = $('chkTileable');
        const slDisplace = $('pbrDisplace');

        if (slNormal) slNormal.oninput = () => { $('valNormalStr').textContent = slNormal.value; };
        if (slRoughness) slRoughness.oninput = () => { $('valRoughness').textContent = slRoughness.value; };
        if (slMetallic) slMetallic.oninput = () => { $('valMetallic').textContent = slMetallic.value; };
        if (slDisplace) slDisplace.oninput = () => {
            const mm = parseFloat(slDisplace.value);
            $('valDisplace').textContent = mm > 0 ? mmText(mm) : window.t('texture.off');
            if (window.viewer) window.viewer.setDisplacement(mm);
        };

        if (btnUnwrap) btnUnwrap.addEventListener('click', () => runUnwrap(false));

        if (btnLoadTex) {
            btnLoadTex.addEventListener('click', async () => {
                try {
                    const imgPath = await api().select_image_dialog();
                    if (!imgPath) return;

                    btnLoadTex.disabled = true;
                    const res = await api().generate_pbr_maps(
                        imgPath,
                        parseFloat(slNormal ? slNormal.value : 2.0),
                        chkOpenGL ? chkOpenGL.checked : true,
                        Math.max(0.0, parseFloat(slRoughness ? slRoughness.value : 0.5) - 0.2),
                        Math.min(1.0, parseFloat(slRoughness ? slRoughness.value : 0.5) + 0.3),
                        parseFloat(slMetallic ? slMetallic.value : 0.0),
                        1.0,
                        chkTileable ? chkTileable.checked : false
                    );

                    if (res && res.stale) return;      // finished after its tab was left: tabs.js keeps it there
                    if (res && res.success) {
                        await applyTextureState(res);
                        toast('pbr', { kind: 'ok', title: window.t('texture.toast.pbr_title'), body: window.t('texture.toast.pbr_body') });
                    } else if (res && res.error) {
                        toast('pbr', { kind: 'error', title: window.t('texture.toast.pbr_failed'), body: res.error });
                    }
                } catch (e) {
                    toast('pbr', { kind: 'error', title: window.t('texture.toast.error'), body: String(e) });
                } finally {
                    btnLoadTex.disabled = false;
                }
            });
        }

        if (btnExportTex) {
            btnExportTex.addEventListener('click', async () => {
                try {
                    const res = await api().export_texture_folder();
                    if (res && res.success && res.result) {
                        toast('tex_exp', {
                            kind: 'ok',
                            title: window.t('texture.toast.exported'),
                            body: window.t('texture.toast.exported_body', { count: res.result.count, folder: res.result.directory })
                        });
                    } else if (res && !res.canceled) {
                        toast('tex_exp', { kind: 'error', title: window.t('texture.toast.export_failed'), body: res.error || window.t('texture.toast.unknown') });
                    }
                } catch (e) {
                    toast('tex_exp', { kind: 'error', title: window.t('texture.toast.export_error'), body: String(e) });
                }
            });
        }

        if (btnReloadTex) {
            btnReloadTex.addEventListener('click', async () => {
                try {
                    const res = await api().reload_texture_folder();
                    if (res && res.success) {
                        await applyTextureState(res);
                        const count = (res.reloaded && res.reloaded.reloaded_channels) ? res.reloaded.reloaded_channels.length : 0;
                        toast('tex_reload', { kind: 'ok', title: window.t('texture.toast.reloaded'), body: window.t('texture.toast.reloaded_body', { count }) });
                    } else if (res && res.error) {
                        toast('tex_reload', { kind: 'error', title: window.t('texture.toast.reload_failed'), body: res.error });
                    }
                } catch (e) {
                    toast('tex_reload', { kind: 'error', title: window.t('texture.toast.reload_error'), body: String(e) });
                }
            });
        }

        if (btnBakeGLB) {
            btnBakeGLB.addEventListener('click', async () => {
                try {
                    const res = await api().export_baked_glb();
                    if (res && res.success) {
                        toast('bake', { kind: 'ok', title: window.t('texture.toast.baked'), body: window.t('texture.toast.baked_body', { mb: res.size_mb }) });
                        if (window.meshwrightBrowser) window.meshwrightBrowser.pictureOfSaved(res.path);
                    } else if (res && !res.canceled) {
                        toast('bake', { kind: 'error', title: window.t('texture.toast.bake_failed'), body: res.error || window.t('texture.toast.bake_no_write') });
                    }
                } catch (e) {
                    toast('bake', { kind: 'error', title: window.t('texture.toast.bake_error'), body: String(e) });
                }
            });
        }

        if (btnViewUv) btnViewUv.addEventListener('click', openUvModal);
    }

    /* A model that already has UVs is only re-unwrapped after the user says so:
       the new layout invalidates any texture painted against the old one. */
    async function runUnwrap(force) {
        const btnUnwrap = $('btnUnwrapUV');
        const btnViewUv = $('btnViewUV');
        if (btnUnwrap) btnUnwrap.disabled = true;
        try {
            const res = await api().unwrap_model_uvs(force);
            if (res && res.stale) return;              // finished after its tab was left: tabs.js keeps it there

            if (res && res.needs_confirm) {
                const lost = res.has_textures
                    ? window.t('texture.unwrap.lost_maps')
                    : window.t('texture.unwrap.lost_paint');
                confirmModal(window.t('texture.unwrap.confirm_title'),
                    `<p>${esc(window.t('texture.unwrap.confirm_body'))}</p>
                     <p>${esc(window.t('texture.unwrap.confirm_undo', { lost }))}</p>`,
                    window.t('texture.unwrap.anyway'), () => runUnwrap(true));
                return;
            }

            if (res && res.success) {
                if (window.meshwright && window.meshwright.showModel) window.meshwright.showModel(res);
                if (res.uv_layout) { uvData = res.uv_layout; uvStateId = res.uv_layout.state_id; }
                const st = res.uv_stats;
                if (st) {
                    const statEl = $('uvStats');
                    const even = st.even ? window.t('texture.stats.even') : window.t('texture.stats.varies', { spread: fixed(st.texel_spread, 1) });
                    statEl.textContent = window.t('texture.stats.line', {
                        islands: window.t('texture.stats.islands', { count: st.islands }),
                        seams: window.t('texture.stats.seams', { count: st.seam_edges, n: grouped(st.seam_edges) }),
                        w: st.atlas_size[0], h: st.atlas_size[1], even });
                    statEl.classList.remove('hidden');
                }
                if (btnViewUv) btnViewUv.disabled = false;
                if (btnOpenUv) btnOpenUv.disabled = false;
                toast('unwrap', {
                    kind: st && st.even === false ? 'warn' : 'ok',
                    title: window.t('texture.unwrap.done'),
                    body: st && st.even === false
                        ? window.t('texture.unwrap.done_uneven', { spread: fixed(st.texel_spread, 1) })
                        : window.t('texture.unwrap.done_even'),
                    ms: st && st.even === false ? 12000 : 6000,
                });
            } else if (res && res.error) {
                toast('unwrap', { kind: 'error', title: window.t('texture.unwrap.failed'), body: res.error, ms: 14000 });
            }
        } catch (e) {
            toast('unwrap', { kind: 'error', title: window.t('texture.unwrap.failed'), body: String(e) });
        } finally {
            if (btnUnwrap) btnUnwrap.disabled = false;
        }
    }

    function confirmModal(title, bodyHtml, confirmLabel, onConfirm) {
        if (window.meshwright && window.meshwright.confirm) {
            window.meshwright.confirm(title, bodyHtml, confirmLabel, onConfirm);
        } else if (window.confirm(title)) {
            onConfirm();
        }
    }

    /* Called after every operation with the light summary from the backend:
       which channels exist, their version, and whether the mesh has UVs. */
    async function applyTextureState(summary) {
        if (!summary) return;
        hasUv = !!summary.has_uv;

        // Geometry changed, so the cached UV wireframe no longer describes it.
        if (summary.state_id !== undefined && summary.state_id !== uvStateId) {
            uvStateId = summary.state_id;
            uvData = null;
        }
        if (summary.uv_layout) { uvData = summary.uv_layout; uvStateId = summary.uv_layout.state_id; }

        const tab = tabNow();
        if (!summary.has_textures) {
            textureMaps = null;
            channelImages = {};
            mapsVersion = summary.texture_version !== undefined ? summary.texture_version : -1;
            mapsTab = tab;
            if (window.viewer) window.viewer.clearTextures();
        } else if (summary.texture_version !== mapsVersion || tab !== mapsTab) {
            // The geometry has already been swapped, and with new maps it usually has a
            // new layout too (a re-bake, or undoing one). The old pictures on the new
            // layout are scrambled, so the model is shown plain until the new ones arrive.
            const key = `${tab}:${summary.texture_version}`;
            const kept = mapsCache.get(key);
            if (kept) {
                applyMaps(kept, summary.texture_version, tab);
            } else {
                if (mapsVersion !== -1 && window.viewer) window.viewer.clearTextures();
                try {
                    const res = await api().get_texture_maps();
                    // Another tab may be on screen by now: its maps are not these.
                    if (res && res.success && tabNow() === tab) {
                        applyMaps(res.maps, res.texture_version, tab);
                        remember(`${tab}:${res.texture_version}`, res.maps);
                    }
                } catch (e) {
                    toast('tex_fetch', { kind: 'error', title: window.t('texture.toast.fetch_failed'), body: String(e) });
                }
            }
        }

        updateTextureButtons(!!summary.has_textures);
        if ($('uvModal') && !$('uvModal').classList.contains('hidden')) renderUvCanvas();
    }

    function remember(key, maps) {
        if (!maps) return;
        mapsCache.delete(key);
        mapsCache.set(key, maps);
        while (mapsCache.size > MAPS_KEPT) mapsCache.delete(mapsCache.keys().next().value);
    }

    function applyMaps(maps, version, tab = tabNow()) {
        textureMaps = maps || null;
        mapsVersion = version !== undefined ? version : mapsVersion;
        mapsTab = tab;
        if (!textureMaps) return;

        if (window.viewer) {
            window.viewer.applyPBRTextures(textureMaps);
            // New maps are shown in full PBR, and the button says so — so the view must
            // be in PBR too. Left in a single-map view, a map the new set does not have
            // (a re-bake drops the normal map) showed a blank white model under a
            // highlighted PBR button.
            window.viewer.setMode('pbr');
            document.querySelectorAll('.viewport-tools button[data-mode]').forEach(b => b.classList.remove('active'));
            const pbrBtn = document.querySelector('.viewport-tools button[data-mode="pbr"]');
            if (pbrBtn) pbrBtn.classList.add('active');
        }

        // Backdrops for the 2D UV canvas.
        channelImages = {};
        ['albedo', 'normal', 'roughness', 'metallic', 'ao', 'height'].forEach(ch => {
            if (textureMaps[ch]) {
                const img = new Image();
                img.onload = () => {
                    if ($('uvModal') && !$('uvModal').classList.contains('hidden')) renderUvCanvas();
                };
                img.src = textureMaps[ch];
                channelImages[ch] = img;
            }
        });
    }

    function updateTextureButtons(hasTextures) {
        const enable = (id, on) => { const el = $(id); if (el) el.disabled = !on; };
        for (const id of ['btnExportTex', 'btnReloadTex', 'btnBakeGLB']) enable(id, hasTextures);
        // The map views are shown only for a model with textures: without them every
        // one is greyed, and the strip costs a toolbar row in a small window.
        const strip = $('segPbrModes');
        if (strip) strip.classList.toggle('hidden', !hasTextures);
        for (const id of ['btnViewUV', 'btnOpenUv']) enable(id, hasUv);

        // Displacement is only meaningful once a height map exists.
        const hasHeight = hasTextures && !!(textureMaps && textureMaps.height);
        const slDisplace = $('pbrDisplace');
        if (slDisplace) {
            slDisplace.disabled = !hasHeight;
            if (!hasHeight) {
                slDisplace.value = 0;
                $('valDisplace').textContent = window.t('texture.off');
                if (window.viewer) window.viewer.setDisplacement(0);
            }
        }
        // Each map view is offered only while that map exists: a re-bake drops the
        // normal map, and a view of a map that is not there shows a blank model.
        const views = { albedo: 'albedo', normal_map: 'normal', roughness_map: 'roughness',
                        metallic_map: 'metallic', ao_map: 'ao', height_map: 'height' };
        let lostActive = false;
        for (const [mode, channel] of Object.entries(views)) {
            const btn = document.querySelector(`.viewport-tools button[data-mode="${mode}"]`);
            if (!btn) continue;
            const has = hasTextures && !!(textureMaps && textureMaps[channel]);
            if (btn.dataset.title === undefined) btn.dataset.title = btn.title;
            btn.disabled = !has;
            btn.title = has ? btn.dataset.title : window.t('texture.no_such_map', { title: btn.dataset.title });
            if (!has && btn.classList.contains('active')) lostActive = true;
        }
        if (lostActive) {
            const pbr = document.querySelector('.viewport-tools button[data-mode="pbr"]');
            if (pbr && !pbr.disabled) pbr.click();
        }
    }

    /* The UV wireframe is a large array and only the 2D view needs it. */
    async function ensureUvLayout() {
        if (uvData || !api()) return;
        try {
            const res = await api().get_uv_layout();
            if (res && res.success) { uvData = res; uvStateId = res.state_id; }
        } catch { /* the canvas shows its own empty state */ }
    }

    /* Back to "no model": drop every cached map so the next model cannot inherit
       the previous one's textures, and lock the texture actions again. */
    function resetTextureState() {
        uvData = null;
        textureMaps = null;
        channelImages = {};
        activeChannel = 'none';
        mapsVersion = -1;
        mapsTab = '';
        uvStateId = -1;
        hasUv = false;
        const slDisplace = $('pbrDisplace');
        if (slDisplace) { slDisplace.value = 0; slDisplace.disabled = true; }
        if ($('valDisplace')) $('valDisplace').textContent = window.t('texture.off');
        uvZoom = 1.0;
        uvPan = { x: 0, y: 0 };

        const stats = $('uvStats');
        if (stats) { stats.textContent = ''; stats.classList.add('hidden'); }

        for (const id of ['btnExportTex', 'btnReloadTex', 'btnBakeGLB', 'btnViewUV', 'btnOpenUv',
                          'btnUnwrapUV', 'btnLoadTexture']) {
            const el = $(id);
            if (el) el.disabled = true;
        }
        if ($('segPbrModes')) $('segPbrModes').classList.add('hidden');

        document.querySelectorAll('#uvChannelSeg button').forEach(b => b.classList.remove('active'));
        const noneTab = document.querySelector('#uvChannelSeg button[data-uvchannel="none"]');
        if (noneTab) noneTab.classList.add('active');

        document.querySelectorAll('.viewport-tools button[data-mode]').forEach(b => b.classList.remove('active'));
        const shadedBtn = document.querySelector('.viewport-tools button[data-mode="shaded"]');
        if (shadedBtn) shadedBtn.classList.add('active');

        closeUvModal();
        renderUvCanvas();
    }

    function bindUvModal() {
        const modal = $('uvModal');
        const btnClose = $('btnUvClose');
        const canvas = $('uvCanvas');
        const btnExportGuide = $('btnExportUvWireframe');

        if (btnClose) btnClose.addEventListener('click', closeUvModal);
        document.addEventListener('keydown', (e) => {
            if (e.key === 'Escape' && modal && !modal.classList.contains('hidden')) closeUvModal();
        });

        // Channel tabs
        document.querySelectorAll('#uvChannelSeg button').forEach(btn => {
            btn.addEventListener('click', () => {
                document.querySelectorAll('#uvChannelSeg button').forEach(b => b.classList.remove('active'));
                btn.classList.add('active');
                activeChannel = btn.dataset.uvchannel || 'none';
                renderUvCanvas();
            });
        });

        if (btnExportGuide && canvas) {
            btnExportGuide.addEventListener('click', () => {
                const link = document.createElement('a');
                link.download = 'uv_guide.png';
                link.href = canvas.toDataURL('image/png');
                link.click();
            });
        }

        // Pan & Zoom handlers on UV canvas
        if (canvas) {
            canvas.addEventListener('wheel', (e) => {
                e.preventDefault();
                const delta = e.deltaY < 0 ? 1.15 : 0.85;
                const rect = canvas.getBoundingClientRect();
                const mx = e.clientX - rect.left;
                const my = e.clientY - rect.top;
                uvPan.x = mx - (mx - uvPan.x) * delta;
                uvPan.y = my - (my - uvPan.y) * delta;
                uvZoom = Math.min(10.0, Math.max(0.5, uvZoom * delta));
                renderUvCanvas();
            });

            canvas.addEventListener('mousedown', (e) => {
                isDragging = true;
                dragStart = { x: e.clientX - uvPan.x, y: e.clientY - uvPan.y };
            });

            window.addEventListener('mousemove', (e) => {
                if (!isDragging) return;
                uvPan.x = e.clientX - dragStart.x;
                uvPan.y = e.clientY - dragStart.y;
                renderUvCanvas();
            });

            window.addEventListener('mouseup', () => { isDragging = false; });

            canvas.addEventListener('dblclick', () => {
                uvZoom = 1.0;
                uvPan = { x: 0, y: 0 };
                renderUvCanvas();
            });
        }
    }

    async function openUvModal() {
        const modal = $('uvModal');
        if (!modal) return;
        modal.classList.remove('hidden');

        uvZoom = 1.0;
        uvPan = { x: 0, y: 0 };

        // Default to albedo if textures exist and channel is currently none
        if (activeChannel === 'none' && (channelImages.albedo || (textureMaps && textureMaps.albedo))) {
            activeChannel = 'albedo';
            document.querySelectorAll('#uvChannelSeg button').forEach(b => b.classList.remove('active'));
            const albBtn = document.querySelector('#uvChannelSeg button[data-uvchannel="albedo"]');
            if (albBtn) albBtn.classList.add('active');
        }

        renderUvCanvas();          // draw the frame immediately, fill it in below
        await ensureUvLayout();
        renderUvCanvas();
    }

    function closeUvModal() {
        const modal = $('uvModal');
        if (modal) modal.classList.add('hidden');
    }

    function renderUvCanvas() {
        const canvas = $('uvCanvas');
        if (!canvas) return;
        const ctx = canvas.getContext('2d');
        const w = canvas.width, h = canvas.height;

        ctx.save();
        ctx.clearRect(0, 0, w, h);

        // Apply pan & zoom
        ctx.translate(uvPan.x, uvPan.y);
        ctx.scale(uvZoom, uvZoom);

        // Background: Texture map or dark checker
        const bgImg = (activeChannel !== 'none' && channelImages[activeChannel]) ? channelImages[activeChannel] : null;
        if (bgImg && bgImg.complete && bgImg.naturalWidth > 0) {
            ctx.drawImage(bgImg, 0, 0, w, h);
        } else {
            // Dark grid background
            ctx.fillStyle = '#141619';
            ctx.fillRect(0, 0, w, h);
            ctx.strokeStyle = '#22262c';
            ctx.lineWidth = 1 / uvZoom;
            const step = 40;
            ctx.beginPath();
            for (let x = 0; x <= w; x += step) { ctx.moveTo(x, 0); ctx.lineTo(x, h); }
            for (let y = 0; y <= h; y += step) { ctx.moveTo(0, y); ctx.lineTo(w, y); }
            ctx.stroke();
        }

        // A note when the canvas is showing island outlines rather than every edge.
        const hint = $('uvHint');
        if (hint) {
            hint.textContent = uvData && uvData.outlines_only
                ? window.t('texture.outlines_only', { n: grouped(uvData.edge_count) })
                : '';
            hint.classList.toggle('hidden', !(uvData && uvData.outlines_only));
        }

        // UV Wireframe lines
        if (uvData && uvData.lines && uvData.lines.length) {
            ctx.strokeStyle = activeChannel === 'none' ? '#22d3ee' : '#f0c364';
            ctx.lineWidth = Math.max(0.8, 1.2 / uvZoom);
            ctx.beginPath();
            const lines = uvData.lines;
            for (let i = 0; i < lines.length; i += 4) {
                const x1 = lines[i] * w;
                const y1 = (1.0 - lines[i + 1]) * h; // UV V is bottom-up
                const x2 = lines[i + 2] * w;
                const y2 = (1.0 - lines[i + 3]) * h;
                ctx.moveTo(x1, y1);
                ctx.lineTo(x2, y2);
            }
            ctx.stroke();
        } else {
            // Placeholder text if mesh has no UVs
            ctx.fillStyle = '#8a9099';
            ctx.font = '14px sans-serif';
            ctx.textAlign = 'center';
            ctx.fillText('No UV coordinates yet. Click "Unwrap UVs" to unfold.', w / 2, h / 2);
        }

        // Outer border
        ctx.strokeStyle = '#d9a441';
        ctx.lineWidth = 1.5 / uvZoom;
        ctx.strokeRect(0, 0, w, h);

        ctx.restore();
    }

    function toast(key, opts) {
        if (window.meshwright && window.meshwright.toast) {
            window.meshwright.toast(key, opts);
        }
    }

    /* ---------- model tabs (tabs.js) ---------- */
    // showModel does not wait for the maps; a tab coming back waits for them before it
    // puts its shading mode back (new maps switch the view to PBR).
    function applyTracked(summary) {
        lastApply = applyTextureState(summary).catch(() => {});
        return lastApply;
    }

    function snapshot() {
        const stats = $('uvStats');
        const slDisplace = $('pbrDisplace');
        return {
            channel: activeChannel,
            stats: stats && !stats.classList.contains('hidden') ? stats.textContent : '',
            displace: slDisplace && !slDisplace.disabled ? parseFloat(slDisplace.value) || 0 : 0,
        };
    }

    function restore(saved) {
        if (!saved) return;
        const button = document.querySelector(`#uvChannelSeg button[data-uvchannel="${saved.channel}"]`);
        if (button) {
            document.querySelectorAll('#uvChannelSeg button').forEach(b => b.classList.toggle('active', b === button));
            activeChannel = saved.channel;
        }
        const stats = $('uvStats');
        if (stats) {
            stats.textContent = saved.stats || '';
            stats.classList.toggle('hidden', !saved.stats);
        }
        const slDisplace = $('pbrDisplace');
        if (slDisplace && !slDisplace.disabled && saved.displace > 0) {
            slDisplace.value = saved.displace;
            $('valDisplace').textContent = mmText(saved.displace);
            if (window.viewer) window.viewer.setDisplacement(saved.displace);
        }
    }

    /* Which tab's maps, at which version, are on the materials now: a tab left keeps
       them on the graphics card with its model (tabs.js, viewer.detachModel). */
    function current() {
        return { tab: mapsTab, version: mapsVersion, maps: textureMaps };
    }

    /* A tab's model came back from the graphics card with its maps already on it:
       take them as the ones shown, so the summary that follows loads nothing. */
    function adopt(tab, version, maps) {
        if (!maps) return;
        textureMaps = maps;
        mapsVersion = version;
        mapsTab = tab;
        channelImages = {};
        ['albedo', 'normal', 'roughness', 'metallic', 'ao', 'height'].forEach(ch => {
            if (!textureMaps[ch]) return;
            const img = new Image();
            img.src = textureMaps[ch];
            channelImages[ch] = img;
        });
    }

    document.addEventListener('DOMContentLoaded', init);
    window.meshwrightTexture = {
        applyTextureState: applyTracked, resetTextureState, runUnwrap,
        openUvModal, closeUvModal, renderUvCanvas,
        snapshot, restore, whenReady: () => lastApply, current, adopt,
    };
})();

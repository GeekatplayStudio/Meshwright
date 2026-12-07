/* Meshwright — models kept on the graphics card (model tabs, docs/design/MODEL_TABS.md §4.5)

   A tab switched away from leaves its model's geometry, search tree and textures on
   the graphics card in a "slot", so switching back to it is instant: the page tells
   the engine which copy it still holds (the slot's key, [state id, detail]) and the
   engine sends no geometry if that is still the model's current state.

   Slots cost graphics memory, so only the few most recent are kept, within a count
   and an estimated size; the oldest are let go first. The tab on screen is not in
   here (its model is attached to the viewer); a slot comes out when it is attached
   again, and goes in when its tab is left.

   Exposes window.meshwrightSlots = { logic, SlotCache }. */
(function () {
    'use strict';

    const MB = 1024 * 1024;

    const logic = {
        /* Whether two keys name the same copy: the same state, drawn at the same detail
           (null means Meshwright chose the detail, and only matches null). */
        keyMatches(a, b) {
            if (!Array.isArray(a) || !Array.isArray(b) || a.length !== 2 || b.length !== 2) return false;
            const sa = Number(a[0]), sb = Number(b[0]);
            if (!Number.isFinite(sa) || sa !== sb) return false;
            if (a[1] == null || b[1] == null) return a[1] == null && b[1] == null;
            return Math.abs(Number(a[1]) - Number(b[1])) < 1e-9;
        },

        /* How many slots, and how much, to keep for tabs not on screen. §4.4's table
           counts the tab on screen too (8 GB: 2, more: 3), so one fewer are kept here.
           The size is an estimate of graphics memory (geometry, search tree, textures). */
        limits(totalRamBytes) {
            const gb = Number(totalRamBytes) / (1024 * MB);
            if (!(gb > 0)) return { slots: 2, bytes: 768 * MB };      // not known yet: the middle row
            if (gb <= 12) return { slots: 1, bytes: 384 * MB };
            if (gb <= 24) return { slots: 2, bytes: 768 * MB };
            return { slots: 2, bytes: 1536 * MB };
        },

        /* Which slots to let go, oldest first, so the rest fit. `entries` oldest first,
           each {id, bytes}. The newest is kept even alone over the size (one model too
           big to keep would otherwise never switch quickly), unless it is more than
           twice the whole budget. */
        plan(entries, limits) {
            const list = Array.isArray(entries) ? entries.slice() : [];
            const maxSlots = Math.max(0, Math.floor(Number(limits && limits.slots) || 0));
            const maxBytes = Math.max(0, Number(limits && limits.bytes) || 0);
            const evict = [];
            let total = list.reduce((sum, e) => sum + (Number(e.bytes) || 0), 0);
            while (list.length && (list.length > maxSlots || (total > maxBytes && list.length > 1))) {
                const gone = list.shift();
                total -= Number(gone.bytes) || 0;
                evict.push(gone.id);
            }
            if (list.length === 1 && (Number(list[0].bytes) || 0) > 2 * maxBytes) evict.push(list.shift().id);
            return evict;
        },
    };

    /* The kept slots, one per tab at most, oldest first. `dispose(slot)` frees one. */
    class SlotCache {
        constructor({ limits, dispose } = {}) {
            this.limits = limits || logic.limits(0);
            this.dispose = typeof dispose === 'function' ? dispose : () => {};
            this.entries = new Map();          // tab id -> {id, key, slot, bytes}, in age order
        }

        /* Keep `slot` for `tab`, as copy `key`. Returns whether it was kept. */
        put(tab, key, slot, bytes) {
            if (!tab || !slot) return false;
            this.drop(tab);
            if (!Array.isArray(key)) { this.free(slot); return false; }
            this.entries.set(tab, { id: tab, key: key.slice(), slot, bytes: Math.max(0, Number(bytes) || 0) });
            this.trim();
            return this.entries.has(tab);
        }

        /* The slot kept for `tab`, left in place (to ask the engine whether it still fits). */
        peek(tab) { return this.entries.get(tab) || null; }

        /* Take `tab`'s slot out to put it back on screen; null if there is none, or it is
           not copy `key` (when a key is given). */
        take(tab, key) {
            const entry = this.entries.get(tab);
            if (!entry) return null;
            if (key !== undefined && !logic.keyMatches(entry.key, key)) return null;
            this.entries.delete(tab);
            return entry.slot;
        }

        /* Let go of `tab`'s slot (closed, or its model changed and the copy is old). */
        drop(tab) {
            const entry = this.entries.get(tab);
            if (!entry) return false;
            this.entries.delete(tab);
            this.free(entry.slot);
            return true;
        }

        /* Every slot (the graphics card was lost, or the window is closing). */
        clear() {
            for (const entry of [...this.entries.values()]) this.free(entry.slot);
            this.entries.clear();
        }

        setLimits(limits) {
            this.limits = limits || this.limits;
            this.trim();
        }

        trim() {
            for (const id of logic.plan([...this.entries.values()], this.limits)) this.drop(id);
        }

        free(slot) {
            try { this.dispose(slot); } catch (e) { console.warn('Freeing a kept model:', e); }
        }

        stats() {
            let bytes = 0;
            for (const e of this.entries.values()) bytes += e.bytes;
            return { count: this.entries.size, bytes, tabs: [...this.entries.keys()] };
        }
    }

    window.meshwrightSlots = { logic, SlotCache };
})();

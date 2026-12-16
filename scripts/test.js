/**
 * `npm test`: the Python tests, then the Node viewport tests.
 *
 * pytest is run with the project's own .venv when there is one, so the tests see
 * the packages install.bat put there whether or not the venv is activated. A bare
 * `pytest` picks up whichever one is first on PATH, which on a machine with a
 * system Python fails with "No module named 'engine'".
 */
const { spawnSync } = require('child_process');
const fs = require('fs');
const path = require('path');

const root = path.join(__dirname, '..');
const venv = [path.join(root, '.venv', 'Scripts', 'python.exe'), path.join(root, '.venv', 'bin', 'python')]
    .find((candidate) => fs.existsSync(candidate));
const python = venv || 'python';

function run(exe, args) {
    const result = spawnSync(exe, args, { cwd: root, stdio: 'inherit' });
    if (result.error) {
        console.error(`[meshwright] could not start ${exe}: ${result.error.message}`);
        process.exit(1);
    }
    if (result.status !== 0) process.exit(result.status || 1);
}

run(python, ['-m', 'pytest', '--cov=engine', '--cov=app', 'tests/']);
run(process.execPath, ['--test', 'tests/test_piece_picking.cjs', 'tests/test_paint_view.cjs',
    'tests/test_resources.cjs', 'tests/test_history_view.cjs', 'tests/test_scale_view.cjs', 'tests/test_tabs_logic.cjs',
    'tests/test_gpu_slots.cjs', 'tests/test_preview_transport.cjs', 'tests/test_restore_notice.cjs',
    'tests/test_filaments_logic.cjs', 'tests/test_cost_logic.cjs',
    'tests/test_flow_logic.cjs', 'tests/test_alert_logic.cjs', 'tests/test_mix_logic.cjs', 'tests/test_pack_brand_logic.cjs',
    'tests/test_weld_logic.cjs', 'tests/test_cut_logic.cjs', 'tests/test_orient_logic.cjs',
    'tests/test_plinth_logic.cjs', 'tests/test_hollow_logic.cjs', 'tests/test_materials_logic.cjs', 'tests/test_splash.cjs',
    'tests/test_my_printers_logic.cjs', 'tests/test_compare_logic.cjs', 'tests/test_link_logic.cjs',
    'tests/test_incoming_logic.cjs', 'tests/test_part_printers_logic.cjs', 'tests/test_figure_split_logic.cjs',
    'tests/test_draw_cuts_logic.cjs', 'tests/test_fit_strip_logic.cjs', 'tests/test_sharp_edges.cjs',
    'tests/test_knowledge_logic.cjs', 'tests/test_filamentfit_logic.cjs']);

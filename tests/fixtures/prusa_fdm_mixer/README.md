# Prusa FDM mixer measurements (test fixtures)

`fitting-set.jsonl` and `holdout-set.jsonl` are copied unchanged from
[prusa3d/prusa-fdm-mixer](https://github.com/prusa3d/prusa-fdm-mixer) at commit
`9db42cab290d4104a3b37eb90b5682c8407bec57` (MIT, see `LICENSE` in this folder).

They are colorimeter measurements of filament mixes printed on a Prusa XL. Meshwright's own
re-implementation of the mixing model (`engine/cmyk/model.py`) is tested against them in
`tests/test_cmyk.py`. They are test data only: Meshwright does not read them at run time, and
no Prusa code is included or run.

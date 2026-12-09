"""
Colour mixing from a few filaments: which colours a printer can make by alternating
layers of the filaments it holds, and how close each of a model's colours can come.

    model.py    the colour a recipe prints as (a re-implementation of the
                prusa-fdm-mixer model, MIT; see docs/LICENSES.md)
    palette.py  every recipe the loaded filaments allow, without look-alikes
    gamut.py    the nearest recipe to each colour asked for, and how far off it is
    plan.py     the recipe for each of a model's colours from the inks loaded
    tools.py    a printer's tools (what each holds, how it changes) and what mixing
                on them costs in tool changes, minutes and purge
    bands.py    the surface cut at the slicer's layer boundaries, each band painted
                with the tool its recipe names for that layer
    export.py   the mixed 3MF: filament k = tool k, the backing, the slicer steps
    card.py     the calibration card: a tile per recipe, its legend and data

Nothing here changes a model; the export writes a copy of it.
"""

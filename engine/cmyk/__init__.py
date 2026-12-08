"""
Colour mixing from a few filaments: which colours a printer can make by alternating
layers of the filaments it holds, and how close each of a model's colours can come.

    model.py    the colour a recipe prints as (a re-implementation of the
                prusa-fdm-mixer model, MIT; see docs/LICENSES.md)
    palette.py  every recipe the loaded filaments allow, without look-alikes
    gamut.py    the nearest recipe to each colour asked for, and how far off it is

Nothing here changes a model or an export; it describes what mixing would print.
"""

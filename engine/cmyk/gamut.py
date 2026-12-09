"""
The nearest recipe to each colour asked for, and whether it is near enough.

Brute force over the palette (a few hundred recipes at most) by DE2000. A colour
whose best recipe is further than OUT_OF_GAMUT away cannot really be mixed from
the loaded filaments: it will print as something visibly different.
"""
import numpy as np

from engine import colour_math as CM

OUT_OF_GAMUT = 6.0


def distances(targets_lab, recipes_lab) -> np.ndarray:
    """DE2000 from every target to every recipe, (targets, recipes)."""
    targets = np.asarray(targets_lab, dtype=np.float64).reshape(-1, 3)
    recipes = np.asarray(recipes_lab, dtype=np.float64).reshape(-1, 3)
    if not len(recipes):
        raise ValueError("There are no recipes to choose from.")
    return CM.delta_e2000(targets[:, None, :], recipes[None, :, :]).reshape(len(targets), len(recipes))


def nearest(targets_lab, recipes_lab):
    """For each target, (index of the nearest recipe, its DE2000), as two arrays."""
    targets = np.asarray(targets_lab, dtype=np.float64).reshape(-1, 3)
    recipes = np.asarray(recipes_lab, dtype=np.float64).reshape(-1, 3)
    if not len(recipes):
        raise ValueError("There are no recipes to choose from.")
    if not len(targets):
        return np.zeros(0, dtype=np.int64), np.zeros(0)
    de = CM.delta_e2000(targets[:, None, :], recipes[None, :, :])
    best = np.argmin(de, axis=1)
    return best, de[np.arange(len(targets)), best]

"""
The viewport renders on demand, not continuously — so anything that changes what is
on screen has to ask for a frame.

This is a structural check on ui/js/viewer.js rather than a behavioural test: there
is no JS runtime in this suite, and standing one up to assert a boolean flips is more
machinery than the invariant is worth. What it does catch is the failure that
actually happened — a method that mutates the scene, a material, the camera or a
light, and forgets to call requestRender(), leaving a panel control looking dead
until the user happens to orbit and orbit damping produces a frame by accident.
"""
import re
from pathlib import Path

import pytest

VIEWER = Path(__file__).resolve().parents[1] / "ui" / "js" / "viewer.js"

# Touching any of these changes what the next frame would look like.
MUTATES = re.compile(
    r"this\.(?:scene|mesh|wire|edgeLines|modelGroup|grid|camera|key|fill|renderer|"
    r"materials|highlightGroup|gizmo|displaceMm)\b\s*[.=]"
    r"|\.material\s*=|\.visible\s*=|needsUpdate\s*=|\.position\.(?:set|copy)\(",
)
INVALIDATES = re.compile(r"requestRender\(\)|needsRender\s*=\s*true")

# Methods that legitimately touch those without needing a frame of their own.
EXEMPT = {
    "constructor",   # init() sets needsRender directly
    "init",
    "animate",       # this is the thing that renders
    "requestRender",
    "drawCompass",   # only ever called from animate(), after the render
    "toViewer",      # pure read
    "modelMatrix",   # pure read
    "worldSphere",   # pure read
    "hasHeightMap",  # pure read
    "initPiecePicking",  # registers input handlers; showShells invalidates after selection
    "pieceAt",       # ray query; updating world matrices does not change the scene
    "updateLight",   # helper; every caller invalidates, and it does too
    "piecesInBox",   # ray-free screen query; updating world matrices changes no pixel
    "verticesOfPieces",  # pure read: walks the index buffer, changes nothing
    "centreOfPieces",    # pure read: measures the chosen pieces
    "pickTree",          # builds the search tree used by picks; nothing drawn changes
    "dropPickTree",      # forgets that tree; every caller has moved vertices and invalidates
    "piecesInBoxByTree", # piecesInBox answered through the tree: a query, like its caller
    "initBrush",         # registers input handlers; every brush method they call invalidates
    "hitAt",             # ray query shared by pieceAt and the brush; changes nothing drawn
    "toModel",           # pure read: a world point in model coordinates
    "modelSize",         # pure read: the size of the box round the model
    "brushHitAt",        # ray query for the brush, as hitAt
    "hitsAt",            # every hit of that ray, as hitAt
    "surfaceOf",         # a hit as a point and the way it faces; changes nothing drawn
    "carryPickTree",     # hands the old search tree to identical new geometry; nothing drawn changes
    "captureSamples",    # pure read: points of the model, for framing a picture
    "initCutDrag",       # registers input handlers; every cut-plane method they call invalidates
    "cutPlaneAt",        # ray query for the cut plane, as hitAt
    "cutScreenAxis",     # projects two points to the screen; changes nothing drawn
    "initDrawnCuts",     # registers input handlers; every drawn-cut method they call invalidates
    "drawnPixel",        # measures: how long a pixel is at a point of the model
    "drawnWorld",        # pure read: a model point in the scene
    "drawnScreen",       # pure read: a model point on the screen
    "drawnFacePoint",    # ray query in a plane, as cutPlaneAt
    "lookAlong",         # pure read: from the camera to a model point
    "lookAhead",         # pure read: the way the camera faces
    "levelPoint",        # pure read: the pointer, level with a point
    "drawnSeen",         # ray query: whether the model hides a point of a drawn loop
}


def _methods():
    """(name, body) for every class method in viewer.js, in source order."""
    source = VIEWER.read_text(encoding="utf-8")
    starts = [(m.start(), m.group(1))
              for m in re.finditer(r"^    ([A-Za-z_]\w*)\s*\(", source, re.MULTILINE)]
    assert starts, "no class methods found — has viewer.js been restructured?"
    for i, (pos, name) in enumerate(starts):
        end = starts[i + 1][0] if i + 1 < len(starts) else len(source)
        yield name, source[pos:end]


SCENE_MUTATORS = [(n, b) for n, b in _methods() if n not in EXEMPT and MUTATES.search(b)]


def test_the_scan_found_something_to_check():
    """Guards against the regex silently matching nothing after a refactor."""
    assert len(SCENE_MUTATORS) >= 12, [n for n, _ in SCENE_MUTATORS]


@pytest.mark.parametrize("name,body", SCENE_MUTATORS, ids=[n for n, _ in SCENE_MUTATORS])
def test_scene_mutators_request_a_frame(name, body):
    assert INVALIDATES.search(body), (
        f"ModelViewer.{name}() changes the scene but never calls requestRender(), "
        f"so its effect will not appear until something else triggers a frame."
    )


def test_the_render_loop_is_still_demand_driven():
    """A continuous loop burns CPU and GPU on an idle desktop app."""
    source = VIEWER.read_text(encoding="utf-8")
    animate = source[source.index("    animate("):source.index("    requestRender(")]
    assert "requestAnimationFrame" in animate
    assert re.search(r"if\s*\(.*needsRender.*\)\s*\{", animate), \
        "animate() renders unconditionally again"


def test_controls_invalidate_on_change():
    """Orbiting has to produce frames, and that comes from the controls' own event."""
    source = VIEWER.read_text(encoding="utf-8")
    assert re.search(r"controls\.addEventListener\(\s*'change'", source)


def test_async_texture_loads_invalidate():
    """
    Textures arrive after the frame that requested them. Without a callback the
    model sits untextured until the user moves the camera.
    """
    source = VIEWER.read_text(encoding="utf-8")
    loader = source[source.index("applyPBRTextures("):]
    assert re.search(r"loader\.load\([^)]*,\s*\(\)\s*=>", loader), \
        "TextureLoader.load() has no onLoad callback to request a frame"

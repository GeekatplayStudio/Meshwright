/* Meshwright viewport — Geekatplay Studio */
/* global t */   // i18n.js: the window's words in the language in use

/* Every surface, line and light colour in this file was chosen by eye under
   Three.js r128, which used a hex value as-is and only converted on output. Since
   r152, Three.js reads a hex value as sRGB and converts it to linear first, which
   draws each of them noticeably darker. Marking them linear keeps the viewport
   looking the way it was tuned. The background is the exception — it is matched
   to the page's own #111315 and stays plain sRGB. */
function linear(hex) {
    return new THREE.Color().setHex(hex, THREE.LinearSRGBColorSpace);
}

/* The mesh lines' colours, as the person picks them. Grey is the colour they always had,
   tuned by eye like the rest. The others are drawn as the swatch shows them (no tone
   mapping) and a little stronger, since they are picked when grey is hard to see. */
const WIRE_LOOKS = {
    white: { colour: () => new THREE.Color(0xffffff), opacity: 0.6, toneMapped: false },
    grey: { colour: () => linear(0x6b7280), opacity: 0.35, toneMapped: true },
    black: { colour: () => new THREE.Color(0x000000), opacity: 0.6, toneMapped: false },
    red: { colour: () => new THREE.Color(0xff2d2d), opacity: 0.6, toneMapped: false },
    green: { colour: () => new THREE.Color(0x2ee65c), opacity: 0.6, toneMapped: false },
};
/* A colour's name as kept from an earlier run: anything unknown is grey. */
function wireColourName(kept) {
    return typeof kept === 'string' && Object.prototype.hasOwnProperty.call(WIRE_LOOKS, kept) ? kept : 'grey';
}
/* The same colour for the page's swatch. */
function wireSwatch(name) {
    return `#${WIRE_LOOKS[wireColourName(name)].colour().getHexString()}`;
}

/* Model pack mesh pictures: the model and its edge lines (sRGB). */
const MESH_BODY = 0x4a4f57, MESH_LINE = 0xe8ebf0;
/* How far the lines go from the model's grey towards white, from how many pixels each
   triangle covers: full on a coarse mesh, faint where triangles are a few pixels across,
   so a dense mesh reads as a fine net and not a white sheet. */
function meshLineStrength(pixelsEach) {
    return Math.max(0.1, Math.min(0.75, 0.75 * (pixelsEach / 60) ** 0.6));
}

/* Every triangle's edges as line segments over the model's own points: an index only,
   with no copy of the points and no search for shared edges. THREE.WireframeGeometry
   does both, through a text key per edge: at two million triangles that is some eight
   seconds with the window frozen and over a gigabyte of memory. A shared edge is drawn
   twice here; the lines are opaque, so the picture is the same. */
function meshLineGeometry(geometry) {
    if (!geometry.index) return new THREE.WireframeGeometry(geometry);
    const tri = geometry.index.array, count = geometry.index.count;
    const position = geometry.attributes.position;
    const pairs = new (position.count > 65535 ? Uint32Array : Uint16Array)(count * 2);
    for (let i = 0, j = 0; i + 2 < count; i += 3) {
        const a = tri[i], b = tri[i + 1], c = tri[i + 2];
        pairs[j++] = a; pairs[j++] = b; pairs[j++] = b; pairs[j++] = c; pairs[j++] = c; pairs[j++] = a;
    }
    const lines = new THREE.BufferGeometry();
    lines.setAttribute('position', position);
    lines.setIndex(new THREE.BufferAttribute(pairs, 1));
    lines.userData.sharedPosition = true;
    return lines;
}

/* The Printed (Layers) view: the paint material, with each mixed colour drawn as it
   prints. The vertex colour is the mix's predicted colour (the Printed colours view);
   over it, the filaments at the fragment's height, averaged over the pixel, fading
   into the predicted colour once a whole repeat is under a pixel or two (mix.js
   printedWeight, mirrored here line for line), so zooming in shows the real layers and
   a far or tiny model never shows moire. A viewing distance, when one is chosen, fades
   them as the eye would from there; 0 leaves it to the zoom. Ways (mix.js printedInkAt):
   - cycle (layer bands, engine/cmyk/bands.py): layer k prints pattern[k % len];
   - sublayers (Bambu Studio mixed filaments): the first layer prints `first`; from the
     second up each layer is split into the recipe's shares, bottom to top.
   Bands come from a small float texture, one row per filament slot: texel 0 = [length
   (0: no bands, show the predicted colour), 1 for sublayers, the thinnest stripe in
   layers, one repeat in layers] (mix.js printedShape); texels 1..length = the colours
   in linear light, alpha the top of that sublayer (the shares added up from the
   bottom; 1 in a cycle); the last texel = the first layer's colour (sublayers). The
   slot is the paint's own per-vertex slot array, handed to the GPU as a 1-wide
   attribute without a copy. Heights are object space: the geometry is turned Z-up to
   Y-up and stands on y = 0 (loadGeometry).
   - dither (dithered patches, engine/cmyk/dither.py; head g = 2): each cell, a layer
     tall and printedCellWall long on a wall, printedCellTop square on a top (a face
     whose normal is within about 45 degrees of up), takes pattern[floor(t * len)],
     t the cell's dither number (mix.js ditherInkAt, the same steps). The cells are
     counted from the model's lowest corner as the 3MF has it: engine x is viewer x
     from printedMinX, engine y is viewer -z, so from printedMaxZ down. */
const PRINTED_BANDS = 10;                      // mix.js MAX_BANDS: longest repeat held
const PRINTED_WIDTH = PRINTED_BANDS + 2;       // the head, the bands, the first layer
const PRINTED_FIRST_TEXEL = PRINTED_BANDS + 1;
const PRINTED_ROWS = 256;                      // one row per filament slot (a byte)
const PRINTED_CACHE_KEY = 'meshwright-printed-4';
const PRINTED_GROOVE = 0.18;                    // mix.js PRINTED_GROOVE: how dark a layer line is
const PRINTED_VERTEX_HEAD = `
attribute float paintSlot;
flat varying float vPrintedSlot;
varying vec3 vPrintedPos;
`;
const PRINTED_VERTEX_BODY = `
vPrintedSlot = paintSlot;
vPrintedPos = position;
`;
const PRINTED_FRAGMENT_HEAD = `
uniform sampler2D printedBands;
uniform float printedLayer;
uniform float printedFirst;
uniform float printedUnit;
uniform float printedDistance;
uniform float printedSeeCpd;
uniform float printedGoneCpd;
uniform float printedAaFrom;
uniform float printedAaTo;
uniform float printedCellWall;
uniform float printedCellTop;
uniform float printedTopNz;
uniform float printedMinX;
uniform float printedMaxZ;
uniform float printedGroove;
flat varying float vPrintedSlot;
varying vec3 vPrintedPos;
// One layer of a sublayer mix summed from its bottom up to f (0..1 of the layer): each
// sublayer's colour times how much of it lies below f. The sides of the sublayers start
// at o and take s of the layer (mix.js printedTread: a slope's step shows the last
// sublayer on top, or the first underneath); the first band starts at 0, the last
// ends at 1.
vec3 printedLayerSum(int row, int len, float o, float s, float f) {
    vec3 sum = vec3(0.0);
    float lo = 0.0;
    for (int i = 1; i <= ${PRINTED_BANDS}; i++) {
        if (i > len) break;
        vec4 part = texelFetch(printedBands, ivec2(i, row), 0);
        float hi = i == len ? 1.0 : o + s * part.a;
        sum += part.rgb * clamp(f - lo, 0.0, max(hi - lo, 0.0));
        lo = hi;
    }
    return sum;
}
// The same over x layers from a layer's bottom (x below 0 runs on downwards); whole
// is one whole layer's sum, worked out once.
vec3 printedSubSum(int row, int len, float o, float s, vec3 whole, float x) {
    float k = floor(x);
    return k * whole + printedLayerSum(row, len, o, s, x - k);
}
// From the bed up to layer coordinate x: the first layer in one filament, then sublayers.
vec3 printedFromBed(int row, int len, float o, float s, vec3 whole, vec3 first, float x) {
    return first * min(x, 1.0) + (x > 1.0 ? printedSubSum(row, len, o, s, whole, x - 1.0) : vec3(0.0));
}
// A cycle of whole layers summed from the start of a repeat up to x layers (x below 0
// runs on downwards).
vec3 printedCycleSum(int row, int len, float x) {
    float n = float(len);
    float reps = floor(x / n);
    float r = x - reps * n;
    vec3 whole = vec3(0.0), part = vec3(0.0);
    for (int i = 0; i < ${PRINTED_BANDS}; i++) {
        if (i >= len) break;
        vec3 c = texelFetch(printedBands, ivec2(1 + i, row), 0).rgb;
        whole += c;
        part += c * clamp(r - float(i), 0.0, 1.0);
    }
    return reps * whole + part;
}
`;
// The layer coordinate, the face's normal and their screen derivatives are worked out
// before any branch, so dFdx and fwidth always see their neighbours in the same 2 x 2
// block. The dither steps are mix.js DITHER_STEPS and TOP_LAYER_STEP.
//
// Layer bands and sublayers are drawn as the print is: each pixel takes the filaments
// over the heights it covers, averaged (the box of fwidth around it), so zooming in
// shows every layer and sublayer sharp, and zooming out blends them with no shimmer.
// Once a whole repeat is under a pixel or two, it fades into the mix's predicted colour
// (the Printed colours view). A slope is a stair of layers (mix.js printedTread): from
// straight on, the tops of the steps (an up-facing slope) or their undersides (a
// down-facing one) take up^2 of each layer's span and show the sublayer printed last
// or first; a flat top is all step. A faint line marks each layer, as a real print's
// beads do, where it is big enough to draw.
const PRINTED_FRAGMENT_BODY = `
{
    int printedRow = int(vPrintedSlot + 0.5);
    vec4 printedHead = texelFetch(printedBands, ivec2(0, printedRow), 0);
    float printedLen = printedHead.r;
    float printedZ = max(vPrintedPos.y * printedUnit, 0.0);
    float printedU = printedZ < printedFirst ? printedZ / printedFirst
        : 1.0 + (printedZ - printedFirst) / printedLayer;
    float printedDu = fwidth(printedU);
    float printedX = (vPrintedPos.x - printedMinX) * printedUnit;
    float printedY = (printedMaxZ - vPrintedPos.z) * printedUnit;
    float printedDxy = max(fwidth(printedX), fwidth(printedY));
    vec3 printedNormal = cross(dFdx(vPrintedPos), dFdy(vPrintedPos));
    float printedNormalLen = max(length(printedNormal), 1e-20);
    bool printedTop = abs(printedNormal.y) >= printedTopNz * printedNormalLen;
    float printedUp = (gl_FrontFacing ? 1.0 : -1.0) * printedNormal.y / printedNormalLen;
    float printedTread = clamp(printedUp * printedUp, 0.0, 1.0);
    if (printedLen > 0.5 && printedHead.g > 1.5) {
        float printedCell = printedTop ? printedCellTop : printedCellWall;
        float printedIx = floor(printedX / printedCell + 1e-4);
        float printedIy = floor(printedY / printedCell + 1e-4);
        // As the engine: a face on a layer boundary takes the layer above.
        float printedKd = floor(printedU + 1e-4);
        // A wall running x against y (engine nx * ny > 0; engine y is viewer -z) is
        // counted along ix - iy, as dither.opposed: ix + iy stands still along it.
        bool printedOpposed = -printedNormal.x * printedNormal.z
            > 0.05 * (printedNormal.x * printedNormal.x + printedNormal.z * printedNormal.z);
        float printedAlong = printedOpposed ? printedIx - printedIy : printedIx + printedIy;
        float printedT = printedTop
            ? fract(0.5 + printedIx * 0.6180339887498949 + printedIy * 0.41421356237309515 + printedKd * 0.5698402909980532)
            : fract(0.5 + printedAlong * 0.6180339887498949 + printedKd * 0.41421356237309515);
        int printedAt = min(int(floor(printedT * printedLen)), int(printedLen + 0.5) - 1);
        vec3 printedInk = texelFetch(printedBands, ivec2(1 + printedAt, printedRow), 0).rgb;
        float printedWeight = 1.0;
        if (printedLen > 1.5) {
            float printedCpd = printedDistance * 0.017453292519943295 / (2.0 * printedCell);
            float printedSee = 1.0 - smoothstep(printedSeeCpd, printedGoneCpd, printedCpd);
            float printedSharp = 1.0 - smoothstep(printedAaFrom, printedAaTo, max(printedDxy / printedCell, printedDu));
            printedWeight = printedSee * printedSharp;
        }
        diffuseColor.rgb = mix(diffuseColor.rgb, diffuse * printedInk, printedWeight);
    } else if (printedLen > 0.5) {
        int printedN = int(printedLen + 0.5);
        bool printedSub = printedHead.g > 0.5;
        float printedPeriod = max(printedHead.a, 1e-4);
        // Far off, the sides blend into the predicted colour; with sublayers the steps
        // stay the filament on top (or underneath), so a flat top is that filament.
        vec3 printedFar = diffuseColor.rgb;
        if (printedSub) {
            vec3 printedCap = texelFetch(printedBands, ivec2(printedUp < 0.0 ? 1 : printedN, printedRow), 0).rgb;
            printedFar = mix(printedFar, diffuse * printedCap, printedTread);
        }
        // Seen from a chosen distance (0: as you zoom, never): the repeat along the
        // surface is longer on a slope, by 1 / cos of its tilt from upright.
        float printedCos = sqrt(max(1.0 - printedTread, 0.0025));
        float printedCpd = printedDistance * 0.017453292519943295 * printedCos / (printedPeriod * printedLayer);
        float printedSee = 1.0 - smoothstep(printedSeeCpd, printedGoneCpd, printedCpd);
        float printedSharp = 1.0 - smoothstep(printedAaFrom, printedAaTo, printedDu / printedPeriod);
        float printedWeight = printedLen > 1.5 ? printedSee * printedSharp : 1.0;
        if (printedWeight <= 0.0) {
            diffuseColor.rgb = printedFar;
        } else {
            // The pixel's footprint in layers, held to two repeats (wider, it is all
            // fade) and to a thousandth of a layer. It is centred a little into the
            // solid behind the face, so a flat top on a layer boundary is the layer
            // under it and an underside the layer over it, as they print. The window
            // is placed from the layer (or repeat) it starts in, so a tall model keeps
            // its precision.
            float printedW = clamp(printedDu, 1e-3, 2.0 * printedPeriod);
            float printedMid = printedU - 0.5 * printedW * printedUp;
            vec3 printedInk;
            if (printedSub) {
                float printedO = printedUp < 0.0 ? printedTread : 0.0;
                float printedS = 1.0 - printedTread;
                vec3 printedWhole = printedLayerSum(printedRow, printedN, printedO, printedS, 1.0);
                if (printedMid - 0.5 * printedW >= 1.0) {
                    float printedR = printedMid - floor(printedMid);
                    printedInk = (printedSubSum(printedRow, printedN, printedO, printedS, printedWhole, printedR + 0.5 * printedW)
                        - printedSubSum(printedRow, printedN, printedO, printedS, printedWhole, printedR - 0.5 * printedW))
                        / printedW;
                } else {
                    vec3 printedFirstInk = texelFetch(printedBands, ivec2(${PRINTED_FIRST_TEXEL}, printedRow), 0).rgb;
                    printedInk = (printedFromBed(printedRow, printedN, printedO, printedS, printedWhole, printedFirstInk,
                            printedMid + 0.5 * printedW)
                        - printedFromBed(printedRow, printedN, printedO, printedS, printedWhole, printedFirstInk,
                            printedMid - 0.5 * printedW)) / printedW;
                }
            } else {
                float printedR = printedMid - floor(printedMid / printedLen) * printedLen;
                printedInk = (printedCycleSum(printedRow, printedN, printedR + 0.5 * printedW)
                    - printedCycleSum(printedRow, printedN, printedR - 0.5 * printedW)) / printedW;
            }
            // A faint line between layers, where it is big enough to draw and to see.
            float printedLineCpd = printedDistance * 0.017453292519943295 * printedCos / printedLayer;
            float printedEdge = abs(printedU - floor(printedU + 0.5));
            float printedLine = printedGroove * (1.0 - printedTread)
                * (1.0 - smoothstep(0.0, 0.15, printedEdge))
                * (1.0 - smoothstep(0.08, 0.25, printedDu))
                * (1.0 - smoothstep(printedSeeCpd, printedGoneCpd, printedLineCpd));
            diffuseColor.rgb = mix(printedFar, diffuse * printedInk * (1.0 - printedLine), printedWeight);
        }
    }
}
`;

/* The overhang view (showOverhangs, stand.js): engine/overhang.py's rule, drawn per
   pixel. A face facing down and flatter than the threshold from level is an overhang;
   up to OVERHANG_NEAR_DEG steeper than that it is close to the limit; a face lying on
   the plate (facing straight down, within OVERHANG_PLATE_MM of the lowest point, or a
   share of the model's size) is held by the plate. The face's own normal comes from
   the slope of its world position across the screen (cross of dFdx and dFdy points at
   the camera; gl_FrontFacing turns it to the face's outside, its winding), so a flat
   face is one colour edge to edge, a decimated view copy needs no per-face array, and
   a turn shows the moment it happens. World up is +Y: the engine's +Z (loadGeometry). */
const OVERHANG_NEAR_DEG = 10;                  // this much steeper than the limit: a softer tint
const OVERHANG_PLATE_MM = 0.2;                 // engine/overhang.py ON_PLATE_MM (no printer)
const OVERHANG_PLATE_SHARE = 1e-4;             // engine/overhang.py ON_PLATE_SHARE
const OVERHANG_FLAT_COS = 0.98;                // engine/overhang.py FLAT_COS: facing straight down
const OVERHANG_CACHE_KEY = 'meshwright-overhang-1';
const OVERHANG_VERTEX_HEAD = `
varying vec3 vOverhangWorld;
`;
const OVERHANG_VERTEX_BODY = `
vOverhangWorld = (modelMatrix * vec4(transformed, 1.0)).xyz;
`;
const OVERHANG_FRAGMENT_HEAD = `
uniform float overhangLimit;
uniform float overhangNear;
uniform float overhangFlat;
uniform float overhangFloor;
uniform float overhangTol;
uniform vec3 overhangPlain;
uniform vec3 overhangSoft;
uniform vec3 overhangSteep;
uniform vec3 overhangFlatInk;
varying vec3 vOverhangWorld;
`;
const OVERHANG_FRAGMENT_BODY = `
{
    vec3 overhangFace = cross(dFdx(vOverhangWorld), dFdy(vOverhangWorld));
    float overhangLen = length(overhangFace);
    float overhangUp = overhangLen > 0.0 ? (gl_FrontFacing ? 1.0 : -1.0) * overhangFace.y / overhangLen : 0.0;
    bool overhangOnPlate = overhangUp < -overhangFlat && vOverhangWorld.y <= overhangFloor + overhangTol;
    vec3 overhangInk = overhangPlain;
    // A face exactly at the limit counts as an overhang in the engine (EDGE); the normal
    // built here from screen derivatives is a little noisy, so a 45 degree chamfer would
    // speckle. A small bias puts ties solidly on the engine's side.
    if (!overhangOnPlate && overhangUp < -overhangLimit + 2e-3) {
        float overhangT = clamp((-overhangUp - overhangLimit) / max(1.0 - overhangLimit, 1e-4), 0.0, 1.0);
        overhangInk = mix(overhangSteep, overhangFlatInk, overhangT);
    } else if (!overhangOnPlate && overhangUp < -overhangNear) {
        overhangInk = overhangSoft;
    }
    diffuseColor.rgb = overhangInk;
}
`;

/* r155 made lights physically based: a light of intensity 1 now gives 1/π of
   what it did, so every intensity this file sets (including the Power slider's)
   is scaled back up to look as it was tuned. */
const LIGHT_SCALE = Math.PI;

class ModelViewer {
    constructor(containerId) {
        this.container = document.getElementById(containerId);
        this.mesh = null;
        this.wire = null;
        this.edgeLines = null;
        this.mode = 'shaded';
        this.showWire = false;
        this.wireColour = 'grey';
        this.showEdges = true;
        this.lightAz = 45;
        this.lightEl = 55;
        this.lightDist = 300;
        // Filament paint: one slot number per display vertex (from the engine), the
        // colour each slot stands for, and whether the paint view is wanted.
        this.paintSlots = null;
        this.paintColours = null;
        this.paintKey = '';
        this.paintMode = false;
        // The Printed view over the paint (showPrinted), or null; its material, texture
        // and uniforms are made the first time it is asked for.
        this.printed = null;
        this.printedLook = null;
        // The overhang view (showOverhangs), or null; its material is made the first
        // time it is asked for. The islands' dots, while there are some to show.
        this.overhang = null;
        this.overhangLook = null;
        this.overhangIslands = null;
        this.init();
    }

    init() {
        this.scene = new THREE.Scene();
        this.scene.background = new THREE.Color(0x111315);

        const w = this.container.clientWidth || 800;
        const h = this.container.clientHeight || 600;
        this.camera = new THREE.PerspectiveCamera(40, w / h, 0.1, 20000);
        this.camera.position.set(150, 120, 200);

        try {
            this.renderer = new THREE.WebGLRenderer({ antialias: true });
        } catch (e) {
            this.showNoWebGL();
            throw e;
        }
        this.renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
        this.renderer.setSize(w, h);
        this.renderer.outputColorSpace = THREE.SRGBColorSpace;
        this.renderer.toneMapping = THREE.ACESFilmicToneMapping;
        this.renderer.toneMappingExposure = 1.0;
        this.container.appendChild(this.renderer.domElement);

        this.controls = new THREE.OrbitControls(this.camera, this.renderer.domElement);
        this.controls.enableDamping = true;
        this.controls.dampingFactor = 0.08;
        this.needsRender = true;
        this.controls.addEventListener('change', () => { this.needsRender = true; this.turnDrawnHandles(); });
        // First of the capture-phase listeners: a press that takes the cut plane must
        // not also reach piece picking, so it is stopped before the others hear it.
        this.initCutDrag();
        this.initDrawnCuts();   // the same, for the handles of a drawn cut
        this.initPiecePicking();
        this.initBrush();       // after piece picking: both listen in the capture phase

        this.scene.add(new THREE.HemisphereLight(linear(0xdfe6f0), linear(0x2a2420), 0.55 * LIGHT_SCALE));
        this.key = new THREE.DirectionalLight(linear(0xfff4e0), 1.2 * LIGHT_SCALE);
        this.scene.add(this.key);
        this.fill = new THREE.DirectionalLight(linear(0x9fb8d8), 0.35 * LIGHT_SCALE);
        this.fill.position.set(-200, 80, -150);
        this.scene.add(this.fill);
        this.updateLight();

        this.grid = ModelViewer.makeGrid(256, 16);
        this.scene.add(this.grid);

        this.materials = {
            shaded: new THREE.MeshStandardMaterial({ color: linear(0xb9bec6), roughness: 0.55, metalness: 0.05, side: THREE.DoubleSide }),
            clay: new THREE.MeshStandardMaterial({ color: linear(0xd8b98a), roughness: 0.9, metalness: 0.0, side: THREE.DoubleSide }),
            normals: new THREE.MeshNormalMaterial({ side: THREE.DoubleSide }),
            xray: new THREE.MeshBasicMaterial({ color: linear(0x9fc4ff), transparent: true, opacity: 0.18, side: THREE.DoubleSide, depthWrite: false }),
            shells: new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.92, metalness: 0.0, side: THREE.DoubleSide }),
            // Filament colours: plastic, a little glossier than the piece overlay.
            paint: new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.6, metalness: 0.0, side: THREE.DoubleSide }),
            pbr: new THREE.MeshStandardMaterial({ color: 0xffffff, roughness: 0.5, metalness: 0.05, side: THREE.DoubleSide }),
            albedo: new THREE.MeshBasicMaterial({ color: 0xffffff, side: THREE.DoubleSide }),
            normal_map: new THREE.MeshBasicMaterial({ color: 0xffffff, side: THREE.DoubleSide }),
            roughness_map: new THREE.MeshBasicMaterial({ color: 0xffffff, side: THREE.DoubleSide }),
            metallic_map: new THREE.MeshBasicMaterial({ color: 0xffffff, side: THREE.DoubleSide }),
            ao_map: new THREE.MeshBasicMaterial({ color: 0xffffff, side: THREE.DoubleSide }),
            height_map: new THREE.MeshBasicMaterial({ color: 0xffffff, side: THREE.DoubleSide }),
        };
        this.textureData = null;
        this.displaceMm = 0;

        new ResizeObserver(() => this.resize()).observe(this.container);
        this.watchContext();
        this.animate();
    }

    /* A weak or busy graphics card can take the 3D view's drawing surface back
       (WebGL "context lost": a driver reset, too much graphics memory in use, the
       computer waking from sleep). preventDefault() asks for it to be given back;
       when it is, everything kept on the card is gone, so whoever keeps models there
       (tabs.js) lets go of them and draws the model on screen afresh. */
    watchContext() {
        const canvas = this.renderer.domElement;
        this.contextLost = false;
        canvas.addEventListener('webglcontextlost', e => {
            e.preventDefault();
            this.contextLost = true;
            if (typeof this.onContextLost === 'function') this.onContextLost();
        });
        canvas.addEventListener('webglcontextrestored', () => {
            this.contextLost = false;
            this.needsRender = true;
            if (typeof this.onContextRestored === 'function') this.onContextRestored();
        });
    }

    /* Three.js has needed WebGL 2 since r163. Without it the viewport would just be
       an empty dark box, so say what is wrong and what fixes it. */
    showNoWebGL() {
        const note = document.createElement('div');
        note.style.cssText = 'display:flex;align-items:center;justify-content:center;height:100%;box-sizing:border-box;' +
            'padding:24px;text-align:center;color:#e6e8eb;font:14px/1.5 sans-serif;';
        note.textContent = t('viewer.no_webgl');
        this.container.appendChild(note);
    }

    /* The grid's line colours are tuned like everything else here; see linear(). */
    static makeGrid(size, divisions) {
        return new THREE.GridHelper(size, divisions, linear(0x3a3f47), linear(0x22262b));
    }

    animate() {
        // Idle (a batch fix is working in another process and a cover hides the view):
        // no frames and no frame callbacks at all. setIdle(false) starts the loop again.
        if (this.idle) { this.looping = false; return; }
        this.looping = true;
        requestAnimationFrame(() => this.animate());
        // While pictures are being taken the canvas is the camera's film: drawing the
        // ordinary view into it between shots would only flash a stretched frame.
        if (this.capture) return;
        const moved = this.controls ? this.controls.update() : false;
        if (moved || this.needsRender) {
            this.renderer.render(this.scene, this.camera);
            if (this.compassCtx) this.drawCompass(this.compassCtx, 72);
            this.needsRender = false;
        }
    }

    /* Ask for one more frame.
       The viewport renders on demand rather than continuously, so anything that
       changes what is on screen has to say so. Every method below that touches the
       scene, a material, the camera or a light calls this before it returns —
       including the ones whose change would happen to be picked up by orbit
       damping, because relying on that makes a control work only when the mouse
       happens to be moving. tests/test_viewport_invalidation.py holds the line. */
    requestRender() {
        this.needsRender = true;
    }

    /* Stop drawing altogether while something else has the machine's attention, and
       start again afterwards. The model, the camera and every setting stay as they
       are; anything asked for meanwhile is drawn in the first frame back. */
    setIdle(on) {
        this.idle = !!on;
        if (this.idle) return;
        this.requestRender();
        if (!this.looping) this.animate();
    }

    resize() {
        const w = this.container.clientWidth, h = this.container.clientHeight;
        if (!w || !h) return;
        this.camera.aspect = w / h;
        this.camera.updateProjectionMatrix();
        this.renderer.setSize(w, h);
        this.sizeDrawnHandles();
        this.requestRender();
    }

    /* Load indexed geometry: Float32 vertices, Uint32 faces, Uint32 boundary edge pairs.

       `options.keepView` leaves the camera where it is instead of framing the model
       afresh: `true` always, `'same-shape'` only when the new geometry fills exactly
       the box the old one did (an undo that changed only the paint). A brush stroke
       sends the whole geometry back — colour boundaries split vertices — and a view
       that jumped home after every stroke would make painting impossible.

       `options.paintOnly` says the faces are the ones already on screen, in the same
       order and place, with only the paint changed. The search tree built for the old
       geometry then still describes the new one and is carried over, rather than
       costing a second or two to rebuild on the first touch after every stroke. */
    loadGeometry(preview, shellFaceCounts, options) {
        const opts = options || {};
        // Which copy of the model this is (the engine's gpu_key, [state id, detail]),
        // and the detail it was drawn at: a tab left keeps it on the graphics card
        // under that key (detachModel). Unknown key: never reused.
        this.drawn = { key: Array.isArray(opts.gpuKey) ? opts.gpuKey.slice() : null, detail: opts.detail || null };
        const before = this.mesh ? { geometry: this.mesh.geometry, tree: this.mesh.geometry.boundsTree || null } : null;
        const beforeBox = this.shapeBox || null;
        this.requestRender();
        this.clear();
        if (!preview.uvs) {
            this.clearTextures();
        }
        // ArrayBuffers (decoded base64), or typed arrays already viewing the binary
        // transport's body (preview_transport.js), which are used as they are.
        const typed = (Type, x) => (x instanceof Type ? x : new Type(x));
        const verts = typed(Float32Array, preview.vertices);
        const faces = typed(Uint32Array, preview.faces);
        const bEdges = typed(Uint32Array, preview.boundary_edges);
        const lit = ModelViewer.creased(verts, faces);

        const geometry = new THREE.BufferGeometry();
        geometry.setAttribute('position', new THREE.BufferAttribute(ModelViewer.grown(verts, lit.from, 3), 3));
        geometry.setAttribute('normal', new THREE.BufferAttribute(lit.normals, 3));
        geometry.setIndex(new THREE.BufferAttribute(lit.faces, 1));
        // Z-up model -> Y-up viewer
        geometry.rotateX(-Math.PI / 2);
        geometry.computeBoundingBox();
        const bb = geometry.boundingBox;
        this.shapeBox = bb.clone();
        const center = new THREE.Vector3();
        bb.getCenter(center);
        // Capture the offset first: translate() recomputes boundingBox in place.
        this.modelOffset = new THREE.Vector3(-center.x, -bb.min.y, -center.z);
        geometry.translate(this.modelOffset.x, this.modelOffset.y, this.modelOffset.z);
        geometry.computeBoundingSphere();

        if (preview.uvs) {
            // A typed array may view part of a larger body: taken as it is, never by its .buffer.
            const uvs = preview.uvs instanceof Float32Array ? preview.uvs
                : (preview.uvs instanceof ArrayBuffer || ArrayBuffer.isView(preview.uvs))
                    ? new Float32Array(preview.uvs.buffer || preview.uvs)
                    : new Float32Array(Uint8Array.from(atob(preview.uvs), c => c.charCodeAt(0)).buffer);
            // Since r151 the AO map reads the same 'uv' channel as every other map
            // (texture.channel 0), so the 'uv2' copy r128 needed is gone.
            geometry.setAttribute('uv', new THREE.BufferAttribute(ModelViewer.grown(uvs, lit.from, 2), 2));
        }

        // The filament of each display vertex, when the model has been painted. A
        // new geometry never carries the old one's colours: the slots come with
        // this preview or not at all.
        const slots = preview.paint_slots;
        this.paintSlots = (slots && ArrayBuffer.isView(slots) && slots.length === verts.length / 3)
            ? ModelViewer.grown(slots, lit.from, 1) : null;
        if (slots && !this.paintSlots) {
            console.warn('Filament colours were left off the view: they do not match this geometry.');
        }

        this.shellFaceCounts = shellFaceCounts || null;
        this.modelGroup = new THREE.Group();
        this.scene.add(this.modelGroup);
        this.mesh = new THREE.Mesh(geometry, this.materials[this.mode]);
        this.modelGroup.add(this.mesh);
        // A reload (undo, repair, a change of detail) keeps the paint view if it was
        // on; the piece overlay, if that is up, is put back by its owner. The overhang
        // view, if it is on, goes over either (applyPaint puts it on too).
        if (this.paintActive() && !this.shellMode) this.applyPaint();
        else if (this.overhang) this.mesh.material = this.overhangMaterial();

        // The wireframe overlay is built on demand: a WireframeGeometry for a
        // multi-million-face mesh costs seconds to build and starves the CPU while
        // it renders, which slows down whatever the backend is computing.
        this.wire = null;
        if (this.showWire) this.buildWire();

        if (bEdges.length) {
            const pos = geometry.getAttribute('position');
            const arr = new Float32Array(bEdges.length * 3);
            for (let i = 0; i < bEdges.length; i++) {
                const v = bEdges[i];
                arr[i * 3] = pos.getX(v); arr[i * 3 + 1] = pos.getY(v); arr[i * 3 + 2] = pos.getZ(v);
            }
            const eg = new THREE.BufferGeometry();
            eg.setAttribute('position', new THREE.BufferAttribute(arr, 3));
            this.edgeLines = new THREE.LineSegments(eg, new THREE.LineBasicMaterial({ color: linear(0xe5534b), depthTest: false }));
            this.edgeLines.renderOrder = 10;
            this.edgeLines.visible = this.showEdges;
            this.modelGroup.add(this.edgeLines);
        }
        if (opts.paintOnly && before && before.tree) this.carryPickTree(before.geometry, before.tree);
        this.placeDrawnCuts();
        if (this.gizmoOn) this.attachGizmo(true);
        const keep = opts.keepView === true
            || (opts.keepView === 'same-shape' && ModelViewer.sameBox(beforeBox, this.shapeBox));
        // Only a newly opened file is framed from the home angle. After a repair, a
        // resize or anything else done to the model already on screen, the camera stays
        // where the person put it: untouched if the model fills much the same box, and
        // otherwise looking from the same direction, moved back just far enough to see it.
        if (!before || opts.fresh) this.fit();
        else if (!keep && !ModelViewer.sameBox(beforeBox, this.shapeBox, 0.02)) this.fit(true);
        else this.requestRender();
        // Painting touches the model again within a second; have the tree ready by then.
        if (this.brush && typeof setTimeout === 'function') setTimeout(() => this.pickTree(), 30);
        return bEdges.length / 2;
    }

    /* The light on the model: smooth over a rounded surface, hard at a sharp edge.

       One normal per corner of the model, averaged over every face that meets there,
       smears light round a sharp edge: raised letters and cut faces look melted. So
       where the faces at a corner turn by more than CREASE degrees, each takes the
       average of only the faces that lie within that angle of it, and the corner is
       written again for each different answer.

       The new corners go after the old ones, so the numbers of the old corners still
       stand; the faces keep their order and places. Returns { faces, normals, from }:
       `from` is the old corner each new one copies (empty when no edge is sharp, and
       `faces` is then the array given). */
    static creased(verts, faces, crease) {
        const limit = Math.cos((crease || ModelViewer.CREASE) * Math.PI / 180);
        const half = Math.cos((crease || ModelViewer.CREASE) * Math.PI / 360);
        const nV = verts.length / 3, nF = faces.length / 3;
        const area = new Float32Array(nF * 3);      // each face's normal, as long as twice its area
        const sums = new Float32Array(nV * 3);
        for (let f = 0; f < nF; f++) {
            const a = faces[f * 3] * 3, b = faces[f * 3 + 1] * 3, c = faces[f * 3 + 2] * 3;
            const ux = verts[b] - verts[a], uy = verts[b + 1] - verts[a + 1], uz = verts[b + 2] - verts[a + 2];
            const vx = verts[c] - verts[a], vy = verts[c + 1] - verts[a + 1], vz = verts[c + 2] - verts[a + 2];
            const x = uy * vz - uz * vy, y = uz * vx - ux * vz, z = ux * vy - uy * vx;
            area[f * 3] = x; area[f * 3 + 1] = y; area[f * 3 + 2] = z;
            sums[a] += x; sums[a + 1] += y; sums[a + 2] += z;
            sums[b] += x; sums[b + 1] += y; sums[b + 2] += z;
            sums[c] += x; sums[c + 1] += y; sums[c + 2] += z;
        }
        const size = new Float32Array(nF);
        for (let f = 0; f < nF; f++) size[f] = Math.hypot(area[f * 3], area[f * 3 + 1], area[f * 3 + 2]);
        for (let v = 0; v < nV * 3; v += 3) {
            const s = Math.hypot(sums[v], sums[v + 1], sums[v + 2]) || 1;
            sums[v] /= s; sums[v + 1] /= s; sums[v + 2] /= s;
        }
        // Faces all within half the angle of their average are within the angle of one
        // another: only the corners where some face is further off are looked at closely.
        const held = new Uint32Array(nV);           // faces at each sharp corner
        let corners = 0;
        for (let f = 0; f < nF; f++) {
            if (!(size[f] > 0)) continue;
            const x = area[f * 3], y = area[f * 3 + 1], z = area[f * 3 + 2], least = half * size[f];
            for (let k = 0; k < 3; k++) {
                const v = faces[f * 3 + k];
                if (!held[v] && x * sums[v * 3] + y * sums[v * 3 + 1] + z * sums[v * 3 + 2] < least) {
                    held[v] = 1;
                    corners++;
                }
            }
        }
        if (!corners) return { faces, normals: sums, from: new Uint32Array(0) };
        const marked = new Uint32Array(corners), start = new Uint32Array(corners + 1);
        const place = held;                         // from here on: 1 + the corner's place in `marked`
        for (let v = 0, i = 0; v < nV; v++) if (held[v]) { marked[i] = v; place[v] = ++i; }
        for (let c = 0; c < faces.length; c++) { const i = place[faces[c]]; if (i) start[i]++; }
        for (let i = 0; i < corners; i++) start[i + 1] += start[i];
        const list = new Uint32Array(start[corners]), next = start.slice(0, corners);
        for (let c = 0; c < faces.length; c++) { const i = place[faces[c]]; if (i) list[next[i - 1]++] = c; }

        const out = faces.slice(), from = [], extra = [];
        for (let i = 0; i < corners; i++) {
            const v = marked[i], lo = start[i], hi = start[i + 1];
            const made = [];                        // [corner number, x, y, z] of each answer here
            if (hi - lo > 1000) {
                // A fan this big (a cut face closed from one corner) is sorted in one go: each face
                // joins the first group whose first face it lies within the angle of, up to a few.
                const groups = [];                  // [its first face, x, y, z]
                for (let p = lo; p < hi; p++) {
                    const f = (list[p] / 3) | 0;
                    if (!(size[f] > 0)) continue;
                    const x = area[f * 3], y = area[f * 3 + 1], z = area[f * 3 + 2];
                    let g = groups.findIndex(m => x * area[m[0] * 3] + y * area[m[0] * 3 + 1] + z * area[m[0] * 3 + 2]
                        >= limit * size[f] * size[m[0]]);
                    if (g < 0) {
                        if (groups.length >= 32) continue;
                        g = groups.push([f, 0, 0, 0]) - 1;
                    }
                    const m = groups[g];
                    m[1] += x; m[2] += y; m[3] += z;
                    out[list[p]] = g ? nV + from.length + g - 1 : v;
                }
                groups.forEach((m, g) => {
                    const s = Math.hypot(m[1], m[2], m[3]) || 1;
                    if (g) extra.push(m[1] / s, m[2] / s, m[3] / s);
                    else { sums[v * 3] = m[1] / s; sums[v * 3 + 1] = m[2] / s; sums[v * 3 + 2] = m[3] / s; }
                });
                for (let g = 1; g < groups.length; g++) from.push(v);
                continue;
            }
            for (let p = lo; p < hi; p++) {
                const f = (list[p] / 3) | 0;
                if (!(size[f] > 0)) continue;       // no area, no side to light: stays with the old corner
                const x = area[f * 3], y = area[f * 3 + 1], z = area[f * 3 + 2];
                let sx = 0, sy = 0, sz = 0;
                for (let q = lo; q < hi; q++) {
                    const g = (list[q] / 3) | 0;
                    const gx = area[g * 3], gy = area[g * 3 + 1], gz = area[g * 3 + 2];
                    if (x * gx + y * gy + z * gz >= limit * size[f] * size[g]) { sx += gx; sy += gy; sz += gz; }
                }
                const s = Math.hypot(sx, sy, sz) || 1;
                sx /= s; sy /= s; sz /= s;
                let one = made.find(m => m[1] * sx + m[2] * sy + m[3] * sz > 0.9999);
                if (!one) {
                    one = [made.length ? nV + from.length : v, sx, sy, sz];
                    if (made.length) { from.push(v); extra.push(sx, sy, sz); }
                    else { sums[v * 3] = sx; sums[v * 3 + 1] = sy; sums[v * 3 + 2] = sz; }
                    made.push(one);
                }
                out[list[p]] = one[0];
            }
        }
        if (!from.length) return { faces, normals: sums, from: new Uint32Array(0) };
        const normals = new Float32Array((nV + from.length) * 3);
        normals.set(sums);
        normals.set(extra, nV * 3);
        return { faces: out, normals, from: Uint32Array.from(from) };
    }

    /* A per-corner array with the corners creased() added copied onto its end. */
    static grown(array, from, width) {
        if (!from.length) return array;
        const out = new array.constructor(array.length + from.length * width);
        out.set(array);
        for (let i = 0, o = array.length; i < from.length; i++) {
            for (let k = 0; k < width; k++) out[o++] = array[from[i] * width + k];
        }
        return out;
    }

    /* Two boxes the same to within a hair of their size. */
    static sameBox(a, b, tolerance) {
        if (!a || !b) return false;
        const size = Math.max(a.max.x - a.min.x, a.max.y - a.min.y, a.max.z - a.min.z, 1e-9);
        const eps = size * (tolerance || 1e-5);
        return ['x', 'y', 'z'].every(k => Math.abs(a.min[k] - b.min[k]) <= eps && Math.abs(a.max[k] - b.max[k]) <= eps);
    }

    /* Give the new geometry the old one's search tree, when its faces are provably the
       same triangles: same count, and a spread of them checked corner by corner. The
       caller already promised this (paint-only); the check is the safety net that
       keeps a wrong promise from sending every pick to the wrong place. */
    carryPickTree(oldGeometry, tree) {
        if (!this.mesh || !THREE.MeshBVH || !THREE.MeshBVH.serialize) return false;
        const geometry = this.mesh.geometry;
        const oldIndex = oldGeometry.getIndex(), newIndex = geometry.getIndex();
        if (!oldIndex || !newIndex || oldIndex.count !== newIndex.count) return false;
        const oldPos = oldGeometry.getAttribute('position').array, newPos = geometry.getAttribute('position').array;
        const faces = newIndex.count / 3;
        const radius = (geometry.boundingSphere && geometry.boundingSphere.radius) || 1;
        const eps = radius * 1e-6;
        const step = Math.max(1, Math.floor(faces / 97));
        for (let f = 0; f < faces; f += step) {
            for (let c = 0; c < 3; c++) {
                const a = oldIndex.array[f * 3 + c] * 3, b = newIndex.array[f * 3 + c] * 3;
                if (Math.abs(oldPos[a] - newPos[b]) > eps || Math.abs(oldPos[a + 1] - newPos[b + 1]) > eps
                    || Math.abs(oldPos[a + 2] - newPos[b + 2]) > eps) return false;
            }
        }
        try {
            const data = THREE.MeshBVH.serialize(tree, { cloneBuffers: false });
            geometry.boundsTree = THREE.MeshBVH.deserialize(data, geometry, { setIndex: false });
            return true;
        } catch {
            geometry.boundsTree = null;   // built afresh on the next pick instead
            return false;
        }
    }

    /* Orbit and pan remain drags; only a primary-button click selects a piece. */
    initPiecePicking() {
        const canvas = this.renderer.domElement;
        let press = null;
        canvas.addEventListener('pointerdown', e => {
            if (e.button !== 0 || e.isPrimary === false) { press = null; return; }
            // Alt belongs to the area-select drag; a click that begins with it held
            // is the start of a rubber band, not a pick.
            if (e.altKey) { press = null; return; }
            // While the colour brush is on, a click on the model paints; it never picks.
            if (this.brush) { press = null; return; }
            if (this.gizmoOn && this.gizmo && (this.gizmo.axis || this.gizmo.dragging)) return;
            press = { id: e.pointerId, x: e.clientX, y: e.clientY, moved: false };
        }, true);
        canvas.addEventListener('pointermove', e => {
            if (press && e.pointerId === press.id &&
                Math.hypot(e.clientX - press.x, e.clientY - press.y) > 5) press.moved = true;
        }, true);
        canvas.addEventListener('pointercancel', () => { press = null; }, true);
        canvas.addEventListener('lostpointercapture', () => { press = null; }, true);
        canvas.addEventListener('pointerup', e => {
            const start = press;
            press = null;
            if (!start || start.id !== e.pointerId || start.moved || e.button !== 0 ||
                Math.hypot(e.clientX - start.x, e.clientY - start.y) > 5) return;
            if (this.gizmoOn && this.gizmo && (this.gizmo.axis || this.gizmo.dragging)) return;
            // Placing something with a click (a drain hole, hollow.js): the point, not the piece.
            // Where on the screen comes too, for a click that only just missed (draw_cuts.js).
            if (this.pointPicker) { this.pointPicker(this.modelPointAt(e.clientX, e.clientY), [e.clientX, e.clientY]); return; }
            if (!this.onPiecePick || !this.mesh || !this.shellFaceCounts) return;
            this.onPiecePick(this.pieceAt(e.clientX, e.clientY), e.shiftKey);
        }, true);
    }

    /* While `fn` is set, a plain left click on the view hands it the point clicked on
       the model (modelPointAt), or null for a click that missed, in place of picking a
       piece. Drags still turn the view, and the colour brush, when on, still paints.
       null puts piece picking back. One thing at a time is placed with a click: `taken`
       is called if something else asks for the clicks before this one gave them back. */
    setPointPicker(fn, taken) {
        const before = this.pointPickerTaken;
        this.pointPicker = typeof fn === 'function' ? fn : null;
        this.pointPickerTaken = this.pointPicker && typeof taken === 'function' ? taken : null;
        if (this.pointPicker && before) before();
        this.renderer.domElement.style.cursor = this.pointPicker ? 'crosshair' : '';
        this.requestRender();
    }

    /* Another tool is about to take the clicks on the model (the colour brush, moving a piece):
       whatever had asked for them is told and lets go, so one click does one thing. */
    releasePointPicker() {
        if (!this.pointPicker) return;
        const taken = this.pointPickerTaken;
        this.setPointPicker(null);
        if (taken) taken();
    }

    /* The point of the model under a screen position in the model's own coordinates
       (the engine's, Z up), with the surface's facing there, towards the viewer, which on
       the outside of a model is outwards: {point: [x, y, z], normal: [nx, ny, nz]} with a
       normal of length 1, or null. Both go through toModel(), so they hold whatever the
       view has done to the model on its way to the screen. With `near` (model coordinates): where
       the nearest surface under the pointer is further than `reach` from it, the one nearest it, so a
       point dragged round the back of a neck stays there rather than jumping to a lock of hair in front.
       Within reach the nearest surface is kept: one hidden just behind it (the far side of a thin sheet,
       a body under cloth) is never taken for it. */
    modelPointAt(clientX, clientY, near = null, reach = Infinity) {
        let under = null;
        if (near) {
            const hits = this.hitsAt(clientX, clientY);
            const from = h => { const m = this.toModel(h.point); return Math.hypot(m[0] - near[0], m[1] - near[1], m[2] - near[2]); };
            under = hits[0] || null;
            if (under && from(under) > reach) {
                let best = Infinity;
                for (const h of hits) { const far = from(h); if (far < best) { best = far; under = h; } }
            }
        } else under = this.hitAt(clientX, clientY);
        const hit = this.surfaceOf(under);
        if (!hit || !hit.model) return null;
        const ahead = this.toModel(hit.world.clone().add(hit.normal));
        const n = [ahead[0] - hit.model[0], ahead[1] - hit.model[1], ahead[2] - hit.model[2]];
        const length = Math.hypot(n[0], n[1], n[2]);
        if (!(length > 0)) return null;
        return { point: hit.model, normal: n.map(c => c / length) };
    }

    pieceAt(clientX, clientY) {
        if (!this.mesh || !this.shellFaceCounts) return null;
        const hit = this.hitAt(clientX, clientY);
        if (!hit) return null;
        // Preview faces are grouped by shell, including at reduced detail.
        let end = 0;
        for (let i = 0; i < this.shellFaceCounts.length; i++) {
            end += this.shellFaceCounts[i];
            if (hit.faceIndex < end) return i;
        }
        return null;
    }

    /* The nearest point of the model under a screen position, as Three.js reports
       it (point in world space, faceIndex, face), with the ray that found it; or null. */
    hitAt(clientX, clientY) {
        return this.hitsAt(clientX, clientY, true)[0] || null;
    }

    /* Every point of the model under a screen position, nearest first, as hitAt gives them;
       `first`: only the nearest, which is quicker. */
    hitsAt(clientX, clientY, first = false) {
        if (!this.mesh) return [];
        const rect = this.renderer.domElement.getBoundingClientRect();
        if (!rect.width || !rect.height) return [];
        const pointer = new THREE.Vector2(
            (clientX - rect.left) / rect.width * 2 - 1,
            -(clientY - rect.top) / rect.height * 2 + 1);
        const ray = new THREE.Raycaster();
        this.camera.updateMatrixWorld();
        this.mesh.updateWorldMatrix(true, false);
        ray.setFromCamera(pointer, this.camera);
        if (this.pickTree()) {
            // Walk the tree instead of testing every triangle, and stop at the
            // nearest hit — the only one a click is asking about.
            this.mesh.raycast = THREE.acceleratedRaycast;
            ray.firstHitOnly = first;
        }
        const hits = ray.intersectObject(this.mesh, false);
        for (const hit of hits) hit.direction = ray.ray.direction.clone();
        return first ? hits.slice(0, 1) : hits;
    }

    /* A point in viewer (world) space, in the model's own coordinates: the ones its
       preview vertices arrive in and the engine works in. Undoes, in reverse order,
       what has been done to them on the way to the screen — the turn of the model
       group (an unsaved gizmo rotation), the recentring offset, and the quarter turn
       from Z-up to Y-up. */
    toModel(world) {
        if (!this.mesh) return null;
        this.mesh.updateWorldMatrix(true, false);
        const v = this.mesh.worldToLocal(new THREE.Vector3(world.x, world.y, world.z));
        if (this.modelOffset) v.sub(this.modelOffset);
        // toViewer() turned the model's (x, y, z) into (x, z, -y); this turns it back.
        return [v.x, -v.z, v.y];
    }

    /* The largest side of the box round the model on screen, in model units. */
    modelSize() {
        const geometry = this.mesh && this.mesh.geometry;
        if (!geometry) return 0;
        if (!geometry.boundingBox) geometry.computeBoundingBox();
        const size = new THREE.Vector3();
        geometry.boundingBox.getSize(size);
        return Math.max(size.x, size.y, size.z);
    }

    /* ---------- the colour brush ----------
       While the colour panel's brush is on, a plain left press that lands on the
       model paints instead of turning the view. Everything else is untouched: a
       press on empty space still orbits, right and middle drags and the wheel do
       what they always do, Shift/Ctrl/Alt-drags go to pan and the area select, and
       a press on a gizmo or move handle belongs to that handle.

       The arbitration is the one marquee.js uses: a capture-phase listener on the
       canvas sees the press before OrbitControls and TransformControls (which listen
       in the bubble phase on the same element) and stops it from reaching them only
       when it is going to paint. Piece picking, also in the capture phase, stands
       aside on its own while the brush is on.

       The engine does the painting. This side samples where the stroke went — in
       the model's coordinates — and shows a ring for the brush and a trail of discs
       in the filament's colour, so the stroke is visible before the answer comes. */
    initBrush() {
        const canvas = this.renderer.domElement;
        this.brush = null;
        this.brushStroke = null;
        let hoverFrame = 0, hoverAt = null;

        const handleOwnsIt = () =>
            (this.gizmoOn && this.gizmo && (this.gizmo.axis || this.gizmo.dragging)) ||
            (this.mover && this.mover.object && (this.mover.axis || this.mover.dragging));

        canvas.addEventListener('pointerdown', e => {
            if (!this.brush || !this.mesh || this.brushStroke) return;
            if (e.button !== 0 || e.isPrimary === false) return;
            if (e.altKey || e.ctrlKey || e.metaKey || e.shiftKey) return;
            if (handleOwnsIt()) return;
            const hit = this.brushHitAt(e.clientX, e.clientY);
            if (!hit) return;                       // empty space: the view turns as usual
            e.preventDefault();
            e.stopPropagation();
            this.beginStroke(e, hit);
            try { canvas.setPointerCapture(e.pointerId); } catch { /* not fatal */ }
        }, true);

        canvas.addEventListener('pointermove', e => {
            const stroke = this.brushStroke;
            if (stroke && e.pointerId === stroke.id) {
                e.stopPropagation();
                this.continueStroke(e.clientX, e.clientY);
                return;
            }
            if (!this.brush || e.buttons) return;   // a drag that is orbiting draws no ring
            hoverAt = [e.clientX, e.clientY];
            if (hoverFrame || typeof requestAnimationFrame !== 'function') return;
            hoverFrame = requestAnimationFrame(() => {
                hoverFrame = 0;
                if (!this.brush || this.brushStroke || !hoverAt) return;
                this.hoverBrush(hoverAt[0], hoverAt[1]);
            });
        }, true);

        canvas.addEventListener('pointerup', e => {
            const stroke = this.brushStroke;
            if (!stroke || e.pointerId !== stroke.id) return;
            e.stopPropagation();
            try { canvas.releasePointerCapture(e.pointerId); } catch { /* already gone */ }
            this.endStroke(true);
        }, true);

        const abandon = e => {
            if (this.brushStroke && (!e || e.pointerId === this.brushStroke.id)) this.endStroke(false);
        };
        canvas.addEventListener('pointercancel', abandon, true);
        canvas.addEventListener('lostpointercapture', abandon, true);
        canvas.addEventListener('pointerleave', () => { hoverAt = null; if (!this.brushStroke) this.hideBrushRing(); });
        if (typeof window !== 'undefined' && window.addEventListener) window.addEventListener('blur', () => abandon(null));
    }

    /* Turn the brush on, change it, or (null) turn it off.
       `brush`: {mode: 'paint'|'fill', radius (model units), colour (hex),
       onStroke(points), onFill(point)}. Only the keys given change. */
    setBrush(brush) {
        if (!brush) {
            if (this.brushStroke) this.endStroke(false);
            this.brush = null;
            this.hideBrushRing();
            this.clearBrushTrail();
            this.renderer.domElement.style.cursor = '';
            this.requestRender();
            return;
        }
        if (!this.brush) this.releasePointPicker();
        this.brush = { mode: 'paint', radius: 1, colour: '#ffffff', ...(this.brush || {}), ...brush };
        if (this.brushRing && this.brushRing.visible) this.brushRing.scale.setScalar(this.brush.radius);
        this.requestRender();
    }

    brushActive() { return !!this.brush; }

    /* Where the brush would touch under a screen position: the point and the
       surface's facing in world space, and the point in model coordinates. */
    brushHitAt(clientX, clientY) {
        return this.surfaceOf(this.hitAt(clientX, clientY));
    }

    /* A hit (hitAt) as a point on the surface, facing the camera. */
    surfaceOf(hit) {
        if (!hit) return null;
        const normal = hit.face ? hit.face.normal.clone().transformDirection(this.mesh.matrixWorld)
            : hit.direction.clone().negate();
        if (normal.dot(hit.direction) > 0) normal.negate();   // the side facing the camera
        return { world: hit.point.clone(), normal, model: this.toModel(hit.point) };
    }

    /* Keep one more point of a stroke, if it is far enough from the last to matter.

       Points are kept a quarter of the brush apart, which is close enough for the
       circles to overlap into a solid band. A long stroke would pile up thousands,
       so past `cap` every other one is dropped and the spacing doubled — but never
       to more than the brush radius, beyond which the band would break into beads.
       A stroke that long simply keeps growing, up to `most`, the engine's own limit.
       Returns whether the point was kept. */
    static sampleStroke(stroke, point, radius, cap = 500, most = 2000) {
        const points = stroke.points;
        if (points.length >= most) return false;
        const last = points[points.length - 1];
        if (last && Math.hypot(point[0] - last[0], point[1] - last[1], point[2] - last[2]) < stroke.spacing) return false;
        points.push(point);
        if (points.length > cap && stroke.spacing * 2 <= radius) {
            const kept = points.filter((p, i) => i % 2 === 0);
            if (kept[kept.length - 1] !== point) kept.push(point);
            points.length = 0;
            for (const p of kept) points.push(p);
            stroke.spacing *= 2;
        }
        return true;
    }

    beginStroke(e, hit) {
        this.brushStroke = {
            id: e.pointerId, x: e.clientX, y: e.clientY, lastX: e.clientX, lastY: e.clientY,
            moved: false, first: hit, points: [], spacing: this.brush.radius * 0.25,
        };
        this.controls.enabled = false;
        if (this.brush.mode === 'paint') this.addStrokeHit(hit);
        this.showBrushRing(hit);
        this.requestRender();
    }

    /* Follow the pointer, filling in between events: a fast flick moves tens of
       pixels between two events, and the surface between is what was meant. */
    continueStroke(clientX, clientY) {
        const stroke = this.brushStroke;
        if (!stroke || !this.brush) return;
        if (Math.hypot(clientX - stroke.x, clientY - stroke.y) > 5) stroke.moved = true;
        if (this.brush.mode !== 'paint') return;
        const dx = clientX - stroke.lastX, dy = clientY - stroke.lastY;
        const steps = Math.min(24, Math.max(1, Math.ceil(Math.hypot(dx, dy) / 6)));
        let last = null;
        for (let i = 1; i <= steps; i++) {
            const hit = this.brushHitAt(stroke.lastX + dx * i / steps, stroke.lastY + dy * i / steps);
            if (hit) { this.addStrokeHit(hit); last = hit; }
        }
        stroke.lastX = clientX; stroke.lastY = clientY;
        if (last) this.showBrushRing(last); else this.hideBrushRing();
        this.requestRender();
    }

    addStrokeHit(hit) {
        const stroke = this.brushStroke;
        if (!stroke || !hit.model) return;
        if (ModelViewer.sampleStroke(stroke, hit.model, this.brush.radius)) this.addTrailDisc(hit);
    }

    /* `send` false abandons the stroke: nothing reaches the engine. */
    endStroke(send) {
        const stroke = this.brushStroke;
        this.brushStroke = null;
        this.controls.enabled = true;
        if (!stroke) return;
        const brush = this.brush;
        if (!send || !brush) { this.clearBrushTrail(); this.requestRender(); return; }
        if (brush.mode === 'fill') {
            if (!stroke.moved && brush.onFill) brush.onFill(stroke.first.model);
        } else if (stroke.points.length && brush.onStroke) {
            brush.onStroke(stroke.points.slice());
        }
        this.requestRender();
    }

    hoverBrush(clientX, clientY) {
        const hit = this.brushHitAt(clientX, clientY);
        this.renderer.domElement.style.cursor = hit ? 'crosshair' : '';
        if (hit) this.showBrushRing(hit); else this.hideBrushRing();
        this.requestRender();
    }

    /* The ring that shows how big the brush is, lying on the surface under it.
       Drawn over everything, light outside and dark inside, so it reads on a black
       model and a white one alike. */
    showBrushRing(hit) {
        if (!this.brush) return;
        if (!this.brushRing) {
            const ring = new THREE.Group();
            const outer = new THREE.Mesh(new THREE.RingGeometry(0.94, 1, 64),
                new THREE.MeshBasicMaterial({ color: linear(0xf2f4f7), side: THREE.DoubleSide, depthTest: false, transparent: true, opacity: 0.95 }));
            const inner = new THREE.Mesh(new THREE.RingGeometry(0.88, 0.94, 64),
                new THREE.MeshBasicMaterial({ color: linear(0x111315), side: THREE.DoubleSide, depthTest: false, transparent: true, opacity: 0.7 }));
            outer.renderOrder = inner.renderOrder = 30;
            ring.add(outer, inner);
            this.brushRing = ring;
            this.scene.add(ring);
        }
        const ring = this.brushRing;
        ring.position.copy(hit.world).addScaledVector(hit.normal, this.brush.radius * 0.02);
        ring.quaternion.setFromUnitVectors(new THREE.Vector3(0, 0, 1), hit.normal);
        ring.scale.setScalar(this.brush.radius);
        ring.visible = true;
        this.requestRender();
    }

    hideBrushRing() {
        if (this.brushRing && this.brushRing.visible) {
            this.brushRing.visible = false;
            this.requestRender();
        }
    }

    /* One disc of the stroke's trail, in the filament's colour. Instanced, so a
       long stroke is one draw call; hidden behind the model like the paint will be. */
    addTrailDisc(hit) {
        const LIMIT = 2000;
        if (!this.brushTrail) {
            const material = new THREE.MeshBasicMaterial({ color: 0xffffff, transparent: true, opacity: 0.6,
                side: THREE.DoubleSide, depthWrite: false, polygonOffset: true, polygonOffsetFactor: -4, polygonOffsetUnits: -4 });
            this.brushTrail = new THREE.InstancedMesh(new THREE.CircleGeometry(1, 24), material, LIMIT);
            this.brushTrail.count = 0;
            this.brushTrail.frustumCulled = false;
            this.brushTrail.renderOrder = 25;
            this.scene.add(this.brushTrail);
        }
        const trail = this.brushTrail;
        if (trail.count === 0) {
            // A filament's swatch is sRGB; setStyle converts it for the renderer.
            try { trail.material.color.setStyle(String(this.brush.colour || '#ffffff')); } catch { trail.material.color.setHex(0xffffff); }
        }
        if (trail.count >= LIMIT) return;
        const place = new THREE.Matrix4().compose(
            hit.world.clone().addScaledVector(hit.normal, this.brush.radius * 0.01),
            new THREE.Quaternion().setFromUnitVectors(new THREE.Vector3(0, 0, 1), hit.normal),
            new THREE.Vector3(this.brush.radius, this.brush.radius, this.brush.radius));
        trail.setMatrixAt(trail.count, place);
        trail.count += 1;
        trail.instanceMatrix.needsUpdate = true;
        trail.visible = true;
        this.requestRender();
    }

    /* The trail is only a stand-in: it goes when the engine's repaint arrives. */
    clearBrushTrail() {
        if (this.brushTrail) {
            this.brushTrail.count = 0;
            this.brushTrail.visible = false;
        }
        this.requestRender();
    }

    /* The search tree over the model's triangles (three-mesh-bvh), which is what
       lets a click or a rubber band on a multi-million-face model answer without
       visiting every triangle.

       Built the first time it is needed rather than on load, for the same reason
       as the wireframe: most models are opened, checked and exported without a
       single pick, and building it costs about a second per few million faces.

       `indirect` matters. By default the tree reorders the index buffer to suit
       itself, and a piece here IS a run of faces in that buffer — reordered, every
       pick would report the wrong piece. Indirect leaves the buffer alone.

       Returns null if the tree cannot be had (an old bundle, or no memory for it);
       both callers then fall back to the plain search they used before. */
    pickTree() {
        if (!this.mesh || !THREE.MeshBVH) return null;
        const geometry = this.mesh.geometry;
        if (!geometry.boundsTree && !geometry.userData.noPickTree) {
            try {
                geometry.boundsTree = new THREE.MeshBVH(geometry, { indirect: true });
            } catch (e) {
                geometry.boundsTree = null;
                geometry.userData.noPickTree = true;   // do not retry on every click
                console.warn('Picking falls back to the plain search: the search tree could not be built.', e);
            }
        }
        return geometry.boundsTree || null;
    }

    /* The tree describes the vertices as they were when it was built. Anything
       that moves them has to drop it, or picks land where the model used to be. */
    dropPickTree() {
        if (this.mesh) this.mesh.geometry.boundsTree = null;
    }

    static pickSelection(selected, piece, toggle) {
        const next = new Set(toggle ? selected : []);
        if (piece !== null) {
            if (toggle && next.has(piece)) next.delete(piece);
            else next.add(piece);
        }
        return next;
    }

    /* Selection is red and issue highlights are cyan, so the shell palette
       avoids both: blue, violet, green, amber, magenta, lime, indigo, orange. */
    static shellColor(i, selected) {
        // These go straight into a vertex-colour buffer, which Three.js reads as
        // linear; they are tuned as linear values, the same as linear() above.
        const c = new THREE.Color();
        if (selected) return c.setHex(0xe5534b, THREE.LinearSRGBColorSpace);
        const base = [0.62, 0.78, 0.36, 0.12, 0.88, 0.24, 0.70, 0.07];
        const hue = base[i % base.length];
        // Deep and saturated: a large piece under the key light washes out otherwise.
        const light = 0.44 - 0.08 * (Math.floor(i / base.length) % 3);
        c.setHSL(hue, 0.72, light, THREE.LinearSRGBColorSpace);
        return c;
    }

    /* Colour each shell; `selected` is a Set of shell indices to mark for removal.
       Under the overhang view the colours are written all the same, ready for when it
       is turned off (hideOverhangs shows them again with the selection kept here). */
    showShells(selected) {
        if (!this.mesh || !this.shellFaceCounts) return;
        this.hideParts();
        this.shellSelected = selected || null;
        const geometry = this.mesh.geometry;
        const index = geometry.getIndex().array;
        const nV = geometry.getAttribute('position').count;
        const colors = new Float32Array(nV * 3);
        let face = 0;
        this.shellFaceCounts.forEach((count, si) => {
            const c = ModelViewer.shellColor(si, selected && selected.has(si));
            for (let k = 0; k < count; k++, face++) {
                for (let j = 0; j < 3; j++) {
                    const v = index[face * 3 + j];
                    colors[v * 3] = c.r; colors[v * 3 + 1] = c.g; colors[v * 3 + 2] = c.b;
                }
            }
        });
        geometry.setAttribute('color', new THREE.BufferAttribute(colors, 3));
        geometry.userData.paintKey = null;   // the buffer holds piece colours now, not paint
        this.mesh.material = this.overhang ? this.overhangMaterial() : this.materials.shells;
        this.shellMode = true;
        this.requestRender();
    }

    hideShells() {
        this.hideParts();
        this.shellMode = false;
        this.shellSelected = null;
        if (this.mesh) {
            // With the pieces put away, the filament colours come back if they were on.
            if (this.paintActive()) this.applyPaint();
            else this.mesh.material = this.overhang ? this.overhangMaterial() : this.materials[this.mode];
        }
        this.requestRender();
    }

    /* ---------- filament colours ----------
       Three display states share the one mesh: a shading mode, the piece overlay,
       and the filament paint. The pieces win while someone is picking them; when
       they are put away the paint returns if it was on; otherwise the shading mode
       (texture included) shows. Paint and pieces both write the 'color' attribute,
       so whichever is shown writes it afresh.

       The overhang view (showOverhangs) goes over all three while it is on. It never
       writes the 'color' attribute: it only puts its own material on the mesh. Paint
       and pieces go on writing their colours underneath as before, so turning it off
       shows exactly what would have been showing. */

    /* Show the filament colours. `palette` is the engine's list of
       {slot, hex}; leave it out to reuse the last one. Returns whether the paint
       is now on screen (false when this geometry has no paint, or pieces are up). */
    showPaint(palette) {
        if (palette) {
            const colours = [];
            for (const entry of palette) {
                const slot = Number(entry.slot);
                if (!(slot >= 0 && slot < 256)) continue;
                // A swatch is sRGB; the colour buffer is read as linear, and the
                // renderer turns it back to sRGB on output. Color(string) converts.
                const c = new THREE.Color();
                try { c.setStyle(String(entry.hex || '#808080')); } catch { c.setHex(0x808080); }
                colours[slot] = c;
            }
            this.paintColours = colours;
            this.paintKey = palette.map(e => `${e.slot}:${e.hex}`).join(',');
        }
        this.paintMode = true;
        const ready = this.paintActive() && !this.shellMode;
        if (ready) this.applyPaint();
        this.requestRender();
        return ready && !this.overhang;
    }

    hidePaint() {
        this.hideParts();
        this.paintMode = false;
        // The Printed view is a way of drawing the paint: it goes with it, and is asked
        // for again by whoever shows the paint next.
        this.printed = null;
        if (this.mesh && !this.shellMode && !this.overhang) this.mesh.material = this.materials[this.mode];
        this.requestRender();
    }

    /* The geometry on screen carries filament paint (whether or not it is shown). */
    hasPaint() { return !!(this.mesh && this.paintSlots); }

    /* Paint view is wanted and there is something to show it with. */
    paintActive() { return !!(this.paintMode && this.mesh && this.paintSlots && this.paintColours); }

    /* Write the per-vertex colours from slots + palette and put the paint material on.
       Skipped when this geometry already holds exactly these colours. */
    applyPaint() {
        if (!this.paintActive()) return;
        this.hideParts();
        const geometry = this.mesh.geometry;
        const existing = geometry.getAttribute('color');
        if (!existing || geometry.userData.paintKey !== this.paintKey) {
            const slots = this.paintSlots, colours = this.paintColours;
            const rgb = new Float32Array(slots.length * 3);
            const blank = linear(0xb9bec6);   // a face no filament claims shows as plain grey
            for (let v = 0; v < slots.length; v++) {
                const c = colours[slots[v]] || blank;
                rgb[v * 3] = c.r; rgb[v * 3 + 1] = c.g; rgb[v * 3 + 2] = c.b;
            }
            geometry.setAttribute('color', new THREE.BufferAttribute(rgb, 3));
            geometry.userData.paintKey = this.paintKey;
        }
        this.mesh.material = this.overhang ? this.overhangMaterial()
            : (this.printed ? this.printedMaterialFor(geometry) : this.materials.paint);
        this.requestRender();
    }

    /* ---------- the Printed view ----------
       Draw each mixed colour as it prints over the paint. `opts`: {bands, layer_mm,
       first_layer_mm, segment_mm, top_mm, top_nz, mm_per_unit, distance_mm (0: as you
       zoom), see_cpd, gone_cpd, aa_from, aa_to, groove} (mix.js printedOptions). A band is {slot, pattern:
       [hex, ...]} (a cycle: one colour a layer), {slot, mode: 'sublayers', pattern:
       [hex, ...] bottom to top, fractions: [share, ...], first: hex} (each layer split,
       the first layer `first`) or {slot, mode: 'dither', pattern: [hex, ...] grouped}.
       The paint's palette should be the predicted colours (the Printed colours view):
       that is what the stripes fade into. Kept like the paint view across a reload, an
       undo and a tab switch; the piece overlay still wins while it is up, and
       hidePaint() drops it. Returns whether it is on screen now. */
    showPrinted(opts) {
        const o = opts && typeof opts === 'object' ? opts : {};
        const pos = v => (Number.isFinite(Number(v)) && Number(v) > 0 ? Number(v) : null);
        const layer = pos(o.layer_mm), unit = pos(o.mm_per_unit);
        // 0 (or nothing): the stripes follow the zoom alone, the default.
        const distance = pos(o.distance_mm) || 0;
        if (!layer || !unit) { this.hidePrinted(); return false; }
        const bands = [];
        for (const b of Array.isArray(o.bands) ? o.bands : []) {
            const band = ModelViewer.printedBand(b);
            if (band) bands.push(band);
        }
        this.printed = {
            bands,
            key: ModelViewer.printedKey(bands),
            layer_mm: layer,
            first_layer_mm: pos(o.first_layer_mm) || layer,
            segment_mm: pos(o.segment_mm) || 4,
            top_mm: pos(o.top_mm) || 1,
            top_nz: pos(o.top_nz) || 0.7,
            mm_per_unit: unit,
            distance_mm: distance,
            see_cpd: pos(o.see_cpd) || 25,
            gone_cpd: pos(o.gone_cpd) || 50,
            groove: Number.isFinite(Number(o.groove)) && Number(o.groove) >= 0 ? Math.min(Number(o.groove), 1) : PRINTED_GROOVE,
            aa_from: pos(o.aa_from) || 0.35,
            aa_to: pos(o.aa_to) || 0.7,
        };
        const ready = this.paintActive() && !this.shellMode;
        if (ready) this.applyPaint();
        this.requestRender();
        return ready && !this.overhang;
    }

    /* The bands as one string: the texture is written again only when it changes. */
    static printedKey(bands) {
        return bands.map(b => `${b.slot}:${b.sublayers ? `s${b.first}|${b.fractions.join('/')}|` : ''}${b.dither ? 'd|' : ''}${b.pattern.join('/')}`).join(',');
    }

    /* One band made safe to write, or null when it cannot be drawn: {slot, pattern,
       sublayers, fractions (shares summing to 1), first, thinnest, period} (as mix.js
       printedShape). A sublayer band whose shares make no sense is left out. */
    static printedBand(b) {
        const slot = Number(b && b.slot);
        const pattern = b && Array.isArray(b.pattern) ? b.pattern.map(String) : [];
        if (!Number.isInteger(slot) || slot < 0 || slot >= PRINTED_ROWS) return null;
        if (!pattern.length || pattern.length > PRINTED_BANDS) return null;
        if (b.mode === 'dither' && pattern.length > 1) {
            return { slot, pattern, sublayers: false, dither: true, fractions: null, first: null, thinnest: 1, period: 1 };
        }
        if (b.mode === 'sublayers' && pattern.length > 1) {
            const raw = Array.isArray(b.fractions) ? b.fractions.map(Number) : [];
            if (raw.length !== pattern.length || raw.some(f => !(f > 0) || !Number.isFinite(f))) return null;
            const total = raw.reduce((sum, f) => sum + f, 0);
            const fractions = raw.map(f => f / total);
            return { slot, pattern, sublayers: true, dither: false, fractions, first: String(b.first || pattern[0]),
                thinnest: Math.min(...fractions), period: 1 };
        }
        return { slot, pattern, sublayers: false, dither: false, fractions: null, first: null, thinnest: 1,
            period: pattern.length };
    }

    /* Back to the plain paint (or whatever showed under it). */
    hidePrinted() {
        const was = !!this.printed;
        this.printed = null;
        if (was && this.mesh && this.printedLook && this.mesh.material === this.printedLook.material) {
            if (this.paintActive() && !this.shellMode) this.applyPaint();
            else this.mesh.material = this.materials[this.mode];
        }
        this.requestRender();
    }

    /* The Printed view is wanted and the paint is on screen to draw it with. */
    printedActive() {
        const look = this.printedLook, mesh = this.mesh;   // a read: nothing drawn changes
        return !!(this.printed && look && mesh && this.paintActive() && !this.shellMode && Object.is(mesh.material, look.material));
    }

    /* What share of the mixed colour (by area) is on faces more than 40 degrees from
       upright (|normal up| > `limit`, mix.js MIX_SLOPE_UP): there a layered mix prints
       as rings of one filament, not the mix. `bands` as showPrinted takes them (mix.js
       printedOptions); mixed = a slot whose band has two or more colours in layers or
       sublayers (patches have their own squares for tops). `bed`: faces facing down
       within this height (model units) of the lowest point lie on the bed and are left
       out. null with no paint or no mix. Worked out once per geometry, paint and set of
       mixed slots. */
    printedSlopes(bandsIn, limit = Math.sin(40 * Math.PI / 180), bed = 0) {
        const slots = this.paintSlots, mesh = this.mesh;
        if (!slots || !mesh) return null;
        const bands = [];
        for (const b of Array.isArray(bandsIn) ? bandsIn : []) {
            const band = ModelViewer.printedBand(b);
            if (band) bands.push(band);
        }
        const mixed = new Uint8Array(PRINTED_ROWS);
        let any = false;
        for (const b of bands) {
            if (b.pattern.length > 1 && !b.dither) { mixed[b.slot] = 1; any = true; }
        }
        // Only which slots are mixed matters (not their colours); a turn bakes into the
        // same geometry, which moves the positions' version.
        const geometry = mesh.geometry;
        const version = geometry.attributes.position.version;
        const key = Array.from(mixed.keys()).filter(i => mixed[i]).join(',');
        const cache = this.printedSlopeCache;
        if (cache && cache.geometry === geometry && cache.version === version && cache.slots === slots
            && cache.key === key && cache.limit === limit && cache.bed === bed) {
            return cache.share;
        }
        let share = null;
        if (any) {
            const pos = geometry.attributes.position.array;
            const index = geometry.index ? geometry.index.array : null;
            const count = index ? index.length : pos.length / 3;
            // A face lying on the bed is the first layer, one filament, and never seen.
            if (!geometry.boundingBox) geometry.computeBoundingBox();
            const floor = geometry.boundingBox.min.y + Math.max(0, Number(bed) || 0);
            let all = 0, flat = 0;
            for (let i = 0; i + 2 < count; i += 3) {
                const a = index ? index[i] : i, b = index ? index[i + 1] : i + 1, c = index ? index[i + 2] : i + 2;
                // The slot the shader draws a face in: its last vertex's (flat varyings
                // take the provoking vertex, the last in WebGL 2).
                if (!mixed[slots[c]]) continue;
                const ax = pos[a * 3], ay = pos[a * 3 + 1], az = pos[a * 3 + 2];
                const ux = pos[b * 3] - ax, uy = pos[b * 3 + 1] - ay, uz = pos[b * 3 + 2] - az;
                const vx = pos[c * 3] - ax, vy = pos[c * 3 + 1] - ay, vz = pos[c * 3 + 2] - az;
                const nx = uy * vz - uz * vy, ny = uz * vx - ux * vz, nz = ux * vy - uy * vx;
                const area = Math.sqrt(nx * nx + ny * ny + nz * nz);
                if (!(area > 0)) continue;
                if (ny < 0 && ay <= floor && pos[b * 3 + 1] <= floor && pos[c * 3 + 1] <= floor) continue;
                all += area;
                if (Math.abs(ny) > limit * area) flat += area;
            }
            share = all > 0 ? flat / all : null;
        }
        this.printedSlopeCache = { geometry, version, slots, key, limit, bed, share };
        return share;
    }

    /* The Printed material, made ready for `geometry`: the slot attribute (the paint's
       own array, no copy), the bands texture and the uniforms. */
    printedMaterialFor(geometry) {
        const look = this.printedLook || (this.printedLook = ModelViewer.makePrintedLook(this.materials.paint));
        const p = this.printed;
        const slots = geometry.getAttribute('paintSlot');
        if (!slots || slots.array !== this.paintSlots) {
            geometry.setAttribute('paintSlot', new THREE.BufferAttribute(this.paintSlots, 1));
        }
        if (look.key !== p.key) {
            const data = look.texture.image.data;
            data.fill(0);
            const c = new THREE.Color();
            // A swatch is sRGB; the texture holds linear light, as the colour buffer does.
            const put = (at, hex, alpha) => {
                try { c.setStyle(hex); } catch { c.setHex(0x808080); }
                data[at] = c.r; data[at + 1] = c.g; data[at + 2] = c.b; data[at + 3] = alpha;
            };
            for (const b of p.bands) {
                const row = b.slot * PRINTED_WIDTH * 4;
                data[row] = b.pattern.length;
                data[row + 1] = b.dither ? 2 : (b.sublayers ? 1 : 0);
                data[row + 2] = b.thinnest;
                data[row + 3] = b.period;
                let top = 0;
                b.pattern.forEach((hex, i) => {
                    top += b.sublayers ? b.fractions[i] : 0;
                    // The top sublayer reaches the top of the layer, whatever rounding left.
                    put(row + (i + 1) * 4, hex, !b.sublayers || i === b.pattern.length - 1 ? 1 : top);
                });
                if (b.sublayers) put(row + PRINTED_FIRST_TEXEL * 4, b.first, 1);
            }
            look.texture.needsUpdate = true;
            look.key = p.key;
        }
        const u = look.uniforms;
        u.printedLayer.value = p.layer_mm;
        u.printedFirst.value = p.first_layer_mm;
        u.printedUnit.value = p.mm_per_unit;
        u.printedDistance.value = p.distance_mm;
        u.printedSeeCpd.value = p.see_cpd;
        u.printedGoneCpd.value = p.gone_cpd;
        u.printedAaFrom.value = p.aa_from;
        u.printedAaTo.value = p.aa_to;
        u.printedCellWall.value = p.segment_mm;
        u.printedCellTop.value = p.top_mm;
        u.printedTopNz.value = p.top_nz;
        u.printedGroove.value = p.groove;
        // The dither cells are counted from the model's lowest corner, as the 3MF is.
        if (!geometry.boundingBox) geometry.computeBoundingBox();
        u.printedMinX.value = geometry.boundingBox.min.x;
        u.printedMaxZ.value = geometry.boundingBox.max.z;
        this.requestRender();
        return look.material;
    }

    /* The Printed material: a copy of the paint material with the bands added to its
       shader (its own program cache key, so the plain paint keeps its program), the
       texture and the uniforms it reads. */
    static makePrintedLook(paint) {
        const texture = new THREE.DataTexture(new Float32Array(PRINTED_WIDTH * PRINTED_ROWS * 4),
            PRINTED_WIDTH, PRINTED_ROWS, THREE.RGBAFormat, THREE.FloatType);
        texture.magFilter = texture.minFilter = THREE.NearestFilter;
        texture.generateMipmaps = false;
        // Filled, and sent to the graphics card, by printedMaterialFor (its key starts empty).
        const uniforms = {
            printedBands: { value: texture },
            printedLayer: { value: 0.12 }, printedFirst: { value: 0.2 }, printedUnit: { value: 1 },
            printedDistance: { value: 0 }, printedSeeCpd: { value: 25 }, printedGoneCpd: { value: 50 },
            printedAaFrom: { value: 0.35 }, printedAaTo: { value: 0.7 },
            printedCellWall: { value: 4 }, printedCellTop: { value: 1 }, printedTopNz: { value: 0.7 },
            printedMinX: { value: 0 }, printedMaxZ: { value: 0 }, printedGroove: { value: PRINTED_GROOVE },
        };
        const material = paint.clone();
        material.name = 'printed';
        material.onBeforeCompile = shader => ModelViewer.printedShader(shader, uniforms);
        material.customProgramCacheKey = () => PRINTED_CACHE_KEY;
        return { material, texture, uniforms, key: null };
    }

    /* Add the bands to a MeshStandardMaterial shader. Both anchors or neither: should
       a Three.js upgrade move one, the model shows its predicted colours (a warning in
       the Console) rather than a broken shader, and tests/test_paint_view.cjs fails. */
    static printedShader(shader, uniforms) {
        const vertexAt = '#include <begin_vertex>', fragmentAt = '#include <color_fragment>';
        if (!shader.vertexShader.includes(vertexAt) || !shader.fragmentShader.includes(fragmentAt)) {
            console.warn('The Printed view could not be added to this version of the 3D view: it shows the predicted colours instead.');
            return shader;
        }
        Object.assign(shader.uniforms, uniforms);
        shader.vertexShader = PRINTED_VERTEX_HEAD + shader.vertexShader.replace(vertexAt, `${vertexAt}\n${PRINTED_VERTEX_BODY}`);
        shader.fragmentShader = PRINTED_FRAGMENT_HEAD
            + shader.fragmentShader.replace(fragmentAt, `${fragmentAt}\n${PRINTED_FRAGMENT_BODY}`);
        return shader;
    }

    /* ---------- overhangs (stand.js) ----------
       What would print on thin air, coloured over the model: overhangs red (orange
       where they are nearly steep enough), surfaces close to the limit a soft tint,
       the rest plain grey. See OVERHANG_FRAGMENT_BODY for the rule. `opts`:
       {threshold_deg (the engine's, 5 to 85; 45 when not given), mm_per_unit (what one
       model unit is), plate_mm (how close to the plate counts as on it: the printer's
       layer height, as the engine uses; OVERHANG_PLATE_MM when not given)}.
       It is the viewer's own switch, like the shading mode, not a model's: a reload,
       an undo, a turn and another tab all show it again on whatever model is on screen.
       Returns whether it is on screen now. */
    showOverhangs(opts) {
        this.hideParts();
        const o = opts && typeof opts === 'object' ? opts : {};
        const limits = ModelViewer.overhangLimits(o.threshold_deg);
        const unit = Number(o.mm_per_unit);
        const plate = Number(o.plate_mm);
        this.overhang = { ...limits, mm_per_unit: Number.isFinite(unit) && unit > 0 ? unit : 1,
            plate_mm: Number.isFinite(plate) && plate > 0 ? plate : OVERHANG_PLATE_MM };
        if (this.mesh) this.mesh.material = this.overhangMaterial();
        this.requestRender();
        return !!this.mesh;
    }

    /* Back to whatever would have shown without it: the pieces, the paint (and its
       Printed view), or the shading mode. */
    hideOverhangs() {
        const was = !!this.overhang;
        if (was) this.hideParts();               // else the model would turn solid over them
        this.overhang = null;
        this.clearOverhangIslands();
        if (was && this.mesh) {
            if (this.shellMode && this.shellFaceCounts) this.showShells(this.shellSelected);
            else if (this.paintActive() && !this.shellMode) this.applyPaint();
            else this.mesh.material = this.shellMode ? this.materials.shells : this.materials[this.mode];
        }
        this.requestRender();
    }

    /* The overhang view is wanted and on the model now. */
    overhangActive() {
        const look = this.overhangLook, mesh = this.mesh;   // a read: nothing drawn changes
        return !!(this.overhang && look && mesh && Object.is(mesh.material, look.material));
    }

    /* The threshold made safe, and the two cosines the shader compares a face's
       upward part with: below -limit it is an overhang, below -near close to one. */
    static overhangLimits(thresholdDeg) {
        let t = Number(thresholdDeg);
        if (!Number.isFinite(t) || t <= 0) t = 45;
        t = Math.min(85, Math.max(5, t));
        const rad = d => d * Math.PI / 180;
        return { threshold_deg: t, limit: Math.cos(rad(t)), near: Math.cos(rad(Math.min(89.5, t + OVERHANG_NEAR_DEG))) };
    }

    /* The overhang material, set for the threshold wanted; the mesh is told to give it
       the plate's height before each frame (the rings can turn the model meanwhile). */
    overhangMaterial() {
        const look = this.overhangLook || (this.overhangLook = ModelViewer.makeOverhangLook());
        const o = this.overhang || { ...ModelViewer.overhangLimits(45), mm_per_unit: 1 };
        look.uniforms.overhangLimit.value = o.limit;
        look.uniforms.overhangNear.value = o.near;
        look.plateUnits = (o.plate_mm || OVERHANG_PLATE_MM) / o.mm_per_unit;
        if (this.mesh && this.mesh.onBeforeRender !== look.hook) this.mesh.onBeforeRender = look.hook;
        this.requestRender();
        return look.material;
    }

    /* The material (a plain standard one with the rule added to its shader, its own
       program cache key), its uniforms, and the hook that finds the plate: the lowest
       corner of the model's box as it stands in the world this frame. */
    static makeOverhangLook() {
        const uniforms = {
            overhangLimit: { value: Math.cos(Math.PI / 4) },
            overhangNear: { value: Math.cos((45 + OVERHANG_NEAR_DEG) * Math.PI / 180) },
            overhangFlat: { value: OVERHANG_FLAT_COS },
            overhangFloor: { value: 0 },
            overhangTol: { value: OVERHANG_PLATE_MM },
            // Tuned as linear values, like the rest of this file (linear()); stand.js's key
            // draws the same three from the page's --bad and --warn.
            overhangPlain: { value: linear(0xb9bec6) },
            overhangSoft: { value: linear(0xe3caa2) },
            overhangSteep: { value: linear(0xe27d4a) },
            overhangFlatInk: { value: linear(0xe5534b) },
        };
        const material = new THREE.MeshStandardMaterial({ color: 0xffffff, roughness: 0.7, metalness: 0.0, side: THREE.DoubleSide });
        material.name = 'overhangs';
        material.onBeforeCompile = shader => ModelViewer.overhangShader(shader, uniforms);
        material.customProgramCacheKey = () => OVERHANG_CACHE_KEY;
        const look = { material, uniforms, plateUnits: OVERHANG_PLATE_MM, hook: null };
        const box = new THREE.Box3();
        // Called by the renderer with the mesh as `this`, for whichever material is on it.
        look.hook = function (renderer, scene, camera, geometry, drawn) {
            if (drawn !== material || !geometry) return;
            if (!geometry.boundingBox) geometry.computeBoundingBox();
            box.copy(geometry.boundingBox).applyMatrix4(this.matrixWorld);
            const size = Math.max(box.max.x - box.min.x, box.max.y - box.min.y, box.max.z - box.min.z);
            uniforms.overhangFloor.value = box.min.y;
            uniforms.overhangTol.value = Math.max(look.plateUnits, OVERHANG_PLATE_SHARE * (Number.isFinite(size) ? size : 0));
        };
        return look;
    }

    /* Add the rule to a MeshStandardMaterial shader. Both anchors or neither: should a
       Three.js upgrade move one, the model shows plain grey with a warning in the
       Console, and tests/test_orient_logic.cjs fails. */
    static overhangShader(shader, uniforms) {
        const vertexAt = '#include <begin_vertex>', fragmentAt = '#include <color_fragment>';
        if (!shader.vertexShader.includes(vertexAt) || !shader.fragmentShader.includes(fragmentAt)) {
            console.warn('Overhangs could not be drawn in this version of the 3D view: the model shows plain grey instead.');
            return shader;
        }
        Object.assign(shader.uniforms, uniforms);
        shader.vertexShader = OVERHANG_VERTEX_HEAD + shader.vertexShader.replace(vertexAt, `${vertexAt}\n${OVERHANG_VERTEX_BODY}`);
        shader.fragmentShader = OVERHANG_FRAGMENT_HEAD
            + shader.fragmentShader.replace(fragmentAt, `${fragmentAt}\n${OVERHANG_FRAGMENT_BODY}`);
        return shader;
    }

    /* Mark the islands (engine points, model units, Z up): small dots drawn over
       everything, as the issue markers are, so the ones underneath show too. They
       belong to the model's shape as it is: a reload, a turn or another tab takes them
       away, and the card puts the new ones up. Only while the overhang view is on. */
    showOverhangIslands(points) {
        this.clearOverhangIslands();
        const list = Array.isArray(points) ? points.filter(p => Array.isArray(p) && p.length === 3 && p.every(Number.isFinite)) : [];
        if (!this.overhang || !this.mesh || !this.modelGroup || !list.length) return false;
        const arr = new Float32Array(list.length * 3);
        list.forEach((p, i) => {
            const v = this.toViewer(p);
            arr[i * 3] = v.x; arr[i * 3 + 1] = v.y; arr[i * 3 + 2] = v.z;
        });
        const geometry = new THREE.BufferGeometry();
        geometry.setAttribute('position', new THREE.BufferAttribute(arr, 3));
        const dots = new THREE.Points(geometry, new THREE.PointsMaterial({
            color: linear(0xffe066), size: 7, sizeAttenuation: false, depthTest: false, transparent: true, opacity: 0.95 }));
        dots.renderOrder = 21;
        dots.name = 'overhang-islands';
        this.overhangIslands = dots;
        this.modelGroup.add(dots);
        this.requestRender();
        return true;
    }

    clearOverhangIslands() {
        const dots = this.overhangIslands;
        if (!dots) return;
        if (dots.parent) dots.parent.remove(dots);
        dots.geometry.dispose();
        dots.material.dispose();
        this.overhangIslands = null;
        this.requestRender();
    }

    /* Map a backend (Z-up) point into viewer space. */
    toViewer(p) {
        const v = new THREE.Vector3(p[0], p[1], p[2]);
        v.applyAxisAngle(new THREE.Vector3(1, 0, 0), -Math.PI / 2);
        if (this.modelOffset) v.add(this.modelOffset);
        return v;
    }

    /* Highlight an issue location: points + a translucent "area" sphere, then frame it. */
    highlight(location) {
        this.clearHighlight();
        if (!location || !location.points || !location.points.length || !this.mesh) return;
        this.requestRender();
        const pts = location.points.map(p => this.toViewer(p));
        const radius = this.mesh.geometry.boundingSphere.radius;
        const group = new THREE.Group();

        const arr = new Float32Array(pts.length * 3);
        pts.forEach((v, i) => { arr[i * 3] = v.x; arr[i * 3 + 1] = v.y; arr[i * 3 + 2] = v.z; });
        const pg = new THREE.BufferGeometry();
        pg.setAttribute('position', new THREE.BufferAttribute(arr, 3));
        const dots = new THREE.Points(pg, new THREE.PointsMaterial({ color: linear(0x22d3ee), size: 8, sizeAttenuation: false, depthTest: false }));
        dots.renderOrder = 20;
        group.add(dots);

        // General-area marker so tiny defects are still findable
        const box = new THREE.Box3().setFromPoints(pts);
        const size = new THREE.Vector3();
        box.getSize(size);
        const areaR = Math.max(size.length() * 0.6, radius * 0.04);
        const center = new THREE.Vector3();
        box.getCenter(center);
        const sphere = new THREE.Mesh(new THREE.SphereGeometry(areaR, 24, 16),
            new THREE.MeshBasicMaterial({ color: linear(0x22d3ee), transparent: true, opacity: 0.10, depthWrite: false }));
        sphere.position.copy(center);
        group.add(sphere);
        const ring = new THREE.Mesh(new THREE.SphereGeometry(areaR, 24, 16),
            new THREE.MeshBasicMaterial({ color: linear(0x22d3ee), wireframe: true, transparent: true, opacity: 0.35, depthTest: false }));
        ring.position.copy(center);
        ring.renderOrder = 19;
        group.add(ring);

        this.highlightGroup = group;
        this.modelGroup.add(group);

        // Frame the region, never closer than a quarter of the model
        const frameR = Math.max(areaR * 2.5, radius * 0.25);
        const dist = frameR / Math.sin((this.camera.fov * Math.PI / 180) / 2);
        const dir = new THREE.Vector3().subVectors(this.camera.position, this.controls.target).normalize();
        const worldCenter = this.modelGroup.localToWorld(center.clone());
        this.controls.target.copy(worldCenter);
        this.camera.position.copy(worldCenter).addScaledVector(dir, dist);
        this.controls.update();
    }

    clearHighlight() {
        if (this.highlightGroup) {
            if (this.highlightGroup.parent) this.highlightGroup.parent.remove(this.highlightGroup);
            this.highlightGroup.traverse(o => { if (o.geometry) o.geometry.dispose(); if (o.material) o.material.dispose(); });
            this.highlightGroup = null;
            this.requestRender();
        }
    }

    static partGeometry(shape) {
        const bytes = text => {
            const raw = atob(text), out = new Uint8Array(raw.length);
            for (let i = 0; i < raw.length; i++) out[i] = raw.charCodeAt(i);
            return out.buffer;
        };
        const geometry = new THREE.BufferGeometry();
        geometry.setAttribute('position', new THREE.BufferAttribute(new Float32Array(bytes(shape.vertices)), 3));
        geometry.setIndex(new THREE.BufferAttribute(new Uint32Array(bytes(shape.faces)), 1));
        return geometry;
    }

    // Keep the body visible and share the parts overlay's cleanup on model/view changes.
    showFur(areas, onHidden, cut = false) {
        this.hideParts();
        if (!this.mesh || !this.modelGroup || this.capture || !areas.length) return false;
        const group = new THREE.Group();
        const up = new THREE.Vector3(0, 1, 0);
        const strand = new THREE.Object3D();
        const axis = new THREE.Vector3();
        for (const area of areas) {
            if (area.fuzzy) {
                const material = new THREE.MeshStandardMaterial({ color: area.colour, roughness: 1, flatShading: true,
                    polygonOffset: true, polygonOffsetFactor: -1, polygonOffsetUnits: -2, side: THREE.DoubleSide });
                // A grain fixed to the surface, purely a hint. The slicer supplies the displacement.
                material.onBeforeCompile = shader => {
                    shader.uniforms.furScale = { value: area.unit_mm * 5 };
                    shader.vertexShader = 'varying vec3 furPosition;\n' + shader.vertexShader.replace(
                        '#include <begin_vertex>', '#include <begin_vertex>\nfurPosition = position;');
                    shader.fragmentShader = 'varying vec3 furPosition;\nuniform float furScale;\n' + shader.fragmentShader.replace(
                        '#include <color_fragment>', `#include <color_fragment>
                        vec3 grain = fract(floor(furPosition * furScale) * vec3(.1031, .1030, .0973));
                        grain += dot(grain, grain.yzx + 33.33);
                        diffuseColor.rgb *= .65 + .7 * fract((grain.x + grain.y) * grain.z);`);
                };
                group.add(new THREE.Mesh(ModelViewer.partGeometry(area), material));
                continue;
            }
            const hair = !!(area.wall || area.wall_mesh);
            const segments = hair && cut ? 6 : 1;
            if (hair && !cut) {
                const material = new THREE.MeshStandardMaterial({ color: area.colour, transparent: true, opacity: 0.32, depthWrite: false });
                if (area.wall_mesh) {
                    // A wall that follows the shape all round, as the engine builds it (model units).
                    const geometry = ModelViewer.partGeometry(area.wall_mesh);
                    geometry.computeVertexNormals();
                    material.side = THREE.DoubleSide;
                    group.add(new THREE.Mesh(geometry, material));
                } else {
                    const low = new THREE.Vector3().fromArray(area.wall[0]);
                    const high = new THREE.Vector3().fromArray(area.wall[1]);
                    const size = high.clone().sub(low);
                    const wall = new THREE.Mesh(new THREE.BoxGeometry(size.x, size.y, size.z), material);
                    wall.position.lerpVectors(low, high, 0.5);
                    group.add(wall);
                }
            }
            const geometry = hair ? new THREE.BoxGeometry(area.width, 1, area.height)
                : new THREE.CylinderGeometry(area.tip / 2, area.root / 2, 1, 8);
            const material = new THREE.MeshStandardMaterial({ color: area.colour, roughness: 0.8 });
            const instances = new THREE.InstancedMesh(geometry, material, area.roots.length * segments);
            const pos = new THREE.Vector3();
            const direction = new THREE.Vector3();
            area.roots.forEach((root, i) => {
                pos.fromArray(root);
                direction.fromArray(area.tips[i]).sub(pos);
                const length = direction.length() / segments;
                direction.normalize();
                for (let j = 0; j < segments; j++) {
                    // Illustrative bend after cutting, keeping the strand's arc length.
                    const bend = segments === 1 ? 0 : 0.85 * j / (segments - 1);
                    axis.copy(direction).multiplyScalar(Math.cos(bend));
                    axis.z -= Math.sin(bend);
                    strand.position.copy(pos).addScaledVector(axis, length / 2);
                    strand.scale.y = length;
                    strand.quaternion.setFromUnitVectors(up, axis);
                    strand.updateMatrix();
                    instances.setMatrixAt(i * segments + j, strand.matrix);
                    pos.addScaledVector(axis, length);
                }
            });
            group.add(instances);
        }
        group.rotation.x = -Math.PI / 2;
        if (this.modelOffset) group.position.copy(this.modelOffset);
        this.parts = { group, onHidden };
        this.modelGroup.add(group);
        this.requestRender();
        return true;
    }

    /* ---------- a model in parts, cut open (materials.js) ----------
       The model as a ghost, with its parts solid inside it, each half of itself so that every
       skin shows on the cut. `shapes`: [{vertices, faces (engine coordinates, base64),
       colour}], material_areas.shape. Anything that gives the model another look (a shading
       mode, the pieces, paint, overhangs) or another shape puts them away first, and
       `onHidden` hears of it. Returns whether they are on screen. */
    showParts(shapes, onHidden) {
        this.hideParts();
        if (!this.mesh || !this.modelGroup || this.capture || !Array.isArray(shapes) || !shapes.length) return false;
        const group = new THREE.Group();
        for (const shape of shapes) {
            const geometry = ModelViewer.partGeometry(shape);
            geometry.rotateX(-Math.PI / 2);
            if (this.modelOffset) geometry.translate(this.modelOffset.x, this.modelOffset.y, this.modelOffset.z);
            // Flat: the cut face meets the rest at a sharp edge, and the two share their corners.
            group.add(new THREE.Mesh(geometry, new THREE.MeshStandardMaterial({ roughness: 0.75, metalness: 0,
                color: new THREE.Color().setStyle(shape.colour || '#B9BEC6'), flatShading: true, side: THREE.DoubleSide })));
        }
        const ghost = new THREE.MeshBasicMaterial({ color: linear(0x9fc4ff), transparent: true, opacity: 0.07,
            side: THREE.FrontSide, depthWrite: false });
        this.parts = { group, ghost, onHidden };
        this.modelGroup.add(group);
        this.mesh.material = ghost;
        this.requestRender();
        return true;
    }

    /* The area Smooth keeps to (smooth.js), laid over the model in a see-through accent colour.
       `shape`: {vertices, faces} (engine coordinates, base64), as material_areas.shape gives it.
       It takes the parts' place, so whatever puts them away (another look, another shape) puts
       it away too, and `onHidden` hears of it. Returns whether it is on screen. */
    showArea(shape, onHidden) {
        this.hideParts();
        if (!this.mesh || !this.modelGroup || this.capture || !shape || !shape.faces) return false;
        const geometry = ModelViewer.partGeometry(shape);
        geometry.rotateX(-Math.PI / 2);
        if (this.modelOffset) geometry.translate(this.modelOffset.x, this.modelOffset.y, this.modelOffset.z);
        const group = new THREE.Group();
        group.add(new THREE.Mesh(geometry, new THREE.MeshBasicMaterial({ color: linear(0x22d3ee), transparent: true,
            opacity: 0.35, depthWrite: false, side: THREE.DoubleSide,
            polygonOffset: true, polygonOffsetFactor: -1, polygonOffsetUnits: -2 })));
        this.parts = { group, onHidden };
        this.modelGroup.add(group);
        this.requestRender();
        return true;
    }

    /* The parts on screen in other colours, in the order they were given. Whether there were any. */
    colourParts(colours) {
        if (!this.parts) return false;
        this.parts.group.children.forEach((mesh, n) => { if (colours[n]) mesh.material.color.setStyle(colours[n]); });
        this.requestRender();
        return true;
    }

    hideParts() {
        const was = this.parts;
        if (!was) return;
        this.parts = null;
        if (was.group.parent) was.group.parent.remove(was.group);
        was.group.traverse(o => { if (o.geometry) o.geometry.dispose(); if (o.material) o.material.dispose(); });
        if (this.mesh && this.mesh.material === was.ghost) {
            this.mesh.material = this.overhang ? this.overhangMaterial() : this.underOverhang();
        }
        if (was.ghost) was.ghost.dispose();
        was.group.children.forEach(o => { if (o.isInstancedMesh) o.dispose(); });
        this.requestRender();
        if (was.onHidden) was.onHidden();
    }

    /* ---------- the cut plane (cut.js) ----------
       While the Cut card is open, a sheet in the accent colour shows where the cut
       goes: see-through, a little larger than the model each way, with a thin outline
       drawn over everything so the cut can be seen through the model too. Dragging the
       sheet moves it along its normal, and the card hears of it through onDrag.

       `opts`: normal (engine space, Z up), low (the model's lowest point along that
       normal, engine units), offset (how far from there the plane is), min and max (how
       far a drag may take it, as offsets), onDrag(offset, phase) with phase 'move',
       'end' or 'cancel'. Called again with a new offset, it only moves the sheet. */
    showCutPlane(opts) {
        const n = opts && Array.isArray(opts.normal) ? opts.normal.map(Number) : null;
        const length = n ? Math.hypot(n[0], n[1], n[2]) : 0;
        const low = Number(opts && opts.low), offset = Number(opts && opts.offset);
        if (!this.mesh || !(length > 0) || !Number.isFinite(low) || !Number.isFinite(offset)) {
            this.hideCutPlane();
            return false;
        }
        let cut = this.cutPlane;
        if (!cut) {
            // The page's own accent, as the page draws it: read as sRGB and kept out of
            // the tone mapping, so the sheet is the colour of the card's buttons.
            const colour = ModelViewer.cssColour('--accent', 0xd9a441);
            const fill = new THREE.Mesh(new THREE.PlaneGeometry(1, 1), new THREE.MeshBasicMaterial({
                color: colour, transparent: true, opacity: 0.16, side: THREE.DoubleSide, depthWrite: false, toneMapped: false }));
            fill.renderOrder = 14;
            const corners = new THREE.BufferGeometry().setFromPoints([
                new THREE.Vector3(-0.5, -0.5, 0), new THREE.Vector3(0.5, -0.5, 0),
                new THREE.Vector3(0.5, 0.5, 0), new THREE.Vector3(-0.5, 0.5, 0)]);
            const outline = new THREE.LineLoop(corners, new THREE.LineBasicMaterial({
                color: colour, transparent: true, opacity: 0.9, depthTest: false, toneMapped: false }));
            outline.renderOrder = 15;
            const group = new THREE.Group();
            group.add(fill, outline);
            group.visible = false;
            this.scene.add(group);
            cut = this.cutPlane = { group, fill, outline, opts: null };
        }
        // Worked out in the model's own frame (the one its preview is drawn in), then
        // carried by the model's turn, should a gizmo turn not yet be sent.
        const local = new THREE.Vector3(n[0], n[2], -n[1]).divideScalar(length);   // engine (x, y, z) -> viewer (x, z, -y)
        const geometry = this.mesh.geometry;
        if (!geometry.boundingBox) geometry.computeBoundingBox();
        const box = geometry.boundingBox;
        const size = box.getSize(new THREE.Vector3()), centre = box.getCenter(new THREE.Vector3());
        const turn = new THREE.Quaternion().setFromUnitVectors(new THREE.Vector3(0, 0, 1), local);
        const u = new THREE.Vector3(1, 0, 0).applyQuaternion(turn), v = new THREE.Vector3(0, 1, 0).applyQuaternion(turn);
        const reach = a => Math.abs(a.x) * size.x + Math.abs(a.y) * size.y + Math.abs(a.z) * size.z;
        const pad = Math.max(1, Math.max(reach(u), reach(v)) * 0.08);
        // toViewer() moves every point by modelOffset; along the normal that adds its share.
        const shift = this.modelOffset ? this.modelOffset.dot(local) : 0;
        const level = low + offset + shift;
        const at = centre.clone().addScaledVector(local, level - centre.dot(local));
        this.mesh.updateWorldMatrix(true, false);
        const world = this.mesh.matrixWorld;
        const groupTurn = new THREE.Quaternion();
        world.decompose(new THREE.Vector3(), groupTurn, new THREE.Vector3());
        cut.group.position.copy(at.applyMatrix4(world));
        cut.group.quaternion.copy(groupTurn).multiply(turn);
        cut.group.scale.set(reach(u) + pad * 2, reach(v) + pad * 2, 1);
        cut.group.visible = true;
        cut.axis = local.clone().applyQuaternion(groupTurn);
        cut.opts = {
            normal: n, low, offset,
            min: Number.isFinite(Number(opts.min)) ? Number(opts.min) : 0,
            max: Number.isFinite(Number(opts.max)) ? Number(opts.max) : offset,
            onDrag: typeof opts.onDrag === 'function' ? opts.onDrag : null,
            span: Math.max(reach(local), 1),
        };
        this.requestRender();
        return true;
    }

    /* Take the sheet away (the card closed, another tab, no model). A drag under way is
       dropped, and the view turns again as usual. */
    hideCutPlane() {
        const cut = this.cutPlane;
        if (this.cutDrag) {
            // Ended without a word: whoever hides the sheet already has the last offset.
            this.cutDrag = null;
            this.controls.enabled = true;
            this.renderer.domElement.style.cursor = '';
        }
        if (this.cutHover) {
            this.cutHover = false;
            this.renderer.domElement.style.cursor = '';
        }
        if (!cut) return;
        cut.opts = null;
        if (cut.group.visible) {
            cut.group.visible = false;
            this.requestRender();
        }
    }

    cutPlaneShown() {
        return !!(this.cutPlane && this.cutPlane.group.visible && this.cutPlane.opts);
    }

    /* The page's colour `name` (a CSS custom property of the root), as an sRGB colour. */
    static cssColour(name, fallback) {
        let hex = fallback;
        try {
            const value = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
            const m = /^#([0-9a-f]{6})$/i.exec(value);
            if (m) hex = parseInt(m[1], 16);
        } catch { /* no page to ask: the fallback */ }
        return new THREE.Color().setHex(hex);
    }

    /* Where the cut sheet is under a screen position, when it is the nearest thing
       there: a press on the model in front of the sheet turns the view as usual.
       `exact` asks the model even before its search tree is built (a press); the
       hover leaves the model out until then, rather than build it under the cursor. */
    cutPlaneAt(clientX, clientY, exact) {
        const cut = this.cutPlane;
        if (!cut || !cut.group.visible || !cut.opts) return null;
        const rect = this.renderer.domElement.getBoundingClientRect();
        if (!rect.width || !rect.height) return null;
        const pointer = new THREE.Vector2(
            (clientX - rect.left) / rect.width * 2 - 1,
            -(clientY - rect.top) / rect.height * 2 + 1);
        const ray = new THREE.Raycaster();
        this.camera.updateMatrixWorld();
        cut.group.updateMatrixWorld(true);
        ray.setFromCamera(pointer, this.camera);
        const hit = ray.intersectObject(cut.fill, false)[0];
        if (!hit) return null;
        if (this.mesh && (exact || this.mesh.geometry.boundsTree)) {
            const model = this.hitAt(clientX, clientY);
            if (model && model.distance < hit.distance) return null;
        }
        return hit;
    }

    /* How a drag moves the sheet: the pointer's travel along the normal as it shows on
       screen (`drag.axis`: pixels per millimetre along the normal), added to where the
       drag began and kept within min..max. Pure, so the Node tests can check it. */
    static cutDragOffset(drag, clientX, clientY) {
        const [ax, ay] = drag.axis;
        const k = ax * ax + ay * ay;
        const moved = k > 0 ? ((clientX - drag.x) * ax + (clientY - drag.y) * ay) / k : 0;
        return Math.min(drag.max, Math.max(drag.min, drag.start + moved));
    }

    /* Pixels per millimetre along the sheet's normal, on screen, at the point taken.
       Looking straight along the normal there is nothing to follow on screen; the drag
       then goes up and down the screen instead, the whole way in about two-thirds of it. */
    cutScreenAxis(point) {
        const cut = this.cutPlane;
        const rect = this.renderer.domElement.getBoundingClientRect();
        const w = rect.width || 1, h = rect.height || 1;
        const step = Math.max(1, cut.opts.span / 10);
        const toScreen = p => {
            const q = p.clone().project(this.camera);
            return [(q.x + 1) / 2 * w, (1 - q.y) / 2 * h];
        };
        this.camera.updateMatrixWorld();
        const a = toScreen(point), b = toScreen(point.clone().addScaledVector(cut.axis, step));
        const axis = [(b[0] - a[0]) / step, (b[1] - a[1]) / step];
        const range = Math.max(cut.opts.max - cut.opts.min, 1);
        if (Math.hypot(axis[0], axis[1]) * range < 40) return [0, -(h * 0.66) / range];
        return axis;
    }

    beginCutDrag(e, hit) {
        const o = this.cutPlane.opts;
        this.cutDrag = {
            id: e.pointerId, x: e.clientX, y: e.clientY, start: o.offset, offset: o.offset,
            min: o.min, max: o.max, axis: this.cutScreenAxis(hit.point), onDrag: o.onDrag,
        };
        this.controls.enabled = false;
        this.renderer.domElement.style.cursor = 'grabbing';
        this.requestRender();
    }

    moveCutDrag(clientX, clientY) {
        const drag = this.cutDrag;
        const o = this.cutPlane && this.cutPlane.opts;
        if (!drag || !o) return;
        const offset = ModelViewer.cutDragOffset(drag, clientX, clientY);
        if (offset === drag.offset) return;
        drag.offset = offset;
        // The sheet follows at once; the card rounds the number and may place it again.
        this.showCutPlane({ ...o, offset });
        if (drag.onDrag) drag.onDrag(offset, 'move');
        this.requestRender();
    }

    /* `keep` false (a cancelled pointer, the window losing focus) puts the sheet back
       where the drag began. Safe to call twice: the second finds nothing to end. */
    endCutDrag(keep) {
        const drag = this.cutDrag;
        this.cutDrag = null;
        this.controls.enabled = true;
        if (!drag) return;
        this.renderer.domElement.style.cursor = this.cutHover ? 'grab' : '';
        const o = this.cutPlane && this.cutPlane.opts;
        if (!keep && o && drag.offset !== drag.start) this.showCutPlane({ ...o, offset: drag.start });
        if (drag.onDrag) drag.onDrag(keep ? drag.offset : drag.start, keep ? 'end' : 'cancel');
        this.requestRender();
    }

    /* A plain left press on the sheet drags it; everything else is untouched (a press
       on the model in front of it, on empty space, with a key held, on a gizmo handle,
       or while the colour brush is on). Listens in the capture phase, before piece
       picking, OrbitControls and the gizmos, and stops a press it takes from reaching
       any of them. */
    initCutDrag() {
        const canvas = this.renderer.domElement;
        this.cutPlane = null;
        this.cutDrag = null;
        this.cutHover = false;
        let hoverFrame = 0, hoverAt = null;

        const free = () => !this.brush && !this.capture &&
            !(this.gizmoOn && this.gizmo && (this.gizmo.axis || this.gizmo.dragging)) &&
            !(this.mover && this.mover.object && (this.mover.axis || this.mover.dragging));

        canvas.addEventListener('pointerdown', e => {
            if (this.cutDrag || !this.cutPlaneShown() || !this.cutPlane.opts.onDrag) return;
            if (e.button !== 0 || e.isPrimary === false) return;
            if (e.altKey || e.ctrlKey || e.metaKey || e.shiftKey || !free()) return;
            const hit = this.cutPlaneAt(e.clientX, e.clientY, true);
            if (!hit) return;
            e.preventDefault();
            e.stopImmediatePropagation();
            this.beginCutDrag(e, hit);
            try { canvas.setPointerCapture(e.pointerId); } catch { /* not fatal */ }
        }, true);

        canvas.addEventListener('pointermove', e => {
            const drag = this.cutDrag;
            if (drag && e.pointerId === drag.id) {
                e.stopImmediatePropagation();
                this.moveCutDrag(e.clientX, e.clientY);
                return;
            }
            if (e.buttons || !this.cutPlaneShown() || !this.cutPlane.opts.onDrag) return;
            hoverAt = [e.clientX, e.clientY];
            if (hoverFrame || typeof requestAnimationFrame !== 'function') return;
            hoverFrame = requestAnimationFrame(() => {
                hoverFrame = 0;
                if (this.cutDrag || !hoverAt) return;
                const over = free() && this.cutPlaneShown() && !!this.cutPlaneAt(hoverAt[0], hoverAt[1], false);
                if (over === this.cutHover) return;
                this.cutHover = over;
                canvas.style.cursor = over ? 'grab' : '';
            });
        }, true);

        canvas.addEventListener('pointerup', e => {
            const drag = this.cutDrag;
            if (!drag || e.pointerId !== drag.id) return;
            e.stopImmediatePropagation();
            this.endCutDrag(true);      // first: letting go of the pointer reports a lost capture
            try { canvas.releasePointerCapture(e.pointerId); } catch { /* already gone */ }
        }, true);

        const abandon = e => {
            if (this.cutDrag && (!e || e.pointerId === this.cutDrag.id)) this.endCutDrag(false);
        };
        canvas.addEventListener('pointercancel', abandon, true);
        canvas.addEventListener('lostpointercapture', abandon, true);
        canvas.addEventListener('pointerleave', () => {
            hoverAt = null;
            if (this.cutHover && !this.cutDrag) { this.cutHover = false; if (!this.brush) canvas.style.cursor = ''; }
        });
        if (typeof window !== 'undefined' && window.addEventListener) window.addEventListener('blur', () => abandon(null));
    }

    /* ---------- cuts drawn on the model (draw_cuts.js) ----------
       What the Draw cuts list shows in the view: for each cut the outline of its face,
       its joints as see-through shapes, and for the one being changed a sheet over the
       face with handles to drag. The card works out where everything goes, in the model's
       own coordinates; this draws it, over the model, and says what was dragged.

       `spec`:
         cuts: [{id, stamp, loops: [[[x, y, z], ...]], normal, faint,
                 sheet: {at, u, v, half: [a, b]} | null,
                 face: {vertices: [[x, y, z], ...], faces: [[a, b, c], ...], old} or left out: a curved
                       cut's own face; old: from before its last change, so drawn fainter
                 shapes: [{id, vertices: [x, y, z, ...], faces: [a, b, c, ...], picked, bad}],
                 fan: {at, rim: [[x, y, z], ...]} or left out: how far a posable limb tilts each way}]
               A cut is built again only when its `stamp` changes.
         handles: [{id, look: 'slide'|'tilt'|'joint'|'spin'|'point', kind: 'along'|'face'|'surface', at,
                    along (kind 'along': how far, in the model, one unit of it moves the handle),
                    normal (kind 'face': the plane it is dragged in), from (a line to it), picked, title,
                    label (look 'point': its number), live (it takes presses while clicks are lent: setPointPicker)}]
               One of kind 'surface' is a point on the model and is dragged over it. Behind the model it
               is drawn faintly and cannot be taken hold of.
         line: {a, b} | null      the line being drawn; b may still be missing
         loop: {points: [[x, y, z], ...]} | null   the loop being drawn, its closing side lighter
         onDrag(id, value, phase)  phase 'start', 'move', 'end' or 'cancel'; value the units
               moved (kind 'along') or [x, y, z] moved in the model (kind 'face') since the start; for
               kind 'surface' the point it is at now, or null while it was only pressed. */
    showDrawnCuts(spec) {
        if (!this.mesh || !spec) { this.hideDrawnCuts(); return false; }
        let d = this.drawnCuts;
        if (!d) {
            const group = new THREE.Group();
            group.matrixAutoUpdate = false;
            d = this.drawnCuts = { group, cuts: new Map(), handles: [], handleNodes: new Map(), line: null, loop: null,
                onDrag: null, looks: ModelViewer.drawnLooks() };
        }
        d.onDrag = typeof spec.onDrag === 'function' ? spec.onDrag : null;
        const size = this.modelSize() || 1;

        const wanted = new Set();
        for (const cut of spec.cuts || []) {
            wanted.add(cut.id);
            const had = d.cuts.get(cut.id);
            if (had && had.stamp === cut.stamp) continue;
            if (had) ModelViewer.dropDrawn(had.node);
            const node = ModelViewer.drawnCutNode(cut, size, d.looks);
            d.cuts.set(cut.id, { stamp: cut.stamp, node });
            d.group.add(node);
        }
        for (const [id, had] of d.cuts) {
            if (!wanted.has(id)) { ModelViewer.dropDrawn(had.node); d.cuts.delete(id); }
        }

        if (d.loop) { ModelViewer.dropDrawn(d.loop); d.loop = null; }
        if (spec.loop && spec.loop.points.length > 1) {
            d.loop = ModelViewer.drawnLoopNode(spec.loop.points, d.looks);
            d.group.add(d.loop);
        }

        d.handles = (spec.handles || []).map(h => ({ ...h }));
        this.showDrawnHandles();

        if (d.line) { ModelViewer.dropDrawn(d.line); d.line = null; }
        if (spec.line && spec.line.a) {
            d.line = this.drawnLineNode(spec.line);
            d.group.add(d.line);
        }
        d.shown = true;
        // While pictures are being taken it stays out of them, and comes back after (endCapture).
        d.group.visible = !this.capture;
        if (this.capture && !this.capture.hidden.includes(d.group)) this.capture.hidden.push(d.group);
        this.placeDrawnCuts();
        this.requestRender();
        return true;
    }

    /* Take them away (the card closed, another tab, no model). A drag under way is dropped. */
    hideDrawnCuts() {
        const d = this.drawnCuts;
        this.endDrawnDrag(false);          // the card puts the cut back as it was
        if (this.drawnHover) {             // its words and pointer go with it
            this.drawnHover = null;
            this.renderer.domElement.title = '';
            this.renderer.domElement.style.cursor = this.pointPicker ? 'crosshair' : '';
        }
        if (!d) return;
        for (const had of d.cuts.values()) ModelViewer.dropDrawn(had.node);
        d.cuts.clear();
        for (const node of d.handleNodes.values()) ModelViewer.dropDrawn(node);
        d.handleNodes.clear();
        d.handles = [];
        if (d.line) ModelViewer.dropDrawn(d.line);
        if (d.loop) ModelViewer.dropDrawn(d.loop);
        d.line = d.loop = null;
        d.onDrag = null;
        d.shown = false;
        d.group.visible = false;
        if (this.capture) this.capture.hidden = this.capture.hidden.filter(o => o !== d.group);
        if (d.group.parent) d.group.parent.remove(d.group);
        this.requestRender();
    }

    /* The group hangs on the model, so it turns with it, and takes points as the engine
       gives them: Z up turned to Y up, then the recentring (as toViewer). */
    placeDrawnCuts() {
        const d = this.drawnCuts;
        if (!d || !d.shown || !this.modelGroup) return;
        d.group.matrix.makeRotationX(-Math.PI / 2);
        if (this.modelOffset) d.group.matrix.setPosition(this.modelOffset);
        if (d.group.parent !== this.modelGroup) this.modelGroup.add(d.group);
        d.group.updateMatrixWorld(true);
        this.requestRender();
    }

    /* The colours and materials the drawn cuts share, in the page's own colours. */
    static drawnLooks() {
        const accent = ModelViewer.cssColour('--accent', 0xd9a441);
        const light = ModelViewer.cssColour('--accent-2', 0xf0c364);
        const bad = ModelViewer.cssColour('--bad', 0xe5534b);
        const dark = ModelViewer.cssColour('--bg', 0x111315);
        const over = { transparent: true, depthTest: false, depthWrite: false, toneMapped: false };
        const fill = (color, opacity) => new THREE.MeshBasicMaterial({ ...over, color, opacity, side: THREE.DoubleSide });
        const edge = (color, opacity) => new THREE.LineBasicMaterial({ ...over, color, opacity });
        return {
            ribbon: fill(light, 0.95), ribbonFaint: fill(accent, 0.45),
            fan: fill(light, 0.10), fanEdge: edge(light, 0.75),
            sheet: fill(accent, 0.14), sheetEdge: edge(accent, 0.7),
            joint: fill(accent, 0.30), jointEdge: edge(light, 0.9),
            jointPicked: fill(accent, 0.62), jointPickedEdge: edge(dark, 1),
            jointBad: fill(bad, 0.42), jointBadEdge: edge(bad, 1),
            jointFaint: fill(accent, 0.14), jointFaintEdge: edge(accent, 0.4),
            face: fill(accent, 0.30), faceFaint: fill(accent, 0.10),
            stem: edge(light, 0.9), line: fill(light, 1), lineHidden: fill(light, 0.28),
            closing: fill(light, 0.42), closingHidden: fill(light, 0.16),
            icons: new Map(),
        };
    }

    /* Free a drawn node's geometry and take it out. The materials are shared. */
    static dropDrawn(node) {
        if (!node) return;
        if (node.parent) node.parent.remove(node);
        node.traverse(o => { if (o.geometry && !o.isSprite) o.geometry.dispose(); });
    }

    /* A closed loop as a narrow band: a thin line is one pixel whatever the screen, and
       gets lost on a model. Two bands, one lying in the cut and one standing across it,
       so that it shows from straight on and from the edge. Returns a geometry. */
    static drawnBand(loops, normal, width) {
        const positions = [], index = [];
        const n = new THREE.Vector3(...normal).normalize();
        const p = new THREE.Vector3(), q = new THREE.Vector3(), side = new THREE.Vector3(), w = width / 2;
        for (const loop of loops || []) {
            const count = loop.length;
            if (count < 2) continue;
            const base = positions.length / 3;
            for (let i = 0; i < count; i++) {
                p.fromArray(loop[(i + count - 1) % count]);
                q.fromArray(loop[(i + 1) % count]);
                side.subVectors(q, p).cross(n);
                if (side.lengthSq() > 0) side.normalize(); else side.set(0, 0, 0);
                const at = loop[i];
                for (const [d, k] of [[side, -w], [side, w], [n, -w], [n, w]]) {
                    positions.push(at[0] + d.x * k, at[1] + d.y * k, at[2] + d.z * k);
                }
                const a = base + i * 4, b = base + ((i + 1) % count) * 4;
                index.push(a, a + 1, b, a + 1, b + 1, b, a + 2, a + 3, b + 2, a + 3, b + 3, b + 2);
            }
        }
        const g = new THREE.BufferGeometry();
        g.setAttribute('position', new THREE.BufferAttribute(new Float32Array(positions), 3));
        g.setIndex(index);
        return g;
    }

    /* One cut: its outline, its joints, and the sheet when it is the one being changed. */
    static drawnCutNode(cut, size, looks) {
        const node = new THREE.Group();
        const add = (object, order) => { object.renderOrder = order; object.frustumCulled = false; node.add(object); };
        if (cut.sheet) {
            const { at, u, v, half } = cut.sheet;
            const corner = (a, b) => new THREE.Vector3(
                at[0] + u[0] * a * half[0] + v[0] * b * half[1],
                at[1] + u[1] * a * half[0] + v[1] * b * half[1],
                at[2] + u[2] * a * half[0] + v[2] * b * half[1]);
            const g = new THREE.BufferGeometry().setFromPoints([corner(-1, -1), corner(1, -1), corner(1, 1), corner(-1, 1)]);
            g.setIndex([0, 1, 2, 0, 2, 3]);
            add(new THREE.Mesh(g, looks.sheet), 21);
            add(new THREE.LineLoop(g.clone().setIndex(null), looks.sheetEdge), 22);
        }
        if (cut.face) {
            const g = new THREE.BufferGeometry();
            g.setAttribute('position', new THREE.BufferAttribute(new Float32Array(cut.face.vertices.flat()), 3));
            g.setIndex(cut.face.faces.flat());
            add(new THREE.Mesh(g, cut.faint || cut.face.old ? looks.faceFaint : looks.face), 21);
        }
        if (cut.loops && cut.loops.length) {
            const band = ModelViewer.drawnBand(cut.loops, cut.normal, size * (cut.faint ? 0.003 : 0.0045));
            add(new THREE.Mesh(band, cut.faint ? looks.ribbonFaint : looks.ribbon), 23);
        }
        if (cut.fan) {
            // How far the limb can lean each way: a faint cup from the ball, and the line round its rim.
            const rim = cut.fan.rim.map(p => new THREE.Vector3(...p));
            const g = new THREE.BufferGeometry().setFromPoints([new THREE.Vector3(...cut.fan.at), ...rim]);
            g.setIndex(rim.flatMap((_, i) => [0, i + 1, (i + 1) % rim.length + 1]));
            add(new THREE.Mesh(g, looks.fan), 20);
            add(new THREE.LineLoop(new THREE.BufferGeometry().setFromPoints(rim), looks.fanEdge), 22);
        }
        for (const shape of cut.shapes || []) {
            const g = new THREE.BufferGeometry();
            g.setAttribute('position', new THREE.BufferAttribute(new Float32Array(shape.vertices), 3));
            g.setIndex(Array.from(shape.faces));
            const look = shape.bad ? 'jointBad' : cut.faint ? 'jointFaint' : shape.picked ? 'jointPicked' : 'joint';
            add(new THREE.Mesh(g, looks[look]), 24);
            add(new THREE.LineSegments(new THREE.EdgesGeometry(g, 35), looks[`${look}Edge`]), 25);
        }
        return node;
    }

    /* The line being drawn: a dot at each end and a rod between, as thick on screen
       however far away the model is. */
    drawnLineNode(line) {
        const node = new THREE.Group();
        const looks = this.drawnCuts.looks;
        const a = new THREE.Vector3(...line.a);
        const b = line.b ? new THREE.Vector3(...line.b) : null;
        const pixel = this.drawnPixel(line.a);
        const dot = at => {
            const m = new THREE.Mesh(new THREE.SphereGeometry(pixel * 5, 16, 12), looks.line);
            m.position.copy(at);
            m.renderOrder = 27;
            node.add(m);
        };
        dot(a);
        if (b) {
            dot(b);
            const along = new THREE.Vector3().subVectors(b, a), length = along.length();
            if (length > 0) {
                const rod = new THREE.Mesh(new THREE.CylinderGeometry(pixel * 1.5, pixel * 1.5, length, 8, 1, true), looks.line);
                rod.position.copy(a).addScaledVector(along, 0.5);
                rod.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), along.normalize());
                rod.renderOrder = 26;
                node.add(rod);
            }
        }
        this.requestRender();
        return node;
    }

    /* The loop being drawn: a rod from each point to the next, and back to the first. Each rod is in
       two halves, so that one going round behind the model fades on the way (turnDrawnLoop). */
    static drawnLoopNode(points, looks) {
        const node = new THREE.Group();
        const rod = new THREE.CylinderGeometry(1, 1, 1, 6, 1, true);
        const half = (from, to, point, closing) => {
            const along = new THREE.Vector3().subVectors(to, from), length = along.length();
            if (!(length > 0)) return;
            const m = new THREE.Mesh(rod, closing ? looks.closing : looks.line);
            m.position.copy(from).addScaledVector(along, 0.5);
            m.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), along.normalize());
            m.scale.set(1, length, 1);
            m.renderOrder = 26;
            m.userData = { point, closing };
            node.add(m);
        };
        const at = points.map(p => new THREE.Vector3(...p));
        // Two points make one line, not one there and one back.
        for (let i = 0; i < (at.length > 2 ? at.length : 1); i++) {
            const next = (i + 1) % at.length, middle = at[i].clone().lerp(at[next], 0.5);
            half(at[i], middle, i, next === 0);
            half(middle, at[next], next, next === 0);
        }
        return node;
    }

    /* The loop's rods, as thick on screen at any zoom, and faint at the points behind the model. */
    turnDrawnLoop() {
        const d = this.drawnCuts;
        if (!d || !d.loop) return;
        const hidden = new Set();
        for (const h of d.handles) if (h.kind === 'surface' && h.hidden) hidden.add(h.id);
        for (const m of d.loop.children) {
            const behind = hidden.has(`point:${m.userData.point}`);
            const r = this.drawnPixel(m.position.toArray()) * 1.5;
            m.material = m.userData.closing ? (behind ? d.looks.closingHidden : d.looks.closing) : behind ? d.looks.lineHidden : d.looks.line;
            m.scale.x = m.scale.z = r;
        }
        this.requestRender();
    }

    /* Whether nothing of the model stands between the eye and a point on it. Without the search tree
       this would take too long on a big model: every point counts as seen until it is there. */
    drawnSeen(point) {
        const geometry = this.mesh.geometry;
        if (!geometry.boundsTree) {
            if (!THREE.MeshBVH || geometry.userData.noPickTree) return true;
            if (typeof setTimeout === 'function') {
                if (!geometry.userData.treeAsked) {
                    geometry.userData.treeAsked = true;
                    setTimeout(() => {
                        geometry.userData.treeAsked = false;
                        if (this.mesh && this.mesh.geometry === geometry && this.pickTree()) this.turnDrawnHandles();
                    }, 30);
                }
                return true;
            }
            if (!this.pickTree()) return true;
        }
        const eye = this.camera.position, at = this.drawnWorld(point);
        const way = at.clone().sub(eye), far = way.length();
        // The point is on the model itself, or just inside the reduced one on screen: not in its own way.
        const clear = Math.max(this.drawnPixel(point) * 6, this.modelSize() * 0.006);
        if (!(far > clear)) return true;
        this.mesh.updateWorldMatrix(true, false);
        const ray = new THREE.Raycaster(eye.clone(), way.divideScalar(far), 0, far - clear);
        this.mesh.raycast = THREE.acceleratedRaycast;
        ray.firstHitOnly = true;
        return !ray.intersectObject(this.mesh, false).length;
    }

    /* How long one pixel of the screen is, in model units, at a point of the model. */
    drawnPixel(point) {
        const h = this.renderer.domElement.clientHeight || 600;
        this.camera.updateMatrixWorld();
        const depth = -this.drawnWorld(point).applyMatrix4(this.camera.matrixWorldInverse).z;
        return Math.max(depth, 1e-6) * 2 * Math.tan(this.camera.fov * Math.PI / 360) / h;
    }

    /* A point of the model (engine coordinates) in the scene, turned as the model is. */
    drawnWorld(point) {
        const v = this.toViewer(point);
        if (!this.modelGroup) return v;
        this.modelGroup.updateWorldMatrix(true, false);
        return v.applyMatrix4(this.modelGroup.matrixWorld);
    }

    /* Where a point of the model is on the screen: [x, y] in page pixels, or null behind. */
    drawnScreen(point) {
        const rect = this.renderer.domElement.getBoundingClientRect();
        this.camera.updateMatrixWorld();
        const q = this.drawnWorld(point).project(this.camera);
        if (!(q.z < 1)) return null;
        return [rect.left + (q.x + 1) / 2 * rect.width, rect.top + (1 - q.y) / 2 * rect.height];
    }

    /* A handle's picture, the same size on screen at any zoom. Drawn here, so there is no
       file to fetch; null where there is no page to draw on (the Node tests). */
    static drawnIcon(look, picked, looks, label = '', faint = false) {
        const key = `${look}${label}${picked ? '+' : ''}${faint ? '-' : ''}`;
        if (looks.icons.has(key)) return looks.icons.get(key);
        let map = null;
        if (typeof document !== 'undefined' && document.createElement) {
            const colour = name => `#${ModelViewer.cssColour(name, 0xe6e8eb).getHexString()}`;
            const c = document.createElement('canvas');
            c.width = c.height = 64;
            const g = c.getContext('2d');
            g.translate(32, 32);
            g.beginPath();
            g.arc(0, 0, 27, 0, Math.PI * 2);
            g.fillStyle = picked ? colour('--accent') : colour('--bg');
            g.fill();
            g.lineWidth = 5;
            g.strokeStyle = picked ? colour('--text') : colour('--accent-2');
            g.stroke();
            g.strokeStyle = g.fillStyle = picked ? colour('--bg') : colour('--text');
            g.lineWidth = 5;
            g.lineCap = 'round';
            const tip = (x, y, turn) => {
                g.save();
                g.translate(x, y);
                g.rotate(turn);
                g.beginPath(); g.moveTo(0, -8); g.lineTo(8, 5); g.lineTo(-8, 5); g.closePath(); g.fill();
                g.restore();
            };
            if (look === 'point') {
                g.font = `700 ${String(label).length > 1 ? 30 : 36}px system-ui, sans-serif`;
                g.textAlign = 'center';
                g.textBaseline = 'middle';
                g.fillText(String(label), 0, 2);
            } else if (look === 'slide') {
                g.beginPath(); g.moveTo(0, -8); g.lineTo(0, 8); g.stroke();
                tip(0, -11, 0); tip(0, 11, Math.PI);
            } else if (look === 'joint') {
                g.beginPath(); g.moveTo(0, -8); g.lineTo(0, 8); g.moveTo(-8, 0); g.lineTo(8, 0); g.stroke();
                for (const [x, y, t] of [[0, -14, 0], [14, 0, Math.PI / 2], [0, 14, Math.PI], [-14, 0, -Math.PI / 2]]) {
                    g.save(); g.translate(x, y); g.rotate(t);
                    g.beginPath(); g.moveTo(0, -4); g.lineTo(5, 3); g.lineTo(-5, 3); g.closePath(); g.fill(); g.restore();
                }
            } else {
                // Tilt: part of a turn; spin: nearly a whole one.
                const from = look === 'tilt' ? -2.5 : -2.2, to = look === 'tilt' ? -0.65 : 2.6, r = look === 'tilt' ? 16 : 13;
                const dy = look === 'tilt' ? 8 : 0;
                g.beginPath(); g.arc(0, dy, r, from, to); g.stroke();
                tip(r * Math.cos(to), dy + r * Math.sin(to), to + Math.PI);
                if (look === 'tilt') tip(r * Math.cos(from), dy + r * Math.sin(from), from);
            }
            map = new THREE.CanvasTexture(c);
            map.colorSpace = THREE.SRGBColorSpace;
        }
        const material = new THREE.SpriteMaterial({ map, sizeAttenuation: false, depthTest: false, depthWrite: false,
            transparent: true, toneMapped: false, opacity: faint ? 0.35 : 1 });
        looks.icons.set(key, material);
        return material;
    }

    /* The handles, kept by id so that the one under the pointer is never swapped mid-drag. */
    showDrawnHandles() {
        const d = this.drawnCuts;
        const wanted = new Set();
        for (const h of d.handles) {
            wanted.add(h.id);
            let node = d.handleNodes.get(h.id);
            if (!node) {
                node = new THREE.Group();
                node.add(new THREE.Sprite(ModelViewer.drawnIcon(h.look, false, d.looks, h.label)));
                const stem = new THREE.Line(new THREE.BufferGeometry().setFromPoints([new THREE.Vector3(), new THREE.Vector3()]), d.looks.stem);
                stem.frustumCulled = false;
                stem.renderOrder = 26;
                node.add(stem);
                d.handleNodes.set(h.id, node);
                d.group.add(node);
            }
            const [sprite, stem] = node.children;
            this.dressDrawnHandle(h, sprite);
            sprite.position.set(...h.at);
            stem.visible = !!h.from;
            if (h.from) {
                const pos = stem.geometry.getAttribute('position');
                pos.setXYZ(0, ...h.from);
                pos.setXYZ(1, ...h.at);
                pos.needsUpdate = true;
            }
        }
        for (const [id, node] of d.handleNodes) {
            if (!wanted.has(id)) { ModelViewer.dropDrawn(node); d.handleNodes.delete(id); }
        }
        this.sizeDrawnHandles();
        this.turnDrawnHandles();
        this.requestRender();
    }

    /* Its picture: lit while it is picked, held or under the pointer, faint behind the model. */
    dressDrawnHandle(h, sprite) {
        const lit = !!h.picked || (this.drawnDrag && this.drawnDrag.id === h.id) || this.drawnHover === h.id;
        sprite.material = ModelViewer.drawnIcon(h.look, lit, this.drawnCuts.looks, h.label, !!h.hidden);
        sprite.renderOrder = h.hidden ? 29 : lit ? 31 : 30;
        this.requestRender();
    }

    /* A joint slides about on the cut face, so while the face is seen from its edge there is
       nowhere to slide it: its handle is put away until the view is turned. A point on the far
       side of the model goes faint until the view is turned to it. */
    turnDrawnHandles() {
        const d = this.drawnCuts;
        if (!d || !this.mesh || !d.handles.length) return;
        this.camera.updateMatrixWorld();
        for (const h of d.handles) {
            const node = d.handleNodes.get(h.id);
            if (node && h.kind === 'surface') {
                const hidden = !(this.drawnDrag && this.drawnDrag.id === h.id) && !this.drawnSeen(h.at);
                if (!!h.hidden !== hidden) { h.hidden = hidden; this.dressDrawnHandle(h, node.children[0]); }
            }
            if (!node || h.kind !== 'face') continue;
            const look = this.lookAlong(h.at);
            const on = Math.abs(h.normal[0] * look[0] + h.normal[1] * look[1] + h.normal[2] * look[2]) > 0.12
                || !!(this.drawnDrag && this.drawnDrag.id === h.id);
            if (node.visible !== on) { node.visible = on; this.requestRender(); }
        }
        this.turnDrawnLoop();
    }

    /* A handle is 26 pixels across, a numbered point 20. Their size is a share of the view's height, so a view
       made taller or shorter sizes them again. */
    sizeDrawnHandles() {
        const d = this.drawnCuts;
        if (!d) return;
        const h = this.renderer.domElement.clientHeight || 600;
        const pixel = 2 * Math.tan(this.camera.fov * Math.PI / 360) / h;
        for (const handle of d.handles) {
            const s = (handle.look === 'point' ? 20 : 26) * pixel, node = d.handleNodes.get(handle.id);
            if (node) node.children[0].scale.set(s, s, 1);
        }
        this.requestRender();
    }

    /* The handle under a screen position: the nearest within 16 pixels, 11 for a numbered point
       (they can stand close together), or null. */
    drawnHandleAt(clientX, clientY) {
        const d = this.drawnCuts;
        if (!d || !d.group.visible || !d.onDrag || !this.mesh) return null;
        let best = null, most = 16;
        for (const h of d.handles) {
            const node = d.handleNodes.get(h.id);
            if (h.hidden || (node && !node.visible)) continue;
            const at = this.drawnScreen(h.at);
            const far = at ? Math.hypot(at[0] - clientX, at[1] - clientY) : Infinity;
            if (far <= most && (h.look !== 'point' || far <= 11)) { best = h; most = far; }
        }
        return best;
    }

    /* Pixels on screen for one unit of a handle that moves along a line. Where the line
       runs nearly straight at the eye there is nothing on screen to follow: the drag
       then goes up and down the screen instead, as far as it would seen from the side. */
    drawnScreenAxis(handle) {
        const along = handle.along || [0, 0, 1];
        const length = Math.hypot(...along);
        if (!(length > 0)) return [0, 0];
        const pixel = this.drawnPixel(handle.at);
        const step = pixel * 10 / length;       // about ten pixels, seen from the side
        const a = this.drawnScreen(handle.at);
        const b = this.drawnScreen(handle.at.map((v, i) => v + along[i] * step));
        const plain = length / pixel;
        const axis = a && b ? [(b[0] - a[0]) / step, (b[1] - a[1]) / step] : [0, 0];
        return Math.hypot(...axis) < plain * 0.2 ? [0, -plain] : axis;
    }

    /* Where the pointer meets the plane a 'face' handle moves in, in the model's
       coordinates; null when the plane is seen from its edge, or is behind. */
    drawnFacePoint(handle, clientX, clientY) {
        const rect = this.renderer.domElement.getBoundingClientRect();
        if (!rect.width || !rect.height) return null;
        this.camera.updateMatrixWorld();
        const ray = new THREE.Raycaster();
        ray.setFromCamera(new THREE.Vector2((clientX - rect.left) / rect.width * 2 - 1,
            -(clientY - rect.top) / rect.height * 2 + 1), this.camera);
        const at = this.drawnWorld(handle.at);
        const n = this.drawnWorld(handle.at.map((v, i) => v + handle.normal[i])).sub(at).normalize();
        const facing = ray.ray.direction.dot(n);
        if (Math.abs(facing) < 0.06) return null;
        const t = at.sub(ray.ray.origin).dot(n) / facing;
        if (!(t > 0)) return null;
        return this.toModel(ray.ray.origin.clone().addScaledVector(ray.ray.direction, t));
    }

    beginDrawnDrag(e, handle) {
        this.drawnDrag = {
            id: handle.id, pointer: e.pointerId, x: e.clientX, y: e.clientY, handle, value: null,
            axis: handle.kind === 'along' ? this.drawnScreenAxis(handle) : null,
            from: handle.kind === 'face' ? this.drawnFacePoint(handle, e.clientX, e.clientY) : null,
            // Taken hold of beside its middle, a point keeps that far from the pointer.
            off: handle.kind === 'surface' ? (this.drawnScreen(handle.at) || [e.clientX, e.clientY]).map((v, i) => v - [e.clientX, e.clientY][i]) : null,
        };
        this.controls.enabled = false;
        this.renderer.domElement.style.cursor = 'grabbing';
        if (this.drawnCuts.onDrag) this.drawnCuts.onDrag(handle.id, ModelViewer.drawnStill(handle), 'start');
        this.requestRender();
    }

    /* What a handle only pressed says: no way at all, or for a point that it has not been moved. */
    static drawnStill(handle) { return handle.kind === 'face' ? [0, 0, 0] : handle.kind === 'surface' ? null : 0; }

    /* How far a drag has gone: units along the handle's line. Pure, for the Node tests. */
    static drawnTravel(axis, dx, dy) {
        const k = axis[0] * axis[0] + axis[1] * axis[1];
        return k > 0 ? (dx * axis[0] + dy * axis[1]) / k : 0;
    }

    moveDrawnDrag(clientX, clientY) {
        const drag = this.drawnDrag;
        if (!drag || !this.drawnCuts) return;
        let value;
        if (drag.handle.kind === 'face') {
            const now = this.drawnFacePoint(drag.handle, clientX, clientY);
            if (!now) return;
            if (!drag.from) drag.from = now;
            value = now.map((v, i) => v - drag.from[i]);
        } else if (drag.handle.kind === 'surface') {
            // A hand is never quite still: a few pixels are a click, and the point stays.
            if (!drag.value && Math.hypot(clientX - drag.x, clientY - drag.y) < 4) return;
            // Off the model it waits where it last was on it. On it, it follows the surface under the pointer,
            // unless that is four times further than the pointer went: then another in front has come between.
            const was = drag.value || drag.handle.at;
            const went = Math.hypot(clientX - (drag.lastX ?? drag.x), clientY - (drag.lastY ?? drag.y));
            drag.lastX = clientX; drag.lastY = clientY;
            const now = this.modelPointAt(clientX + drag.off[0], clientY + drag.off[1], was, 4 * Math.max(went, 4) * this.drawnPixel(was));
            value = now ? now.point : drag.value || drag.handle.at.slice();
        } else value = ModelViewer.drawnTravel(drag.axis, clientX - drag.x, clientY - drag.y);
        drag.value = value;
        if (this.drawnCuts.onDrag) this.drawnCuts.onDrag(drag.id, value, 'move');
        this.requestRender();
    }

    /* `keep` false: Esc, a cancelled pointer or the window losing focus; the card puts the
       cut back as it was. Safe to call twice: the second finds nothing to end. */
    endDrawnDrag(keep) {
        const drag = this.drawnDrag;
        if (!drag) return false;
        this.drawnDrag = null;
        this.controls.enabled = true;
        this.renderer.domElement.style.cursor = this.pointPicker ? 'crosshair' : '';
        const value = drag.value === null ? ModelViewer.drawnStill(drag.handle) : drag.value;
        if (this.drawnCuts && this.drawnCuts.onDrag) this.drawnCuts.onDrag(drag.id, value, keep ? 'end' : 'cancel');
        this.requestRender();
        return true;
    }

    /* While a line is being drawn, `fn` hears where the pointer is on the model: a point,
       or the point level with the first click when it is off the model. Never while a
       button is down: that is the view being turned. null stops it. */
    setLineHover(fn) {
        this.lineHover = typeof fn === 'function' ? fn : null;
    }

    /* The point of the model under a screen position or, for a click that only just
       missed the edge of a limb, the nearest one within `reach` pixels; or null. */
    nearModelPoint(clientX, clientY, reach = 24) {
        const hit = this.modelPointAt(clientX, clientY);
        if (hit) return hit.point;
        for (let r = 4; r <= reach; r += 4) {
            for (let k = 0; k < 12; k++) {
                const a = k * Math.PI / 6;
                const near = this.modelPointAt(clientX + r * Math.cos(a), clientY + r * Math.sin(a));
                if (near) return near.point;
            }
        }
        return null;
    }

    /* The point under the pointer that is as far away as `point` (model coordinates). */
    levelPoint(clientX, clientY, point) {
        const look = this.camera.getWorldDirection(new THREE.Vector3());
        const eye = this.drawnWorld(point).add(look);
        const ahead = this.toModel(eye);
        return this.drawnFacePoint({ at: point, normal: ahead.map((v, i) => v - point[i]) }, clientX, clientY);
    }

    /* The direction the person looks along to see `point`, in the model's coordinates,
       length 1. A plane through this and a line drawn on the screen lies under that line. */
    lookAlong(point) {
        const eye = this.toModel(this.camera.position);
        const d = point.map((v, i) => v - eye[i]);
        const length = Math.hypot(...d);
        return length > 0 ? d.map(v => v / length) : [0, 0, -1];
    }

    /* The way the view faces, in the model's coordinates, length 1. A line drawn upright in
       the Front view is then an upright cut wherever on the screen it is drawn; along the line
       of sight to it (lookAlong) it would lean by how far from the middle it is. */
    lookAhead() {
        const eye = this.camera.position;
        const from = this.toModel(eye), to = this.toModel(eye.clone().add(this.camera.getWorldDirection(new THREE.Vector3())));
        const d = to.map((v, i) => v - from[i]);
        const length = Math.hypot(...d);
        return length > 0 ? d.map(v => v / length) : [0, 0, -1];
    }

    /* The handles take a plain left press; everything else is untouched. Listens in the
       capture phase, before piece picking and the view's own controls, like initCutDrag. */
    initDrawnCuts() {
        const canvas = this.renderer.domElement;
        this.drawnCuts = null;
        this.drawnDrag = null;
        this.drawnHover = null;
        this.lineHover = null;
        let frame = 0, latest = null;

        // While clicks are lent to something (setPointPicker) only its own handles are live.
        const free = handle => !!handle && !this.brush && !this.capture && (!this.pointPicker || !!handle.live) &&
            !(this.gizmoOn && this.gizmo && (this.gizmo.axis || this.gizmo.dragging)) &&
            !(this.mover && this.mover.object && (this.mover.axis || this.mover.dragging));

        // Moves come faster than frames: only the last of each frame is worked out.
        const perFrame = work => {
            latest = work;
            if (frame) return;
            frame = requestAnimationFrame(() => {
                frame = 0;
                const todo = latest;
                latest = null;
                if (todo) todo();
            });
        };
        const overHandle = handle => {
            const id = handle ? handle.id : null;
            if (id === this.drawnHover) {       // another cut's handle can have the same name
                const title = handle && handle.title ? handle.title : '';
                if (id && canvas.title !== title) canvas.title = title;
                return;
            }
            const was = this.drawnHover;
            this.drawnHover = id;
            canvas.style.cursor = id ? 'grab' : this.pointPicker ? 'crosshair' : '';
            canvas.title = handle && handle.title ? handle.title : '';
            if (this.drawnCuts && (was || id)) this.showDrawnHandles();
        };

        canvas.addEventListener('pointerdown', e => {
            if (this.drawnDrag || e.button !== 0 || e.isPrimary === false) return;
            if (e.altKey || e.ctrlKey || e.metaKey || e.shiftKey) return;
            const handle = this.drawnHandleAt(e.clientX, e.clientY);
            if (!free(handle)) return;
            e.preventDefault();
            e.stopImmediatePropagation();
            this.beginDrawnDrag(e, handle);
            try { canvas.setPointerCapture(e.pointerId); } catch { /* not fatal */ }
        }, true);

        canvas.addEventListener('pointermove', e => {
            const x = e.clientX, y = e.clientY;
            if (this.drawnDrag) {
                if (e.pointerId !== this.drawnDrag.pointer) return;
                e.stopImmediatePropagation();
                perFrame(() => this.moveDrawnDrag(x, y));
                return;
            }
            if (e.buttons) return;
            if (this.lineHover) perFrame(() => { if (this.lineHover) this.lineHover(x, y); });
            else if (this.drawnCuts && this.drawnCuts.handles.length) {
                perFrame(() => {
                    if (this.drawnDrag) return;
                    const handle = this.drawnHandleAt(x, y);
                    overHandle(free(handle) ? handle : null);
                });
            }
        }, true);

        canvas.addEventListener('pointerup', e => {
            if (!this.drawnDrag || e.pointerId !== this.drawnDrag.pointer) return;
            e.stopImmediatePropagation();
            latest = null;
            this.moveDrawnDrag(e.clientX, e.clientY);       // where it was let go, not a frame before
            this.endDrawnDrag(true);
            try { canvas.releasePointerCapture(e.pointerId); } catch { /* already gone */ }
        }, true);

        const abandon = e => {
            if (this.drawnDrag && (!e || e.pointerId === this.drawnDrag.pointer)) { latest = null; this.endDrawnDrag(false); }
        };
        canvas.addEventListener('pointercancel', abandon, true);
        canvas.addEventListener('lostpointercapture', abandon, true);
        canvas.addEventListener('pointerleave', () => { if (!this.drawnDrag && this.drawnHover) overHandle(null); });
        if (typeof window !== 'undefined' && window.addEventListener) window.addEventListener('blur', () => abandon(null));
    }

    /* Preset camera views. */
    setView(name) {
        if (!this.mesh) return;
        const s = this.worldSphere();
        const dist = s.radius / Math.sin((this.camera.fov * Math.PI / 180) / 2) * 1.15;
        const dirs = {
            top: [0, 1, 0.0001], bottom: [0, -1, 0.0001], front: [0, 0, 1], back: [0, 0, -1],
            left: [-1, 0, 0], right: [1, 0, 0], iso: [0.6, 0.5, 0.75],
        };
        const d = new THREE.Vector3(...(dirs[name] || dirs.iso)).normalize();
        this.camera.position.copy(s.center).addScaledVector(d, dist);
        this.controls.target.copy(s.center);
        this.controls.update();
        this.requestRender();
    }

    /* Interactive rotation gizmo. Rotation happens instantly in the viewport;
       the backend is synced afterwards via onRotate (no geometry round-trip). */
    attachGizmo(on) {
        this.gizmoOn = on;
        if (!this.gizmo) {
            this.gizmo = new THREE.TransformControls(this.camera, this.renderer.domElement);
            this.gizmo.setMode('rotate');
            this.gizmo.setSpace('world');
            this.gizmo.addEventListener('change', () => { this.requestRender(); });
            this.gizmo.addEventListener('dragging-changed', e => { this.controls.enabled = !e.value; });
            this.gizmo.addEventListener('mouseUp', () => {
                if (this.onRotate) this.onRotate(this.modelMatrix());
            });
            // Since r169 the controls are not themselves in the scene; what draws is their helper.
            this.scene.add(this.gizmo.getHelper());
        }
        this.gizmo.enabled = !this.turnHolds;
        if (on && this.modelGroup) {
            this.gizmo.attach(this.modelGroup);
            this.gizmo.size = 0.8;
        } else {
            this.gizmo.detach();
        }
        this.requestRender();
        return this.gizmoOn;
    }

    /* Which pieces fall inside a rectangle drawn on screen.

       A piece counts as caught the moment any one of its points lands in the box —
       the "touch" rule a modelling program uses — because a rubber band that
       demanded a whole piece be enclosed would refuse everything on a zoomed-in
       model, which is exactly when one is most wanted.

       The search stops at the first point found inside each piece, so the usual case
       costs almost nothing; only a drag that catches nothing pays for projecting
       every vertex. */
    piecesInBox(left, top, right, bottom) {
        const found = new Set();
        if (!this.mesh || !this.shellFaceCounts) return found;
        const rect = this.renderer.domElement.getBoundingClientRect();
        if (!rect.width || !rect.height) return found;

        this.camera.updateMatrixWorld();
        this.mesh.updateWorldMatrix(true, false);
        const world = this.mesh.matrixWorld;
        const tree = this.pickTree();
        if (tree) return this.piecesInBoxByTree(tree, rect, left, top, right, bottom);

        const position = this.mesh.geometry.getAttribute('position');
        const index = this.mesh.geometry.getIndex().array;
        const point = new THREE.Vector3();

        let face = 0;
        this.shellFaceCounts.forEach((count, piece) => {
            const end = face + count;
            for (let f = face; f < end && !found.has(piece); f++) {
                for (let corner = 0; corner < 3; corner++) {
                    const v = index[f * 3 + corner];
                    point.set(position.getX(v), position.getY(v), position.getZ(v))
                        .applyMatrix4(world).project(this.camera);
                    // Behind the camera, projection folds a point back into view.
                    if (point.z < -1 || point.z > 1) continue;
                    const x = rect.left + (point.x * 0.5 + 0.5) * rect.width;
                    const y = rect.top + (-point.y * 0.5 + 0.5) * rect.height;
                    if (x >= left && x <= right && y >= top && y <= bottom) {
                        found.add(piece);
                        break;
                    }
                }
            }
            face = end;
        });
        return found;
    }


    /* The same answer as the loop above, found through the search tree.

       The rectangle on screen is a thin pyramid in space — the camera's own view
       volume, cropped to the box. Expressed in the mesh's own coordinates, whole
       branches of the tree that lie outside it are discarded without looking at
       a single triangle, which is what makes a drag that catches nothing — the
       expensive case for the loop — the cheapest one here. */
    piecesInBoxByTree(tree, rect, left, top, right, bottom) {
        const found = new Set();
        // Screen rectangle -> normalised device coordinates (y up).
        const x0 = (left - rect.left) / rect.width * 2 - 1;
        const x1 = (right - rect.left) / rect.width * 2 - 1;
        const y0 = -(bottom - rect.top) / rect.height * 2 + 1;
        const y1 = -(top - rect.top) / rect.height * 2 + 1;
        const w = Math.max(x1 - x0, 1e-9), h = Math.max(y1 - y0, 1e-9);
        // Stretch that rectangle to fill the view, so the ordinary six planes of a
        // camera's view volume become the six sides of the box that was drawn.
        const crop = new THREE.Matrix4().set(
            2 / w, 0, 0, -(x1 + x0) / w,
            0, 2 / h, 0, -(y1 + y0) / h,
            0, 0, 1, 0,
            0, 0, 0, 1);
        const toBox = crop.multiply(this.camera.projectionMatrix)
            .multiply(this.camera.matrixWorldInverse).multiply(this.mesh.matrixWorld);
        const volume = new THREE.Frustum().setFromProjectionMatrix(toBox);

        const position = this.mesh.geometry.getAttribute('position').array;
        const index = this.mesh.geometry.getIndex().array;
        const corner = new THREE.Vector3();
        const cornerInside = v => volume.containsPoint(
            corner.set(position[v * 3], position[v * 3 + 1], position[v * 3 + 2]));
        const faceInside = f => cornerInside(index[f * 3]) || cornerInside(index[f * 3 + 1]) ||
            cornerInside(index[f * 3 + 2]);

        // Where each piece's run of faces starts and ends.
        const counts = this.shellFaceCounts;
        const starts = new Array(counts.length), ends = new Array(counts.length);
        let total = 0, pieces = 0;
        for (let i = 0; i < counts.length; i++) {
            starts[i] = total; total += counts[i]; ends[i] = total;
            if (counts[i] > 0) pieces++;
        }

        // First, a glance at the first few faces of every piece. A band drawn round
        // the whole model catches each piece on its first vertex, and the tree — which
        // is organised by place, not by piece — would otherwise have to walk every
        // triangle in view to learn the same thing.
        for (let i = 0; i < counts.length; i++) {
            const stop = Math.min(ends[i], starts[i] + 4);
            for (let f = starts[i]; f < stop; f++) {
                if (faceInside(f)) { found.add(i); break; }
            }
        }
        if (found.size === pieces) return found;

        const pieceOf = face => {
            let lo = 0, hi = ends.length - 1;
            while (lo < hi) {
                const mid = (lo + hi) >> 1;
                if (face < ends[mid]) hi = mid; else lo = mid + 1;
            }
            return lo;
        };
        const whollyInside = box => {
            // Six planes, and the box corner furthest behind each one.
            for (const plane of volume.planes) {
                const n = plane.normal;
                if (n.x * (n.x > 0 ? box.min.x : box.max.x) + n.y * (n.y > 0 ? box.min.y : box.max.y) +
                    n.z * (n.z > 0 ? box.min.z : box.max.z) + plane.constant < 0) return false;
            }
            return true;
        };
        // Neighbouring triangles nearly always belong to one piece, so remember the
        // run the last one fell in and skip the search while that holds.
        let runStart = 0, runEnd = 0, runPiece = -1, runDone = false;

        tree.shapecast({
            intersectsBounds: box => {
                if (!volume.intersectsBox(box)) return THREE.BVH_NOT_INTERSECTED;
                return whollyInside(box) ? THREE.BVH_CONTAINED : THREE.BVH_INTERSECTED;
            },
            // Whole ranges at a time rather than a callback per triangle: for a branch
            // that lies entirely inside the band there is nothing to measure, only
            // pieces to tick off.
            intersectsRange: (offset, count, contained) => {
                for (let i = offset, end = offset + count; i < end; i++) {
                    const face = tree.resolveTriangleIndex(i);
                    if (face < runStart || face >= runEnd) {
                        runPiece = pieceOf(face);
                        runStart = starts[runPiece]; runEnd = ends[runPiece];
                        runDone = found.has(runPiece);
                    }
                    if (runDone) continue;
                    if (contained || faceInside(face)) {
                        found.add(runPiece);
                        runDone = true;
                        if (found.size === pieces) return true;   // everything is caught: stop looking
                    }
                }
                return false;
            },
        });
        return found;
    }


    /* ---------- moving chosen pieces ----------
       The viewport holds one mesh, not one object per piece, so a piece is a run of
       faces inside it. Moving one therefore means shifting the vertices those faces
       use — which is safe precisely because a piece is a connected component and
       shares no vertex with any other.

       The vertex list is worked out once when the drag begins, not per frame: on a
       half-million-face model, walking the index buffer sixty times a second is the
       difference between dragging and watching a slideshow. */
    verticesOfPieces(selected) {
        if (!this.mesh || !this.shellFaceCounts) return new Uint32Array(0);
        const index = this.mesh.geometry.getIndex().array;
        const position = this.mesh.geometry.getAttribute('position');
        // One byte per vertex, not a Set: on 1.3 million faces about 4 ms instead of 200.
        const mark = new Uint8Array(position ? position.count : 0);
        let face = 0, found = 0;
        this.shellFaceCounts.forEach((count, piece) => {
            if (selected.has(piece)) {
                for (let i = face * 3, end = (face + count) * 3; i < end; i++) {
                    const v = index[i];
                    if (!mark[v]) { mark[v] = 1; found++; }
                }
            }
            face += count;
        });
        const out = new Uint32Array(found);
        for (let v = 0, k = 0; k < found; v++) if (mark[v]) out[k++] = v;
        return out;
    }

    /* Where the chosen pieces sit, in viewer space — where the handle belongs.
       `vertices`: their vertex list, when it is already worked out. */
    centreOfPieces(selected, vertices = this.verticesOfPieces(selected)) {
        const position = this.mesh && this.mesh.geometry.getAttribute('position');
        if (!vertices.length || !position) return null;
        const p = position.array, stride = position.itemSize;
        let lx = Infinity, ly = Infinity, lz = Infinity, hx = -Infinity, hy = -Infinity, hz = -Infinity;
        for (const v of vertices) {
            const o = v * stride, x = p[o], y = p[o + 1], z = p[o + 2];
            if (x < lx) lx = x; if (x > hx) hx = x;
            if (y < ly) ly = y; if (y > hy) hy = y;
            if (z < lz) lz = z; if (z > hz) hz = z;
        }
        return new THREE.Vector3((lx + hx) / 2, (ly + hy) / 2, (lz + hz) / 2);
    }

    /* Put a drag handle on the chosen pieces. `onMoved` is called once, on release,
       with the total shift in model (Z-up) space, so the engine is told the answer
       rather than every step of the way. */
    beginMove(selected, onMoved) {
        this.endMove();
        const vertices = this.verticesOfPieces(selected);
        const centre = this.centreOfPieces(selected, vertices);
        if (!centre) return false;
        this.releasePointPicker();

        this.moveVerts = vertices;
        this.moveHandle = new THREE.Object3D();
        this.moveHandle.position.copy(centre);
        this.scene.add(this.moveHandle);
        this.moveFrom = centre.clone();
        this.moveLast = centre.clone();

        if (!this.mover) {
            this.mover = new THREE.TransformControls(this.camera, this.renderer.domElement);
            this.mover.setMode('translate');
            this.mover.setSpace('world');
            this.mover.addEventListener('change', () => this.requestRender());
            this.mover.addEventListener('dragging-changed', e => { this.controls.enabled = !e.value; });
            this.mover.addEventListener('objectChange', () => this.dragPieces());
            this.mover.addEventListener('mouseUp', () => {
                const shift = this.moveHandle.position.clone().sub(this.moveFrom);
                // viewer (Y-up) back to model (Z-up): the geometry was turned a
                // quarter turn about X on the way in, so the shift turns back.
                if (this.onPieceMove) {
                    this.onPieceMove([shift.x, -shift.z, shift.y]);
                }
            });
            this.scene.add(this.mover.getHelper());
        }
        this.onPieceMove = onMoved;
        this.mover.attach(this.moveHandle);
        this.mover.size = 0.7;
        this.requestRender();
        return true;
    }

    dragPieces() {
        if (!this.moveHandle || !this.moveVerts || !this.mesh) return;
        const step = this.moveHandle.position.clone().sub(this.moveLast);
        if (step.lengthSq() === 0) return;
        this.moveLast.copy(this.moveHandle.position);
        const position = this.mesh.geometry.getAttribute('position');
        for (const v of this.moveVerts) {
            position.setXYZ(v, position.getX(v) + step.x,
                            position.getY(v) + step.y, position.getZ(v) + step.z);
        }
        position.needsUpdate = true;
        this.dropPickTree();
        this.drawn = null;                 // no longer exactly the copy the engine sent
        this.mesh.geometry.computeBoundingSphere();
        // The open-edge overlay and the wireframe are built from the geometry as it
        // was; they catch up when the move is committed and the preview is rebuilt.
        this.requestRender();
    }

    endMove() {
        if (this.mover) this.mover.detach();
        if (this.moveHandle) {
            this.scene.remove(this.moveHandle);
            this.moveHandle = null;
        }
        this.moveVerts = null;
        this.onPieceMove = null;
        this.requestRender();
    }

    /* While the engine turns the model itself (Stand for printing's Use this), turns
       from the buttons and the rings wait: one made meanwhile would be turned in the
       wrong order. Counted, so overlapping holders each release their own. */
    holdTurns(on) {
        this.turnHolds = Math.max(0, (this.turnHolds || 0) + (on ? 1 : -1));
        if (this.gizmo) this.gizmo.enabled = !this.turnHolds;
        this.requestRender();                // the rings dim while held
    }

    /* Rotate instantly about the model centre; axis is in model (Z-up) space. */
    rotateModel(axis, degrees) {
        if (!this.modelGroup || this.turnHolds) return;
        const map = { x: [1, 0, 0], y: [0, 0, -1], z: [0, 1, 0] };   // model axis -> viewer axis
        const v = new THREE.Vector3(...(map[axis] || map.z));
        const q = new THREE.Quaternion().setFromAxisAngle(v, THREE.MathUtils.degToRad(degrees));
        this.modelGroup.quaternion.premultiply(q);
        this.modelGroup.updateMatrixWorld(true);
        this.drawn = null;                 // turned here, not as the engine sent it
        this.requestRender();
        if (this.onRotate) this.onRotate(this.modelMatrix());
    }

    /* Turn the model on screen by a turn the engine has already made (Stand for
       printing): `matrix` is the engine's, model (Z-up) space, row-major 3x3. The group
       turns as rotateModel turns it, without asking the engine again; the caller then
       bakes it in with bakeGroupRotation(bounds), as after a turn from the rings. */
    turnModel(matrix) {
        if (!this.modelGroup || !Array.isArray(matrix) || matrix.length !== 3) return false;
        const r = matrix.map(row => (Array.isArray(row) ? row.map(Number) : []));
        if (r.some(row => row.length !== 3 || !row.every(Number.isFinite))) return false;
        const m = new THREE.Matrix4().set(
            r[0][0], r[0][1], r[0][2], 0,
            r[1][0], r[1][1], r[1][2], 0,
            r[2][0], r[2][1], r[2][2], 0,
            0, 0, 0, 1);
        // Viewer space is model space turned -90 degrees about X (loadGeometry).
        const v = new THREE.Matrix4().makeRotationX(-Math.PI / 2).multiply(m).multiply(new THREE.Matrix4().makeRotationX(Math.PI / 2));
        const q = new THREE.Quaternion().setFromRotationMatrix(v);
        this.modelGroup.quaternion.premultiply(q);
        this.modelGroup.updateMatrixWorld(true);
        this.drawn = null;                 // turned here, not as the engine sent it
        this.requestRender();
        return true;
    }

    /* Current group rotation expressed in model (Z-up) space, row-major 3x3. */
    modelMatrix() {
        const toModel = new THREE.Matrix4().makeRotationX(Math.PI / 2);
        const toViewer = new THREE.Matrix4().makeRotationX(-Math.PI / 2);
        const v = new THREE.Matrix4().makeRotationFromQuaternion(this.modelGroup.quaternion);
        const m = toModel.multiply(v).multiply(toViewer);
        const e = m.elements;   // column-major
        return [[e[0], e[4], e[8]], [e[1], e[5], e[9]], [e[2], e[6], e[10]]];
    }

    /* Called once the backend has baked the rotation into the mesh.
       `bounds` = backend [[minx,miny,minz],[maxx,maxy,maxz]] after the bake. */
    bakeGroupRotation(bounds) {
        if (!this.modelGroup || !this.mesh) return;
        const m = new THREE.Matrix4().makeRotationFromQuaternion(this.modelGroup.quaternion);
        for (const o of [this.mesh, this.wire, this.edgeLines]) {
            if (o) o.geometry.applyMatrix4(m);
        }
        this.dropPickTree();
        this.clearHighlight();
        this.hideParts();
        this.clearOverhangIslands();       // where they were before the turn; the card asks again
        this.hideDrawnCuts();              // drawn on the model as it stood before the turn
        this.drawn = null;                 // baked here: no longer a copy the engine sent
        this.modelGroup.quaternion.identity();
        this.modelGroup.updateMatrixWorld(true);

        // Backend bounds -> viewer space (x, z, -y), then the same recentering rule as loadGeometry.
        const [lo, hi] = bounds;
        const vMin = new THREE.Vector3(lo[0], lo[2], -hi[1]);
        const vMax = new THREE.Vector3(hi[0], hi[2], -lo[1]);
        this.modelOffset = new THREE.Vector3(-(vMin.x + vMax.x) / 2, -vMin.y, -(vMin.z + vMax.z) / 2);
        // The box the next reload is compared with, so that the first repair after a
        // turn does not look like a change of size and re-frame the camera.
        this.shapeBox = new THREE.Box3(vMin.clone(), vMax.clone());

        // Rotation happened about a different centre than the backend's; fix with a pure translation.
        const g = this.mesh.geometry;
        g.computeBoundingBox();
        const want = vMin.clone().add(this.modelOffset);
        const shift = want.sub(g.boundingBox.min);
        for (const o of [this.mesh, this.wire, this.edgeLines]) {
            if (o) o.geometry.translate(shift.x, shift.y, shift.z);
        }
        g.computeBoundingBox();            // the light turned with the model above
        g.computeBoundingSphere();
        this.requestRender();
    }

    /* Small XYZ compass drawn from the camera orientation (model is Z-up). */
    drawCompass(ctx, size) {
        const c = size / 2, len = size * 0.36;
        ctx.clearRect(0, 0, size, size);
        const q = this.camera.quaternion.clone().invert();
        if (this.modelGroup) q.multiply(this.modelGroup.quaternion);
        const axes = [
            { n: 'X', v: new THREE.Vector3(1, 0, 0), col: '#e5534b' },
            { n: 'Y', v: new THREE.Vector3(0, 0, -1), col: '#4cc38a' },
            { n: 'Z', v: new THREE.Vector3(0, 1, 0), col: '#6ea8fe' },
        ];
        const proj = axes.map(a => { const p = a.v.clone().applyQuaternion(q); return { ...a, x: c + p.x * len, y: c - p.y * len, z: p.z }; });
        proj.sort((a, b) => a.z - b.z);
        ctx.lineWidth = 1.5;
        for (const a of proj) {
            ctx.strokeStyle = a.col; ctx.fillStyle = a.col;
            ctx.globalAlpha = a.z < 0 ? 0.45 : 1;
            ctx.beginPath(); ctx.moveTo(c, c); ctx.lineTo(a.x, a.y); ctx.stroke();
            ctx.beginPath(); ctx.arc(a.x, a.y, 6, 0, Math.PI * 2); ctx.fill();
            ctx.fillStyle = '#111315'; ctx.font = 'bold 8px sans-serif'; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
            ctx.fillText(a.n, a.x, a.y + 0.5);
        }
        ctx.globalAlpha = 1;
    }

    clear() {
        this.hideParts();
        this.clearHighlight();
        this.clearOverhangIslands();
        if (this.gizmo) this.gizmo.detach();
        for (const o of [this.mesh, this.wire, this.edgeLines]) {
            if (!o) continue;
            if (o.parent) o.parent.remove(o);
            o.geometry.boundsTree = null;
            o.geometry.dispose();
        }
        if (this.modelGroup) {
            this.scene.remove(this.modelGroup);
            this.modelGroup = null;
        }
        this.mesh = this.wire = this.edgeLines = null;
        this.requestRender();
    }

    /* Full reset back to an empty viewport: geometry, PBR maps and shading mode.
       clear() alone leaves the previous model's textures on the shared materials,
       which would then appear on whatever is loaded next. */
    reset() {
        this.clear();
        this.clearTextures();
        this.shellMode = false;
        this.shellFaceCounts = null;
        this.modelOffset = null;
        this.paintSlots = null;
        this.printedSlopeCache = null;
        this.paintColours = null;
        this.paintKey = '';
        this.paintMode = false;
        this.printed = null;
        this.shapeBox = null;
        if (this.brush || this.brushStroke) this.setBrush(null);   // no model, nothing to paint
        this.hideCutPlane();                                        // nor anything to cut
        this.hideDrawnCuts();
        this.setMode('shaded');
    }

    clearTextures() {
        this.textureData = null;
        const slots = ['map', 'normalMap', 'roughnessMap', 'metalnessMap', 'aoMap', 'displacementMap'];
        const disposed = new Set();
        for (const name of Object.keys(this.materials)) {
            const m = this.materials[name];
            for (const slot of slots) {
                const tex = m[slot];
                if (!tex) continue;
                if (!disposed.has(tex)) { tex.dispose(); disposed.add(tex); }
                m[slot] = null;
            }
            m.needsUpdate = true;
        }
        this.materials.pbr.roughness = 0.5;
        this.materials.pbr.metalness = 0.05;
        this.materials.pbr.displacementScale = 0;
        this.requestRender();
    }

    /* Bounding sphere in world space (the group may be rotated). */
    worldSphere() {
        const s = this.mesh.geometry.boundingSphere.clone();
        s.center.copy(this.modelGroup.localToWorld(s.center.clone()));
        return s;
    }

    /* Frame the model. `keepDirection` looks at it from where the camera already is. */
    fit(keepDirection) {
        if (!this.mesh) return;
        const s = this.worldSphere();
        const dist = s.radius / Math.sin((this.camera.fov * Math.PI / 180) / 2) * 1.15;
        const from = new THREE.Vector3().subVectors(this.camera.position, this.controls.target);
        const dir = (keepDirection === true && from.lengthSq() > 0)
            ? from.normalize() : new THREE.Vector3(0.6, 0.5, 0.75);
        this.camera.near = Math.max(0.01, dist / 500);
        this.camera.far = dist * 20;
        this.camera.updateProjectionMatrix();
        this.camera.position.copy(s.center).addScaledVector(dir, dist);
        this.controls.target.copy(s.center);
        this.controls.update();
        this.sizeStage(s);
        this.requestRender();
    }

    /* The key light's distance and the plate's size, for a model of sphere `s`. */
    sizeStage(s) {
        this.lightDist = s.radius * 4;
        this.updateLight();
        const gridSize = Math.max(100, Math.ceil(s.radius * 3 / 50) * 50);
        if (this.grid && this.grid.userData.size === gridSize) { this.requestRender(); return; }
        this.scene.remove(this.grid);
        this.grid.dispose();
        this.grid = ModelViewer.makeGrid(gridSize, Math.round(gridSize / 10));
        this.grid.userData.size = gridSize;
        this.grid.visible = this.gridVisible !== false;
        this.scene.add(this.grid);
        this.requestRender();
    }

    setMode(mode) {
        if (!this.materials[mode]) return;
        this.hideParts();
        this.mode = mode;
        // The mode is remembered either way; it shows once pieces, paint and overhangs are put away.
        if (this.mesh && !this.shellMode && !this.paintActive() && !this.overhang) this.mesh.material = this.materials[mode];
        this.requestRender();
    }
    buildWire() {
        if (this.wire || !this.mesh) return;
        this.wire = new THREE.LineSegments(new THREE.WireframeGeometry(this.mesh.geometry),
            new THREE.LineBasicMaterial({ transparent: true }));
        this.colourWire();
        this.modelGroup.add(this.wire);
        this.requestRender();
    }

    /* The mesh lines on screen, in the colour chosen. */
    colourWire() {
        if (!this.wire) return;
        const look = WIRE_LOOKS[wireColourName(this.wireColour)], m = this.wire.material;
        m.color.copy(look.colour());
        m.opacity = look.opacity;
        if (m.toneMapped !== look.toneMapped) { m.toneMapped = look.toneMapped; m.needsUpdate = true; }
        this.requestRender();
    }

    /* Choose the mesh lines' colour; what was chosen comes back (unknown: grey). */
    setWireColour(name) {
        this.wireColour = wireColourName(name);
        this.colourWire();
        this.requestRender();
        return this.wireColour;
    }

    toggleWire() {
        this.showWire = !this.showWire;
        if (this.showWire) this.buildWire();
        if (this.wire) this.wire.visible = this.showWire;
        this.requestRender();
        return this.showWire;
    }
    toggleEdges() { this.showEdges = !this.showEdges; if (this.edgeLines) this.edgeLines.visible = this.showEdges; this.requestRender(); return this.showEdges; }
    toggleGrid() { this.gridVisible = !(this.gridVisible !== false); this.grid.visible = this.gridVisible; this.requestRender(); return this.gridVisible; }

    updateLight() {
        const az = this.lightAz * Math.PI / 180, el = this.lightEl * Math.PI / 180;
        this.key.position.set(
            this.lightDist * Math.cos(el) * Math.sin(az),
            this.lightDist * Math.sin(el),
            this.lightDist * Math.cos(el) * Math.cos(az));
        this.requestRender();
    }
    setLight(az, el, power) {
        this.lightAz = az; this.lightEl = el; this.key.intensity = power * LIGHT_SCALE;
        this.updateLight();
        this.requestRender();
    }

    applyPBRTextures(textureMaps) {
        if (!textureMaps) return;
        this.textureData = textureMaps;
        const loader = new THREE.TextureLoader();

        const loadTex = (dataUri, isColor = false) => {
            if (!dataUri) return null;
            const tex = loader.load(dataUri, () => { this.requestRender(); });
            tex.wrapS = THREE.RepeatWrapping;
            tex.wrapT = THREE.RepeatWrapping;
            // Data maps (normal, roughness, ...) keep the default NoColorSpace.
            if (isColor) tex.colorSpace = THREE.SRGBColorSpace;
            return tex;
        };

        const albedoTex = loadTex(textureMaps.albedo, true);
        const normalTex = loadTex(textureMaps.normal, false);
        const roughnessTex = loadTex(textureMaps.roughness, false);
        const metallicTex = loadTex(textureMaps.metallic, false);
        const aoTex = loadTex(textureMaps.ao, false);
        const heightTex = loadTex(textureMaps.height, false);

        // Configure PBR material
        const pbr = this.materials.pbr;
        pbr.map = albedoTex;
        pbr.normalMap = normalTex;
        if (normalTex) pbr.normalScale = new THREE.Vector2(1.2, 1.2);
        pbr.roughnessMap = roughnessTex;
        pbr.roughness = roughnessTex ? 1.0 : 0.5;
        pbr.metalnessMap = metallicTex;
        pbr.metalness = metallicTex ? 1.0 : 0.05;
        pbr.aoMap = aoTex;
        pbr.aoMapIntensity = 1.0;
        // Displacement moves real vertices, so it only shows detail on a dense mesh.
        // Off by default; the panel slider turns it up in millimetres.
        pbr.displacementMap = heightTex;
        pbr.displacementScale = heightTex ? this.displaceMm : 0;
        pbr.displacementBias = heightTex ? -this.displaceMm / 2 : 0;
        pbr.needsUpdate = true;

        // Configure Channel Isolation materials
        if (albedoTex) this.materials.albedo.map = albedoTex;
        if (normalTex) this.materials.normal_map.map = normalTex;
        if (roughnessTex) this.materials.roughness_map.map = roughnessTex;
        if (metallicTex) this.materials.metallic_map.map = metallicTex;
        if (aoTex) this.materials.ao_map.map = aoTex;
        if (heightTex) this.materials.height_map.map = heightTex;

        for (const m of ['albedo', 'normal_map', 'roughness_map', 'metallic_map', 'ao_map', 'height_map']) {
            this.materials[m].needsUpdate = true;
        }

        if (this.mode === 'shaded') {
            this.setMode('pbr');
        } else if (this.mesh && this.materials[this.mode] && !this.paintActive()) {
            this.hideParts();
            this.mesh.material = this.materials[this.mode];
        }
        this.requestRender();
    }

    /* Height-map displacement, in millimetres of surface travel. */
    setDisplacement(mm) {
        this.displaceMm = Math.max(0, Number(mm) || 0);
        const pbr = this.materials.pbr;
        if (!pbr.displacementMap) return false;
        pbr.displacementScale = this.displaceMm;
        pbr.displacementBias = -this.displaceMm / 2;
        pbr.needsUpdate = true;
        this.requestRender();
        return true;
    }

    hasHeightMap() { return !!this.materials.pbr.displacementMap; }

    /* ---------- model pack: pictures and the turntable ----------
       The model is drawn exactly as it shows now (textures, paint, light), at the size
       asked for, on a plain background, with the grid, edges and markers put away. The
       camera stays in front and the MODEL turns, the way a turntable works, so every
       side is lit the same. Everything is put back by endCapture(). */
    beginCapture() {
        if (!this.mesh || this.capture) return false;
        this.hideParts();                 // pictures show the model itself
        const size = new THREE.Vector2();
        this.renderer.getSize(size);
        const hidden = [this.grid, this.edgeLines, this.wire, this.highlightGroup, this.overhangIslands,
            this.brushRing, this.cutPlane && this.cutPlane.group, this.drawnCuts && this.drawnCuts.group,
            this.gizmo && this.gizmo.getHelper ? this.gizmo.getHelper() : this.gizmo]
            .filter(o => o && o.visible !== undefined && o.visible);
        this.capture = {
            size, ratio: this.renderer.getPixelRatio(), background: this.scene.background,
            quaternion: this.modelGroup.quaternion.clone(), hidden,
            camera: new THREE.PerspectiveCamera(30, 1, 0.1, 20000),
            samples: this.captureSamples(),
            // The overhang colours are a check, not the model: pictures show it without them.
            overhangs: this.overhangActive(),
        };
        hidden.forEach(o => { o.visible = false; });
        if (this.capture.overhangs) this.mesh.material = this.underOverhang();
        this.requestRender();
        return true;
    }

    /* What the model shows without the overhang view: the pieces, the paint (or its
       Printed view) or the shading mode. Their colours are already in the buffer. */
    underOverhang() {
        this.requestRender();
        if (this.shellMode) return this.materials.shells;
        if (this.paintActive()) return this.printed ? this.printedMaterialFor(this.mesh.geometry) : this.materials.paint;
        return this.materials[this.mode];
    }

    /* Up to 30,000 points of the model, in its own coordinates, for framing. */
    captureSamples() {
        const pos = this.mesh.geometry.attributes.position;
        const step = Math.max(1, Math.floor(pos.count / 30000));
        const out = [];
        for (let i = 0; i < pos.count; i += step) out.push(new THREE.Vector3().fromBufferAttribute(pos, i));
        return out;
    }

    /* Where the camera goes so `points` (world) fill `fill` of the frame, seen from `dir`. */
    captureFit(points, dir, aspect, fill) {
        const cam = this.capture.camera;
        const tanV = Math.tan(cam.fov * Math.PI / 360), tanH = tanV * aspect;
        const worldUp = Math.abs(dir.y) > 0.999 ? new THREE.Vector3(0, 0, -1) : new THREE.Vector3(0, 1, 0);
        const right = new THREE.Vector3().crossVectors(worldUp, dir).normalize();
        const up = new THREE.Vector3().crossVectors(dir, right).normalize();
        const box = new THREE.Box3().setFromPoints(points);
        const centre = box.getCenter(new THREE.Vector3());
        let dist = box.getSize(new THREE.Vector3()).length() / (2 * tanV) + 1e-6;
        const v = new THREE.Vector3();
        for (let pass = 0; pass < 6; pass++) {
            const eye = centre.clone().addScaledVector(dir, dist);
            let x0 = Infinity, x1 = -Infinity, y0 = Infinity, y1 = -Infinity;
            for (const p of points) {
                v.subVectors(p, eye);
                const z = Math.max(1e-6, -v.dot(dir));
                const x = v.dot(right) / (z * tanH), y = v.dot(up) / (z * tanV);
                if (x < x0) x0 = x; if (x > x1) x1 = x; if (y < y0) y0 = y; if (y > y1) y1 = y;
            }
            centre.addScaledVector(right, (x0 + x1) / 2 * dist * tanH).addScaledVector(up, (y0 + y1) / 2 * dist * tanV);
            dist *= Math.max((x1 - x0) / 2, (y1 - y0) / 2) / fill;
        }
        return { eye: centre.clone().addScaledVector(dir, dist), target: centre, up, dist };
    }

    /* Turn the model `turnDeg` about the upright axis and aim the camera; returns the canvas.
       `framing` from captureFraming(); the frame is drawn but not yet read. */
    captureDraw(width, height, turnDeg, framing, background) {
        const c = this.capture;
        this.renderer.setPixelRatio(1);
        this.renderer.setSize(width, height, false);
        this.scene.background = this.captureBackground(background);
        const turn = new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(0, 1, 0), turnDeg * Math.PI / 180);
        this.modelGroup.quaternion.copy(turn).multiply(c.quaternion);
        this.modelGroup.updateMatrixWorld(true);
        const cam = c.camera;
        cam.aspect = width / height;
        cam.position.copy(framing.eye);
        cam.up.copy(framing.up);
        cam.lookAt(framing.target);
        cam.near = Math.max(0.01, framing.dist / 200);
        cam.far = framing.dist * 10;
        cam.updateProjectionMatrix();
        this.renderer.render(this.scene, cam);
        this.requestRender();
        return this.renderer.domElement;
    }

    /* What goes behind the model in a capture: a colour ('#e9ebee'), or a canvas
       exactly the size of the frame — the person's background picture, already cropped
       to it by pack.js — drawn pixel for pixel. An sRGB picture is not tone-mapped, so
       it comes out the colours it went in. One texture per canvas, kept for the next
       frame of the same size and let go by endCapture(). */
    captureBackground(background) {
        const c = this.capture;
        if (!background || typeof background === 'string') return new THREE.Color(background || '#e9ebee');
        if (!c.backdrop || c.backdrop.source !== background) {
            if (c.backdrop) c.backdrop.texture.dispose();
            const texture = new THREE.CanvasTexture(background);
            texture.colorSpace = THREE.SRGBColorSpace;
            texture.generateMipmaps = false;
            texture.minFilter = THREE.LinearFilter;
            c.backdrop = { source: background, texture };
        }
        this.requestRender();
        return c.backdrop.texture;
    }

    /* Framing for one still (tight round the model as seen) or for the whole turn
       (`turntable`: the same for every frame, so nothing jumps). */
    captureFraming(width, height, turnDeg, elevationDeg, turntable) {
        const c = this.capture;
        const el = elevationDeg * Math.PI / 180;
        const dir = new THREE.Vector3(0, Math.sin(el), Math.cos(el)).normalize();
        const turn = new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(0, 1, 0), turnDeg * Math.PI / 180);
        const q = turn.multiply(c.quaternion);
        const m = new THREE.Matrix4().makeRotationFromQuaternion(q).multiply(this.mesh.matrix);
        const pts = c.samples.map(p => p.clone().applyMatrix4(m));
        let use = pts;
        if (turntable) {
            // Every point the model can sweep through as it turns: a cylinder round the axis.
            let r = 0, y0 = Infinity, y1 = -Infinity;
            for (const p of pts) { r = Math.max(r, Math.hypot(p.x, p.z)); y0 = Math.min(y0, p.y); y1 = Math.max(y1, p.y); }
            use = [];
            for (let i = 0; i < 48; i++) {
                const a = i / 48 * Math.PI * 2;
                use.push(new THREE.Vector3(r * Math.cos(a), y0, r * Math.sin(a)), new THREE.Vector3(r * Math.cos(a), y1, r * Math.sin(a)));
            }
        }
        this.requestRender();
        return this.captureFit(use, dir, width / height, turntable ? 0.9 : 0.86);
    }

    /* A still as a PNG data URL. `transparent` draws it twice, on black and on white, and
       works out from the difference how much of each pixel is model — so soft edges stay soft.
       `overlay(ctx, width, height)`, if given, draws on top before the PNG is made (the logo). */
    captureStill(width, height, turnDeg, elevationDeg, background, transparent, overlay) {
        const framing = this.captureFraming(width, height, turnDeg, elevationDeg, false);
        const out = document.createElement('canvas');
        out.width = width; out.height = height;
        const ctx = out.getContext('2d', { willReadFrequently: true });
        if (!transparent) {
            ctx.drawImage(this.captureDraw(width, height, turnDeg, framing, background), 0, 0);
            if (overlay) overlay(ctx, width, height);
            this.requestRender();
            return out.toDataURL('image/png');
        }
        ctx.drawImage(this.captureDraw(width, height, turnDeg, framing, '#000000'), 0, 0);
        const black = ctx.getImageData(0, 0, width, height);
        ctx.drawImage(this.captureDraw(width, height, turnDeg, framing, '#ffffff'), 0, 0);
        const white = ctx.getImageData(0, 0, width, height).data;
        const b = black.data;
        for (let i = 0; i < b.length; i += 4) {
            const gap = ((white[i] - b[i]) + (white[i + 1] - b[i + 1]) + (white[i + 2] - b[i + 2])) / 3;
            const a = Math.max(0, Math.min(255, 255 - gap));
            if (a > 0) {
                const k = 255 / a;
                b[i] = Math.min(255, b[i] * k); b[i + 1] = Math.min(255, b[i + 1] * k); b[i + 2] = Math.min(255, b[i + 2] * k);
            }
            b[i + 3] = a;
        }
        ctx.putImageData(black, 0, 0);
        if (overlay) overlay(ctx, width, height);
        this.requestRender();
        return out.toDataURL('image/png');
    }

    /* The mesh itself as a still: the model a flat dark grey, every triangle's edges
       drawn over it in light grey, on `background` (a dark grey). The lines are opaque
       and the model is pushed back a touch in depth, so only the edges of the near side
       show. Line strength falls as the triangles get smaller on screen, so a dense mesh
       reads as a fine net rather than a white sheet. The line copy is built once per
       pack and let go by endCapture(). Returns a PNG data URL, or null without a model. */
    captureMeshStill(width, height, turnDeg, elevationDeg, background, overlay) {
        const c = this.capture;
        if (!c || !this.mesh) return null;
        const faces = this.mesh.geometry.index ? this.mesh.geometry.index.count / 3
            : this.mesh.geometry.attributes.position.count / 3;
        // Colours here are sRGB, as a person picks them (new THREE.Color converts them);
        // linear() would read the same numbers as light energy and come out twice as bright.
        if (!c.meshLook) {
            const body = new THREE.MeshStandardMaterial({ color: new THREE.Color(MESH_BODY), roughness: 0.9, metalness: 0.0,
                side: THREE.DoubleSide, polygonOffset: true, polygonOffsetFactor: 1, polygonOffsetUnits: 1 });
            const lines = new THREE.LineSegments(meshLineGeometry(this.mesh.geometry),
                new THREE.LineBasicMaterial({ color: 0xffffff }));
            lines.visible = false;
            this.modelGroup.add(lines);
            c.meshLook = { body, lines };
        }
        const { body, lines } = c.meshLook;
        // About how many pixels each triangle covers, the model filling some 40% of the frame.
        const pixelsEach = width * height * 0.4 / Math.max(1, faces);
        lines.material.color.copy(new THREE.Color(MESH_BODY).lerp(new THREE.Color(MESH_LINE), meshLineStrength(pixelsEach)));
        const before = this.mesh.material;
        this.mesh.material = body;
        lines.visible = true;
        try {
            const framing = this.captureFraming(width, height, turnDeg, elevationDeg, false);
            const out = document.createElement('canvas');
            out.width = width; out.height = height;
            const ctx = out.getContext('2d');
            ctx.drawImage(this.captureDraw(width, height, turnDeg, framing, background || '#2b2e33'), 0, 0);
            if (overlay) overlay(ctx, width, height);
            return out.toDataURL('image/png');
        } finally {
            this.mesh.material = before;
            lines.visible = false;
            this.requestRender();
        }
    }

    /* A small JPEG of the view as it is now, for the Open dialog's history; null when
       there is nothing worth a picture. The canvas keeps no copy of its last frame —
       preserveDrawingBuffer stays off, so every ordinary frame costs what it always
       did — so this draws one frame of its own and copies it out at once, before the
       browser clears it. The plate grid is left out of that frame, and the whole
       view is shrunk into the picture rather than cropped, so a long model keeps
       both ends. One extra frame, only when a model is opened or saved. */
    thumbnail(width = 256, height = 192, quality = 0.85) {
        if (!this.mesh || this.capture || this.idle) return null;
        const source = this.renderer.domElement;
        const sw = source.width, sh = source.height;
        if (!sw || !sh) return null;
        const gridWas = this.grid ? this.grid.visible : false;
        const cutWas = this.cutPlane ? this.cutPlane.group.visible : false;
        const drawnWas = this.drawnCuts ? this.drawnCuts.group.visible : false;
        try {
            if (this.grid) this.grid.visible = false;
            if (this.cutPlane) this.cutPlane.group.visible = false;
            if (this.drawnCuts) this.drawnCuts.group.visible = false;
            this.renderer.render(this.scene, this.camera);
            const out = document.createElement('canvas');
            out.width = width; out.height = height;
            const ctx = out.getContext('2d');
            const bg = this.scene.background;
            ctx.fillStyle = bg && bg.isColor ? `#${bg.getHexString()}` : 'black';
            ctx.fillRect(0, 0, width, height);
            const scale = Math.min(width / sw, height / sh);
            const w = sw * scale, h = sh * scale;
            ctx.drawImage(source, (width - w) / 2, (height - h) / 2, w, h);
            return out.toDataURL('image/jpeg', quality);
        } catch {
            return null;
        } finally {
            if (this.grid) this.grid.visible = gridWas;
            if (this.cutPlane) this.cutPlane.group.visible = cutWas;
            if (this.drawnCuts) this.drawnCuts.group.visible = drawnWas;
            this.requestRender();
        }
    }

    /* Where the camera is and what it looks at, for a model tab to come back to (tabs.js).
       Plain arrays, so the pose outlives the geometry it was taken over. */
    viewPose() {
        if (!this.mesh) return null;
        const cam = this.camera, target = this.controls.target;
        return { position: cam.position.toArray(), target: target.toArray(), near: cam.near, far: cam.far };
    }

    /* Put the camera back where viewPose() found it. Called after the model has been
       framed (loadGeometry with `fresh`), which has already sized the plate and the
       light for it; only the point of view changes here. */
    setViewPose(pose) {
        if (!pose || !Array.isArray(pose.position) || !Array.isArray(pose.target)) return false;
        const ok = v => v.length === 3 && v.every(n => Number.isFinite(n));
        if (!ok(pose.position) || !ok(pose.target)) return false;
        this.camera.position.fromArray(pose.position);
        this.controls.target.fromArray(pose.target);
        if (Number.isFinite(pose.near) && Number.isFinite(pose.far) && pose.near > 0 && pose.far > pose.near) {
            this.camera.near = pose.near;
            this.camera.far = pose.far;
            this.camera.updateProjectionMatrix();
        }
        this.controls.update();
        this.requestRender();
        return true;
    }

    /* ---------- model tabs: a model kept on the graphics card ----------
       detachModel() takes the model off the screen without freeing anything: the
       geometry, its search tree, the overlays, the paint and the textures, with the
       copy's key. attachModel() puts such a slot back, as it was, in a few ms; the
       camera is the caller's (tabs.js puts the tab's own back). disposeSlot() frees
       one for good. The shared materials never hold a kept slot's textures, so the
       viewer's own clearTextures() can never free them by accident. */
    static CREASE = 40;         // degrees: faces turning more than this meet at a sharp edge (see creased)
    static MAP_SLOTS = ['map', 'normalMap', 'roughnessMap', 'metalnessMap', 'aoMap', 'displacementMap'];

    detachModel() {
        if (!this.mesh || !this.modelGroup || this.capture) return null;
        this.hideParts();
        this.clearHighlight();
        this.clearOverhangIslands();       // the card puts them up again when this model is back
        if (this.gizmo) this.gizmo.detach();
        if (this.brushStroke || this.brush) this.clearBrushTrail();
        this.hideCutPlane();               // placed for this model; the card places it for the next
        this.hideDrawnCuts();              // and so are the cuts drawn on it
        // A turn not yet sent to the engine belongs to this visit only, as before tabs.
        const turned = !this.modelGroup.quaternion.equals(new THREE.Quaternion());
        this.modelGroup.quaternion.identity();
        this.modelGroup.updateMatrixWorld(true);
        this.scene.remove(this.modelGroup);
        const maps = {};
        for (const [name, m] of Object.entries(this.materials)) {
            for (const slot of ModelViewer.MAP_SLOTS) {
                if (!m[slot]) continue;
                (maps[name] = maps[name] || {})[slot] = m[slot];
                m[slot] = null;
            }
            m.needsUpdate = true;
        }
        const pbr = this.materials.pbr;
        const slot = {
            key: turned || !this.drawn ? null : this.drawn.key,
            detail: this.drawn ? this.drawn.detail : null,
            modelGroup: this.modelGroup, mesh: this.mesh, wire: this.wire, edgeLines: this.edgeLines,
            shapeBox: this.shapeBox, modelOffset: this.modelOffset, shellFaceCounts: this.shellFaceCounts,
            paintSlots: this.paintSlots, paintColours: this.paintColours, paintKey: this.paintKey, paintMode: this.paintMode,
            printed: this.printed,
            maps, textureData: this.textureData, displaceMm: this.displaceMm,
            pbr: { roughness: pbr.roughness, metalness: pbr.metalness, aoMapIntensity: pbr.aoMapIntensity,
                   normalScale: pbr.normalScale ? pbr.normalScale.clone() : null,
                   displacementScale: pbr.displacementScale, displacementBias: pbr.displacementBias },
        };
        slot.bytes = ModelViewer.slotBytes(slot);
        // The viewer is empty now; the shared materials are back to plain.
        this.mesh = this.wire = this.edgeLines = this.modelGroup = null;
        this.shapeBox = this.modelOffset = this.shellFaceCounts = null;
        this.paintSlots = this.paintColours = null;
        this.printedSlopeCache = null;
        this.paintKey = '';
        this.printed = null;
        this.shellMode = false;
        this.textureData = null;
        this.drawn = null;
        pbr.roughness = 0.5;
        pbr.metalness = 0.05;
        pbr.displacementScale = 0;
        pbr.displacementBias = 0;
        this.requestRender();
        return slot;
    }

    /* Put a slot from detachModel() back on screen. Whatever was on screen is freed. */
    attachModel(slot) {
        if (!slot || !slot.mesh) return false;
        this.clear();
        this.clearTextures();
        for (const [name, set] of Object.entries(slot.maps || {})) {
            const m = this.materials[name];
            if (!m) continue;
            for (const [key, tex] of Object.entries(set)) m[key] = tex;
            m.needsUpdate = true;
        }
        const pbr = this.materials.pbr;
        Object.assign(pbr, { roughness: slot.pbr.roughness, metalness: slot.pbr.metalness,
            aoMapIntensity: slot.pbr.aoMapIntensity, displacementScale: slot.pbr.displacementScale,
            displacementBias: slot.pbr.displacementBias });
        if (slot.pbr.normalScale) pbr.normalScale = slot.pbr.normalScale.clone();
        pbr.needsUpdate = true;
        this.textureData = slot.textureData || null;
        this.displaceMm = slot.displaceMm || 0;
        this.modelGroup = slot.modelGroup;
        this.mesh = slot.mesh;
        this.wire = slot.wire || null;
        this.edgeLines = slot.edgeLines || null;
        this.shapeBox = slot.shapeBox;
        this.modelOffset = slot.modelOffset;
        this.shellFaceCounts = slot.shellFaceCounts || null;
        this.paintSlots = slot.paintSlots || null;
        this.paintColours = slot.paintColours || null;
        this.paintKey = slot.paintKey || '';
        this.paintMode = !!slot.paintMode;
        // Its own bands: the texture is shared, so they are written again (applyPaint).
        this.printed = slot.printed || null;
        this.shellMode = false;
        this.drawn = { key: slot.key ? slot.key.slice() : null, detail: slot.detail || null };
        this.scene.add(this.modelGroup);
        // The viewer's own switches may have changed while this model was away.
        if (this.paintActive()) this.applyPaint();
        else this.mesh.material = this.overhang ? this.overhangMaterial() : this.materials[this.mode];
        if (this.wire) { this.wire.visible = this.showWire; this.colourWire(); }
        else if (this.showWire) this.buildWire();
        if (this.edgeLines) this.edgeLines.visible = this.showEdges;
        if (this.gizmoOn) this.attachGizmo(true);
        this.sizeStage(this.worldSphere());
        this.requestRender();
        return true;
    }

    /* Free a kept slot: its geometry, search tree, overlays and textures. */
    static disposeSlot(slot) {
        if (!slot) return;
        for (const o of [slot.mesh, slot.wire, slot.edgeLines]) {
            if (!o) continue;
            if (o.parent) o.parent.remove(o);
            o.geometry.boundsTree = null;
            o.geometry.dispose();
            // The overlays have materials of their own; the model's are shared.
            if (o !== slot.mesh && o.material && o.material.dispose) o.material.dispose();
        }
        const seen = new Set();
        for (const set of Object.values(slot.maps || {})) {
            for (const tex of Object.values(set)) {
                if (tex && !seen.has(tex)) { seen.add(tex); tex.dispose(); }
            }
        }
        slot.mesh = slot.wire = slot.edgeLines = slot.modelGroup = null;
        slot.maps = {};
    }

    /* Roughly what a slot holds on the graphics card and in memory, in bytes: its
       buffers, its search tree, and its textures with their smaller copies (mipmaps). */
    static slotBytes(slot) {
        let bytes = 0;
        const geometryBytes = g => {
            if (!g) return 0;
            let n = g.index ? g.index.array.byteLength : 0;
            for (const a of Object.values(g.attributes)) n += a.array ? a.array.byteLength : 0;
            const tree = g.boundsTree;
            if (tree && Array.isArray(tree._roots)) for (const r of tree._roots) n += r.byteLength || 0;
            if (tree && tree._indirectBuffer) n += tree._indirectBuffer.byteLength || 0;
            return n;
        };
        for (const o of [slot.mesh, slot.wire, slot.edgeLines]) if (o) bytes += geometryBytes(o.geometry);
        const seen = new Set();
        for (const set of Object.values(slot.maps || {})) {
            for (const tex of Object.values(set)) {
                if (!tex || seen.has(tex)) continue;
                seen.add(tex);
                const img = tex.image;
                const w = (img && (img.naturalWidth || img.width)) || 1024;
                const h = (img && (img.naturalHeight || img.height)) || 1024;
                bytes += Math.round(w * h * 4 * 4 / 3);
            }
        }
        return bytes;
    }

    endCapture() {
        const c = this.capture;
        if (!c) return;
        this.capture = null;
        if (c.backdrop) c.backdrop.texture.dispose();
        if (c.meshLook) {
            this.modelGroup.remove(c.meshLook.lines);
            // The points are the model's own: taken off first, so only the line index is let go.
            if (c.meshLook.lines.geometry.userData.sharedPosition) c.meshLook.lines.geometry.deleteAttribute('position');
            c.meshLook.lines.geometry.dispose();
            c.meshLook.lines.material.dispose();
            c.meshLook.body.dispose();
        }
        this.scene.background = c.background;
        if (c.overhangs && this.mesh && this.overhang) this.mesh.material = this.overhangMaterial();
        this.modelGroup.quaternion.copy(c.quaternion);
        this.modelGroup.updateMatrixWorld(true);
        c.hidden.forEach(o => { o.visible = true; });
        this.renderer.setPixelRatio(c.ratio);
        this.renderer.setSize(c.size.x, c.size.y);
        this.resize();
        this.requestRender();
    }

    setEnvironment(rotationDeg = 0, exposure = 1.0) {
        this.renderer.toneMappingExposure = exposure;
        if (this.key) {
            const rad = (this.lightAz + rotationDeg) * Math.PI / 180, el = this.lightEl * Math.PI / 180;
            this.key.position.set(this.lightDist * Math.cos(el) * Math.sin(rad), this.lightDist * Math.sin(el), this.lightDist * Math.cos(el) * Math.cos(rad));
        }
        this.requestRender();
    }
}

// A class at the top of a script is not a property of window; tabs.js frees kept
// slots through it (ModelViewer.disposeSlot).
window.ModelViewer = ModelViewer;
window.meshwrightWireSwatch = wireSwatch;
window.viewer = null;
document.addEventListener('DOMContentLoaded', () => { window.viewer = new ModelViewer('webgl'); });

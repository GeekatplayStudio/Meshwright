"""
Colour arithmetic: sRGB, linear light, CIE XYZ and CIELAB (D65), and the CIEDE2000
colour difference.

Every function takes one colour or an array of them (the last axis is the three
channels) and gives back the same shape. sRGB is 0-255, linear light 0-1.

The constants are the ones the prusa-fdm-mixer model was fitted with (the common
0.008856 / 7.787 form of the CIELAB curve), so engine/cmyk/model.py reproduces its
published predictions. OKLab, which choosing filaments uses, lives in
engine/filament_colours.py.
"""
import numpy as np

# D65 reference white, Y = 1.
WHITE = np.array([0.95047, 1.0, 1.08883])
_RGB_TO_XYZ = np.array([[0.4124564, 0.3575761, 0.1804375],
                        [0.2126729, 0.7151522, 0.0721750],
                        [0.0193339, 0.1191920, 0.9503041]])
_XYZ_TO_RGB = np.array([[3.2404542, -1.5371385, -0.4985314],
                        [-0.9692660, 1.8760108, 0.0415560],
                        [0.0556434, -0.2040259, 1.0572252]])
_EPSILON, _KAPPA = 0.008856, 7.787

# How far apart two colours are before most people see a difference, side by side.
JUST_NOTICEABLE = 2.3


def hex_to_rgb(value) -> np.ndarray:
    """'#1F5FD0' (or '1f5fd0', '#15d') as three 0-255 floats."""
    text = str(value).strip().lstrip("#")
    if len(text) == 3:
        text = "".join(ch * 2 for ch in text)
    if len(text) != 6 or any(ch not in "0123456789abcdefABCDEF" for ch in text):
        raise ValueError(f"'{value}' is not a colour like #1F5FD0")
    return np.array([int(text[i:i + 2], 16) for i in (0, 2, 4)], dtype=np.float64)


def rgb_to_hex(rgb) -> str:
    """Three 0-255 values, rounded and clamped, as '#RRGGBB'."""
    r, g, b = (int(v) for v in np.clip(np.round(np.asarray(rgb, dtype=np.float64).reshape(3)), 0, 255))
    return f"#{r:02X}{g:02X}{b:02X}"


def srgb_to_linear(rgb) -> np.ndarray:
    v = np.asarray(rgb, dtype=np.float64) / 255.0
    return np.where(v <= 0.04045, v / 12.92, ((v + 0.055) / 1.055) ** 2.4)


def linear_to_srgb(linear) -> np.ndarray:
    """Linear light (clamped to 0-1) as 0-255 floats, not yet rounded."""
    x = np.clip(np.asarray(linear, dtype=np.float64), 0.0, 1.0)
    return np.where(x <= 0.0031308, 12.92 * x, 1.055 * x ** (1 / 2.4) - 0.055) * 255.0


def rgb_to_xyz(rgb) -> np.ndarray:
    return srgb_to_linear(rgb) @ _RGB_TO_XYZ.T


def xyz_to_rgb(xyz) -> np.ndarray:
    return linear_to_srgb(np.asarray(xyz, dtype=np.float64) @ _XYZ_TO_RGB.T)


def xyz_to_lab(xyz) -> np.ndarray:
    t = np.asarray(xyz, dtype=np.float64) / WHITE
    f = np.where(t > _EPSILON, np.cbrt(t), _KAPPA * t + 16 / 116)
    fx, fy, fz = f[..., 0], f[..., 1], f[..., 2]
    return np.stack([116 * fy - 16, 500 * (fx - fy), 200 * (fy - fz)], axis=-1)


def lab_to_xyz(lab) -> np.ndarray:
    lab = np.asarray(lab, dtype=np.float64)
    fy = (lab[..., 0] + 16) / 116
    f = np.stack([lab[..., 1] / 500 + fy, fy, fy - lab[..., 2] / 200], axis=-1)
    cube = f ** 3
    return WHITE * np.where(cube > _EPSILON, cube, (f - 16 / 116) / _KAPPA)


def rgb_to_lab(rgb) -> np.ndarray:
    return xyz_to_lab(rgb_to_xyz(rgb))


def lab_to_rgb(lab) -> np.ndarray:
    """0-255 floats, clamped to what a screen can show, not yet rounded."""
    return xyz_to_rgb(lab_to_xyz(lab))


def hex_to_lab(value) -> np.ndarray:
    return rgb_to_lab(hex_to_rgb(value))


def lab_to_hex(lab) -> str:
    return rgb_to_hex(lab_to_rgb(lab))


def chroma(lab) -> np.ndarray:
    lab = np.asarray(lab, dtype=np.float64)
    return np.hypot(lab[..., 1], lab[..., 2])


def hue_degrees(lab) -> np.ndarray:
    lab = np.asarray(lab, dtype=np.float64)
    return np.degrees(np.arctan2(lab[..., 2], lab[..., 1])) % 360.0


def delta_e2000(lab1, lab2) -> np.ndarray:
    """
    The CIEDE2000 difference between two CIELAB colours, or between arrays of them
    (which broadcast against each other). Around 1 is the smallest difference
    anyone sees; 2.3 is a just-noticeable difference side by side.

    Sharma, Wu and Dalal (2005), "The CIEDE2000 Color-Difference Formula:
    Implementation Notes, Supplementary Test Data, and Mathematical Observations".
    """
    lab1 = np.asarray(lab1, dtype=np.float64)
    lab2 = np.asarray(lab2, dtype=np.float64)
    L1, a1, b1 = lab1[..., 0], lab1[..., 1], lab1[..., 2]
    L2, a2, b2 = lab2[..., 0], lab2[..., 1], lab2[..., 2]

    c_bar7 = ((np.hypot(a1, b1) + np.hypot(a2, b2)) / 2) ** 7
    g = 0.5 * (1 - np.sqrt(c_bar7 / (c_bar7 + 25.0 ** 7)))
    a1p, a2p = (1 + g) * a1, (1 + g) * a2
    c1p, c2p = np.hypot(a1p, b1), np.hypot(a2p, b2)
    h1p = np.degrees(np.arctan2(b1, a1p)) % 360.0
    h2p = np.degrees(np.arctan2(b2, a2p)) % 360.0
    grey = (c1p * c2p) == 0

    dL = L2 - L1
    dC = c2p - c1p
    dh = h2p - h1p
    dh = np.where(dh > 180, dh - 360, np.where(dh < -180, dh + 360, dh))
    dh = np.where(grey, 0.0, dh)
    dH = 2 * np.sqrt(c1p * c2p) * np.sin(np.radians(dh / 2))

    L_bar = (L1 + L2) / 2
    c_barp = (c1p + c2p) / 2
    total = h1p + h2p
    h_bar = np.where(np.abs(h1p - h2p) <= 180, total / 2,
                     np.where(total < 360, (total + 360) / 2, (total - 360) / 2))
    h_bar = np.where(grey, total, h_bar)

    t = (1 - 0.17 * np.cos(np.radians(h_bar - 30)) + 0.24 * np.cos(np.radians(2 * h_bar))
         + 0.32 * np.cos(np.radians(3 * h_bar + 6)) - 0.20 * np.cos(np.radians(4 * h_bar - 63)))
    s_l = 1 + 0.015 * (L_bar - 50) ** 2 / np.sqrt(20 + (L_bar - 50) ** 2)
    s_c = 1 + 0.045 * c_barp
    s_h = 1 + 0.015 * c_barp * t
    c_barp7 = c_barp ** 7
    r_t = (-2 * np.sqrt(c_barp7 / (c_barp7 + 25.0 ** 7))
           * np.sin(np.radians(60 * np.exp(-(((h_bar - 275) / 25) ** 2)))))
    return np.sqrt((dL / s_l) ** 2 + (dC / s_c) ** 2 + (dH / s_h) ** 2
                   + r_t * (dC / s_c) * (dH / s_h))

"""
Packing H.264 video into an MP4 file.

The turntable is encoded inside the app's own web view (WebCodecs), which hands back
the compressed frames and the decoder setup ("avcC") but no file. This writes the
file: the frames in one block of media data, and before it the index a player reads
to find them, so a browser can start playing before the whole file has arrived.

Only what a single silent H.264 track needs is written. Frames are expected in the
form WebCodecs gives with `avc: {format: "avc"}`: each a run of NAL units, every one
prefixed with its length in four bytes.
"""
import struct

TIMESCALE = 90_000          # the usual clock for video: divides evenly by 24, 25, 30 and 60


def _box(kind: bytes, *parts: bytes) -> bytes:
    body = b"".join(parts)
    return struct.pack(">I", 8 + len(body)) + kind + body


def _full(kind: bytes, version: int, flags: int, *parts: bytes) -> bytes:
    return _box(kind, struct.pack(">I", (version << 24) | flags), *parts)


_MATRIX = struct.pack(">9I", 0x00010000, 0, 0, 0, 0x00010000, 0, 0, 0, 0x40000000)


def _moov(width, height, fps, samples, keys, avcc, chunk_offset, wide):
    count = len(samples)
    delta = int(round(TIMESCALE / float(fps)))
    duration = delta * count
    mvhd = _full(b"mvhd", 0, 0, struct.pack(">IIII", 0, 0, TIMESCALE, duration),
                 struct.pack(">IH", 0x00010000, 0x0100), b"\0" * 10, _MATRIX, b"\0" * 24,
                 struct.pack(">I", 2))
    tkhd = _full(b"tkhd", 0, 3, struct.pack(">IIIII", 0, 0, 1, 0, duration), b"\0" * 8,
                 struct.pack(">HHHH", 0, 0, 0, 0), _MATRIX, struct.pack(">II", width << 16, height << 16))
    mdhd = _full(b"mdhd", 0, 0, struct.pack(">IIII", 0, 0, TIMESCALE, duration),
                 struct.pack(">HH", 0x55C4, 0))                                   # language "und"
    hdlr = _full(b"hdlr", 0, 0, struct.pack(">I", 0), b"vide", b"\0" * 12, b"Meshwright video\0")
    vmhd = _full(b"vmhd", 0, 1, b"\0" * 8)
    dinf = _box(b"dinf", _full(b"dref", 0, 0, struct.pack(">I", 1), _full(b"url ", 0, 1)))
    avc1 = _box(b"avc1", b"\0" * 6, struct.pack(">H", 1), b"\0" * 16,
                struct.pack(">HH", width, height), struct.pack(">II", 0x00480000, 0x00480000),
                struct.pack(">I", 0), struct.pack(">H", 1), b"\0" * 32, struct.pack(">Hh", 0x0018, -1),
                _box(b"avcC", avcc))
    stsd = _full(b"stsd", 0, 0, struct.pack(">I", 1), avc1)
    stts = _full(b"stts", 0, 0, struct.pack(">III", 1, count, delta))
    stss = _full(b"stss", 0, 0, struct.pack(">I", len(keys)), b"".join(struct.pack(">I", k + 1) for k in keys))
    stsc = _full(b"stsc", 0, 0, struct.pack(">IIII", 1, 1, count, 1))             # one chunk holds them all
    stsz = _full(b"stsz", 0, 0, struct.pack(">II", 0, count), b"".join(struct.pack(">I", len(s)) for s in samples))
    stco = (_full(b"co64", 0, 0, struct.pack(">IQ", 1, chunk_offset)) if wide
            else _full(b"stco", 0, 0, struct.pack(">II", 1, chunk_offset)))
    stbl = _box(b"stbl", stsd, stts, stss, stsc, stsz, stco)
    minf = _box(b"minf", vmhd, dinf, stbl)
    trak = _box(b"trak", tkhd, _box(b"mdia", mdhd, hdlr, minf))
    return _box(b"moov", mvhd, trak)


def write_mp4(path: str, width: int, height: int, fps: float, samples, keyframes, avcc: bytes) -> int:
    """
    Write an MP4 of H.264 `samples` (bytes each, length-prefixed NAL units).

    `keyframes` lists the indices of the frames that start afresh (the first must be
    one). `avcc` is the decoder setup WebCodecs gives as `decoderConfig.description`.
    Returns the file size.
    """
    samples = [bytes(s) for s in samples]
    if not samples:
        raise ValueError("There are no video frames to write.")
    keys = sorted({int(k) for k in keyframes if 0 <= int(k) < len(samples)})
    if not keys or keys[0] != 0:
        raise ValueError("The video does not start on a full frame, so it would not play.")
    if not avcc or avcc[0] != 1:
        raise ValueError("The video encoder gave no usable decoder setup.")
    media = sum(len(s) for s in samples)
    ftyp = _box(b"ftyp", b"isom", struct.pack(">I", 0x200), b"isomiso2avc1mp41")
    wide = media > 0xFFFFFFFF - (1 << 20)
    # The index goes first, so the size of the index decides where the media begins.
    probe = _moov(width, height, fps, samples, keys, avcc, 0, wide)
    mdat_header = struct.pack(">I", 1) + b"mdat" + struct.pack(">Q", 16 + media) if wide \
        else struct.pack(">I", 8 + media) + b"mdat"
    offset = len(ftyp) + len(probe) + len(mdat_header)
    moov = _moov(width, height, fps, samples, keys, avcc, offset, wide)
    assert len(moov) == len(probe)
    with open(path, "wb") as out:
        out.write(ftyp)
        out.write(moov)
        out.write(mdat_header)
        for s in samples:
            out.write(s)
    return len(ftyp) + len(moov) + len(mdat_header) + media


# --------------------------------------------------------------------------- colour range
#
# Video normally keeps brightness between 16 and 235 ("limited range") and players
# stretch that to 0-255. Some encoders — the one behind WebCodecs on at least one
# Windows machine — write the full 0-255 but do not say so, and every player then
# stretches it again: light grey turns white and the model's contrast is blown out.
# The cure is to say so: set video_full_range_flag in the stream's SPS. The caller
# decides whether that is needed by measuring (see model_pack), because another
# encoder may write limited range correctly.

_HIGH_PROFILES = {100, 110, 122, 244, 44, 83, 86, 118, 128, 138, 139, 134, 135}


def _unescape(nal: bytes) -> bytes:
    out, zeros = bytearray(), 0
    for b in nal:
        if zeros >= 2 and b == 3:
            zeros = 0
            continue
        out.append(b)
        zeros = zeros + 1 if b == 0 else 0
    return bytes(out)


def _escape(rbsp: bytes) -> bytes:
    out, zeros = bytearray(), 0
    for b in rbsp:
        if zeros >= 2 and b <= 3:
            out.append(3)
            zeros = 0
        out.append(b)
        zeros = zeros + 1 if b == 0 else 0
    return bytes(out)


class _Bits:
    def __init__(self, data: bytes):
        self.bits = "".join(f"{b:08b}" for b in data)
        self.pos = 0

    def u(self, n):
        v = int(self.bits[self.pos:self.pos + n] or "0", 2)
        self.pos += n
        return v

    def ue(self):
        zeros = 0
        while self.bits[self.pos] == "0":
            zeros += 1
            self.pos += 1
        self.pos += 1
        return (1 << zeros) - 1 + (self.u(zeros) if zeros else 0)

    def se(self):
        k = self.ue()
        return (k + 1) // 2 if k % 2 else -(k // 2)


def sps_with_full_range(nal: bytes) -> bytes:
    """The same SPS NAL unit, saying its pictures use the full 0-255 range."""
    rbsp = _unescape(nal)
    r = _Bits(rbsp)
    r.u(8)                                        # NAL header
    profile = r.u(8)
    r.u(16)                                       # constraint flags, level
    r.ue()                                        # seq_parameter_set_id
    if profile in _HIGH_PROFILES:
        chroma = r.ue()
        if chroma == 3:
            r.u(1)
        r.ue()
        r.ue()
        r.u(1)
        if r.u(1):                                # scaling matrices
            for i in range(12 if chroma == 3 else 8):
                if r.u(1):
                    last, nxt = 8, 8
                    for _ in range(16 if i < 6 else 64):
                        if nxt:
                            nxt = (last + r.se() + 256) % 256
                        last = nxt or last
    r.ue()                                        # log2_max_frame_num_minus4
    poc = r.ue()
    if poc == 0:
        r.ue()
    elif poc == 1:
        r.u(1)
        r.se()
        r.se()
        for _ in range(r.ue()):
            r.se()
    r.ue()                                        # max_num_ref_frames
    r.u(1)
    r.ue()                                        # width in macroblocks
    r.ue()                                        # height in map units
    if not r.u(1):                                # frame_mbs_only_flag
        r.u(1)
    r.u(1)                                        # direct_8x8_inference_flag
    if r.u(1):                                    # frame cropping
        for _ in range(4):
            r.ue()
    stop = r.bits.rstrip("0")
    stop_at = len(stop) - 1                       # the rbsp_stop_one_bit
    vui_at = r.pos
    if not r.u(1):
        # No VUI: add one that says nothing but the range.
        head, tail = r.bits[:vui_at], ""
        new = "1" + "0" + "0" + "1" + "101" + "1" + "0" + "0" + "0" + "0" + "0" + "0"
    else:
        if r.u(1):                                # aspect ratio
            if r.u(8) == 255:
                r.u(32)
        if r.u(1):                                # overscan
            r.u(1)
        signal_at = r.pos
        if r.u(1):                                # video_signal_type_present_flag
            fmt = r.u(3)
            r.u(1)                                # the old full-range flag
            described = r.u(1)
            colours = r.bits[r.pos:r.pos + 24] if described else ""
            r.pos += 24 if described else 0
            new = "1" + f"{fmt:03b}" + "1" + ("1" + colours if described else "0")
        else:
            new = "1" + "101" + "1" + "0"           # format unspecified, full range, no colour description
        head, tail = r.bits[:signal_at], r.bits[r.pos:stop_at]
    bits = head + new + tail + "1"
    bits += "0" * (-len(bits) % 8)
    return _escape(bytes(int(bits[i:i + 8], 2) for i in range(0, len(bits), 8)))


def avcc_with_full_range(avcc: bytes) -> bytes:
    """The decoder setup with every SPS in it saying full range."""
    out = bytearray(avcc[:5])
    count = avcc[5] & 0x1F
    out.append(avcc[5])
    pos = 6
    for _ in range(count):
        n = struct.unpack(">H", avcc[pos:pos + 2])[0]
        sps = sps_with_full_range(avcc[pos + 2:pos + 2 + n])
        out += struct.pack(">H", len(sps)) + sps
        pos += 2 + n
    out += avcc[pos:]                              # PPS and anything after, as they were
    return bytes(out)


def samples_with_full_range(samples):
    """Frames with any SPS carried inside them changed the same way (most encoders carry none)."""
    out = []
    for s in samples:
        if b"\x67" not in s and b"\x27" not in s and b"\x47" not in s:
            out.append(s)
            continue
        parts, pos = [], 0
        while pos + 4 <= len(s):
            n = struct.unpack(">I", s[pos:pos + 4])[0]
            nal = s[pos + 4:pos + 4 + n]
            if nal and (nal[0] & 0x1F) == 7:
                nal = sps_with_full_range(nal)
            parts.append(struct.pack(">I", len(nal)) + nal)
            pos += 4 + n
        out.append(b"".join(parts))
    return out


# --------------------------------------------------------------------------- reading back
def read_samples(path: str):
    """
    The frames, keyframe indices and avcC of a single-track H.264 MP4. For tests: it
    reads what `write_mp4` writes, and the simple files Windows' own encoder writes.
    """
    with open(path, "rb") as fh:
        data = fh.read()

    def boxes(start, end):
        pos = start
        while pos + 8 <= end:
            size, kind = struct.unpack(">I4s", data[pos:pos + 8])
            head = 8
            if size == 1:
                size = struct.unpack(">Q", data[pos + 8:pos + 16])[0]
                head = 16
            elif size == 0:
                size = end - pos
            yield kind, pos + head, pos + size
            pos += size

    def find(path_kinds, start=0, end=None):
        end = len(data) if end is None else end
        for kind, s, e in boxes(start, end):
            if kind == path_kinds[0]:
                if len(path_kinds) == 1:
                    return s, e
                skip = {b"stsd": 8, b"avc1": 78}.get(kind, 0)
                found = find(path_kinds[1:], s + skip, e)
                if found:
                    return found
        return None

    stbl = find([b"moov", b"trak", b"mdia", b"minf", b"stbl"])
    s, e = stbl
    sizes_box = find([b"stsz"], s, e)
    count = struct.unpack(">I", data[sizes_box[0] + 8:sizes_box[0] + 12])[0]
    fixed = struct.unpack(">I", data[sizes_box[0] + 4:sizes_box[0] + 8])[0]
    sizes = [fixed] * count if fixed else list(struct.unpack(f">{count}I", data[sizes_box[0] + 12:sizes_box[0] + 12 + 4 * count]))
    co = find([b"stco"], s, e)
    if co:
        n = struct.unpack(">I", data[co[0] + 4:co[0] + 8])[0]
        offsets = list(struct.unpack(f">{n}I", data[co[0] + 8:co[0] + 8 + 4 * n]))
    else:
        co = find([b"co64"], s, e)
        n = struct.unpack(">I", data[co[0] + 4:co[0] + 8])[0]
        offsets = list(struct.unpack(f">{n}Q", data[co[0] + 8:co[0] + 8 + 8 * n]))
    sc = find([b"stsc"], s, e)
    entries = struct.unpack(">I", data[sc[0] + 4:sc[0] + 8])[0]
    runs = [struct.unpack(">III", data[sc[0] + 8 + 12 * i:sc[0] + 20 + 12 * i]) for i in range(entries)]
    per_chunk = []
    for i, (first, per, _) in enumerate(runs):
        last = runs[i + 1][0] - 1 if i + 1 < len(runs) else len(offsets)
        per_chunk += [per] * (last - first + 1)
    samples, k = [], 0
    for chunk, offset in enumerate(offsets):
        pos = offset
        for _ in range(per_chunk[chunk]):
            samples.append(data[pos:pos + sizes[k]])
            pos += sizes[k]
            k += 1
    ss = find([b"stss"], s, e)
    if ss:
        n = struct.unpack(">I", data[ss[0] + 4:ss[0] + 8])[0]
        keys = [v - 1 for v in struct.unpack(f">{n}I", data[ss[0] + 8:ss[0] + 8 + 4 * n])]
    else:
        keys = list(range(len(samples)))
    avcc_box = find([b"stsd", b"avc1", b"avcC"], s, e)
    return samples, keys, data[avcc_box[0]:avcc_box[1]]

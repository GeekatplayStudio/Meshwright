"""An MP4 written from H.264 frames plays: same frames, same pictures, index before the media."""
import os

import numpy as np
import pytest

cv2 = pytest.importorskip("cv2")

from engine import mp4_mux as M


def _h264_source(path, count=40, size=(320, 180)):
    """Real H.264 frames, from Windows' own encoder: what WebCodecs would hand over."""
    writer = cv2.VideoWriter(str(path), cv2.CAP_MSMF, cv2.VideoWriter_fourcc(*"avc1"), 30, size)
    if not writer.isOpened():
        pytest.skip("Windows' H.264 encoder is not available here")
    w, h = size
    for i in range(count):
        frame = np.zeros((h, w, 3), np.uint8)
        frame[..., 1] = np.linspace(0, 255, w, dtype=np.uint8)[None, :]
        cv2.circle(frame, ((i * 7) % w, h // 2), 20, (0, 0, 255), -1)
        writer.write(frame)
    writer.release()


def _decode(path):
    cap = cv2.VideoCapture(str(path))
    frames = []
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        frames.append(frame)
    fps = cap.get(cv2.CAP_PROP_FPS)
    cap.release()
    return frames, fps


def test_frames_written_into_an_mp4_decode_exactly_as_they_were(tmp_path):
    source = tmp_path / "source.mp4"
    _h264_source(source)
    samples, keys, avcc = M.read_samples(str(source))
    assert keys[0] == 0 and avcc[0] == 1

    out = tmp_path / "ours.mp4"
    size = M.write_mp4(str(out), 320, 180, 30, samples, keys, avcc)
    assert size == os.path.getsize(out)

    theirs, _ = _decode(source)
    ours, fps = _decode(out)
    assert len(ours) == len(theirs) == 40
    assert fps == pytest.approx(30, abs=0.01)
    assert all(np.array_equal(a, b) for a, b in zip(ours, theirs))


def test_the_index_comes_before_the_media_so_a_browser_can_start_at_once(tmp_path):
    source = tmp_path / "source.mp4"
    _h264_source(source, count=5)
    samples, keys, avcc = M.read_samples(str(source))
    out = tmp_path / "ours.mp4"
    M.write_mp4(str(out), 320, 180, 30, samples, keys, avcc)
    head = out.read_bytes()
    assert head[4:8] == b"ftyp" and head.find(b"moov") < head.find(b"mdat")
    back, back_keys, back_avcc = M.read_samples(str(out))
    assert back == samples and back_keys == keys and back_avcc == avcc


# The SPS the view's encoder wrote on the machine where the colours came out too bright:
# High profile, level 4.0, 1920x1080, no VUI at all.
VIEW_SPS = bytes.fromhex("67640028ac16dc0f0044fca8")


def _after_sps(avcc):
    """The PPS part of an avcC: everything after the SPS entries."""
    pos = 6
    for _ in range(avcc[5] & 0x1F):
        pos += 2 + int.from_bytes(avcc[pos:pos + 2], "big")
    return avcc[pos:]


def test_an_sps_without_colour_details_gains_the_full_range_flag():
    patched = M.sps_with_full_range(VIEW_SPS)
    assert patched != VIEW_SPS and patched[:10] == VIEW_SPS[:10]
    # Patching again changes nothing: the flag is already there.
    assert M.sps_with_full_range(patched) == patched


def test_an_sps_that_already_describes_its_colours_keeps_them_and_gains_the_flag(tmp_path):
    source = tmp_path / "source.mp4"
    _h264_source(source, count=5)
    _, _, avcc = M.read_samples(str(source))
    patched = M.avcc_with_full_range(avcc)
    assert patched != avcc and M.avcc_with_full_range(patched) == patched
    assert _after_sps(patched) == _after_sps(avcc)                      # PPS kept as it was


def test_a_video_marked_full_range_still_plays_and_shows_darker_greys(tmp_path):
    source = tmp_path / "source.mp4"
    _h264_source(source, count=10)
    samples, keys, avcc = M.read_samples(str(source))
    out = tmp_path / "full.mp4"
    M.write_mp4(str(out), 320, 180, 30, M.samples_with_full_range(samples), keys, M.avcc_with_full_range(avcc))
    plain, _ = _decode(source)
    full, _ = _decode(out)
    assert len(full) == len(plain) == 10
    # The decoder now reads the same numbers as 0-255 instead of stretching 16-235,
    # so the brightest green comes back less bright.
    assert full[0][..., 1].astype(float).max() < plain[0][..., 1].astype(float).max()


def test_a_video_that_does_not_start_on_a_full_frame_is_refused(tmp_path):
    with pytest.raises(ValueError, match="full frame"):
        M.write_mp4(str(tmp_path / "x.mp4"), 16, 16, 30, [b"\0\0\0\1a"], [], bytes([1, 100, 0, 31]))
    with pytest.raises(ValueError, match="no video frames"):
        M.write_mp4(str(tmp_path / "x.mp4"), 16, 16, 30, [], [0], bytes([1]))

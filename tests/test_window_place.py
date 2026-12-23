"""The window opens where it closed, unless that place is off the screens there are now."""
import pytest

from engine import window_place as WP

MAIN = (0, 0, 1920, 1040)               # work area: the taskbar takes the bottom 40
RIGHT = (1920, 0, 2560, 1400)


def test_nothing_saved_opens_centred():
    assert WP.placement(None, [MAIN]) is None
    assert WP.placement({}, [MAIN]) is None
    assert WP.placement({"x": "a", "y": 0, "w": 10, "h": 10}, [MAIN]) is None
    assert WP.placement({"x": 0, "y": 0, "w": 0, "h": 10}, [MAIN]) is None
    assert WP.placement({"x": 0, "y": 0, "w": 100, "h": 100}, []) is None


def test_a_place_on_a_screen_is_kept():
    got = WP.placement({"x": 100, "y": 50, "w": 1380, "h": 860, "maximized": False}, [MAIN, RIGHT])
    assert got == {"x": 100, "y": 50, "w": 1380, "h": 860, "maximized": False}
    got = WP.placement({"x": 2000, "y": 100, "w": 1600, "h": 900, "maximized": True}, [MAIN, RIGHT])
    assert got == {"x": 2000, "y": 100, "w": 1600, "h": 900, "maximized": True}


def test_spanning_two_screens_that_are_there_is_kept():
    got = WP.placement({"x": 1500, "y": 100, "w": 1000, "h": 800}, [MAIN, RIGHT])
    assert (got["x"], got["y"], got["w"], got["h"]) == (1500, 100, 1000, 800)


def test_second_screen_unplugged_comes_back_to_the_main_one():
    got = WP.placement({"x": 2200, "y": 200, "w": 1380, "h": 860, "maximized": True}, [MAIN])
    assert got["maximized"] is True
    x, y, w, h = got["x"], got["y"], got["w"], got["h"]
    assert (w, h) == (1380, 860)
    assert MAIN[0] <= x and x + w <= MAIN[0] + MAIN[2] and MAIN[1] <= y and y + h <= MAIN[1] + MAIN[3]


def test_partly_off_is_pulled_onto_the_screen_it_was_mostly_on():
    got = WP.placement({"x": 1700, "y": -300, "w": 1380, "h": 860}, [MAIN])
    assert (got["x"], got["y"]) == (1920 - 1380, 0)


def test_too_big_for_the_screen_shrinks_but_not_below_the_minimum_asked():
    small = (0, 0, 1366, 728)
    got = WP.placement({"x": 0, "y": 0, "w": 2400, "h": 1300}, [small], (1024, 700))
    assert (got["x"], got["y"], got["w"], got["h"]) == (0, 0, 1366, 728)
    got = WP.placement({"x": 10, "y": 10, "w": 500, "h": 300}, [MAIN], (1024, 700))
    assert (got["w"], got["h"]) == (1024, 700)


def test_screen_to_the_left_with_negative_coordinates():
    left = (-1920, 0, 1920, 1080)
    got = WP.placement({"x": -1800, "y": 40, "w": 1380, "h": 860}, [MAIN, left])
    assert (got["x"], got["y"]) == (-1800, 40)


@pytest.fixture
def scratch_settings(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    return tmp_path


def test_remember_and_read_back(scratch_settings):
    WP.remember((10, 20, 1400, 900), True)
    assert WP.saved() == {"x": 10, "y": 20, "w": 1400, "h": 900, "maximized": True}
    WP.remember((1, 2, 1100, 750), False, key="window.tab")
    assert WP.saved("window.tab")["w"] == 1100
    assert WP.saved()["w"] == 1400
    WP.remember(None, False)                    # nothing to keep: the old place stays
    assert WP.saved()["x"] == 10

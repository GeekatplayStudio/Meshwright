"""
What pywebview offers the page, with models already open when the window is made.

pywebview walks every public name of the API object (`dir()`), reads each one and
follows any object it finds, to offer nested methods as `api.a.b()`. Since tabs come
back at start (docs/design/MODEL_TABS.md §5f), models are open before the window
exists, and that walk used to follow `AppApi.svc` into the model on screen and on
into its arrays (`arr.T.T.T...`, a new object every time). It never finished, the
page got no API at all and the window sat empty with nothing working.

These run pywebview's own walk (`webview.util.inject_pywebview`) against the real
AppApi, with a model loaded and one parked, and require it to finish quickly and
offer exactly AppApi's own methods.
"""
import inspect
import json
import threading
from types import SimpleNamespace

import pytest

from test_workspace import _stl, _ws


class _Event:
    def set(self):
        pass


class _Window:
    def __init__(self, api):
        self._js_api = api
        self._functions = {}
        self._expose_lock = threading.Lock()
        self.events = SimpleNamespace(before_load=_Event(), _pywebviewready=_Event(), loaded=_Event())
        self.scripts = []

    def run_js(self, code):
        self.scripts.append(code)


def _offered(api, monkeypatch, timeout=20.0):
    """The function names pywebview would offer the page for `api`."""
    import webview.util as U

    monkeypatch.setattr(U, "load_js_files", lambda window, platform: ("", "%(functions)s"))
    window = _Window(api)
    done = threading.Event()

    class _Now:                                 # run pywebview's thread here, with a time limit
        def __init__(self, target):
            self.target = target

        def start(self):
            def run():
                try:
                    self.target()
                finally:
                    done.set()
            threading.Thread(target=run, daemon=True).start()

    monkeypatch.setattr(U, "Thread", _Now)
    U.inject_pywebview("edgechromium", window)
    assert done.wait(timeout), "pywebview never finished offering the API to the page"
    assert window.scripts, "pywebview offered nothing"
    return {f["func"] for f in json.loads(window.scripts[-1])}


def _own_methods():
    from app import AppApi
    return {n for n, v in inspect.getmembers(AppApi, inspect.isfunction) if not n.startswith("_")}


def test_the_page_gets_the_api_when_models_are_open_before_the_window(tmp_path, monkeypatch):
    from app import AppApi
    ws = _ws()
    api = AppApi(workspace=ws)
    try:
        assert api.load_model_file(_stl(tmp_path, "a.stl"), None, "new_tab")["success"]
        assert api.load_model_file(_stl(tmp_path, "b.stl", size=20.0), None, "new_tab")["success"]
        ws.tabs["t1"].svc.park()                # one put away, as every restored tab starts
        names = _offered(api, monkeypatch)
        assert {"tabs_list", "tab_switch", "load_model_file", "undo"} <= names
        assert names == _own_methods()
        assert not any("." in n for n in names), "engine objects leaked into the page's API"
    finally:
        ws.close()


def test_listing_the_api_reads_no_property(monkeypatch):
    """`svc` names the model of the call in progress; listing the API must not touch it."""
    from app import AppApi
    api = AppApi(workspace=_ws())
    try:
        def boom(self):
            raise AssertionError("svc was read while listing the API")
        monkeypatch.setattr(AppApi, "svc", property(boom))
        assert "svc" not in dir(api) and "ws" not in dir(api)
        assert set(dir(api)) == _own_methods()
    finally:
        api.ws.close()

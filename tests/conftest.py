"""
Tests must never write into the real %LOCALAPPDATA%\\Meshwright.

That folder holds crash-recovery snapshots, which after a crash can be the only copy of
someone's unsaved work. Things in this code base create a session there the moment they are
imported or constructed — mcp_server builds a MeshService at import, and several tests build
one with autosave on — so every test run used to leave a stub behind, and a developer's folder
ended up holding a hundred and seventy of them, indistinguishable from real ones.

The redirect happens here, at import, rather than in a fixture: some modules create their
service while pytest is still collecting, before any fixture has run. Tests that set
LOCALAPPDATA themselves (the session-store tests) still do, and get this sandbox back afterwards.
"""
import contextlib
import os
import shutil
import sys
import tempfile

import pytest

_SANDBOX = tempfile.mkdtemp(prefix="meshwright-tests-")
os.environ["LOCALAPPDATA"] = _SANDBOX
# Every test reads Meshwright in English, whatever language this computer's Windows uses
# (engine/i18n.py reads this at import; helper processes inherit it).
os.environ["MESHWRIGHT_LANG"] = "en"


def pytest_sessionfinish(session, exitstatus):
    shutil.rmtree(_SANDBOX, ignore_errors=True)


@pytest.fixture(autouse=True)
def _english_again():
    """A test that switches the language cannot leave the next one in another."""
    yield
    i18n = sys.modules.get("engine.i18n")
    if i18n is not None and i18n.language() != "en":
        i18n.set_language("en")
    os.environ["MESHWRIGHT_LANG"] = "en"


@pytest.fixture
def unwritable():
    """`with unwritable(path):` makes saving to `path` fail, the way each system does it.

    The file is made read-only. Windows then refuses to replace it, which is what a
    model that is open in another program looks like. macOS and Linux replace a
    read-only file without complaint (only the folder's permissions count), so there
    the folder is made read-only too: the temporary file a save starts with cannot be
    made. Either way the save has to fail, and say so.
    """
    @contextlib.contextmanager
    def lock(path):
        path = str(path)
        folder = os.path.dirname(path)
        os.chmod(path, 0o444)
        if os.name != "nt":
            os.chmod(folder, 0o555)
            if os.access(folder, os.W_OK):
                os.chmod(folder, 0o755)
                os.chmod(path, 0o666)
                pytest.skip("this account can write into a read-only folder (running as root)")
        try:
            yield
        finally:
            if os.name != "nt":
                os.chmod(folder, 0o755)
            os.chmod(path, 0o666)
    return lock

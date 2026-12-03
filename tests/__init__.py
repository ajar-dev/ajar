"""Test package setup: the write guard and a throwaway state folder, before any test runs.

AJAR_WRITE_ONLY_TO makes every write to any repository other than the sandbox fail before it reaches
`gh`, even with the fake one. AJAR_STATE_DIR keeps undo files and patches out of ~/.local/state.
The HTTP reader's default opener (used by the server and by check without gh's login) refuses every
request: tests pass their own fake opener, so nothing reaches api.github.com.
"""
import atexit
import os
import shutil
import tempfile

SANDBOX = "ajar-dev/demo-sandbox"
os.environ["AJAR_WRITE_ONLY_TO"] = SANDBOX
_STATE = tempfile.mkdtemp(prefix="ajar-test-state-")
os.environ["AJAR_STATE_DIR"] = _STATE
atexit.register(shutil.rmtree, _STATE, True)


def _no_network(request, *args, **kwargs):
    raise AssertionError(f"a test tried to reach the network: {getattr(request, 'full_url', request)}")


from ajar.server import github_http as _github_http  # noqa: E402

_github_http._OPENER.open = _no_network

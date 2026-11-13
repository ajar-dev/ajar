"""Test package setup: the write guard and a throwaway state folder, before any test runs.

AJAR_WRITE_ONLY_TO makes every write to any repository other than the sandbox fail before it reaches
`gh`, even with the fake one. AJAR_STATE_DIR keeps undo files and patches out of ~/.local/state.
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

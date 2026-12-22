"""Custom Hatch build hook for jupyterlab_pygments."""

import os
import sys

from hatchling.builders.hooks.plugin.interface import BuildHookInterface

_UNSET = object()


class CustomBuildHook(BuildHookInterface):
    """Expose the active Python executable to downstream npm scripts."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._previous_python = _UNSET

    def initialize(self, version, build_data):
        """Set PYTHON to sys.executable before jupyter-builder runs."""
        self._previous_python = os.environ.get("PYTHON", _UNSET)
        os.environ["PYTHON"] = sys.executable

    def finalize(self, version, build_data, artifact_path):
        """Restore the previous PYTHON environment variable value."""
        if self._previous_python is _UNSET:
            os.environ.pop("PYTHON", None)
        else:
            os.environ["PYTHON"] = self._previous_python
        self._previous_python = _UNSET

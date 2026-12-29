"""Plugin runtime: discovery, manifest validation, execution contract.

Plugins are workflow codifications (unlock, breakpoint, profiling) that run
in the CLI process against a live fpbinject-server through the Client SDK.
See docs/plugin-system-design.md for the full design.
"""

from fpbinject.plugins_runtime.errors import PluginError
from fpbinject.plugins_runtime.discovery import discover_plugins, load_plugin_module
from fpbinject.plugins_runtime.runner import run_plugin

__all__ = [
    "PluginError",
    "discover_plugins",
    "load_plugin_module",
    "run_plugin",
]

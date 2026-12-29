"""Plugin discovery: builtin, user, then project dirs (later wins)."""

import importlib.util
import os
from typing import Dict, List, Optional

from fpbinject.plugins_runtime.errors import PluginError
from fpbinject.plugins_runtime.manifest import load_manifest


class PluginInfo:
    def __init__(self, name: str, path: str, manifest: dict):
        self.name = name
        self.path = path
        self.manifest = manifest


def plugin_dirs(extra_dirs: Optional[List[str]] = None) -> List[str]:
    builtin = os.path.join(os.path.dirname(os.path.dirname(__file__)), "plugins")
    dirs = [
        builtin,
        os.path.join(os.path.expanduser("~"), ".fpbinject", "plugins"),
        os.path.join(os.getcwd(), ".fpbinject", "plugins"),
    ]
    if extra_dirs:
        dirs.extend(extra_dirs)
    return dirs


def discover_plugins(extra_dirs: Optional[List[str]] = None) -> Dict[str, PluginInfo]:
    """Scan plugin dirs; project overrides user overrides builtin.

    Invalid manifests are skipped (a broken third-party plugin must not
    take down the whole CLI); the skip is reported via the ``warnings``
    attribute on the returned dict subclass.
    """
    found: Dict[str, PluginInfo] = {}
    warnings: List[str] = []
    for d in plugin_dirs(extra_dirs):
        if not os.path.isdir(d):
            continue
        for entry in sorted(os.listdir(d)):
            pdir = os.path.join(d, entry)
            mf = os.path.join(pdir, "plugin.json")
            if not os.path.isdir(pdir) or not os.path.isfile(mf):
                continue
            try:
                manifest = load_manifest(mf)
            except PluginError as e:
                warnings.append(str(e))
                continue
            if manifest["name"] != entry:
                warnings.append(
                    f"{mf}: name {manifest['name']!r} != directory {entry!r}, skipped"
                )
                continue
            if not os.path.isfile(os.path.join(pdir, "plugin.py")):
                warnings.append(f"{pdir}: plugin.py missing, skipped")
                continue
            if manifest["name"] in found:
                warnings.append(
                    f"plugin {manifest['name']!r} at {found[manifest['name']].path} "
                    f"shadowed by {pdir}"
                )
            found[manifest["name"]] = PluginInfo(manifest["name"], pdir, manifest)
    result = _DiscoverResult(found)
    result.warnings = warnings
    return result


class _DiscoverResult(dict):
    warnings: List[str] = []


def load_plugin_module(info: PluginInfo):
    """Import plugin.py by path; it must expose run(ctx, params)."""
    path = os.path.join(info.path, "plugin.py")
    modname = "fpbinject_plugin_" + info.name.replace("-", "_")
    spec = importlib.util.spec_from_file_location(modname, path)
    if spec is None or spec.loader is None:
        raise PluginError("plugin_error", f"Cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
    except Exception as e:
        raise PluginError("plugin_error", f"Import of {path} failed: {e}")
    if not callable(getattr(module, "run", None)):
        raise PluginError("plugin_error", f"{path} does not define run(ctx, params)")
    return module

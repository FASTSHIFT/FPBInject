"""Load and validate plugin.json manifests; coerce run parameters.

JSON (not YAML) keeps the runtime dependency-free; the manifest is still
fully machine-readable for AI callers via ``plugin describe``.
"""

import json
import re
from typing import Any, Dict

from fpbinject.plugins_runtime.errors import PluginError

NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
PARAM_TYPES = ("string", "integer", "number", "boolean")
RISK_LEVELS = ("read-only", "device-write", "inject", "raw-serial")
HIGH_RISK = ("inject", "raw-serial")


def load_manifest(path: str) -> Dict[str, Any]:
    try:
        with open(path, "r", encoding="utf-8") as f:
            manifest = json.load(f)
    except (OSError, ValueError) as e:
        raise PluginError("bad_manifest", f"Cannot read manifest {path}: {e}")
    validate_manifest(manifest, path)
    return manifest


def validate_manifest(manifest: Any, path: str) -> None:
    if not isinstance(manifest, dict):
        raise PluginError("bad_manifest", f"{path}: manifest must be an object")
    name = manifest.get("name", "")
    if not isinstance(name, str) or not NAME_RE.match(name):
        raise PluginError("bad_manifest", f"{path}: invalid plugin name {name!r}")
    if not isinstance(manifest.get("version"), int) or manifest["version"] < 1:
        raise PluginError("bad_manifest", f"{path}: version must be a positive integer")
    if not isinstance(manifest.get("description"), str) or not manifest["description"]:
        raise PluginError("bad_manifest", f"{path}: description is required")
    risk = manifest.get("risk", "read-only")
    if risk not in RISK_LEVELS:
        raise PluginError("bad_manifest", f"{path}: invalid risk {risk!r}")
    params = manifest.get("params", {})
    if not isinstance(params, dict):
        raise PluginError("bad_manifest", f"{path}: params must be an object")
    for pname, spec in params.items():
        if not isinstance(spec, dict) or spec.get("type") not in PARAM_TYPES:
            raise PluginError(
                "bad_manifest", f"{path}: param {pname!r} needs a type in {PARAM_TYPES}"
            )
    caps = manifest.get("capabilities", [])
    if not isinstance(caps, list) or not all(isinstance(c, str) for c in caps):
        raise PluginError("bad_manifest", f"{path}: capabilities must be a string list")


def _coerce(pname: str, spec: Dict[str, Any], value: Any) -> Any:
    t = spec["type"]
    try:
        if t == "string":
            return str(value)
        if t == "integer":
            if isinstance(value, str):
                return int(value, 0)
            return int(value)
        if t == "number":
            return float(value)
        if t == "boolean":
            if isinstance(value, bool):
                return value
            s = str(value).lower()
            if s in ("true", "1", "yes"):
                return True
            if s in ("false", "0", "no"):
                return False
            raise ValueError(value)
    except (TypeError, ValueError):
        raise PluginError("bad_params", f"Param {pname!r} expects {t}, got {value!r}")
    return value


def coerce_params(manifest: Dict[str, Any], params: Dict[str, Any]) -> Dict[str, Any]:
    """Apply defaults, coerce types, reject unknown/missing params."""
    specs = manifest.get("params", {})
    unknown = set(params) - set(specs)
    if unknown:
        raise PluginError(
            "bad_params",
            "Unknown params: " + ", ".join(sorted(unknown)),
            known=sorted(specs),
        )
    out: Dict[str, Any] = {}
    for pname, spec in specs.items():
        if pname in params:
            out[pname] = _coerce(pname, spec, params[pname])
        elif "default" in spec:
            out[pname] = _coerce(pname, spec, spec["default"])
        elif spec.get("required"):
            raise PluginError("bad_params", f"Missing required param {pname!r}")
        else:
            out[pname] = None
    return out

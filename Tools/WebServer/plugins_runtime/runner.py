"""run_plugin: the single execution entry with the AI result contract."""

import os
import sys
import time
from typing import Any, Dict, Optional

from fpbinject.plugins_runtime.context import PluginContext
from fpbinject.plugins_runtime.discovery import discover_plugins, load_plugin_module
from fpbinject.plugins_runtime.errors import PluginError
from fpbinject.plugins_runtime.manifest import HIGH_RISK, coerce_params

DEVICE_CAPS = {
    "exec",
    "inject",
    "mem-read",
    "mem-write",
    "file",
    "serial-raw",
    "serial-read",
}


def _precheck(ctx: PluginContext, manifest: dict) -> None:
    caps = set(manifest.get("capabilities", []))
    if not caps & DEVICE_CAPS:
        return
    try:
        info = ctx.info().get("info", {})
    except Exception as e:
        raise PluginError("no_device", f"Cannot reach device info: {e}")
    if not info.get("ok"):
        raise PluginError("no_device", "Device not connected or not answering")
    if "exec" in caps and info.get("exec") != "enabled":
        raise PluginError("device_error", "exec is disabled on the device")
    if "inject" in caps:
        used = info.get("active_slots", 0)
        total = info.get("total_slots", 0)
        if total and used >= total:
            raise PluginError("no_slots", "No free FPB slot")


def run_plugin(
    name: str,
    params: Optional[Dict[str, Any]] = None,
    *,
    client=None,
    base_url: Optional[str] = None,
    yes: bool = False,
    timeout: float = 0.0,
    stream=None,
    extra_dirs=None,
) -> Dict[str, Any]:
    """Execute a plugin and return the result envelope.

    Envelope: {plugin, success, elapsed_ms, steps, result, error_code, error}.
    Never raises for plugin failures; the CLI maps success=False to exit 1.
    """
    t0 = time.time()
    stream = stream if stream is not None else sys.stderr
    ctx: Optional[PluginContext] = None
    envelope: Dict[str, Any] = {
        "plugin": name,
        "success": False,
        "elapsed_ms": 0,
        "steps": [],
        "result": {},
        "error_code": "",
        "error": "",
    }
    try:
        found = discover_plugins(extra_dirs)
        if name not in found:
            raise PluginError(
                "unknown_plugin", f"Plugin {name!r} not found", known=sorted(found)
            )
        info = found[name]
        manifest = info.manifest
        typed = coerce_params(manifest, params or {})
        readonly_actions = manifest.get("readonly_actions", [])
        is_readonly_action = typed.get("action") in readonly_actions
        if (
            manifest.get("risk", "read-only") in HIGH_RISK
            and not yes
            and not is_readonly_action
        ):
            raise PluginError(
                "confirmation_required",
                f"Plugin risk is {manifest['risk']!r}; pass --yes to run",
                risk=manifest["risk"],
            )
        if client is None:
            from fpbinject.client import Client

            url = base_url or os.environ.get("FPB_SERVER") or Client.DEFAULT_URL
            client = Client(base_url=url)
        ctx = PluginContext(client, typed, stream=stream, timeout=timeout)
        _precheck(ctx, manifest)
        module = load_plugin_module(info)
        result = module.run(ctx, typed)
        if not isinstance(result, dict):
            result = {"value": result}
        envelope["success"] = True
        envelope["result"] = result
    except PluginError as e:
        envelope["error_code"] = e.code
        envelope["error"] = e.message
        if e.details:
            envelope["result"] = dict(e.details)
    except Exception as e:  # noqa: BLE001 - contract: never leak tracebacks to AI
        envelope["error_code"] = "plugin_error"
        envelope["error"] = f"{type(e).__name__}: {e}"
    finally:
        if ctx is not None:
            for fn in reversed(ctx.cleanups):
                try:
                    fn()
                except Exception as e:  # noqa: BLE001
                    ctx.step("cleanup_error", error=str(e))
            envelope["steps"] = ctx.steps
        envelope["elapsed_ms"] = int((time.time() - t0) * 1000)
    return envelope

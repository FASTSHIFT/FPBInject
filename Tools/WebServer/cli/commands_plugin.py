"""Plugin subcommands (list / describe / run) for the FPB CLI.

Kept in its own module so cli.fpb_cli stays under the file-size limit.
The run path builds the Client from the resolved server URL and prints the
runner envelope; success=False flows into the existing exit-1 contract.
"""

import argparse

from fpbinject.plugins_runtime import discover_plugins, run_plugin


def _parse_raw_params(tokens):
    """Turn ['--target', 'x', '--calls=3', '--flag'] into a dict.

    A --key without a value (next token is another --key or end) is True.
    """
    params = {}
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if not tok.startswith("--"):
            raise ValueError(f"Unexpected token {tok!r}; params must be --key value")
        key = tok[2:]
        if "=" in key:
            k, v = key.split("=", 1)
            params[k] = v
            i += 1
        elif i + 1 < len(tokens) and not tokens[i + 1].startswith("--"):
            params[key] = tokens[i + 1]
            i += 2
        else:
            params[key] = True
            i += 1
    return params


def do_plugin_list():
    found = discover_plugins()
    return {
        "success": True,
        "plugins": [
            {
                "name": i.name,
                "version": i.manifest.get("version"),
                "description": i.manifest.get("description", ""),
                "risk": i.manifest.get("risk", "read-only"),
                "platform": i.manifest.get("platform", "any"),
                "idempotent": bool(i.manifest.get("idempotent", False)),
            }
            for i in sorted(found.values(), key=lambda x: x.name)
        ],
        "warnings": found.warnings,
    }


def do_plugin_describe(name):
    found = discover_plugins()
    if name not in found:
        return {
            "success": False,
            "error_code": "unknown_plugin",
            "error": f"Plugin {name!r} not found",
            "known": sorted(found),
        }
    return {"success": True, "manifest": found[name].manifest}


class PluginCommandsMixin:
    def plugin_list(self) -> None:
        self.output_json(do_plugin_list())

    def plugin_describe(self, name) -> None:
        self.output_json(do_plugin_describe(name))

    def plugin_run(self, name, raw_params) -> None:
        try:
            params = _parse_raw_params(raw_params or [])
        except ValueError as e:
            self.output_error(str(e))
            return
        yes = bool(params.pop("yes", False))
        timeout = float(params.pop("timeout", 0) or 0)
        base_url = getattr(self._proxy, "base_url", None)
        envelope = run_plugin(
            name,
            params,
            base_url=base_url,
            yes=yes,
            timeout=timeout,
        )
        self.output_json(envelope)


def add_plugin_parser(subparsers) -> None:
    from fpbinject.cli.connection_plan import CommandPolicy

    plugin_parser = subparsers.add_parser(
        "plugin",
        help="Run workflow plugins (unlock, breakpoint, profiling, MPU guard)",
        description=(
            "Workflow plugins codify multi-step device procedures. Discover them "
            "with 'plugin list', read a plugin's parameter schema with 'plugin "
            "describe <name>', then 'plugin run <name> --key value ...'. "
            "High-risk plugins (inject / raw-serial) require --yes."
        ),
        epilog=(
            "Common plugins:\n"
            "  nuttx-debugmon-unlock  unlock DebugMonitor after a reset (idempotent)\n"
            "  nuttx-breakpoint       software breakpoint: set/wait/resume/remove\n"
            "  func-profiler          per-function cycle + cache-miss profiling\n"
            "  dwt-sampler            DWT profiling-counter window sampling\n"
            "  mpu-guard              temporary MPU guard region (free region only)\n"
            "\n"
            "Example: fpbinject plugin run nuttx-debugmon-unlock --yes"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    plugin_sub = plugin_parser.add_subparsers(dest="plugin_action")
    pl = plugin_sub.add_parser("list", help="List available plugins (JSON)")
    pl.set_defaults(command_policy=CommandPolicy.OFFLINE)
    pd = plugin_sub.add_parser("describe", help="Show a plugin's parameter schema")
    pd.set_defaults(command_policy=CommandPolicy.OFFLINE)
    pd.add_argument("name", help="Plugin name")
    pr = plugin_sub.add_parser("run", help="Run a plugin")
    pr.set_defaults(command_policy=CommandPolicy.DEVICE)
    pr.add_argument("name", help="Plugin name")
    pr.add_argument(
        "params",
        nargs=argparse.REMAINDER,
        help="--key value pairs (see plugin describe); --yes and --timeout are reserved",
    )

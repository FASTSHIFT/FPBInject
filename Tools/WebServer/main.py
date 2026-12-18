#!/usr/bin/env python3

# MIT License
# Copyright (c) 2025 - 2026 _VIFEXTech

"""
FPBInject Web Server
A web-based control interface for FPBInject runtime code injection.

Module structure:
- state.py: Application state management
- device_worker.py: Device worker thread management
- fpb_inject.py: FPB injection operations
- file_watcher.py: File system monitoring
- routes.py: Flask API routes
- main.py: Application entry point
"""

import argparse
import importlib
import importlib.metadata
import logging
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import webbrowser
import threading


def _bootstrap_fpbinject_package():
    """Allow running ``./main.py`` directly without installing the package.

    After packaging (S0) all imports use the ``fpbinject.`` prefix. When this
    script is executed directly (``./main.py`` / ``python main.py``), the
    ``fpbinject`` package may not be importable because the physical directory
    is ``Tools/WebServer`` (not named ``fpbinject``) and its parent is not on
    ``sys.path``. This registers the current directory as the ``fpbinject``
    package so offline/no-install usage keeps working.
    """
    try:
        import fpbinject  # noqa: F401

        return
    except ModuleNotFoundError:
        pass

    import types

    pkg_dir = os.path.dirname(os.path.abspath(__file__))
    pkg = types.ModuleType("fpbinject")
    pkg.__path__ = [pkg_dir]
    sys.modules["fpbinject"] = pkg
    # Make submodule absolute imports (from fpbinject.core import ...) resolve.
    if pkg_dir not in sys.path:
        sys.path.insert(0, pkg_dir)


_bootstrap_fpbinject_package()

# Imports below intentionally follow the bootstrap so that direct execution
# (./main.py) can register the fpbinject package first; hence the E402 noqa.
from flask import Flask  # noqa: E402

from fpbinject.routes import register_routes  # noqa: E402
from fpbinject.core.state import state  # noqa: E402
from fpbinject.fpb_inject import serial_open  # noqa: E402
from fpbinject.services.device_worker import start_worker, stop_worker  # noqa: E402
from fpbinject.services.file_watcher_manager import (  # noqa: E402
    restore_file_watcher,
)
from fpbinject.utils.net import (  # noqa: E402
    is_port_available as check_port_available,
)
from fpbinject.utils.net import get_port_owner  # noqa: E402
from fpbinject.utils.port_lock import acquire_port_lock  # noqa: E402

# Get the directory where this script is located
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))

# Package root (templates/ static/), resolved via importlib.resources so it
# works from source and from an installed wheel alike.
try:
    from importlib.resources import files as _res_files

    _PKG_DIR = str(_res_files("fpbinject"))
except Exception:  # pragma: no cover
    _PKG_DIR = SCRIPT_DIR

# Module logger
logger = logging.getLogger(__name__)


def check_requirements():
    """Check if all required packages from requirements.txt are installed.

    Returns True if all packages are available or user chose to continue.
    """
    req_path = os.path.join(SCRIPT_DIR, "..", "requirements.txt")
    if not os.path.exists(req_path):
        return True

    missing = []
    with open(req_path, "r") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            # Extract package name (strip version specifiers)
            pkg_name = line.split(">=")[0].split("==")[0].split("<")[0].strip()
            if not pkg_name:
                continue
            # Use importlib.metadata to check by distribution (pip) name
            # This correctly handles cases like pyserial (pip) -> serial (import)
            try:
                importlib.metadata.distribution(pkg_name)
            except importlib.metadata.PackageNotFoundError:
                missing.append(line)

    if not missing:
        return True

    print(f"\n⚠️  Missing {len(missing)} required package(s):")
    for pkg in missing:
        print(f"   - {pkg}")
    print()

    # Non-interactive mode (CI, piped stdin): skip
    if not sys.stdin.isatty():
        print("Non-interactive mode, skipping install prompt.")
        return True

    try:
        answer = (
            input("Install now? [Y/n/q] (Y=install, n=skip, q=quit): ").strip().lower()
        )
    except (EOFError, KeyboardInterrupt):
        return True

    if answer == "q":
        print("Aborted.")
        sys.exit(0)
    elif answer in ("", "y", "yes"):
        print(f"Installing: {' '.join(missing)}")
        ret = subprocess.call([sys.executable, "-m", "pip", "install"] + missing)
        if ret != 0:
            print("⚠️  Some packages failed to install, continuing anyway...")
        else:
            print("✅ All packages installed successfully.")
    else:
        print("Skipping install, continuing...")

    return True


def check_toolchain():
    """Check if gdb-multiarch is installed.

    Returns True if available or user chose to continue.
    """
    if shutil.which("gdb-multiarch"):
        return True

    print("\n⚠️  'gdb-multiarch' not found in PATH.")
    print("   GDB features (symbol lookup, struct layout, watch expressions)")
    print("   will not be available without it.")
    print()
    print("   Install on Debian/Ubuntu:")
    print("     sudo apt-get install gdb-multiarch")
    print()

    # Non-interactive mode: skip
    if not sys.stdin.isatty():
        print("Non-interactive mode, continuing without gdb-multiarch.")
        return True

    try:
        answer = (
            input("Continue without GDB? [Y/n/q] (Y=continue, q=quit): ")
            .strip()
            .lower()
        )
    except (EOFError, KeyboardInterrupt):
        return True

    if answer == "q":
        print("Aborted.")
        sys.exit(0)

    return True


def create_app(auth_token=None):
    """Create and configure the Flask application.

    Args:
        auth_token: If provided, enable token-based auth for non-localhost access.
                    If None, no authentication is required (--no-auth mode).
    """
    app = Flask(
        "fpbinject",
        template_folder=os.path.join(_PKG_DIR, "templates"),
        static_folder=os.path.join(_PKG_DIR, "static"),
    )
    # Keep web pages out of the API (Host / Origin); no CORS on purpose.
    from fpbinject.app.guard import init_request_guard

    init_request_guard(app)

    if auth_token:
        from fpbinject.app.middleware import init_auth

        init_auth(app, auth_token)

    register_routes(app)
    return app


def parse_args():
    """Parse command line arguments."""
    from fpbinject.version import __version__ as _server_version

    parser = argparse.ArgumentParser(description="FPBInject Web Server")
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {_server_version}",
    )
    parser.add_argument(
        "--host",
        type=str,
        default="0.0.0.0",
        help="Host to bind the server (default: 0.0.0.0)",
    )
    parser.add_argument(
        "--http-port",
        type=int,
        default=5500,
        help="HTTP port for the web server to listen on (default: 5500)",
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="Run in debug mode",
    )
    parser.add_argument(
        "--skip-port-check",
        action="store_true",
        help="Skip port availability check (use with caution)",
    )
    parser.add_argument(
        "--no-browser",
        action="store_true",
        help="Do not auto-open browser on startup",
    )
    parser.add_argument(
        "--no-auth",
        action="store_true",
        help="Disable token authentication for non-localhost access",
    )
    parser.add_argument(
        "--no-mdns",
        action="store_true",
        help="Disable mDNS service advertisement",
    )
    parser.add_argument(
        "--config",
        type=str,
        default=None,
        help="Path to the config file. If omitted: when interactive, offer to "
        "create ./.fpbinject.json in the current directory; when "
        "non-interactive (CI/auto-launched), run with in-memory defaults.",
    )

    # Serial/connection parameters (--port, --baudrate, ...) are generated from
    # the shared config schema so server and CLI stay in sync.
    from fpbinject.core.arg_schema import add_connection_args

    add_connection_args(parser)
    return parser.parse_args()


def invocation_commands():
    """Return (server_cmd, cli_cmd) matching how the tool was invoked.

    After packaging the tool ships as the console scripts ``fpbinject-server``
    and ``fpbinject``. When run from source the entry points are ``./main.py``
    and ``fpb_cli.py``. Hints printed to users must match the actual invocation,
    so derive the names from ``sys.argv[0]`` rather than hardcoding them.
    """
    server_prog = os.path.basename(sys.argv[0]) or "fpbinject-server"
    if server_prog.endswith(".py"):
        return f"./{server_prog}", "fpb_cli.py"
    return server_prog, "fpbinject"


# Config filename created on interactive first run in the current directory.
_LOCAL_CONFIG_NAME = ".fpbinject.json"
# Legacy filename from before the packaging change; still honored if present.
_LEGACY_CONFIG_NAME = "config.json"


def _discover_existing_config():
    """Return the path of an existing config to reuse, or None.

    Search order (first hit wins):
      1. ./.fpbinject.json          (new, current directory)
      2. ./config.json              (legacy, current directory)
      3. <package dir>/config.json  (legacy in-place install location)
    This preserves pre-packaging setups so users don't lose their config.
    """
    candidates = [
        os.path.join(os.getcwd(), _LOCAL_CONFIG_NAME),
        os.path.join(os.getcwd(), _LEGACY_CONFIG_NAME),
        os.path.join(SCRIPT_DIR, _LEGACY_CONFIG_NAME),
    ]
    for path in candidates:
        if os.path.isfile(path):
            return os.path.abspath(path)
    return None


def resolve_config_path(cli_config, skip_prompt=False):
    """Decide which config path AppState should use.

    Returns a filesystem path, or None for in-memory mode (no persistence).

    Rules (see docs/packaging-and-distribution-design.md 4.1):
      1. --config given -> use it verbatim (created on first save).
      2. no --config, an existing config is discovered -> reuse it
         (incl. legacy ./config.json or the in-place package config.json).
      3. no --config, non-interactive -> in-memory (never blocks input()).
      4. no --config, interactive TTY -> ask whether to create
         ./.fpbinject.json here; yes -> that path, no -> in-memory.

    ``skip_prompt=True`` short-circuits rule 4: when the user supplied
    connection parameters on the command line they clearly do not want to rely
    on a JSON config, so run with in-memory defaults instead of prompting.
    Rules 1 and 2 still apply (an explicit --config or an existing config is
    honored, since those never block on input).
    """
    if cli_config:
        return os.path.abspath(os.path.expanduser(cli_config))

    # Reuse an existing config (new or legacy) without prompting.
    existing = _discover_existing_config()
    if existing:
        logger.info(f"Using existing config: {existing}")
        return existing

    # Non-interactive (auto-launched by CLI, CI, headless): never prompt.
    if not sys.stdin.isatty():
        logger.info("No --config and non-interactive: using in-memory defaults")
        return None

    # Connection flags supplied: user opted out of JSON config; don't prompt.
    if skip_prompt:
        logger.info("No --config but connection flags given: using in-memory defaults")
        return None

    local_path = os.path.abspath(os.path.join(os.getcwd(), _LOCAL_CONFIG_NAME))

    try:
        answer = input(f"No config found. Create {local_path}? [Y/n] ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        answer = "n"

    if answer in ("", "y", "yes"):
        return local_path

    print(
        "Running with in-memory defaults (no config will be saved).",
        file=sys.stderr,
    )
    return None


def restore_state(connect=True):
    """Restore serial connection state and file watcher.

    ``connect=False`` skips the serial auto-connect; main() has already done
    it first when a serial port was given on the command line.
    """
    device = state.device

    # Restore file watcher if auto_compile is enabled
    if device.auto_compile and device.watch_dirs:
        logger.info(
            f"Restoring file watcher for {len(device.watch_dirs)} directories..."
        )
        restore_file_watcher()
        logger.info("File watcher restored")

    # Restore ELF file watcher if elf_path is configured
    if device.elf_path:
        from fpbinject.services.file_watcher_manager import start_elf_watcher

        logger.info(f"Restoring ELF file watcher for: {device.elf_path}")
        if start_elf_watcher(device.elf_path):
            logger.info("ELF file watcher restored")
        else:
            logger.warning("Failed to restore ELF file watcher")

    # Restore log file recording if enabled
    if device.log_file_enabled and device.log_file_path:
        from fpbinject.services.log_recorder import log_recorder

        logger.info(f"Restoring log file recording: {device.log_file_path}")
        success, error = log_recorder.start(
            device.log_file_path,
            append=device.log_file_append,
            timestamp=device.log_file_timestamp,
        )
        if success:
            logger.info("Log file recording restored")
        else:
            logger.warning(f"Failed to restore log recording: {error}")
            device.log_file_enabled = False

    # Start GDB integration if ELF path is configured (works offline too)
    if device.elf_path and os.path.exists(device.elf_path):
        from fpbinject.core.gdb_manager import start_gdb_async

        logger.info(f"Auto-starting GDB for ELF: {device.elf_path}")
        start_gdb_async(state)

    if connect:
        auto_connect_serial()


def auto_connect_serial():
    """Connect to the configured serial port when auto-connect is enabled.

    Returns None when connected, or when there is nothing to do. Otherwise
    returns the reason the port could not be used (``[code] message``); the
    failure is logged here either way.
    """
    device = state.device

    # Check auto-connect conditions
    if not device.auto_connect or not device.port:
        return None

    logger.info(f"Auto-connecting to {device.port}...")

    # Another FPBInject process holding the port is refused before we open it
    lock, lock_error = acquire_port_lock(device.port)
    if lock_error:
        logger.error(f"Auto-connect failed: {lock_error}")
        return lock_error

    # Start worker first
    start_worker(device)

    ser, error = serial_open(device.port, device.baudrate, device.timeout)
    if error:
        lock.release()
        stop_worker(device)
        logger.error(f"Auto-connect failed: {error}")
        return error

    state.port_lock = lock
    device.ser = ser

    # Start virtual serial passthrough if enabled
    if getattr(device, "vserial_enable", False):
        from fpbinject.services.virtual_serial import VirtualSerialService

        if device.vserial is None:
            device.vserial = VirtualSerialService(device)
        vs_ok, vs_err = device.vserial.start(
            symlink=getattr(device, "vserial_symlink", "auto"),
        )
        if vs_ok:
            logger.info(f"Virtual serial ready: {device.vserial.status().get('slave')}")
        else:
            logger.warning(f"Virtual serial start failed: {vs_err}")

    logger.info(f"Auto-connected to {device.port}")
    return None


def main():
    """Main entry point."""
    args = parse_args()

    # Configure logging early
    logging.basicConfig(
        level=logging.DEBUG if args.debug else logging.INFO,
        format="%(asctime)s [TID:%(thread)d] [%(levelname)s] %(name)s: %(message)s",
    )

    # Reduce verbosity of Flask/Werkzeug request logs
    logging.getLogger("werkzeug").setLevel(logging.WARNING)

    from fpbinject.banner import print_banner

    print_banner("Web Server")

    # Collect command-line connection/transfer flags first: if any were given,
    # the user opted out of JSON config, so skip the interactive create prompt.
    from fpbinject.core.arg_schema import apply_overrides, connection_overrides

    overrides = connection_overrides(args)

    # Resolve and apply the config path (may prompt when interactive, unless
    # connection flags were supplied).
    state.configure(resolve_config_path(args.config, skip_prompt=bool(overrides)))

    # Overlay the flags on top of the loaded config (flag > config.json >
    # schema default). These affect this run only and are not persisted back.
    if overrides:
        apply_overrides(state.device, overrides)
        # Passing a serial port on the command line implies "connect on start"
        # unless the user explicitly set --no-auto-connect.
        if "port" in overrides and args.auto_connect is None:
            state.device.auto_connect = True

    # Check dependencies
    check_requirements()

    # Check toolchain (gdb-multiarch)
    check_toolchain()

    # Check if port is already in use, unless skipped
    if not args.skip_port_check:
        if not check_port_available(args.host, args.http_port):
            owner = get_port_owner(args.http_port)

            # Check if it's a CLI-launched server
            from fpbinject.cli.server_proxy import get_cli_server_pid, stop_cli_server

            cli_pid = get_cli_server_pid(args.http_port)

            # Show who is occupying the port
            logger.error(f"❌ Port {args.http_port} is already in use!")
            if owner:
                logger.error(f"   Process: {owner['name']} (PID {owner['pid']})")
                logger.error(f"   Command: {owner['cmdline']}")
            else:
                logger.error("   Could not identify the occupying process.")

            if cli_pid and owner and cli_pid == owner.get("pid"):
                logger.warning(
                    f"   ⚡ This is a CLI-launched background server (PID {cli_pid})."
                )
                try:
                    answer = input("   Terminate it and continue? [Y/n] ")
                except (EOFError, KeyboardInterrupt):
                    answer = "n"
                if answer.strip().lower() in ("", "y", "yes"):
                    result = stop_cli_server()
                    if result.get("success"):
                        logger.info(f"   ✅ {result['message']}")
                        import time as _time

                        _time.sleep(0.5)
                    else:
                        logger.error(f"   ❌ {result.get('error', 'Unknown error')}")
                        sys.exit(1)
                else:
                    logger.info("   Aborted.")
                    sys.exit(0)
            else:
                server_cmd, cli_cmd = invocation_commands()
                logger.error("")
                logger.error("   Options:")
                if cli_pid:
                    logger.error(
                        f"     {cli_cmd} server-stop"
                        f"  - stop the CLI-launched server (PID {cli_pid})"
                    )
                if owner:
                    logger.error(
                        f"     kill {owner['pid']}"
                        "  - terminate the process holding the port"
                    )
                logger.error(
                    f"     {server_cmd} --http-port {args.http_port + 1}"
                    "  - start on a different port instead"
                )
                logger.error(
                    f"     {server_cmd} --skip-port-check"
                    "  - bypass the check and start anyway (not recommended)"
                )
                sys.exit(1)

    # A serial port given on the command line is a request, like --http-port:
    # connect before starting anything else and exit non-zero when it cannot
    # be used, so a script launching the server can tell. A port that merely
    # comes from config.json stays non-fatal (the UI can pick another one).
    explicit_port = "port" in overrides
    if explicit_port:
        connect_error = auto_connect_serial()
        if connect_error:
            reason = re.sub(r"^\[\w+\]\s*", "", connect_error)
            logger.error(f"❌ Cannot use serial port {state.device.port}")
            logger.error(f"   {reason}")
            server_cmd, _ = invocation_commands()
            logger.error("")
            logger.error("   Options:")
            logger.error("     Close the program that holds the port, then retry")
            logger.error(f"     {server_cmd} --port <other port>  - use another port")
            logger.error(
                f"     {server_cmd} --no-auto-connect  - start without connecting"
            )
            sys.exit(1)

    # Generate auth token
    token = None if args.no_auth else secrets.token_hex(4)

    app = create_app(auth_token=token)

    # Restore previous state (auto-connect, unless already done above)
    restore_state(connect=not explicit_port)

    local_url = f"http://127.0.0.1:{args.http_port}"
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        lan_ip = s.getsockname()[0]
        s.close()
    except Exception:
        lan_ip = "unavailable"
    lan_url = f"http://{lan_ip}:{args.http_port}"
    network_url = f"{lan_url}?token={token}" if token else lan_url

    # Build banner with dynamic width
    title = "FPBInject Web Server Started"
    info_lines = [
        ("🏠 Local:  ", local_url),
        ("🌐 Network:", network_url),
    ]
    if token:
        info_lines.append(("🔑 Token:  ", token))
    else:
        info_lines.append(("⚠️  Auth:   ", "disabled (--no-auth)"))

    # Each emoji label occupies ~14 display columns (2 pad + emoji(2) + space + text + pad)
    # Calculate inner width from longest value, minimum fits the title
    label_cols = 14  # display columns for "  🏠 Local:   " etc.
    max_val_len = max(len(v) for _, v in info_lines)
    inner_width = max(len(title) + 8, label_cols + max_val_len + 2)

    banner_lines = []
    banner_lines.append(f"  ╔{'═' * inner_width}╗")
    banner_lines.append(f"  ║{title:^{inner_width}s}║")
    banner_lines.append(f"  ╠{'═' * inner_width}╣")
    val_width = inner_width - label_cols
    for label, value in info_lines:
        banner_lines.append(f"  ║  {label} {value:<{val_width}s}║")
    banner_lines.append(f"  ╚{'═' * inner_width}╝")
    print("\n" + "\n".join(banner_lines) + "\n", flush=True)

    if not args.no_browser:
        threading.Timer(1.0, webbrowser.open, args=[local_url]).start()

    advertiser = None
    if not args.no_mdns:
        try:
            from fpbinject.services.mdns_advertiser import MdnsAdvertiser
            from fpbinject.version import __version__ as _server_version

            advertiser = MdnsAdvertiser(
                port=args.http_port,
                version=_server_version,
                auth_mode="none" if args.no_auth else "token",
            )
            advertiser.register()
        except Exception as e:
            logger.warning("mDNS advertise failed (continuing without): %s", e)
            advertiser = None

    try:
        app.run(host=args.host, port=args.http_port, debug=args.debug, threaded=True)
    finally:
        if advertiser is not None:
            advertiser.unregister()


if __name__ == "__main__":
    main()

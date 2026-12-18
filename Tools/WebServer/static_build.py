#!/usr/bin/env python3

# MIT License
# Copyright (c) 2025 - 2026 _VIFEXTech

"""
Build the browser-only (WebSerial) workbench as a static site.

The page is the normal workbench template rendered with ``static_mode=True``.
It starts a Web Worker that runs this WebServer's own Python code (Flask
app, fl protocol, file transfer, symbol routes) in Pyodide, and talks to the
device over the Web Serial API. No server is needed; host it anywhere that
serves HTTPS (or open it from ``localhost``), and use Chrome or Edge 137+.

Code injection, watch expressions and the other features that need the host
toolchain are hidden in this build.

Pyodide and the wheels the server needs (Flask and its dependencies) are
downloaded once into a cache and checked against the SHA-256 hashes in
``static_build_deps.json``; ``--offline`` uses the cache only.

Usage::

    python -m fpbinject.static_build -o dist/webserial
    python3 -m http.server 8000 --bind 127.0.0.1 --directory dist/webserial
"""

import argparse
import hashlib
import json
import os
import shutil
import sys
import urllib.request
import zipfile

from jinja2 import Environment, FileSystemLoader, select_autoescape

PKG_DIR = os.path.dirname(os.path.abspath(__file__))
TEMPLATE_DIR = os.path.join(PKG_DIR, "templates")
STATIC_DIR = os.path.join(PKG_DIR, "static")
BROWSER_PY_DIR = os.path.join(STATIC_DIR, "py", "fpb_browser")
DEPS_FILE = os.path.join(PKG_DIR, "static_build_deps.json")

# Written into every build. An existing output directory is reused only if
# it holds this marker, and then only the entries below are replaced, so
# whatever else is there (.git, CNAME of a Pages checkout) is kept.
MARKER = ".fpbinject-webserial"
OWN_ENTRIES = ("index.html", ".nojekyll", "static", MARKER)

# Package parts that never run in the browser
SOURCE_SKIP_DIRS = {"tests", "static", "templates", "node_modules", "docs", "dist"}
SOURCE_SKIP_FILES = {"static_build.py"}


class BuildError(Exception):
    """The site cannot be built; the message says why."""


def load_deps() -> dict:
    with open(DEPS_FILE, encoding="utf-8") as f:
        return json.load(f)


def default_cache_dir() -> str:
    try:
        from platformdirs import user_cache_dir

        return os.path.join(user_cache_dir("fpbinject"), "webserial")
    except ImportError:  # pragma: no cover - platformdirs is a dependency
        return os.path.join(os.path.expanduser("~"), ".cache", "fpbinject")


def _sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def fetch(url: str, sha256: str, cache_dir: str, offline: bool = False) -> str:
    """Path of the file at ``url`` in the cache, downloaded if missing.

    The file must have the given SHA-256; a cached file that does not is
    downloaded again, and a download that does not is an error.
    """
    path = os.path.join(cache_dir, sha256[:16], os.path.basename(url))
    if os.path.isfile(path) and _sha256(path) == sha256:
        return path
    if offline:
        raise BuildError(f"Not in the cache ({cache_dir}) and --offline: {url}")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".part"
    try:
        with urllib.request.urlopen(url, timeout=120) as r, open(tmp, "wb") as f:
            shutil.copyfileobj(r, f)
    except OSError as e:
        raise BuildError(f"Download failed: {url}: {e}") from None
    got = _sha256(tmp)
    if got != sha256:
        os.remove(tmp)
        raise BuildError(f"SHA-256 mismatch for {url}: expected {sha256}, got {got}")
    os.replace(tmp, path)
    return path


def render_index() -> str:
    """index.html with the WebSerial scripts and relative asset paths."""
    env = Environment(
        loader=FileSystemLoader(TEMPLATE_DIR),
        autoescape=select_autoescape(["html"]),
    )
    html = env.get_template("index.html").render(static_mode=True)
    # Relative paths, so the site also works below a sub-path (GitHub Pages)
    return html.replace('"/static/', '"static/')


def source_files():
    """(path in the zip, file) of the server's Python code and fpb_browser."""
    out = []
    for dirpath, dirnames, filenames in os.walk(PKG_DIR):
        rel_dir = os.path.relpath(dirpath, PKG_DIR)
        dirnames[:] = sorted(
            d
            for d in dirnames
            if d not in SOURCE_SKIP_DIRS
            and not d.startswith((".", "__pycache__"))
            and os.path.isfile(os.path.join(dirpath, d, "__init__.py"))
        )
        for name in sorted(filenames):
            if not name.endswith(".py") or name in SOURCE_SKIP_FILES:
                continue
            rel = name if rel_dir == "." else os.path.join(rel_dir, name)
            out.append(
                ("fpbinject/" + rel.replace(os.sep, "/"), os.path.join(dirpath, name))
            )
    for name in sorted(os.listdir(BROWSER_PY_DIR)):
        if name.endswith(".py"):
            out.append((f"fpb_browser/{name}", os.path.join(BROWSER_PY_DIR, name)))
    return out


def write_sources_zip(path: str) -> None:
    """The sources as a zip with fixed dates, so builds are reproducible."""
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for arc, src in source_files():
            info = zipfile.ZipInfo(arc, date_time=(2020, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            with open(src, "rb") as f:
                z.writestr(info, f.read())


def _within(path: str, root: str) -> bool:
    """True if ``path`` is ``root`` or below it (False across drives)."""
    try:
        return os.path.commonpath([path, root]) == root
    except ValueError:  # Windows: different drives
        return False


def _check_output_dir(out_dir: str) -> None:
    """Refuse an output directory the build could damage.

    Paths are compared after resolving symlinks. The sources (the package,
    or anything inside its static/ or templates/) are never used. An
    existing directory must be empty or hold the MARKER of an earlier
    build; even then the build replaces only OWN_ENTRIES.
    """
    real = os.path.realpath(out_dir)
    pkg = os.path.realpath(PKG_DIR)
    if _within(pkg, real):
        raise BuildError(f"Refusing to build into {out_dir}: it holds the sources")
    for src in (STATIC_DIR, TEMPLATE_DIR):
        if _within(real, os.path.realpath(src)):
            raise BuildError(f"Refusing to build into {out_dir}: it holds the sources")
    if os.path.exists(real) and not os.path.isdir(real):
        raise BuildError(f"Refusing to build into {out_dir}: it is a file")
    if os.path.isdir(real) and os.listdir(real):
        if not os.path.isfile(os.path.join(real, MARKER)):
            raise BuildError(
                f"Refusing to build into {out_dir}: it is not empty and not an "
                f"earlier WebSerial build (no {MARKER} file)"
            )


def _clear_own_entries(out_dir: str) -> None:
    for name in OWN_ENTRIES:
        path = os.path.join(out_dir, name)
        if os.path.isdir(path) and not os.path.islink(path):
            shutil.rmtree(path)
        elif os.path.lexists(path):
            os.remove(path)


def build(out_dir: str, cache_dir: str = None, offline: bool = False) -> str:
    """Write the static site to ``out_dir`` and return its real path."""
    _check_output_dir(out_dir)
    deps = load_deps()
    cache_dir = cache_dir or default_cache_dir()

    # Download (or find in the cache) everything first: a failed download
    # leaves an earlier build untouched
    pyo = deps["pyodide"]
    pyodide_files = {
        name: fetch(pyo["base_url"] + name, sha, cache_dir, offline)
        for name, sha in pyo["files"].items()
    }
    for name, sha in pyo["packages"].values():
        pyodide_files[name] = fetch(pyo["base_url"] + name, sha, cache_dir, offline)
    wheels = {
        w["file"]: fetch(w["url"], w["sha256"], cache_dir, offline)
        for w in deps["wheels"]
    }

    out_dir = os.path.realpath(out_dir)
    os.makedirs(out_dir, exist_ok=True)
    _clear_own_entries(out_dir)
    static_out = os.path.join(out_dir, "static")
    shutil.copytree(
        STATIC_DIR,
        static_out,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store", "py"),
    )

    pyodide_out = os.path.join(static_out, "pyodide")
    os.makedirs(pyodide_out)
    for name, src in pyodide_files.items():
        shutil.copyfile(src, os.path.join(pyodide_out, name))

    py_out = os.path.join(static_out, "py")
    os.makedirs(py_out)
    for name, src in wheels.items():
        shutil.copyfile(src, os.path.join(py_out, name))
    write_sources_zip(os.path.join(py_out, "fpbinject.zip"))
    manifest = {
        "pyodide_version": pyo["version"],
        "pyodide_packages": sorted(pyo["packages"]),
        "wheels": sorted(wheels),
        "sources": "fpbinject.zip",
    }
    with open(os.path.join(py_out, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2)

    with open(os.path.join(out_dir, "index.html"), "w", encoding="utf-8") as f:
        f.write(render_index())
    # GitHub Pages: serve files as they are
    open(os.path.join(out_dir, ".nojekyll"), "w").close()
    with open(os.path.join(out_dir, MARKER), "w", encoding="utf-8") as f:
        f.write(
            "Built by python -m fpbinject.static_build. A later build replaces "
            + ", ".join(OWN_ENTRIES)
            + " here and nothing else.\n"
        )
    return out_dir


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Build the browser-only (WebSerial) FPBInject workbench."
    )
    parser.add_argument(
        "-o",
        "--output",
        default="dist/webserial",
        help="output directory, default: dist/webserial (an existing one must "
        f"be empty or an earlier build; only {', '.join(OWN_ENTRIES)} are replaced)",
    )
    parser.add_argument(
        "--cache",
        default=None,
        help=f"download cache, default: {default_cache_dir()}",
    )
    parser.add_argument(
        "--offline",
        action="store_true",
        help="do not download; use only files already in the cache",
    )
    args = parser.parse_args(argv)
    try:
        out = build(args.output, args.cache, args.offline)
    except BuildError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    print(f"WebSerial workbench written to {out}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())

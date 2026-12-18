#!/usr/bin/env python3

# MIT License
# Copyright (c) 2025 - 2026 _VIFEXTech

"""Tests for static_build.py (the browser-only WebSerial workbench).

Downloads are replaced by small local files (file:// URLs with their real
hashes), so the tests need no network.
"""

import hashlib
import json
import os
import zipfile

import pytest

from fpbinject import static_build


def _file(tmp_path, name, data):
    path = tmp_path / "upstream" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


@pytest.fixture
def deps(tmp_path, monkeypatch):
    """A static_build_deps.json whose files are small local stand-ins."""
    up = tmp_path / "upstream"
    files = {}
    for name in static_build.load_deps()["pyodide"]["files"]:
        data = f"fake {name}".encode()
        _file(tmp_path, name, data)
        files[name] = hashlib.sha256(data).hexdigest()
    packages = {}
    for pkg in ("jinja2", "markupsafe"):
        name = f"{pkg}-1.0-py3-none-any.whl"
        data = f"fake {pkg}".encode()
        _file(tmp_path, name, data)
        packages[pkg] = [name, hashlib.sha256(data).hexdigest()]
    wheel = b"fake flask"
    wheel_path = _file(tmp_path, "flask-9-py3-none-any.whl", wheel)
    fake = {
        "pyodide": {
            "version": "0.0.1",
            "base_url": up.as_uri() + "/",
            "files": files,
            "packages": packages,
        },
        "wheels": [
            {
                "file": "flask-9-py3-none-any.whl",
                "url": wheel_path.as_uri(),
                "sha256": hashlib.sha256(wheel).hexdigest(),
            }
        ],
    }
    monkeypatch.setattr(static_build, "load_deps", lambda: fake)
    return {"deps": fake, "cache": str(tmp_path / "cache")}


def test_the_pinned_deps_file_is_complete():
    deps = static_build.load_deps()
    pyo = deps["pyodide"]
    assert set(pyo["files"]) == {
        "pyodide.mjs",
        "pyodide.asm.mjs",
        "pyodide.asm.wasm",
        "python_stdlib.zip",
        "pyodide-lock.json",
    }
    assert pyo["base_url"].startswith("https://")
    hashes = list(pyo["files"].values()) + [p[1] for p in pyo["packages"].values()]
    hashes += [w["sha256"] for w in deps["wheels"]]
    assert all(len(h) == 64 and int(h, 16) >= 0 for h in hashes)
    assert all(w["url"].startswith("https://") for w in deps["wheels"])
    assert {w["file"].split("-")[0] for w in deps["wheels"]} >= {
        "flask",
        "werkzeug",
    }


def test_render_index_loads_the_page_host_first_with_relative_paths():
    html = static_build.render_index()
    assert '"/static/' not in html
    first_ws = html.index("static/js/webserial/ws-util.js")
    assert first_ws < html.index("static/js/lib/i18next.min.js")
    assert first_ws < html.index("static/js/core/connection.js")
    assert "object-src 'none'" in html  # CSP of the browser build
    assert html.index("ws-host.js") < html.index("ws-static.js")
    assert html.index("ws-static.js") < html.index("static/js/app.js")
    # The JS port of the protocol is gone: Python runs it in the worker
    for old in ("ws-protocol.js", "ws-backend.js", "ws-transfer.js"):
        assert old not in html


def test_server_page_has_no_webserial_scripts():
    from fpbinject.app import create_app

    app = create_app()
    client = app.test_client()
    body = client.get("/").get_data(as_text=True)
    assert "webserial" not in body


def test_sources_zip_holds_the_server_and_the_browser_runtime(tmp_path):
    path = tmp_path / "src.zip"
    static_build.write_sources_zip(str(path))
    names = zipfile.ZipFile(path).namelist()
    for needed in (
        "fpbinject/__init__.py",
        "fpbinject/app/__init__.py",
        "fpbinject/core/serial_protocol.py",
        "fpbinject/core/file_transfer.py",
        "fpbinject/app/routes/symbols.py",
        "fpb_browser/boot.py",
        "fpb_browser/green.py",
    ):
        assert needed in names
    assert not any("/tests/" in n or n.startswith("fpbinject/static/") for n in names)
    assert "fpbinject/static_build.py" not in names
    # Same input, same bytes
    again = tmp_path / "again.zip"
    static_build.write_sources_zip(str(again))
    assert path.read_bytes() == again.read_bytes()


def test_build_writes_site(tmp_path, deps):
    out = static_build.build(str(tmp_path / "site"), deps["cache"])
    for rel in (
        "index.html",
        ".nojekyll",
        static_build.MARKER,
        "static/js/app.js",
        "static/js/webserial/py-worker.mjs",
        "static/pyodide/pyodide.asm.wasm",
        "static/pyodide/jinja2-1.0-py3-none-any.whl",
        "static/py/flask-9-py3-none-any.whl",
        "static/py/fpbinject.zip",
    ):
        assert os.path.isfile(os.path.join(out, rel)), rel
    manifest = json.load(open(os.path.join(out, "static/py/manifest.json")))
    assert manifest == {
        "pyodide_version": "0.0.1",
        "pyodide_packages": ["jinja2", "markupsafe"],
        "wheels": ["flask-9-py3-none-any.whl"],
        "sources": "fpbinject.zip",
    }
    # The browser runtime is in the zip, not copied as loose files
    assert not os.path.exists(os.path.join(out, "static/py/fpb_browser"))


def test_rebuild_replaces_only_its_own_files(tmp_path, deps):
    """A Pages checkout: .git, CNAME and notes stay; the old build goes."""
    site = tmp_path / "site"
    static_build.build(str(site), deps["cache"])
    (site / ".git").mkdir()
    (site / ".git" / "HEAD").write_text("ref: refs/heads/gh-pages\n")
    (site / "CNAME").write_text("example.org\n")
    (site / "NOTES.md").write_text("keep")
    stale = site / "static" / "stale.js"
    stale.write_text("old")
    static_build.build(str(site), deps["cache"])
    assert (site / ".git" / "HEAD").read_text() == "ref: refs/heads/gh-pages\n"
    assert (site / "CNAME").read_text() == "example.org\n"
    assert (site / "NOTES.md").read_text() == "keep"
    assert not stale.exists()
    assert (site / "index.html").is_file()


def test_build_refuses_a_checkout_that_was_never_a_build(tmp_path, deps):
    """The case from the review: index.html and .nojekyll are not enough."""
    site = tmp_path / "site"
    (site / ".git").mkdir(parents=True)
    for name in ("CNAME", "index.html", ".nojekyll", "NOTES.md"):
        (site / name).write_text(name)
    with pytest.raises(static_build.BuildError, match="not an earlier WebSerial build"):
        static_build.build(str(site), deps["cache"])
    assert sorted(os.listdir(site)) == sorted(
        [".git", "CNAME", "index.html", ".nojekyll", "NOTES.md"]
    )
    assert (site / "index.html").read_text() == "index.html"


@pytest.mark.parametrize(
    "target",
    [
        static_build.PKG_DIR,
        os.path.dirname(static_build.PKG_DIR),
        os.path.join(static_build.STATIC_DIR, "out"),
        os.path.join(static_build.TEMPLATE_DIR, "out"),
    ],
)
def test_build_refuses_source_dirs(target, deps):
    with pytest.raises(static_build.BuildError):
        static_build.build(target, deps["cache"])


def test_build_refuses_a_file(tmp_path, deps):
    target = tmp_path / "site"
    target.write_text("x")
    with pytest.raises(static_build.BuildError, match="is a file"):
        static_build.build(str(target), deps["cache"])


def test_build_into_empty_directory(tmp_path, deps):
    empty = tmp_path / "empty"
    empty.mkdir()
    static_build.build(str(empty), deps["cache"])
    assert (empty / "index.html").is_file()


def test_build_refuses_sources_through_a_symlink(tmp_path, deps):
    alias = tmp_path / "alias"
    alias.symlink_to(static_build.PKG_DIR, target_is_directory=True)
    with pytest.raises(static_build.BuildError, match="holds the sources"):
        static_build.build(str(alias / "templates"), deps["cache"])
    assert os.path.isdir(static_build.TEMPLATE_DIR)


def test_downloads_are_checked_and_cached(tmp_path, deps):
    wheel = deps["deps"]["wheels"][0]
    path = static_build.fetch(wheel["url"], wheel["sha256"], deps["cache"])
    assert open(path, "rb").read() == b"fake flask"
    # Offline: the cached copy is used
    os.remove(wheel["url"][len("file://") :])
    assert (
        static_build.fetch(wheel["url"], wheel["sha256"], deps["cache"], offline=True)
        == path
    )
    with pytest.raises(static_build.BuildError, match="--offline"):
        static_build.fetch(wheel["url"], "0" * 64, deps["cache"], offline=True)


def test_a_wrong_hash_is_an_error_and_leaves_nothing(tmp_path, deps):
    bad = _file(tmp_path, "evil.whl", b"tampered")
    with pytest.raises(static_build.BuildError, match="SHA-256 mismatch"):
        static_build.fetch(bad.as_uri(), "1" * 64, deps["cache"])
    leftovers = [f for _, _, fs in os.walk(deps["cache"]) for f in fs]
    assert leftovers == []


def test_a_failed_download_keeps_the_earlier_build(tmp_path, deps):
    site = tmp_path / "site"
    static_build.build(str(site), deps["cache"])
    deps["deps"]["wheels"][0]["sha256"] = "2" * 64  # not in the cache
    with pytest.raises(static_build.BuildError):
        static_build.build(str(site), deps["cache"], offline=True)
    assert (site / "index.html").is_file()
    assert (site / "static" / "py" / "fpbinject.zip").is_file()


def test_main(tmp_path, capsys, deps):
    assert static_build.main(["-o", str(tmp_path / "w"), "--cache", deps["cache"]]) == 0
    assert "WebSerial workbench written to" in capsys.readouterr().out
    assert (
        static_build.main(["-o", static_build.PKG_DIR, "--cache", deps["cache"]]) == 1
    )
    assert "holds the sources" in capsys.readouterr().err

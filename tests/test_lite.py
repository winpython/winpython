# -*- coding: utf-8 -*-
"""wppm.lite(): what could install in JupyterLite, decided offline here."""
import urllib.error
from xml.etree import ElementTree

import pytest

import wppm
from wppm import browser

from conftest import write_dist

WASM = "cp314-cp314-pyemscripten_2026_0_wasm32.whl"
LOCK = {"info": {"python": "3.14.2", "abi_version": "2026_0"},
        "packages": {"fast": {"name": "fast", "file_name": f"fast-0.9-{WASM}", "depends": []}}}


def files(*names, when="2026-11-01T00:00:00Z", python=None):
    return [{"filename": n, "upload-time": when, "yanked": False, "requires-python": python} for n in names]


PYPI = {
    "app": files("app-1.0-py3-none-any.whl"),
    "server": files("server-1.0-py3-none-any.whl"),
    "wasm": files(f"wasm-1.0-{WASM}", "wasm-1.0-cp314-cp314-win_amd64.whl"),
    "native": files("native-1.0-cp314-cp314-win_amd64.whl") + files("native-0.1-py3-none-any.whl", when="2015-01-01T00:00:00Z"),
}


@pytest.fixture
def target(tmp_path, monkeypatch):
    def answer(url, accept=""):
        if url == browser.LOCK:
            return LOCK
        name = url.rstrip("/").split("/")[-1]
        if name not in PYPI:
            raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
        return {"files": PYPI[name]}

    monkeypatch.setattr(browser, "_json", answer)
    site = tmp_path / "dist" / "Lib" / "site-packages"
    site.mkdir(parents=True)
    (tmp_path / "dist" / "python.exe").write_bytes(b"MZ")
    write_dist(site, "app", "1.0", requires=["fast", "wasm", 'native; sys_platform != "emscripten"'])
    write_dist(site, "server", "1.0", requires=["native"])
    write_dist(site, "fast", "1.0", requires=["fast-runtime"])   # Pyodide's own build does without
    write_dist(site, "fast-runtime", "1.0")
    write_dist(site, "wasm", "1.0")
    write_dist(site, "native", "1.0")
    write_dist(site, "homemade", "1.0")
    return str(tmp_path / "dist")


def test_routes_and_what_stops(target):
    lite = wppm.lite(target)
    assert lite.status == {"app": "pure", "fast": "pyodide", "homemade": "unknown", "native": "blocked",
                           "server": "pure", "wasm": "pypi"}
    assert lite.ready == ["app"]   # its native part is not asked for in a browser
    out = str(lite).splitlines()
    assert out[0] == "# 1 of your 3 top-level packages could install in JupyterLite (Python 3.14.2)"
    assert out[-2:] == ["homemade  <- homemade", "server  <- native"]


def test_lite_stays_a_function(target):
    wppm.lite(target)
    assert callable(wppm.lite)


def test_map_is_well_formed_and_names_everything(target):
    lite = wppm.lite(target)
    svg = ElementTree.fromstring(lite._repr_html_())
    said = "".join(svg.itertext())
    assert all(name in said for name in lite.names.values())


def test_python_cap_counts(monkeypatch):
    monkeypatch.setattr(browser, "_json", lambda *a: {"files": files("a-1-py3-none-any.whl", python="<3.14")})
    assert browser.route("a", "3.14.2", "cp314", "pyemscripten_2026_0_wasm32") == "blocked"
    assert browser.route("a", "3.13.2", "cp313", "pyemscripten_2025_0_wasm32") == "pure"


def test_empty_environment(tmp_path, monkeypatch):
    monkeypatch.setattr(browser, "_json", lambda *a: LOCK)
    (tmp_path / "Lib" / "site-packages").mkdir(parents=True)
    (tmp_path / "python.exe").write_bytes(b"MZ")
    lite = wppm.lite(str(tmp_path))
    assert "0 of your 0" in str(lite)
    ElementTree.fromstring(lite._repr_html_())


def run_cli(monkeypatch, *args):
    from wppm import wppm as cli
    monkeypatch.setattr("sys.argv", ["wppm", *args])
    with pytest.raises(SystemExit) as stop:
        cli.main()
    return stop.value.code


def test_cli_prints_and_draws(target, tmp_path, monkeypatch, capsys):
    assert not run_cli(monkeypatch, "-t", target, "--lite")
    text = capsys.readouterr()
    assert "server  <- native" in text.out and not text.err
    page = tmp_path / "map.html"
    assert not run_cli(monkeypatch, "-t", target, "--lite", str(page))
    assert capsys.readouterr().out == text.out
    assert "<svg" in page.read_text(encoding="utf-8")
    image = tmp_path / "map.SVG"
    assert not run_cli(monkeypatch, "-t", target, "--lite", str(image))
    assert ElementTree.parse(image).getroot().get("width") == "1200"


def test_cli_never_writes_over_something_else(target, tmp_path, monkeypatch):
    precious = tmp_path / "requirements.txt"
    precious.write_text("pandas")
    assert run_cli(monkeypatch, "-t", target, "--lite", str(precious)) == 2
    assert precious.read_text() == "pandas"


def test_cli_says_when_there_is_no_network(target, monkeypatch):
    def down(*a):
        raise OSError("no route")
    monkeypatch.setattr(browser, "_json", down)
    assert "no route" in run_cli(monkeypatch, "-t", target, "--lite")

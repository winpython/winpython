# -*- coding: utf-8 -*-
"""wppm.lite(): what could install in JupyterLite, decided offline here."""
import shutil
import urllib.error
from pathlib import Path
from xml.etree import ElementTree

import pytest

import wppm
from wppm import browser

from conftest import write_dist

WASM = "cp314-cp314-pyemscripten_2026_0_wasm32.whl"
LOCK = {"info": {"python": "3.14.2", "abi_version": "2026_0"},
        "packages": {"fast": {"name": "fast", "version": "0.9", "file_name": f"fast-0.9-{WASM}", "depends": []}}}


def files(*names, when="2026-11-01T00:00:00Z", python=None):
    return [{"filename": n, "upload-time": when, "yanked": False, "requires-python": python} for n in names]


PYPI = {
    "app": files("app-1.0-py3-none-any.whl"),
    "moved": files("moved-2.0-py3-none-any.whl"),
    "ahead": files("ahead-1.0-py3-none-any.whl"),
    "rebuilt": files("rebuilt-1.0-py3-none-any.whl"),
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
    assert out[0] == "# 1 of your 3 top-level packages could move to JupyterLite (Python 3.14.2)"
    assert out[-2:] == ["homemade  <- homemade", "server  <- native"]


def test_lite_stays_a_function(target):
    wppm.lite(target)
    assert callable(wppm.lite)


def test_map_is_well_formed_and_names_everything(target):
    lite = wppm.lite(target)
    svg = ElementTree.fromstring(lite._repr_html_())
    said = "".join(svg.itertext())
    assert all(name in said for name in lite.names.values())


def test_what_installs_for_nothing_is_left_out(target, monkeypatch):
    """Dropped when chosen, kept when another package imports it."""
    site = Path(target) / "Lib" / "site-packages"
    write_dist(site, "pg8000", "1.0")
    write_dist(site, "cache", "1.0", requires=["aiosqlite"])
    write_dist(site, "aiosqlite", "1.0")
    write_dist(site, "redis", "1.0")
    for name in ("pg8000", "cache", "aiosqlite"):
        monkeypatch.setitem(PYPI, name, files(f"{name}-1.0-py3-none-any.whl"))
    monkeypatch.setitem(PYPI, "redis", files("redis-1.0-cp314-cp314-win_amd64.whl"))
    lite = wppm.lite(target)
    assert lite.ready == ["app", "cache"]
    assert "pg8000  <- needs a TCP connection" in str(lite).splitlines()
    assert lite.status["redis"] == "blocked"   # the stronger reason stays
    text = lite.requirements()
    assert "aiosqlite==1.0" in specs(text) and "pg8000==1.0" not in specs(text)
    assert "# pg8000==1.0 # needs a TCP connection" in comments(text)
    assert "pg8000 1.0: no use in a browser, needs a TCP connection" in "".join(ElementTree.fromstring(lite._repr_html_()).itertext())


def test_pointless_names_are_normalized():
    assert all(name == browser.utils.normalize(name) for name in browser.POINTLESS)


def test_python_cap_counts(monkeypatch):
    monkeypatch.setattr(browser, "_json", lambda *a: {"files": files("a-1-py3-none-any.whl", python="<3.14")})
    assert browser.route("a", "3.14.2", "cp314", "pyemscripten_2026_0_wasm32")[0] == "blocked"
    assert browser.route("a", "3.13.2", "cp313", "pyemscripten_2025_0_wasm32")[0] == "pure"


def test_empty_environment(tmp_path, monkeypatch):
    monkeypatch.setattr(browser, "_json", lambda *a: LOCK)
    (tmp_path / "Lib" / "site-packages").mkdir(parents=True)
    (tmp_path / "python.exe").write_bytes(b"MZ")
    lite = wppm.lite(str(tmp_path))
    assert "0 of your 0" in str(lite)
    ElementTree.fromstring(lite._repr_html_())


def specs(text):
    return [line.split("#")[0].strip() for line in text.splitlines() if not line.startswith("#")]


def comments(text):
    return [" ".join(line.split()) for line in text.splitlines()[1:] if line.startswith("#")]


def test_requirements_are_a_complete_set(target):
    text = wppm.lite(target).requirements()
    assert "(Python 3.14.2)" in text.splitlines()[0] and "--no-deps" in text.splitlines()[0]
    assert specs(text) == ["app==1.0", "fast", "wasm==1.0"]   # dependencies too, Pyodide's at its version
    assert "# Pyodide ships 0.9, you have 1.0" in text
    assert comments(text) == ["# homemade==1.0 # no answer from PyPI", "# server==1.0 # stopped by native"]


def test_requirements_keep_a_dependency_under_its_cap(target, monkeypatch):
    """datasette-graphql took the newest graphql-core, that graphene does not want."""
    site = Path(target) / "Lib" / "site-packages"
    write_dist(site, "plugin", "1.0", requires=["core>=3", "graph"])
    write_dist(site, "graph", "1.0", requires=["core<3.3"])
    write_dist(site, "core", "3.2")
    for name in ("plugin", "graph"):
        monkeypatch.setitem(PYPI, name, files(f"{name}-1.0-py3-none-any.whl"))
    monkeypatch.setitem(PYPI, "core", files("core-3.2-py3-none-any.whl", "core-3.3-py3-none-any.whl"))
    assert specs(wppm.lite(target).requirements(["Plugin"])) == ["core==3.2", "graph==1.0", "plugin==1.0"]
    # the installed one has no wheel for a browser: the newest under the cap
    monkeypatch.setitem(PYPI, "core", files("core-3.1-py3-none-any.whl", "core-3.0-py3-none-any.whl", "core-3.3-py3-none-any.whl"))
    assert "core==3.1" in specs(wppm.lite(target).requirements(["plugin"]))
    # and none suits
    monkeypatch.setitem(PYPI, "core", files("core-3.3-py3-none-any.whl"))
    text = wppm.lite(target).requirements(["plugin"])
    assert not specs(text) and "suits" in comments(text)[0]


def test_requirements_when_pyodide_is_behind(target, monkeypatch):
    site = Path(target) / "Lib" / "site-packages"
    write_dist(site, "ahead", "1.0", requires=["fast>=1.0"])
    text = wppm.lite(target).requirements(["ahead"])
    assert comments(text) == ["# ahead==1.0 # ahead needs fast>=1.0, Pyodide ships 0.9"]
    monkeypatch.setitem(PYPI, "fast", files(f"fast-1.1-{WASM}"))
    assert specs(wppm.lite(target).requirements(["ahead"])) == ["ahead==1.0", "fast==1.1"]


def test_requirements_know_the_browser(target, monkeypatch):
    """What JupyterLite brings is not pinned, what only a browser needs is not forgotten."""
    site = Path(target) / "Lib" / "site-packages"
    write_dist(site, "widget", "1.0", requires=["comm>=0.1", 'extra-lite; sys_platform == "emscripten"'])
    write_dist(site, "comm", "0.2")
    for name in ("widget", "comm", "extra-lite"):
        monkeypatch.setitem(PYPI, name, files(f"{name.replace('-', '_')}-1.0-py3-none-any.whl"))
    assert specs(wppm.lite(target).requirements(["widget"])) == ["comm", "extra-lite==1.0", "widget==1.0"]


def test_requirements_leave_what_the_kernel_stands_on(target, monkeypatch):
    """ipython-pygments-lexers is there before the install, at the version of that day."""
    site = Path(target) / "Lib" / "site-packages"
    write_dist(site, "magics", "1.0", requires=["ipython"])
    write_dist(site, "ipython", "9.0", requires=["ipython-pygments-lexers>=1.0", "fast>=0.5"])
    write_dist(site, "ipython-pygments-lexers", "1.2")
    write_dist(site, "greedy", "1.0", requires=["fast>=1.0"])
    for name in ("magics", "ipython", "ipython-pygments-lexers", "greedy"):
        monkeypatch.setitem(PYPI, name, files(f"{name.replace('-', '_')}-1.0-py3-none-any.whl"))
    monkeypatch.setitem(PYPI, "fast", files(f"fast-1.1-{WASM}"))
    lite = wppm.lite(target)
    assert specs(lite.requirements(["magics"])) == ["fast", "ipython", "ipython-pygments-lexers", "magics==1.0"]
    assert comments(lite.requirements(["greedy"])) == ["# greedy==1.0 # greedy needs fast>=1.0, Pyodide ships 0.9"]


def test_requirements_complete_what_pyodide_forgets(target, monkeypatch):
    """Its mypy does not say it needs pathspec; fast-runtime, asked by newer versions only, stays out."""
    site = Path(target) / "Lib" / "site-packages"
    write_dist(site, "fast", "1.0", requires=["fast-runtime", "forgotten>=1"])
    write_dist(site, "forgotten", "1.0")
    monkeypatch.setitem(PYPI, "forgotten", files("forgotten-1.0-py3-none-any.whl"))
    plain = browser._json
    monkeypatch.setattr(browser, "_json", lambda url, accept="": {"info": {"requires_dist": ["forgotten>=0.5"]}}
                        if url.endswith("/fast/0.9/json") else plain(url, accept))
    assert specs(wppm.lite(target).requirements(["app"])) == ["app==1.0", "fast", "forgotten==1.0", "wasm==1.0"]


def test_requirements_of_something_absent(target, monkeypatch):
    assert "nowhere" in run_cli(monkeypatch, "nowhere", "-t", target, "--lite", "-rq")


def test_cli_requirements(target, monkeypatch, capsys):
    assert not run_cli(monkeypatch, "-t", target, "--lite", "-rq")
    text = capsys.readouterr()
    assert "\napp==1.0\n" in text.out and not text.err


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

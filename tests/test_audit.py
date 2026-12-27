# -*- coding: utf-8 -*-
"""wppm -sa reads pins from files offline; only the osv.dev query needs network."""
from wppm import audit


def test_pins_from_requirements(tmp_path):
    req = tmp_path / "requirements.txt"
    req.write_text("# comment\nMako==1.3.12\nnbconvert[webpdf] == 7.17.1 ; python_version>'3'\nnumpy>=2\n", encoding="utf-8")
    assert audit.pins_from_file(req) == [("mako", "1.3.12"), ("nbconvert", "7.17.1")]


def test_pins_from_pylock(tmp_path):
    lock = tmp_path / "pylock.toml"
    lock.write_text('lock-version = "1.0"\n[[packages]]\nname = "mako"\nversion = "1.3.12"\n'
                    '[[packages]]\nname = "local"\n', encoding="utf-8")
    assert audit.pins_from_file(lock) == [("mako", "1.3.12")]


def test_fixed_in_picks_lowest_fix_above_installed():
    vuln = {"affected": [{"package": {"ecosystem": "PyPI", "name": "Pydantic_AI-slim"},
                          "ranges": [{"type": "ECOSYSTEM", "events": [{"introduced": "0"}, {"fixed": "1.0"}]},
                                     {"type": "ECOSYSTEM", "events": [{"introduced": "1.100"}, {"fixed": "1.107.4"}]},
                                     {"type": "GIT", "events": [{"fixed": "01e0558825b8"}]}]}]}
    assert audit._fixed_in(vuln, "pydantic-ai-slim", "1.106.0") == "1.107.4"
    assert audit._fixed_in(vuln, "other", "1.106.0") == ""


def test_upgrades_flags_a_fix_with_advisories_of_its_own(monkeypatch):
    rows = [{"package": "a", "version": "1.0", "fixed": "1.2", "severity": "HIGH"},
            {"package": "a", "version": "1.0", "fixed": "1.10", "severity": "LOW"},
            {"package": "b", "version": "2.0", "fixed": "2.1"}, {"package": "c", "version": "3.0", "fixed": ""}]
    asked = []
    def fake_audit(pins):
        asked.extend(pins)
        return [{"package": "b"}]
    monkeypatch.setattr(audit, "audit", fake_audit)
    result = audit.upgrades(rows)
    assert sorted(asked) == [("a", "1.10"), ("b", "2.1")]
    assert result == {"a": {"version": "1.0", "to": "1.10", "clean": True, "severity": "HIGH"},
                      "b": {"version": "2.0", "to": "2.1", "clean": False, "severity": ""},
                      "c": {"version": "3.0", "to": "", "clean": None, "severity": ""}}


def test_pysec_kept_when_its_ghsa_alias_is_not_published(monkeypatch):
    records = {"PYSEC-1": {"aliases": ["GHSA-unpub"], "summary": "kept"},
               "PYSEC-2": {"aliases": ["GHSA-pub"], "summary": "dropped"}}
    def fake_call(url, payload=None):
        if payload is not None:
            return {"results": [{"vulns": [{"id": "PYSEC-1"}, {"id": "PYSEC-2"}]}]}
        return records[url.rsplit("/", 1)[1]]
    monkeypatch.setattr(audit, "_call", fake_call)
    monkeypatch.setattr(audit, "_exists", lambda vid: vid == "GHSA-pub")
    assert [r["id"] for r in audit.audit([("orjson", "3.13.0")])] == ["PYSEC-1"]


def test_severity_from_ghsa_record():
    assert audit._severity({"database_specific": {"severity": "HIGH"}}) == "HIGH"
    assert audit._severity({"database_specific": {"severity": "MEDIUM"}}) == "MODERATE"
    assert audit._severity({"severity": [{"type": "CVSS_V3", "score": "CVSS:3.1/AV:N"}]}) == ""
    assert audit.worst(["LOW", "", "CRITICAL", "MODERATE"]) == "CRITICAL"
    assert audit.worst(["", ""]) == ""


def test_upgrades_worst_severity_first(monkeypatch):
    rows = [{"package": "a", "version": "1", "fixed": "2", "severity": "LOW"},
            {"package": "b", "version": "1", "fixed": "2", "severity": ""},
            {"package": "c", "version": "1", "fixed": "2", "severity": "HIGH"},
            {"package": "d", "version": "1", "fixed": "2", "severity": "MODERATE"}]
    monkeypatch.setattr(audit, "audit", lambda pins: [])
    assert list(audit.upgrades(rows)) == ["c", "d", "a", "b"]


def test_parallel_map_without_threads(monkeypatch):
    """JupyterLite (Pyodide) cannot start a thread: the map then runs in turn."""
    from wppm import utils
    import threading
    monkeypatch.setattr(utils.sys, "platform", "emscripten")
    def no_thread(self):
        raise RuntimeError("can't start new thread")
    monkeypatch.setattr(threading.Thread, "start", no_thread)
    assert utils.parallel_map(lambda x: x * 2, [1, 2, 3]) == [2, 4, 6]


def _node(package, version, constraint="", depends=()):
    return {"package": package, "extra": "", "version": version, "installed": True,
            "constraint": constraint, "depends": list(depends)}


def test_exposure_names_the_parent_that_holds_the_fix():
    forest = [_node("twine", "7.0", "", [_node("readme-renderer", "46", ">=35", [_node("docutils", "0.22.4", ">=0.21.2")])]),
              _node("spyder", "6.1.9", "", [_node("sphinx", "9.1", ">=7.2", [_node("docutils", "0.22.4", ">=0.21,<0.23")])]),
              _node("pypdf", "6.21.4")]
    rows = [{"package": "docutils", "id": "GHSA-d"}, {"package": "pypdf", "id": "GHSA-p"}]
    upgrades = {"docutils": {"version": "0.22.4", "to": "0.23.1", "clean": True, "severity": "HIGH"},
                "pypdf": {"version": "6.21.4", "to": "7.2.0", "clean": True, "severity": "CRITICAL"}}
    asked = []
    def unblock(parent, installed, dependency, fix):
        asked.append((parent, installed, dependency, fix))
        return "9.2.0"
    audit.exposure(forest, rows, upgrades, unblock)
    assert asked == [("sphinx", "9.1", "docutils", "0.23.1")]
    assert audit.exposure_lines(forest) == [
        "pypdf 6.21.4  CRITICAL  -> 7.2.0",
        "spyder 6.1.9  HIGH  docutils 0.22.4 -> 0.23.1 needs sphinx 9.2.0",
        "twine 7.0  HIGH  docutils 0.22.4 -> 0.23.1"]


def test_release_allowing_takes_the_first_that_accepts_the_fix(monkeypatch):
    answers = {"https://pypi.org/pypi/sphinx/json": {"releases": {"9.1.0": [{}], "9.1.1": [{}], "9.2.0": [{}],
                                                                 "9.3.0": [{}], "9.3.0b1": [{}], "9.2.1": [{"yanked": True}]}},
               "https://pypi.org/pypi/sphinx/9.1.1/json": {"info": {"requires_dist": ["docutils<0.23,>=0.21"]}},
               "https://pypi.org/pypi/sphinx/9.2.0/json": {"info": {"requires_dist": [
                   "docutils<0.24,>=0.21", "docutils<0.20; extra == 'old'"]}}}
    monkeypatch.setattr(audit, "_call", lambda url, payload=None: answers[url])
    assert audit.release_allowing("sphinx", "9.1.0", "docutils", "0.23.1") == "9.2.0"

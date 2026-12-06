# -*- coding: utf-8 -*-
"""wppm -o decides offline; only fetching PyPI and osv.dev needs network."""
from datetime import datetime, timedelta, timezone

from wppm import outdated

NOW = datetime(2026, 12, 6, tzinfo=timezone.utc)
ENV = outdated.marker_environment("cp315")


def files(days, *wheels):
    when = (NOW - timedelta(days=days)).isoformat().replace("+00:00", "Z")
    return [{"filename": w, "upload_time_iso_8601": when, "yanked": False} for w in wheels]


def test_wheel_fits():
    fits = outdated.wheel_fits
    assert fits("a-1-cp315-cp315t-win_amd64.whl", "cp315t", "win_amd64")
    assert not fits("a-1-cp315-cp315-win_amd64.whl", "cp315t", "win_amd64")
    assert fits("a-1-cp39-abi3-win_amd64.whl", "cp315", "win_amd64")
    assert not fits("a-1-cp39-abi3-win_amd64.whl", "cp315t", "win_amd64")   # abi3 is not free-threaded
    assert fits("a-1-cp315-abi3.abi3t-win_amd64.whl", "cp315t", "win_amd64")   # PEP 803
    assert fits("a-1-cp315-abi3.abi3t-win_amd64.whl", "cp315", "win_amd64")
    assert not fits("a-1-cp315-abi3.abi3t-win_amd64.whl", "cp314t", "win_amd64")
    assert fits("a-1-py2.py3-none-any.whl", "cp315t", "win_amd64")
    assert not fits("a-1-cp315-cp315-manylinux_2_17_x86_64.whl", "cp315", "win_amd64")
    assert not fits("a-1.tar.gz", "cp315", "win_amd64")


def test_target_abi_from_dll(tmp_path):
    (tmp_path / "python3.dll").touch()
    (tmp_path / "python315t.dll").touch()
    assert outdated.target_abi(tmp_path / "python.exe") == "cp315t"


def test_survey_extra_cap_binds_only_when_asked():
    requires = {("spyder", "6.1"): ["python-lsp-server[all]>=1.12"],
                ("python-lsp-server", "1.13"): ['autopep8<2.1.0; extra == "all"', 'yapf<1; extra == "yapf"'],
                ("msal", "1.36"): ["cryptography<49,>=2.5"]}
    caps = outdated.survey(requires, ENV)
    assert [c[3] for c in caps["autopep8"]] == ["all"]
    assert "yapf" not in caps
    assert str(caps["cryptography"][0][2]) in ("<49,>=2.5", ">=2.5,<49")


def test_ready_is_newest_aged_and_notes_newer():
    meta = {"releases": {"1.0": files(300, "a-1.0-py3-none-any.whl"),
                         "1.1": files(60, "a-1.1-py3-none-any.whl"),
                         "1.2": files(5, "a-1.2-py3-none-any.whl"),
                         "2.0b1": files(50, "a-2.0b1-py3-none-any.whl")}}
    row = outdated.assess("a", "1.0", meta, 44, "cp315", "win_amd64", {}, NOW)
    assert (row["state"], row["to"], row["days"]) == ("ready", "1.1", 60)
    assert "1.2 too new: 5d" in row["note"]


def test_cap_and_missing_wheel_fall_back_to_an_installable_version():
    meta = {"releases": {"48.0": files(200, "c-48.0-cp315-cp315t-win_amd64.whl"),
                         "48.5": files(100, "c-48.5-cp315-cp315t-win_amd64.whl"),
                         "49.0": files(50, "c-49.0-cp315-cp315t-win_amd64.whl")}}
    caps = outdated.survey({("msal", "1.36"): ["c<49"]}, ENV)
    row = outdated.assess("c", "48.0", meta, 44, "cp315t", "win_amd64", caps, NOW)
    assert (row["state"], row["to"]) == ("ready", "48.5")
    assert "49.0 held: capped by msal 1.36: <49" in row["note"]

    meta["releases"]["48.5"] = files(100, "c-48.5-cp39-abi3-win_amd64.whl")
    row = outdated.assess("c", "48.0", meta, 44, "cp315t", "win_amd64", caps, NOW)
    assert (row["state"], row["to"]) == ("held", "49.0")


def test_too_new_and_current():
    meta = {"releases": {"1.0": files(300, "a-1.0-py3-none-any.whl"), "1.1": files(10, "a-1.1-py3-none-any.whl")}}
    row = outdated.assess("a", "1.0", meta, 44, "cp315", "win_amd64", {}, NOW)
    assert (row["state"], row["note"]) == ("too new", "34d to go")
    assert outdated.assess("a", "1.1", meta, 44, "cp315", "win_amd64", {}, NOW) is None


def test_security_ignores_age():
    meta = {"releases": {"1.0": files(300, "a-1.0-py3-none-any.whl"), "1.1": files(2, "a-1.1-py3-none-any.whl")}}
    security = {"version": "1.0", "to": "1.1", "clean": True, "ids": "GHSA-x"}
    row = outdated.assess("a", "1.0", meta, 44, "cp315", "win_amd64", {}, NOW, security)
    assert (row["state"], row["to"], row["note"]) == ("security", "1.1", "GHSA-x")

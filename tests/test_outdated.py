# -*- coding: utf-8 -*-
"""wppm -o decides offline; only fetching PyPI and osv.dev needs network."""
from datetime import datetime, timedelta, timezone

import pytest

from wppm import outdated

NOW = datetime(2026, 12, 6, tzinfo=timezone.utc)
ENV = outdated.marker_environment("cp315")


@pytest.fixture(autouse=True)
def no_real_cache(tmp_path, monkeypatch):
    monkeypatch.setattr(outdated, "CACHE", tmp_path / "clickpy.json")
    monkeypatch.setattr(outdated, "PYPI_CACHE", tmp_path / "pypi.json")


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


WASM = "pyemscripten_2026_0_wasm32"


def test_platform_tag_in_pyodide(monkeypatch):
    monkeypatch.setattr(outdated.sys, "platform", "emscripten")
    monkeypatch.setattr(outdated.sysconfig, "get_config_var", {"PYODIDE_ABI_VERSION": "2026_0"}.get)
    assert outdated.platform_tag() == WASM
    monkeypatch.setattr(outdated.sysconfig, "get_config_var", {}.get)   # no ABI told: only pure wheels fit
    assert outdated.wheel_fits("a-1-py3-none-any.whl", "cp314", outdated.platform_tag())
    assert not outdated.wheel_fits(f"a-1-cp314-cp314-{WASM}.whl", "cp314", outdated.platform_tag())


def test_browser_upgrade_always_needs_a_wheel():
    # Pyodide ships its own build of 1.0: PyPI has no wasm wheel for it, which must not waive the need of one
    meta = {"releases": {"1.0": files(300, "a-1.0-cp314-cp314-win_amd64.whl"),
                         "1.1": files(100, f"a-1.1-cp314-cp314-{WASM}.whl"),
                         "1.2": files(60, "a-1.2-cp314-cp314-win_amd64.whl", "a-1.2.tar.gz")}}
    row = outdated.assess("a", "1.0", meta, 44, "cp314", WASM, {}, NOW)
    assert (row["state"], row["to"]) == ("ready", "1.1")
    assert "1.2 held: no cp314 wheel" in row["note"]
    del meta["releases"]["1.1"]
    row = outdated.assess("a", "1.0", meta, 44, "cp314", WASM, {}, NOW)
    assert (row["state"], row["to"], row["note"]) == ("held", "1.2", "no cp314 wheel")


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


def test_compact():
    assert [outdated.compact(n) for n in (0, 999, 1617, 147279746, 2_500_000_000)] == ["0", "999", "1.6k", "147M", "2.5G"]


def fake_clickpy(monkeypatch, answer):
    sent = []

    class Answer:
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False
        def read(self):
            return answer.encode()

    def fake_urlopen(request, timeout):
        sent.append(request.data.decode())
        return Answer()

    monkeypatch.setattr(outdated.urllib.request, "urlopen", fake_urlopen)
    return sent


def test_downloads_split_ready_on_popularity(monkeypatch):
    sent = fake_clickpy(monkeypatch, "numpy\t2.5.3\t16000000\nnumpy\t2.5.4\t14000000\n"
                                     "cachetools\t7.1.4\t3800000\ncachetools\t7.2.4\t713000\n"
                                     "cachetools\t8.0.5\t14900000\ncachetools\t5.5.2\t11900000\n")
    rows = [{"package": "NumPy", "version": "2.5.3", "to": "2.5.4", "state": "ready", "days": 56, "note": ""},
            {"package": "cachetools", "version": "7.1.4", "to": "7.2.4", "state": "ready", "days": 47,
             "note": "8.0.5 too new: 4d"}]
    assert outdated.add_downloads(rows) == (0, None)
    assert len(sent) == 1 and "'numpy'" in sent[0] and "'cachetools'" in sent[0]
    assert [r["state"] for r in rows] == ["ready, popular", "ready, not yet popular"]
    assert rows[0]["downloads"] == [16000000, 14000000]
    assert rows[1]["note"] == "8.0.5 too new: 4d, most used 15M"   # not 5.5.2: older than yours
    text = outdated.report(rows, 44)
    assert text[0].startswith("# ==== READY, POPULAR (1)")
    assert text[1] == "package     current  proposed  age  current dl/wk  proposed dl/wk  note"
    assert text[3] == "NumPy       2.5.3    2.5.4     56d            16M             14M"
    assert text[4] == "" and text[5].startswith("# ==== READY, NOT YET POPULAR (1)")
    assert text[8] == "cachetools  7.1.4    7.2.4     47d           3.8M            713k  8.0.5 too new: 4d, most used 15M"


def test_downloads_unreachable_is_not_fatal(monkeypatch):
    def down(*a, **k):
        raise OSError("offline")
    monkeypatch.setattr(outdated.urllib.request, "urlopen", down)
    rows = [{"package": "a", "version": "1", "to": "2", "state": "ready", "note": ""}]
    monkeypatch.setattr(outdated.time, "sleep", lambda s: None)
    assert outdated.add_downloads(rows) == (1, "OSError")
    assert "downloads" not in rows[0]


def test_clickpy_never_called_without_dl(monkeypatch):
    """-dl is opt-in: outdated() itself must not reach the third party."""
    monkeypatch.setattr(outdated, "downloads", lambda *a, **k: (_ for _ in ()).throw(AssertionError("called")))
    monkeypatch.setattr(outdated, "_fetch", lambda url, *a, **k: None)
    monkeypatch.setattr(outdated.audit, "audit", lambda pins: [])
    rows, missing = outdated.outdated([("a", "1.0")], requires={("a", "1.0"): []})
    assert rows == [] and missing == 1


def test_quota_stops_at_once_and_says_until_when(monkeypatch):
    import io, urllib.error
    calls = []

    def quota(request, timeout):
        calls.append(1)
        body = (b"Code: 201. DB::Exception: Quota for user `demo` for 3600s has been exceeded: "
                b"result_rows = 60108/60000. Interval will end at 2026-12-06 19:00:00. (QUOTA_EXCEEDED)")
        raise urllib.error.HTTPError(outdated.CLICKPY, 500, "", {}, io.BytesIO(body))

    monkeypatch.setattr(outdated.urllib.request, "urlopen", quota)
    monkeypatch.setattr(outdated, "DL_BATCH", 1)
    pairs = [("a", "1"), ("b", "1"), ("c", "1")]
    counts, missed, why = outdated.downloads(pairs)
    assert calls == [1]   # no retry, and no further batch
    assert missed == {"a", "b", "c"} and counts == {}
    assert why == "hourly ClickPy quota for this address reached, until 2026-12-06 19:00:00 UTC"


def test_only_ready_rows_are_asked_and_shown(monkeypatch):
    sent = fake_clickpy(monkeypatch, "a\t1.0\t1000\na\t1.1\t900\n")
    rows = [{"package": "a", "version": "1.0", "to": "1.1", "state": "ready", "days": 50, "note": ""},
            {"package": "b", "version": "2.0", "to": "2.1", "state": "too new", "days": 3, "note": "41d to go"}]
    outdated.add_downloads(rows)
    assert "'b'" not in sent[0]
    text = outdated.report(rows, 44)
    assert "dl/wk" in text[1] and text[5].startswith("# ==== TOO NEW") and "dl/wk" not in text[6]
    assert text[8] == "b        2.0      2.1        3d  41d to go"


def test_same_day_answers_come_from_the_cache(monkeypatch):
    sent = fake_clickpy(monkeypatch, "a\t1.0\t1000\na\t1.1\t900\na\t2.0\t5000\n")
    first = outdated.downloads([("a", "1.0"), ("a", "1.1"), ("b", "3")])
    assert outdated.downloads([("A", "1.0"), ("a", "1.1"), ("b", "3")]) == first   # b: asked, no downloads
    assert len(sent) == 1
    outdated.downloads([("a", "1.2")])   # a version not asked yet
    assert len(sent) == 2 and "'b'" not in sent[1]


def test_the_cache_is_for_one_day(monkeypatch):
    sent = fake_clickpy(monkeypatch, "a\t1.0\t1000\n")
    outdated.downloads([("a", "1.0")])
    cache = outdated._cache_load("")
    assert cache["projects"] == {}   # another day: nothing
    outdated.CACHE.write_text(outdated.CACHE.read_text().replace('"day": "', '"day": "1999'))
    outdated.downloads([("a", "1.0")])
    assert len(sent) == 2


def test_security_rows_get_downloads_but_stay_security(monkeypatch):
    sent = fake_clickpy(monkeypatch, "m\t1.3\t1000\nm\t1.4\t10\n")
    rows = [{"package": "m", "version": "1.3", "to": "1.4", "state": "security", "days": 3, "note": "GHSA-x"}]
    outdated.add_downloads(rows)
    assert "'m'" in sent[0]
    assert (rows[0]["state"], rows[0]["downloads"]) == ("security", [1000, 10])


def test_wheel_hashes_are_those_pip_may_pick():
    files = [{"filename": "c-1-cp315-cp315t-win_amd64.whl", "digests": {"sha256": "t"}},
             {"filename": "c-1-cp315-cp315-win_amd64.whl", "digests": {"sha256": "g"}},
             {"filename": "c-1-py3-none-any.whl", "digests": {"sha256": "p"}},
             {"filename": "c-1.tar.gz", "digests": {"sha256": "s"}}]
    assert outdated.wheel_hashes(files, "cp315t", "win_amd64") == ["p", "t"]
    assert outdated.wheel_hashes(files[3:], "cp315t", "win_amd64") == ["s"]   # no wheel: the sdist


HASHED = ["# my own note",
          "aiofile==3.12.3 \\",
          "    --hash=sha256:old1",
          "Bokeh==3.9.2 \\",
          "    --hash=sha256:old2",
          "numpy==2.5.3 ; sys_platform == 'win32' \\",
          "    --hash=sha256:old3",
          "pip==26.0"]
ROWS = [{"package": "numpy", "version": "2.5.3", "to": "2.5.4", "state": "ready, popular", "days": 56,
         "note": "", "hashes": ["new1", "new2"]},
        {"package": "bokeh", "version": "3.9.2", "to": "3.10.1", "state": "held", "days": 54,
         "note": "capped by panel 1.9.4: <3.10.0"},
        {"package": "pip", "version": "26.0", "to": "26.1", "state": "security", "days": 3,
         "note": "GHSA-x", "hashes": ["new3"]}]


def test_propose_swaps_version_and_hashes_and_keeps_the_rest():
    lines, taken = outdated.propose(ROWS, HASHED)
    assert taken == 2
    assert lines == ["# my own note",
                     "aiofile==3.12.3 \\", "    --hash=sha256:old1",
                     "Bokeh==3.9.2 \\", "    --hash=sha256:old2",
                     "numpy==2.5.4 ; sys_platform == 'win32' \\",
                     "    --hash=sha256:new1 \\", "    --hash=sha256:new2",
                     "pip==26.1"]


def test_propose_verbose_says_why_in_dated_comments():
    lines, _ = outdated.propose(ROWS, HASHED, verbose=True, title="requir.txt ")
    assert lines[0].startswith("# requir.txt with wppm -o proposals, 20")
    assert "# 3.10.1 waits: held, capped by panel 1.9.4: <3.10.0" in lines
    assert "# 2.5.3 -> 2.5.4: ready, popular, 56d" in lines
    assert all(text.startswith(("#", " ")) or "==" in text for text in lines)


def test_propose_without_a_hash_keeps_a_hashed_pin():
    rows = [dict(ROWS[0], hashes=[])]
    lines, taken = outdated.propose(rows, HASHED)
    assert taken == 0 and lines == HASHED
    lines, taken = outdated.propose(rows, ["numpy==2.5.3"])   # no hashes in the file: none needed
    assert (taken, lines) == (1, ["numpy==2.5.4"])


def test_get_asks_gzip_and_takes_both(monkeypatch):
    import gzip, io, json as js
    from wppm import outdated as od
    bodies = [gzip.compress(b'{"a": 1}'), b'{"a": 2}']   # gzipped, and already inflated (browser)
    seen = []
    def fake(request, timeout):
        seen.append(request.get_header("Accept-encoding"))
        return io.BytesIO(bodies.pop(0))
    monkeypatch.setattr(od.urllib.request, "urlopen", fake)
    assert od._get("https://x/a/json") == {"a": 1} and od._get("https://x/b/json") == {"a": 2}
    assert seen == ["gzip", "gzip"]


def test_get_past_the_deadline_asks_nothing(monkeypatch):
    from wppm import outdated as od
    monkeypatch.setattr(od, "_deadline", od.time.monotonic() - 1)
    monkeypatch.setattr(od, "_unanswered", [])
    monkeypatch.setattr(od.urllib.request, "urlopen", lambda *a, **k: 1 / 0)
    assert od._get("https://pypi.org/pypi/regex/json") is None
    assert od._unanswered == ["https://pypi.org/pypi/regex/json"]


def _feed_source(entries, files, partial=False, page=None, asked=None):
    src = outdated.Releases("a", entries, partial=partial)
    src.files = lambda text: (asked.append(text) if asked is not None else None) or files.get(text, [])
    if page is not None:
        src.whole = lambda: outdated.Releases.from_page("a", page)
    return src


def test_feed_asks_files_only_as_far_as_needed():
    when = lambda days: NOW - timedelta(days=days)
    asked = []
    src = _feed_source([("1.3", when(5)), ("1.2", when(60)), ("1.1", when(90)), ("1.0", when(300))],
                       {"1.0": files(300, "a-1.0-py3-none-any.whl"), "1.2": files(60, "a-1.2-py3-none-any.whl"),
                        "1.3": files(5, "a-1.3-py3-none-any.whl")}, asked=asked)
    row = outdated.assess("a", "1.0", src, 44, "cp315", "win_amd64", {}, NOW)
    assert (row["state"], row["to"], row["note"]) == ("ready", "1.2", "1.3 too new: 5d")
    assert "1.1" not in asked   # older than the answer: never looked at


def test_partial_feed_says_what_it_did_not_look_at():
    when = lambda days: NOW - timedelta(days=days)
    src = _feed_source([("2.1", when(5)), ("2.0", when(20))], {"1.0": files(300, "a-1.0-py3-none-any.whl")}, partial=True)
    row = outdated.assess("a", "1.0", src, 44, "cp315", "win_amd64", {}, NOW)
    assert row["state"] == "too new" and "40+ releases since 1.0, older ones not looked at" in row["note"]


def test_feed_kept_and_asked_again_conditionally(monkeypatch):
    feed = (b'<rss><channel><item><title>1.1</title><pubDate>Sat, 26 Dec 2026 23:22:32 GMT</pubDate></item>'
            b'<item><title>1.0</title><pubDate>Mon, 30 Nov 2026 08:24:02 GMT</pubDate></item></channel></rss>')
    asked = []
    def fetch(url, attempts=3, etag=None, seen=None):
        asked.append(etag)
        if etag == '"e1"':
            return outdated.NOT_MODIFIED
        seen["etag"] = '"e1"'
        return feed
    monkeypatch.setattr(outdated, "_fetch", fetch)
    monkeypatch.setattr(outdated, "_store", {"feeds": {}, "versions": {}})
    first = outdated._feed("a")
    assert [t for t, _ in first] == ["1.1", "1.0"]
    assert outdated._feed("a") == first and asked == [None]          # fresh: not asked at all
    outdated._store["feeds"]["a"]["at"] -= outdated.FEED_FRESH + 1
    assert outdated._feed("a") == first and asked == [None, '"e1"']  # stale: asked with its ETag, 304

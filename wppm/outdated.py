# -*- coding: utf-8 -*-
"""Upgrades worth taking for a set of pinned packages: aged, installable, uncapped.

Better than `pip list -o` on three points:
  * age: a release is proposed once it has stood `min_days`, so the newest
    release of the day is not offered before others have tried it;
  * wheels: a version that drops the wheel this interpreter needs (cp315t...)
    is not proposed, an older one that still has it is;
  * caps: a version another package of the set forbids is not proposed either,
    the newest allowed one is, with what holds the rest down.
Security fixes (osv.dev, as for -sa) are proposed whatever their age.

PyPI's public JSON, no key. Having stood `min_days` is the stand-in for
popularity; -dl measures it, from ClickPy, on request only.
"""
import gzip
import json
import os
import re
import sys
import sysconfig
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

try:
    from packaging.markers import default_environment
    from packaging.requirements import Requirement
    from packaging.version import Version
except ImportError:
    from pip._vendor.packaging.markers import default_environment
    from pip._vendor.packaging.requirements import Requirement
    from pip._vendor.packaging.version import Version

from . import audit, utils

PYPI = "https://pypi.org/pypi"
TIMEOUT = 30
JOBS = 12
# the whole PyPI round, not one request: past it, what has not answered is said
# so and left out, rather than holding the report (2026-12: 370s, cancelled)
FETCH_LIMIT = 180
_deadline = None
_unanswered = []
# Downloads per version, only with -dl: ClickHouse's public ClickPy demo, no key,
# fed by the PSF's PyPI download logs. A third party, so never called unasked.
CLICKPY = "https://sql-clickhouse.clickhouse.com/?user=demo"
DL_DAYS = 7   # recent adoption, the same week for every version
# ready splits on this with -dl: the proposal is popular when it got at least
# this share of the downloads the installed version got. cachetools 7.2.4 got
# 0.19 of 7.1.4's: everyone skipped it for 8.0.
POPULAR = 0.5


def normalize(name):
    return re.sub(r"[-_.]+", "-", name).lower()


DL_BATCH = 100  # projects per query
DL_TOP = 5      # most downloaded versions asked per project, besides the current and proposed ones
# The demo user has an hourly quota per caller IP: 60 queries, 60000 result rows.
# Asking only ready packages, and only these versions, keeps a run near 600 rows.
# ClickPy's data moves once a day, so answers are kept for the day (UTC) in a local
# file: a second run that day asks nothing it already knows.
CACHE = Path(os.environ.get("LOCALAPPDATA") or os.environ.get("XDG_CACHE_HOME")
             or Path.home() / ".cache") / "wppm" / "clickpy.json"


def _cache_load(day):
    try:
        cache = json.loads(CACHE.read_text(encoding="utf-8"))
        if cache.get("day") == day:
            return cache
    except Exception:   # missing, unreadable or another day: start afresh
        pass
    return {"day": day, "projects": {}}


def _cache_save(cache):
    try:
        CACHE.parent.mkdir(parents=True, exist_ok=True)
        CACHE.write_text(json.dumps(cache, sort_keys=True), encoding="utf-8")
    except OSError:   # a cache that cannot be written only costs a query
        pass


def _clickpy(query):
    """(TSV answer, None) or (None, why): never raises, an optional source never stops the report."""
    why = "no answer"
    for attempt in range(3):
        try:
            request = urllib.request.Request(CLICKPY, data=query.encode(), headers={"User-Agent": "wppm"})
            with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
                return response.read().decode(), None
        except urllib.error.HTTPError as exc:
            try:
                body = exc.read().decode(errors="replace")
            except Exception:
                body = ""
            if "QUOTA_EXCEEDED" in body:   # retrying only spends more of it
                end = re.search(r"Interval will end at ([\d-]+ [\d:]+)", body)
                return None, "hourly ClickPy quota for this address reached" + (f", until {end.group(1)} UTC" if end else "")
            why = f"HTTP {exc.code}"
        except Exception as exc:   # seen: IncompleteRead on too large an answer
            why = type(exc).__name__
        time.sleep(1 + 2 * attempt)
    return None, why


def downloads(pairs, days=DL_DAYS):
    """Downloads over the last `days` days, asked of ClickPy for `pairs` of (name, version).

    Returns ({(normalized name, version): downloads}, names not answered, why).
    Besides the pairs asked, the DL_TOP most downloaded versions of each
    project come back too: that is where its users are.
    What was answered today is read from CACHE rather than asked again.
    """
    pairs = sorted({(normalize(n), v) for n, v in pairs if v})
    cache = _cache_load(f"{datetime.now(timezone.utc):%Y-%m-%d} {int(days)}d")
    known = cache["projects"]
    counts, missed, why = {}, set(), None
    for name, version in pairs:   # already answered today: no question
        if name in known and version in known[name]["asked"]:
            counts.update({(name, v): n for v, n in known[name]["counts"].items()})
    pairs = [(n, v) for n, v in pairs if not (n in known and v in known[n]["asked"])]
    names = sorted({n for n, _ in pairs})
    quote = lambda s: "'" + s.replace("\\", "\\\\").replace("'", "\\'") + "'"
    table, since = "pypi.pypi_downloads_per_day_by_version", f"date >= today() - {int(days)}"
    for i in range(0, len(names), DL_BATCH):
        batch = names[i:i + DL_BATCH]
        wanted = [p for p in pairs if p[0] in batch]
        query = (f"SELECT project, version, sum(count) AS n FROM {table}"
                 f" WHERE {since} AND project IN ({','.join(map(quote, batch))})"
                 f" GROUP BY project, version ORDER BY n DESC LIMIT {DL_TOP} BY project"
                 f" UNION ALL SELECT project, version, sum(count) AS n FROM {table}"
                 f" WHERE {since} AND (project, version) IN ({','.join(f'({quote(n)},{quote(v)})' for n, v in wanted)})"
                 f" GROUP BY project, version FORMAT TSV")
        text, why_not = (None, why) if why else _clickpy(query)   # after a refusal, ask no more
        if text is None:
            missed.update(batch)
            why = why_not
            continue
        for name in batch:
            known.setdefault(name, {"asked": [], "counts": {}})
        for name, version in wanted:   # a version not in the answer had no downloads: known too
            if version not in known[name]["asked"]:
                known[name]["asked"].append(version)
        for line in text.splitlines():
            project, version, count = (line.split("\t") + ["", "", ""])[:3]
            if count.isdigit():
                counts[(project, version)] = int(count)
                if project in known:
                    known[project]["counts"][version] = int(count)
        _cache_save(cache)
    return counts, missed, why


def compact(n):
    """1617 -> '1.6k', 147279746 -> '147M'."""
    for unit, size in (("G", 1e9), ("M", 1e6), ("k", 1e3)):
        if n >= size:
            value = n / size
            return f"{value:.1f}{unit}" if value < 10 else f"{value:.0f}{unit}"
    return str(n)


NOT_MODIFIED = b""   # a 304: what is kept is still right


def _fetch(url, attempts=3, etag=None, seen=None):
    """The body of `url`, None for 404; retried, so a dropped connection is not 'no such package'.

    Asked gzipped. The gzip magic is checked rather than the header: a browser
    (JupyterLite) hands over the body already inflated. With `etag`, asked
    conditionally: NOT_MODIFIED comes back for a 304, no body sent. The answer's
    ETag goes in `seen`. Past the round's deadline nothing more is asked; what
    did not answer is listed.
    """
    headers = {"Accept-Encoding": "gzip", "User-Agent": "wppm"}
    if etag:
        headers["If-None-Match"] = etag
    for attempt in range(attempts):
        if _deadline is not None and time.monotonic() > _deadline:
            break
        try:
            status, body, tag = _once(url, headers)
            if status == 200:
                _progress()
                if seen is not None:
                    seen["etag"] = tag
                return gzip.decompress(body) if body[:2] == b"\x1f\x8b" else body
            if status == 304:
                _progress()
                return NOT_MODIFIED
            if status == 404:
                _progress()
                return None
            if status == 429 and attempt == 0:
                print(f"# PyPI asks to slow down (429) on {url}", file=sys.stderr)
        except (OSError, EOFError, http_client_errors()):
            _local.__dict__.pop("pypi", None)   # a broken connection: the next try opens a new one
        time.sleep(1 + attempt)
    _unanswered.append(url)
    return None


# One kept-alive connection to pypi.org per worker thread: a fresh HTTPS
# connection per request spends most of its time on the TLS handshake (20 feeds:
# 6.3 s one connection each, 1.2 s on one kept open). Kinder to PyPI too.
# Pyodide has no sockets: there urllib goes through the browser, which keeps
# its own connections.
_local = threading.local()
PYPI_HOST = "pypi.org"


def http_client_errors():
    import http.client
    return http.client.HTTPException


def _once(url, headers, redirects=3):
    """(status, body, ETag) of one GET."""
    prefix = f"https://{PYPI_HOST}/"
    if url.startswith(prefix) and sys.platform != "emscripten":
        import http.client
        for _ in range(redirects + 1):
            conn = getattr(_local, "pypi", None)
            if conn is None:
                conn = _local.pypi = http.client.HTTPSConnection(PYPI_HOST, timeout=TIMEOUT)
            conn.request("GET", url[len(prefix) - 1:], headers=headers)
            response = conn.getresponse()
            body = response.read()
            if response.status in (301, 302, 307, 308) and response.getheader("Location"):
                url = urllib.parse.urljoin(url, response.getheader("Location"))
                continue
            return response.status, body, response.getheader("ETag")
        return 310, b"", None
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=TIMEOUT) as response:
            return 200, response.read(), getattr(response, "headers", {}).get("ETag")
    except urllib.error.HTTPError as exc:
        return exc.code, b"", None


# A cold run asks PyPI some 800 times: a newcomer should see it moving.
_count = {"done": 0, "total": 0, "shown": 0.0}
_count_lock = threading.Lock()


def _progress():
    with _count_lock:
        _count["done"] += 1
        now = time.monotonic()
        if not _count["total"] or now - _count["shown"] < 0.5 or not sys.stderr.isatty():
            return
        _count["shown"] = now
        sys.stderr.write(f"\r# PyPI: {_count['done']} answers, {_count['total']} packages ... ")
        sys.stderr.flush()


def _get(url, attempts=3):
    """PyPI JSON, None for 404 or no answer."""
    body = _fetch(url, attempts)
    try:
        return json.loads(body) if body else None
    except ValueError:
        return None


# What PyPI said, kept between runs, so a second run asks little and gets
# 304s: kinder to PyPI, and quick. A feed is asked again past FEED_FRESH, and
# then conditionally (ETag); a release's files and requirements are kept
# PAGE_FRESH, long enough for a day's runs, short enough to see a wheel added
# later or a release yanked. Only the fields -o reads are kept.
PYPI_CACHE = CACHE.parent / "pypi.json"
FEED_FRESH = 900          # PyPI's own max-age
PAGE_FRESH = 24 * 3600
_store = {"feeds": {}, "versions": {}, "pages": {}}


def _store_load():
    global _store
    try:
        _store = json.loads(PYPI_CACHE.read_text(encoding="utf-8"))
        for part in ("feeds", "versions", "pages"):
            _store.setdefault(part, {})
    except Exception:   # missing or unreadable: start afresh
        _store = {"feeds": {}, "versions": {}, "pages": {}}
    now = time.time()   # forget what is too old to be used again
    for part, fresh in (("versions", PAGE_FRESH), ("pages", PAGE_FRESH)):
        _store[part] = {k: v for k, v in _store[part].items() if now - v.get("at", 0) < fresh}


def _store_save():
    try:
        PYPI_CACHE.parent.mkdir(parents=True, exist_ok=True)
        PYPI_CACHE.write_text(json.dumps(_store), encoding="utf-8")
    except OSError:   # a cache that cannot be written only costs requests
        pass


def _slim(files):
    """Of each file, what -o reads."""
    return [{"filename": f.get("filename", ""), "yanked": bool(f.get("yanked")),
             "upload_time_iso_8601": f.get("upload_time_iso_8601"),
             "digests": {"sha256": (f.get("digests") or {}).get("sha256")}} for f in files or []]


# A project page lists every file ever released: 13 MB for pydantic-core, and
# growing with each release. So -o reads the release feed instead -- the last
# FEED_SIZE releases with their dates, ~15 KB whatever the history -- and asks
# for one release's files only when it is a candidate. When the installed
# version is older than the whole feed, the feed still holds the newest
# releases, which is where the answer is: the page is read only when none of
# them installs (on bd315 buslim: 3 of 532 packages reach past the feed).
FEED = "https://pypi.org/rss/project"
FEED_SIZE = 40


def _feed(name):
    """[(version text, release time)] newest first, from the release feed; None for 404 or no answer."""
    key = normalize(name)
    kept = _store["feeds"].get(key)
    if kept and time.time() - kept.get("at", 0) < FEED_FRESH:
        body = NOT_MODIFIED
    else:
        seen = {}
        body = _fetch(f"{FEED}/{name}/releases.xml", etag=(kept or {}).get("etag"), seen=seen)
        if body is NOT_MODIFIED or body == NOT_MODIFIED:
            if kept:
                kept["at"] = time.time()
    if body is None or (body == NOT_MODIFIED and not kept):
        return None
    if body == NOT_MODIFIED:
        return [(text, datetime.fromisoformat(when) if when else None) for text, when in kept["entries"]]
    import xml.etree.ElementTree as ET
    from email.utils import parsedate_to_datetime
    try:
        found = []
        for item in ET.fromstring(body).iter("item"):
            when = item.findtext("pubDate")
            found.append(((item.findtext("title") or "").strip(), parsedate_to_datetime(when) if when else None))
    except Exception:
        return None
    _store["feeds"][key] = {"at": time.time(), "etag": seen.get("etag"),
                            "entries": [[text, when.isoformat() if when else None] for text, when in found]}
    return found


class Releases:
    """What -o needs of a project's releases: versions and dates now, files when asked.

    `entries` is [(version text, release time)]. `files` holds the files
    already known (all of them, when read from the project page); any other
    release is asked of PyPI, one small page per version.
    """

    def __init__(self, name, entries, files=None, partial=False):
        self.name, self.entries, self._files = name, entries, dict(files or {})
        self.partial = partial   # the feed does not reach back to the installed version

    def whole(self):
        """The project page instead: every release. Asked only when the feed's part cannot answer."""
        page = _page(self.name)
        if page is None:
            self.partial = False   # no better to be had: answer from the feed
            return self
        return Releases.from_page(self.name, page)

    @classmethod
    def from_page(cls, name, meta):
        """From a project page: every release, files included, nothing more to ask."""
        releases = (meta or {}).get("releases") or {}
        live = [(text, released(files)) for text, files in releases.items()
                if files and not all(f.get("yanked") for f in files)]
        known = cls(name, live, releases)
        known.complete = True
        return known

    complete = False

    def files(self, text):
        if text not in self._files:
            self._files[text] = [] if self.complete else (_version_page(self.name, text) or {}).get("urls") or []
        return self._files[text]

    def live(self, text):
        files = self.files(text)
        return bool(files) and not all(f.get("yanked") for f in files)


_pages = {}


def _version_page(name, text):
    """One release's PyPI JSON, its requires_dist and files: requirements and wheels come from the same page."""
    key = f"{normalize(name)}=={text}"
    if key not in _pages:
        kept = _store["versions"].get(key)
        if kept:
            _pages[key] = kept
        else:
            page = _get(f"{PYPI}/{name}/{text}/json")
            _pages[key] = page and {"at": time.time(),
                                    "info": {"requires_dist": (page.get("info") or {}).get("requires_dist")},
                                    "urls": _slim(page.get("urls"))}
            if page:
                _store["versions"][key] = _pages[key]
    return _pages[key]


def _page(name):
    """A whole project page, slimmed and kept: the rare package that reaches past its feed."""
    key = normalize(name)
    kept = _store["pages"].get(key)
    if kept:
        return kept
    page = _get(f"{PYPI}/{name}/json")
    if page is None:
        return None
    kept = {"at": time.time(), "releases": {text: _slim(files) for text, files in (page.get("releases") or {}).items()}}
    _store["pages"][key] = kept
    return kept


def project(name, installed):
    """Releases of `name`, from the feed when it reaches back to `installed`, else from the page."""
    entries = _feed(name)
    if entries:
        reaches = len(entries) < FEED_SIZE or any(text == installed for text, _ in entries)
        return Releases(name, entries, partial=not reaches)
    if entries is None and any(f"/{name}/" in url for url in _unanswered):
        return None   # no answer: said apart, not taken for 'not on PyPI'
    page = _page(name)
    return Releases.from_page(name, page) if page is not None else None


def target_abi(target=None):
    """'cp314', 'cp315t'... of the target Python, read from files: no process spawned.

    `target` is a distribution directory or its python.exe; None is the running
    interpreter. A Windows install has python3XY.dll (python3XYt.dll when
    free-threaded) next to python.exe.
    """
    if target:
        root = Path(target)
        root = root.parent if root.suffix.lower() == ".exe" else root
        found = [re.fullmatch(r"python(\d)(\d+)(t?)\.dll", p.name, re.I) for p in root.glob("python3*.dll")]
        found = sorted((int(m[2]), m[3].lower(), m[1]) for m in found if m)
        if found:
            minor, free, major = found[-1]
            return f"cp{major}{minor}{free}"
    free = "t" if sysconfig.get_config_var("Py_GIL_DISABLED") else ""
    return f"cp{sys.version_info.major}{sys.version_info.minor}{free}"


def marker_environment(abi):
    """Marker environment of the running machine, with the Python version of `abi`."""
    major, minor = abi[2], abi[3:].rstrip("t")
    return dict(default_environment(), python_version=f"{major}.{minor}", python_full_version=f"{major}.{minor}.0")


def platform_tag():
    """The wheel platform to require, None off Windows (any platform then counts)."""
    if sys.platform != "win32":
        return None
    return "win_arm64" if "arm" in sysconfig.get_platform().lower() else "win_amd64"


def wheel_fits(filename, abi, plat):
    """Can this wheel install on `abi` (cp314, cp314t) and `plat`?"""
    if not filename.endswith(".whl"):
        return False
    pythons, abis, plats = filename[:-4].split("-")[-3:]
    if plat and not any(p == "any" or p == plat for p in plats.split(".")):
        return False
    pythons, abis = pythons.split("."), abis.split(".")
    if abi in abis:
        return True
    if "none" in abis:
        return any(p in ("py3", f"py{abi[2]}", abi.rstrip("t")) or p.startswith("py3") for p in pythons)
    # abi3 does not load free-threaded; abi3t (PEP 803, 3.15+) is its free-threaded counterpart
    stable = "abi3t" if abi.endswith("t") else "abi3"
    if stable in abis:
        mine = int(abi[3:].rstrip("t"))
        return any(p.startswith("cp3") and p[3:].isdigit() and int(p[3:]) <= mine for p in pythons)
    return False


def has_wheel(files, abi, plat):
    return any(wheel_fits(f["filename"], abi, plat) for f in files)


def wheel_hashes(files, abi, plat):
    """sha256 of the files pip may pick here: the wheels that fit, else the sdists."""
    files = [f for f in files if not f.get("yanked")]
    fit = [f for f in files if wheel_fits(f["filename"], abi, plat)] or [f for f in files if not f["filename"].endswith(".whl")]
    return sorted({f["digests"]["sha256"] for f in fit if (f.get("digests") or {}).get("sha256")})


def released(files):
    stamps = [f["upload_time_iso_8601"] for f in files if f.get("upload_time_iso_8601")]
    return datetime.fromisoformat(min(stamps).replace("Z", "+00:00")) if stamps else None


def _version(text):
    try:
        return Version(text)
    except Exception:
        return None


def survey(requires, environment):
    """Version caps in the set: {name: [(by, by_version, specifier, extra)]}.

    `requires` is {(name, version): [Requires-Dist strings]}. A requirement
    gated on an extra only binds when something in the set asks for that
    extra unconditionally, as spyder does for python-lsp-server[all].
    """
    parsed = {}
    for owner, texts in requires.items():
        parsed[owner] = []
        for text in texts or []:
            try:
                parsed[owner].append(Requirement(text))
            except Exception:
                pass

    def active(req, extra):
        try:
            return req.marker is None or req.marker.evaluate(dict(environment, extra=extra))
        except Exception:
            return True

    asked = {}
    for owner, reqs in parsed.items():
        for req in reqs:
            if req.extras and active(req, ""):
                asked.setdefault(normalize(req.name), set()).update(req.extras)
    caps = {}
    for (name, version), reqs in parsed.items():
        extras = [""] + sorted(asked.get(normalize(name), ()))
        for req in reqs:
            if not req.specifier:
                continue
            extra = next((e for e in extras if active(req, e)), None)
            if extra is not None:
                caps.setdefault(normalize(req.name), []).append((name, version, req.specifier, extra))
    return caps


def assess(name, installed, meta, min_days, abi, plat, caps, now, security=None):
    """One row: {package, version, state, to, days, note}, or None when nothing newer.

    state is security, ready, held (newer exists, none installs here) or
    too new (nothing newer has stood min_days yet). `meta` is a Releases, or a
    project page. Files are looked at newest aged release first, and only as
    far as needed: from the feed, each look is one small PyPI page.
    """
    source = meta if isinstance(meta, Releases) else Releases.from_page(name, meta)
    mine = _version(installed)
    if mine is None:
        return None
    allow_pre = mine.is_prerelease   # a 3.15 build living on betas keeps seeing betas
    newer = []
    for text, when in source.entries:
        v = _version(text)
        if v is None or v <= mine or (v.is_prerelease and not allow_pre):
            continue
        newer.append((v, text, (now - when).days if when else 0))
    newer.sort()
    if not newer and not security:
        return None
    row = {"package": name, "version": installed, "state": "", "to": "", "days": 0, "note": ""}
    notes = []

    # what holds versions down, rather than which one is newest
    cappers = caps.get(normalize(name), [])
    asked = {}

    def wheel_needed():   # the installed version came as a wheel: so must its upgrade
        if "needed" not in asked:
            asked["needed"] = has_wheel(source.files(installed), abi, plat)
        return asked["needed"]

    def blockers(text):
        return [c for c in cappers if not c[2].contains(text, prereleases=True)]

    def fits(item):
        return has_wheel(source.files(item[1]), abi, plat) or not wheel_needed()

    def installable(item):
        return not blockers(item[1]) and source.live(item[1]) and fits(item)

    if security:
        row["state"], row["to"] = "security", security["to"]
        notes.append(security["ids"])
        if not security["to"]:
            notes.append("no fix known for all")
        elif security["clean"] is False:
            notes.append("not clean yet: has advisories of its own")
        target = next((n for n in newer if n[1] == security["to"]), None)
        if target is None and security["to"] and source.partial:   # the fix is older than the feed
            return assess(name, installed, source.whole(), min_days, abi, plat, caps, now, security)
        if target:
            row["days"] = target[2]
            if not fits(target):
                notes.append(f"no {abi} wheel")
        if security["to"] and blockers(security["to"]):
            notes.append(cap_text(blockers(security["to"])))
        if target and installable(target):
            row["hashes"] = wheel_hashes(source.files(target[1]), abi, plat)
        row["note"] = ", ".join(notes)
        return row

    aged = [n for n in newer if n[2] >= min_days]
    best = next((n for n in reversed(aged) if installable(n)), None)
    if best is None and source.partial:   # perhaps an older release installs: they are on the page
        return assess(name, installed, source.whole(), min_days, abi, plat, caps, now, security)
    later = [n for n in aged if best is None or n[0] > best[0]]
    held = next((n for n in reversed(later) if source.live(n[1])), None)   # a yanked release holds nothing
    newest = next((n for n in reversed(newer) if n[2] >= min_days or source.live(n[1])), newer[-1])
    if best:
        row.update(state="ready", to=best[1], days=best[2], hashes=wheel_hashes(source.files(best[1]), abi, plat))
        if held:
            notes.append(f"{held[1]} held: " + (cap_text(blockers(held[1])) if blockers(held[1]) else f"no {abi} wheel"))
        if newest is not best and newest[2] < min_days:
            notes.append(f"{newest[1]} too new: {newest[2]}d")
    elif held:
        row.update(state="held", to=held[1], days=held[2])
        notes.append(cap_text(blockers(held[1])) if blockers(held[1]) else f"no {abi} wheel")
    elif newest[2] < min_days:
        row.update(state="too new", to=newest[1], days=newest[2])
        notes.append(f"{min_days - newest[2]}d to go")
    else:
        return None   # every newer release is yanked
    row["note"] = ", ".join(notes)
    return row


def cap_text(found):
    """'capped by msal 1.36.0: cryptography<49', unconditional caps first."""
    found = sorted(found, key=lambda c: (bool(c[3]), c[0].lower()))
    by, version, spec, extra = found[0]
    more = f" (+{len(found) - 1} more)" if len(found) > 1 else ""
    return f"capped by {by} {version}{f' [{extra}]' if extra else ''}: {spec}{more}"


def outdated(pins, min_days=44, abi=None, requires=None, now=None):
    """Rows of assess() for every pin with something newer, plus the count not found on PyPI.

    `requires` maps (name, version) to its Requires-Dist lines; None fetches
    them from PyPI, as needed for the pins of a file.
    """
    abi = abi or target_abi()
    plat = platform_tag()
    now = now or datetime.now(timezone.utc)
    pins = sorted(set(pins), key=lambda p: p[0].lower())
    global _deadline
    _deadline = time.monotonic() + FETCH_LIMIT
    del _unanswered[:]
    _pages.clear()
    _store_load()
    _count.update(done=0, total=len(pins), shown=time.monotonic())
    sources = utils.parallel_map(lambda p: project(*p), pins, JOBS)
    if requires is None:
        infos = utils.parallel_map(lambda p: _version_page(*p), pins, JOBS)
        requires = {p: ((i or {}).get("info") or {}).get("requires_dist") or [] for p, i in zip(pins, infos)}
    caps = survey(requires, marker_environment(abi))
    advisories = audit.audit(pins)
    fixes = audit.upgrades(advisories)

    def one(item):
        (name, version), source = item
        security = None
        if name in fixes:
            ids = [r["id"] for r in advisories if r["package"] == name]
            ids = ", ".join(ids) if len(ids) <= 3 else f"{len(ids)} advisories"
            security = dict(fixes[name], ids=f"{fixes[name]['severity'] or '?'}: {ids}")
            security["rank"] = audit.rank(fixes[name]["severity"])
        row = assess(name, version, source, min_days, abi, plat, caps, now, security)
        if row:
            row["rank"] = security["rank"] if security else 0
        return row

    found = [(pin, source) for pin, source in zip(pins, sources) if source is not None]
    rows = [row for row in utils.parallel_map(one, found, JOBS) if row]   # candidates' files are asked here
    _deadline = None
    if _count["done"] and sys.stderr.isatty():
        sys.stderr.write("\r" + " " * 60 + "\r")   # the progress line goes, the report stays
    _count["total"] = 0
    _store_save()
    silent = {name for name, _ in pins if any(f"/{name}/" in url for url in _unanswered)}
    if _unanswered:
        names = sorted(silent)
        print(f"# {len(names)} packages left out or partly read, PyPI did not answer within {FETCH_LIMIT}s:"
              f" {', '.join(names[:10])}{' ...' if len(names) > 10 else ''}", file=sys.stderr)
    missing = sum(1 for (name, _), source in zip(pins, sources) if source is None and name not in silent)
    rows.sort(key=order)
    return rows, missing


def add_downloads(rows, days=DL_DAYS):
    """Put [installed, proposed] recent downloads on each row, and split ready on them.

    A ready proposal downloaded less than POPULAR times the installed version
    becomes 'ready, not yet popular'. When another newer version is the most
    downloaded, the note says which: that is where everyone went.
    Only security and ready rows are asked about: elsewhere downloads decide nothing.
    Returns (packages ClickPy did not answer for, why); those rows stay as they were.
    """
    asked = [r for r in rows if r["state"] in ("security", "ready")]
    counts, missed, why = downloads([(r["package"], r["version"]) for r in asked]
                                    + [(r["package"], r["to"]) for r in asked], days)
    for row in asked:
        key = normalize(row["package"])
        if key in missed:
            continue
        mine = _version(row["version"])
        have, proposed = counts.get((key, row["version"]), 0), counts.get((key, row["to"]), 0)
        row["downloads"] = [have, proposed]
        newer = [(n, v) for (p, v), n in counts.items()
                 if p == key and _version(v) is not None and mine is not None and _version(v) > mine]
        if newer:
            n, v = max(newer, key=lambda nv: (nv[0], _version(nv[1])))
            if v != row["to"] and n > proposed:
                said = re.search(rf"(?:^|, ){re.escape(v)} (too new: \d+d|held: [^,]+)", row["note"])
                if said:   # already named: say its downloads there rather than name it twice
                    row["note"] = row["note"].replace(said.group(0), f"{said.group(0)}, most used {compact(n)}", 1)
                else:
                    row["note"] = ", ".join(filter(None, [f"most used: {v} {compact(n)}", row["note"]]))
        if row["state"] == "ready":
            row["state"] = "ready, popular" if proposed >= POPULAR * have and proposed else "ready, not yet popular"
    rows.sort(key=order)
    return len(missed), why


def order(row):
    """Report order: by group, worst severity first among security rows, then by name."""
    return (list(HEADINGS).index(row["state"]), -row.get("rank", 0), row["package"].lower())


HEADINGS = {   # in report order
    "security": "advisories against the installed version, whatever its age",
    "ready": "newest release that stood {days}+ days and installs here",
    "ready, popular": "stood {days}+ days, installs here, and others use it",
    "ready, not yet popular": "stood {days}+ days and installs here, but downloaded"
                              f" less than {POPULAR:.0%} as much as yours",
    "held": "newer releases stood {days}+ days, none installs here",
    "too new": "nothing newer has stood {days} days yet",
}


DL_TITLES = ["current dl/wk", "proposed dl/wk"]   # downloads of each, last week


def report(rows, min_days):
    """The text report: a table, its columns aligned across all groups.

    Each group opens with a blank line, a ruled upper-case heading and the
    column titles, so it stands out on a console. Plain ASCII: any codepage.
    """
    with_dl = any("downloads" in r for r in rows)
    titles = ["package", "current", "proposed", "age"] + (DL_TITLES if with_dl else []) + ["note"]
    right = {"age", *DL_TITLES}   # numbers align on the right
    table = []
    for row in rows:
        cells = [row["package"], row["version"], row["to"] or "?", f"{row['days']}d" if row["to"] else ""]
        if with_dl:
            cells += list(map(compact, row["downloads"])) if "downloads" in row and row["to"] else ["", ""]
        table.append(cells + [row["note"]])
    widths = [max(len(c) for c in column) for column in zip(titles, *table)]

    def line(cells, keep):
        return "  ".join(cells[i].rjust(widths[i]) if titles[i] in right else cells[i].ljust(widths[i])
                         for i in keep).rstrip()

    rule = ["-" * w for w in widths[:-1]] + ["-" * len(titles[-1])]
    lines, state, keep = [], None, None
    for row, cells in zip(rows, table):
        if row["state"] != state:
            state = row["state"]
            group = [r for r in rows if r["state"] == state]
            # downloads are only asked for some rows: no empty columns elsewhere
            shown = with_dl and any("downloads" in r for r in group)
            keep = [i for i, title in enumerate(titles) if shown or title not in DL_TITLES]
            if lines:
                lines.append("")
            lines += [f"# ==== {state.upper()} ({len(group)}): {HEADINGS[state].format(days=min_days)} ====",
                      line(titles, keep), line(rule, keep)]
        lines.append(line(cells, keep))
    return lines


TAKEN = ("security", "ready", "ready, popular")   # 'not yet popular', held and too new wait
PIN = re.compile(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)(?:\[[^\]]*\])?\s*===?\s*([^\s;#\\]+)")


def propose(rows, lines, verbose=False, title=""):
    """The requirements `lines` with the proposals taken: (lines, upgrades taken).

    Everything else is kept as written. A pin written with --hash gets the
    hashes of the files pip may pick here for the new version, so the result
    still installs with --require-hashes. -v (verbose) says what changed and
    what waits, in dated comments: the output stays a requirements file.
    """
    by_name = {normalize(r["package"]): r for r in rows}
    entries, entry = [], []
    for text in lines:   # a pin and its continuation lines are one entry
        entry.append(text)
        if not text.rstrip().endswith("\\"):
            entries.append(entry)
            entry = []
    if entry:
        entries.append(entry)
    out = [f"# {title}with wppm -o proposals, {datetime.now():%Y-%m-%d %H:%M:%S}"] if verbose else []
    taken = 0
    for entry in entries:
        match = PIN.match(entry[0])
        row = by_name.get(normalize(match.group(1))) if match else None
        if not row or match.group(2) != row["version"]:
            out += entry
            continue
        hashed = any("--hash=" in text for text in entry)
        # taken: proposed, installs here, and with a hash when the file pins hashes
        if row["state"] in TAKEN and "hashes" in row and (row["hashes"] or not hashed):
            entry = [entry[0][:match.start(2)] + row["to"] + entry[0][match.end(2):]] + entry[1:]
            if hashed:   # old hashes out, new ones in, one per line as pip writes them
                bare = [re.sub(r"\s*--hash=\S+", "", text).rstrip(" \\") for text in entry]
                new = bare[:1] + [text for text in bare[1:] if text.strip()]
                new += [f"    --hash=sha256:{h}" for h in row["hashes"]]
                new = [text + " \\" for text in new[:-1]] + new[-1:]
            else:
                new = entry
            if verbose:
                out.append(f"# {row['version']} -> {row['to']}: {row['state']}, {row['days']}d"
                           + (f", {row['note']}" if row["note"] else ""))
            out += new
            taken += 1
        else:
            if verbose:
                why = row["note"] if row["state"] not in TAKEN else "no file for this Python on PyPI"
                out.append(f"# {row['to']} waits: {row['state']}" + (f", {why}" if why else ""))
            out += entry
    return out, taken

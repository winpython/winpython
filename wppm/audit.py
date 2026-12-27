# -*- coding: utf-8 -*-
"""Known security advisories for a set of pinned packages, from osv.dev.

One batch query covers the whole set; details are fetched only for the hits.
Needs network access, no key.
"""
import json
import re
import urllib.error
import urllib.request
from pathlib import Path

from . import utils

try:
    from packaging.version import Version
except ImportError:
    from pip._vendor.packaging.version import Version

OSV = "https://api.osv.dev/v1"
TIMEOUT = 30
BATCH = 1000  # osv.dev limit per querybatch
SEVERITIES = ("LOW", "MODERATE", "HIGH", "CRITICAL")   # GitHub's scale, as osv.dev carries it for GHSA


def _call(url, payload=None):
    data = json.dumps(payload).encode() if payload is not None else None
    request = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
        return json.load(response)


def _exists(vid):
    """Whether osv.dev holds a record `vid`: a GHSA alias can be announced before it is published."""
    try:
        _call(f"{OSV}/vulns/{vid}")
        return True
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return False
        raise


def pins_from_file(path):
    """(normalized name, version) pairs of a pylock.toml or of the `name==version` lines of a requirements file."""
    path = Path(path)
    text = path.read_text(encoding="utf-8")
    if path.suffix == ".toml":
        try:
            import tomllib
        except ImportError:
            import tomli as tomllib
        return [(utils.normalize(p["name"]), p["version"]) for p in tomllib.loads(text).get("packages", []) if p.get("version")]
    pins = []
    for line in text.splitlines():
        match = re.match(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)(?:\[[^\]]*\])?\s*===?\s*([^\s;#\\]+)", line)
        if match:
            pins.append((utils.normalize(match.group(1)), match.group(2)))
    return pins


def _fixed_in(vuln, name, installed):
    """Lowest version that fixes `vuln` above `installed`, '' when none is known."""
    normal = re.sub(r"[-_.]+", "-", name).lower()
    fixes = []
    for affected in vuln.get("affected", []):
        package = affected.get("package", {})
        if package.get("ecosystem") != "PyPI" or re.sub(r"[-_.]+", "-", package.get("name", "")).lower() != normal:
            continue
        for span in affected.get("ranges", []):
            for event in span.get("events", []):
                try:
                    if "fixed" in event and Version(event["fixed"]) > Version(installed):
                        fixes.append(Version(event["fixed"]))
                except Exception:
                    pass
    return str(min(fixes)) if fixes else ""


def _severity(vuln):
    """GitHub's severity of `vuln` (LOW .. CRITICAL), '' when not rated yet or not a GHSA record."""
    level = str((vuln.get("database_specific") or {}).get("severity") or "").upper()
    level = {"MEDIUM": "MODERATE"}.get(level, level)
    return level if level in SEVERITIES else ""


def rank(level):
    """0 for unrated, 1 (LOW) to 4 (CRITICAL)."""
    return SEVERITIES.index(level) + 1 if level in SEVERITIES else 0


def worst(levels):
    """The highest of severity `levels`, '' when none is rated."""
    return max(levels, key=rank, default="")


def audit(pins):
    """Advisories per pinned package: [{package, version, id, aliases, fixed, severity, summary}], sorted.

    The same flaw is often published twice (PYSEC and GHSA, aliases of each
    other): it is reported once. A PYSEC record whose GHSA alias does not match
    the same version is dropped: PYSEC often marks every version affected when
    only a git commit is known as the fix, GHSA carries the curated range.
    A GHSA alias not yet published on osv.dev does not count (orjson 3.13.0).
    """
    pins = sorted(set(pins), key=lambda p: p[0].lower())
    hits = []
    for start in range(0, len(pins), BATCH):
        chunk = pins[start:start + BATCH]
        queries = [{"package": {"name": n, "ecosystem": "PyPI"}, "version": v} for n, v in chunk]
        answers = _call(f"{OSV}/querybatch", {"queries": queries}).get("results", [])
        for (name, version), answer in zip(chunk, answers):
            hits += [(name, version, v["id"]) for v in answer.get("vulns") or []]
    details = dict(zip((h[2] for h in hits), utils.parallel_map(lambda h: _call(f"{OSV}/vulns/{h[2]}"), hits)))
    hit_ids = {h[2] for h in hits}
    ghsa = sorted({a for vid, v in details.items() if vid.startswith("PYSEC")
                   for a in v.get("aliases", []) if a.startswith("GHSA") and a not in hit_ids})
    published = {a for a, ok in zip(ghsa, utils.parallel_map(_exists, ghsa)) if ok}
    rows, seen = [], set()
    for name, version, vid in sorted(hits, key=lambda h: (h[0].lower(), not h[2].startswith("GHSA"), h[2])):
        vuln = details[vid]
        aliases = [a for a in vuln.get("aliases", []) if a != vid]
        if (name, vid) in seen:
            continue
        if vid.startswith("PYSEC") and published.intersection(aliases):
            continue   # its published GHSA alias was not a hit: GHSA carries the curated range
        seen.update((name, a) for a in [vid] + aliases)
        rows.append({"package": name, "version": version, "id": vid, "aliases": aliases,
                     "fixed": _fixed_in(vuln, name, version), "severity": _severity(vuln),
                     "summary": vuln.get("summary") or (vuln.get("details") or "").split("\n")[0]})
    return rows


def upgrades(rows):
    """Per affected package, the version fixing all its advisories, whether it is clean, its worst severity.

    The highest `fixed` can carry an advisory of its own (pypdf needed eleven
    releases to get past that), so the suggested versions are audited too: one
    more batch query. Not clean means a later release is needed; it is not
    searched for. {package: {"version", "to", "clean", "severity"}}, `to` ''
    and `clean` None when some advisory has no known fix. Worst severity
    first, unrated last, then by name.
    """
    result = {}
    for row in rows:
        entry = result.setdefault(row["package"], {"version": row["version"], "fixes": [], "levels": []})
        entry["fixes"].append(row["fixed"])
        entry["levels"].append(row.get("severity", ""))
    for entry in result.values():
        fixes = entry.pop("fixes")
        entry["severity"] = worst(entry.pop("levels"))
        entry["to"] = max(fixes, key=Version) if all(fixes) else ""
        entry["clean"] = None
    proposed = [(name, entry["to"]) for name, entry in result.items() if entry["to"]]
    still = {row["package"] for row in audit(proposed)} if proposed else set()
    for name, entry in result.items():
        if entry["to"]:
            entry["clean"] = name not in still
    return dict(sorted(result.items(), key=lambda item: (-rank(item[1]["severity"]), item[0].lower())))


def report(rows, upgrades, verbose=False):
    """The text report of `wppm -sa`: one line per package, worst severity first.

    Each line has the version fixing all its known advisories; `verbose` lists them.
    """
    lines = []
    for package, up in upgrades.items():
        own = sorted((r for r in rows if r["package"] == package), key=lambda r: -rank(r["severity"]))
        if not up["to"]:
            fix = " (no fix known for all)"
        else:
            fix = f" -> {up['to']}" + ("" if up["clean"] else " (not clean yet: has advisories of its own)")
        ids = ", ".join(r["id"] for r in own) if len(own) <= 3 else f"{len(own)} advisories"
        lines.append(f"{package} {up['version']}{fix}  {up['severity'] or '?'}  {ids}")
        if verbose:
            lines += [f"    {r['id']} -> {r['fixed'] or '?'}  {r['severity'] or '?'}  {utils.sum_up(r['summary'], 90)}"
                      for r in own]
    return lines


PYPI = "https://pypi.org/pypi"


def release_allowing(parent, installed, dependency, fix, limit=40):
    """The first release of `parent` after `installed` whose requirement on `dependency` accepts `fix`.

    That is the upgrade that unblocks a security fix: sphinx 9.1.0 asks
    docutils<0.23, the docutils fix is 0.23.1, so the answer is the first
    sphinx that allows it. A release that no longer needs `dependency` counts
    too. Requirements gated on an extra are not looked at: the parent was not
    installed for them. '' when no release up to `limit` allows it, or PyPI
    does not answer. One PyPI query per release looked at, oldest first.
    """
    try:
        from packaging.requirements import Requirement
    except ImportError:
        from pip._vendor.packaging.requirements import Requirement
    try:
        releases = _call(f"{PYPI}/{parent}/json").get("releases") or {}
    except Exception:
        return ""
    mine, wanted = Version(installed), utils.normalize(dependency)
    newer = []
    for text, files in releases.items():
        try:
            version = Version(text)
        except Exception:
            continue
        if version > mine and files and not all(f.get("yanked") for f in files) \
                and (not version.is_prerelease or mine.is_prerelease):
            newer.append(version)
    for version in sorted(newer)[:limit]:
        try:
            requires = (_call(f"{PYPI}/{parent}/{version}/json").get("info") or {}).get("requires_dist") or []
        except Exception:
            return ""
        specs = []
        for text in requires:
            try:
                req = Requirement(text)
            except Exception:
                continue
            if utils.normalize(req.name) == wanted and not (req.marker and "extra" in str(req.marker)):
                specs.append(req.specifier)
        if all(spec.contains(fix, prereleases=True) for spec in specs):
            return str(version)
    return ""


def exposure(forest, rows, upgrades, unblock=release_allowing):
    """Mark the trees of piptree.PipData.exposed(): which package someone chose carries what.

    Each affected node gets its severity, its fix and its advisories. When the
    requirement that pulls it in excludes the fix (sphinx 9.1.0 asks
    docutils<0.23, the fix is 0.23.1), the parent has to move first: the node
    then says which release of the parent allows the fix, found by `unblock`
    (sphinx 9.2.0), or that none does yet. Each root gets the worst severity
    beneath it. Roots are put worst first. Changes `forest` in place and returns it.
    """
    try:
        from packaging.specifiers import SpecifierSet
    except ImportError:
        from pip._vendor.packaging.specifiers import SpecifierSet
    found = {utils.normalize(name): up for name, up in upgrades.items()}
    ids = {}
    for row in rows:
        ids.setdefault(utils.normalize(row["package"]), []).append(row["id"])

    answers = {}

    def needs(parent, child, fix):
        """'sphinx 9.2.0', or 'sphinx (no release allows it yet)'."""
        asked = (utils.normalize(parent["package"]), parent["version"], utils.normalize(child), fix)
        if asked not in answers:
            answers[asked] = unblock(parent["package"], parent["version"], child, fix)
        return f"{parent['package']} {answers[asked]}" if answers[asked] else f"{parent['package']} (no release allows it yet)"

    def mark(node, parent, carried):
        key = utils.normalize(node["package"])
        levels = [mark(child, node, carried) for child in node["depends"]]
        if key in found:
            up, own = found[key], ids.get(key, [])
            note = f"{up['severity'] or '?'} -> {up['to'] or '?'}"
            spec = str(node["constraint"] or "").split(";")[0].strip(" ,")
            try:
                held = bool(parent and up["to"] and spec and not SpecifierSet(spec).contains(up["to"], prereleases=True))
            except Exception:
                held = False
            move = needs(parent, node["package"], up["to"]) if held else ""
            if held:
                note += f" (needs {move}: {spec} here)"
            note += "  " + (", ".join(own) if len(own) <= 3 else f"{len(own)} advisories")
            node["constraint"] = f"{node['constraint'] or ''}  {note}".strip()
            node["advisory"] = {"severity": up["severity"], "to": up["to"], "held": held, "needs": move, "ids": own}
            levels.append(up["severity"])
            seen = carried.setdefault(key, dict(node["advisory"], package=node["package"], version=node["version"], by=set()))
            if held:
                seen["by"].add(move)
        return worst(levels)

    for root in forest:
        carried = {}
        level = mark(root, None, carried)
        root["severity"] = level
        root["carries"] = sorted((dict(c, by=sorted(c["by"])) for c in carried.values()),
                                 key=lambda c: (-rank(c["severity"]), c["package"].lower()))
        if "advisory" not in root:
            root["constraint"] = f"{root['constraint'] or ''}  {level or '?'}".strip()
    forest.sort(key=lambda root: (-rank(root["severity"]), root["package"].lower()))
    return forest


def exposure_lines(forest):
    """One line per top-level package: its worst severity, then what it carries, worst first.

    'spyder 6.1.9  HIGH  docutils 0.22.4 -> 0.23.1 needs sphinx 9.2.0'
    """
    lines = []
    for root in forest:
        carried = "; ".join(("" if c["package"] == root["package"] else f"{c['package']} {c['version']} ")
                            + f"-> {c['to'] or '?'}"
                            + (f" needs {', '.join(c['by'])}" if c["by"] else "")
                            + ("" if c["severity"] == root["severity"] else f" {c['severity'] or '?'}")
                            for c in root["carries"])
        lines.append(f"{root['package']} {root['version']}  {root['severity'] or '?'}  {carried}")
    return lines

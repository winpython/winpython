"""Write a throwaway pyproject.toml for a nab lock experiment.

Usage: python nab_project.py REQUIREMENTS CONSTRAINTS OUT PYTHON_RANGE FREE_THREADED [CUTOFF]

REQUIREMENTS lines become [project].dependencies, CONSTRAINTS lines become
[tool.nab].constraints. Lines nab would reject are reported and dropped.
"""
import json
import sys
from pathlib import Path

from packaging.requirements import InvalidRequirement, Requirement


def read_lines(path):
    for raw in Path(path).read_text(encoding="utf-8").splitlines():
        line = raw.split(" #")[0].split("\t#")[0].strip()
        if line and not line.startswith(("#", "-")):
            yield line


def parse(path, constraint):
    kept = []
    for line in read_lines(path):
        try:
            req = Requirement(line)
        except InvalidRequirement as err:
            print(f"skip {path}: {line!r} ({err})")
            continue
        if constraint and (req.extras or req.url):
            print(f"skip {path}: {line!r} (constraints take no extras or URL)")
            continue
        kept.append(str(req))
    return kept


def toml_list(items):
    return "[\n" + "".join(f"    {json.dumps(i)},\n" for i in items) + "]"


def main():
    req_file, con_file, out, py_range, free_threaded = sys.argv[1:6]
    cutoff = sys.argv[6] if len(sys.argv) > 6 else ""
    deps = parse(req_file, constraint=False)
    cons = parse(con_file, constraint=True)
    ft = [s.strip().lower() == "true" for s in free_threaded.split()]
    text = (
        "[project]\n"
        'name = "winpython-nab-experiment"\n'
        'version = "0"\n'
        f"requires-python = {json.dumps(py_range)}\n"
        f"dependencies = {toml_list(deps)}\n\n"
        "[tool.nab]\n"
        'dist-policy = "wheel-only"\n'  # like pip --only-binary=:all:
        f"constraints = {toml_list(cons)}\n"
        + (f"uploaded-prior-to = {json.dumps(cutoff)}\n" if cutoff else "")
        + "\n[tool.nab.matrix]\n"
        f"python = {json.dumps(py_range)}\n"
        'platforms = ["windows_amd64"]\n'
        f"free-threaded = {json.dumps(ft)}\n"
    )
    Path(out).write_text(text, encoding="utf-8")
    print(f"{out}: {len(deps)} dependencies, {len(cons)} constraints")


if __name__ == "__main__":
    main()

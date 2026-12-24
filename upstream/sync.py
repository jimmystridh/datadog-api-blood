"""Compare this port with a version of the Rust crate it comes from.

    uv run --no-project upstream/sync.py --check                # the recorded commit
    uv run --no-project upstream/sync.py --check --source DIR   # a folder with the crate
    uv run --no-project upstream/sync.py --check --ref REF      # a commit, tag or branch
    uv run --no-project upstream/sync.py --write --source DIR   # record what was ported

`--check` exits with 1 when the crate differs from `snapshot.json`, or when the snapshot names a
Blood definition or test that is not here.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import re
import subprocess
import tarfile
import tempfile
from pathlib import Path
from typing import Any

UPSTREAM = Path(__file__).resolve().parent
PORT = UPSTREAM.parent
SNAPSHOT = UPSTREAM / "snapshot.json"
CRATE_FOLDER = "datadog-api"

RUST_TEST = re.compile(r"#\[(?:tokio::)?test[^\]]*\]\s*(?:#\[[^\]]*\]\s*)*(?:async\s+)?fn\s+(\w+)")
RUST_ITEM = re.compile(r"(\s*)pub (?:const |async )*(fn|struct|enum|const|type|trait) (\w+)")
RUST_IMPL = re.compile(r"impl(?:<[^>]*>)? (\w+)(?:<[^>]*>)? \{")
BLOOD_NAMESPACE = re.compile(r"^namespace ([\w.]+)", re.MULTILINE)
BLOOD_ITEM = re.compile(
    r"^pub (?:shareable |linear |copy )*(?:fn|struct|enum|service|layer|bundle|const|type) ([\w.#]+)", re.MULTILINE
)
BLOOD_SERVICE = re.compile(r"^pub (?:shareable )?service (\w+) \{(.*?)^\}", re.MULTILINE | re.DOTALL)
BLOOD_TEST = re.compile(r'^test "((?:[^"\\]|\\.)*)"', re.MULTILINE)

Files = dict[str, bytes]


def files_in_folder(source: Path) -> Files:
    crate = source / CRATE_FOLDER if (source / CRATE_FOLDER / "Cargo.toml").is_file() else source
    if not (crate / "src/lib.rs").is_file():
        raise SystemExit(f"{source} holds no {CRATE_FOLDER} crate")
    paths = (path for path in crate.rglob("*") if path.is_file())
    relative = {path.relative_to(crate): path for path in paths}
    return {str(name): path.read_bytes() for name, path in relative.items() if name.parts[0] != "target"}


def files_at_ref(repository: str, ref: str) -> tuple[Files, str]:
    with tempfile.TemporaryDirectory(prefix="datadog-upstream-") as clone:
        git = ("git", "-C", clone)
        subprocess.run(("git", "clone", "--quiet", "--bare", repository, clone), check=True)
        found = subprocess.run(
            (*git, "rev-parse", "--quiet", "--verify", "--end-of-options", f"{ref}^{{commit}}"),
            stdout=subprocess.PIPE, text=True,
        )
        if found.returncode:
            raise SystemExit(f"{repository} has no commit {ref}")
        commit = found.stdout.split()[-1]
        archive = subprocess.run((*git, "archive", commit, CRATE_FOLDER), check=True, stdout=subprocess.PIPE).stdout
    files = {}
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        for member in tar:
            content = tar.extractfile(member)
            if content is not None:
                files[member.name.removeprefix(f"{CRATE_FOLDER}/")] = content.read()
    return files, commit


def rust_signature(lines: list[str], start: int) -> str:
    text = ""
    for line in lines[start:]:
        text += " " + line.strip()
        if re.search(r"[{;]\s*$|\}$", line):
            break
    return re.sub(r"\s+", " ", text).strip().rstrip("{;").strip()


def rust_members(lines: list[str], start: int) -> list[str]:
    members = []
    for line in lines[start + 1 :]:
        if line.startswith("}"):
            break
        member = re.match(r"    (?:pub )?(\w.*?),?$", line)
        if member:
            members.append(member.group(1))
    return members


def rust_api(text: str) -> dict[str, Any]:
    """The public items of a module, without its tests. Methods are named `Type::method`."""
    items: dict[str, Any] = {}
    owner = ""
    lines = text.split("#[cfg(test)]\nmod ")[0].splitlines()
    for number, line in enumerate(lines):
        if line.startswith("}"):
            owner = ""
        if implemented := RUST_IMPL.match(line):
            owner = implemented.group(1)
        found = RUST_ITEM.match(line)
        if not found or (found.group(1) and not owner):
            continue
        kind, name = found.group(2), found.group(3)
        item: dict[str, Any] = {"signature": rust_signature(lines, number)}
        if kind in ("struct", "enum") and line.rstrip().endswith("{"):
            item["members"] = rust_members(lines, number)
        items[f"{owner}::{name}" if found.group(1) else name] = item
    return items


def describe(files: Files) -> dict[str, Any]:
    api, tests = {}, {}
    for name in sorted(files):
        if not name.endswith(".rs"):
            continue
        text = files[name].decode()
        if name.startswith("src/") and (items := rust_api(text)):
            api[name] = items
        for test in RUST_TEST.findall(text):
            tests[f"{name}::{test}"] = {}
    return {
        "files": {name: hashlib.sha256(files[name]).hexdigest() for name in sorted(files)},
        "api": api,
        "tests": tests,
    }


def blood_sources() -> dict[str, str]:
    paths = (path for path in PORT.rglob("*.blood") if ".blood" not in path.relative_to(PORT).parts)
    return {str(path.relative_to(PORT)): path.read_text() for path in sorted(paths)}


def blood_names(sources: dict[str, str]) -> set[str]:
    names = set()
    for text in sources.values():
        namespace = BLOOD_NAMESPACE.search(text)
        if not namespace:
            continue
        names.update(f"{namespace.group(1)}.{name}" for name in BLOOD_ITEM.findall(text))
        for service, body in BLOOD_SERVICE.findall(text):
            names.update(f"{namespace.group(1)}.{service}.{method}" for method in re.findall(r"fn (\w+)", body))
    return names


def blood_tests(sources: dict[str, str]) -> dict[str, str]:
    return {title: path for path, text in sources.items() for title in BLOOD_TEST.findall(text)}


def without_mapping(entry: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in entry.items() if key not in ("blood", "reason")}


def compare(kind: str, old: dict[str, Any], new: dict[str, Any]) -> list[str]:
    changes = [f"{kind} removed: {name}" for name in old if name not in new]
    changes += [f"{kind} added: {name}" for name in new if name not in old]
    for name in old.keys() & new.keys():
        if old[name] != new[name]:
            changes.append(f"{kind} changed: {name}")
            changes += member_changes(old[name], new[name])
    return changes


def member_changes(old: Any, new: Any) -> list[str]:
    if not isinstance(old, dict):
        return []
    before = [old.get("signature", ""), *old.get("members", [])]
    after = [new.get("signature", ""), *new.get("members", [])]
    return [f"    - {line}" for line in before if line not in after] + [
        f"    + {line}" for line in after if line not in before
    ]


def flat_api(description: dict[str, Any]) -> dict[str, Any]:
    return {
        f"{module} {name}": without_mapping(item)
        for module, items in description["api"].items()
        for name, item in items.items()
    }


def drift(snapshot: dict[str, Any], actual: dict[str, Any]) -> list[str]:
    tests = ({name: None for name in side["tests"]} for side in (snapshot, actual))
    return [
        *sorted(compare("file", snapshot["files"], actual["files"])),
        *compare("item", flat_api(snapshot), flat_api(actual)),
        *sorted(compare("test", *tests)),
    ]


def mapping_faults(snapshot: dict[str, Any]) -> list[str]:
    sources = blood_sources()
    names, titles = blood_names(sources), blood_tests(sources)
    faults = []
    entries = [(f"{module} {name}", item) for module, items in snapshot["api"].items() for name, item in items.items()]
    for name, item in entries:
        if "reason" not in item and item.get("blood") not in names:
            faults.append(f"{name}: no Blood definition {item.get('blood')}")
    for test, entry in snapshot["tests"].items():
        title = test.rpartition("::")[2]
        if "reason" in entry:
            if title in titles:
                faults.append(f"{test}: has a reason for not being ported, but {titles[title]} has it")
        elif entry.get("blood") != titles.get(title) or title not in titles:
            faults.append(f"{test}: no Blood test of that name in {entry.get('blood')}")
    return faults


def carry_mapping(old: dict[str, Any], new: dict[str, Any]) -> None:
    """Keeps the decisions of the last snapshot, and finds the tests again by their names."""
    titles = blood_tests(blood_sources())
    for module, items in new["api"].items():
        for name, item in items.items():
            known = old.get("api", {}).get(module, {}).get(name, {})
            item.update({key: known[key] for key in ("blood", "reason") if key in known})
    for test, entry in new["tests"].items():
        title = test.rpartition("::")[2]
        if title in titles:
            entry["blood"] = titles[title]
        elif "reason" in (known := old.get("tests", {}).get(test, {})):
            entry["reason"] = known["reason"]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true", help="report every difference")
    mode.add_argument("--write", action="store_true", help="make the source the version that was ported")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--source", type=Path, help="folder of the crate, or of its repository")
    source.add_argument("--ref", help="commit, tag or branch in the repository")
    parser.add_argument("--repository", help="where to fetch --ref from, when not the recorded address")
    options = parser.parse_args()
    if options.write and not (options.source or options.ref):
        parser.error("--write needs --source or --ref")

    snapshot = {"files": {}, "api": {}, "tests": {}} | json.loads(SNAPSHOT.read_text())
    recorded = snapshot["upstream"]
    commit = None
    if options.source:
        files, label = files_in_folder(options.source.resolve()), "the folder"
    else:
        files, commit = files_at_ref(options.repository or recorded["repository"], options.ref or recorded["commit"])
        label = commit
    actual = describe(files)

    if options.write:
        carry_mapping(snapshot, actual)
        if commit:
            recorded |= {"commit": commit, "uncommitted_changes": False}
        snapshot = {"upstream": recorded, **actual}
        SNAPSHOT.write_text(json.dumps(snapshot, indent=2) + "\n")
        print(f"wrote {SNAPSHOT.name} from {label}")

    changes = drift(snapshot, actual)
    faults = mapping_faults(snapshot)
    print("\n".join([*changes, *faults]) or f"no drift: {label} is what was ported")
    ported = sum("blood" in entry for entry in snapshot["tests"].values())
    print(f"{len(changes)} differences, {len(faults)} mapping faults, {ported} of {len(snapshot['tests'])} tests ported")
    return 1 if changes or faults else 0


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""Select unique scientist codenames for one Codex subagent wave."""

from __future__ import annotations

import argparse
import json
import re
import secrets
import sys
from collections.abc import Collection, Sequence
from pathlib import Path
from urllib.parse import urlsplit

NAMES: tuple[str, ...] = (
    "newton",
    "einstein",
    "maxwell",
    "galileo",
    "planck",
    "bohr",
    "dirac",
    "heisenberg",
    "schrodinger",
    "faraday",
    "rutherford",
    "fermi",
    "feynman",
    "yang",
    "cavendish",
    "lorentz",
    "curie",
    "leibniz",
    "euler",
    "gauss",
    "riemann",
    "tesla",
    "turing",
)


def pick_names(count: int, excluded: Collection[str] = ()) -> list[str]:
    if count <= 0:
        raise ValueError("count must be positive")

    excluded_set = set(excluded)
    available = [name for name in NAMES if name not in excluded_set]
    if count > len(available):
        raise ValueError(f"requested {count} names, but only {len(available)} names available")

    return secrets.SystemRandom().sample(available, count)


PROFILE_FILE = Path(__file__).resolve().parents[1] / "references/scientists.json"


def unique_keys(pairs: list[tuple[str, object]]) -> dict:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate JSON field")
    return result


def is_tag(value: object) -> bool:
    return isinstance(value, str) and re.fullmatch("[a-z][a-z0-9-]*", value) is not None


def _text(entry: dict, key: str) -> bool:
    value = entry.get(key)
    return isinstance(value, str) and bool(value.strip()) and len(value.splitlines()) == 1


def load_profiles(path: Path = PROFILE_FILE) -> dict:
    """Index each supported task tag by the historical work it derives from."""
    data = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique_keys)
    if not isinstance(data, dict) or not data.keys() <= set(NAMES):
        raise ValueError("profiles must be keyed by approved scientist codenames")
    profiles = {}
    for code, entry in data.items():
        if not isinstance(entry, dict) or entry.keys() != {"name", "personality", "work"}:
            raise ValueError(f"invalid profile for {code}")
        if not _text(entry, "name") or not _text(entry, "personality"):
            raise ValueError(f"missing name or working style for {code}")
        if not isinstance(entry["work"], list) or not entry["work"]:
            raise ValueError(f"missing historical work for {code}")
        by_tag = {}
        for work in entry["work"]:
            fields = {"field", "achievement", "source", "method"}
            if not isinstance(work, dict) or work.keys() != fields | {"tags"}:
                raise ValueError(f"invalid historical record for {code}")
            if not all(_text(work, k) for k in fields):
                raise ValueError(f"incomplete historical record for {code}")
            url = urlsplit(work["source"])
            if url.scheme != "https" or not url.hostname or url.username is not None:
                raise ValueError(f"invalid source for {code}")
            tags = work["tags"]
            if not isinstance(tags, list) or not tags or not all(map(is_tag, tags)):
                raise ValueError(f"invalid specialty tags for {code}")
            for tag in tags:
                if tag in by_tag:
                    raise ValueError(f"duplicate specialty for {code}")
                by_tag[tag] = work
        profiles[code] = {"name": entry["name"], "personality": entry["personality"], "specialties": by_tag}
    return profiles


def assign_names(specialties: Sequence[str | None], profiles: dict, excluded: Collection[str] = ()) -> list[str]:
    """Maximize exact specialty matches across the wave, breaking ties randomly."""
    if not specialties:
        return []
    available = len(set(NAMES).difference(excluded))
    if len(specialties) > available:
        raise ValueError(f"requested {len(specialties)} names, but only {available} names available")
    order = pick_names(available, excluded)
    candidates = [
        [name for name in order if tag and tag in profiles.get(name, {}).get("specialties", [])]
        for tag in specialties
    ]
    owner = {}

    def match(task: int, seen: set[str]) -> bool:
        # Move a flexible match if it would take another task's only specialist.
        for name in candidates[task]:
            if name in seen:
                continue
            seen.add(name)
            if name not in owner or match(owner[name], seen):
                owner[name] = task
                return True
        return False

    # Randomize demand as well as supply. Two tasks may share just one specialist.
    task_order = [i for i, options in enumerate(candidates) if options]
    if len(task_order) > 1:
        secrets.SystemRandom().shuffle(task_order)
    for task in task_order:
        match(task, set())
    matched = {task: name for name, task in owner.items()}
    remaining = iter(name for name in order if name not in owner)
    return [matched[i] if i in matched else next(remaining) for i in range(len(specialties))]


def parse_args(arguments: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Select unique scientist codenames for Codex subagents.")
    parser.add_argument("--count", type=int, required=True)
    parser.add_argument(
        "--exclude",
        action="append",
        default=[],
        metavar="NAME",
        help="Reserve a name so it cannot be selected; repeat as needed.",
    )
    return parser.parse_args(arguments)


def main(arguments: Sequence[str] | None = None) -> int:
    args = parse_args(arguments)
    try:
        names = pick_names(args.count, args.exclude)
    except ValueError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2

    print(json.dumps(names, ensure_ascii=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""Select unique scientist codenames for one Codex subagent wave."""

from __future__ import annotations

import argparse
import json
import re
import secrets
import sys
import unicodedata
from collections.abc import Collection, Sequence
from functools import lru_cache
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
    "snow",
    "amdahl",
    "hopper",
    "zeller",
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
    return isinstance(value, str) and bool(value.strip()) and value.splitlines() == [value]


def methods(profiles: dict, topic: str | None = None) -> dict:
    """Index each check once, even if its source work has several specialty tags."""
    result = {}
    for code, profile in profiles.items():
        for work in profile["work"]:
            check = work.get("check")
            if check and (topic is None or topic in work["tags"]):
                result[check["id"]] = {
                    "codename": code,
                    "question": check["question"],
                    "method": work["method"],
                    "evidence": check["evidence"],
                    "challenge": check["challenge"],
                    "source": work["source"],
                }
                for field in ("limit", "complement", "cues", "artifacts", "requires"):
                    if field in check:
                        result[check["id"]][field] = check[field]
    return result


def unique_method(profiles: dict, tag: str) -> str | None:
    """A topic has an unambiguous default only when one work in the full catalog defines it."""
    works = [p["specialties"][tag] for p in profiles.values() if tag in p["specialties"]]
    if len(works) == 1:
        return works[0].get("check", {}).get("id")
    return None


def _validate_check(code: str, check: dict, tags: list[str], all_tags: set[str]) -> str:
    keys = {"id", "question", "evidence", "challenge"}
    if (
        not isinstance(check, dict)
        or not keys <= check.keys() <= keys | {"limit", "complement", "cues", "artifacts", "requires"}
        or not all(_text(check, k) for k in check.keys() - {"cues", "artifacts"})
    ):
        raise ValueError(f"incomplete check for {code}")
    if "cues" in check and not _valid_cues(check["cues"]):
        raise ValueError(f"invalid method cues for {code}")
    if "artifacts" in check and (
        not _valid_cues(check["artifacts"])
        or any("…" in term or term not in check.get("cues", ()) for term in check["artifacts"])
    ):
        raise ValueError(f"artifacts must be literal method cues for {code}")
    if "complement" in check and (
        not is_tag(check["complement"]) or check["complement"] == check["id"]
    ):
        raise ValueError(f"invalid complementary method for {code}")
    if check["id"] not in tags or check["id"] in all_tags:
        raise ValueError(f"check ID must be a unique specialty tag for {code}")
    return check["id"]


def _work_tags(code: str, work: dict) -> list[str]:
    fields = {"field", "achievement", "source", "method"}
    if not isinstance(work, dict) or work.keys() - {"check"} != fields | {"tags"}:
        raise ValueError(f"invalid historical record for {code}")
    if not all(_text(work, k) for k in fields):
        raise ValueError(f"incomplete historical record for {code}")
    url = urlsplit(work["source"])
    if url.scheme != "https" or not url.hostname or url.username is not None:
        raise ValueError(f"invalid source for {code}")
    tags = work["tags"]
    if not isinstance(tags, list) or not tags or not all(map(is_tag, tags)):
        raise ValueError(f"invalid specialty tags for {code}")
    return tags


def load_profiles(path: Path = PROFILE_FILE) -> dict:
    """Index each supported task tag by the historical work it derives from."""
    data = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique_keys)
    if not isinstance(data, dict) or not data.keys() <= set(NAMES):
        raise ValueError("profiles must be keyed by approved scientist codenames")
    profiles = {}
    check_ids = set()
    all_tags = set()
    for code, entry in data.items():
        if not isinstance(entry, dict) or entry.keys() != {"name", "personality", "work"}:
            raise ValueError(f"invalid profile for {code}")
        if not _text(entry, "name") or not _text(entry, "personality"):
            raise ValueError(f"missing name or working style for {code}")
        if not isinstance(entry["work"], list) or not entry["work"]:
            raise ValueError(f"missing historical work for {code}")
        by_tag = {}
        for work in entry["work"]:
            tags = _work_tags(code, work)
            if check_ids.intersection(tags):
                raise ValueError(f"ambiguous check ID for {code}")
            # Historical profiles without a check still support ordinary task dispatch.
            if "check" in work:
                check_ids.add(_validate_check(code, work["check"], tags, all_tags))
            all_tags.update(tags)
            for tag in tags:
                if tag in by_tag:
                    raise ValueError(f"duplicate specialty for {code}")
                by_tag[tag] = work
        profiles[code] = {**entry, "specialties": by_tag}
    return profiles


def _normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).casefold()
    return " ".join(re.sub(r"[-‐‑–—]", " ", text).split())


_EXCLUSION = re.compile(
    r"不(?:要|用|必|做|查|看|谈|改|涉及|考虑|需要|包括|检查|关注|分析)|(?<!是)不是|无[需须]"
    r"|忽略|排除|禁止(?!的)|跳过|暂缓|(?<![分区])别(?:改|看|查|做|分析|处理|检查|讨论|涉及|碰)"
    r"|(?<![a-z])(?:no|not(?!\s+(?:only|applied)\b)|never|without|ignore|skip|avoid|exclude|except|instead of|rather than|don['’]t)(?![a-z])"
)
_RESTART = re.compile(
    r"^(?:而是|但|改为|换成|只|先只|请|改查|改看)"
    r"|^(?:(?:优先|重点|仅|先|再|帮我|下一步|接着|重新|继续|麻烦)\s*)?(?:核对|分析|检查|查看|看看|关注|核实|查一下|验证|评估|确认)"
    r"|^(?:重点|优先|仅)看"
    r"|^(?:but|please|only)\b"
    r"|^(?:(?:instead|then|just|now|next|first)\s+)?"
    r"(?:check|examine|inspect|review|test|analy[sz]e|look at|focus on|investigate|verify|prioriti[sz]e)\b"
)
_LIST_HEADER = re.compile(r":|以下|下列|下面|\b(?:the following|these (?:items|tasks|steps))\b")
_SWITCH = re.compile(r"^(?:而是|但是|改为|换成|只|仅|先只|改查|改看)|^(?:but|instead|only|focus on)\b")
_NARROW = re.compile(
    r"仅限|[只仅](?:想|查|看|需|做|问|列|给|写|改|返回|输出|报告|核对|检查|分析|关注|验证|保留|展示|说明)"
    r"|(?<!read )\bonly\b|\bjust (?:show|list|return|report|explain|check)\b"
)


def narrow_scope(text: str) -> bool:
    """A restricted brief needs tailored guidance before adding a generic checklist."""
    text = _normalize(text)
    return bool(_EXCLUSION.search(text) or _NARROW.search(text.replace("not only", "")))


def _positive_clauses(text: str):
    # A comma might continue a negative list. Restore matching only for a new
    # request or sentence, never on a bare list item.
    text = unicodedata.normalize("NFKC", text).casefold()
    for sentence in re.split(r"[;。!?\n]|\.(?!\d)", text):
        restart = None
        pieces = re.split(
            r",|(?=\b(?:but|without|instead of|rather than)\b|但是|而是)"
            r"|(?<=文件|代码|逻辑|文档)(?=只(?:查|看|分析|检查))",
            sentence,
        )
        for piece in pieces:
            clause = _normalize(piece)
            if not clause or (restart and not restart.match(clause)):
                continue
            if _EXCLUSION.search(clause):
                # A verb may be part of a list of excluded actions. A list
                # needs an explicit change of direction or a new sentence.
                restart = _SWITCH if _LIST_HEADER.search(clause) else _RESTART
                continue
            restart = None
            yield clause


def _valid_cues(cues: object) -> bool:
    if not isinstance(cues, list) or not cues:
        return False
    seen = set()
    for cue in cues:
        if not isinstance(cue, str) or cue.splitlines() != [cue]:
            return False
        parts = tuple(_normalize(part) for part in cue.split("…"))
        if not all(parts) or parts in seen:
            return False
        seen.add(parts)
    return True


@lru_cache(maxsize=512)
def _phrase_pattern(part: str) -> re.Pattern:
    # Chinese text may touch the term. Latin cues must not match inside identifiers.
    phrase = _normalize(part)
    left = r"(?<![a-z0-9_])" if phrase[0].isascii() else ""
    right = r"(?![a-z0-9_])" if phrase[-1].isascii() else ""
    if phrase == "对账":
        right = r"(?![户号])"  # 核对账户 / 核对账号
    return re.compile(left + re.escape(phrase) + right)


def _contains(clause: str, cue: str) -> bool:
    # Search for ordered literal fragments within one clause. A catalog entry
    # cannot supply a regular expression or match across a sentence boundary.
    start = 0
    for part in cue.split("…"):
        match = _phrase_pattern(part).search(clause, start)
        if not match:
            return False
        start = match.end()
    return True


@lru_cache(maxsize=4)
def _cue_index(catalog: tuple) -> dict:
    """Index only catalog data. User text is never cached across plans."""
    index = {}
    for key, cues in catalog:
        for cue in cues:
            prefix = _normalize(cue.split("…", 1)[0])
            index.setdefault(prefix[0], []).append((prefix, key, cue))
    return index


def match_cues(text: str, checks: dict) -> dict[str, list[str]]:
    """Retrieve possible methods using catalog phrases only. Do not echo the input."""
    index = _cue_index(tuple((key, tuple(check.get("cues", ()))) for key, check in checks.items()))
    matches = {}
    for clause in _positive_clauses(text):
        for char in dict.fromkeys(clause):
            for prefix, key, cue in index.get(char, ()):
                if prefix in clause and _contains(clause, cue):
                    hits = matches.setdefault(key, [])
                    if cue not in hits:
                        hits.append(cue)
    return matches


# Only remove a leading article and a familiar presentation modifier.
# References to an existing artifact keep their context and stay ambiguous.
_ARTIFACT_PREFIX = re.compile(
    r"^(?:(?:a|an|the|one)\s+|一[篇张份组页套段个项册则])?"
    r"(?:(?:独立|可执行|可运行|清晰|完整|带注释|简短|简明|双语|精简|可复用)的"
    r"|(?:simple|short|runnable|executable|annotated|concise|standalone|independent|bilingual|complete|brief|clear) )?"
)


def named_artifact(deliverable: str, matches: dict, checks: dict) -> str | None:
    """Resolve a topic vs. product tie only when both fields confirm one artifact."""
    candidates = [key for key, fields in matches.items() if "deliverable" in fields]
    if len(candidates) != 1:
        return None
    key = candidates[0]
    if "objective" not in matches[key]:
        return None
    for other, fields in matches.items():
        if other != key and set(fields.get("objective", ())).intersection(checks[other].get("artifacts", ())):
            return None

    # Requiring the whole output noun protects e.g. "a report citing the
    # regression tests" from being turned into a request to write tests.
    label = _normalize(deliverable).rstrip("。.!? ")
    label = _ARTIFACT_PREFIX.sub("", label, count=1)
    if any(label == _normalize(term) for term in checks[key].get("artifacts", ())):
        return key
    return None


def suggest(text: str, checks: dict) -> dict:
    """Show the primary agent concrete evidence options, never perform a dispatch."""
    if not text.strip():
        raise ValueError("supply a nonempty description")
    matches = match_cues(text, checks)
    restricted = narrow_scope(text)
    candidates = {}
    for key, cues in matches.items():
        if restricted:
            candidates[key] = {"matched_cues": cues, "needs_focus": True}
            continue
        check = checks[key]
        fields = ("question", "requires", "method", "evidence", "challenge", "limit")
        candidates[key] = {"matched_cues": cues, **{field: check[field] for field in fields if field in check}}
        other = check.get("complement")
        if other in checks:
            peer = checks[other]
            candidates[key]["complement"] = {"id": other, "question": peer["question"]}
            if "requires" in peer:
                candidates[key]["complement"]["requires"] = peer["requires"]
    return {"suggested_specialty": next(iter(matches)) if len(matches) == 1 else None, "candidates": candidates}


def extend_matching(task, candidates: dict, owner: dict, blocked: Collection[str] = ()) -> bool:
    """Try adding one task. A failed search leaves all existing matches intact."""
    seen = set(blocked)

    def match(key):
        for name in candidates[key]:
            if name in seen:
                continue
            seen.add(name)
            if name not in owner or match(owner[name]):
                owner[name] = key
                return True
        return False

    return match(task)


def assign_names(
    specialties: Sequence[str | None],
    profiles: dict,
    excluded: Collection[str] = (),
    *,
    upcoming: Collection[str] = (),
    blocked: Collection[str] = (),
    inferred: Collection[int] = (),
) -> list[str]:
    """Maximize matches in order: this wave, ready queue, then blocked work."""
    if not specialties:
        return []
    available = len(set(NAMES).difference(excluded))
    if len(specialties) > available:
        raise ValueError(f"requested {len(specialties)} names, but only {available} names available")
    order = pick_names(available, excluded)

    def options(tag):
        return [name for name in order if tag and tag in profiles.get(name, {}).get("specialties", ())]

    candidates = {i: options(tag) for i, tag in enumerate(specialties)}
    owner = {}
    # Randomize demand as well as supply. Two tasks may share just one specialist.
    task_order = [i for i, options in candidates.items() if options]
    if len(task_order) > 1:
        secrets.SystemRandom().shuffle(task_order)
        # Only break contention between an explicit request and a suggestion.
        # Equal requests retain their randomized order.
        if inferred:
            task_order.sort(key=lambda i: i in inferred)
    for task in task_order:
        extend_matching(task, candidates, owner)

    # Queued work is hypothetical. An augmenting path can change *which*
    # specialist covers a current task, but cannot drop any existing match.
    # Keep enough names free for current tasks that need a generalist.
    spare = available - len(specialties)
    for tier in (upcoming, blocked):
        if not spare or not tier:
            continue
        future = [pool for tag in tier if (pool := options(tag))]
        if len(future) > 1:
            secrets.SystemRandom().shuffle(future)
        for index, pool in enumerate(sorted(future, key=len), start=len(candidates)):
            candidates[index] = pool
            if extend_matching(index, candidates, owner):
                spare -= 1
                if not spare:
                    break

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

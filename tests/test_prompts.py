"""Exercise short descriptions through the same planner and CLI used by the skill."""

from __future__ import annotations

import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import pick_names
import plan_dispatch

PROFILES = pick_names.load_profiles()
METHODS = pick_names.methods(PROFILES)


def task(key, objective, **changes):
    return {
        "id": key,
        "role": "Reviewer",
        "objective": objective,
        "reads": ["fixture.csv"],
        "deliverable": "Report with source locations.",
        "verify": "Reproduce one case from the provided records.",
        **changes,
    }


def plan(*tasks, **state):
    return plan_dispatch.plan_wave({"tasks": list(tasks), "free_slots": 3, "agents": [], **state}, PROFILES)


def job(result, key):
    return next(t for t in result["assignments"] if t["id"] == key)


class RetrievalTests(unittest.TestCase):
    def test_short_requests_by_intended_observation(self):
        examples = {
            "paired-records": "订单有没有漏账？",
            "clock-order": "能根据两台机器的时间戳判断请求先后吗？",
            "independent-estimates": "换两套原始数据独立估算一下",
            "scaling-curve": "If the input size doubles, how long will this run?",
            "rounding-boundary": "怎么结算时总差一分钱",
            "allowed-transitions": "看看从终态是否能跳回处理中",
            "missing-compensation": "失败后有没有释放连接？",
            "observation-gap": "这些日志真的足以证明处理成功吗",
            "differential-replay": "查查旧版和新版返回值有什么不同",
            "edge-trigger": "按钮按住不松会不会重复触发？",
            "tail-cases": "查一下最慢的那批请求",
            "capacity-envelope": "活动当天这几台机器扛得住吗？",
            "symmetry-pair": "把两个参数交换顺序再看一遍",
            "noise-floor": "这次是不是真的变快了？",
            "round-trip": "数据转回来还一样吗",
            "encoding-boundaries": "保存时为什么会吞掉前导零",
            "path-witness": "这个入口能否到达结算页",
            "holdout-forecast": "用过去的数据预测下周的订单量",
            "partition-check": "按天算和按月算的总数为什么不一样？",
            "phase-overlap": "帮忙确认几个定时任务有没有撞在一起",
            "controlled-repeat": "给这个改动补回归用例",
            "isolate-delta": "查查异常集中在哪个版本",
            "interaction-map": "这三个服务之间谁调了谁？",
            "worked-example": "Explain this behavior to callers",
            "risk-audit": "核查这次的故障率用的分母",
            "state-trace": "到底是哪个环节多执行了一次？",
            "blind-comparison": "Can we distinguish the implementations from the responses?",
            "cohort-contrast": "灰度到底带来了多少收益？",
            "serial-bound": "Estimate the parallel speedup with eight workers.",
            "translation-trace": "这个配置项怎么一直没生效？",
            "failure-reduction": "把这堆操作缩减到能触发同一个错误的最小步骤",
        }
        self.assertEqual(examples.keys(), METHODS.keys())
        for expected, prompt in examples.items():
            with self.subTest(prompt=prompt):
                self.assertEqual(pick_names.suggest(prompt, METHODS)["suggested_specialty"], expected)

    def test_catalog_phrases_and_normalization(self):
        for key, entry in METHODS.items():
            for cue in entry["cues"]:
                with self.subTest(cue=cue):
                    self.assertIn(key, pick_names.match_cues(cue.replace("…", " "), METHODS))
        for prompt in ("Ｐ９９ 有多少", "看看p99。", "Review the 99th percentile"):
            self.assertEqual(set(pick_names.match_cues(prompt, METHODS)), {"tail-cases"})
        for prompt in ("Round-trip the value", "ROUND   TRIP", "Round‑trip"):
            self.assertEqual(set(pick_names.match_cues(prompt, METHODS)), {"round-trip"})

    def test_no_guess_from_vague_language_or_unrelated_identifiers(self):
        for prompt in (
            "优化一下这个项目", "看下性能", "看看重试", "核对账户状态", "核对账号",
            "p990", "my_p99_id", "rollbacks", "deploymentP99", "性能测试",
            "解释一下。把结论写给我。", "Explain one issue. Send a report to callers.",
            "给实验组起个名字", "请所有 worker 尽快交付", "同期的记录也要保留",
            "把 Python 编译成二进制", "Show how to set up code generation in CI",
            "Are the control group labels translated correctly?",
        ):
            with self.subTest(prompt=prompt):
                self.assertEqual(pick_names.suggest(prompt, METHODS), {"candidates": {}, "suggested_specialty": None})

    def test_excluded_topics_do_not_become_a_recommendation(self):
        for prompt, expected in (
            ("不要讨论幂等，只做对账", "paired-records"),
            ("先别改文件只查漏单", "paired-records"),
            ("先不看对账，只看重试逻辑", "state-trace"),
            ("不是查故障率，而是看长尾", "tail-cases"),
            ("Review P99 without changing rollback behavior", "tail-cases"),
            ("Skip the rollback, check clock skew", "clock-order"),
            ("讲给新用户听，别分析重试逻辑", "worked-example"),
            ("回归用例暂时不用写，先只核对幂等。", "state-trace"),
            ("不看回归测试、重试逻辑和峰值容量", None),
            ("Don't investigate duplicate charges", None),
        ):
            with self.subTest(prompt=prompt):
                result = pick_names.suggest(prompt, METHODS)
                self.assertEqual(result["suggested_specialty"], expected)
                self.assertEqual(set(result["candidates"]), {expected} if expected else set())
                for option in result["candidates"].values():
                    self.assertNotIn("complement", option)

    def test_ambiguous_preview_retains_alternatives_with_distinct_evidence(self):
        result = pick_names.suggest("对账，对账，还要看重试逻辑", METHODS)
        self.assertIsNone(result["suggested_specialty"])
        self.assertEqual(set(result["candidates"]), {"paired-records", "state-trace"})
        for key, item in result["candidates"].items():
            self.assertEqual(item["complement"]["id"], METHODS[key]["complement"])
            for field in ("question", "method", "evidence", "challenge", "limit"):
                self.assertEqual(item[field], METHODS[key][field])

    def test_negated_lists_preserve_scope_until_a_new_request(self):
        for prompt, expected in (
            ("不要改为对账", set()),
            ("是否改为对账？", {"paired-records"}),
            ("以下都不查：对账，幂等。", set()),
            ("不查幂等，改为对账", {"paired-records"}),
            ("Skip: P99, rollback.", set()),
            ("Skip P99, examine rollback.", {"missing-compensation"}),
            ("Check P99 but not rollback.", {"tail-cases"}),
            ("Check not only P99 but also rollback.", {"tail-cases", "missing-compensation"}),
        ):
            with self.subTest(prompt=prompt):
                self.assertEqual(set(pick_names.match_cues(prompt, METHODS)), expected)

    def test_a_fresh_request_can_follow_an_exclusion_but_a_list_item_cannot(self):
        for prompt, expected in (
            ("先不看对账，重点核实重试逻辑。", {"state-trace"}),
            ("别改代码，优先检查故障率。", {"risk-audit"}),
            ("不查以下项目：检查幂等，分析故障率，查看 P99。", set()),
            ("跳过以下事项：核对时钟偏差，检查重试逻辑，改为只看尾延迟。", {"tail-cases"}),
            ("Ignore the usage guide, then investigate clock skew.", {"clock-order"}),
            ("Skip: inspect rollback, review P99, investigate clock skew.", set()),
            ("Skip these tasks: check P99, verify rollback. Now examine rounding.", {"rounding-boundary"}),
        ):
            with self.subTest(prompt=prompt):
                self.assertEqual(set(pick_names.match_cues(prompt, METHODS)), expected)

    def test_explanation_and_review_have_different_candidate_sets(self):
        question = "重试会不会多扣一次？"
        teaching = "给新人讲清楚为什么重试不会多扣。"
        self.assertEqual(pick_names.suggest(question, METHODS)["suggested_specialty"], "state-trace")
        options = pick_names.suggest(teaching, METHODS)
        self.assertIsNone(options["suggested_specialty"])
        self.assertEqual(set(options["candidates"]), {"state-trace", "worked-example"})
        self.assertEqual(set(pick_names.match_cues("分别分析重试逻辑和故障率", METHODS)), {"state-trace", "risk-audit"})

    def test_scope_limit_suppresses_suggestions_that_would_expand_the_request(self):
        result = pick_names.suggest("只想知道有没有重复扣款，不要查漏单。", METHODS)
        self.assertEqual(result["suggested_specialty"], "paired-records")
        self.assertEqual(result["candidates"]["paired-records"], {"matched_cues": ["重复扣款"], "needs_focus": True})

    def test_partial_catalog_and_literal_cues(self):
        single = {"state-trace": {**METHODS["state-trace"], "cues": ["a+b…c"]}}
        self.assertFalse(pick_names.match_cues("aaab to c", single))
        self.assertFalse(pick_names.match_cues("c then a+b", single))
        result = pick_names.suggest("a+b then c", single)
        self.assertNotIn("complement", result["candidates"]["state-trace"])
        self.assertFalse(pick_names.match_cues("anything", {"old": {}}))

    def test_method_preview_compares_evidence_requirements_before_selecting_a_check(self):
        for key, check in METHODS.items():
            with self.subTest(method=key):
                self.assertTrue(check["requires"].strip())
                self.assertNotEqual(check["requires"], check["evidence"])
                sample = check["cues"][0].replace("…", " ")
                details = pick_names.suggest(sample, METHODS)["candidates"][key]
                self.assertEqual(details["requires"], check["requires"])
                self.assertEqual(details["complement"]["requires"], METHODS[check["complement"]]["requires"])

    def test_declared_artifacts_must_be_literal_known_cues(self):
        profile = json.loads(pick_names.PROFILE_FILE.read_text(encoding="utf-8"))["newton"]
        check = profile["work"][0]["check"]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, "profiles.json")
            for artifacts in ([], "对账", ["new phrase"], [check["cues"][0]] * 2, ["每个…入账"]):
                with self.subTest(artifacts=artifacts), self.assertRaisesRegex(ValueError, "artifacts"):
                    check["artifacts"] = artifacts
                    path.write_text(json.dumps({"newton": profile}), encoding="utf-8")
                    pick_names.load_profiles(path)

    def test_a_negative_observation_is_not_an_exclusion(self):
        description = "Why was this config not applied?"
        self.assertEqual(pick_names.suggest(description, METHODS)["suggested_specialty"], "translation-trace")
        for prompt in ("Do not inspect the effective configuration.", "Skip config not applied warnings."):
            self.assertEqual(pick_names.suggest(prompt, METHODS)["candidates"], {})

    def test_bad_cues_fail_during_profile_loading(self):
        profile = json.loads(pick_names.PROFILE_FILE.read_text(encoding="utf-8"))["newton"]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, "profiles.json")
            for cues in ([], None, "one", [1], ["   "], ["-"], ["a…"], ["one\ntwo"], ["roll-back", "ROLL BACK"]):
                with self.subTest(cues=cues), self.assertRaisesRegex(ValueError, "cues"):
                    profile["work"][0]["check"]["cues"] = cues
                    path.write_text(json.dumps({"newton": profile}), encoding="utf-8")
                    pick_names.load_profiles(path)


class PromptPlanningTests(unittest.TestCase):
    def test_topic_can_have_different_deliverables(self):
        result = plan(
            task("guide", "给新人讲清楚重试逻辑", deliverable="一页快速入门"),
            task("cases", "给重试逻辑补回归用例", deliverable="一套回归测试"),
            task("trace", "定位重试逻辑中的问题", deliverable="状态轨迹"),
        )
        for key, method in (("guide", "worked-example"), ("cases", "controlled-repeat"), ("trace", "state-trace")):
            item = job(result, key)
            self.assertEqual(item["matched_specialty"], method)
            self.assertEqual(item["spawn_agent"]["task_name"], METHODS[method]["codename"])
            self.assertIn(METHODS[method]["requires"], item["spawn_agent"]["message"])
        hint = result["specialty_hints"]["guide"]
        self.assertEqual(hint["selected_by"], "named_artifact")
        self.assertEqual(set(hint["candidates"]), {"state-trace", "worked-example"})
        self.assertNotIn(METHODS["state-trace"]["method"], job(result, "guide")["spawn_agent"]["message"])

    def test_a_simple_modifier_does_not_hide_the_requested_artifact(self):
        for objective, output, expected in (
            ("为幂等补回归用例", "一套可执行的回归测试", "controlled-repeat"),
            ("给新人介绍对账", "一份简明的使用说明", "worked-example"),
            ("Create a call graph for the rollback", "An annotated call graph", "interaction-map"),
            ("Check rollback with a regression test", "A report citing a simple regression test", None),
            ("检查已有的时序图与重试逻辑", "引用现有时序图", None),
        ):
            with self.subTest(objective=objective, output=output):
                result = plan(task("inspect", objective, deliverable=output), task("y", "检查"))
                hint = result["specialty_hints"]["inspect"]
                self.assertEqual(hint["suggested_specialty"], expected)
                self.assertEqual(job(result, "inspect")["matched_specialty"], expected)

    def test_mentioning_an_artifact_is_not_requesting_it(self):
        for objective, output in (
            ("检查重试逻辑有没有影响之前的回归测试", "差异报告，附上旧回归测试"),
            ("Check the rollback against our regression tests", "A report citing the regression tests."),
            ("给新人讲清楚重试逻辑", "一篇关于重试逻辑的短文"),
            ("给重试逻辑补回归测试和调用说明", "一份调用说明"),
            ("检查重试逻辑", "一份调用说明"),
        ):
            with self.subTest(objective=objective):
                result = plan(task("x", objective, deliverable=output), task("y", "检查"))
                self.assertIsNone(result["specialty_hints"]["x"]["suggested_specialty"])
                self.assertIsNone(job(result, "x")["matched_specialty"])

    def test_specialists_remain_available_after_a_long_session(self):
        specialist = {"rollout": "snow", "workers": "amdahl", "setting": "hopper", "reproducer": "zeller"}
        example = json.loads((ROOT / "references/example-release.json").read_text(encoding="utf-8"))
        self.assertTrue(all("specialty" not in item for item in example["tasks"]))
        self.assertEqual({item["id"] for item in example["tasks"]}, set(specialist))
        example["agents"] = ["/root/" + name for name in pick_names.NAMES if name not in specialist.values()]
        result = plan_dispatch.plan_wave(example, PROFILES)
        self.assertEqual(len(result["assignments"]), 4)
        for item in example["tasks"]:
            name = specialist[item["id"]]
            selected = job(result, item["id"])
            self.assertEqual(selected["matched_specialty"], PROFILES[name]["work"][0]["check"]["id"])
            self.assertEqual(selected["basis"]["source"], PROFILES[name]["work"][0]["source"])
            self.assertEqual(selected["spawn_agent"]["task_name"], name)
            message = selected["spawn_agent"]["message"]
            self.assertIn("Read-only", message)
            for other in example["tasks"]:
                self.assertEqual(other["scope"] in message, item["id"] == other["id"])

    def test_untagged_example_assigns_three_distinct_methods_without_mutating_input(self):
        snapshot = json.loads((ROOT / "references/example-plan.json").read_text(encoding="utf-8"))
        self.assertTrue(all("specialty" not in t for t in snapshot["tasks"]))
        snapshot["free_slots"] = 3
        original = copy.deepcopy(snapshot)
        result = plan_dispatch.plan_wave(snapshot, PROFILES)
        self.assertEqual(snapshot, original)
        for key, method, name in (
            ("engine", "state-trace", "turing"),
            ("cases", "controlled-repeat", "curie"),
            ("guide", "worked-example", "feynman"),
        ):
            assignment = job(result, key)
            self.assertEqual(assignment["matched_specialty"], method)
            self.assertEqual(assignment["spawn_agent"]["task_name"], name)
            self.assertEqual(set(assignment["spawn_agent"]), {"task_name", "message"})
            self.assertEqual(assignment["basis"]["source"], METHODS[method]["source"])
            self.assertEqual(result["specialty_hints"][key]["suggested_specialty"], method)
        self.assertEqual(result["deferred"]["integration"]["reason"], "dependencies")
        cases = job(result, "cases")["spawn_agent"]["message"]
        self.assertIn(snapshot["tasks"][1]["focus"]["method"], cases)
        self.assertNotIn(METHODS["controlled-repeat"]["method"], cases)

    def test_competing_signals_do_not_silently_select_one(self):
        result = plan(task("audit", "查重复入账", deliverable="重试状态轨迹"), task("other", "看一下"))
        hint = result["specialty_hints"]["audit"]
        self.assertIsNone(hint["suggested_specialty"])
        self.assertIn("objective", hint["candidates"]["paired-records"])
        self.assertIn("deliverable", hint["candidates"]["state-trace"])
        self.assertIsNone(job(result, "audit")["matched_specialty"])
        self.assertIsNone(job(result, "audit")["basis"])
        self.assertNotIn("Working style", job(result, "audit")["spawn_agent"]["message"])

    def test_duplicate_briefs_are_visible_before_launch_and_can_be_replanned(self):
        one = task("first", "核对记录")
        two = task("second", "核对记录", role="独立审核员", reads=["./fixture.csv"])
        initial = plan(one, two)
        self.assertEqual(initial["warnings"], [{"code": "repeated_read_only_task", "tasks": ["first", "second"]}])
        self.assertEqual(len(initial["assignments"]), 2)
        self.assertEqual(len(initial["reserved"]), 2)
        refined = dict(two, focus={"challenge": "检查合计相同但个体相互抵消的反例。"})
        next_plan = plan(one, refined, reserved=initial["reserved"], task_state=initial["task_state"],
                         unsent=["first", "second"])
        self.assertNotIn("warnings", next_plan)
        self.assertIn(refined["focus"]["challenge"], job(next_plan, "second")["spawn_agent"]["message"])

    def test_shared_input_does_not_imply_duplicate_work(self):
        one = task("first", "核对记录")
        for changes in (
            {"verify": "排查晚到记录。"}, {"scope": "第二批数据"}, {"constraints": "仅限晚班。"},
            {"deliverable": "按天汇总表"}, {"writes": ["result.txt"]}, {"specialty": "paired-records"},
        ):
            with self.subTest(changes=changes):
                result = plan(one, task("second", "核对记录", **changes))
                self.assertNotIn("warnings", result)

    def test_ignore_paths_constraints_role_verification_and_unrelated_work(self):
        result = plan(
            task("unrelated", "Look here", reads=["P99"], role="对账", verify="参考回归测试", scope="幂等"),
            task("main", "看看", needs=["first"], constraints="不要写入门教程"),
            task("first", "Read"),
            constraints="Review only. No rollback.",
            verified={"first": "历史结果提到漏账"},
        )
        self.assertNotIn("specialty_hints", result)
        for assignment in result["assignments"]:
            self.assertIsNone(assignment["matched_specialty"])

    def test_explicit_input_wins_including_null_and_unknown_tags(self):
        result = plan(
            task("enforced", "逐笔对账", specialty="state-machines"),
            task("neutral", "看下幂等", specialty=None),
            task("unknown", "重复入账", specialty="custom"),
        )
        self.assertNotIn("specialty_hints", result)
        self.assertEqual(job(result, "enforced")["matched_specialty"], "state-machines")
        for key in ("neutral", "unknown"):
            self.assertIsNone(job(result, key)["basis"])
            self.assertNotIn("Suggested method", job(result, key)["spawn_agent"]["message"])

    def test_explicit_specialty_wins_equal_contention_even_after_shuffle(self):
        explicit = task("explicit", "核实条件", specialty="state-machines")
        automatic = task("auto", "查幂等")
        with patch.object(pick_names.secrets, "SystemRandom") as rand:
            rand.return_value.sample.side_effect = lambda names, count: names[:count]
            for reverse in (True, False):
                rand.return_value.shuffle.side_effect = (lambda seq: seq.reverse()) if reverse else None
                for slots in (1, 2):
                    for pair in ((explicit, automatic), (automatic, explicit)):
                        result = plan(*pair, free_slots=slots)
                        self.assertEqual(job(result, "explicit")["spawn_agent"]["task_name"], "turing")
                        if slots == 2:
                            replacement = job(result, "auto")
                            self.assertIsNone(replacement["basis"])
                            self.assertIn(METHODS["state-trace"]["method"], replacement["spawn_agent"]["message"])

    def test_excluded_method_cannot_take_a_slot_or_reach_a_replacement(self):
        first = task("a", "核对接口返回码是否一致")
        second = task("b", "不用看这两个指标：P95，P99。只核对状态码。")
        result = plan(first, second, free_slots=1)
        self.assertEqual(result["assignments"][0]["id"], "a")
        self.assertNotIn("specialty_hints", result)
        result = plan(first, second, agents=["/root/rutherford"])
        self.assertNotIn(METHODS["tail-cases"]["evidence"], job(result, "b")["spawn_agent"]["message"])

    def test_narrow_request_keeps_expert_but_requires_contextual_guidance(self):
        target = task("x", "只想知道有没有重复扣款，不要查漏单。")
        other = task("y", "看一下")
        for agents in ([], ["/root/newton"]):
            result = plan(target, other, agents=agents)
            self.assertTrue(result["specialty_hints"]["x"]["needs_focus"])
            self.assertEqual(job(result, "x")["matched_specialty"], None if agents else "paired-records")
            self.assertNotIn(METHODS["paired-records"]["evidence"], job(result, "x")["spawn_agent"]["message"])
            focus = {"evidence": "只列同一订单下不同的扣款流水号。"}
            result = plan(dict(target, focus=focus), other, agents=agents)
            self.assertNotIn("needs_focus", result["specialty_hints"]["x"])
            message = job(result, "x")["spawn_agent"]["message"]
            self.assertIn(focus["evidence"], message)
            self.assertNotIn(METHODS["paired-records"]["challenge"], message)

    def test_explicit_specialist_cannot_expand_a_limited_scope(self):
        for field in ("objective", "scope", "constraints", "verify", "deliverable", "shared"):
            with self.subTest(field=field):
                prompt = "只检查重复扣款，不查漏单。"
                target = task("x", "检查流水", specialty="paired-records")
                if field != "shared":
                    target[field] = prompt
                result = plan(target, task("other", "看看"), constraints=prompt if field == "shared" else "")
                self.assertEqual(result["specialty_hints"]["x"], {"needs_focus": True})
                self.assertEqual(job(result, "x")["matched_specialty"], "paired-records")
                message = job(result, "x")["spawn_agent"]["message"]
                self.assertIn(prompt, message)
                self.assertNotIn(METHODS["paired-records"]["evidence"], message)

    def test_replacement_keeps_only_the_requested_focus_without_claiming_identity(self):
        focus = {"question": "是否每笔都有提交？", "challenge": "两行是否其实是同一流水？"}
        result = plan(task("x", "找出漏账", focus=focus), task("y", "看看"), agents=["/root/newton"])
        replacement = job(result, "x")
        self.assertIsNone(replacement["basis"])
        self.assertIsNone(replacement["matched_specialty"])
        self.assertNotEqual(replacement["spawn_agent"]["task_name"], "newton")
        message = replacement["spawn_agent"]["message"]
        for field, value in focus.items():
            self.assertEqual(message.count(value), 1)
            self.assertNotIn(METHODS["paired-records"][field], message)
            self.assertNotIn(value, job(result, "y")["spawn_agent"]["message"])
        for field in ("method", "evidence"):
            self.assertNotIn(METHODS["paired-records"][field], message)
        self.assertIn("Read-only", message)
        self.assertNotIn("Working style", message)

    def test_replacement_keeps_a_specific_method_without_tailoring(self):
        for overrides in ({}, {"specialty": "paired-records"}):
            result = plan(task("x", "找出漏账", **overrides), task("y", "看看"), agents=["/root/newton"])
            replacement = job(result, "x")
            self.assertIsNone(replacement["basis"])
            for field in ("method", "evidence", "challenge", "limit"):
                self.assertIn(METHODS["paired-records"][field], replacement["spawn_agent"]["message"])

    def test_unavailable_experts_preserve_only_unambiguous_methods_across_the_catalog(self):
        tags = {tag for profile in PROFILES.values() for tag in profile["specialties"]}
        for tag in tags:
            with self.subTest(tag=tag):
                specialists = [name for name, data in PROFILES.items() if tag in data["specialties"]]
                result = plan(
                    task("x", "核查材料", specialty=tag),
                    agents=["/root/" + code for code in specialists], delegate_single=True,
                )
                replacement = job(result, "x")
                payload = replacement["spawn_agent"]
                self.assertNotIn(payload["task_name"], specialists)
                self.assertIsNone(replacement["basis"])
                self.assertIsNone(replacement["matched_specialty"])
                self.assertNotIn("Working style", payload["message"])
                if len(specialists) > 1:
                    self.assertNotIn("fallback_method", replacement)
                    self.assertNotIn("Suggested method", payload["message"])
                    continue
                owner = specialists[0]
                work = PROFILES[owner]["specialties"][tag]
                self.assertEqual(
                    replacement["fallback_method"],
                    {"id": work["check"]["id"], "origin": owner, "source": work["source"]},
                )
                self.assertIn(work["method"], payload["message"])
                self.assertNotIn(work["source"], payload["message"])

    def test_unavailable_expert_never_expands_a_custom_or_restricted_brief(self):
        for extra in (
            {"constraints": "只列证据"}, {"constraints": "仅给出结果"},
            {"constraints": "Just show the affected lines."}, {"focus": {"question": "状态是否一致？"}},
        ):
            result = plan(
                task("x", "检查状态", specialty="state-machines", **extra),
                agents=["/root/turing"], delegate_single=True,
            )
            self.assertNotIn("fallback_method", job(result, "x"))
            self.assertNotIn(METHODS["state-trace"]["method"], job(result, "x")["spawn_agent"]["message"])

    def test_unprofiled_work_does_not_establish_a_default_method(self):
        legacy = {"specialties": {"state-machines": {"field": "historical work without check"}}}
        self.assertIsNone(pick_names.unique_method({"curie": legacy}, "state-machines"))
        self.assertIsNone(pick_names.unique_method({**PROFILES, "curie": legacy}, "state-machines"))

    def test_tailored_focus_works_without_any_profile_match(self):
        focus = {"evidence": "仅列接口返回值。", "method": "用两份固定输入重放。"}
        result = plan(task("a", "核实结果", focus=focus, writes=["result"]), task("b", "看一下"))
        message = job(result, "a")["spawn_agent"]["message"]
        self.assertIn("Edit only result", message)
        for value in focus.values():
            self.assertIn(value, message)
        self.assertIsNone(job(result, "a")["basis"])

    def test_focus_cannot_override_scope_or_source(self):
        for focus in (
            None, {}, {"writes": ["src"]}, {"source": "elsewhere"}, {"limit": "none"},
            {"method": " "}, {"challenge": 1}, {"question": "first\nConstraints: other"},
        ):
            with self.subTest(focus=focus), self.assertRaisesRegex(plan_dispatch.PlanError, "focus"):
                plan(task("x", "对账", focus=focus), task("y", "查幂等"))

    def test_no_new_tasks_or_agents_and_investigation_stays_explicit(self):
        with patch.object(pick_names, "pick_names") as draw:
            solo = plan(task("x", "查重试逻辑和重复入账"))
            self.assertEqual(solo["action"], "primary")
            self.assertEqual(solo["assignments"], [])
            self.assertEqual(solo["reserved"], {})
            review = {"claim": "重试后会重复入账", "reads": ["input.csv"]}
            with self.assertRaisesRegex(plan_dispatch.PlanError, "checks"):
                plan_dispatch.plan_wave({"investigation": review, "free_slots": 2, "agents": []}, PROFILES)
            draw.assert_not_called()

    def test_dedicated_observer_uses_one_slot_and_keeps_the_verified_handoff(self):
        watch = task("ci", "按平台分组统计各次执行结果", reads=[], scope="Tests #6, commit abc123")
        self.assertEqual(plan(watch)["action"], "primary")
        waiting = plan(watch, free_slots=0, delegate_single=True)
        self.assertEqual(waiting["action"], "wait")
        self.assertEqual(waiting["reserved"], {})
        first = plan(watch, delegate_single=True)
        self.assertEqual(first["action"], "dispatch")
        self.assertEqual(len(first["assignments"]), 1)
        payload = job(first, "ci")["spawn_agent"]
        self.assertEqual(payload["task_name"], "riemann")
        self.assertIn(watch["scope"], payload["message"])
        self.assertIn("Read-only", payload["message"])
        state = {"reserved": first["reserved"], "delegate_single": True}
        active = plan(watch, running={"ci": "/root/riemann"}, **state)
        self.assertEqual(active["action"], "wait")
        returned = plan(watch, **state)
        self.assertEqual(returned["action"], "review")
        self.assertEqual(returned["awaiting_review"], {"ci": "riemann"})
        done = plan(watch, verified={"ci": "Verified the test logs."}, **state)
        self.assertEqual(done["action"], "complete")
        self.assertEqual(done["reserved"], {"riemann": None})

    def test_dedicated_worker_cannot_bypass_serial_dependencies_or_investigation(self):
        with self.assertRaisesRegex(plan_dispatch.PlanError, "delegate_single"):
            plan(task("a", "A"), task("b", "B", needs=["a"]), delegate_single=True)
        for value in (None, 1, "true"):
            with self.assertRaisesRegex(plan_dispatch.PlanError, "delegate_single"):
                plan(task("a", "A"), delegate_single=value)
        review = json.loads((ROOT / "references/example-investigation.json").read_text(encoding="utf-8"))
        with self.assertRaisesRegex(plan_dispatch.PlanError, "delegate_single"):
            plan_dispatch.plan_wave(dict(review, delegate_single=True), PROFILES)

    def test_inferred_method_preserves_queued_expert_and_reservations(self):
        jobs = [task("a", "重试逻辑"), task("b", "尾延迟"), task("c", "故障率")]
        first = plan(*jobs, free_slots=2)
        self.assertEqual(set(first["reserved"]), {"turing", "rutherford"})
        self.assertEqual(first["deferred"], {"c": {"reason": "capacity"}})
        second = plan(*jobs, free_slots=1, reserved=first["reserved"])
        self.assertEqual(job(second, "c")["spawn_agent"]["task_name"], "feynman")
        self.assertEqual(set(second["awaiting_review"]), {"a", "b"})


class SuggestCliTests(unittest.TestCase):
    def invoke(self, *args, data=b""):
        return subprocess.run(
            [sys.executable, "-I", str(ROOT / "scripts/plan_dispatch.py"), "--suggest", *args],
            cwd=ROOT.parent, input=data, capture_output=True, check=False, timeout=10,
        )

    def test_utf8_preview_never_echoes_raw_input_or_emits_spawns(self):
        prompt = "保密占位符，查查这版真的变快了吗"
        result = self.invoke("-", data=prompt.encode("utf-8-sig"))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, self.invoke(prompt).stdout)
        self.assertNotIn("保密占位符", result.stdout.decode("utf-8"))
        self.assertEqual(json.loads(result.stdout)["suggested_specialty"], "noise-floor")
        for field in (b"spawn_agent", b"task_name", b"reserved", b"assignments"):
            self.assertNotIn(field, result.stdout)

    def test_invalid_preview_and_conflicting_cli_modes_fail_cleanly(self):
        for result in (self.invoke("-", data=b"\xff"), self.invoke("   "), self.invoke("test", "--catalog")):
            self.assertEqual(result.returncode, 2)
            self.assertFalse(result.stdout)
            self.assertNotIn(b"Traceback", result.stderr)


if __name__ == "__main__":
    unittest.main()

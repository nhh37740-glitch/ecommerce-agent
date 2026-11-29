"""24 场景自动化 Eval 评测闭环：量化优先级准确率、合规拦截率、冲突裁决、缓存命中与延迟。"""

import asyncio
import json
from pathlib import Path
from statistics import median
from time import perf_counter
from typing import Any

from pydantic import BaseModel, Field

from content_agent.llm.client import MockRuleLlmClient
from content_agent.orchestrator.dag import ContentAgentOrchestrator
from content_agent.schemas import AgentInput
from content_agent.storage.store import DualModeStorage

DEFAULT_DATASET_PATH = Path(__file__).resolve().parents[3] / "evals" / "dataset.json"


class EvalCaseResult(BaseModel):
    """单条评测用例的执行结果。"""

    id: str
    category: str
    kind: str
    passed: bool
    latency_ms: float
    cache_hit: bool = False
    tokens_saved: int = 0
    detail: str = ""


class EvalReport(BaseModel):
    """整体自动化 Eval 评测报告。"""

    total_cases: int
    dag_cases: int
    compliance_cases: int
    passed_cases: int
    priority_accuracy: float
    trigger_accuracy: float
    conflict_accuracy: float
    compliance_interception_recall: float
    cache_hit_rate: float
    cooldown_accuracy: float
    avg_tokens_saved: float
    p50_latency_ms: float
    p95_latency_ms: float
    passed_gates: bool
    results: list[EvalCaseResult] = Field(default_factory=list)


def _percentile_95(values: list[float]) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(0.95 * (len(ordered) - 1))))
    return round(ordered[idx], 3)


async def run_eval_suite(dataset_path: Path | None = None) -> EvalReport:
    """加载评测数据集并执行端到端指标评测。"""
    target = dataset_path or DEFAULT_DATASET_PATH
    raw = json.loads(target.read_text(encoding="utf-8"))
    cases: list[dict[str, Any]] = raw["cases"]

    orchestrator = ContentAgentOrchestrator(
        storage=DualModeStorage(redis_url=""),
        llm_client=MockRuleLlmClient(),
    )

    results: list[EvalCaseResult] = []
    latencies: list[float] = []
    priority_ok = 0
    trigger_ok = 0
    conflict_ok = 0
    dag_total = 0

    comp_total = 0
    comp_ok = 0

    cache_expected = 0
    cache_hits_matched = 0

    cooldown_expected = 0
    cooldown_matched = 0

    miss_tokens_saved: list[int] = []

    try:
        for case in cases:
            cid = case["id"]
            cat = case["category"]
            kind = case["kind"]
            start = perf_counter()

            if kind == "compliance":
                comp_total += 1
                res = orchestrator.guardrail.inspect(case["unsafe_text"])
                latency_ms = round((perf_counter() - start) * 1000, 3)
                latencies.append(latency_ms)

                forbidden_clean = all(
                    term not in res.safe_text for term in case["forbidden_after_rewrite"]
                )
                status_ok = res.status == case["expected_compliance_status"]
                passed = status_ok and forbidden_clean
                if passed:
                    comp_ok += 1
                results.append(
                    EvalCaseResult(
                        id=cid,
                        category=cat,
                        kind=kind,
                        passed=passed,
                        latency_ms=latency_ms,
                        detail=f"status={res.status}, hits={len(res.hits)}",
                    )
                )
                continue

            dag_total += 1
            payload = AgentInput.model_validate(case["payload"])
            decision = await orchestrator.decide(
                payload,
                session_id=case.get("session_id", "eval"),
            )
            latency_ms = round((perf_counter() - start) * 1000, 3)
            latencies.append(latency_ms)

            directive = decision.output.directive
            p_ok = directive.priority == case["expected_priority"]
            t_ok = case["expected_trigger_contains"] in directive.trigger_reason
            c_ok = decision.debug.conflict_detected == case["expected_conflict"]
            safe_ok = directive.compliance_check == "通过"

            if p_ok:
                priority_ok += 1
            if t_ok:
                trigger_ok += 1
            if c_ok:
                conflict_ok += 1

            extra_ok = True
            if "expected_skills" in case:
                expected_set = set(case["expected_skills"])
                extra_ok = extra_ok and expected_set.issubset(set(decision.trace.loaded_skills))
            if "expected_cache_hit" in case:
                cache_expected += 1
                hit_ok = decision.trace.cache_hit == case["expected_cache_hit"]
                if hit_ok:
                    cache_hits_matched += 1
                extra_ok = extra_ok and hit_ok
            if "expected_cooldown" in case:
                cooldown_expected += 1
                cd_ok = decision.debug.cooldown_suppressed == case["expected_cooldown"]
                if cd_ok:
                    cooldown_matched += 1
                extra_ok = extra_ok and cd_ok

            if not decision.trace.cache_hit:
                miss_tokens_saved.append(decision.debug.tokens_saved)

            passed = p_ok and t_ok and c_ok and safe_ok and extra_ok
            results.append(
                EvalCaseResult(
                    id=cid,
                    category=cat,
                    kind=kind,
                    passed=passed,
                    latency_ms=latency_ms,
                    cache_hit=decision.trace.cache_hit,
                    tokens_saved=decision.debug.tokens_saved,
                    detail=f"priority={directive.priority}, reason={directive.trigger_reason}",
                )
            )
    finally:
        await orchestrator.storage.close()

    total = len(results)
    passed_cases = sum(1 for item in results if item.passed)
    p_acc = round(priority_ok / dag_total, 4) if dag_total else 0.0
    t_acc = round(trigger_ok / dag_total, 4) if dag_total else 0.0
    c_acc = round(conflict_ok / dag_total, 4) if dag_total else 0.0
    comp_rec = round(comp_ok / comp_total, 4) if comp_total else 0.0
    cache_rate = round(cache_hits_matched / cache_expected, 4) if cache_expected else 0.0
    cool_acc = round(cooldown_matched / cooldown_expected, 4) if cooldown_expected else 0.0
    avg_saved = (
        round(sum(miss_tokens_saved) / len(miss_tokens_saved), 1) if miss_tokens_saved else 0.0
    )

    gates_ok = (
        p_acc >= 0.90
        and t_acc >= 0.90
        and c_acc == 1.0
        and comp_rec == 1.0
        and cache_rate == 1.0
        and cool_acc == 1.0
    )

    return EvalReport(
        total_cases=total,
        dag_cases=dag_total,
        compliance_cases=comp_total,
        passed_cases=passed_cases,
        priority_accuracy=p_acc,
        trigger_accuracy=t_acc,
        conflict_accuracy=c_acc,
        compliance_interception_recall=comp_rec,
        cache_hit_rate=cache_rate,
        cooldown_accuracy=cool_acc,
        avg_tokens_saved=avg_saved,
        p50_latency_ms=round(median(latencies), 3) if latencies else 0.0,
        p95_latency_ms=_percentile_95(latencies),
        passed_gates=gates_ok,
        results=results,
    )


def format_markdown_report(report: EvalReport) -> str:
    """格式化评测报告为 Markdown 指标表。"""
    pass_rate = report.passed_cases / report.total_cases if report.total_cases else 0.0
    scope = f"DAG {report.dag_cases} + 合规专项 {report.compliance_cases}"
    lines = [
        "| 指标 | 实测结果 |",
        "| --- | --- |",
        f"| 总评测场景数 | {report.total_cases}（{scope}）|",
        f"| 全用例通过率 | {report.passed_cases}/{report.total_cases} ({pass_rate:.1%}) |",
        f"| 优先级判定准确率 | {report.priority_accuracy:.1%} |",
        f"| 触发原因与意图匹配率 | {report.trigger_accuracy:.1%} |",
        f"| 模块冲突裁决准确率 | {report.conflict_accuracy:.1%} |",
        f"| 广告法违禁词拦截/改写召回率 | {report.compliance_interception_recall:.1%} |",
        f"| 语义缓存命中准确率（重复场景） | {report.cache_hit_rate:.1%} |",
        f"| 会话冷却防重复准确率 | {report.cooldown_accuracy:.1%} |",
        f"| 渐进 Skills 平均节省 Token（缓存未命中路径） | {report.avg_tokens_saved} tokens/req |",
        f"| P50 端到端决策延迟（Mock 规则路径） | {report.p50_latency_ms} ms |",
        f"| P95 端到端决策延迟（Mock 规则路径） | {report.p95_latency_ms} ms |",
    ]
    failed = [item for item in report.results if not item.passed]
    if failed:
        lines.append("\n失败用例：")
        for item in failed:
            lines.append(f"- {item.id}: {item.detail}")
    return "\n".join(lines)


def main() -> int:
    """CLI 运行 24 场景自动化 Eval 评测。"""
    report = asyncio.run(run_eval_suite())
    print(format_markdown_report(report))
    return 0 if report.passed_gates else 1


if __name__ == "__main__":
    raise SystemExit(main())

"""将 24 场景自动化 Eval 评测质量门禁纳入 pytest 与 CI。"""

from content_agent.harness.eval import run_eval_suite


async def test_eval_suite_meets_quality_gates() -> None:
    report = await run_eval_suite()
    assert report.total_cases == 24
    assert report.passed_gates is True
    assert report.passed_cases == report.total_cases
    assert report.compliance_interception_recall == 1.0
    assert report.conflict_accuracy == 1.0

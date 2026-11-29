"""ContentAgent 命令行交互与场景演示工具。"""

import argparse
import asyncio
import json
import sys
from pathlib import Path

from content_agent.orchestrator.dag import ContentAgentOrchestrator
from content_agent.scenarios import DEMO_SCENARIOS, get_scenario_by_id
from content_agent.schemas import AgentInput


async def _run_demo(
    *,
    scenario_id: str,
    input_file: Path | None,
    session_id: str,
) -> int:
    if input_file is not None:
        raw = json.loads(input_file.read_text(encoding="utf-8"))
        payload = AgentInput.model_validate(raw)
        title = f"自定义输入文件 ({input_file.name})"
    else:
        scenario = get_scenario_by_id(scenario_id)
        if scenario is None:
            print(f"未知场景 ID: {scenario_id}", file=sys.stderr)
            return 2
        payload = scenario.payload
        title = scenario.name

    orchestrator = ContentAgentOrchestrator()
    try:
        result = await orchestrator.decide(payload, session_id=session_id)
    finally:
        await orchestrator.storage.close()

    print(f"=== ContentAgent 演示: {title} ===")
    print(json.dumps(result.output.model_dump(by_alias=True), ensure_ascii=False, indent=2))
    print(
        f"\n[Trace] run_id={result.trace.run_id} | "
        f"llm={result.debug.llm_provider}:{result.debug.llm_model} | "
        f"fallback={result.debug.llm_fallback_used} | "
        f"cache_hit={result.trace.cache_hit} | "
        f"skills={result.trace.loaded_skills} | tokens_saved={result.debug.tokens_saved} | "
        f"conflict={result.debug.conflict_detected}"
    )
    for span in result.trace.spans:
        print(f"  - {span.node:<26} {span.duration_ms:>7.3f} ms [{span.status}] {span.detail}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    """构建 CLI 参数解析器。"""
    parser = argparse.ArgumentParser(description="ContentAgent 直播电商提词辅助命令行演示")
    parser.add_argument(
        "--list",
        action="store_true",
        help="列出所有内置演示场景",
    )
    parser.add_argument(
        "--scenario",
        default="oily_skin_burst",
        help="指定内置场景 ID（默认 oily_skin_burst）",
    )
    parser.add_argument(
        "--input-file",
        type=Path,
        default=None,
        help="从指定 JSON 文件读取输入数据",
    )
    parser.add_argument(
        "--session-id",
        default="cli-demo",
        help="会话 ID（用于验证短期冷却记忆）",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI 入口函数。"""
    args = build_parser().parse_args(argv)
    if args.list:
        for item in DEMO_SCENARIOS:
            print(f"{item.id}: {item.name} — {item.description}")
        return 0
    return asyncio.run(
        _run_demo(
            scenario_id=args.scenario,
            input_file=args.input_file,
            session_id=args.session_id,
        )
    )


if __name__ == "__main__":
    raise SystemExit(main())

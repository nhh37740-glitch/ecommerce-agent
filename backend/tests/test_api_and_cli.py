"""测试 FastAPI REST/SSE/A2A 接口、合规检测端点与 CLI 演示命令。"""

import json

import httpx

from content_agent.api.app import create_app
from content_agent.cli import main as cli_main
from content_agent.orchestrator.dag import ContentAgentOrchestrator
from content_agent.scenarios import DEMO_SCENARIOS
from content_agent.storage.store import DualModeStorage


async def test_api_decide_raw_trace_and_configs() -> None:
    orchestrator = ContentAgentOrchestrator(storage=DualModeStorage(redis_url=""))
    app = create_app(orchestrator=orchestrator)
    sample = DEMO_SCENARIOS[0].payload.model_dump(by_alias=True)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        res = await client.post("/api/v1/decide?session_id=api-test", json=sample)
        assert res.status_code == 200
        body = res.json()
        assert body["output"]["提词指令"]["优先级"] == "高"
        assert body["output"]["提词指令"]["合规检查"] == "通过"
        run_id = body["trace"]["run_id"]

        trace_res = await client.get(f"/api/v1/traces/{run_id}")
        assert trace_res.status_code == 200
        assert trace_res.json()["run_id"] == run_id

        missing_trace = await client.get("/api/v1/traces/non-existent-run-id")
        assert missing_trace.status_code == 404

        raw_res = await client.post("/api/v1/decide/raw?session_id=api-raw", json=sample)
        assert raw_res.status_code == 200
        assert list(raw_res.json().keys()) == ["提词指令"]

        scenarios_res = await client.get("/api/v1/scenarios")
        assert scenarios_res.status_code == 200
        assert len(scenarios_res.json()) == 5

        products_res = await client.get("/api/v1/products")
        assert products_res.status_code == 200
        assert len(products_res.json()["products"]) >= 3

        rules_res = await client.get("/api/v1/rules")
        assert rules_res.status_code == 200
        assert rules_res.json()["burst_threshold"] == 3


async def test_api_sse_stream_compliance_and_a2a_card() -> None:
    orchestrator = ContentAgentOrchestrator(storage=DualModeStorage(redis_url=""))
    app = create_app(orchestrator=orchestrator)
    sample = DEMO_SCENARIOS[1].payload.model_dump(by_alias=True)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        async with client.stream(
            "POST",
            "/api/v1/decide/stream?session_id=sse-test",
            json=sample,
        ) as stream_res:
            assert stream_res.status_code == 200
            raw_text = (await stream_res.aread()).decode("utf-8")

        assert "event: step" in raw_text
        assert "event: result" in raw_text
        assert "提词指令" in raw_text

        comp_res = await client.post(
            "/api/v1/compliance/check",
            json={"text": "今天全网最低价，绝对有效！"},
        )
        assert comp_res.status_code == 200
        comp_body = comp_res.json()
        assert comp_body["status"] == "已替换违规词"
        assert "全网最低价" not in comp_body["safe_text"]

        a2a_res = await client.get("/.well-known/agent.json")
        assert a2a_res.status_code == 200
        a2a = a2a_res.json()
        assert a2a["name"] == "ContentAgent"
        assert a2a["capabilities"]["streaming"] is True


def test_cli_demo_runs_presets_and_list(capsys, tmp_path) -> None:
    assert cli_main(["--list"]) == 0
    list_out = capsys.readouterr().out
    assert "oily_skin_burst" in list_out

    assert cli_main(["--scenario", "promo_vs_qa_conflict", "--session-id", "cli-t1"]) == 0
    demo_out = capsys.readouterr().out
    assert "提词指令" in demo_out
    assert "冲突裁决" in demo_out

    custom_file = tmp_path / "input.json"
    custom_file.write_text(
        json.dumps(DEMO_SCENARIOS[0].payload.model_dump(by_alias=True), ensure_ascii=False),
        encoding="utf-8",
    )
    assert cli_main(["--input-file", str(custom_file)]) == 0
    file_out = capsys.readouterr().out
    assert "水杨酸" in file_out

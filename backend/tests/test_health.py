"""验证 FastAPI 健康检查、FastMCP 服务注册与 TraceContext 骨架。"""

from time import perf_counter

import httpx

from content_agent.api.app import create_app
from content_agent.harness import TraceContext
from content_agent.mcp_server import create_mcp_server
from content_agent.skills import PLANNED_SKILLS


async def test_health_endpoint() -> None:
    app = create_app()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["service"] == "content-agent-api"
    assert body["version"] == "0.1.0"
    assert body["prohibited_word_count"] >= 120


async def test_mcp_server_registers_capabilities_tool() -> None:
    server = create_mcp_server()
    tools = await server.list_tools()
    tool_names = {tool.name for tool in tools}
    assert "get_agent_capabilities" in tool_names


def test_trace_context_and_planned_skills() -> None:
    trace_ctx = TraceContext(run_id="run-test-001")
    start = perf_counter()
    trace_ctx.loaded_skills.append("product-qa")
    trace_ctx.record_span("interaction_analyzer", start, detail="mock")
    trace = trace_ctx.build_trace()

    assert trace.run_id == "run-test-001"
    assert trace.loaded_skills == ["product-qa"]
    assert len(trace.spans) == 1
    assert trace.spans[0].node == "interaction_analyzer"
    assert len(PLANNED_SKILLS) == 5

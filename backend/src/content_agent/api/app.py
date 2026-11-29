"""FastAPI 服务入口：提供决策 REST/SSE、合规校验、Trace 查询与 A2A Agent Card。"""

import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

from content_agent import __version__
from content_agent.orchestrator.dag import ContentAgentOrchestrator
from content_agent.protocols import CORE_MODULES
from content_agent.scenarios import DEMO_SCENARIOS
from content_agent.schemas import AgentInput, DecisionTrace, HealthResponse


class ComplianceCheckRequest(BaseModel):
    """独立广告法合规检查请求体。"""

    text: str = Field(..., min_length=1)


def create_app(orchestrator: ContentAgentOrchestrator | None = None) -> FastAPI:
    """构建并返回配置完成的 FastAPI 实例。"""
    agent = orchestrator or ContentAgentOrchestrator()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.orchestrator = agent
        try:
            yield
        finally:
            await agent.storage.close()

    app = FastAPI(
        title="ContentAgent API",
        version=__version__,
        description="直播电商智能提词辅助 Agent 服务（原生异步 DAG + MCP + Guardrails + Trace）",
        lifespan=lifespan,
    )
    app.state.orchestrator = agent
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/health", response_model=HealthResponse, tags=["system"])
    async def health() -> HealthResponse:
        """返回服务健康状态与运行模式摘要。"""
        return HealthResponse(
            version=__version__,
            storage_mode=agent.storage.backend_mode,
            llm_provider=agent.llm.provider_name,
            llm_model=agent.llm.model_name,
            prohibited_word_count=agent.guardrail.term_count,
        )

    @app.post("/api/v1/decide", tags=["agent"])
    async def decide(
        payload: AgentInput,
        session_id: str = Query(default="web-demo", min_length=1),
        bypass_cache: bool = Query(default=False),
    ) -> JSONResponse:
        """执行原生异步 DAG 并返回完整提词指令、Trace 与决策透视。"""
        result = await agent.decide(
            payload,
            session_id=session_id,
            bypass_cache=bypass_cache,
        )
        return JSONResponse(content=result.model_dump(by_alias=True))

    @app.post("/api/v1/decide/raw", tags=["agent"])
    async def decide_raw(
        payload: AgentInput,
        session_id: str = Query(default="api-raw", min_length=1),
        bypass_cache: bool = Query(default=False),
    ) -> JSONResponse:
        """返回严格对齐需求示例的极简提词指令 JSON。"""
        result = await agent.decide(
            payload,
            session_id=session_id,
            bypass_cache=bypass_cache,
        )
        return JSONResponse(content=result.output.model_dump(by_alias=True))

    @app.post("/api/v1/decide/stream", tags=["agent"])
    async def decide_stream(
        payload: AgentInput,
        session_id: str = Query(default="web-demo", min_length=1),
        bypass_cache: bool = Query(default=False),
    ) -> StreamingResponse:
        """以 SSE (text/event-stream) 增量推送 DAG 节点步进事件与最终提词结果。"""

        async def _event_generator() -> AsyncIterator[str]:
            async for event in agent.decide_stream(
                payload,
                session_id=session_id,
                bypass_cache=bypass_cache,
            ):
                event_name = event.get("event", "step")
                data = json.dumps(event, ensure_ascii=False)
                yield f"event: {event_name}\ndata: {data}\n\n"

        return StreamingResponse(
            _event_generator(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
            },
        )

    @app.post("/api/v1/compliance/check", tags=["compliance"])
    async def check_compliance(body: ComplianceCheckRequest) -> dict[str, Any]:
        """独立执行广告法违禁词 AC 自动机检测与安全改写。"""
        res = agent.guardrail.inspect(body.text)
        return {
            "original_text": res.original_text,
            "safe_text": res.safe_text,
            "status": res.status,
            "hits": [
                {
                    "term": h.term,
                    "category": h.category,
                    "severity": h.severity,
                    "replacement": h.replacement,
                }
                for h in res.hits
            ],
        }

    @app.get("/api/v1/scenarios", tags=["demo"])
    async def list_scenarios() -> JSONResponse:
        """返回内置 5 个直播电商演示场景。"""
        return JSONResponse(
            content=[item.model_dump(by_alias=True) for item in DEMO_SCENARIOS]
        )

    @app.get("/api/v1/products", tags=["config"])
    async def list_products() -> dict[str, Any]:
        """返回已加载的商品参数与卖点锚点配置。"""
        return agent.products.model_dump()

    @app.get("/api/v1/rules", tags=["config"])
    async def get_rules() -> dict[str, Any]:
        """返回当前生效的决策规则引擎配置。"""
        return agent.rules.model_dump()

    @app.get("/api/v1/traces/{run_id}", response_model=DecisionTrace, tags=["observability"])
    async def get_trace(run_id: str) -> DecisionTrace:
        """按 run_id 查询决策链路 Trace。"""
        trace = await agent.storage.memory_store.get_trace(run_id)
        if trace is None:
            raise HTTPException(status_code=404, detail=f"未找到 run_id={run_id} 的追踪记录")
        return trace

    @app.get("/.well-known/agent.json", tags=["a2a"])
    async def a2a_agent_card() -> dict[str, Any]:
        """标准 A2A (Agent-to-Agent) 发现卡片，声明协作能力与流式端点。"""
        return {
            "name": "ContentAgent",
            "description": (
                "直播电商多源融合智能提词辅助 Agent"
                "（支持弹幕分析、卖点匹配、合规护栏与冲突裁决）"
            ),
            "version": __version__,
            "protocolVersion": "0.2",
            "capabilities": {
                "streaming": True,
                "mcpTools": True,
                "deterministicGuardrails": True,
            },
            "modules": [item.name for item in CORE_MODULES],
            "skills": [
                {"id": meta.name, "name": meta.title, "intents": meta.trigger_intents}
                for meta in agent.skill_registry.list_metadata()
            ],
            "endpoints": {
                "decide": "/api/v1/decide",
                "decideRaw": "/api/v1/decide/raw",
                "stream": "/api/v1/decide/stream",
                "health": "/health",
            },
        }

    return app


app = create_app()

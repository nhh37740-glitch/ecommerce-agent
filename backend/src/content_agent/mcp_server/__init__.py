"""基于官方 MCP SDK (MCPServer) 的标准化电商提词工具服务。"""

from typing import Any

from mcp.server.mcpserver import MCPServer

from content_agent import __version__
from content_agent.config_loader import load_products_catalog
from content_agent.modules.compliance import RuleComplianceGuardrail
from content_agent.orchestrator.dag import ContentAgentOrchestrator
from content_agent.protocols import CORE_MODULES
from content_agent.schemas import AgentInput


def create_mcp_server(orchestrator: ContentAgentOrchestrator | None = None) -> MCPServer:
    """创建暴露能力查询、商品检索、合规校验与实时提词决策的 MCPServer。"""
    server = MCPServer("content-agent-tools")
    agent = orchestrator or ContentAgentOrchestrator()
    guardrail = agent.guardrail or RuleComplianceGuardrail()
    catalog = load_products_catalog()

    @server.tool()
    def get_agent_capabilities() -> dict[str, Any]:
        """返回 ContentAgent 版本、核心模块与已注册 Skills 状态。"""
        return {
            "service": "content-agent-tools",
            "version": __version__,
            "storage_mode": agent.storage.backend_mode,
            "modules": [
                {"key": item.key, "name": item.name, "status": item.status}
                for item in CORE_MODULES
            ],
            "skills": [meta.name for meta in agent.skill_registry.list_metadata()],
        }

    @server.tool()
    def lookup_product_catalog(sku_id: str) -> dict[str, Any]:
        """按 sku_id 查询商品参数、成分利益点与高频 FAQ 话术锚点。"""
        for item in catalog.products:
            if item.sku_id == sku_id:
                return item.model_dump()
        return {"found": False, "sku_id": sku_id}

    @server.tool()
    def check_ad_compliance(text: str) -> dict[str, Any]:
        """使用 Aho-Corasick 广告法词库检测并安全改写话术文本。"""
        res = guardrail.inspect(text)
        return {
            "status": res.status,
            "safe_text": res.safe_text,
            "hits": [
                {"term": h.term, "category": h.category, "replacement": h.replacement}
                for h in res.hits
            ],
        }

    @server.tool()
    async def decide_teleprompter(
        payload: dict[str, Any],
        session_id: str = "mcp-default",
    ) -> dict[str, Any]:
        """执行 ContentAgent 多源融合 DAG，返回标准提词指令与 Trace。"""
        parsed = AgentInput.model_validate(payload)
        decision = await agent.decide(parsed, session_id=session_id)
        return {
            "output": decision.output.model_dump(by_alias=True),
            "trace": decision.trace.model_dump(),
        }

    return server

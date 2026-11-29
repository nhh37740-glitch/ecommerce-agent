"""基于官方 MCP SDK (MCPServer) 的标准工具暴露层骨架。"""

from typing import Any

from mcp.server.mcpserver import MCPServer

from content_agent import __version__
from content_agent.protocols import CORE_MODULES


def create_mcp_server() -> MCPServer:
    """创建暴露 ContentAgent 工具能力与模块状态的 MCPServer 实例。"""
    server = MCPServer("content-agent-tools")

    @server.tool()
    def get_agent_capabilities() -> dict[str, Any]:
        """返回当前 ContentAgent 版本与核心模块注册状态。"""
        return {
            "service": "content-agent-tools",
            "version": __version__,
            "modules": [
                {"key": item.key, "name": item.name, "status": item.status}
                for item in CORE_MODULES
            ],
        }

    return server

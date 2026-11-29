"""FastAPI 服务入口与健康检查接口。"""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from content_agent import __version__
from content_agent.schemas import HealthResponse


def create_app() -> FastAPI:
    """构建并返回配置完成的 FastAPI 实例。"""
    app = FastAPI(
        title="ContentAgent API",
        version=__version__,
        description="直播电商智能提词辅助 Agent 服务（M1.1 工程骨架）",
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/health", response_model=HealthResponse, tags=["system"])
    async def health() -> HealthResponse:
        """返回服务健康状态。"""
        return HealthResponse(version=__version__)

    return app


app = create_app()

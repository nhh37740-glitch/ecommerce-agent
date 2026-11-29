"""对标需求契约与 Trace 可观测性的 Pydantic v2 数据模型。"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class LiveStreamState(BaseModel):
    """直播阶段与进度状态。"""

    model_config = ConfigDict(populate_by_name=True)

    current_stage: str = Field(..., alias="当前阶段", min_length=1)
    elapsed_seconds: int = Field(..., alias="已直播时长", ge=0)
    planned_duration_seconds: int = Field(..., alias="计划总时长", gt=0)
    current_product: str = Field(..., alias="当前产品", min_length=1)


class SentimentSummary(BaseModel):
    """弹幕高频词与负面反馈摘要。"""

    model_config = ConfigDict(populate_by_name=True)

    hot_keywords: dict[str, int] = Field(default_factory=dict, alias="高频词")
    negative_feedback: list[str] = Field(default_factory=list, alias="负面反馈")


class DanmakuData(BaseModel):
    """实时弹幕窗口数据。"""

    model_config = ConfigDict(populate_by_name=True)

    recent_30s_messages: list[str] = Field(default_factory=list, alias="最近30秒消息")
    sentiment_analysis: SentimentSummary = Field(..., alias="情绪分析")


class ProductData(BaseModel):
    """当前讲解商品的基础参数与卖点数据。"""

    model_config = ConfigDict(populate_by_name=True)

    sku_id: str = Field(..., min_length=1)
    product_name: str = Field(..., alias="产品名称", min_length=1)
    spec: str = Field(..., alias="规格", min_length=1)
    price: float = Field(..., alias="价格", gt=0)
    ingredients: list[str] = Field(default_factory=list, alias="成分")
    benefits: list[str] = Field(default_factory=list, alias="功效")


class BackendMetrics(BaseModel):
    """直播间实时后台转化指标。"""

    model_config = ConfigDict(populate_by_name=True)

    online_viewers: int = Field(..., alias="在线人数", ge=0)
    cart_click_rate: str = Field(..., alias="购物车点击率", min_length=1)
    conversion_rate: str = Field(..., alias="转化率", min_length=1)


class AgentInput(BaseModel):
    """ContentAgent 多源融合标准输入。"""

    model_config = ConfigDict(populate_by_name=True)

    live_state: LiveStreamState = Field(..., alias="直播状态")
    danmaku_data: DanmakuData = Field(..., alias="弹幕数据")
    product_data: ProductData = Field(..., alias="商品数据")
    backend_metrics: BackendMetrics = Field(..., alias="后台数据")


class TeleprompterDirective(BaseModel):
    """主播提词器可执行指令。"""

    model_config = ConfigDict(populate_by_name=True)

    priority: Literal["高", "中", "低"] = Field(..., alias="优先级")
    suggested_script: str = Field(..., alias="建议话术", min_length=1)
    action_suggestion: str = Field(..., alias="动作建议", min_length=1)
    trigger_reason: str = Field(..., alias="触发原因", min_length=1)
    compliance_check: Literal["通过", "已替换违规词", "拦截"] = Field(..., alias="合规检查")


class AgentOutput(BaseModel):
    """ContentAgent 标准提词输出。"""

    model_config = ConfigDict(populate_by_name=True)

    directive: TeleprompterDirective = Field(..., alias="提词指令")


class TraceSpan(BaseModel):
    """单节点执行耗时与状态追踪记录。"""

    node: str = Field(..., min_length=1)
    duration_ms: float = Field(..., ge=0.0)
    status: Literal["ok", "fallback", "error"] = "ok"
    detail: str = ""


class DecisionTrace(BaseModel):
    """单次决策请求的全链路 Trace。"""

    run_id: str = Field(..., min_length=1)
    cache_hit: bool = False
    loaded_skills: list[str] = Field(default_factory=list)
    spans: list[TraceSpan] = Field(default_factory=list)


class HealthResponse(BaseModel):
    """服务健康检查响应。"""

    status: Literal["ok"] = "ok"
    service: str = "content-agent-api"
    version: str = "0.1.0"
    storage_mode: str = "memory_fallback"
    llm_provider: str = "mock"
    llm_model: str = "rule-mock"
    prohibited_word_count: int = 0

"""五大核心模块、Context Engineering、Skills、双模存储与 LLM 抽象协议。"""

from dataclasses import dataclass
from typing import Any, Protocol

from content_agent.schemas import (
    AgentInput,
    AgentOutput,
    BackendMetrics,
    DanmakuData,
    LiveStreamState,
    ProductData,
)


@dataclass(frozen=True)
class ModuleDescriptor:
    """核心模块元数据描述。"""

    key: str
    name: str
    status: str


CORE_MODULES: tuple[ModuleDescriptor, ...] = (
    ModuleDescriptor("structure_engine", "直播内容结构引擎", "implemented"),
    ModuleDescriptor("compliance_guardrail", "内容合规约束模块", "implemented"),
    ModuleDescriptor("selling_point_builder", "商品成交卖点拆解模块", "implemented"),
    ModuleDescriptor("interaction_analyzer", "互动理解与内容调整模块", "implemented"),
    ModuleDescriptor("decision_orchestrator", "决策融合中枢与提词模块", "implemented"),
)


class StructureEngine(Protocol):
    """直播阶段划分与节奏规划协议。"""

    async def evaluate(
        self, live_state: LiveStreamState, metrics: BackendMetrics
    ) -> dict[str, Any]:
        """评估当前直播阶段及下一阶段切换建议。"""


class InteractionModule(Protocol):
    """弹幕实时语义理解与高频问题聚合协议。"""

    async def analyze(self, danmaku: DanmakuData) -> dict[str, Any]:
        """提取高频问题、情绪倾向及刷屏优先级。"""


class SellingPointModule(Protocol):
    """商品参数向利益点转换及话术生成协议。"""

    async def match(self, product: ProductData, questions: list[str]) -> dict[str, Any]:
        """匹配用户关注点并生成针对性卖点建议。"""


class ComplianceGuardrail(Protocol):
    """广告法违禁词拦截与合规替换协议。"""

    def check_and_rewrite(self, text: str) -> tuple[str, str, list[str]]:
        """返回合规文本、检查状态与命中的违禁词列表。"""


class ContextManager(Protocol):
    """滑动窗口聚合与短期记忆去重协议。"""

    async def build_context(self, payload: AgentInput) -> dict[str, Any]:
        """裁剪冗余噪音并注入近期提词冷却状态。"""


class SkillRegistry(Protocol):
    """Skills 渐进加载注册表协议。"""

    def select_skills(self, intent_tags: list[str], stage: str) -> list[str]:
        """按意图与直播阶段按需返回加载的 Skill 名称列表。"""


class SemanticCache(Protocol):
    """语义缓存协议（Redis 与本地内存双模）。"""

    async def get(self, key: str) -> AgentOutput | None:
        """读取缓存的提词结果。"""

    async def set(self, key: str, value: AgentOutput, ttl_seconds: int = 30) -> None:
        """写入提词结果缓存。"""


class MemoryStore(Protocol):
    """Agent 短期提词记忆与 Checkpoint 状态存储协议。"""

    async def append_history(self, session_id: str, entry: dict[str, Any]) -> None:
        """记录单次提词决策摘要。"""

    async def get_recent(self, session_id: str, limit: int = 5) -> list[dict[str, Any]]:
        """获取近期提词历史，用于冷却去重。"""


class LlmClient(Protocol):
    """多模型 Provider 结构化输出协议。"""

    async def generate_structured(self, prompt: str, schema: type[Any]) -> Any:
        """调用大模型或规则降级生成结构化对象。"""


class DecisionOrchestrator(Protocol):
    """原生异步 DAG 决策融合中枢协议。"""

    async def decide(self, payload: AgentInput) -> AgentOutput:
        """编排五大模块并行推理并输出最终提词指令。"""

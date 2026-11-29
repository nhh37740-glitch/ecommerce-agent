"""YAML 配置文件加载与 Pydantic v2 强类型校验。"""

from pathlib import Path

import yaml
from pydantic import BaseModel, Field

CONFIG_DIR = Path(__file__).resolve().parent / "configs"


class ProhibitedTermEntry(BaseModel):
    """单条违禁词及安全替换规则。"""

    term: str = Field(..., min_length=1)
    category: str = Field(..., min_length=1)
    severity: str = Field(default="rewrite", pattern="^(rewrite|block)$")
    replacement: str = Field(..., min_length=1)


class ProhibitedWordsConfig(BaseModel):
    """违禁词库整体配置。"""

    version: str = "1.0"
    description: str = ""
    terms: list[ProhibitedTermEntry] = Field(..., min_length=1)


class ScoringWeights(BaseModel):
    """多源融合打分权重配置。"""

    burst_bonus: float = 35.0
    question_per_mention: float = 10.0
    negative_sentiment_boost: float = 22.0
    purchase_intent_boost: float = 25.0
    stage_urgency_boost: float = 24.0
    low_conversion_boost: float = 18.0


class PriorityThresholds(BaseModel):
    """提词优先级阈值。"""

    high: float = 75.0
    medium: float = 45.0


class ConflictPolicies(BaseModel):
    """模块间决策冲突消解策略。"""

    stage_promo_vs_high_freq_qa: str = "merge_qa_then_promo"
    price_objection_vs_promo: str = "value_anchor_then_offer"


class DecisionRulesConfig(BaseModel):
    """可配置决策规则引擎参数。"""

    version: str = "1.0"
    burst_threshold: int = Field(default=3, ge=2)
    cooldown_seconds: int = Field(default=20, ge=0)
    stage_transition_ratio: float = Field(default=0.78, gt=0.0, le=1.0)
    low_conversion_threshold: float = Field(default=2.0, ge=0.0)
    low_ctr_threshold: float = Field(default=5.0, ge=0.0)
    stage_weights: dict[str, float] = Field(default_factory=dict)
    priority_thresholds: PriorityThresholds = Field(default_factory=PriorityThresholds)
    scoring_weights: ScoringWeights = Field(default_factory=ScoringWeights)
    conflict_policies: ConflictPolicies = Field(default_factory=ConflictPolicies)


class ProductCatalogItem(BaseModel):
    """商品参数库单品定义。"""

    sku_id: str = Field(..., min_length=1)
    product_name: str = Field(..., min_length=1)
    spec: str = Field(..., min_length=1)
    price: float = Field(..., gt=0)
    ingredients: list[str] = Field(default_factory=list)
    benefits: list[str] = Field(default_factory=list)
    ingredient_benefits: dict[str, str] = Field(default_factory=dict)
    faq_anchors: dict[str, str] = Field(default_factory=dict)
    action_cues: dict[str, str] = Field(default_factory=dict)


class ProductsConfig(BaseModel):
    """商品库整体配置。"""

    version: str = "1.0"
    products: list[ProductCatalogItem] = Field(default_factory=list)


def _read_yaml(path: Path) -> dict:
    with path.open("r", encoding="utf-8") as fh:
        loaded = yaml.safe_load(fh)
    if not isinstance(loaded, dict):
        raise ValueError(f"配置文件根节点必须为映射对象: {path}")
    return loaded


def load_prohibited_words(path: Path | None = None) -> ProhibitedWordsConfig:
    """加载并校验违禁词库 YAML。"""
    target = path or (CONFIG_DIR / "prohibited_words.yaml")
    return ProhibitedWordsConfig.model_validate(_read_yaml(target))


def load_decision_rules(path: Path | None = None) -> DecisionRulesConfig:
    """加载并校验决策规则 YAML。"""
    target = path or (CONFIG_DIR / "decision_rules.yaml")
    return DecisionRulesConfig.model_validate(_read_yaml(target))


def load_products_catalog(path: Path | None = None) -> ProductsConfig:
    """加载并校验商品库 YAML。"""
    target = path or (CONFIG_DIR / "products.yaml")
    return ProductsConfig.model_validate(_read_yaml(target))

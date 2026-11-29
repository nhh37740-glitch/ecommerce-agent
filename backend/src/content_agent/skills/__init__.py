"""直播带货 SOP Skills 渐进加载元数据骨架。"""

from pydantic import BaseModel, Field


class SkillMetadata(BaseModel):
    """单个可按需加载的直播运营 Skill 描述。"""

    name: str = Field(..., min_length=1)
    title: str = Field(..., min_length=1)
    trigger_intents: list[str] = Field(default_factory=list)
    implemented: bool = False


PLANNED_SKILLS: tuple[SkillMetadata, ...] = (
    SkillMetadata(
        name="product-qa",
        title="商品成分与适用性答疑",
        trigger_intents=["question", "ingredient", "skin_type"],
    ),
    SkillMetadata(
        name="price-objection",
        title="价格异议与价值锚点拆解",
        trigger_intents=["negative_price", "comparison"],
    ),
    SkillMetadata(
        name="promo-closing",
        title="促单收口与福利引导",
        trigger_intents=["purchase_intent", "stage_closing"],
    ),
    SkillMetadata(
        name="compliance-rewrite",
        title="广告法极限词合规改写",
        trigger_intents=["compliance_violation"],
    ),
)

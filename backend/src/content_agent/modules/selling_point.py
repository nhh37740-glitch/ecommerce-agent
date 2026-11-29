"""商品成交卖点拆解模块：将商品参数转换为消费利益点并结合加载 Skill 生成针对性话术。"""

from dataclasses import dataclass

from content_agent.config_loader import ProductCatalogItem, ProductsConfig
from content_agent.llm.client import MockRuleLlmClient, OpenAICompatibleLlmClient
from content_agent.modules.interaction import InteractionAnalysis
from content_agent.modules.structure import StructureRecommendation
from content_agent.schemas import AgentInput, ProductData
from content_agent.skills.registry import SkillDefinition


@dataclass(frozen=True)
class SellingPointDraft:
    """卖点拆解与话术生成草稿。"""

    matched_anchor: str
    matched_benefit: str
    action_cue: str
    suggested_script: str
    reasoning: str
    llm_model: str = "rule-mock"
    llm_fallback_used: bool = False


class SellingPointEngine:
    """结合商品库参数利益点与渐进加载 Skill 生成高转化话术。"""

    def __init__(
        self,
        catalog: ProductsConfig,
        llm_client: MockRuleLlmClient | OpenAICompatibleLlmClient,
    ) -> None:
        self._by_sku: dict[str, ProductCatalogItem] = {
            item.sku_id: item for item in catalog.products
        }
        self._llm = llm_client

    def lookup_product(self, sku_id: str) -> ProductCatalogItem | None:
        """按 SKU 查询商品参数库。"""
        return self._by_sku.get(sku_id)

    def _resolve_benefit_and_cue(
        self,
        product: ProductData,
        interaction: InteractionAnalysis,
    ) -> tuple[str, str, str]:
        catalog_item = self.lookup_product(product.sku_id)
        topic = interaction.top_topic

        if catalog_item is not None:
            for anchor_key, anchor_text in catalog_item.faq_anchors.items():
                if anchor_key in topic or any(
                    anchor_key in msg for msg in [topic, *interaction.negative_items]
                ):
                    cue = catalog_item.action_cues.get(
                        "price" if "价格" in anchor_key else "ingredient",
                        f"拿起{product.product_name}展示卖点细节",
                    )
                    if "小样" in anchor_key:
                        cue = catalog_item.action_cues.get("sample", cue)
                    return anchor_key, anchor_text, cue

            if catalog_item.ingredient_benefits:
                first_ing, first_benefit = next(iter(catalog_item.ingredient_benefits.items()))
                cue = catalog_item.action_cues.get(
                    "ingredient",
                    f"拿起{product.product_name}展示成分表",
                )
                return first_ing, first_benefit, cue

        ing_text = "、".join(product.ingredients[:2]) or "核心成分"
        ben_text = "、".join(product.benefits[:2]) or "日常护肤需求"
        return (
            topic or ing_text,
            f"针对性兼顾{ben_text}体验",
            f"拿起{product.product_name}展示包装与质地",
        )

    async def build_draft(
        self,
        payload: AgentInput,
        *,
        interaction: InteractionAnalysis,
        structure: StructureRecommendation,
        skills: list[SkillDefinition],
        conflict_note: str = "",
    ) -> SellingPointDraft:
        """匹配用户关注点并调用多模型客户端生成针对性卖点话术。"""
        anchor, benefit, cue = self._resolve_benefit_and_cue(payload.product_data, interaction)
        if structure.promo_urgency and not interaction.is_burst and not interaction.top_topic:
            catalog_item = self.lookup_product(payload.product_data.sku_id)
            if catalog_item and "closing" in catalog_item.action_cues:
                cue = catalog_item.action_cues["closing"]

        draft = await self._llm.generate_draft(
            payload,
            focus_topic=interaction.top_topic,
            matched_benefit=benefit,
            action_cue=cue,
            skills=skills,
            stage_directive=structure.stage_directive,
            conflict_note=conflict_note,
        )
        return SellingPointDraft(
            matched_anchor=anchor,
            matched_benefit=benefit,
            action_cue=draft.action_suggestion,
            suggested_script=draft.suggested_script,
            reasoning=draft.reasoning,
            llm_model=draft.llm_model or self._llm.model_name,
            llm_fallback_used=draft.fallback_used,
        )

"""多模型 Provider 抽象：支持零密钥规则生成与 OpenAI 兼容接口 JSON 容错自愈。"""

import json
import os
import re
from typing import Any

import httpx
from pydantic import BaseModel, Field, ValidationError

from content_agent.schemas import AgentInput
from content_agent.skills.registry import SkillDefinition


class GeneratedScriptDraft(BaseModel):
    """LLM 生成的提词话术草稿结构。"""

    suggested_script: str = Field(..., min_length=1)
    action_suggestion: str = Field(..., min_length=1)
    reasoning: str = ""


class MockRuleLlmClient:
    """零依赖确定性话术生成客户端（用于本地测试与大模型不可用降级）。"""

    provider_name = "mock"

    async def generate_draft(
        self,
        payload: AgentInput,
        *,
        focus_topic: str,
        matched_benefit: str,
        action_cue: str,
        skills: list[SkillDefinition],
        stage_directive: str = "",
        conflict_note: str = "",
    ) -> GeneratedScriptDraft:
        """基于渐进加载的 Skill 与商品卖点锚点生成自然口播话术。"""
        product = payload.product_data
        ingredients = "、".join(product.ingredients[:2]) or "核心护肤成分"
        benefits = "、".join(product.benefits[:2]) or "日常修护保湿"

        if "价格" in focus_topic or "negative_price" in {
            tag for skill in skills for tag in skill.trigger_intents
        } and any("价格" in m or "贵" in m for m in payload.danmaku_data.recent_30s_messages):
            script = (
                f"很多宝宝关心价格，这款{product.product_name}是{product.spec}装，"
                f"核心添加{ingredients}，{matched_benefit}，"
                "按日常早晚用量折算下来性价比很实在，今天直播间还配合专场礼遇。"
            )
        elif "小样" in focus_topic:
            script = (
                f"看到有宝宝问有没有小样，这款{product.product_name}目前主推{product.spec}正装，"
                f"添加了{ingredients}帮助{benefits}，具体加赠权益可以点开下方小黄车核对。"
            )
        elif "对比" in focus_topic or "大牌" in focus_topic:
            script = (
                f"有宝宝问和专柜大牌比怎么样，这款{product.product_name}把核心精力放在"
                f"{ingredients}复配上，{matched_benefit}，直播间价格更亲民适合日常坚持用。"
            )
        elif focus_topic:
            script = (
                f"很多宝宝在问{focus_topic}能不能用，这款{product.product_name}特意添加了{ingredients}，"
                f"{matched_benefit}。"
            )
        else:
            script = (
                f"现在进入{payload.live_state.current_stage}，手里这支{product.product_name}"
                f"主打{benefits}，核心成分包含{ingredients}，需要的宝宝可以点击下方链接了解详情。"
            )

        if stage_directive and conflict_note:
            script = f"{script} 大家如果没疑问了，点击下方1号链接即可核对本场专场福利。"
        elif stage_directive and not focus_topic:
            script = f"{script} {stage_directive}"

        skill_names = ",".join(s.name for s in skills) or "default"
        return GeneratedScriptDraft(
            suggested_script=script,
            action_suggestion=action_cue,
            reasoning=f"mock_rule_draft(skills={skill_names})",
        )

    async def generate_structured(self, prompt: str, schema: type[Any]) -> Any:
        """兼容通用 LlmClient 协议。"""
        return schema.model_validate_json(prompt)


def _extract_json_block(raw_text: str) -> str:
    match = re.search(r"\{[\s\S]*\}", raw_text)
    return match.group(0) if match else raw_text


class OpenAICompatibleLlmClient:
    """支持 OpenAI / DeepSeek / 通义千问的异步结构化输出客户端，带重试自愈与自动降级。"""

    provider_name = "openai-compatible"

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str = "https://api.openai.com/v1",
        model: str = "gpt-4o-mini",
        timeout_seconds: float = 8.0,
        max_attempts: int = 2,
    ) -> None:
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")
        self._model = model
        self._timeout = timeout_seconds
        self._max_attempts = max_attempts
        self._fallback = MockRuleLlmClient()

    async def generate_structured(self, prompt: str, schema: type[BaseModel]) -> BaseModel:
        """调用 OpenAI 兼容接口并校验结构化 JSON，格式异常时自动触发自愈重试。"""
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        messages: list[dict[str, str]] = [
            {
                "role": "system",
                "content": (
                    "你是直播电商提词辅助专家。只输出合法 JSON，"
                    "不要包含 Markdown 围栏或多余说明。"
                ),
            },
            {"role": "user", "content": prompt},
        ]

        async with httpx.AsyncClient(timeout=self._timeout) as client:
            last_error = ""
            for attempt in range(self._max_attempts):
                request_messages = list(messages)
                if attempt > 0 and last_error:
                    repair_msg = (
                        f"上一次输出的 JSON 校验失败({last_error})，"
                        "请严格按 Schema 修正并只输出 JSON。"
                    )
                    request_messages.append(
                        {
                            "role": "user",
                            "content": repair_msg,
                        }
                    )
                resp = await client.post(
                    f"{self._base_url}/chat/completions",
                    headers=headers,
                    json={
                        "model": self._model,
                        "messages": request_messages,
                        "temperature": 0.3,
                        "response_format": {"type": "json_object"},
                    },
                )
                resp.raise_for_status()
                content = resp.json()["choices"][0]["message"]["content"]
                try:
                    parsed = json.loads(_extract_json_block(content))
                    return schema.model_validate(parsed)
                except (json.JSONDecodeError, ValidationError) as exc:
                    last_error = str(exc)
            raise ValueError(f"LLM 结构化输出自愈失败: {last_error}")

    async def generate_draft(
        self,
        payload: AgentInput,
        *,
        focus_topic: str,
        matched_benefit: str,
        action_cue: str,
        skills: list[SkillDefinition],
        stage_directive: str = "",
        conflict_note: str = "",
    ) -> GeneratedScriptDraft:
        """优先调用真实大模型生成话术，网络或配额异常时自动降级到规则客户端。"""
        skill_guide = "\n".join(
            (
                f"- Skill[{s.name}]: SOP={'; '.join(s.sop_steps)} | "
                f"合规提示={'; '.join(s.guardrail_notes)}"
            )
            for s in skills
        )
        prod = payload.product_data
        topic_text = focus_topic or "常规产品介绍"
        prompt = (
            "请生成直播主播提词 JSON（字段：suggested_script, action_suggestion, reasoning）。\n"
            f"商品：{prod.product_name}（{prod.spec}，￥{prod.price}），"
            f"成分：{prod.ingredients}，功效：{prod.benefits}。\n"
            f"直播阶段：{payload.live_state.current_stage}；焦点话题：{topic_text}；"
            f"匹配卖点：{matched_benefit}；动作参考：{action_cue}。\n"
            f"阶段建议：{stage_directive or '无'}；冲突裁决说明：{conflict_note or '无'}。\n"
            f"已加载 Skills：\n{skill_guide}"
        )
        try:
            result = await self.generate_structured(prompt, GeneratedScriptDraft)
            assert isinstance(result, GeneratedScriptDraft)
            return result
        except Exception:
            return await self._fallback.generate_draft(
                payload,
                focus_topic=focus_topic,
                matched_benefit=matched_benefit,
                action_cue=action_cue,
                skills=skills,
                stage_directive=stage_directive,
                conflict_note=conflict_note,
            )


def build_llm_client() -> MockRuleLlmClient | OpenAICompatibleLlmClient:
    """根据环境变量构建零密钥 Mock 或 OpenAI 兼容 LLM 客户端。"""
    provider = os.getenv("LLM_PROVIDER", "mock").strip().lower()
    api_key = os.getenv("LLM_API_KEY", "").strip()
    if provider != "mock" and api_key and api_key != "your-api-key-here":
        return OpenAICompatibleLlmClient(
            api_key=api_key,
            base_url=os.getenv("LLM_BASE_URL", "https://api.openai.com/v1"),
            model=os.getenv("LLM_MODEL", "gpt-4o-mini"),
        )
    return MockRuleLlmClient()

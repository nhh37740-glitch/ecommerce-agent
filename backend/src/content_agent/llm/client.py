"""多模型 Provider 抽象：支持零密钥规则生成与 OpenAI/OpenRouter 兼容接口 JSON 容错自愈。"""

import json
import os
import re
from pathlib import Path
from typing import Any

import httpx
from dotenv import load_dotenv
from pydantic import BaseModel, Field, ValidationError

from content_agent.schemas import AgentInput
from content_agent.skills.registry import SkillDefinition

DEFAULT_OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
DEFAULT_OPENROUTER_MODEL = "baidu/ernie-5.5-flash-preview:free"
DEFAULT_OPENROUTER_FALLBACK_MODELS = [
    "google/gemma-4-26b-a4b-it:free",
    "openrouter/free",
]


class GeneratedScriptDraft(BaseModel):
    """LLM 生成的提词话术草稿结构。"""

    suggested_script: str = Field(..., min_length=1)
    action_suggestion: str = Field(..., min_length=1)
    reasoning: str = ""
    llm_model: str = ""
    fallback_used: bool = False


class MockRuleLlmClient:
    """零依赖确定性话术生成客户端（用于本地测试与大模型不可用降级）。"""

    provider_name = "mock"
    model_name = "rule-mock"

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
        clean_benefit = matched_benefit.rstrip("。！! ")

        if "价格" in focus_topic or (
            not focus_topic
            and any("价格" in m or "贵" in m for m in payload.danmaku_data.recent_30s_messages)
        ):
            script = (
                f"很多宝宝关心价格，这款{product.product_name}是{product.spec}装，"
                f"核心添加{ingredients}，{clean_benefit}，"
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
                f"{ingredients}复配上，{clean_benefit}，直播间价格更亲民适合日常坚持用。"
            )
        elif focus_topic:
            script = (
                f"很多宝宝在问{focus_topic}，这款{product.product_name}特意添加了{ingredients}，"
                f"{clean_benefit}。"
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
            llm_model=self.model_name,
            fallback_used=False,
        )

    async def generate_structured(self, prompt: str, schema: type[Any]) -> Any:
        """兼容通用 LlmClient 协议。"""
        return schema.model_validate_json(prompt)


def _extract_json_block(raw_text: str) -> str:
    """清理思考标签与 Markdown 围栏，提取最外层 JSON 对象。"""
    cleaned = re.sub(r"<think>[\s\S]*?</think>", "", raw_text, flags=re.IGNORECASE).strip()
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.IGNORECASE).strip()
    match = re.search(r"\{[\s\S]*\}", cleaned)
    return match.group(0) if match else cleaned


def _extract_message_content(message: dict[str, Any]) -> str:
    """兼容纯字符串、多段内容数组或 reasoning 字段的消息提取。"""
    content = message.get("content")
    if isinstance(content, str) and content.strip():
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and isinstance(item.get("text"), str):
                parts.append(item["text"])
        joined = "".join(parts).strip()
        if joined:
            return joined
    reasoning = message.get("reasoning")
    if isinstance(reasoning, str) and reasoning.strip():
        return reasoning
    return ""


class OpenAICompatibleLlmClient:
    """支持 OpenAI / OpenRouter / DeepSeek / 通义千问的异步结构化输出客户端。"""

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str = "https://api.openai.com/v1",
        model: str = "gpt-4o-mini",
        provider_name: str = "openai-compatible",
        fallback_models: list[str] | None = None,
        timeout_seconds: float = 20.0,
        max_attempts: int = 2,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")
        self._model = model
        self.provider_name = provider_name
        self.model_name = model
        self.timeout_seconds = timeout_seconds
        self.fallback_models = [item.strip() for item in (fallback_models or []) if item.strip()]
        self._timeout = timeout_seconds
        self._max_attempts = max_attempts
        self._transport = transport
        self._fallback = MockRuleLlmClient()

    def _build_headers(self) -> dict[str, str]:
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        if "openrouter.ai" in self._base_url.lower():
            headers["HTTP-Referer"] = os.getenv(
                "OPENROUTER_SITE_URL",
                "https://github.com/nhh37740-glitch/ecommerce-agent",
            )
            headers["X-Title"] = os.getenv("OPENROUTER_APP_NAME", "ContentAgent")
        return headers

    def _candidate_models(self) -> list[str]:
        candidates: list[str] = []
        for item in [self._model, *self.fallback_models]:
            clean = item.strip()
            if clean and clean not in candidates:
                candidates.append(clean)
        return candidates

    async def _generate_structured_with_model(
        self,
        prompt: str,
        schema: type[BaseModel],
    ) -> tuple[BaseModel, str]:
        """调用兼容接口并校验结构化 JSON，支持去 response_format 重试与多模型级联。"""
        headers = self._build_headers()
        messages: list[dict[str, str]] = [
            {
                "role": "system",
                "content": (
                    "你是直播电商提词辅助专家。只输出合法 JSON，"
                    "不要包含 Markdown 围栏、思考过程或多余说明。"
                ),
            },
            {"role": "user", "content": prompt},
        ]

        async with httpx.AsyncClient(
            timeout=self._timeout,
            transport=self._transport,
        ) as client:
            last_error = ""
            for candidate_model in self._candidate_models():
                use_json_format = True
                model_failed_transient = False
                for attempt in range(self._max_attempts):
                    request_messages = list(messages)
                    if attempt > 0 and last_error:
                        repair_msg = (
                            f"上一次输出的 JSON 校验失败({last_error})，"
                            "请严格按 Schema 修正并只输出 JSON。"
                        )
                        request_messages.append({"role": "user", "content": repair_msg})

                    while True:
                        payload_body: dict[str, Any] = {
                            "model": candidate_model,
                            "messages": request_messages,
                            "temperature": 0.3,
                        }
                        if use_json_format:
                            payload_body["response_format"] = {"type": "json_object"}
                        try:
                            resp = await client.post(
                                f"{self._base_url}/chat/completions",
                                headers=headers,
                                json=payload_body,
                            )
                        except (httpx.TimeoutException, httpx.RequestError) as exc:
                            last_error = f"{candidate_model}: {exc.__class__.__name__}"
                            model_failed_transient = True
                            break

                        if resp.status_code in {400, 422} and use_json_format:
                            use_json_format = False
                            continue
                        if resp.status_code in {404, 429, 502, 503, 504}:
                            last_error = f"{candidate_model}: HTTP {resp.status_code}"
                            model_failed_transient = True
                            break
                        resp.raise_for_status()

                        data = resp.json()
                        choices = data.get("choices") or []
                        if not choices:
                            last_error = f"{candidate_model}: empty choices"
                            break
                        raw_content = _extract_message_content(choices[0].get("message") or {})
                        try:
                            parsed = json.loads(_extract_json_block(raw_content))
                            validated = schema.model_validate(parsed)
                            return validated, candidate_model
                        except (json.JSONDecodeError, ValidationError) as exc:
                            last_error = str(exc)
                            break

                    if model_failed_transient:
                        break

            raise ValueError(f"LLM 结构化输出自愈失败: {last_error}")

    async def generate_structured(self, prompt: str, schema: type[BaseModel]) -> BaseModel:
        """调用 OpenAI 兼容接口并校验结构化 JSON，格式异常时自动触发自愈重试。"""
        validated, _ = await self._generate_structured_with_model(prompt, schema)
        return validated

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
            "请生成直播主播提词 JSON"
            "（仅包含字段：suggested_script, action_suggestion, reasoning）。\n"
            "要求：suggested_script 为不超过 120 字的中文自然口播话术，"
            "遵守中国广告法（避免绝对化与医疗承诺）；"
            "action_suggestion 为明确主播动作；reasoning 为简短中文依据。\n"
            f"商品：{prod.product_name}（{prod.spec}，￥{prod.price}），"
            f"成分：{prod.ingredients}，功效：{prod.benefits}。\n"
            f"直播阶段：{payload.live_state.current_stage}；焦点话题：{topic_text}；"
            f"匹配卖点：{matched_benefit}；动作参考：{action_cue}。\n"
            f"阶段建议：{stage_directive or '无'}；冲突裁决说明：{conflict_note or '无'}。\n"
            f"已加载 Skills：\n{skill_guide}"
        )
        try:
            result, used_model = await self._generate_structured_with_model(
                prompt,
                GeneratedScriptDraft,
            )
            assert isinstance(result, GeneratedScriptDraft)
            return result.model_copy(
                update={"llm_model": used_model, "fallback_used": False}
            )
        except Exception as exc:
            fallback_draft = await self._fallback.generate_draft(
                payload,
                focus_topic=focus_topic,
                matched_benefit=matched_benefit,
                action_cue=action_cue,
                skills=skills,
                stage_directive=stage_directive,
                conflict_note=conflict_note,
            )
            return fallback_draft.model_copy(
                update={
                    "llm_model": self._fallback.model_name,
                    "fallback_used": True,
                    "reasoning": (
                        f"llm_fallback({exc.__class__.__name__}): "
                        f"{fallback_draft.reasoning}"
                    ),
                }
            )


def _load_dotenv_files() -> None:
    if os.getenv("CONTENT_AGENT_DISABLE_DOTENV") == "1":
        return
    resolved = Path(__file__).resolve()
    candidates = [Path.cwd() / ".env"]
    for idx in (3, 4):
        if idx < len(resolved.parents):
            candidates.append(resolved.parents[idx] / ".env")
    for env_path in candidates:
        if env_path.is_file():
            load_dotenv(env_path, override=False)


def _parse_timeout_seconds(raw_value: str | None, default: float = 20.0) -> float:
    if not raw_value:
        return default
    try:
        parsed = float(raw_value)
    except ValueError:
        return default
    return max(1.0, parsed)


def _parse_fallback_models(raw_value: str | None, provider: str) -> list[str]:
    if raw_value is not None:
        return [item.strip() for item in raw_value.split(",") if item.strip()]
    if provider == "openrouter":
        return list(DEFAULT_OPENROUTER_FALLBACK_MODELS)
    return []


def build_llm_client(*, load_env: bool = True) -> MockRuleLlmClient | OpenAICompatibleLlmClient:
    """根据环境变量与 .env 构建零密钥 Mock、OpenRouter 或 OpenAI 兼容 LLM 客户端。"""
    if load_env:
        _load_dotenv_files()

    provider = os.getenv("LLM_PROVIDER", "mock").strip().lower()
    api_key = os.getenv("LLM_API_KEY", "").strip()
    if not api_key and provider == "openrouter":
        api_key = os.getenv("OPENROUTER_API_KEY", "").strip()

    if provider != "mock" and api_key and api_key != "your-api-key-here":
        timeout_seconds = _parse_timeout_seconds(os.getenv("LLM_TIMEOUT_SECONDS"))
        fallback_models = _parse_fallback_models(os.getenv("LLM_FALLBACK_MODELS"), provider)
        if provider == "openrouter":
            return OpenAICompatibleLlmClient(
                api_key=api_key,
                base_url=os.getenv("LLM_BASE_URL", "").strip() or DEFAULT_OPENROUTER_BASE_URL,
                model=os.getenv("LLM_MODEL", "").strip() or DEFAULT_OPENROUTER_MODEL,
                provider_name="openrouter",
                fallback_models=fallback_models,
                timeout_seconds=timeout_seconds,
            )
        return OpenAICompatibleLlmClient(
            api_key=api_key,
            base_url=os.getenv("LLM_BASE_URL", "").strip() or "https://api.openai.com/v1",
            model=os.getenv("LLM_MODEL", "").strip() or "gpt-4o-mini",
            provider_name="openai-compatible",
            fallback_models=fallback_models,
            timeout_seconds=timeout_seconds,
        )
    return MockRuleLlmClient()

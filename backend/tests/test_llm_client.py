"""LLM 客户端单元测试：验证 .env 自动加载、OpenRouter 头、JSON 自愈与级联降级。"""

import json

import httpx
import pytest

from content_agent.llm.client import (
    DEFAULT_OPENROUTER_BASE_URL,
    DEFAULT_OPENROUTER_FALLBACK_MODELS,
    DEFAULT_OPENROUTER_MODEL,
    GeneratedScriptDraft,
    MockRuleLlmClient,
    OpenAICompatibleLlmClient,
    build_llm_client,
)
from content_agent.orchestrator.dag import ContentAgentOrchestrator
from content_agent.scenarios import DEMO_SCENARIOS
from content_agent.skills.registry import SkillDefinition
from content_agent.storage.store import DualModeStorage


def test_build_llm_client_supports_mock_openrouter_and_dotenv(
    tmp_path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LLM_PROVIDER", "mock")
    client = build_llm_client(load_env=False)
    assert isinstance(client, MockRuleLlmClient)
    assert client.model_name == "rule-mock"

    monkeypatch.setenv("LLM_PROVIDER", "openrouter")
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-or-demo-key")
    or_client = build_llm_client(load_env=False)
    assert isinstance(or_client, OpenAICompatibleLlmClient)
    assert or_client.provider_name == "openrouter"
    assert or_client.model_name == DEFAULT_OPENROUTER_MODEL
    assert or_client._base_url == DEFAULT_OPENROUTER_BASE_URL
    assert or_client.fallback_models == DEFAULT_OPENROUTER_FALLBACK_MODELS
    assert or_client.timeout_seconds == 20.0

    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.delenv("LLM_PROVIDER", raising=False)
    monkeypatch.delenv("CONTENT_AGENT_DISABLE_DOTENV", raising=False)
    (tmp_path / ".env").write_text(
        "\n".join(
            [
                "LLM_PROVIDER=openrouter",
                "LLM_API_KEY=dotenv-demo-key",
                "LLM_MODEL=google/gemma-4-26b-a4b-it:free",
                "LLM_FALLBACK_MODELS=openrouter/free,nvidia/nemotron-3.5-lightning:free",
                "LLM_TIMEOUT_SECONDS=15",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    dotenv_client = build_llm_client(load_env=True)
    assert isinstance(dotenv_client, OpenAICompatibleLlmClient)
    assert dotenv_client.provider_name == "openrouter"
    assert dotenv_client.model_name == "google/gemma-4-26b-a4b-it:free"
    assert dotenv_client.fallback_models == [
        "openrouter/free",
        "nvidia/nemotron-3.5-lightning:free",
    ]
    assert dotenv_client.timeout_seconds == 15.0


async def test_openrouter_strips_response_format_on_400_and_sends_headers() -> None:
    calls: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        calls.append(
            {
                "referer": request.headers.get("HTTP-Referer"),
                "title": request.headers.get("X-Title"),
                "has_response_format": "response_format" in body,
                "model": body["model"],
            }
        )
        if "response_format" in body:
            return httpx.Response(400, json={"error": {"message": "response_format unsupported"}})
        content = json.dumps(
            {
                "suggested_script": "油皮宝宝放心用，水杨酸协同控油保湿。",
                "action_suggestion": "举起控油修护精华液展示质地",
                "reasoning": "匹配油皮痛点并遵循合规规范",
            },
            ensure_ascii=False,
        )
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": content}}]},
        )

    client = OpenAICompatibleLlmClient(
        api_key="test-or-demo-key",
        base_url="https://openrouter.ai/api/v1",
        model="baidu/ernie-5.5-flash-preview:free",
        provider_name="openrouter",
        transport=httpx.MockTransport(handler),
    )
    draft = await client.generate_draft(
        DEMO_SCENARIOS[0].payload,
        focus_topic="油皮",
        matched_benefit="水杨酸温和控油",
        action_cue="展示精华",
        skills=[SkillDefinition(name="product-qa", title="问答", description="问答")],
    )
    assert len(calls) == 2
    assert calls[0]["has_response_format"] is True
    assert calls[1]["has_response_format"] is False
    assert calls[1]["referer"] == "https://github.com/nhh37740-glitch/ecommerce-agent"
    assert calls[1]["title"] == "ContentAgent"
    assert draft.fallback_used is False
    assert draft.llm_model == "baidu/ernie-5.5-flash-preview:free"
    assert "水杨酸" in draft.suggested_script


async def test_openrouter_self_heals_malformed_json_with_think_tags() -> None:
    attempt = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal attempt
        attempt += 1
        if attempt == 1:
            raw = "<think>先想想结构</think>```json\n{\"suggested_script\": \"缺少必填字段\"}\n```"
            return httpx.Response(200, json={"choices": [{"message": {"content": raw}}]})
        repaired = (
            "<think>修正输出</think>\n```json\n"
            + json.dumps(
                {
                    "suggested_script": "油皮可用且清爽不闷，点开链接了解详情。",
                    "action_suggestion": "展示瓶身吸管质地",
                    "reasoning": "自愈修复后通过 Schema 校验",
                },
                ensure_ascii=False,
            )
            + "\n```"
        )
        return httpx.Response(200, json={"choices": [{"message": {"content": repaired}}]})

    client = OpenAICompatibleLlmClient(
        api_key="test-or-demo-key",
        base_url="https://openrouter.ai/api/v1",
        model="baidu/ernie-5.5-flash-preview:free",
        provider_name="openrouter",
        transport=httpx.MockTransport(handler),
    )
    parsed = await client.generate_structured("生成 JSON", GeneratedScriptDraft)
    assert isinstance(parsed, GeneratedScriptDraft)
    assert attempt == 2
    assert parsed.suggested_script == "油皮可用且清爽不闷，点开链接了解详情。"


async def test_openrouter_cascades_on_429_and_falls_back_when_all_fail() -> None:
    requested_models: list[str] = []

    def cascade_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        requested_models.append(body["model"])
        if body["model"] == "model-primary:free":
            return httpx.Response(429, json={"error": {"message": "rate limited"}})
        content = json.dumps(
            {
                "suggested_script": "备选模型生成：含烟酰胺与水杨酸，日常保湿控油。",
                "action_suggestion": "展示产品成分标签",
                "reasoning": "主模型限流后切换备选模型",
            },
            ensure_ascii=False,
        )
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

    client = OpenAICompatibleLlmClient(
        api_key="test-or-demo-key",
        base_url="https://openrouter.ai/api/v1",
        model="model-primary:free",
        fallback_models=["model-backup:free"],
        provider_name="openrouter",
        transport=httpx.MockTransport(cascade_handler),
    )
    draft = await client.generate_draft(
        DEMO_SCENARIOS[0].payload,
        focus_topic="油皮",
        matched_benefit="温和控油",
        action_cue="展示质地",
        skills=[],
    )
    assert requested_models == ["model-primary:free", "model-backup:free"]
    assert draft.fallback_used is False
    assert draft.llm_model == "model-backup:free"

    failing_client = OpenAICompatibleLlmClient(
        api_key="test-or-demo-key",
        base_url="https://openrouter.ai/api/v1",
        model="model-primary:free",
        fallback_models=["model-backup:free"],
        provider_name="openrouter",
        transport=httpx.MockTransport(
            lambda _req: httpx.Response(503, json={"error": {"message": "unavailable"}})
        ),
    )
    fallback_draft = await failing_client.generate_draft(
        DEMO_SCENARIOS[0].payload,
        focus_topic="油皮",
        matched_benefit="温和控油",
        action_cue="展示质地",
        skills=[],
    )
    assert fallback_draft.fallback_used is True
    assert fallback_draft.llm_model == "rule-mock"
    assert fallback_draft.reasoning.startswith("llm_fallback(")


def test_orchestrator_scales_llm_node_timeout_for_external_llm() -> None:
    mock_orch = ContentAgentOrchestrator(
        storage=DualModeStorage(redis_url=""),
        llm_client=MockRuleLlmClient(),
        node_timeout_seconds=0.02,
    )
    assert mock_orch.llm_node_timeout == 0.02

    real_llm = OpenAICompatibleLlmClient(
        api_key="test-or-demo-key",
        base_url="https://openrouter.ai/api/v1",
        model="baidu/ernie-5.5-flash-preview:free",
        provider_name="openrouter",
        timeout_seconds=20.0,
    )
    real_orch = ContentAgentOrchestrator(
        storage=DualModeStorage(redis_url=""),
        llm_client=real_llm,
        node_timeout_seconds=5.0,
    )
    assert real_orch.llm_node_timeout == 22.0

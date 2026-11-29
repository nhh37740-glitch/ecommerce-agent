"""Pytest 全局夹具：隔离宿主机环境变量与本地 .env，确保测试默认确定性运行。"""

import pytest


@pytest.fixture(autouse=True)
def isolate_llm_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """强制测试默认使用 MockRuleLlmClient，避免读取宿主机 .env 发起外网请求。"""
    monkeypatch.setenv("CONTENT_AGENT_DISABLE_DOTENV", "1")
    monkeypatch.setenv("LLM_PROVIDER", "mock")
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("LLM_BASE_URL", raising=False)
    monkeypatch.delenv("LLM_MODEL", raising=False)
    monkeypatch.delenv("LLM_FALLBACK_MODELS", raising=False)
    monkeypatch.delenv("LLM_TIMEOUT_SECONDS", raising=False)

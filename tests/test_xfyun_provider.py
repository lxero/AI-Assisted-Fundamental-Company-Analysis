"""讯飞星火 (xfyun) provider 装配测试 — 不真调 API, 只验证配置正确注入。"""
import pytest


def test_xfyun_provider_registered():
    """xfyun 必须在 PROVIDERS 注册表里。"""
    from src.llm.client import PROVIDERS

    assert "xfyun" in PROVIDERS
    cfg = PROVIDERS["xfyun"]
    assert cfg["base_url"] == "https://maas-coding-api.cn-huabei-1.xf-yun.com/v2"
    assert cfg["default_model"] == "xopkimik26"
    assert cfg["api_key_env"] == "XFYUN_API_KEY"
    assert cfg["api_style"] == "chat"


def test_xfyun_client_init(monkeypatch):
    """LLMClient(provider='xfyun') 能正确装配 base_url / model / api_style。"""
    monkeypatch.setenv("XFYUN_API_KEY", "test-fake-key")
    monkeypatch.delenv("XFYUN_BASE_URL", raising=False)
    monkeypatch.delenv("XFYUN_MODEL", raising=False)

    from src.llm.client import LLMClient

    c = LLMClient(provider="xfyun")
    assert c.provider == "xfyun"
    assert c.base_url == "https://maas-coding-api.cn-huabei-1.xf-yun.com/v2"
    assert c.model == "xopkimik26"
    assert c.api_style == "chat"


def test_xfyun_env_override(monkeypatch):
    """XFYUN_MODEL / XFYUN_BASE_URL 环境变量能覆盖默认。"""
    monkeypatch.setenv("XFYUN_API_KEY", "test-fake-key")
    monkeypatch.setenv("XFYUN_MODEL", "xopglm51-preview")
    monkeypatch.setenv("XFYUN_BASE_URL", "https://custom.example.com/v2")

    from src.llm.client import LLMClient

    c = LLMClient(provider="xfyun")
    assert c.base_url == "https://custom.example.com/v2"
    assert c.model == "xopglm51-preview"


def test_xfyun_missing_key(monkeypatch):
    """未设置 XFYUN_API_KEY 时必须报错。"""
    monkeypatch.delenv("XFYUN_API_KEY", raising=False)
    from src.llm.client import LLMClient

    with pytest.raises(SystemExit):
        LLMClient(provider="xfyun")

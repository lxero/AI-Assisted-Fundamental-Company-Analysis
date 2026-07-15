"""#1 错误分类重试测试: 401/400/403/404 立即失败, 429/500/超时重试。

锁定 LLMClient 的重试行为: 不可重试错误(auth/bad-request/permission/not-found)
立即抛出不再静默重试, 避免单个 skill 烧光配额; 瞬时错误(429/5xx/超时/连接)重试。
"""
import httpx
import openai
import pytest

from src.llm.client import LLMClient, _is_retryable


def _req():
    return httpx.Request("POST", "https://example.com")


def _resp(code):
    return httpx.Response(code, request=_req())


def _status_err(cls, code):
    return cls("err", response=_resp(code), body=None)


@pytest.mark.parametrize("exc,expected", [
    (_status_err(openai.AuthenticationError, 401), False),
    (_status_err(openai.BadRequestError, 400), False),
    (_status_err(openai.PermissionDeniedError, 403), False),
    (_status_err(openai.NotFoundError, 404), False),
    (_status_err(openai.UnprocessableEntityError, 422), False),
    (_status_err(openai.RateLimitError, 429), True),
    (_status_err(openai.InternalServerError, 500), True),
    (_status_err(openai.InternalServerError, 503), True),
    (openai.APITimeoutError(request=_req()), True),
    (ValueError("not an api error"), False),
])
def test_is_retryable_classification(exc, expected):
    assert _is_retryable(exc) is expected


def _make_client(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-dummy")
    monkeypatch.setenv("LLM_PROVIDER", "codex")
    return LLMClient()


def test_complete_text_fails_fast_on_401(monkeypatch):
    """401 鉴权错误: 只调一次, 立即上抛, 不重试。"""
    client = _make_client(monkeypatch)
    calls = {"n": 0}

    def boom(system, user):
        calls["n"] += 1
        raise _status_err(openai.AuthenticationError, 401)

    monkeypatch.setattr(client, "_call_once", boom)
    with pytest.raises(openai.AuthenticationError):
        client.complete_text("sys", "usr")
    assert calls["n"] == 1


def test_complete_text_retries_on_429(monkeypatch):
    """429 限流: 重试, 第二次成功后返回。"""
    client = _make_client(monkeypatch)
    monkeypatch.setattr("time.sleep", lambda *_: None)
    calls = {"n": 0}

    def flaky(system, user):
        calls["n"] += 1
        if calls["n"] < 2:
            raise _status_err(openai.RateLimitError, 429)
        return "## ok\n\n正文足够长以满足最小字符阈值的形态校验要求, 避免被当成空文本。"

    monkeypatch.setattr(client, "_call_once", flaky)
    text = client.complete_text("sys", "usr")
    assert text.startswith("## ok")
    assert calls["n"] == 2


def test_complete_text_retries_empty_then_ok(monkeypatch):
    """空文本(RuntimeError)仍按瞬时处理重试。"""
    client = _make_client(monkeypatch)
    monkeypatch.setattr("time.sleep", lambda *_: None)
    calls = {"n": 0}

    def flaky(system, user):
        calls["n"] += 1
        if calls["n"] < 2:
            return "   "  # 空白文本
        return "## ok\n\n正文足够长以满足最小字符阈值的形态校验要求, 避免被当成空文本。"

    monkeypatch.setattr(client, "_call_once", flaky)
    text = client.complete_text("sys", "usr")
    assert text.startswith("## ok")
    assert calls["n"] == 2

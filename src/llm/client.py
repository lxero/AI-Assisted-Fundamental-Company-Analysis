"""LLM client supporting multiple providers:
- "codex"    (Responses API, default — OpenAI/Codex/中转兼容)
- "deepseek" (Chat Completions API — https://api.deepseek.com)
- "ark"      (Chat Completions API — 火山方舟 coding 中转)
- "xfyun"    (Chat Completions API — 讯飞星火 Coding MaaS, xopglm51, 200k)
切换方式：环境变量 LLM_PROVIDER=xfyun，或构造时 LLMClient(provider="xfyun")。
"""
from __future__ import annotations
import os, json, time
from typing import Any
from dotenv import load_dotenv

load_dotenv()

try:
    from openai import OpenAI
except ImportError as e:
    raise SystemExit("Please pip install openai") from e


def _read_codex_auth():
    """Fallback: read API key from ~/.codex/auth.json if env not set."""
    path = os.path.expanduser("~/.codex/auth.json")
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            return data.get("OPENAI_API_KEY")
        except Exception:
            return None
    return None


PROVIDERS = {
    "codex": {
        "base_url": "https://api.apikey.fun",
        "default_model": "gpt-5.5",
        "api_key_env": "OPENAI_API_KEY",
        "api_style": "responses",
    },
    "deepseek": {
        "base_url": "https://api.deepseek.com",
        "default_model": "deepseek-v4-pro",
        "api_key_env": "DEEPSEEK_API_KEY",
        "api_style": "chat",
    },
    "ark": {
        # 火山方舟 (Volcengine Ark Coding 中转, OpenAI 协议兼容)
        "base_url": "https://ark.cn-beijing.volces.com/api/coding/v3",
        "default_model": "ark-code-latest",
        "api_key_env": "ARK_API_KEY",
        "api_style": "chat",
    },
    "xfyun": {
        # 讯飞星火 Coding MaaS (OpenAI 协议兼容, xopglm51 上下文 200k)
        "base_url": "https://maas-coding-api.cn-huabei-1.xf-yun.com/v2",
        "default_model": "xopglm51",
        "api_key_env": "XFYUN_API_KEY",
        "api_style": "chat",
    },
}


class LLMClient:
    def __init__(self, model=None, provider=None, timeout=None):
        self.provider = (provider or os.getenv("LLM_PROVIDER", "codex")).lower()
        if self.provider not in PROVIDERS:
            raise ValueError(f"Unknown provider: {self.provider}. Choose from {list(PROVIDERS)}")
        cfg = PROVIDERS[self.provider]
        self.api_style = cfg["api_style"]

        self.api_key = os.getenv(cfg["api_key_env"])
        if not self.api_key and self.provider == "codex":
            self.api_key = _read_codex_auth()
        if not self.api_key:
            extra = " or ~/.codex/auth.json" if self.provider == "codex" else ""
            key_name = cfg["api_key_env"]
            raise SystemExit(f"{key_name} not found. Set it in .env{extra}")

        env_base = os.getenv(f"{self.provider.upper()}_BASE_URL")
        if self.provider == "codex":
            env_base = env_base or os.getenv("OPENAI_BASE_URL")
        self.base_url = env_base or cfg["base_url"]

        env_model = (
            os.getenv(f"{self.provider.upper()}_MODEL")
            or (os.getenv("MODEL_REASONING") if self.provider == "codex" else None)
        )
        self.model = model or env_model or cfg["default_model"]

        self.reasoning_effort = os.getenv("REASONING_EFFORT", "high")
        self.timeout = timeout if timeout is not None else float(os.getenv("LLM_TIMEOUT", "180"))
        self.client = OpenAI(api_key=self.api_key, base_url=self.base_url, timeout=self.timeout)

    def _call_once(self, system, user):
        if self.api_style == "responses":
            kwargs = {
                "model": self.model,
                "input": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
            }
            if any(tag in self.model.lower() for tag in ("gpt-5", "o1", "o3", "o4")):
                kwargs["reasoning"] = {"effort": self.reasoning_effort}
            resp = self.client.responses.create(**kwargs)
            return self._extract_text_responses(resp)
        resp = self.client.chat.completions.create(
            model=self.model,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        )
        return resp.choices[0].message.content or ""

    def complete_json(self, system, user, *, retries=2):
        last_err = None
        user_with_json = (
            user
            + "\n\n重要: 你的回复必须是单个合法 JSON 对象,不要包含 markdown 代码块、解释文字、前言或后记。"
        )
        for attempt in range(retries + 1):
            try:
                text = self._call_once(system, user_with_json)
                return self._parse_json_loose(text)
            except json.JSONDecodeError as e:
                last_err = e
                time.sleep(1.0)
            except Exception as e:
                last_err = e
                if attempt == retries:
                    raise
                time.sleep(1.5)
        raise RuntimeError(f"LLM JSON parse failed after retries: {last_err}")

    def complete_text(self, system, user, *, retries=2):
        last_err = None
        for attempt in range(retries + 1):
            try:
                text = self._call_once(system, user)
                if not text or not text.strip():
                    raise RuntimeError("LLM returned empty text")
                return text
            except Exception as e:
                last_err = e
                if attempt == retries:
                    raise
                time.sleep(1.5)
        raise RuntimeError(f"LLM text call failed after retries: {last_err}")

    @staticmethod
    def _extract_text_responses(resp):
        text = getattr(resp, "output_text", None)
        if text:
            return text
        parts = []
        for item in getattr(resp, "output", []) or []:
            content = getattr(item, "content", None) or []
            for c in content:
                t = getattr(c, "text", None)
                if t:
                    parts.append(t)
        return "".join(parts)

    @staticmethod
    def _parse_json_loose(text):
        s = text.strip()
        if s.startswith("```"):
            s = s.strip("`")
            if s.lower().startswith("json"):
                s = s[4:]
            s = s.strip()
        try:
            return json.loads(s)
        except json.JSONDecodeError:
            start = s.find("{")
            end = s.rfind("}")
            if start != -1 and end != -1 and end > start:
                return json.loads(s[start : end + 1])
            raise

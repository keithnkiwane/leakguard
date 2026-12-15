"""One interface, four providers. Choose with LEAKGUARD_LLM_PROVIDER = mock (default) | openai | anthropic | xai.
Keys come only from environment variables. HTTP uses the standard library (urllib); no SDKs."""
import json
import os
import urllib.request
from dataclasses import dataclass


@dataclass
class LLMResult:
    text: str
    provider: str
    model: str


class LLMError(RuntimeError):
    pass


def _post(url: str, headers: dict, payload: dict, timeout: int = 60) -> dict:
    req = urllib.request.Request(url, data=json.dumps(payload).encode(), headers={"Content-Type": "application/json", **headers}, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def _key(var: str) -> str:
    v = os.environ.get(var)
    if not v:
        raise LLMError(f"{var} is not set (keys are read from the environment only)")
    return v


class OpenAICompatible:
    """OpenAI chat completions. xAI exposes the same API shape at a different base URL."""
    name, base_url, key_var, default_model = "openai", "https://api.openai.com/v1", "OPENAI_API_KEY", "gpt-4o-mini"

    def __init__(self, model: str | None = None):
        self.model = model or self.default_model

    def complete(self, system: str, user: str) -> LLMResult:
        data = _post(f"{self.base_url}/chat/completions", {"Authorization": f"Bearer {_key(self.key_var)}"},
                     {"model": self.model, "temperature": 0,
                      "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]})
        return LLMResult(data["choices"][0]["message"]["content"], self.name, self.model)


class XAIProvider(OpenAICompatible):
    name, base_url, key_var, default_model = "xai", "https://api.x.ai/v1", "XAI_API_KEY", "grok-3-mini"


class AnthropicProvider:
    name, key_var, default_model = "anthropic", "ANTHROPIC_API_KEY", "claude-3-5-haiku-latest"

    def __init__(self, model: str | None = None):
        self.model = model or self.default_model

    def complete(self, system: str, user: str) -> LLMResult:
        data = _post("https://api.anthropic.com/v1/messages", {"x-api-key": _key(self.key_var), "anthropic-version": "2023-06-01"},
                     {"model": self.model, "max_tokens": 1000, "temperature": 0, "system": system,
                      "messages": [{"role": "user", "content": user}]})
        return LLMResult("".join(b.get("text", "") for b in data["content"]), self.name, self.model)


def get_provider(name: str | None = None, model: str | None = None):
    from .mock import MockProvider
    name = (name or os.environ.get("LEAKGUARD_LLM_PROVIDER") or "mock").lower()
    model = model or os.environ.get("LEAKGUARD_LLM_MODEL") or None
    providers = {"mock": MockProvider, "openai": OpenAICompatible, "anthropic": AnthropicProvider, "xai": XAIProvider}
    if name not in providers:
        raise LLMError(f"unknown provider {name!r}; choose one of {sorted(providers)}")
    return providers[name](model)

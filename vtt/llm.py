"""OpenAI-compatible chat client with response caching."""
from __future__ import annotations

import json
import re

from openai import OpenAI

from . import cache
from .config import Settings


class LLM:
    def __init__(self, st: Settings, api_key: str):
        self.st = st
        self.api_key = api_key
        self._client: OpenAI | None = None

    def chat(self, system: str, user: str, temperature: float = 0.2) -> str:
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        key = cache.key_of(self.st.llm_base_url, self.st.llm_model, messages, temperature)
        hit = cache.load("llm", key)
        if hit is not None:
            return hit["content"]
        if not self.api_key:
            raise RuntimeError("未配置 llm_api_key(apikey.json)")
        if self._client is None:
            self._client = OpenAI(base_url=self.st.llm_base_url, api_key=self.api_key, timeout=300)
        resp = self._client.chat.completions.create(
            model=self.st.llm_model, messages=messages, temperature=temperature)
        content = resp.choices[0].message.content or ""
        cache.store("llm", key, {"content": content, "request": messages})
        return content

    def chat_json(self, system: str, user: str, temperature: float = 0.2):
        return parse_json(self.chat(system, user, temperature))


def parse_json(text: str):
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"[\[{].*[\]}]", text, re.S)
        if not m:
            raise ValueError(f"LLM 未返回 JSON: {text[:300]}")
        return json.loads(m.group(0))

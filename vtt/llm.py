"""OpenAI-compatible chat client with response caching."""
from __future__ import annotations

import json
import re
import time

from openai import OpenAI

from . import cache, log
from .config import Settings

logger = log.get("llm")
JSON_ATTEMPTS = 3


class LLM:
    def __init__(self, st: Settings, api_key: str):
        self.st = st
        self.api_key = api_key
        self._client: OpenAI | None = None

    def _call(self, messages: list[dict], temperature: float) -> tuple[str, str | None]:
        """One uncached API call -> (content, finish_reason)."""
        if not self.api_key:
            raise RuntimeError("未配置 llm_api_key(apikey.json)")
        if self._client is None:
            self._client = OpenAI(base_url=self.st.llm_base_url, api_key=self.api_key, timeout=300)
        chars = sum(len(m["content"]) for m in messages)
        logger.info("LLM 请求 model=%s 输入 %d 字符", self.st.llm_model, chars)
        t0 = time.monotonic()
        try:
            resp = self._client.chat.completions.create(
                model=self.st.llm_model, messages=messages, temperature=temperature)
        except Exception:
            logger.exception("LLM 请求异常 (%.1fs, 输入 %d 字符)", time.monotonic() - t0, chars)
            raise
        choice = resp.choices[0]
        content = choice.message.content or ""
        logger.info("LLM 响应 %.1fs finish_reason=%s 输出 %d 字符 usage=%s",
                    time.monotonic() - t0, choice.finish_reason, len(content), resp.usage)
        if not content:
            logger.warning("LLM 返回空内容 finish_reason=%s message=%r",
                           choice.finish_reason, choice.message.model_dump())
        return content, choice.finish_reason

    def _key(self, messages, temperature) -> str:
        return cache.key_of(self.st.llm_base_url, self.st.llm_model, messages, temperature)

    def chat(self, system: str, user: str, temperature: float = 0.2) -> str:
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        key = self._key(messages, temperature)
        hit = cache.load("llm", key)
        if hit is not None and hit["content"]:
            logger.debug("LLM 缓存命中 %s", key[:8])
            return hit["content"]
        content, _ = self._call(messages, temperature)
        if content:  # never cache an empty reply, it would be replayed forever
            cache.store("llm", key, {"content": content, "request": messages})
        return content

    def chat_json(self, system: str, user: str, temperature: float = 0.2):
        """Chat and parse JSON. Only replies that parse are cached; bad ones are dumped and retried."""
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        key = self._key(messages, temperature)
        hit = cache.load("llm", key)
        if hit is not None and hit["content"]:
            try:
                data = parse_json(hit["content"])
                logger.debug("LLM 缓存命中 %s", key[:8])
                return data
            except ValueError:
                logger.warning("缓存 %s 中的响应不是合法 JSON,忽略并重新请求", key[:8])
        err = ""
        for attempt in range(1, JSON_ATTEMPTS + 1):
            content, finish = self._call(messages, temperature)
            try:
                data = parse_json(content)
            except ValueError as e:
                path = log.dump("llm_bad_json", {
                    "model": self.st.llm_model, "base_url": self.st.llm_base_url, "attempt": attempt,
                    "finish_reason": finish, "error": str(e), "response": content, "request": messages})
                err = f"{e} (finish_reason={finish}, 详情见 {path})"
                logger.error("第 %d/%d 次未得到合法 JSON: %s", attempt, JSON_ATTEMPTS, err)
                continue
            cache.store("llm", key, {"content": content, "request": messages})
            return data
        raise ValueError(f"LLM 连续 {JSON_ATTEMPTS} 次未返回有效 JSON: {err}")


def parse_json(text: str):
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    if not text:
        raise ValueError("LLM 返回内容为空")
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"[\[{].*[\]}]", text, re.S)
        if not m:
            raise ValueError(f"LLM 未返回 JSON: {text[:300]}")
        try:
            return json.loads(m.group(0))
        except json.JSONDecodeError as e:
            raise ValueError(f"LLM 返回的 JSON 无法解析({e}): {text[:300]}")

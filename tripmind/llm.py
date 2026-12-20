"""LLM 抽象層：Anthropic / OpenAI / Gemini / 無（離線）。只用標準函式庫，不需安裝 SDK。

提供三種能力：
  complete()   一般文字生成
  json()       JSON 結構化輸出（Gemini/OpenAI 使用原生 JSON mode）
  run_tools()  Function / Tool Calling 迴圈：模型決定要呼叫哪個工具，程式執行後把結果回填，直到模型不再呼叫工具
"""
from __future__ import annotations

import json
import re
from typing import Callable

from . import config
from .util import http_json

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"


class LLM:
    def __init__(self) -> None:
        if config.key("ANTHROPIC_API_KEY"):
            self.provider = "anthropic"
        elif config.key("OPENAI_API_KEY"):
            self.provider = "openai"
        elif config.key("GEMINI_API_KEY"):
            self.provider = "gemini"
        else:
            self.provider = None

    @property
    def available(self) -> bool:
        return self.provider is not None

    @property
    def model(self) -> str:
        default = {"anthropic": "claude-sonnet-5-5", "openai": "gpt-4o-mini", "gemini": "gemini-3.1-flash-lite"}
        return config.key("TRIPMIND_MODEL") or default.get(self.provider, "")

    # ------------------------------------------------------------------ 文字 / JSON
    def complete(self, system: str, user: str, max_tokens: int = 1200, json_mode: bool = False) -> str:
        if self.provider == "anthropic":
            r = http_json(
                "https://api.anthropic.com/v1/messages",
                {"model": self.model, "max_tokens": max_tokens, "system": system,
                 "messages": [{"role": "user", "content": user}]},
                {"x-api-key": config.key("ANTHROPIC_API_KEY"), "anthropic-version": "2023-06-01"}, timeout=60)
            return "".join(b.get("text", "") for b in r.get("content", []))
        if self.provider == "openai":
            body = {"model": self.model, "max_tokens": max_tokens,
                    "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
            if json_mode:
                body["response_format"] = {"type": "json_object"}
            r = http_json("https://api.openai.com/v1/chat/completions", body,
                          {"Authorization": f"Bearer {config.key('OPENAI_API_KEY')}"}, timeout=60)
            return r["choices"][0]["message"]["content"]
        if self.provider == "gemini":
            gen = {"maxOutputTokens": max_tokens}
            if json_mode:
                gen["responseMimeType"] = "application/json"
            r = http_json(GEMINI_URL.format(model=self.model),
                          {"systemInstruction": {"parts": [{"text": system}]},
                           "contents": [{"role": "user", "parts": [{"text": user}]}], "generationConfig": gen},
                          {"x-goog-api-key": config.key("GEMINI_API_KEY")}, timeout=60)
            return "".join(p.get("text", "") for p in r["candidates"][0]["content"]["parts"])
        raise RuntimeError("No LLM provider configured")

    def json(self, system: str, user: str) -> dict | None:
        """要求模型回 JSON；解析失敗或無 LLM 時回 None，由呼叫端走 fallback。"""
        if not self.available:
            return None
        try:
            text = self.complete(system + "\n只輸出一個 JSON 物件，不要任何其他文字。", user, json_mode=True)
            m = re.search(r"\{.*\}", text, re.S)
            return json.loads(m.group(0)) if m else None
        except Exception:
            return None

    # ------------------------------------------------------------------ Tool Calling
    def run_tools(self, system: str, user: str, tools: list[dict], handler: Callable[[str, dict], dict],
                  max_steps: int = 8) -> int:
        """tools: [{name, description, parameters(JSON Schema)}]；handler(name, args) -> 可 JSON 化的結果。
        回傳模型實際發出的工具呼叫次數。沒有 LLM 或呼叫失敗時丟例外，由呼叫端 fallback。"""
        fn = {"gemini": self._tools_gemini, "anthropic": self._tools_anthropic, "openai": self._tools_openai}.get(self.provider)
        if not fn:
            raise RuntimeError("No LLM provider configured")
        return fn(system, user, tools, handler, max_steps)

    def _tools_gemini(self, system, user, tools, handler, max_steps) -> int:
        decl = [{"name": t["name"], "description": t["description"], "parameters": t["parameters"]} for t in tools]
        contents = [{"role": "user", "parts": [{"text": user}]}]
        calls = 0
        for _ in range(max_steps):
            r = http_json(GEMINI_URL.format(model=self.model),
                          {"systemInstruction": {"parts": [{"text": system}]}, "contents": contents,
                           "tools": [{"functionDeclarations": decl}]},
                          {"x-goog-api-key": config.key("GEMINI_API_KEY")}, timeout=60)
            content = r["candidates"][0]["content"]
            fcs = [p["functionCall"] for p in content.get("parts", []) if "functionCall" in p]
            if not fcs:
                return calls
            contents.append(content)  # 原樣保留（含 thought signature），Gemini 3 系列要求回傳
            resp = []
            for fc in fcs:
                calls += 1
                resp.append({"functionResponse": {"name": fc["name"],
                                                  "response": {"result": _safe(handler, fc["name"], fc.get("args", {}))}}})
            contents.append({"role": "user", "parts": resp})
        return calls

    def _tools_anthropic(self, system, user, tools, handler, max_steps) -> int:
        decl = [{"name": t["name"], "description": t["description"], "input_schema": t["parameters"]} for t in tools]
        msgs = [{"role": "user", "content": user}]
        calls = 0
        for _ in range(max_steps):
            r = http_json("https://api.anthropic.com/v1/messages",
                          {"model": self.model, "max_tokens": 1500, "system": system, "messages": msgs, "tools": decl},
                          {"x-api-key": config.key("ANTHROPIC_API_KEY"), "anthropic-version": "2023-06-01"}, timeout=60)
            uses = [b for b in r.get("content", []) if b.get("type") == "tool_use"]
            if not uses:
                return calls
            msgs.append({"role": "assistant", "content": r["content"]})
            results = []
            for u in uses:
                calls += 1
                results.append({"type": "tool_result", "tool_use_id": u["id"],
                                "content": json.dumps(_safe(handler, u["name"], u.get("input", {})), ensure_ascii=False)})
            msgs.append({"role": "user", "content": results})
        return calls

    def _tools_openai(self, system, user, tools, handler, max_steps) -> int:
        decl = [{"type": "function", "function": {"name": t["name"], "description": t["description"], "parameters": t["parameters"]}}
                for t in tools]
        msgs = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        calls = 0
        for _ in range(max_steps):
            r = http_json("https://api.openai.com/v1/chat/completions",
                          {"model": self.model, "messages": msgs, "tools": decl},
                          {"Authorization": f"Bearer {config.key('OPENAI_API_KEY')}"}, timeout=60)
            msg = r["choices"][0]["message"]
            tcs = msg.get("tool_calls") or []
            if not tcs:
                return calls
            msgs.append(msg)
            for tc in tcs:
                calls += 1
                args = json.loads(tc["function"].get("arguments") or "{}")
                msgs.append({"role": "tool", "tool_call_id": tc["id"],
                             "content": json.dumps(_safe(handler, tc["function"]["name"], args), ensure_ascii=False)})
        return calls


def _safe(handler: Callable[[str, dict], dict], name: str, args: dict) -> dict:
    """工具執行錯誤要回報給模型，而不是讓整個流程中斷。"""
    try:
        return handler(name, dict(args))
    except Exception as e:  # noqa: BLE001
        return {"error": f"{type(e).__name__}: {e}"}

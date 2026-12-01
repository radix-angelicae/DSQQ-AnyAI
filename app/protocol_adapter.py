"""L3 网关的协议适配：对 AstrBot 只暴露 OpenAI 兼容 /v1/chat/completions。

对内支持 OpenAI 兼容端点与 Anthropic 原生 /v1/messages；工具和图片只做形状转换，
不解析语义。流式 SSE 采用「首包缓冲」：上游吐出第一个有意义 chunk 之前，额度错误
仍可以无痕换池，不会让用户看到半句话。
"""
from __future__ import annotations

import base64
import copy
import json
import re
import time
from typing import Iterator
from urllib.parse import urlparse

import quota_ledger


def _json_bytes(obj: dict) -> bytes:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def _endpoint(route: dict) -> str:
    base = str(route.get("base_url") or "").rstrip("/")
    protocol = str(route.get("protocol") or "openai")
    if protocol == "anthropic":
        if base.endswith("/v1/messages"):
            return base
        if base.endswith("/v1"):
            return base + "/messages"
        return base + "/v1/messages"
    if base.endswith("/chat/completions"):
        return base
    return base + "/chat/completions"


def _headers(route: dict, protocol: str) -> dict:
    key = str(route.get("key") or "")
    h = {"Content-Type": "application/json", "Accept": "text/event-stream" if False else "application/json"}
    if protocol == "anthropic":
        h["x-api-key"] = key
        h["anthropic-version"] = "2023-06-01"
    elif key:
        h["Authorization"] = "Bearer " + key
    return h


def _text_from_content(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        out = []
        for part in content:
            if isinstance(part, dict) and part.get("type") in (None, "text", "input_text"):
                out.append(str(part.get("text") or part.get("content") or ""))
            elif isinstance(part, str):
                out.append(part)
        return "".join(out)
    return "" if content is None else str(content)


def _has_image_content(content) -> bool:
    return isinstance(content, list) and any(
        isinstance(p, dict) and str(p.get("type", "")).lower() in ("image_url", "image", "input_image")
        for p in content)


def _anthropic_blocks(content) -> list:
    if isinstance(content, str):
        return [{"type": "text", "text": content}]
    if not isinstance(content, list):
        return [{"type": "text", "text": _text_from_content(content)}]
    blocks = []
    for part in content:
        if not isinstance(part, dict):
            blocks.append({"type": "text", "text": str(part)})
            continue
        typ = str(part.get("type") or "text").lower()
        if typ in ("text", "input_text"):
            blocks.append({"type": "text", "text": str(part.get("text") or part.get("content") or "")})
        elif typ in ("image_url", "image", "input_image"):
            img = part.get("image_url") or part.get("url") or part.get("source") or ""
            if isinstance(img, dict):
                img = img.get("url") or ""
            url = str(img)
            m = re.match(r"^data:(image/[a-zA-Z0-9.+-]+);base64,(.*)$", url, re.S)
            if m:
                blocks.append({"type": "image", "source": {
                    "type": "base64", "media_type": m.group(1), "data": m.group(2)}})
            elif url:
                blocks.append({"type": "image", "source": {"type": "url", "url": url}})
    return blocks or [{"type": "text", "text": ""}]


def _tools_to_anthropic(tools) -> list:
    out = []
    if not isinstance(tools, list):
        return out
    for t in tools:
        if not isinstance(t, dict):
            continue
        fn = t.get("function") if isinstance(t.get("function"), dict) else t
        name = fn.get("name") or t.get("name")
        if not name:
            continue
        out.append({"name": name, "description": str(fn.get("description") or ""),
                    "input_schema": fn.get("parameters") or fn.get("input_schema") or {"type": "object"}})
    return out


def _openai_payload(route: dict, body: dict) -> dict:
    payload = copy.deepcopy(body or {})
    payload["model"] = route["model"]
    messages = payload.get("messages")
    if isinstance(messages, list):
        clean = []
        for msg in messages:
            if not isinstance(msg, dict):
                clean.append(msg)
                continue
            m = copy.deepcopy(msg)
            c = m.get("content")
            # 纯文字 content 数组还原成字符串；当初免费文本模型「收不到 user」就栽在数组上。
            # 真带图才保留数组，并由 capable() 保证只发给 vision 路由。
            if isinstance(c, list) and not _has_image_content(c):
                m["content"] = _text_from_content(c)
            clean.append(m)
        payload["messages"] = clean
    return payload


def _anthropic_payload(route: dict, body: dict) -> dict:
    messages = body.get("messages") if isinstance(body, dict) else []
    messages = messages if isinstance(messages, list) else []
    system_parts, out = [], []
    for msg in messages:
        if not isinstance(msg, dict):
            continue
        role = msg.get("role")
        if role == "system":
            system_parts.append(_text_from_content(msg.get("content")))
            continue
        if role == "tool" or msg.get("tool_call_id"):
            out.append({"role": "user", "content": [{
                "type": "tool_result",
                "tool_use_id": str(msg.get("tool_call_id") or msg.get("id") or "tool"),
                "content": _text_from_content(msg.get("content")),
            }]})
            continue
        arole = "assistant" if role == "assistant" else "user"
        blocks = _anthropic_blocks(msg.get("content"))
        calls = msg.get("tool_calls")
        if isinstance(calls, list) and arole == "assistant":
            for call in calls:
                if not isinstance(call, dict):
                    continue
                fn = call.get("function") if isinstance(call.get("function"), dict) else {}
                args = fn.get("arguments")
                if isinstance(args, str):
                    try:
                        args = json.loads(args or "{}")
                    except ValueError:
                        args = {"raw": args}
                blocks.append({"type": "tool_use", "id": str(call.get("id") or "tool"),
                               "name": str(fn.get("name") or call.get("name") or "tool"),
                               "input": args if isinstance(args, dict) else {}})
        out.append({"role": arole, "content": blocks})
    payload = {"model": route["model"], "messages": out,
               "max_tokens": int(body.get("max_tokens") or body.get("max_completion_tokens") or 1024),
               "stream": bool(body.get("stream"))}
    if system_parts:
        payload["system"] = "\n\n".join(x for x in system_parts if x)
    tools = _tools_to_anthropic(body.get("tools") or body.get("functions"))
    if tools:
        payload["tools"] = tools
    if isinstance(body.get("temperature"), (int, float)):
        payload["temperature"] = body["temperature"]
    if isinstance(body.get("top_p"), (int, float)):
        payload["top_p"] = body["top_p"]
    if body.get("stop"):
        payload["stop_sequences"] = [body["stop"]] if isinstance(body["stop"], str) else list(body["stop"])
    return payload


def build_request(route: dict, body: dict, *, stream: bool | None = None) -> tuple[str, dict, bytes]:
    """返回 (url, headers, payload_bytes)。"""
    protocol = str(route.get("protocol") or "openai")
    b = copy.deepcopy(body or {})
    if stream is not None:
        b["stream"] = bool(stream)
    payload = _anthropic_payload(route, b) if protocol == "anthropic" else _openai_payload(route, b)
    headers = _headers(route, protocol)
    if payload.get("stream"):
        headers["Accept"] = "text/event-stream"
    return _endpoint(route), headers, _json_bytes(payload)


def extract_text(data: dict, protocol: str = "openai") -> str:
    if not isinstance(data, dict):
        return ""
    if protocol == "anthropic":
        return "".join(str(b.get("text") or "") for b in (data.get("content") or [])
                       if isinstance(b, dict))
    choices = data.get("choices") or []
    if isinstance(choices, list) and choices and isinstance(choices[0], dict):
        msg = choices[0].get("message") or {}
        if isinstance(msg, dict):
            c = msg.get("content")
            if isinstance(c, str):
                return c
            if isinstance(c, list):
                return "".join(str(x.get("text") or "") for x in c if isinstance(x, dict))
    return ""


def _finish_reason(stop_reason: str) -> str:
    return {"end_turn": "stop", "max_tokens": "length", "tool_use": "tool_calls",
            "stop_sequence": "stop"}.get(stop_reason, "stop")


def response_to_openai(route: dict, data: dict) -> dict:
    """把非流式上游响应统一成 OpenAI chat.completion 结构。"""
    protocol = str(route.get("protocol") or "openai")
    if protocol != "anthropic":
        return data
    created = int(time.time())
    rid = data.get("id") or "chatcmpl-router"
    content = extract_text(data, "anthropic")
    stop = str(data.get("stop_reason") or "end_turn")
    tool_uses = [b for b in (data.get("content") or [])
                 if isinstance(b, dict) and b.get("type") == "tool_use"]
    message = {"role": "assistant", "content": content}
    if tool_uses:
        message["tool_calls"] = [{"id": str(b.get("id") or "tool"), "type": "function",
                                 "function": {"name": str(b.get("name") or "tool"),
                                              "arguments": json.dumps(b.get("input") or {},
                                                                      ensure_ascii=False)}}
                                for b in tool_uses]
    return {"id": rid, "object": "chat.completion", "created": created,
            "model": route["model"],
            "choices": [{"index": 0, "message": message,
                         "finish_reason": _finish_reason(stop)}],
            "usage": data.get("usage") or {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}}


def _sse_events(fp) -> Iterator[tuple[str, str]]:
    event, data_lines = "", []
    for raw in fp:
        if isinstance(raw, bytes):
            line = raw.decode("utf-8", "replace")
        else:
            line = str(raw)
        line = line.rstrip("\r\n")
        if line.startswith("event:"):
            event = line[6:].strip()
        elif line.startswith("data:"):
            data_lines.append(line[5:].strip())
        elif line == "":
            if data_lines:
                yield event, "\n".join(data_lines)
            event, data_lines = "", []
    if data_lines:
        yield event, "\n".join(data_lines)


def _openai_chunk(route: dict, delta: dict, finish=None) -> bytes:
    chunk = {"id": "chatcmpl-router", "object": "chat.completion.chunk",
             "created": int(time.time()), "model": route["model"],
             "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}
    return b"data: " + _json_bytes(chunk) + b"\n\n"


DONE = b"data: [DONE]\n\n"


def _sse_error(data: dict) -> quota_ledger.UpstreamFailure | None:
    if not isinstance(data, dict) or not data.get("error"):
        return None
    err = data["error"] if isinstance(data["error"], dict) else {}
    # 各家把状态码放在不同位置：Gemini 在顶层，OpenAI 兼容端点塞在 error 里。
    raw_status = data.get("status", err.get("status", err.get("code")))
    try:
        status = int(raw_status) if 400 <= int(raw_status) < 600 else 200
    except (TypeError, ValueError):
        status = 200
    raw = _json_bytes(data)
    cls, msg, retry_after, reset_at = quota_ledger.classify(status, {}, raw)
    return quota_ledger.UpstreamFailure(cls, status, msg or "上游流式错误",
                                        body=raw, retry_after=retry_after, reset_at=reset_at)


def adapt_stream(route: dict, fp) -> Iterator[bytes]:
    """把上游 SSE 转成 OpenAI SSE；吐第一块之前遇到额度错误会抛异常，便于换池。"""
    protocol = str(route.get("protocol") or "openai")
    buffered: list[bytes] = []
    started = False
    done = False
    for event, data_str in _sse_events(fp):
        if data_str == "[DONE]":
            if not started:
                buffered.append(DONE)
                yield from buffered
            else:
                yield DONE
            return
        try:
            data = json.loads(data_str)
        except ValueError:
            continue
        err = _sse_error(data)
        if err:
            raise err
        out: list[bytes] = []
        meaningful = False
        if protocol == "anthropic":
            typ = event or str(data.get("type") or "")
            if typ in ("content_block_delta", "content_block_start"):
                delta = data.get("delta") or {}
                text = str(delta.get("text") or delta.get("partial_json") or "")
                if text:
                    out.append(_openai_chunk(route, {"content": text}))
                    meaningful = True
            elif typ == "message_delta":
                stop = str((data.get("delta") or {}).get("stop_reason") or "")
                if stop:
                    out.append(_openai_chunk(route, {}, _finish_reason(stop)))
                    meaningful = True
            elif typ == "message_stop":
                out.append(DONE)
                meaningful = True
                done = True
        else:
            choices = data.get("choices") or []
            if isinstance(choices, list) and choices and isinstance(choices[0], dict):
                ch = choices[0]
                delta = ch.get("delta") if isinstance(ch.get("delta"), dict) else {}
                finish = ch.get("finish_reason")
                if delta or finish:
                    out.append(_openai_chunk(route, delta, finish))
                    meaningful = bool(delta.get("content") or delta.get("tool_calls") or finish)
                if not meaningful:
                    # role-only 等前导 chunk 先攒着，和第一块有意义内容一起发
                    out = [_openai_chunk(route, delta, finish)]
        for item in out:
            if not started:
                buffered.append(item)
            else:
                yield item
        if meaningful and not started:
            started = True
            yield from buffered
            buffered = []
        elif meaningful and done:
            return
    if not started and buffered:
        yield from buffered
    elif not done:
        yield DONE

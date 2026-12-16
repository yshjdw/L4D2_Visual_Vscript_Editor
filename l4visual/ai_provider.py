"""Editor AI profiles and synchronous native API adapters. Call complete() off the GUI thread."""
from __future__ import annotations

import hashlib
import http.client
import json
import re
import socket
import ssl
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .ai_credentials import get_api_key, set_api_key
from .display_profile import current_profile


# base URL, preset model IDs, supported reasoning levels for those IDs.
PRESETS = {
    "deepseek": ("https://api.deepseek.com", ("deepseek-flash", "deepseek-v4-pro"), ("none", "low", "high", "max")),
    "kimi": ("https://api.moonshot.cn/v1", ("kimi-k3.1-pro", "kimi-k3"), ("low", "high", "max")),
    "openai": ("https://api.openai.com/v1", ("gpt-5.4-mini", "gpt-5.4"), ("none", "low", "medium", "high", "xhigh")),
    "claude": (
        "https://api.anthropic.com/v1",
        ("claude-sonnet-4-6", "claude-opus-4-6"),
        ("none", "low", "medium", "high", "max"),
    ),
    "gemini": (
        "https://generativelanguage.googleapis.com/v1beta",
        ("gemini-3.5-flash-lite",),
        ("minimal", "low", "medium", "high"),
    ),
    "custom": ("", (), ("none", "minimal", "low", "medium", "high", "xhigh", "max")),
}


def _tr(zh, en):
    return en if current_profile().language == "en" else zh


class ProviderError(RuntimeError):
    """Safe for presentation. Never include request data, headers or server error bodies."""


def default_config(provider="deepseek"):
    base, models, _ = PRESETS[provider]
    return dict(
        provider=provider,
        base_url=base,
        model=models[0] if models else "",
        stream=True,
        supports_tools=True,
        tools_verified=False,
        effort="",
        top_k=0,
        model_kwargs={},
        extra_body={},
        templates={
            "build": _tr(
                "用原生积木搭建，简述改动、触发方法和预期结果。", "Use native blocks. Summarize edits, triggers and expected results."
            ),
            "logic": _tr(
                "从入口开始，按执行顺序讲解关键积木和分支。", "Start at the entry point. Explain blocks and branches in execution order."
            ),
            "api": _tr(
                "根据本地资料讲解签名、参数、返回值和出处。", "Explain the signature, arguments and return value. Cite local sources."
            ),
        },
    )


def _settings_key(provider, base, model):
    return f"ai/{provider}/profiles/" + hashlib.sha256((base + "\n" + model).encode()).hexdigest()


def load_config(preferences, provider=None, model=None, base_url=None):
    provider = provider or preferences.value("ai/provider", "deepseek")
    if provider not in PRESETS:
        provider = "deepseek"
    config = default_config(provider)
    if provider == "custom":
        config["base_url"] = (
            (base_url if base_url is not None else preferences.value("ai/custom/base", "")).strip().rstrip("/")
        )
    if model is None:
        model = preferences.value(f"ai/{provider}/model", config["model"])
    config["model"] = model
    key = _settings_key(provider, config["base_url"], model)
    try:
        saved = json.loads(preferences.value(key, "{}"))
        if isinstance(saved, dict):
            for name in config.keys() - {"base_url", "model", "provider"}:
                if name in saved:
                    config[name] = saved[name]
    except (TypeError, ValueError):
        pass
    return config


def save_config(preferences, config):
    validate_config(config)
    p, model = config["provider"], config["model"].strip()
    base = config["base_url"].strip().rstrip("/")
    profile = {name: config[name] for name in default_config(p).keys() - {"provider", "model", "base_url"}}
    preferences.setValue(_settings_key(p, base, model), json.dumps(profile, ensure_ascii=False))
    preferences.setValue(f"ai/{p}/model", model)
    if p == "custom":
        preferences.setValue("ai/custom/base", base)
    preferences.setValue("ai/provider", p)
    preferences.sync()


def efforts(provider, model):
    _, models, levels = PRESETS[provider]
    return levels if provider == "custom" or model in models else ()


def allows_top_k(provider, model):
    return provider == "custom" or (provider == "claude" and model in PRESETS["claude"][1])


_RESERVED = {
    "model",
    "messages",
    "tools",
    "stream",
    "stream_options",
    "system",
    "contents",
    "systeminstruction",
    "toolchoice",
    "toolconfig",
    "functions",
    "functioncall",
    "paralleltoolcalls",
    "input",
    "instructions",
    "apikey",
    "xapikey",
    "authorization",
    "headers",
    "baseurl",
    "extrabody",
    "modelkwargs",
    "n",
}


def _field(name):
    return name.replace("_", "").replace("-", "").lower()


def _no_credentials(obj):
    if isinstance(obj, dict):
        for k, v in obj.items():
            if _field(k) in {"apikey", "xapikey", "xgoogapikey", "authorization", "accesstoken", "authtoken"}:
                raise ValueError(_tr("密钥只能填入 API Key 栏。", "Use the API Key field for credentials."))
            _no_credentials(v)
    elif isinstance(obj, list):
        for item in obj:
            _no_credentials(item)


def validate_config(c):
    p, model = c["provider"], c["model"].strip()
    base = c["base_url"].strip().rstrip("/")
    parsed = urlsplit(base)
    if (
        not parsed.hostname
        or parsed.username is not None
        or parsed.query
        or parsed.fragment
        or re.search(r"[\s\\?#]", base)
        or not base.isascii()
        or parsed.port == 0
        or (
            parsed.scheme != "https"
            and not (parsed.scheme == "http" and parsed.hostname in {"localhost", "127.0.0.1", "::1"})
        )
        or (p != "custom" and base != PRESETS[p][0])
    ):
        raise ValueError(
            _tr(
                "请用无认证参数的 HTTPS 地址。仅本机支持 HTTP。",
                "Use HTTPS without credentials or query parameters. HTTP is for localhost only.",
            )
        )
    if not model or (p == "gemini" and not re.fullmatch(r"[a-zA-Z0-9._-]+", model)):
        raise ValueError(_tr("请填写有效的模型 ID。", "Enter a valid model ID."))
    if c["effort"] and c["effort"] not in efforts(p, model):
        raise ValueError(_tr("该模型不支持所选思考强度。", "This model does not support that reasoning level."))
    if type(c["top_k"]) is not int or c["top_k"] < 0 or (c["top_k"] and not allows_top_k(p, model)):
        raise ValueError(_tr("该模型不支持此 top_k 值。", "Unsupported top_k value for this model."))
    seen = {_field(k) for k in _RESERVED}
    for obj in (c["model_kwargs"], c["extra_body"]):
        if not isinstance(obj, dict):
            raise ValueError(_tr("高级参数必须是 JSON 对象。", "Advanced parameters must be JSON objects."))
        _no_credentials(obj)
        for key, value in obj.items():
            field = _field(key)
            if (
                field in seen
                or field == "topk"
                or (field in {"reasoningeffort", "thinking", "outputconfig"} and c["effort"])
            ):
                raise ValueError(_tr("参数重复或由编辑器管理", "Duplicate or editor-managed parameter") + f" · {key}")
            if p != "custom" and (
                field == "chattemplate"
                or (field == "reasoningeffort" and value not in efforts(p, model))
                or (field == "reasoningeffort" and p in {"claude", "gemini"})
                or (field == "thinking" and p not in {"deepseek", "claude"})
                or (field == "generationconfig" and p != "gemini")
                or (field == "outputconfig" and p != "claude")
                or (
                    field in {"temperature", "topp", "frequencypenalty", "presencepenalty"}
                    and (p in {"kimi", "gemini"} or p == "deepseek" and c["effort"] != "none")
                )
            ):
                raise ValueError(_tr("此模型不支持该参数", "Unsupported model parameter") + f" · {key}")
            if p == "gemini" and field == "generationconfig":
                if not isinstance(value, dict) or any(
                    _field(k) in {"topk", "topp", "temperature", "thinkingconfig"} for k in value
                ):
                    raise ValueError(
                        _tr("generationConfig 含冲突或不支持的参数。", "Unsupported or conflicting generationConfig.")
                    )
            seen.add(field)
    params = {**c["model_kwargs"], **c["extra_body"]}
    effort = c["effort"] or params.get("reasoning_effort", "")
    thinking = params.get("thinking", {})
    if p in {"claude", "deepseek"} and "thinking" in params:
        types = {"enabled", "disabled", "adaptive"} if p == "claude" else {"enabled", "disabled"}
        if not isinstance(thinking, dict) or thinking.get("type") not in types:
            raise ValueError(_tr("thinking 参数无效。", "Invalid thinking setting."))
    if p == "claude":
        active = effort not in ("", "none") or thinking.get("type") in ("enabled", "adaptive")
        if ("temperature" in params and "top_p" in params) or (
            active
            and (
                c["top_k"]
                or "temperature" in params
                or not isinstance(params.get("top_p", 1), (int, float))
                or not 0.95 <= params.get("top_p", 1) <= 1
            )
        ):
            raise ValueError(_tr("Claude 的思考与采样参数冲突。", "Incompatible Claude thinking or sampling settings."))
    if (
        p == "openai"
        and model.startswith("gpt-5")
        and effort not in ("", "none")
        and ({"temperature", "top_p", "logprobs"} & params.keys())
    ):
        raise ValueError(_tr("该思考强度不支持采样参数。", "Sampling options are unsupported with this reasoning level."))
    json.dumps(c, allow_nan=False)


def assistant_message(response):
    message = {"role": "assistant", "content": response["text"]}
    if response["calls"]:
        message["tool_calls"] = [
            {
                "type": "function",
                "id": call["id"],
                "function": {"name": call["name"], "arguments": json.dumps(call["arguments"], ensure_ascii=False)},
            }
            for call in response["calls"]
        ]
    for key in ("reasoning_content", "_claude", "_gemini"):
        if key in response:
            message[key] = response[key]
    return message


def _native_messages(messages, gemini):
    result, names = [], {}
    field = "parts" if gemini else "content"
    for m in messages:
        role, text = m["role"], m.get("content") or ""
        if role == "system":
            continue
        if role == "tool":
            ident = m["tool_call_id"]
            if gemini:
                name, native_id = names[ident]
                reply = {"name": name, "response": {"result": text}}
                if native_id:
                    reply["id"] = native_id
                part = {"functionResponse": reply}
            else:
                part = {"type": "tool_result", "tool_use_id": ident, "content": text}
            if result and result[-1]["role"] == "user":
                result[-1][field].append(part)
            else:
                result.append({"role": "user", field: [part]})
            continue
        parts = m.get("_gemini" if gemini else "_claude")
        if parts is None:
            parts = [{"text": text} if gemini else {"type": "text", "text": text}] if text else []
            for tool in m.get("tool_calls", []):
                f = tool["function"]
                args = json.loads(f["arguments"])
                parts.append(
                    {"functionCall": {"name": f["name"], "args": args}}
                    if gemini
                    else {"type": "tool_use", "id": tool["id"], "name": f["name"], "input": args}
                )
        if gemini:
            calls = [part["functionCall"] for part in parts if "functionCall" in part]
            for tc, fc in zip(m.get("tool_calls", []), calls):
                names[tc["id"]] = (fc["name"], fc.get("id"))
        result.append({"role": "model" if gemini and role == "assistant" else role, field: parts})
    return result


def build_request(config, api_key, messages, tools):
    validate_config(config)
    p, model, stream = config["provider"], config["model"], config["stream"]
    base = config["base_url"].strip().rstrip("/")
    if not api_key and p != "custom":
        raise ValueError(_tr("请先在 AI 设置中填写 API Key。", "Enter an API key in AI settings first."))
    if not api_key.isascii() or re.search(r"[\x00-\x1f\x7f]", api_key):
        raise ValueError(_tr("API Key 格式无效。", "Invalid API key format."))
    headers = {"Content-Type": "application/json", "Accept": "text/event-stream" if stream else "application/json"}
    body = {**config["model_kwargs"], **config["extra_body"]}
    effort = config["effort"]
    if config["top_k"]:
        body["top_k"] = config["top_k"]
    system = "\n".join(m["content"] for m in messages if m["role"] == "system")
    functions = [t["function"] for t in tools]
    if p == "gemini":
        method = "streamGenerateContent?alt=sse" if stream else "generateContent"
        url = f"{base}/models/{model}:{method}"
        headers["x-goog-api-key"] = api_key
        body["contents"] = _native_messages(messages, True)
        if system:
            body["systemInstruction"] = {"parts": [{"text": system}]}
        if tools:
            body["tools"] = [
                {
                    "functionDeclarations": [
                        {
                            "name": f["name"],
                            "description": f.get("description", ""),
                            "parametersJsonSchema": f["parameters"],
                        }
                        for f in functions
                    ]
                }
            ]
        if effort:
            body["generationConfig"] = {
                **body.get("generationConfig", {}),
                "thinkingConfig": {"thinkingLevel": effort.upper()},
            }
    elif p == "claude":
        url = base + "/messages"
        headers.update({"x-api-key": api_key, "anthropic-version": "2023-06-01"})
        body.update(model=model, stream=stream, messages=_native_messages(messages, False))
        body.setdefault("max_tokens", 8192)
        if system:
            body["system"] = system
        if tools:
            body["tools"] = [
                {"name": f["name"], "description": f.get("description", ""), "input_schema": f["parameters"]}
                for f in functions
            ]
        if effort:
            body["thinking"] = {"type": "disabled" if effort == "none" else "adaptive"}
            if effort != "none":
                body["output_config"] = {"effort": effort}
    else:
        url = base + "/chat/completions"
        if api_key:
            headers["Authorization"] = "Bearer " + api_key
        body.update(
            model=model,
            stream=stream,
            messages=[
                {
                    k: v
                    for k, v in m.items()
                    if k in {"role", "content", "tool_calls", "tool_call_id", "name"}
                    or (k == "reasoning_content" and p in {"deepseek", "kimi", "custom"})
                }
                for m in messages
            ],
        )
        if tools:
            body["tools"] = tools
        if stream and p != "custom":
            body["stream_options"] = {"include_usage": True}
        if effort:
            if p == "deepseek":
                body["thinking"] = {"type": "disabled" if effort == "none" else "enabled"}
            if p != "deepseek" or effort != "none":
                body["reasoning_effort"] = effort
    data = json.dumps(body, ensure_ascii=False, allow_nan=False).encode()
    if len(api_key) >= 8 and api_key.encode() in data:
        raise ValueError(_tr("请求正文含 API Key，请移除后重试。", "Remove the API key from the request body."))
    return Request(url, data=data, headers=headers, method="POST")


class _NoRedirect(HTTPRedirectHandler):
    # Never forward authentication headers to a redirect target.
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _alternate_proxy(request):
    import urllib.request as network
    if not hasattr(network, "getproxies_registry") or request.type != "https":
        return None
    try:
        if network.proxy_bypass(urlsplit(request.full_url).hostname):
            return None
        old = urlsplit(network.getproxies_environment().get("https", ""))
        current = network.getproxies_registry().get("https", "")
        new = urlsplit(current)
        local = {"localhost", "127.0.0.1", "::1"}
        if (old.hostname in local and new.hostname in local and old.port != new.port
                and new.port and new.scheme == "http" and new.username is None):
            return current
    except (OSError, ValueError):
        return None
    return None


def _open(request):
    from copy import deepcopy
    from urllib.request import ProxyHandler
    from urllib.error import URLError
    alternate = _alternate_proxy(request)
    fresh = deepcopy(request) if alternate else None  # urllib mutates requests during tunneling
    try:
        return build_opener(_NoRedirect()).open(request, timeout=90)
    except URLError as exc:
        if not alternate or not isinstance(exc.reason, ConnectionRefusedError):
            raise
    return build_opener(_NoRedirect(), ProxyHandler({"https": alternate})).open(fresh, timeout=90)


def _check_cancel(cancelled):
    if cancelled():
        raise InterruptedError(_tr("请求已停止。", "Request stopped."))


def _decode_json(data):
    def unique(entries):
        obj = dict(entries)
        if len(obj) != len(entries):
            raise ValueError()
        return obj

    def invalid(value):
        raise ValueError()

    return json.loads(data, object_pairs_hook=unique, parse_constant=invalid)


def _events(response, stream, cancelled):
    if not stream:
        data = response.read(16 * 1024 * 1024)
        _check_cancel(cancelled)
        yield _decode_json(data)
        return
    size, parts = 0, []
    for line in response:
        _check_cancel(cancelled)
        size += len(line)
        if size > 16 * 1024 * 1024:
            raise ProviderError(_tr("模型响应过大。", "Model response too large."))
        line = line.rstrip(b"\r\n")
        if line.startswith(b"data:"):
            parts.append(line[5:].lstrip())
        elif not line and parts:
            data = b"\n".join(parts)
            parts.clear()
            if data == b"[DONE]":
                yield None
                return
            yield _decode_json(data)
    if parts:
        data = b"\n".join(parts)
        yield None if data == b"[DONE]" else _decode_json(data)


def _usage(p, raw):
    if not raw:
        return {}
    if p == "claude":
        cached = raw.get("cache_read_input_tokens")
        inp = raw.get("input_tokens")
        if inp is not None:
            inp += (cached or 0) + (raw.get("cache_creation_input_tokens") or 0)
        out = raw.get("output_tokens")
        total = None
    elif p == "gemini":
        inp = raw.get("promptTokenCount")
        if inp is not None:
            inp += raw.get("toolUsePromptTokenCount") or 0
        out = raw.get("candidatesTokenCount")
        if out is not None:
            out += raw.get("thoughtsTokenCount") or 0
        total = raw.get("totalTokenCount")
        cached = raw.get("cachedContentTokenCount")
    else:
        inp, out = raw.get("prompt_tokens"), raw.get("completion_tokens")
        total = raw.get("total_tokens")
        cached = raw.get("prompt_cache_hit_tokens", (raw.get("prompt_tokens_details") or {}).get("cached_tokens"))
    if total is None and inp is not None and out is not None:
        total = inp + out
    fields = dict(input_tokens=inp, output_tokens=out, total_tokens=total, cached_tokens=cached)
    return {k: v for k, v in fields.items() if type(v) is int and v >= 0}


def _call(ident, name, args):
    if isinstance(args, str):
        args = _decode_json(args)
    if not isinstance(ident, str) or not ident or not isinstance(name, str) or not name or not isinstance(args, dict):
        raise ValueError()
    return {"id": ident, "name": name, "arguments": args}


def _decode(provider, events, stream, on_text):
    chunks, calls, raw, replay = [], [], {}, {}
    finished = not stream
    blocks, pending, reasoning, parts = {}, {}, [], []
    open_blocks = set()

    def emit(text):
        if text:
            if not isinstance(text, str):
                raise ValueError()
            chunks.append(text)
            if on_text:
                on_text(text)

    for event in events:
        if event is None:
            if provider not in ("claude", "gemini"):
                finished = True
            break
        if "error" in event:
            raise ProviderError(_tr("服务返回错误，请检查模型和请求参数。", "Provider error. Check the model and parameters."))
        if provider == "claude":
            kind = event.get("type")
            raw.update(event.get("usage") or {})
            if not stream:
                blocks = dict(enumerate(event["content"]))
                for block in blocks.values():
                    if block["type"] == "text":
                        emit(block["text"])
            elif kind == "message_start":
                raw.update(event["message"].get("usage") or {})
            elif kind == "content_block_start":
                block = event["content_block"]
                if event["index"] in blocks:
                    raise ValueError()
                open_blocks.add(event["index"])
                blocks[event["index"]] = block
                if block["type"] == "text":
                    emit(block["text"])
            elif kind == "content_block_delta":
                index, delta = event["index"], event["delta"]
                if index not in open_blocks:
                    raise ValueError()
                block = blocks[index]
                if "partial_json" in delta:
                    pending[index] = pending.get(index, "") + delta["partial_json"]
                for key in ("text", "thinking", "signature"):
                    if key in delta:
                        block[key] = block.get(key, "") + delta[key]
                        if key == "text":
                            emit(delta[key])
            elif kind == "content_block_stop":
                index = event["index"]
                open_blocks.remove(index)
                if index in pending:
                    blocks[index]["input"] = _decode_json(pending.pop(index))
            elif kind == "message_stop":
                finished = True
            reason = event.get("stop_reason") or (event.get("delta") or {}).get("stop_reason")
            if reason and reason not in {"tool_use", "end_turn", "stop_sequence"}:
                raise ProviderError(_tr("模型未完成输出。", "The model could not finish its response."))
        elif provider == "gemini":
            raw.update(event.get("usageMetadata") or {})
            for candidate in event.get("candidates", [])[:1]:
                for part in candidate.get("content", {}).get("parts", []):
                    parts.append(part)
                    if not part.get("thought"):
                        emit(part.get("text"))
                    if "functionCall" in part:
                        f = part["functionCall"]
                        calls.append(_call(f.get("id") or f"gemini-{len(calls)}", f["name"], f.get("args", {})))
                if candidate.get("finishReason"):
                    if candidate["finishReason"] != "STOP":
                        raise ProviderError(_tr("Gemini 未完成输出。", "Gemini could not finish its response."))
                    finished = True
        else:
            raw.update(event.get("usage") or {})
            for choice in event.get("choices", [])[:1]:
                if choice.get("finish_reason") and choice["finish_reason"] not in {
                    "stop",
                    "tool_calls",
                    "function_call",
                }:
                    raise ProviderError(_tr("模型未完成输出。", "The model could not finish its response."))
                message = choice.get("delta") or choice.get("message") or {}
                emit(message.get("content"))
                if message.get("reasoning_content"):
                    reasoning.append(message["reasoning_content"])
                for i, tc in enumerate(message.get("tool_calls") or []):
                    call = pending.setdefault(tc.get("index", i), ["", "", ""])
                    function = tc.get("function", {})
                    call[0] += tc.get("id") or ""
                    call[1] += function.get("name") or ""
                    call[2] += function.get("arguments") or ""
    if not finished or open_blocks or (provider == "claude" and pending):
        raise ProviderError(_tr("响应中断，未执行未完成的工具调用。", "Interrupted response. Incomplete calls were discarded."))
    if provider == "claude":
        replay["_claude"] = list(blocks.values())
        for block in blocks.values():
            if block["type"] == "tool_use":
                calls.append(_call(block["id"], block["name"], block["input"]))
    elif provider == "gemini":
        replay["_gemini"] = parts
    else:
        calls = [_call(*pending[i]) for i in sorted(pending)]
        if reasoning:
            replay["reasoning_content"] = "".join(reasoning)
    if not calls and not chunks:
        raise ProviderError(_tr("服务没有返回可用内容。", "The service returned no usable content."))
    if len({c["id"] for c in calls}) != len(calls):
        raise ValueError()
    return dict(text="".join(chunks), calls=calls, usage=_usage(provider, raw), **replay)


def _network_error(exc, url, reading):
    from urllib.request import getproxies, proxy_bypass
    cause = getattr(exc, "reason", exc)
    endpoint = urlsplit(url)
    route = _tr("直连", "Direct")
    try:
        proxy = getproxies().get(endpoint.scheme)
        if proxy and not proxy_bypass(endpoint.hostname):
            parsed = urlsplit(proxy if "://" in proxy else "http://" + proxy)
            route = _tr("系统代理", "Proxy")
            if parsed.hostname in ("127.0.0.1", "::1", "localhost") and parsed.port:
                route += f" localhost:{parsed.port}"
    except (ValueError, OSError):
        route = _tr("网络", "Network")
    stage = _tr("读取响应", "Response") if reading else _tr("等待响应头", "Before response")
    reasons = [
        (TimeoutError, "TIMEOUT", _tr("等待超时", "Timed out")),
        (socket.gaierror, "DNS", _tr("域名解析失败", "Name lookup failed")),
        (ssl.SSLCertVerificationError, "TLS_CERT", _tr("证书验证失败", "Certificate rejected")),
        (ssl.SSLError, "TLS", _tr("加密连接失败", "TLS failure")),
        (ConnectionRefusedError, "REFUSED", _tr("连接被拒绝", "Connection refused")),
        (ConnectionResetError, "RESET", _tr("连接被重置", "Connection reset")),
        (http.client.HTTPException, "HTTP", _tr("响应异常或中断", "Invalid or interrupted response")),
    ]
    code, detail = next(((key, text) for cls,key,text in reasons if isinstance(cause,cls)),
                        ("NETWORK", _tr("网络连接失败", "Network failure")))
    number = getattr(cause,"winerror",None) or getattr(cause,"errno",None)
    return f"{code} {number or ''} · {detail} · {stage} · {route}"


def complete(config, api_key, messages, tools, on_text, cancelled):
    _check_cancel(cancelled)
    request = build_request(config, api_key, messages, tools)
    reading = False
    try:
        with _open(request) as response:
            reading = True
            result = _decode(
                config["provider"], _events(response, config["stream"], cancelled), config["stream"], on_text
            )
            _check_cancel(cancelled)
            return result
    except InterruptedError:
        raise
    except HTTPError as exc:
        exc.close()
        if exc.code in (401, 403):
            reason = _tr("认证或权限失败，请检查 API Key 和模型权限。", "Access denied. Check your API key and model permissions.")
        elif exc.code == 429:
            reason = _tr("请检查额度或稍后重试。", "Check quota or try again later.")
        else:
            reason = _tr("请检查服务地址、模型和参数。", "Check the endpoint, model and request parameters.")
        raise ProviderError(f"HTTP {exc.code} · {reason}") from None
    except (OSError, http.client.HTTPException) as exc:
        _check_cancel(cancelled)
        raise ProviderError(_network_error(exc, request.full_url, reading)) from None
    except (TypeError, ValueError, KeyError, AttributeError, IndexError, RecursionError):
        raise ProviderError(_tr("服务响应或工具参数格式无效。", "Invalid provider response or tool arguments.")) from None

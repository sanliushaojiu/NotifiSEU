# -*- coding: utf-8 -*-
"""LLM 接入层：统一走 OpenAI 兼容 /chat/completions，仅标准库。

设计参考 pi（earendil-works/pi）的 pi-ai：provider 预设注册表 + 统一调用入口。
密钥只落本机 sqlite（settings 表），任何接口只回掩码。

网络层说明：这台机器的 DNS 会把不可达的 IPv6 地址排在 IPv4 前面，标准库按顺序连接时
每条 IPv6 都要白等一个超时（实测 2×10 秒）。这里改成只取 IPv4 地址，等价于 curl 的
Happy Eyeballs 效果——同样的请求从 43 秒降到 1 秒级。
"""
import http.client
import json
import socket
import ssl
import time
import urllib.parse


class AIError(Exception):
    """把网络/HTTP 错误翻译成人话。"""


class _V4HTTPSConnection(http.client.HTTPSConnection):
    """只走 IPv4 的 HTTPS 连接（证书校验与 SNI 仍按域名）。"""

    def connect(self):
        try:
            infos = socket.getaddrinfo(self.host, self.port, socket.AF_INET, socket.SOCK_STREAM)
        except socket.gaierror:
            infos = []
        if not infos:
            return super().connect()
        last = None
        for fam, typ, proto, _cn, addr in infos:
            sock = None
            try:
                sock = socket.socket(fam, typ, proto)
                sock.settimeout(self.timeout)
                sock.connect(addr)
                self.sock = self._context.wrap_socket(sock, server_hostname=self.host)
                return
            except OSError as e:
                last = e
                if sock is not None:
                    sock.close()
        raise last or OSError("域名没有可用的 IPv4 地址")


def _post(url, data, headers, timeout):
    u = urllib.parse.urlsplit(url)
    path = (u.path or "/") + (("?" + u.query) if u.query else "")
    if u.scheme == "http":
        conn = http.client.HTTPConnection(u.hostname, u.port or 80, timeout=timeout)
    else:
        conn = _V4HTTPSConnection(u.hostname, u.port or 443, timeout=timeout,
                                  context=ssl.create_default_context())
    try:
        conn.request("POST", path, body=data, headers=headers)
        resp = conn.getresponse()
        return resp.status, resp.read()
    finally:
        conn.close()


def call_chat(messages, *, base_url, api_key, model, temperature=0.2,
              timeout=60, max_tokens=None, tools=None):
    """调用 OpenAI 兼容接口。返回 {text, tool_calls, finish, model, elapsed_ms, usage}。"""
    url = base_url.rstrip("/") + "/chat/completions"
    body = {"model": model, "messages": messages, "temperature": temperature}
    if max_tokens:
        body["max_tokens"] = max_tokens
    if tools:
        body["tools"] = tools
    data = json.dumps(body).encode("utf-8")
    headers = {"Content-Type": "application/json",
               "Authorization": "Bearer " + (api_key or "ollama")}
    t0 = time.time()
    try:
        status, raw = _post(url, data, headers, timeout)
    except (TimeoutError, socket.timeout):
        raise AIError("请求超时（%d 秒）。模型太慢或网络不稳，稍后再试。" % timeout)
    except socket.gaierror as e:
        raise AIError("域名解析失败（%s）。检查 base_url 是否写对。" % e)
    except ssl.SSLError as e:
        raise AIError("TLS 握手失败（%s）。可能是网络中间设备拦截。" % e)
    except OSError as e:
        raise AIError("连不上服务商（%s）。检查网络或 base_url。" % e)
    except http.client.HTTPException as e:
        raise AIError("对方返回了异常响应（%s）。" % e)
    elapsed_ms = int((time.time() - t0) * 1000)
    if status != 200:
        detail = raw.decode("utf-8", "replace")[:300]
        if status in (401, 403):
            raise AIError("密钥被服务商拒绝（HTTP %d）。检查 API Key 是否填对。%s" % (status, detail))
        if status == 404:
            raise AIError("模型或地址不存在（HTTP 404）。检查模型名与 base_url 是否配套。%s" % detail)
        if status == 429:
            raise AIError("服务商限流（HTTP 429）。稍等几秒再试。%s" % detail)
        raise AIError("服务商返回 HTTP %d：%s" % (status, detail))
    try:
        out = json.loads(raw.decode("utf-8"))
    except Exception:
        raise AIError("响应不是 JSON（服务商地址可能不对）")
    msg = ((out.get("choices") or [{}])[0].get("message")) or {}
    return {"text": msg.get("content") or "",
            "tool_calls": msg.get("tool_calls") or [],
            "finish": ((out.get("choices") or [{}])[0].get("finish_reason")) or "",
            "model": out.get("model") or model,
            "elapsed_ms": elapsed_ms,
            "usage": out.get("usage") or {}}

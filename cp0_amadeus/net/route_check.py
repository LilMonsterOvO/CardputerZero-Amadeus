"""Three-stage DNS -> TCP -> TLS endpoint diagnostics (ported from RouteCheck.java)."""
from __future__ import annotations

from dataclasses import dataclass
import socket
import ssl
import time
from urllib.parse import urlparse


@dataclass
class RouteReport:
    url: str
    host: str
    port: int
    dns_ok: bool = False
    dns_ms: float = 0.0
    resolved_ip: str = ""
    tcp_ok: bool = False
    tcp_ms: float = 0.0
    tls_ok: bool | None = None
    tls_ms: float = 0.0
    summary: str = ""


def check_endpoint(url: str, timeout: float = 3.0) -> RouteReport:
    parsed = urlparse((url or "").strip())
    host = parsed.hostname or ""
    scheme = parsed.scheme.lower()
    use_tls = scheme in ("https", "wss")
    port = parsed.port or (443 if use_tls else 80)
    rep = RouteReport(url=url, host=host, port=port)
    if not host:
        rep.summary = "地址格式无效"
        return rep

    t0 = time.perf_counter()
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        rep.dns_ms = (time.perf_counter() - t0) * 1000.0
        if not infos:
            rep.summary = "DNS 无解析结果"
            return rep
        rep.dns_ok = True
        rep.resolved_ip = str(infos[0][4][0])
    except Exception as err:
        rep.dns_ms = (time.perf_counter() - t0) * 1000.0
        rep.summary = f"DNS 失败: {err}"
        return rep

    t1 = time.perf_counter()
    sock = None
    try:
        sock = socket.create_connection((host, port), timeout=timeout)
        rep.tcp_ok = True
        rep.tcp_ms = (time.perf_counter() - t1) * 1000.0
    except Exception as err:
        rep.tcp_ms = (time.perf_counter() - t1) * 1000.0
        rep.summary = f"TCP:{port} 不通（{err}）"
        return rep

    if not use_tls:
        rep.summary = f"直连正常 (DNS {rep.dns_ms:.0f}ms / TCP {rep.tcp_ms:.0f}ms)"
        sock.close()
        return rep

    t2 = time.perf_counter()
    try:
        ctx = ssl.create_default_context()
        with ctx.wrap_socket(sock, server_hostname=host) as tls_sock:
            tls_sock.do_handshake()
        rep.tls_ok = True
        rep.tls_ms = (time.perf_counter() - t2) * 1000.0
        rep.summary = f"全通 (DNS {rep.dns_ms:.0f} / TCP {rep.tcp_ms:.0f} / TLS {rep.tls_ms:.0f}ms)"
    except Exception as err:
        rep.tls_ok = False
        rep.tls_ms = (time.perf_counter() - t2) * 1000.0
        rep.summary = f"TCP通但TLS握手失败: {err}"
    return rep

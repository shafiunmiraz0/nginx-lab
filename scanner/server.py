#!/usr/bin/env python3
"""Tiny header-scanning service for the NGINX config lab.

GET /scan?url=https://example.com
  -> fetches the target server-side (no CORS limits) and returns everything
     the Mozilla HTTP Observatory-style grader needs as JSON:
     status, redirect chain, timing, ALL response headers, parsed cookies,
     Subresource Integrity (SRI) facts from the HTML body, and an HTTP
     probe of the same URL (used for the Redirection test on HTTPS sites).
"""
import ipaddress
import json
import os
import re
import socket
import ssl
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlparse, urlunparse
from urllib.request import HTTPSHandler, HTTPRedirectHandler, Request, build_opener

TIMEOUT = 10          # seconds per target
PROBE_TIMEOUT = 8     # seconds for the http:// redirection probe
MAX_REDIRECTS = 5
MAX_BODY = 512 * 1024
PORT = int(os.environ.get("PORT", "8000"))
UA = "nginx-lab-scanner/1.0 (header grading)"

# The lab's own nginx service may be scanned (it lives inside the compose
# network and would otherwise be blocked by the SSRF guard).
LAB_HOSTS = {"nginx"}

SCRIPT_RE = re.compile(r"<script\b([^>]*)>", re.I)
ATTR_RE = re.compile(
    r"([a-zA-Z_:][-a-zA-Z0-9_:.]*)\s*=\s*(?:\"([^\"]*)\"|'([^']*)'|([^\s>]+))"
)
BARE_INTegrity_RE = re.compile(r"(?:^|\s)integrity(?=\s|$)", re.I)


class Recorder(HTTPRedirectHandler):
    """Follows redirects (up to MAX_REDIRECTS) and records the chain."""

    def __init__(self):
        self.chain = []

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if len(self.chain) >= MAX_REDIRECTS:
            raise URLError(f"more than {MAX_REDIRECTS} redirects")
        self.chain.append({"status": code, "to": newurl})
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def target_allowed(url):
    """SSRF guard: only public http(s) targets (plus the lab) may be scanned."""
    p = urlparse(url)
    if p.scheme not in ("http", "https") or not p.hostname:
        return False, "invalid URL - must start with http:// or https://"
    if p.hostname in LAB_HOSTS:
        return True, None
    try:
        port = p.port or (443 if p.scheme == "https" else 80)
    except ValueError:
        return False, "invalid URL - bad port"
    try:
        infos = socket.getaddrinfo(p.hostname, port)
    except socket.gaierror:
        return True, None  # unresolvable: let urllib produce the real error
    for info in infos:
        try:
            ip = ipaddress.ip_address(info[4][0])
        except ValueError:
            return False, "target blocked (unparsable address)"
        if not ip.is_global:
            return False, ("target blocked - private, loopback or link-local "
                           "addresses are not scannable (SSRF guard)")
    return True, None


def parse_cookies(raw_list):
    """Parse Set-Cookie headers into the flags the Cookies test needs."""
    out = []
    for sc in raw_list or []:
        parts = [p.strip() for p in sc.split(";")]
        if not parts or "=" not in parts[0]:
            continue
        cookie = {
            "name": parts[0].split("=", 1)[0],
            "secure": False,
            "httponly": False,
            "samesite": None,
            "session": True,
        }
        for attr in parts[1:]:
            low = attr.lower()
            if low == "secure":
                cookie["secure"] = True
            elif low == "httponly":
                cookie["httponly"] = True
            elif low.startswith("samesite"):
                cookie["samesite"] = (attr.split("=", 1)[1].strip()
                                      if "=" in attr else "")
            elif low.startswith("expires") or low.startswith("max-age"):
                cookie["session"] = False
        out.append(cookie)
    return out


def _tag_attrs(raw):
    attrs = {}
    for m in ATTR_RE.finditer(raw):
        attrs[m.group(1).lower()] = m.group(2) or m.group(3) or m.group(4) or ""
    if BARE_INTegrity_RE.search(raw):
        attrs.setdefault("integrity", "")
    return attrs


def analyze_body(body, content_type, base_url):
    """Extract the facts the Subresource Integrity (SRI) test needs."""
    empty = {"is_html": False, "scripts": 0, "external": 0,
             "external_insecure": 0, "external_no_sri": 0, "with_sri": 0}
    if "html" not in (content_type or "").lower():
        return empty
    text = body.decode("utf-8", "ignore")
    base = urlparse(base_url)
    stats = dict(empty, is_html=True)
    for m in SCRIPT_RE.finditer(text):
        attrs = _tag_attrs(m.group(1))
        src = (attrs.get("src") or "").strip()
        if not src:
            continue  # inline scripts cannot carry SRI
        stats["scripts"] += 1
        has_sri = "integrity" in attrs
        if has_sri:
            stats["with_sri"] += 1
        if src.startswith("//"):                      # protocol-relative
            stats["external"] += 1
            stats["external_insecure"] += 1
            if not has_sri:
                stats["external_no_sri"] += 1
        elif re.match(r"^https?://", src, re.I):
            u = urlparse(src)
            if u.scheme.lower() == "http":
                stats["external"] += 1
                stats["external_insecure"] += 1
                if not has_sri:
                    stats["external_no_sri"] += 1
            elif u.netloc.lower() != (base.netloc or "").lower():
                stats["external"] += 1                # cross-origin https
                if not has_sri:
                    stats["external_no_sri"] += 1
        # relative or same-origin absolute https -> not external
    return stats


def probe_http(url):
    """Fetch the http:// version of an https target (Redirection test)."""
    u = urlparse(url)
    http_url = urlunparse(("http", u.netloc, u.path or "/", "", u.query, ""))
    rec = Recorder()
    opener = build_opener(rec, HTTPSHandler(context=ssl.create_default_context()))
    req = Request(http_url, headers={"User-Agent": UA}, method="GET")
    try:
        resp = opener.open(req, timeout=PROBE_TIMEOUT)
        final, status = resp.geturl(), resp.status
        resp.close()
    except HTTPError as e:
        final, status = e.geturl(), e.code
    except Exception as e:
        return {"ok": False, "error": f"{type(e).__name__}: {e}"}
    return {"ok": True, "status": status, "final": final, "chain": rec.chain}


class Handler(BaseHTTPRequestHandler):
    server_version = "nginx-lab-scanner"

    def log_message(self, fmt, *args):
        print("[scan] " + (fmt % args), flush=True)

    def _json(self, obj, code=200):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path != "/scan":
            self._json({"ok": False, "error": "not found"}, 404)
            return

        url = (parse_qs(parsed.query).get("url") or [""])[0].strip()
        allowed, reason = target_allowed(url)
        if not allowed:
            code = 400 if reason.startswith("invalid") else 403
            self._json({"ok": False, "url": url, "error": reason}, code)
            return

        rec = Recorder()
        opener = build_opener(rec, HTTPSHandler(context=ssl.create_default_context()))
        req = Request(url, headers={"User-Agent": UA, "Accept": "*/*"}, method="GET")

        t0 = time.time()
        body = b""
        try:
            resp = opener.open(req, timeout=TIMEOUT)
            status, reason_s, hdrs, final = (
                resp.status, resp.reason, resp.headers, resp.geturl())
            content_type = hdrs.get("Content-Type", "")
            if status == 200 and "html" in content_type.lower():
                try:
                    body = resp.read(MAX_BODY)
                except Exception:
                    body = b""
            else:
                resp.close()
        except HTTPError as e:
            status, reason_s, hdrs, final = e.code, e.reason, e.headers, e.geturl()
            content_type = hdrs.get("Content-Type", "") if hdrs else ""
        except Exception as e:
            self._json({"ok": False, "url": url,
                        "error": f"{type(e).__name__}: {e}"})
            return
        ms = int((time.time() - t0) * 1000)

        headers = {}
        for k, v in hdrs.items():
            lk = k.lower()
            headers[lk] = headers[lk] + ", " + v if lk in headers else v

        final_scheme = urlparse(final or url).scheme
        self._json({
            "ok": True,
            "url": url,
            "final_url": final,
            "status": status,
            "reason": reason_s,
            "ms": ms,
            "redirects": rec.chain,
            "headers": headers,
            "cookies": parse_cookies(hdrs.get_all("Set-Cookie")),
            "sri": analyze_body(body, content_type, final or url),
            "http_probe": (probe_http(url) if final_scheme == "https"
                           else None),
        })


if __name__ == "__main__":
    print(f"nginx-lab scanner listening on :{PORT}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()

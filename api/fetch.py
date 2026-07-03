"""Vercel Function: безопасно получает HTML публичной страницы для WebInspector."""

from __future__ import annotations

import ipaddress
import json
import socket
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler


# Ответ оставляем ниже лимита Vercel Functions 4,5 МБ.
MAX_PAGE_SIZE = 4 * 1024 * 1024
ALLOWED_CONTENT_TYPES = {"text/html", "application/xhtml+xml", "text/plain"}


def validate_public_url(raw_url: str) -> str:
    """Проверяет схему и запрещает обращения к локальным и служебным адресам."""
    parsed = urllib.parse.urlparse(raw_url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("Разрешены только публичные адреса http:// и https://")

    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    try:
        addresses = socket.getaddrinfo(parsed.hostname, port, type=socket.SOCK_STREAM)
    except socket.gaierror as error:
        raise ValueError("Домен не найден") from error

    for address in addresses:
        ip = ipaddress.ip_address(address[4][0])
        if not ip.is_global:
            raise ValueError("Локальные и служебные адреса запрещены")
    return raw_url


class SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Повторно проверяет URL при каждом перенаправлении."""

    def redirect_request(self, request, file_pointer, code, message, headers, new_url):
        validated_url = validate_public_url(new_url)
        return super().redirect_request(
            request, file_pointer, code, message, headers, validated_url
        )


def fetch_page(url: str) -> bytes:
    """Загружает до 4 МБ HTML и приводит текст к UTF-8."""
    validated_url = validate_public_url(url)
    request = urllib.request.Request(
        validated_url,
        headers={
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 Chrome/126 Safari/537.36"
            ),
            "Accept": "text/html,application/xhtml+xml",
            "Accept-Language": "ru,en;q=0.8",
        },
    )
    opener = urllib.request.build_opener(SafeRedirectHandler())

    with opener.open(request, timeout=15) as response:
        content_type = response.headers.get_content_type()
        charset = response.headers.get_content_charset() or "utf-8"
        content = response.read(MAX_PAGE_SIZE + 1)

    if len(content) > MAX_PAGE_SIZE:
        raise ValueError("Страница превышает допустимый размер 4 МБ")
    if content_type not in ALLOWED_CONTENT_TYPES:
        raise ValueError("Адрес не ведёт на HTML-страницу")

    try:
        html = content.decode(charset, errors="replace")
    except LookupError:
        html = content.decode("utf-8", errors="replace")
    return html.encode("utf-8")


class handler(BaseHTTPRequestHandler):
    """Точка входа Python Runtime Vercel для маршрута /api/fetch."""

    def do_GET(self) -> None:
        try:
            query = urllib.parse.urlparse(self.path).query
            parameters = urllib.parse.parse_qs(query)
            url = parameters.get("url", [""])[0]
            payload = fetch_page(url)

            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(payload)
        except (ValueError, urllib.error.URLError, TimeoutError) as error:
            payload = json.dumps(
                {"error": str(error)}, ensure_ascii=False
            ).encode("utf-8")
            self.send_response(502)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(payload)

    def do_OPTIONS(self) -> None:
        self.send_response(204)
        self.send_header("Allow", "GET, OPTIONS")
        self.end_headers()

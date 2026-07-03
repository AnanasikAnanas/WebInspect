#!/usr/bin/env python3
"""Локальный сервер WebInspector: раздаёт интерфейс и безопасно получает публичные страницы."""

from __future__ import annotations

import http.server
import ipaddress
import json
import socket
import socketserver
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from pathlib import Path


PROJECT_DIR = Path(__file__).resolve().parent
MAX_PAGE_SIZE = 5 * 1024 * 1024
PORT_CANDIDATES = range(8000, 8011)


def find_interface_file() -> str:
    """Находит единственный основной HTML-файл проекта."""
    files = sorted(PROJECT_DIR.glob("WebInspector_*.html"))
    if not files:
        raise FileNotFoundError("Не найден файл WebInspector_*.html")
    return files[0].name


def validate_public_url(raw_url: str) -> str:
    """Разрешает только публичные HTTP(S)-адреса и блокирует локальную сеть."""
    parsed = urllib.parse.urlparse(raw_url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("Разрешены только адреса http:// и https://")

    try:
        addresses = socket.getaddrinfo(parsed.hostname, parsed.port or 443, type=socket.SOCK_STREAM)
    except socket.gaierror as error:
        raise ValueError("Домен не найден") from error

    for address in addresses:
        ip = ipaddress.ip_address(address[4][0])
        if not ip.is_global:
            raise ValueError("Локальные и служебные адреса запрещены")
    return raw_url


class WebInspectorHandler(http.server.SimpleHTTPRequestHandler):
    """Обслуживает приложение и маршрут /api/fetch."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(PROJECT_DIR), **kwargs)

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)

        if parsed.path == "/":
            target = "/" + urllib.parse.quote(find_interface_file())
            self.send_response(302)
            self.send_header("Location", target)
            self.end_headers()
            return

        if parsed.path == "/api/fetch":
            self.fetch_remote_page(parsed.query)
            return

        super().do_GET()

    def fetch_remote_page(self, query: str) -> None:
        """Получает HTML на стороне Python, где браузерные ограничения CORS не действуют."""
        try:
            parameters = urllib.parse.parse_qs(query)
            url = validate_public_url(parameters.get("url", [""])[0])
            request = urllib.request.Request(
                url,
                headers={
                    "User-Agent": (
                        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                        "AppleWebKit/537.36 Chrome/126 Safari/537.36"
                    ),
                    "Accept": "text/html,application/xhtml+xml",
                    "Accept-Language": "ru,en;q=0.8",
                },
            )

            with urllib.request.urlopen(request, timeout=15) as response:
                content = response.read(MAX_PAGE_SIZE + 1)
                if len(content) > MAX_PAGE_SIZE:
                    raise ValueError("Страница превышает допустимый размер 5 МБ")
                content_type = response.headers.get_content_type()
                charset = response.headers.get_content_charset() or "utf-8"

            if content_type not in {"text/html", "application/xhtml+xml", "text/plain"}:
                raise ValueError("Адрес не ведёт на HTML-страницу")

            try:
                html = content.decode(charset, errors="replace")
            except LookupError:
                html = content.decode("utf-8", errors="replace")

            payload = html.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(payload)
        except (ValueError, urllib.error.URLError, TimeoutError) as error:
            message = json.dumps({"error": str(error)}, ensure_ascii=False).encode("utf-8")
            self.send_response(502)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(message)))
            self.end_headers()
            self.wfile.write(message)

    def log_message(self, format_string: str, *args) -> None:
        print("[WebInspector] " + format_string % args)


class ReusableTCPServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


def start_server() -> None:
    """Выбирает свободный порт, открывает браузер и работает до Ctrl+C."""
    server = None
    port = None
    for candidate in PORT_CANDIDATES:
        try:
            server = ReusableTCPServer(("127.0.0.1", candidate), WebInspectorHandler)
            port = candidate
            break
        except OSError:
            continue

    if server is None or port is None:
        raise OSError("Не найден свободный порт от 8000 до 8010")

    url = f"http://127.0.0.1:{port}/"
    print("\nWebInspector запущен:", url)
    print("Чтобы остановить сервер, нажмите Ctrl+C.\n")
    threading.Thread(target=lambda: (time.sleep(0.8), webbrowser.open(url)), daemon=True).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nWebInspector остановлен.")
    finally:
        server.server_close()


if __name__ == "__main__":
    start_server()

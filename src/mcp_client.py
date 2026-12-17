"""Milestone 2: Upwork Streamable HTTP MCP client with OAuth 2.1 token caching."""

from __future__ import annotations

import asyncio
import json
import threading
import webbrowser
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from mcp import ClientSession
from mcp.client.auth import OAuthClientProvider, TokenStorage
from mcp.client.streamable_http import create_mcp_http_client, streamable_http_client
from mcp.shared.auth import (
    AuthorizationCodeResult,
    OAuthClientInformationFull,
    OAuthClientMetadata,
    OAuthToken,
)
from pydantic import AnyUrl

UPWORK_MCP_URL = "https://mcp.upwork.com/mcp"
DEFAULT_TOKENS_DIR = Path(__file__).resolve().parent.parent / ".tokens"
DEFAULT_CALLBACK_PORT = 8765


class FileTokenStorage(TokenStorage):
    """Persist OAuth 2.1 tokens and dynamic client info in a gitignored directory."""

    def __init__(self, tokens_dir: Path = DEFAULT_TOKENS_DIR) -> None:
        self.tokens_dir = tokens_dir
        self.tokens_dir.mkdir(parents=True, exist_ok=True)
        self._tokens_file = self.tokens_dir / "upwork_tokens.json"
        self._client_file = self.tokens_dir / "upwork_client.json"

    async def get_tokens(self) -> OAuthToken | None:
        """Load cached OAuth tokens from disk if present."""
        if not self._tokens_file.exists():
            return None
        return OAuthToken.model_validate_json(self._tokens_file.read_text(encoding="utf-8"))

    async def set_tokens(self, tokens: OAuthToken) -> None:
        """Write OAuth tokens to disk."""
        self._tokens_file.write_text(tokens.model_dump_json(indent=2), encoding="utf-8")

    async def get_client_info(self) -> OAuthClientInformationFull | None:
        """Load cached OAuth client registration info from disk if present."""
        if not self._client_file.exists():
            return None
        return OAuthClientInformationFull.model_validate_json(
            self._client_file.read_text(encoding="utf-8")
        )

    async def set_client_info(self, client_info: OAuthClientInformationFull) -> None:
        """Write OAuth client registration info to disk."""
        self._client_file.write_text(client_info.model_dump_json(indent=2), encoding="utf-8")


class _LocalOAuthCallback:
    """Single-request loopback HTTP server to receive the OAuth 2.1 redirect."""

    def __init__(self, port: int = DEFAULT_CALLBACK_PORT) -> None:
        self._result: AuthorizationCodeResult | None = None
        self._error: str | None = None
        self._event = threading.Event()
        parent = self

        class _Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                parsed = urlparse(self.path)
                if parsed.path != "/callback":
                    self.send_response(404)
                    self.end_headers()
                    return

                params = parse_qs(parsed.query)
                if "error" in params:
                    err = params["error"][0]
                    desc = params.get("error_description", [""])[0]
                    parent._error = f"{err}: {desc}".strip(": ")
                    body = b"<h1>Authorization failed</h1><p>You may close this window.</p>"
                    self.send_response(400)
                elif "code" in params:
                    parent._result = AuthorizationCodeResult(
                        code=params["code"][0],
                        state=params.get("state", [None])[0],
                        iss=params.get("iss", [None])[0],
                    )
                    body = b"<h1>Authorization complete</h1><p>You may close this window.</p>"
                    self.send_response(200)
                else:
                    parent._error = "Missing authorization code in callback."
                    body = b"<h1>Invalid callback</h1><p>Missing code parameter.</p>"
                    self.send_response(400)

                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                parent._event.set()

            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                return

        try:
            self._server = HTTPServer(("127.0.0.1", port), _Handler)
        except OSError:
            self._server = HTTPServer(("127.0.0.1", 0), _Handler)

        self.port = self._server.server_address[1]
        self.redirect_uri = f"http://127.0.0.1:{self.port}/callback"

    def _serve_until_callback(self) -> AuthorizationCodeResult:
        try:
            while not self._event.is_set():
                self._server.handle_request()
        finally:
            self._server.server_close()

        if self._error:
            raise RuntimeError(f"OAuth callback error: {self._error}")
        if self._result is None:
            raise RuntimeError("OAuth callback completed without an authorization code.")
        return self._result

    async def wait_for_code(self) -> AuthorizationCodeResult:
        """Await the OAuth callback on a worker thread."""
        return await asyncio.to_thread(self._serve_until_callback)


@asynccontextmanager
async def open_upwork_session(
    tokens_dir: Path = DEFAULT_TOKENS_DIR,
) -> AsyncIterator[ClientSession]:
    """Connect to Upwork's remote MCP server via Streamable HTTP + OAuth 2.1."""
    callback_server = _LocalOAuthCallback()
    storage = FileTokenStorage(tokens_dir=tokens_dir)

    client_metadata = OAuthClientMetadata(
        client_name="UpworkAgent",
        redirect_uris=[AnyUrl(callback_server.redirect_uri)],
        grant_types=["authorization_code", "refresh_token"],
        response_types=["code"],
        token_endpoint_auth_method="none",
    )

    async def redirect_handler(authorization_url: str) -> None:
        print("\nOAuth 2.1 authorization required.")
        print(f"Open this URL in your browser if it does not open automatically:\n{authorization_url}\n")
        webbrowser.open(authorization_url)

    oauth_provider = OAuthClientProvider(
        server_url=UPWORK_MCP_URL,
        client_metadata=client_metadata,
        storage=storage,
        redirect_handler=redirect_handler,
        callback_handler=callback_server.wait_for_code,
    )

    async with create_mcp_http_client(auth=oauth_provider) as http_client:
        async with streamable_http_client(UPWORK_MCP_URL, http_client=http_client) as (
            read_stream,
            write_stream,
        ):
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()
                yield session


async def list_upwork_tools(
    tokens_dir: Path = DEFAULT_TOKENS_DIR,
    dump_path: Path | None = Path(__file__).resolve().parent.parent / "tools_dump.json",
) -> None:
    """Connect to Upwork MCP, print all exposed tools/schemas, and save a JSON dump."""
    async with open_upwork_session(tokens_dir=tokens_dir) as session:
        result = await session.list_tools()
        print(f"Connected to {UPWORK_MCP_URL}. Discovered {len(result.tools)} tool(s):\n")
        dumped_tools: list[dict[str, Any]] = []
        for idx, tool in enumerate(result.tools, start=1):
            print(f"=== [{idx}] {tool.name} ===")
            if tool.description:
                print(f"Description: {tool.description}")
            print("Input Schema:")
            print(json.dumps(tool.input_schema, indent=2))
            print()
            dumped_tools.append(
                {
                    "name": tool.name,
                    "description": tool.description,
                    "input_schema": tool.input_schema,
                }
            )

        if dump_path is not None:
            dump_path.write_text(json.dumps(dumped_tools, indent=2), encoding="utf-8")
            print(f"Saved full tool list to {dump_path}")


def main() -> int:
    """Entrypoint for Milestone 2: OAuth 2.1 handshake and tools/list."""
    asyncio.run(list_upwork_tools())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

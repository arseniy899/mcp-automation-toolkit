"""Command line entry point: `mcp-toolkit crm` (stdio) or `mcp-toolkit crm --transport http`."""

import argparse
import logging
import sys

import uvicorn

from .auth import ConfigError, OAuthSettings
from .registry import SERVERS
from .runtime import build_http_app


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="mcp-toolkit", description="Run one MCP server.")
    parser.add_argument("server", choices=sorted(SERVERS))
    parser.add_argument("--transport", choices=["stdio", "http"], default="stdio")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args(argv)

    # stdout belongs to the MCP protocol in stdio mode, so logs go to stderr.
    logging.basicConfig(level=logging.INFO, stream=sys.stderr, format="%(message)s")
    spec = SERVERS[args.server]
    try:
        if args.transport == "stdio":
            spec.build(None).run(transport="stdio", show_banner=False)
            return
        app = build_http_app(spec, OAuthSettings.from_env())
    except ConfigError as error:
        sys.exit(f"mcp-toolkit: {error}")
    uvicorn.run(app, host=args.host, port=args.port, access_log=False, server_header=False)


if __name__ == "__main__":
    main()

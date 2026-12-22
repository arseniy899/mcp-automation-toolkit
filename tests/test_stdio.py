import os
import sys

import pytest
from fastmcp import Client
from fastmcp.client.transports import StdioTransport

from mcp_toolkit.registry import SERVERS

TOOL_COUNT = {"crm": 3, "desk": 4, "triage": 7, "outbox": 5, "android": 14}


@pytest.mark.parametrize("slug", sorted(SERVERS))
async def test_real_process_over_stdio(slug):
    transport = StdioTransport(sys.executable, ["-m", "mcp_toolkit.cli", slug], env=dict(os.environ))
    async with Client(transport) as client:
        assert len(await client.list_tools()) == TOOL_COUNT[slug]

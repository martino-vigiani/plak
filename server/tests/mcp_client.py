"""Il client ufficiale di MCP attaccato al nostro server, senza processi in mezzo."""
import math
from contextlib import asynccontextmanager

import anyio
from mcp.shared.message import SessionMessage
from mcp_types import jsonrpc_message_adapter


@asynccontextmanager
async def linked(server):
    said, inbox = anyio.create_memory_object_stream(math.inf)
    outbox, heard = anyio.create_memory_object_stream(math.inf)

    def send(message):
        said.send_nowait(SessionMessage(jsonrpc_message_adapter.validate_python({"jsonrpc": "2.0", **message})))

    async def serve():
        async for m in heard:
            server.receive(m.message.model_dump(by_alias=True, mode="json", exclude_none=True), send)

    async with anyio.create_task_group() as group:
        group.start_soon(serve)
        yield inbox, outbox
        group.cancel_scope.cancel()

import asyncio
import json

import httpx

import streaming.streamer as streamer


def test_streamer_yields_tokens_then_done(monkeypatch):
    body = "\n".join(json.dumps({"response": p, "done": p == "b"}) for p in "ab")
    real = httpx.AsyncClient
    transport = httpx.MockTransport(lambda request: httpx.Response(200, text=body))
    monkeypatch.setattr(streamer.httpx, "AsyncClient", lambda **kw: real(transport=transport, **kw))

    async def collect():
        return [e async for e in streamer.stream_review("+x = 1", timeout_s=5)]

    events = asyncio.run(collect())
    assert [e["type"] for e in events] == ["token", "token", "done"]
    assert events[-1]["full_text"] == "ab"

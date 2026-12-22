"""Exercise a local Uvicorn deployment with synthetic PCM at microphone speed."""

import argparse
import asyncio
import json
import os
import statistics
from http.client import HTTPConnection
from http.cookies import SimpleCookie
from time import perf_counter
from urllib.parse import urlencode

from websockets.asyncio.client import connect

from speech_engine.config import BINS, CHUNK_MS, HOP, RATE, SAMPLES_PER_CHUNK, WINDOW


def sign_in(port):
    """Local smoke tests simulate a TLS terminator on trusted loopback."""
    headers = {"X-Forwarded-Proto": "https", "Origin": f"https://127.0.0.1:{port}"}
    conn = HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        conn.request("GET", "/api/session", headers=headers)
        response = conn.getresponse()
        response.read()
        cookies = SimpleCookie()
        cookies.load(response.getheader("Set-Cookie", ""))
        csrf = cookies["csrftoken"].value
        headers.update(
            {
                "Cookie": f"csrftoken={csrf}",
                "X-CSRFToken": csrf,
                "Content-Type": "application/x-www-form-urlencoded",
            }
        )
        body = urlencode(
            {
                "username": os.environ["CHECK_USERNAME"],
                "password": os.environ["CHECK_PASSWORD"],
            }
        )
        conn.request("POST", "/api/session", body, headers)
        response = conn.getresponse()
        response.read()
        if response.status != 200:
            raise RuntimeError(f"Sign-in failed ({response.status})")
        for name, value in response.getheaders():
            if name.lower() == "set-cookie":
                cookies.load(value)
        cookie = "sessionid=" + cookies["sessionid"].value
        conn.request(
            "GET", "/api/transcriptions", headers={**headers, "Cookie": cookie}
        )
        response = conn.getresponse()
        response.read()
        if response.status != 200:
            raise RuntimeError("Authenticated history check failed")
        return cookie
    finally:
        conn.close()


async def stream(port, seconds, index, cookie):
    origin = f"https://127.0.0.1:{port}"
    latencies = []
    async with connect(
        f"ws://127.0.0.1:{port}/ws/transcribe",
        origin=origin,
        additional_headers={"X-Forwarded-Proto": "https", "Cookie": cookie},
        proxy=None,
    ) as ws:

        async def receive(kind):
            event = json.loads(await asyncio.wait_for(ws.recv(), 5))
            if event["type"] != kind:
                raise RuntimeError(f"Expected {kind}, received {event}")
            return event

        await ws.send(
            json.dumps(
                {
                    "type": "start",
                    "mode": "features",
                }
            )
        )
        await receive("ready")
        pcm = (100 + index).to_bytes(2, "little") * SAMPLES_PER_CHUNK
        start = perf_counter()
        for i in range(seconds * 1000 // CHUNK_MS):
            await asyncio.sleep(max(0, start + i * CHUNK_MS / 1000 - perf_counter()))
            sent = perf_counter()
            await ws.send(pcm)
            event = await receive("features")
            latencies.append((perf_counter() - sent) * 1000)
            if (
                event["samples"] != (i + 1) * SAMPLES_PER_CHUNK
                or len(event["bands"]) != BINS
            ):
                raise RuntimeError("Incorrect audio count or spectrum")
        await ws.send('{"type":"stop"}')
        final = await receive("features")
        frames = 1 + (seconds * RATE - WINDOW + HOP - 1) // HOP
        done = await receive("done")
        if (
            final["frames"] != frames
            or done["samples"] != seconds * RATE
            or done["status"] != "completed"
        ):
            raise RuntimeError("Incomplete stream")
        return latencies


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds", type=int, default=60)
    parser.add_argument("--clients", type=int, default=3)
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    if args.seconds < 1 or args.clients < 1:
        parser.error("Use positive seconds and clients")
    cookie = sign_in(args.port)
    results = await asyncio.gather(
        *(stream(args.port, args.seconds, i, cookie) for i in range(args.clients))
    )
    times = [t for result in results for t in result]
    p95 = statistics.quantiles(times, n=100, method="inclusive")[94]
    print(
        f"{len(results)} streams, {len(times)} chunks, p95 {p95:.2f} ms, max {max(times):.2f} ms"
    )


if __name__ == "__main__":
    asyncio.run(main())

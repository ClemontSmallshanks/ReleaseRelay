import asyncio

import httpx

from ..models import Status


from .retry import Result, seconds


class Discord:
    def __init__(self, client):
        self.client = client

    async def request(self, url, body=None):
        try:
            async with asyncio.timeout(15):
                if body is None:
                    response = await self.client.get(url)
                else:
                    response = await self.client.post(url, params={"wait": "true"}, json=body)
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout):
            return Result(Status.RETRYING, "Could not connect to Discord.")
        except (httpx.HTTPError, TimeoutError):
            if body is None:
                return Result(Status.FAILED, "Discord connection could not be verified.")
            return Result(Status.UNCERTAIN, "Discord may have received the message before the connection failed.")

        try:
            data = response.json()
        except (ValueError, UnicodeError):
            data = {}
        if not isinstance(data, dict):
            data = {}
        code = response.status_code
        if code == 429:
            delay = max(seconds(response.headers.get("Retry-After")), seconds(data.get("retry_after"))) or 1
            return Result(Status.RETRYING, "Discord rate limited the webhook.", retry_after=delay,
                          global_limit=data.get("global") is True or response.headers.get("X-RateLimit-Global") == "true")
        if code in {401, 403, 404, 410}:
            return Result(Status.FAILED, f"Discord webhook is invalid or unavailable (HTTP {code}).", block=True)
        if 200 <= code < 300:
            message_id = data.get("id")
            delay = seconds(response.headers.get("X-RateLimit-Reset-After")) if response.headers.get("X-RateLimit-Remaining") == "0" else 0
            if body is None:
                if str(message_id) == url.split("/")[-2] and data.get("type") == 1:
                    return Result(Status.DELIVERED, retry_after=delay)
                return Result(Status.FAILED, "Discord did not return a matching incoming webhook.")
            if isinstance(message_id, str) and message_id.isascii() and message_id.isdigit() and len(message_id) <= 20:
                return Result(Status.DELIVERED, message_id=message_id, retry_after=delay)
            return Result(Status.UNCERTAIN, "Discord returned success without a message ID.")
        if body is not None and (code >= 500 or code in {408, 425}):
            return Result(Status.UNCERTAIN, f"Discord returned HTTP {code}. The message may have been posted.")
        return Result(Status.FAILED, f"Discord rejected the request (HTTP {code}).")

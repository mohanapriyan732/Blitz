"""Deterministic FCM transport fake for push tests."""

from app.services.push import FcmResult


class FakeFcmTransport:
    enabled = True

    def __init__(self, results: list[FcmResult] | None = None) -> None:
        self.results = list(results or [])
        self.sent: list[str] = []
        self.payloads: list[dict[str, str]] = []

    async def send(self, token: str, data: dict[str, str]) -> FcmResult:
        self.sent.append(token)
        self.payloads.append(dict(data))
        if self.results:
            return self.results.pop(0)
        return FcmResult(ok=True)

    async def aclose(self) -> None:
        return None

from __future__ import annotations

import pytest

from rimplayer.config import get_settings
from rimplayer.transport import Transport


@pytest.mark.live
@pytest.mark.asyncio
async def test_readonly_live_optional() -> None:
    settings = get_settings()
    transport = Transport(settings.rimapi_url)
    try:
        result = await transport.request("GET", "/api/v1/version")
        if not result.ok:
            pytest.skip("RIMAPI not reachable")
        assert result.envelope is not None
    finally:
        await transport.aclose()

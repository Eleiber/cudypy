"""Password rejection must remain distinct from discovery and transport failures."""

import asyncio
import inspect
from unittest.mock import AsyncMock, Mock, patch

import pytest

from cudypy import AsyncCudyRouter, CudyAPIError, CudyAuthError, CudyDiscoveryError, CudyRouter


async def invoke(method, *args, **kwargs):
    result = method(*args, **kwargs)
    return await result if inspect.isawaitable(result) else result


FAILURES = [
    ("no-session", CudyAuthError, "Password login rejected"),
    ("rejected", CudyAuthError, "Password login rejected"),
    ("discovery", CudyDiscoveryError, "discovery unavailable"),
    ("transport", CudyAPIError, "request timed out"),
    ("challenge", CudyAPIError, "challenge token"),
]


@pytest.mark.parametrize("client_type", [CudyRouter, AsyncCudyRouter])
@pytest.mark.parametrize("failure,exception,message", FAILURES)
@pytest.mark.parametrize("entry", ["explicit", "read", "boolean"])
def test_login_failure_causes_and_boolean_compatibility(
    client_type, failure, exception, message, entry
):
    async def scenario():
        router = client_type("http://192.0.2.1", password="synthetic-password", salt="known")
        mock = AsyncMock if client_type is AsyncCudyRouter else Mock
        discovery = mock(return_value=True)
        responses = [{"result": "challenge"}, {"result": None}]
        if failure == "discovery":
            discovery.side_effect = CudyDiscoveryError("discovery unavailable")
        elif failure == "transport":
            responses = [CudyAPIError("request timed out")]
        elif failure == "challenge":
            responses = [{"result": "0"}]
        elif failure == "rejected":
            responses[1] = CudyAuthError("rejected", code=-32003)
        rpc = mock(side_effect=responses)
        try:
            with (
                patch.object(router, "_discover_salt", discovery),
                patch.object(router, "_rpc_request", rpc),
            ):
                if entry == "boolean":
                    assert await invoke(router.authenticate) is False
                else:
                    with pytest.raises(exception, match=message) as caught:
                        if entry == "read":
                            await invoke(router.get_system_info)
                        else:
                            await invoke(router.authenticate, raise_errors=True)
                    if failure == "rejected":
                        assert caught.value.code == -32003
                assert router.auth_token is None
                assert all(call.args[1] in ("token", "login") for call in rpc.call_args_list)
                if client_type is CudyRouter:
                    assert not router.session.cookies
                elif router._session is not None:
                    assert not router._session.cookie_jar
        finally:
            await invoke(router.close)

    asyncio.run(scenario())


@pytest.mark.parametrize("client_type", [CudyRouter, AsyncCudyRouter])
def test_reauthentication_preserves_password_rejection(client_type):
    async def scenario():
        router = client_type(
            "http://192.0.2.1", password="synthetic-password", auth_token="expired", salt="known"
        )
        mock = AsyncMock if client_type is AsyncCudyRouter else Mock
        rpc = mock(
            side_effect=[CudyAuthError("expired"), {"result": "challenge"}, {"result": False}]
        )
        try:
            with patch.object(router, "_rpc_request", rpc):
                with pytest.raises(CudyAuthError, match="Password login rejected"):
                    await invoke(router.get_system_info)
                assert [call.args[1] for call in rpc.call_args_list] == [
                    "system.info",
                    "token",
                    "login",
                ]
                assert router.auth_token is None
        finally:
            await invoke(router.close)

    asyncio.run(scenario())

"""Credential-free connection errors for the monitor API and saved observations."""

from cudypy import CudyAuthError, CudyDiscoveryError, CudyUnsupportedError


def connection_failure(error, *, token=False, manual_salt=False):
    """Return an HTTP status and public message without exposing exception payloads."""
    if isinstance(error, CudyDiscoveryError):
        return 503, (
            "Could not discover the router's login salt. Use its IP on the same local network, "
            "or enter a known salt under Advanced authentication."
        )
    if isinstance(error, CudyAuthError):
        if token:
            return 401, (
                "Session token expired or was rejected. Enter a fresh token or use the router password."
            )
        if manual_salt:
            return (
                401,
                "Password login rejected. Check the router password and the supplied login salt.",
            )
        return 401, "Password login rejected. Check the router password and try again."
    if isinstance(error, CudyUnsupportedError):
        return (
            409,
            "The router does not support the status read needed to validate this connection.",
        )
    return 502, "Could not connect to the router. Check its address and local network connection."

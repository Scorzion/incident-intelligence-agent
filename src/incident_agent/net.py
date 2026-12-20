"""Bounded transport for configured HTTP endpoints."""

from time import monotonic
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener


class NoRedirect(HTTPRedirectHandler):
    """Require the configured host and route to answer directly."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def fetch(request: Request, deadline: float, max_bytes: int = 524_288) -> tuple[int, bytes]:
    """Fetch a bounded response without proxies or implicit redirects."""
    remaining = deadline - monotonic()
    if remaining <= 0:
        raise TimeoutError
    opener = build_opener(ProxyHandler({}), NoRedirect())
    try:
        response = opener.open(request, timeout=remaining)
    except HTTPError as error:
        with error:
            return error.code, b""
    with response:
        body = response.read(max_bytes + 1)
        if len(body) > max_bytes:
            raise ValueError("Response exceeded the byte limit")
        return response.status, body

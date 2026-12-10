"""Client IP helper. Pure (the trust decision is a parameter) so it is trivial to test."""


def client_ip(request, trust_proxy: bool, fallback_to_socket: bool = True) -> str | None:
    """Behind your own proxy (trust_proxy=True) the real client is the first X-Forwarded-For hop.
    Never enable trust_proxy when clients can reach the API directly: they could forge the header.
    With fallback_to_socket=False an unknown IP returns None (used to skip per-IP rate limits
    instead of lumping every user behind the proxy into one bucket)."""
    if trust_proxy:
        xff = request.headers.get("x-forwarded-for")
        if xff:
            first = xff.split(",")[0].strip()
            if first:
                return first
    if trust_proxy and not fallback_to_socket:
        return None
    return request.client.host if request.client else None

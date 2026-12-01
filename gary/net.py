"""Small helpers for outgoing HTTP."""

from __future__ import annotations


def tls_options(url: str | None) -> dict[str, bool]:
    """Client options that skip building the TLS trust store when the URL is plain ``http://``.

    Loading the system's certificates is the slowest part of creating an HTTP client, and it is
    wasted on a daemon, an MCP server or a local model on localhost. Nothing is weakened: an
    ``http://`` connection never uses TLS, and these clients do not follow redirects.
    """
    return {"verify": False} if (url or "").lower().startswith("http://") else {}

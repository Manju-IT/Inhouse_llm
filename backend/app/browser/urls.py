"""Validate explicit navigation targets before starting a browser."""
import ipaddress
import re
from urllib.parse import urlsplit


def validate_url(url: str) -> None:
    if not url or any(c.isspace() or ord(c) < 32 for c in url) or "\\" in url:
        raise ValueError("Invalid URL: spaces, control characters and backslashes are not allowed.")
    try:
        parsed = urlsplit(url)
        host = parsed.hostname
        port = parsed.port
    except ValueError as exc:
        raise ValueError("Invalid URL host or port.") from exc
    if parsed.scheme.lower() not in ("http", "https") or not host:
        raise ValueError("Enter a complete HTTP(S) URL, e.g. https://www.example.com.")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("URLs containing credentials are not allowed.")
    if port is not None and port == 0:
        raise ValueError("Invalid URL port.")
    try:
        ipaddress.ip_address(host)
        return
    except ValueError:
        pass
    if host == "localhost":
        return
    try:
        hostname = host.rstrip(".").encode("idna").decode("ascii")
    except UnicodeError as exc:
        raise ValueError("Invalid URL hostname.") from exc
    labels = hostname.split(".")
    if len(labels) < 2 or len(hostname) > 253 or any(
        not re.fullmatch(r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?", label)
        for label in labels
    ):
        raise ValueError("Invalid hostname. Check for a missing dot, e.g. https://google.com. No address was guessed.")

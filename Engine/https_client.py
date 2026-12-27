"""TLS defaults and the isolated transport for the application update service."""
import http.client
import os
import ssl
import sys


def verified_context():
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_default_certs()
    # The python.org framework may have no CA file until its optional
    # certificates script is run. Use the read-only macOS bundle in that case.
    if (sys.platform == "darwin" and not context.cert_store_stats()["x509_ca"]
            and os.path.isfile("/etc/ssl/cert.pem")):
        context.load_verify_locations(cafile="/etc/ssl/cert.pem")
    return context


def _system_forwarder(host):
    """Use a desktop-configured local CONNECT endpoint, never environment credentials."""
    if sys.platform not in ("darwin", "win32") or any(k.lower().endswith("_proxy") for k in os.environ):
        return None
    from urllib.parse import urlsplit
    from urllib.request import getproxies, proxy_bypass
    try:
        raw = getproxies().get("https")
        if not raw or not raw.isascii() or not raw.isprintable() or proxy_bypass(host):
            return None
        p = urlsplit(raw)
        if (p.scheme != "http" or p.hostname not in ("127.0.0.1", "::1", "localhost")
                or p.username is not None or p.password is not None or not p.port
                or p.path not in ("", "/") or p.query or p.fragment):
            return None
        return p.hostname, p.port
    except (OSError, ValueError, AttributeError):
        return None


def github_connection(host, *, timeout, context):
    # The proxy only transports a tunnel. The TLS peer and Host header are
    # always the allowlisted GitHub destination, including after a redirect.
    if host not in ("api.github.com", "github.com", "release-assets.githubusercontent.com",
                    "objects.githubusercontent.com"):
        raise ValueError("Unexpected update service")
    proxy = _system_forwarder(host)
    if proxy is None:
        return http.client.HTTPSConnection(host, timeout=timeout, context=context)
    client = http.client.HTTPSConnection(*proxy, timeout=timeout, context=context)
    client.set_tunnel(host, 443)
    return client

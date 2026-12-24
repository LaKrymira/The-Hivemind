"""TLS defaults for the two fixed, read-only HTTPS endpoints used by the desktop."""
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

"""A separate TLS loopback listener for the connector, serving the same ASGI app and workspace.

The private discovery file distributes a new self-signed certificate for every process. Only its
public half leaves this module. Local browsers keep using the ordinary app listener.
"""
import asyncio
import ipaddress
import ssl
import tempfile
from datetime import datetime, timedelta, timezone
from functools import partial
from pathlib import Path

import uvicorn
from uvicorn.server import ServerState

listener = None
state = None
endpoint = None
browser_port = None


def _identity():
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "OpenTakeoff local connector")])
    now = datetime.now(timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(subject).issuer_name(subject).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - timedelta(days=1))
            .not_valid_after(now + timedelta(days=3650))
            .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]), critical=False)
            .sign(key, hashes.SHA256()))
    pem = cert.public_bytes(serialization.Encoding.PEM)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    # SSLContext takes paths. The OS-private temp directory is removed before accepting connections.
    with tempfile.TemporaryDirectory() as folder:
        chain = Path(folder) / "identity.pem"
        chain.write_bytes(pem + key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                                  serialization.NoEncryption()))
        context.load_cert_chain(chain)
    return context, pem.decode("ascii")


async def start(app):
    global listener, state, endpoint
    async def agent_app(scope, receive, send):
        # Internal app calls and review links use the browser listener owned by this process.
        if scope["type"] != "http" or not browser_port or not dict(scope["headers"]).get(b"x-spline-agent-token"):
            await send({"type": "http.response.start", "status": 403, "headers": []})
            await send({"type": "http.response.body", "body": b""})
            return
        host = f"127.0.0.1:{browser_port}".encode("ascii")
        headers = [(k, v) for k, v in scope["headers"] if k not in (b"host", b"cookie", b"authorization", b"x-otp-local-token")]
        await app({**scope, "scheme": "http", "server": ("127.0.0.1", browser_port),
                   "headers": [*headers, (b"host", host)]}, receive, send)

    config = uvicorn.Config(agent_app, proxy_headers=False, ws="none", lifespan="off", log_config=None,
                            server_header=False, access_log=False)
    config.load()
    context, cert = _identity()
    state = ServerState()
    protocol = partial(config.http_protocol_class, config=config, server_state=state, app_state={})
    listener = await asyncio.get_running_loop().create_server(protocol, "127.0.0.1", 0, ssl=context)
    endpoint = {"port": listener.sockets[0].getsockname()[1], "certificate": cert}


async def stop():
    global listener, state, endpoint, browser_port
    if listener is not None and listener.get_loop() is asyncio.get_running_loop():
        listener.close()
        for connection in list(state.connections):
            connection.shutdown()
        if state.tasks:
            await asyncio.gather(*list(state.tasks), return_exceptions=True)
        await listener.wait_closed()
        listener = state = endpoint = browser_port = None

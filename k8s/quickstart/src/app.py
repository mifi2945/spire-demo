"""Small SPIRE Workload API and SPIFFE mTLS demonstration."""

import logging
import json
import os
import threading
from urllib.request import urlopen
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from spiffe import SpiffeId, WorkloadApiClient, X509Source
from spiffetls import ListenOptions, listen
from spiffetls.mode import ServerTlsMode
from spiffetls.tlsconfig.authorize import authorize_id, authorize_one_of

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
log = logging.getLogger("spire-demo")

ROLE = os.getenv("ROLE", "client")
SOCKET = os.getenv("SPIFFE_ENDPOINT_SOCKET", "unix:///run/spire/sockets/agent.sock")
SERVER_ADDR = os.getenv("DEMO_SERVER", "spire-demo-server.spire-demo.svc.cluster.local:8443")
UNREGISTERED_API = os.getenv(
    "UNREGISTERED_API",
    "http://spire-demo-unregistered.spire-demo.svc.cluster.local:8080/demo/no-svid",
)
SERVER_ID = SpiffeId(os.getenv("DEMO_SERVER_ID", "spiffe://example.org/ns/spire-demo/sa/demo-server"))
CLIENT_ID = SpiffeId(os.getenv("DEMO_CLIENT_ID", "spiffe://example.org/ns/spire-demo/sa/demo-client"))
UNREGISTERED_ID = SpiffeId(os.getenv(
    "DEMO_UNREGISTERED_ID", "spiffe://example.org/ns/spire-demo/sa/demo-unregistered"
))


def _http_request(conn, path="/hello"):
    conn.sendall(f"GET {path} HTTP/1.1\r\nHost: demo\r\nConnection: close\r\n\r\n".encode())
    response = bytearray()
    while b"\r\n\r\n" not in response:
        part = conn.recv(4096)
        if not part:
            raise ConnectionError("server closed before sending HTTP headers")
        response.extend(part)

    headers, body = bytes(response).split(b"\r\n\r\n", 1)
    content_length = next(
        (int(line.split(b":", 1)[1].strip()) for line in headers.split(b"\r\n")
         if line.lower().startswith(b"content-length:")),
        None,
    )
    if content_length is None:
        raise ValueError("server response is missing Content-Length")

    while len(body) < content_length:
        part = conn.recv(4096)
        if not part:
            raise ConnectionError("server closed before sending the complete HTTP body")
        body += part
    return body[:content_length].decode("utf-8", errors="replace")


def run_backend():
    options = ListenOptions(
        tls_mode=ServerTlsMode.MTLS,
        authorize_fn=authorize_one_of({CLIENT_ID, UNREGISTERED_ID}),
    )
    listener = listen("0.0.0.0:8443", X509Source(), options)
    log.info("mTLS backend listening on :8443; authorized clients are %s and %s",
             CLIENT_ID, UNREGISTERED_ID)
    while True:
        try:
            conn, _peer = listener.accept()
            threading.Thread(target=serve_http, args=(conn,), daemon=True).start()
        except Exception:
            # A failed client certificate is an expected demo case; keep the
            # listener available for subsequent valid connections.
            log.warning("Rejected mTLS connection", exc_info=True)


def serve_http(conn):
    try:
        request = conn.recv(4096)
        if not request:
            return
        body = b'{"message":"SPIRE-authenticated hello"}'
        response = (b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n" +
                    f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode() + body)
        conn.sendall(response)
        log.info("Accepted mTLS request from an authorized SPIFFE ID")
    except Exception:
        log.exception("Failed while serving mTLS request")
    finally:
        conn.close()


def _fetch_svid():
    with WorkloadApiClient(default_timeout=5.0) as workload:
        return workload.fetch_x509_svid()


def _call_server_with_svid(svid):
    # The SPIFFE TLS client validates the server bundle and its exact SPIFFE ID.
    from spiffetls import dial

    conn = dial(SERVER_ADDR, X509Source(), authorize_fn=authorize_id(SERVER_ID))
    try:
        reply = _http_request(conn)
    finally:
        conn.close()
    return {"result": "authenticated", "client_spiffe_id": str(svid.spiffe_id),
            "server_spiffe_id": str(SERVER_ID), "server_response": reply}


def registered_call():
    return _call_server_with_svid(_fetch_svid())


def no_svid_call():
    try:
        svid = _fetch_svid()
    except Exception as exc:
        if "no identity issued" in str(exc).lower():
            return {"result": "rejected as expected",
                    "reason": "No SVID was issued for this workload",
                    "svid_error": f"{type(exc).__name__}: {exc}"}
        raise

    # If an operator registers this service account, exercise the same
    # Workload API and SPIFFE mTLS path as the registered client. The server
    # authorizer accepts this workload's dedicated SPIFFE ID as well.
    return _call_server_with_svid(svid)


@asynccontextmanager
async def lifespan(_api):
    if ROLE == "server":
        thread = threading.Thread(target=run_backend, daemon=True)
        thread.start()
        log.info("Started SPIFFE mTLS backend")
    yield


api = FastAPI(title="SPIRE mTLS demo", lifespan=lifespan)


@api.get("/health")
def health():
    return {"status": "ok", "role": ROLE}


@api.get("/demo/success")
def success():
    if ROLE != "client":
        return JSONResponse({"error": "This endpoint requires ROLE=client"}, status_code=404)
    try:
        return registered_call()
    except Exception as exc:
        log.exception("SPIFFE mTLS demo call failed")
        return JSONResponse({"result": "failed", "error": str(exc)}, status_code=502)


@api.get("/demo/no-svid")
def no_svid():
    if ROLE == "unregistered":
        return no_svid_call()
    if ROLE == "client":
        # Keep both demo actions behind one port-forward while the actual
        # no-SVID attempt still runs in the unregistered workload.
        try:
            with urlopen(UNREGISTERED_API, timeout=10) as response:
                return json.load(response)
        except Exception as exc:
            log.exception("Could not contact the unregistered demo workload")
            return JSONResponse(
                {"result": "failed", "error": f"Unregistered demo unavailable: {exc}"},
                status_code=502,
            )
    return JSONResponse({"error": "No demo endpoint for this role"}, status_code=404)

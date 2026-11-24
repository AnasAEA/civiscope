"""Isolated security probe for the private staging network."""

import base64
import http.client
import os
import ssl
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from firebase_admin import auth

from civiscope_api.hosted_identity import WORKLOAD_HEADER, FirebaseIdentity, HostedIdentity
from civiscope_api.review.store import ReviewError

PROJECT = os.environ["HOSTED_IDENTITY_PROJECT_ID"]
AUDIENCE = os.environ["HOSTED_WORKLOAD_AUDIENCE"]
SUBJECT = os.environ["HOSTED_WORKLOAD_SUBJECT"]


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != "/_integration/workload":
            self.send_error(404)
            return
        try:
            IDENTITY.authenticate(self.headers)
        except ReviewError as error:
            self.send_response(error.status)
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(error.detail.encode())
            return
        self.send_error(404)

    def log_message(self, *args):
        # Test credentials and request paths never enter the journal.
        pass


def serve():
    global IDENTITY
    IDENTITY = HostedIdentity(PROJECT, workload_audience=AUDIENCE, workload_subject=SUBJECT)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain("/tls/cert.pem", "/tls/key.pem")
    with HTTPServer(("0.0.0.0", 8443), Handler) as server:
        server.socket = context.wrap_socket(server.socket, server_side=True)
        server.serve_forever()


def workload_token(audience):
    endpoint = (
        "http://metadata.google.internal/computeMetadata/v1/"
        "instance/service-accounts/default/identity"
    )
    request = Request(f"{endpoint}?{urlencode({'audience': audience})}")
    request.add_header("Metadata-Flavor", "Google")
    with urlopen(request, timeout=4) as response:
        return response.read().decode()


def workload_probe(wrong_subject=False):
    certificate = base64.b64decode(os.environ["CIVISCOPE_TEST_CA"]).decode()
    context = ssl.create_default_context(cadata=certificate)
    address = os.environ["CIVISCOPE_API_IP"]

    def probe(token, status, detail):
        client = http.client.HTTPSConnection(address, 8443, timeout=8, context=context)
        try:
            headers = {WORKLOAD_HEADER: f"Bearer {token}"} if token else {}
            client.request("GET", "/_integration/workload", headers=headers)
            response = client.getresponse()
            assert (response.status, response.read().decode()) == (status, detail)
        finally:
            client.close()

    if wrong_subject:
        probe(workload_token(AUDIENCE), 403, "Workload access required")
        print("Signed token from the VM service account denied for the reader subject.")
        return
    probe(None, 403, "Workload access required")
    probe(workload_token(AUDIENCE + "/wrong"), 403, "Workload access required")
    probe(workload_token(AUDIENCE), 401, "Valid sign-in required")
    print("Cloud Run identity passed over trusted TLS; wrong audience and missing token denied.")


def firebase_probe(expected, status):
    token = sys.stdin.read().strip()
    identity = FirebaseIdentity(PROJECT)
    try:
        claims = auth.verify_id_token(token, app=identity._app, check_revoked=True)
        assert claims["firebase"]["sign_in_provider"] == "password"
        observed = "active"
    except (auth.RevokedIdTokenError, auth.UserDisabledError) as error:
        observed = type(error).__name__
    assert observed == expected
    try:
        identity.verify(token)
    except ReviewError as error:
        assert error.status == int(status)
    else:
        raise AssertionError("The hosted Google-only policy accepted a password token")
    print(f"Firebase provider result {observed}; hosted boundary returned {status}.")


if __name__ == "__main__":
    mode, *arguments = sys.argv[1:]
    if mode == "serve":
        serve()
    elif mode == "firebase":
        firebase_probe(*arguments)
    elif mode in {"run", "wrong-subject"}:
        workload_probe(wrong_subject=mode == "wrong-subject")
    else:
        raise SystemExit("Choose serve, firebase, run or wrong-subject.")

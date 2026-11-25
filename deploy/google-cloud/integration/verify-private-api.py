"""Check the private listener directly with the current workload identity."""

import base64
import json
import os
import ssl
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

ORIGIN = "https://10.81.13.2:8443"
AUDIENCE = "https://civiscope-integration-api.internal"
READER_SUBJECT = "104363043506802466795"
METADATA = (
    "http://metadata.google.internal/computeMetadata/v1/instance/"
    "service-accounts/default/identity"
)
MODE = os.environ["CIVISCOPE_PROBE_IDENTITY"]
TRUST = ssl.create_default_context(cadata=base64.b64decode(os.environ["CIVISCOPE_PROBE_CA"]).decode())


def get_identity(audience):
    request = Request(
        METADATA + "?" + urlencode({"audience": audience, "format": "full"}),
        headers={"Metadata-Flavor": "Google"},
    )
    with urlopen(request, timeout=5) as response:
        assert response.headers["Metadata-Flavor"] == "Google"
        return response.read().decode()


def expect(path, status, detail, *, token=None, method="GET"):
    headers = {"Authorization": "Bearer abc.def.ghi"}
    if token:
        headers["X-Civiscope-Workload-Authorization"] = "Bearer " + token
    try:
        with urlopen(Request(ORIGIN + path, method=method, headers=headers), timeout=10, context=TRUST):
            raise AssertionError("unexpected success")
    except HTTPError as response:
        assert response.code == status, (method, path, response.code)
        assert json.load(response)["detail"] == detail, (method, path)
    print(f"{method} {path} returned {status} ({detail})")


with urlopen(ORIGIN + "/ready", timeout=10, context=TRUST) as response:
    assert response.status == 200
try:
    with urlopen(ORIGIN + "/ready", timeout=10, context=ssl.create_default_context()):
        raise AssertionError("private certificate unexpectedly trusted by default")
except URLError as error:
    assert isinstance(error.reason, ssl.SSLCertVerificationError)
print("Private TLS verified with the pinned CA and refused without it.")

identity = get_identity(AUDIENCE)
segment = identity.split(".")[1]
claims = json.loads(base64.urlsafe_b64decode(segment + "=" * (-len(segment) % 4)))
assert claims["aud"] == AUDIENCE
if MODE == "reader":
    assert claims["sub"] == READER_SUBJECT
    expect("/me", 401, "Valid sign-in required", token=identity)
    expect("/me", 403, "Workload access required", token=get_identity(AUDIENCE + "-wrong"))
    expect("/me", 403, "Workload access required")
    for path in ("/reports", "/investigations/00000000-0000-0000-0000-000000000001/contributions"):
        expect(path, 403, "Hosted access is read-only", token=identity, method="POST")
    print(f"Reader audience {AUDIENCE} and subject {READER_SUBJECT} passed.")
elif MODE == "vm":
    assert claims["sub"] != READER_SUBJECT
    expect("/me", 403, "Workload access required", token=identity)
else:
    raise AssertionError("unknown probe identity")

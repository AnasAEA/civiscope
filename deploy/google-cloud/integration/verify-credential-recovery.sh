#!/bin/bash
set -euo pipefail
umask 077
directory=/mnt/disks/civiscope/operations
runtime=/run/civiscope-credentials
api=civiscope-candidate-api
python=/srv/civiscope/apps/api/.venv/bin/python
image=$(cat "$directory/candidate/image")
account=${1:?Pass the dedicated API service account}
file="$runtime/firebase.json"
work=$(mktemp -d /run/civiscope-expiry.XXXXXXXX)
cleanup() {
  systemctl start civiscope-identity-refresh.timer
  rm -f "$work/firebase.json"
  rmdir "$work"
}
trap cleanup EXIT

systemctl is-active civiscope-identity-refresh.timer
systemctl start civiscope-identity-refresh.service
systemctl stop civiscope-identity-refresh.timer
previous=$(sha256sum "$file")
if /bin/bash "$directory/identity/project-lookup-token.sh" \
  "${account/@civiscope-/@civiscope-invalid-}" >/dev/null 2>&1; then
  echo "Lookup credential refresh unexpectedly succeeded"
  exit 1
fi
[[ "$(sha256sum "$file")" = "$previous" ]]
printf 'A failed mint left the current projection intact.\n'
systemctl start civiscope-identity-refresh.timer
/bin/bash "$directory/identity/project-lookup-token.sh" "$account"
[[ "$(sha256sum "$file")" != "$previous" ]]
printf 'A successful mint replaced the projection.\n'

printf '{"accessToken":"expired-fixture","expireTime":"2000-01-01T00:00:00Z"}\n' > "$work/firebase.json"
chgrp 10001 "$work" "$work/firebase.json"
chmod 0750 "$work"
chmod 0440 "$work/firebase.json"
docker run --rm -i --network none --read-only --cap-drop ALL --security-opt=no-new-privileges \
  --mount "type=bind,src=$work,dst=$runtime,readonly" "$image" - <<'PY'
from civiscope_api.hosted_identity import FirebaseLookupCredentials, RefreshError

try:
    FirebaseLookupCredentials().refresh(None)
except RefreshError:
    print("The real verifier rejected an expired projection in an isolated process.")
else:
    raise AssertionError("expired projection accepted")
PY

systemctl restart civiscope-candidate-api.service
curl --silent --show-error --fail --retry 5 --retry-connrefused --max-time 5 \
  --cacert "$directory/identity/ca/cert.pem" https://10.81.13.2:8443/ready >/dev/null
docker exec -i "$api" "$python" - <<'PY'
from datetime import UTC, datetime
from urllib.error import URLError
from urllib.request import Request, urlopen

from civiscope_api.hosted_identity import FirebaseLookupCredentials

credentials = FirebaseLookupCredentials()
credentials.refresh(None)
lifetime = (credentials.expiry.replace(tzinfo=UTC) - datetime.now(UTC)).total_seconds()
assert 0 < lifetime <= 600
print("API restart loaded a current credential with at most ten minutes remaining.")
for host in ("169.254.169.254", "metadata.google.internal"):
    request = Request(
        f"http://{host}/computeMetadata/v1/instance/id", headers={"Metadata-Flavor": "Google"}
    )
    try:
        with urlopen(request, timeout=3):
            raise AssertionError("API container reached metadata")
    except (URLError, TimeoutError):
        print(f"API container could not reach {host}.")
PY

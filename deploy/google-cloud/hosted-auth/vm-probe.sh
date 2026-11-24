#!/bin/bash
set -euo pipefail
umask 077

net=civiscope-auth-probe
subnet=172.30.83.0/28
work=/run/civiscope-auth-probe
meta=169.254.169.254/32
if [[ "${1:-}" == stop ]]; then
  if docker container inspect "$net" >/dev/null 2>&1; then docker stop "$net" >/dev/null; fi
  if iptables -C DOCKER-USER -s "$subnet" -d "$meta" -j REJECT 2>/dev/null; then
    iptables -D DOCKER-USER -s "$subnet" -d "$meta" -j REJECT
  fi
  if docker network inspect "$net" >/dev/null 2>&1; then docker network rm "$net" >/dev/null; fi
  for file in "$work/cert.pem" "$work/key.pem" /run/civiscope-credentials/firebase.json; do
    if [[ -f "$file" ]]; then unlink "$file"; fi
  done
  if [[ -d "$work" ]]; then rmdir "$work"; fi
  exit 0
fi

image=${1:?Pass the pinned probe image}
project=${2:?Pass the stage project}
audience=${3:?Pass the fixed audience}
subject=${4:?Pass the reader service account unique ID}
address=${5:?Pass the stage VM private address}
[[ "$image" =~ @sha256:[a-f0-9]{64}$ ]]
[[ "$address" = 10.81.13.2 ]]
export DOCKER_CONFIG=/var/lib/civiscope/docker
docker pull "$image" >&2
install -d -m 0750 -o 0 -g 10001 "$work"
openssl req -x509 -newkey rsa:2048 -nodes -days 1 \
  -subj /CN=civiscope-integration-api.internal \
  -addext "subjectAltName=DNS:civiscope-integration-api.internal,IP:$address" \
  -keyout "$work/key.pem" -out "$work/cert.pem" 2>/dev/null
chgrp 10001 "$work"/{key,cert}.pem
chmod 0440 "$work"/{key,cert}.pem

docker network create --subnet "$subnet" "$net" >/dev/null
iptables -I DOCKER-USER -s "$subnet" -d "$meta" -j REJECT
docker run -d --rm --name "$net" --network "$net" --publish "$address:8443:8443" \
  --memory=384m --cpus=0.5 --pids-limit=64 --read-only --cap-drop=ALL \
  --tmpfs /tmp:rw,noexec,nosuid,nodev,size=16m,mode=1777 \
  --security-opt=no-new-privileges \
  --add-host=www.googleapis.com:199.36.153.8 \
  --add-host=identitytoolkit.googleapis.com:199.36.153.8 \
  --add-host=storage.googleapis.com:199.36.153.8 \
  --mount "type=bind,src=$work,dst=/tls,readonly" \
  --mount type=bind,src=/run/civiscope-credentials,dst=/run/civiscope-credentials,readonly \
  -e "HOSTED_IDENTITY_PROJECT_ID=$project" -e "HOSTED_WORKLOAD_AUDIENCE=$audience" \
  -e "HOSTED_WORKLOAD_SUBJECT=$subject" "$image" serve >/dev/null
base64 -w0 "$work/cert.pem"

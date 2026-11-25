#!/bin/bash
set -euo pipefail
umask 077

directory=${1:?Pass the identity directory}
address=${2:?Pass the private VM address}
mode=${3:-ensure}
[[ "$address" = 10.81.13.2 ]]
[[ "$mode" = ensure || "$mode" = rotate ]]
ca="$directory/ca"
tls="$directory/tls"
install -d -m 0700 "$ca"
install -d -m 0750 -g 10001 "$tls"
exec 9>"$ca/lock"
flock -x 9

if [[ ! -e "$ca/key.pem" && ! -e "$ca/cert.pem" ]]; then
  openssl req -x509 -newkey rsa:3072 -nodes -days 35 \
    -subj '/CN=Civiscope integration staging CA' \
    -addext 'basicConstraints=critical,CA:TRUE,pathlen:0' \
    -addext 'keyUsage=critical,keyCertSign,cRLSign' \
    -keyout "$ca/key.pem" -out "$ca/cert.pem" 2>/dev/null
fi
test -s "$ca/key.pem"
openssl x509 -checkend 1209600 -noout -in "$ca/cert.pem" >/dev/null
if [[ "$mode" = ensure ]] &&
  openssl x509 -checkend 172800 -noout -in "$tls/current/cert.pem" >/dev/null 2>&1; then
  openssl verify -CAfile "$ca/cert.pem" -verify_ip "$address" "$tls/current/cert.pem"
  exit
fi

release=$(mktemp -d "$tls/leaf.XXXXXXXX")
openssl req -new -newkey rsa:2048 -nodes \
  -subj /CN=civiscope-integration-api.internal \
  -keyout "$release/key.pem" -out "$release/request.pem" 2>/dev/null
cat > "$release/extensions" <<EOF
basicConstraints=critical,CA:FALSE
keyUsage=critical,digitalSignature,keyEncipherment
extendedKeyUsage=serverAuth
subjectAltName=DNS:civiscope-integration-api.internal,IP:$address
EOF
openssl x509 -req -days 14 -sha256 -in "$release/request.pem" \
  -CA "$ca/cert.pem" -CAkey "$ca/key.pem" -set_serial "0x$(openssl rand -hex 16)" \
  -extfile "$release/extensions" -out "$release/cert.pem" 2>/dev/null
openssl verify -CAfile "$ca/cert.pem" -verify_ip "$address" "$release/cert.pem"
rm "$release/request.pem" "$release/extensions"
chgrp 10001 "$release" "$release/"{cert,key}.pem
chmod 0750 "$release"
chmod 0440 "$release/"{cert,key}.pem
ln -s "${release##*/}" "$release.next"
mv -Tf "$release.next" "$tls/current"

#!/bin/bash
set -euo pipefail
umask 077

account=${1:?Pass the dedicated API service account}
address=${2:?Pass the private VM IPv4 address}
[[ "$account" =~ ^civiscope-stage-api@civiscope-[a-z0-9-]+\.iam\.gserviceaccount\.com$ ]]
[[ "$address" = 10.81.13.2 ]]
directory=/mnt/disks/civiscope/operations/identity
mountpoint -q /mnt/disks/civiscope
test -s "$directory/project-lookup-token.sh"
install -d -m 0750 -o 0 -g 10001 "$directory/tls"
bash "$directory/issue-private-tls.sh" "$directory" "$address"

cat > /etc/systemd/system/civiscope-identity-refresh.service <<UNIT
[Unit]
Description=Refresh the private Civiscope API lookup credential
After=network-online.target
Wants=network-online.target
RequiresMountsFor=$directory

[Service]
Type=oneshot
UMask=0077
TimeoutStartSec=25
ExecStart=/bin/bash $directory/project-lookup-token.sh $account
UNIT
cat > /etc/systemd/system/civiscope-identity-refresh.timer <<'UNIT'
[Unit]
Description=Refresh the Civiscope API lookup credential every two minutes

[Timer]
OnActiveSec=1s
OnUnitActiveSec=2m
AccuracySec=5s

[Install]
WantedBy=timers.target
UNIT
systemctl daemon-reload
systemctl enable --now civiscope-identity-refresh.timer

#!/bin/sh
set -eu

# These are the disposable container's rules. The collector starts only once they are set.
iptables -w -P OUTPUT DROP
iptables -w -P INPUT DROP
ip6tables -w -P OUTPUT DROP
ip6tables -w -P INPUT DROP
iptables -w -A INPUT -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT
iptables -w -A OUTPUT -m addrtype --dst-type LOCAL -j REJECT
for range in 0.0.0.0/8 10.0.0.0/8 100.64.0.0/10 127.0.0.0/8 169.254.0.0/16 \
    172.16.0.0/12 192.0.0.0/24 192.0.2.0/24 192.88.99.0/24 192.168.0.0/16 \
    198.18.0.0/15 198.51.100.0/24 203.0.113.0/24 224.0.0.0/3
do
    iptables -w -A OUTPUT -d "$range" -j REJECT
done
iptables -w -A OUTPUT -p tcp --dport 443 -j ACCEPT

exec setpriv --reuid=65532 --regid=65532 --clear-groups --bounding-set=-all \
    --inh-caps=-all --ambient-caps=-all --no-new-privs \
    env -i PATH=/usr/local/bin:/usr/bin:/bin PYTHONPATH=/demo/apps/api/src PYTHONDONTWRITEBYTECODE=1 \
    OPENBLAS_NUM_THREADS=1 python /demo/public_web_demo.py collect "$@"

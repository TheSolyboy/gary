#!/bin/sh
# Root only for the firewall, then the browser as `gary` with no capabilities.
set -eu

# Outgoing: the container's own loopback (the browser's DevTools port, the test site), DNS to
# the public resolvers Gary sets, and the public internet. Never the host, the LAN or private
# ranges, link-local, carrier-grade NAT (NetBird uses 100.64.0.0/10), or multicast.
iptables -P OUTPUT ACCEPT
iptables -F OUTPUT
iptables -A OUTPUT -o lo -j ACCEPT
iptables -A OUTPUT -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT
for net in 0.0.0.0/8 10.0.0.0/8 100.64.0.0/10 127.0.0.0/8 169.254.0.0/16 172.16.0.0/12 \
           192.0.0.0/24 192.168.0.0/16 198.18.0.0/15 224.0.0.0/4 240.0.0.0/4; do
  iptables -A OUTPUT -d "$net" -j REJECT
done
# the host's own addresses, whatever they are (a public IP on a VPS, for example)
for addr in ${GARY_HOST_ADDRS:-}; do
  iptables -A OUTPUT -d "$addr" -j REJECT
done
# no IPv6 at all (the default bridge has none; this keeps it that way)
ip6tables -P OUTPUT DROP 2>/dev/null || true
ip6tables -A OUTPUT -o lo -j ACCEPT 2>/dev/null || true

# Drop to the session user: no capabilities in any set, no way back.
export HOME=/home/gary USER=gary
exec setpriv --reuid=1000 --regid=1000 --init-groups \
  --inh-caps=-all --ambient-caps=-all --bounding-set=-all --no-new-privs \
  /usr/bin/python3 -I /opt/gary/computerd.py serve

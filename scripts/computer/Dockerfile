# Gary's computer: a browser in a box (docs/design/security.md §6).
#
# Chromium (headless, driven over the DevTools protocol on the container's own loopback) and a
# small control process (computerd.py) that Gary's daemon talks to over `docker exec -i`, so no
# port is ever published. The entrypoint runs as root only long enough to set the firewall in the
# container's own network namespace (no host, LAN, NetBird or link-local addresses), then drops
# to the unprivileged `gary` user with no capabilities left.
#
#   docker build -t gary-computer scripts/computer
FROM debian:bookworm-slim

RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      chromium fonts-dejavu-core fonts-liberation ca-certificates \
      python3 python3-websocket iptables util-linux procps \
 && rm -rf /var/lib/apt/lists/* \
 && useradd --create-home --uid 1000 --shell /usr/sbin/nologin gary \
 && mkdir -p /home/gary/profile /home/gary/Downloads \
 && chown -R gary:gary /home/gary

COPY entrypoint.sh /opt/gary/entrypoint.sh
COPY computerd.py /opt/gary/computerd.py
COPY testsite /opt/gary/testsite
# Chromium's own sign-in off: without it, Chromium's Google account check (DICE) signs the
# browser out of Google on the web after a restart. Sites' own sign-ins are unaffected.
COPY policies/gary.json /etc/chromium/policies/managed/gary.json
RUN chmod 0755 /opt/gary/entrypoint.sh && chmod -R a+rX /opt/gary

ENTRYPOINT ["/opt/gary/entrypoint.sh"]

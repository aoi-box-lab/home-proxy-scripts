#!/bin/sh
# Fetch allowlist from GitHub; keep old list on failure.
if wget -q -O /tmp/allowlist.new https://raw.githubusercontent.com/OWNER/REPO/main/allowlist.txt && [ -s /tmp/allowlist.new ]; then
  mv /tmp/allowlist.new /etc/proxy-allowlist.txt
fi

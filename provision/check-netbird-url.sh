#!/bin/sh
# Warn (never refuse: the builder may be offline) when the NetBird management URL does not answer over TLS from here. A wrong or dead domain would
# otherwise only show on the first boot of a machine that may be at another site, where the join retries for ever and nobody can reach it.
# It checks the name and the certificate, not the setup key (a key can only be tried by using it).
url="${1:?usage: check-netbird-url.sh https://management.example}"
if code="$(curl -sS -m 10 -o /dev/null -w '%{http_code}' "$url" 2>&1)" && [ "$code" != "000" ]; then
    echo "NetBird management URL answers over TLS (HTTP $code): $url"
else
    echo "WARNING: $url did not answer over TLS from this machine ($code). A machine built with it will wait for ever to join NetBird. Check the name, the certificate and the DNS before writing the stick." >&2
fi

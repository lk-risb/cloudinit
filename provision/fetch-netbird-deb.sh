#!/usr/bin/env bash
# Download the NetBird client package on the BUILD machine, verified, so the installer ISO carries it and neither the install nor the first
# boot needs pkgs.netbird.io (a router whose DNS died, or one that drops connections, then cannot stop the join; 2026-11-19).
#   provision/fetch-netbird-deb.sh OUTDIR [VERSION]
# Chain: the repository key (fingerprint pinned below; EFDI_NETBIRD_KEY_FPR to change it) verifies InRelease; InRelease's SHA256 verifies the
# amd64 Packages index; the index's SHA256 verifies the .deb. VERSION pins one (for example 0.83.1); without it the highest in the index.
# Writes OUTDIR/netbird.deb, OUTDIR/netbird-archive-keyring.asc (for apt in the installed system) and OUTDIR/netbird.version.
set -euo pipefail
out="${1:?usage: fetch-netbird-deb.sh OUTDIR [VERSION]}"; want="${2:-}"
repo="${EFDI_NETBIRD_REPO:-https://pkgs.netbird.io/debian}"
fpr="${EFDI_NETBIRD_KEY_FPR:-EFE37DF047DF7CCDF1FC54FA83F79AD029778355}"   # "Wiretrustee <dev@wiretrustee.com>", seen 2026-11-19
[ -z "$want" ] || [[ "$want" =~ ^[0-9]+(\.[0-9]+){1,3}$ ]] || { echo "VERSION: digits and dots, for example 0.83.1" >&2; exit 2; }
for c in curl gpg gpgconf gpgv sha256sum awk sort; do command -v "$c" >/dev/null 2>&1 || { echo "$c is required" >&2; exit 2; }; done
w="$(mktemp -d)"; trap 'gpgconf --homedir "$w" --kill all >/dev/null 2>&1 || true; rm -rf "$w"' EXIT
get() { curl -fsS --retry 3 -m 120 "$repo/$1" -o "$2"; }
get public.key "$w/public.key"
# Keep ONLY the pinned key: public.key may carry others, and gpgv (here) and apt (on the installed machine) would trust each of them.
g() { gpg --homedir "$w" --batch --quiet "$@" 2>/dev/null; }
# the same file by checksum in join-mesh.sh (no gpg on the first boot): 6bd434c07e7c3a71211de79ca287e93b45deadedc4b74f1a2e83e11abe6e0bf5
g --import "$w/public.key" || true
g --armor --export "$fpr" > "$w/pinned.asc" || true
# The one primary key of the export must be the pinned one (a subkey match would export somebody else's key).
[ "$(g --show-keys --with-colons "$w/pinned.asc" | awk -F: '/^pub/{p=1} /^sub/{p=0} p && /^fpr/{print $10; p=0}')" = "$fpr" ] ||
    { echo "the repository key is not the pinned one ($fpr): refusing" >&2; exit 1; }
g --dearmor < "$w/pinned.asc" > "$w/key.gpg"
get dists/stable/InRelease "$w/InRelease"
gpgv --keyring "$w/key.gpg" --output "$w/Release" "$w/InRelease" 2>/dev/null || { echo "InRelease: bad signature" >&2; exit 1; }
# Only the signed text (gpgv --output) is read from here on.
want_idx="$(awk '/^SHA256:/{s=1; next} /^[^ ]/{s=0} s && $3 == "main/binary-amd64/Packages" {print $1}' "$w/Release")"
[[ "$want_idx" =~ ^[0-9a-f]{64}$ ]] || { echo "no SHA256 for main/binary-amd64/Packages in the signed Release" >&2; exit 1; }
get dists/stable/main/binary-amd64/Packages "$w/Packages"
[ "$(sha256sum "$w/Packages" | cut -c1-64)" = "$want_idx" ] || { echo "Packages index: checksum mismatch" >&2; exit 1; }
# One line per netbird entry: version, file name, SHA256.
awk '/^Package: /{p=($2=="netbird")} p&&/^Version:/{v=$2} p&&/^Filename:/{f=$2} p&&/^SHA256:/{h=$2} /^$/{if(p&&v&&f&&h) print v, f, h; p=0; v=f=h=""} END{if(p&&v&&f&&h) print v, f, h}' \
    "$w/Packages" > "$w/entries"
if [ -n "$want" ]; then line="$(awk -v v="$want" '$1 == v' "$w/entries" | head -n 1)"
else line="$(sort -V "$w/entries" | tail -n 1)"; fi
[ -n "$line" ] || { echo "netbird ${want:-(any version)} not in the index" >&2; exit 1; }
read -r ver file sum <<< "$line"
[[ "$file" =~ ^pool/[A-Za-z0-9._/+-]+\.deb$ && "$sum" =~ ^[0-9a-f]{64}$ ]] || { echo "unexpected index entry for netbird $ver" >&2; exit 1; }
get "$file" "$w/netbird.deb"
[ "$(sha256sum "$w/netbird.deb" | cut -c1-64)" = "$sum" ] || { echo "netbird_$ver.deb: checksum mismatch" >&2; exit 1; }
install -d -m 0755 "$out"
install -m 0644 "$w/netbird.deb" "$out/netbird.deb"
install -m 0644 "$w/pinned.asc" "$out/netbird-archive-keyring.asc"
echo "$ver" > "$out/netbird.version"
echo "netbird $ver verified ($sum)"

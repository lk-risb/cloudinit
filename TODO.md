# To do

- `join-mesh.sh` (seed only) still has a DNS fallback that only the installer used. The installer now uses `efdi-join.sh`: remove the copy and its
  tests.
- Decide whether the installer keeps the NetBird package options (`--netbird-version` and the others): the join script installs NetBird itself.
- Test on real hardware: the installer (media wait, wired card choice with Wi-Fi present), network boot (`--batch`, also from a Windows disk), the first
  join with a real code, the seed's join with a real key and after a power-off, and security updates after an offline install.

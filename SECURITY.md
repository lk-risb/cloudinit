# Security Policy

## Supported Versions

`main` is the only supported branch.

## Reporting a Vulnerability

Please **do not** open a public issue for security vulnerabilities. Report privately to the repository owner, so the report stays
confidential until a fix ships.

Include, where possible: the affected file, steps to reproduce, and the impact (what an attacker could actually do).

You should receive an acknowledgement within a few days. There is no fixed SLA: this is a small project, but reports are taken
seriously and fixed by severity.

## Scope

The builders and the server in `provision/`, and what they put on a machine. In scope: a disk erased without the person's choice, a
report to `pxe-http.py` that causes an install, a value that gets out of its quotes into a preseed or a script, a NetBird package
accepted without the pinned key, a secret left on the installed machine, a committed credential. Not in scope: Debian, NetBird, dnsmasq
and the join service.

## Notes for Reviewers

- An installer image, a seed, a `pxe` folder and a preseed can hold a join code, a NetBird setup key or a password hash. They are secrets
  and are git-ignored.
- `pxe-server.sh` serves the preseed over plain HTTP, on one network card, until `stop` or for 12 hours. Everybody on that network can read
  it. This is by design: use a code that works for a short time and gives no access by itself.
- The installed machine has no password for SSH, a locked root account and passwordless `sudo` for `debian`.

## Secrets

No secrets are committed here, and the tests need none. The `security` workflow scans the full history on every push. A credential that
reaches the history is rotated, not just deleted.

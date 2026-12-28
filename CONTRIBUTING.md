# Contributing

## Rules

- Commit no secrets: no codes, keys or password hashes, and no built image, seed or `pxe` folder.
- Commit no real host names or addresses. Use `join.example`, `192.0.2.x`, `host-01`.
- A value that differs between sites is an option of the builder, not a default in the code.
- A change must never erase a disk that the person did not choose. If in doubt, stop and erase nothing.
- Update the English and Lithuanian docs with the code.

## Checks

Write the test first. Before a pull request (needs `shellcheck`, `xorriso` and `pytest`):

```bash
tools/release-test.sh
```

The tests replace system commands with stubs. Say in the pull request what you ran on a virtual or real machine.

Open a pull request against `main`. Contributions are under the EUPL-1.2.

## Releases

`tools/release.sh [major|minor|patch]` makes a signed version tag and pushes it. Run it on your own machine, on a clean `main`.
It first runs `tools/release-test.sh`. A failed or skipped check refuses the tag. `--dry-run` checks and tags nothing.
For the signing key (once), see the top of `tools/release.sh`.

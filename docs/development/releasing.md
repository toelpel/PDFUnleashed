# Making a release

1. Write what is new for users under `## Unveröffentlicht` (or the new version number) in
   `CHANGELOG.md`, and push to `main`.
2. On GitHub: **Actions › Release › Run workflow**, choose patch, minor or major. Or:
   ```powershell
   gh workflow run release.yml -f kind=patch
   ```

The workflow runs all tests, builds, tries out both the portable and the installed program,
and publishes the setup program, the ZIP, checksums and `update.json`. It takes the version from the
latest tag; pushing a tag such as `v1.2.3` works too. The version in `pyproject.toml` only counts
for local builds and the very first release.

Afterwards, rename `## Unveröffentlicht` to the version.

**Installed copies find the release within a day** and install it on their own. If a release turns
out to be bad, publish a newer one: copies never go back to an older version. Marking the bad one as
a pre-release or deleting it stops copies that have not loaded it yet.

Local build: `.\scripts\build.ps1 [-Version 1.2.3]`. Pictures of the README:
`uv run --all-extras python spikes/readme_pictures.py`.

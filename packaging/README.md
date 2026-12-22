# Packaging

Both manifests point at the `ApoEditor-win64.zip` that CI attaches to every
`v*` tag, next to a `SHA256SUMS.txt`. Neither is submitted yet; the
`0000…` hashes are placeholders until one is.

## Releasing

1. Bump `__version__` in `apoeditor/__init__.py`, `AppVersion` in
   `installer/ApoEditor.iss`, `version` in `rust/Cargo.toml` and the manifests
   here.
2. Tag and push: `git tag v2.1.0 && git push origin v2.1.0`.
3. CI runs the tests, builds the lean, Pro and Rust folders, zips them, writes
   `SHA256SUMS.txt` and drafts the release.
4. Extract the Pro and Rust zips into `dist\`, build the installer from them
   (see the main README), attach it and its checksum, and publish the draft.

Code signing is off. It switches on by itself once the repository has a
`SIGNING_CERT` secret (a base64 `.pfx`) and a `SIGNING_PASSWORD` secret.

## winget

`winget/` is a multi-file manifest for a portable zip install.

1. Put the version in all three files and the release URL in the installer file.
2. Copy the lean zip's hash from `SHA256SUMS.txt` into `InstallerSha256`.
3. Validate: `winget validate packaging\winget`.
4. Test: `winget install --manifest packaging\winget`.
5. Submit as a pull request to `microsoft/winget-pkgs` under
   `manifests/e/Eustakius/ApoEditor/<version>/`. `wingetcreate update
   Eustakius.ApoEditor -u <zip url> -v <version> --submit` does steps 1–5
   for later versions.

## Scoop

`scoop/apoeditor.json` has `checkver` and `autoupdate`, so a bucket's
auto-update tooling picks up new tags and reads the hash from
`SHA256SUMS.txt`. Test it with `scoop install .\packaging\scoop\apoeditor.json`
after filling in the first hash.

"""Builds the Rust version into dist/ApoEditorRust, as the zip and the installer
take it: the program and the licences of the libraries inside it.

    python rust/tools/package.py
"""

import json
import os
import shutil
import subprocess

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TARGET = os.environ.get("CARGO_TARGET_DIR") or os.path.join(ROOT, "target")
OUT = os.path.join(os.path.dirname(ROOT), "dist", "ApoEditorRust")
PLATFORM = "x86_64-pc-windows-msvc"
SLINT = "LicenseRef-Slint-Royalty-free-2.0"


def cargo(*arguments):
    return subprocess.run(["cargo", *arguments, "--locked"], cwd=ROOT, check=True, stdout=subprocess.PIPE).stdout.decode()


def licence_texts(folder, licence):
    """The licence files a library comes with."""
    if SLINT in licence:
        # Offered under several licences; this is the one used here.
        names = [os.path.join("LICENSES", SLINT + ".md")]
    else:
        names = [n for n in sorted(os.listdir(folder)) if n.upper().startswith(("LICENSE", "LICENCE", "COPYING", "NOTICE"))]
    for name in names:
        path = os.path.join(folder, name)
        if os.path.isfile(path):
            with open(path, encoding="utf-8", errors="replace") as handle:
                yield handle.read().strip()


def notices():
    linked = set(cargo("tree", "--edges", "normal", "--target", PLATFORM, "--prefix", "none", "--format", "{p}").splitlines())
    linked = {tuple(line.split()[:2]) for line in linked if line.strip()}
    users = {}
    for package in json.loads(cargo("metadata", "--format-version", "1", "--filter-platform", PLATFORM))["packages"]:
        if (package["name"], "v" + package["version"]) not in linked or package["source"] is None:
            continue
        licence = package["license"] or "see its licence file"
        title = f"{package['name']} {package['version']} ({licence}) {package['repository'] or ''}".strip()
        texts = list(licence_texts(os.path.dirname(package["manifest_path"]), licence))
        # Many libraries share a text word for word, so each is printed once.
        users.setdefault("\n\n".join(texts) or "No licence file in the package; see its repository.", []).append(title)
    parts = ["ApoEditorRust.exe contains these libraries.\n"]
    for text, titles in sorted(users.items(), key=lambda item: item[1]):
        parts.append("=" * 78 + "\n" + "\n".join(titles) + "\n" + "-" * 78 + "\n" + text + "\n")
    return "\n".join(parts), sum(map(len, users.values()))


def main():
    subprocess.run(["cargo", "build", "--release", "--locked"], cwd=ROOT, check=True)
    os.makedirs(os.path.join(OUT, "licenses"), exist_ok=True)
    shutil.copyfile(os.path.join(TARGET, "release", "ApoEditorRust.exe"), os.path.join(OUT, "ApoEditorRust.exe"))
    text, count = notices()
    with open(os.path.join(OUT, "licenses", "ApoEditorRust-libraries.txt"), "w", encoding="utf-8") as handle:
        handle.write(text)
    print(f"{OUT}: program and the licences of {count} libraries")


if __name__ == "__main__":
    main()

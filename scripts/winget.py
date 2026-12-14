"""Manifests for the Windows Package Manager (winget) for one release.

    uv run python scripts/winget.py 0.10.1

Reads the checksum of the setup program from the release on GitHub (``gh``) and writes the three
manifests to ``packaging/winget/<version>/``. They are then proposed to microsoft/winget-pkgs,
for example with ``wingetcreate submit packaging/winget/<version>``; that step is done by hand.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ID = "toelpel.PDFUnleashed"
SCHEMA = "1.10.0"
REPO = "https://github.com/toelpel/PDFUnleashed"


def checksum(version: str) -> str:
    out = subprocess.run(
        ["gh", "release", "download", f"v{version}", "-R", "toelpel/PDFUnleashed",
         "-p", "PDF-Unleashed-Setup.exe.sha256", "-O", "-"],
        capture_output=True, text=True, check=True,
    ).stdout  # fmt: skip
    value = out.split()[0].upper()
    if len(value) != 64:
        raise SystemExit(f"Keine Prüfsumme gefunden: {out!r}")
    return value


def manifests(version: str, sha256: str) -> dict[str, str]:
    head = f"# yaml-language-server: $schema=https://aka.ms/winget-manifest.{{}}.{SCHEMA}.schema.json\n"
    common = f"PackageIdentifier: {ID}\nPackageVersion: {version}\n"
    return {
        f"{ID}.yaml": head.format("version")
        + common
        + (f"DefaultLocale: de-CH\nManifestType: version\nManifestVersion: {SCHEMA}\n"),
        f"{ID}.installer.yaml": head.format("installer")
        + common
        + (
            "InstallerType: exe\nScope: user\nInstallModes:\n- interactive\n- silent\n"
            "- silentWithProgress\n"
            "InstallerSwitches:\n  Silent: /quiet\n  SilentWithProgress: /passive\n"
            '  InstallLocation: /dir="<INSTALLPATH>"\n  Log: /log="<LOGPATH>"\n'
            "ExpectedReturnCodes:\n- InstallerReturnCode: 32\n  ReturnResponse: packageInUse\n"
            "- InstallerReturnCode: 1602\n  ReturnResponse: cancelledByUser\n"
            "- InstallerReturnCode: 87\n  ReturnResponse: invalidParameter\n"
            "UpgradeBehavior: install\nProductCode: PDFUnleashed\n"
            "AppsAndFeaturesEntries:\n- DisplayName: PDF Unleashed\n  Publisher: PDF Unleashed\n"
            "  ProductCode: PDFUnleashed\n"
            "FileExtensions:\n- pdf\n"
            "Installers:\n- Architecture: x64\n"
            f"  InstallerUrl: {REPO}/releases/download/v{version}/PDF-Unleashed-Setup.exe\n"
            f"  InstallerSha256: {sha256}\n"
            f"ManifestType: installer\nManifestVersion: {SCHEMA}\n"
        ),
        f"{ID}.locale.de-CH.yaml": head.format("defaultLocale")
        + common
        + (
            "PackageLocale: de-CH\nPublisher: toelpel\n"
            f"PublisherUrl: https://github.com/toelpel\nPackageName: PDF Unleashed\n"
            f"PackageUrl: {REPO}\nLicense: AGPL-3.0-only\n"
            f"LicenseUrl: {REPO}/blob/main/LICENSE\n"
            "ShortDescription: PDFs lesen, bearbeiten, ausfüllen und ordnen. Lokal, ohne Konto, "
            "ohne Werbung.\n"
            "Description: |-\n"
            "  Ein freies PDF-Programm für Windows: Text und Bilder direkt im PDF ändern, Formulare\n"
            "  ausfüllen und erstellen, unterschreiben, Seiten ordnen, Scans durchsuchbar machen,\n"
            "  schwärzen, vergleichen und messen. Alles bleibt auf dem eigenen Computer.\n"
            "Tags:\n- pdf\n- pdf-editor\n- ocr\n- formular\n- schwaerzen\n- offline\n"
            f"ReleaseNotesUrl: {REPO}/releases/tag/v{version}\n"
            f"ManifestType: defaultLocale\nManifestVersion: {SCHEMA}\n"
        ),
    }


def main(version: str) -> None:
    folder = ROOT / "packaging" / "winget" / version
    folder.mkdir(parents=True, exist_ok=True)
    for name, text in manifests(version, checksum(version)).items():
        (folder / name).write_text(text, "utf-8", newline="\n")
    print(folder)


if __name__ == "__main__":
    main(sys.argv[1])

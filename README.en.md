# PDF Unleashed

**Read, edit, organise and sign PDFs on Windows. Free, and everything stays on your computer.**

[Deutsch](README.md) · [Download](https://github.com/toelpel/PDFUnleashed/releases/latest)

> The program speaks English, German, French and Italian. It follows the language of Windows;
> File › Sprache (Language) changes it.

<img src="docs/images/text-bearbeiten.png" alt="Rewriting a paragraph directly in the PDF" width="900">

## Install

Download **[PDF-Unleashed-Setup.exe](https://github.com/toelpel/PDFUnleashed/releases/latest/download/PDF-Unleashed-Setup.exe)** (about 150 MB, Windows 11) and open it. No administrator rights
needed. New versions install themselves when you close the program.

For companies and scripts the setup also installs silently, for all users, into a chosen folder and with
or without the AI models; see [installation options](docs/installation.md) (in German).

The program is not signed, so Windows may warn you: choose **More info**, then **Run anyway**.
If you prefer not to install it, unzip
**[PDFUnleashed-win-x64.zip](https://github.com/toelpel/PDFUnleashed/releases/latest/download/PDFUnleashed-win-x64.zip)** and start **PDF Unleashed.exe**.

## What it does

- **Edit text** by clicking on a paragraph. It reflows, and the old text is really removed, not covered up.
- **Organise pages:** move, turn, delete, insert, merge, split, number, watermark.
- **Recognise text** in scans and photos on your own computer; uncertain words are shown for checking.
- **Redact** so that the content is removed from the file, and protect files with a password.
- **Check accessibility:** missing tags, title and language, pages without text, pictures without
  description and unlabelled form fields are shown; title, language and picture descriptions can be
  added right away.
- **Check before passing on:** forgotten comments, the author, attachments, scripts, earlier versions
  and personal data are shown, and a cleaned copy can be saved.
- **Sign, fill in forms, comment, compare** two versions, read Swiss QR bills and e-invoices (ZUGFeRD, Factur-X), and add the payment part with QR code to your own invoices. Printed forms without fields can be filled in too, or turned into real fillable forms, and you can draw form fields yourself; signatures can be drawn, typed or taken from a photo.
- **Sign digitally** with a certificate of your own or from a file, keeping earlier signatures valid, and **check digital signatures** offline: who signed, and whether the document is still as signed.
- **Measure** lengths, paths, areas and angles in plans with a scale and keep them in the PDF if you like, view **two documents side by side**, **search a whole folder** of PDFs, and put scanned fronts and backs in order.
- **Local AI:** ask questions about the document and have it summarised, with links to the passages each answer is based on; search by meaning, across languages, and find names, companies and addresses for redacting. It runs offline on your computer; each model is downloaded only when you first use the feature.
- **Convert** to Word, tables to Excel, pages to images and images to PDF.
- **Shrink** files, rebuild a scan as a clean document with real text, process **many files at once**, edit bookmarks and attachments, print booklets, read aloud, present, dark mode.
- Can't find something? Press **Ctrl+K** and type what you want to do.

| | |
|---|---|
| ![Organising pages](docs/images/seiten-ordnen.png) | ![Text recognition](docs/images/texterkennung.png) |
| ![Redaction](docs/images/schwaerzen.png) | ![Dark mode](docs/images/dunkel.png) |
| ![Filling in a printed form](docs/images/ausfuellen.png) | ![Measuring a floor plan](docs/images/messen.png) |

## Privacy

No account, no cloud, no ads, no telemetry. Your documents never leave your computer. There are two
connections only: to GitHub, at start and every four hours, to ask for a new version (you can switch that off in the
**Datei** menu), and to huggingface.co when you choose to download an AI model. See the [privacy policy](PRIVACY.md).

## Code signing policy

Files are not signed yet. Each one can still be checked with its SHA-256 hash or GitHub's build
attestation; see the [code signing policy](CODE_SIGNING.md).

## Contributing and licence

See [CONTRIBUTING.md](CONTRIBUTING.md). Licence: [AGPL-3.0](LICENSE), with [third-party components](docs/licenses/README.md).

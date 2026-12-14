# ADR-0012: Local AI, with models downloaded on first use

Status: **accepted** (stage 1 asked for by the owner) · 2026-12-14

## Context
Two things the program could not do well with patterns alone:
- **Finding by meaning.** People look for "the notice period" in a contract that says "the tenancy can be
  ended with three months' notice", or ask in German about a French document.
- **Personal data without a fixed form.** E-mail addresses, IBAN or AHV numbers have a pattern (see
  `domain/sensitive.py`). Names, companies, addresses and birth dates do not.

The constraints are local and offline use, no cloud API, no accounts, no Torch (PRD), no silent
downloads, and no larger installer: the owner wants the setup program to stay the size it is.

## Decision
- **Models are not shipped.** Each AI feature names one model in `infrastructure/ai/models.json`: its
  Hugging Face repository at a fixed revision, and each file with its size and SHA-256. When a
  feature is used for the first time, a dialog says what it does, how big the model is, that it runs
  offline and that documents never leave the computer, with the model name, licence and source. Only
  **Laden** starts the download. **Datei › KI-Funktionen** lists the models, loads and removes them.
  Further stages use the same mechanism.
- **Download:** through `web.fetch` (WinHTTP, as the updates of ADR-0009), HTTPS only, to
  `huggingface.co` and `*.hf.co` (its CDN), each redirect checked. Every file has to match its size and
  SHA-256. The files go to `models/<name>.part` beside the settings and are renamed into place at the
  end; a `complete` marker records the revision. A stopped or failed download leaves nothing behind.
- **Running:** onnxruntime on the CPU, which the program already ships for text recognition, in a
  process of its own at below-normal priority (`infrastructure/ai/server.py`). It starts on first use;
  the PDF worker stays free for showing pages. The tokenizers are our own (`tokenizer.py`, a SentencePiece
  Unigram with the precompiled normaliser), so neither `tokenizers` nor `transformers` is needed. Its
  ids equal those of Hugging Face `tokenizers` on the test texts (`tests/fixtures/ai_tokens.json`).
- **Search by meaning** (`MeaningSearch`): **Nach Bedeutung** in the search bar. Each page is cut into
  passages of 12 to 90 words (`domain/passages.py`); headings go with their paragraph. Passages and their
  vectors are kept per page and page revision, so only the first question reads the whole document.
  Up to 8 hits, best first: those within 0.1 of the best, and above 0.46 cosine similarity.
- **Names, companies, addresses, birth dates** (`Names`): an option in **Suchen und zum Schwärzen
  markieren**. Found places are only marked, as all search results for redaction are. When the model is
  loaded, the share check counts them on the first 30 pages; it never offers the download itself.

## Models

| Feature | Model | Size | Licence |
|---|---|---|---|
| Search by meaning | `Xenova/bge-m3` (BAAI bge-m3), `onnx/model_int8.onnx`, CLS pooling | 586 MB | MIT |
| Names and addresses | `onnx-community/gliner_multi_pii-v1` (urchade), `onnx/model_fp16.onnx` | 596 MB | Apache-2.0 |

## Measured (spike, this machine, Windows 11, CPU)
- **Retrieval**, 20 German, French and Italian questions over 20 passages, top-1:
  bge-m3 int8 95 % (top-3 100 %, 22 ms per passage); multilingual-e5-small 60 %;
  paraphrase-multilingual-MiniLM 55 %; multilingual-e5-base 55 %; paraphrase-multilingual-mpnet 20 %.
- **Personal data**, 16 names, companies and addresses in four languages: GLiNER fp16 found 12 exactly
  and 4 nearly (a word more or less), no false hits on neutral text, about 90 ms for a short text.
  The int8 version found only 6, so fp16 it is.
- In the test contract (`tests/ui/test_local_ai_ui.py`) the right paragraph comes first for German and
  English questions; unrelated questions ("Steuererklärung") give no hit.

## Limitations
- Both models can miss and can be wrong. Hits are shown or marked, never acted on: nothing is
  redacted without the person checking it.
- Text that repeats the same filler over and over can make the name model see persons in it.
- The first search by meaning in a long document takes a while (about 20 ms per passage); the share
  check looks for names on the first 30 pages only.
- Scans need recognised text first, as for every search.
- Not measured: memory and speed on a slow computer with 8 GB.

## Why not
- **Shipping the models in the installer:** about 1.2 GB more for everybody, for features some never use.
- **An optional installer component:** the choice would have to be made before anyone knows the feature.
- **Torch, `transformers`, `sentence-transformers`, `gliner`:** hundreds of MB more, against the PRD;
  onnxruntime is already there.
- **Smaller embedding models:** measured clearly worse in German, French and Italian (see above).
- **A cloud service:** documents would leave the computer.

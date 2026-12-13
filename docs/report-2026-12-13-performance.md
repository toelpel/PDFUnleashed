# 13 December 2026: performance audit

Verdict: **PASS on Windows 11**: lint, format, all tests, native edit gate. Windows 10 and a clean PC
NOT RUN. The numbers below were measured on one development machine, warm disk cache; they compare
the code before and after on the same machine with the same script, they are not release figures.

## How it was measured
```
uv run --locked python spikes\viewer_benchmark.py      # writes artifacts\viewer.json
```
The benchmark now also records how long the page where a fling stopped takes to be sharp, what a scroll
step of the page lists costs, and searching 1000 pages (`artifacts\bench_1000.pdf`) for a rare word
and for one on every page. For "before", the same script ran with the previous `src` first on
`PYTHONPATH`.

## What was found
| # | Finding | Measured before | Done |
|---|---|---|---|
| 1 | Searching reads every page again for every query: ~8.7 ms text extraction, of which more than half is rounding the position of every character, though only pages with a match need positions | 1000 pages: 6.8 s, the same again for every new word | Fixed |
| 2 | The PDF worker and text recognition start with `spawn`, which runs `pdfunleashed.app` again: each helper loaded Qt and the whole interface | per helper 0.58 s, 77 MB private memory | Fixed |
| 3 | Thumbnails, printing and link previews replaced the display list of the page in view, so its next tile read the page again | thumbnail 3.6 ms instead of 1.4 ms, plus a rebuilt list for the page in view | Fixed |
| 4 | Renders queued for pages already scrolled past, or for an earlier zoom, stayed in the queue before the page now in view | not visible with the benchmark's fast pages (sharp after 0.06 s); matters on slow pages such as plans | Fixed |
| 5 | `xml.sax.saxutils` (for one escape function) brought `urllib.request`, `http.client` and `email` into every start | ~30 ms import | Fixed |
| 6 | Page lists ask every row for its rectangle after each scroll | 2.7 ms at 1000 pages | Left: too small to matter |
| 7 | `describe()` after every change loads every page | 47 ms at 1000 pages, in the worker | Left |
| 8 | Rendering, IPC and converting tiles to pixmaps | tile to pixmap 0.9 ms; UI blocked at most ~12 ms | Nothing to do |

## Results (same machine, same script)
| | Before | After |
|---|---|---|
| Search 1000 pages, rare word, first time | 6.8 s | 2.8 s |
| … again, or another word | 6.7 s | 0.7 s |
| Search 1000 pages, word on every page | 7.2 s | 2.6 s |
| Start of a helper process | 0.58 s, 77 MB | 0.28 s, 54 MB |
| First page, fling, zoom, page operations, save | | unchanged within noise |

## How it works now
- **Search** keeps each page's text as search sees it (`domain.search.Haystack`: folded text and,
  per letter, which character it came from; ~5 bytes a character, at most 10 million characters).
  Positions are worked out only for the matches. The kept text belongs to one handle of the document:
  every change, undo and preview opens a new one (`PdfDocument.generation`), and what was kept from
  the old one is dropped. The old one-character-at-a-time algorithm is in the tests as the reference;
  a fuzz run of 120 000 cases gave identical results.
- **`app.py`** imports Qt and the window only inside `create()` and `main()`; the Qt classes of
  starting moved to `ui/boot.py`. A test checks that running the module as a helper loads neither.
- **`render(once=True)`** draws a page directly, without keeping its display list. Used by thumbnails,
  printing, the print and split previews and link previews; the canvas still keeps its list.
- **`WorkerClient.cancel_except`** drops queued jobs of a group whose tag is no longer wanted; the
  canvas tags its renders with the tile key.

## Known limits
- Searching again still sends one request per 8 pages; at 1000 pages most of the 0.7 s are those
  round trips. Larger chunks would make it faster but leave rendering longer without its turn.
- Pages with a match still need their text read for the positions (about 4 ms a page).
- The effect of finding 4 was not measured: there is no fixture with pages that take long to draw.

## Not run
Windows 10; a clean PC; the portable build (`scripts\build.ps1`) with these changes; cold start
after a reboot.

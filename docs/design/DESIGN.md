# PDF Studio — Visual design reference

The PNGs in `mockups/` are conceptual references, not pixel-perfect specifications or evidence of implemented features. Read the relevant PNG using the image-reading capability before planning or modifying a screen. Use PRD.md for functionality and phase gates; do not implement future functionality merely because it appears in a mockup.

| Reference | Scope |
|---|---|
| 01-home-dashboard.png | Home, recent documents, favourites, open/drop files |
| 02-pdf-viewer.png | Canonical editor shell, viewer, tabs, thumbnails, properties |
| 03-text-editing.png | Inline text editing, selection, formatting |
| 04-object-editing.png | Object handles, alignment guides, layers, properties |
| 05-page-management.png | Page grid, drag and drop, multi-selection, page operations |
| 06-ocr-quality-control.png | Original vs recognition, review queue, confidence indicators |

Pending visual references: smart editing/tables, document comparison, light/dark comparison and component showcase. Do not assume those PNGs exist yet.

## Consistency rules
Use 02 as the canonical editor shell and 01 as the home reference. Reuse the same title/tab bar, toolbar hierarchy, icon set, panel widths and status bar across modes. The generated images differ in branding, labels, ordering and proportions: normalise them rather than copying inconsistencies. Keep the PDF canvas central; sidebars collapsible and resizable; prefer contextual actions and progressive disclosure. Use native text editing and accessible Qt controls, not screenshot backgrounds. Labels default to Swiss German orthography (de-CH). Use the proposed tokens in DESIGN-SYSTEM.md; adapt to DPI, window size and accessibility. OCR confidence is an estimate, not measured accuracy. Do not display fictional quality scores or unsupported actions.

## Implementation workflow
1. Read PRD.md, this file, DESIGN-SYSTEM.md and relevant mockups.
2. Identify shared components and reuse them. Describe deviations and why.
3. Implement only the active phase; test keyboard navigation, scaling and both themes as applicable.
4. Capture a screenshot of the real application on Windows and compare visually with the reference; document discrepancies. Mark unavailable checks NOT RUN.

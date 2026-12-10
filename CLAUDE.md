# PDF Studio — Development Instructions

Read `PRD.md` completely before implementation. It is the product and architecture source of truth. If requirements conflict, prioritise document integrity, user safety, local/offline operation, then UX, then feature count. Do not change the chosen stack without an ADR documenting measured evidence and alternatives.

## Rules
- Start with Phase 0 only. Build and run small real spikes before committing to the editing strategy. Never claim a Windows test was executed on a non-Windows host.
- No paid SDKs, trial licenses, cloud APIs, telemetry, accounts, external servers, or undocumented network requests. Check dependency/model/font licenses and archive notices. AGPL-3.0 is the proposed project license; verify owner acceptance before distributing.
- Use Python, PySide6 Qt Widgets, PyMuPDF and RapidOCR/ONNX CPU as proposed. Pin verified compatible versions with uv.lock. Add dependencies only with a reason. Avoid premature abstractions and duplicate PDF engines.
- UI thread must remain responsive. Native document handles live in the PDF worker; no concurrent PyMuPDF threads. Use explicit capability checks and errors. Never rasterize a whole page to fake editing. Never white-out text and pretend it is removed. Unsupported edits must fail safely.
- Never overwrite the original until validated save. Every mutation must support undo or clearly require an irreversible confirmation. Preserve PDF features when possible; warn or block otherwise. Tests must cover actual reopened PDFs, not merely UI state.
- Implement coherent shared Qt actions, themes, focus and shortcuts. Keep toolbars small. No placeholder features masquerading as finished functionality. User-facing strings translatable, default de-CH.
- Never commit private PDFs, model caches, passwords, user paths, or build outputs. Fixtures must be generated or redistributable. No silent OCR corrections to factual content.
- For each increment: write tests, implement, run lint/tests, update docs, state PASS/FAIL/NOT RUN and known limitations. Do not blindly regenerate golden files. Stop at failed phase gates and document alternatives.

## Workflow
1. Inspect repository and PRD. Create Phase 0 plan and ADR.
2. Create project skeleton, reproducible bootstrap and lockfile, fixture generator, PDF edit spike, OCR benchmark and packaging spike as specified in PRD §13.
3. Record reproducible commands, actual outcomes, and unresolved issues in `docs/phase-0-report.md`. Separate measured results from goals.
4. Once the Phase 0 gates pass and license/architecture choices are accepted, implement the next vertical slice in phase order. Prefer small commits and functional slices over scaffolding everything at once.

## Definition of Done
Feature acceptance criteria met; tests green; no accidental changes outside intended PDF region; save/reopen validated; Undo/Redo tested; errors accessible; no new paid/unknown license dependency; documentation updated. Windows release gates must run on the actual target OS versions. No unsupported feature is called complete.

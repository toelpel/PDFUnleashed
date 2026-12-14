# ADR-0013: Questions about the document, and its summary, with a small local language model

Status: **accepted** (stage 2 of the local AI, asked for by the owner) · 2026-12-14 · builds on ADR-0012

## Decision
- **Side panel › Assistent:** a question field, **Zusammenfassen** and the answers. Without the model,
  the tab explains what it does and offers **Laden …**; the model dialog of ADR-0012 says size,
  licence and source. The assistant needs the search by meaning to find passages, so both are
  loaded together when neither is there (`"needs"` in `models.json`).
- **Answers:** the question is compared with the passages of the document (ADR-0012); the five
  closest go to the model, numbered, with their page. The model is told to answer only from them, in
  the language of the question, to name the number after each statement, and otherwise to say "Das
  steht nicht im Dokument." Numbers become links that mark the passage on the page; numbers the
  model was not given are dropped. An answer without any number gets a note to check it, with all
  passages it was given as sources. Every question stands on its own: no conversation memory.
- **Summary:** the passages of the first 30 pages, in parts of about 3500 characters; with more than
  one part, each gets three bullet points first, which are then summarised. Page references "(S. 3)"
  become links. Nothing is added to or changed in the document.
- **Model:** Qwen3.5-2B (Apache-2.0), ONNX with 4-bit weights by onnx-community, 1.56 GB, run on
  onnxruntime in the AI process of ADR-0012, greedily (same question, same answer). The prompt is
  read in pieces of 64 tokens: the model gives scores for the whole vocabulary of 248 000 tokens at
  every position. A stretch of 16 tokens that comes back ends the answer (going round in circles).
- **Prompt safety:** special tokens are put in by id, never read from text. A document that contains
  `<|im_end|>` cannot end the instructions. The answer is only shown; it never triggers anything.
- **Streaming and stopping:** each piece of the answer is sent as a progress message. **Anhalten**
  sends a `stop` message past the job queue (`WorkerClient.interrupt`); the AI process checks for it
  between tokens and is free for the next question at once.
- **Tokenizer:** our own byte-level BPE (`ByteBpe`), as for the other models: Python's `re` has no
  `\p{L}`, so the pattern of `tokenizer.json` is rewritten with the characters of each Unicode
  category. Same ids as Hugging Face `tokenizers` on the test texts, including Qwen3 and Phi-4.

## Measured (spike, this machine, Windows 11, CPU, 4-bit weights)

| Model | Size | Writing | Reading | Peak memory | Mistakes on 9 tasks |
|---|---|---|---|---|---|
| **Qwen3.5-2B** | 1.5 GB | 18 tokens/s | 95 tokens/s | 1.75 GB | a missing source number, small JSON slips |
| Phi-4-mini (MIT) | 2.8 GB | 10 tokens/s | 130 tokens/s | 3.1 GB | "L'acheteur paht", an unusable file name |
| Qwen3-4B-Instruct-2507 | 4 GB | 10 tokens/s | 100 tokens/s | 6.9 GB | wrote "CHF 50" for CHF 150 in a summary |

Tasks: six questions about a German and a French contract (one not answered by the document), a
summary, invoice fields as JSON, a file name. All three found "not in the document". The smallest
model was the fastest and made no factual mistake. A short answer takes 5 to 10 seconds; with the
computer busy otherwise, about twice as long.

## Limitations
- Small models can misread, mix up numbers or leave out what matters. The panel says so, and every
  answer points at the passages it is based on.
- Only five passages are read for an answer: a question that needs the whole document (how many times
  is X mentioned?) is not answered well.
- A summary of a long document takes minutes and covers the first 30 pages.
- Scans need recognised text first.
- Not measured: computers with 8 GB of memory or older processors; Windows 10.

## Why not
- **llama.cpp, onnxruntime-genai:** another native runtime to ship and keep up to date, while
  onnxruntime is already there; llama.cpp would mean a second model format too.
- **Gemma, Llama:** their own terms of use instead of an open-source licence.
- **Larger models:** slower, more memory, and in this test not better.
- **Reading the model's own reasoning ("thinking"):** much slower for short answers; it is switched off.

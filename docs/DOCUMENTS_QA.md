# Questions and summaries about documents (vv/docqa)

The assistant can summarise a document from the user's library and answer questions about it, by voice
(「幫我摘要這份報告」, 「這份合約的付款期限是什麼時候？」) or from the Documents section
(`POST /api/docs/{id}/summary`, `POST /api/docs/{id}/ask`). It works on the document's text layer only.

## How it works

1. **Chunks** (`vv/docqa/chunk.py`): the text is split at page breaks (`\f`, from PDF extraction), then at blank
   lines and heading lines (第三條, "2. Results", "Chapter 4", markdown headings, short ALL-CAPS lines), and packed
   into chunks of at most 1,500 characters. A longer paragraph is cut at sentence ends with a 150-character
   overlap. A chunk never spans two pages, so it keeps its page number.
2. **Retrieval** (`vv/docqa/retrieve.py`): BM25 in pure Python. Tokens are lowercase English words and numbers
   (common stop words dropped) and, for Chinese, single characters plus character pairs. Traditional and
   Simplified are folded to one script, so a Simplified question finds Traditional text. Top 4 chunks; equal
   scores keep document order. No new model.
3. **Budget**: Qwen3.5-2B has an 8k context. Document text per call is kept under about 5,000 estimated tokens
   (a Chinese character ≈ 1 token, other text ≈ 3.5 characters per token), leaving room for the instructions and
   the answer.
4. **Summary** (`DocQA.summarize`): one call when the text fits the budget. Otherwise map-reduce: the chunks are
   merged into at most 8 sections, each section gets a short note, and one more call combines the notes. A very
   long document (more than about 8 × 5,000 tokens) keeps evenly spaced chunks of each section, so the summary
   of a book-length text is a sample, not complete. Summaries are cached in memory per user, document, text and
   language (32 entries, lost on restart).
5. **Questions** (`DocQA.ask`): the whole text when it fits the budget, otherwise the top BM25 chunks. The model
   may answer only from those excerpts, mentions the page when known, and says 「文件裡沒有提到。」 /
   "The document doesn't say." otherwise. For a long document where no chunk matches any word of the question, that line is returned
   without calling the model.
6. **Output**: one to a few short sentences (summary ≤ about 200 Chinese characters or 120 words), plain text
   for speech (markdown removed), Traditional Chinese with Taiwan usage for zh.

## Limits

- Scanned PDFs and images have no text layer: the assistant says so (OCR is not in phase 1).
- Quality for long or complex documents is limited by the 2B model and keyword retrieval (no synonyms: a
  question that uses other words than the document may get "the document doesn't say").
- One LLM call at a time per user; a request times out after 180 s. Calls share the GPU with chat turns.
- Logs contain document ids, call counts and timings only, never document text, questions or answers.

## Real-model check

`scripts/docs_qa_check.py` loads the configured LLM (same factory as the app), summarises the sample documents
in `tests/docs_data/` and asks four questions, printing answers and timings. GPU: run it only on a scratch
setup (see the testing rule in CLAUDE.md). `--quick` skips the long document.

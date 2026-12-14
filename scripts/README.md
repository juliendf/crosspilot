# `scripts/` — knowledge pipeline

These scripts maintain the coaching knowledge that CrossPilot injects into AI prompts. All commands run from the **repository root** with the backend virtualenv active:

```bash
source venv/bin/activate
```

## Pipeline overview

```
docs/*.pdf ──(extract_knowledge.py)──> docs/knowledge_base.md
docs/knowledge_base.md ──(generate_knowledge_summary.py)──> backend/knowledge/ai_knowledge_summary.md
backend/knowledge/ai_knowledge_summary.md ──(_load_knowledge_base())──> workout generation + Coach H chat prompts
```

`backend/services/gemini_service.py::_load_knowledge_base()` reads `backend/knowledge/ai_knowledge_summary.md` at runtime and appends any operator-supplied `CUSTOM_KNOWLEDGE_PATH` file. Re-run the scripts whenever the source documents change, then commit the regenerated summary.

## `generate_knowledge_summary.py`

Summarizes `docs/knowledge_base.md` with Gemini into a compact, prompt-optimized `backend/knowledge/ai_knowledge_summary.md` (under ~60 lines, with Core Philosophy, Fitness Levels, Standard Race Weights, Session Templates and Movement Standards sections).

```bash
# from the repository root
GEMINI_API_KEY=... python scripts/generate_knowledge_summary.py
```

- `GEMINI_API_KEY` must be set in the environment or in `backend/.env` (the script loads that file).
- Requires `docs/knowledge_base.md` to exist.
- Uses `google-genai` from `backend/requirements.txt` (`pip install -r backend/requirements.txt`).
- Exits non-zero on failure; warns when the summary exceeds 60 lines or misses a required section.

## `extract_knowledge.py`

Converts every PDF in `docs/` to Markdown and concatenates the result into `docs/knowledge_base.md`, one `# Document: <filename>` section per PDF.

```bash
# from the repository root
python scripts/extract_knowledge.py
```

- Requires the [`docling`](https://github.com/docling-project/docling) package, which is **not** a backend dependency: `pip install docling`.
- Reads PDFs from `docs/` relative to the current directory, so it must be run from the repository root.
- Overwrites `docs/knowledge_base.md`. Review the diff before committing — PDF extraction can be noisy.
- Individual PDF failures are logged and skipped; the script continues with the remaining files.

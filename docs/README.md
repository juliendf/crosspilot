# `docs/` — supporting documentation

This directory holds the backend testing guide and the knowledge-pipeline source material. User-facing documentation lives in the published site under `site/src/content/docs/`.

| Path | Purpose |
|---|---|
| `testing.md` | Backend test suite guide: architecture, fixtures, patch targets, maintenance. |
| `knowledge_base.md` | Extracted reference material (converted from the PDFs in this directory) used to build the AI coaching knowledge. |
| `*.pdf` | Source training documents. |

## Knowledge pipeline

`docs/*.pdf` → `docs/knowledge_base.md` → `backend/knowledge/ai_knowledge_summary.md`, driven by the scripts in `scripts/`:

```bash
# from the repository root, backend venv active
pip install docling                     # one-off, for PDF extraction
python scripts/extract_knowledge.py     # docs/*.pdf -> docs/knowledge_base.md
GEMINI_API_KEY=... python scripts/generate_knowledge_summary.py  # -> backend/knowledge/ai_knowledge_summary.md
```

At runtime, `backend/services/gemini_service.py::_load_knowledge_base()` injects `backend/knowledge/ai_knowledge_summary.md` (plus the optional `CUSTOM_KNOWLEDGE_PATH` file) into workout generation, plan-session generation and Coach H chat prompts. See `scripts/README.md` for details on each script.

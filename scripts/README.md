#!/usr/bin/env python3
"""
Knowledge Base Summarization Script

This script uses Gemini AI to generate a concise, structured summary
from the comprehensive knowledge base document, optimized for AI prompts.

Usage:
    cd backend
    python scripts/generate_knowledge_summary.py

Requirements:
    - GEMINI_API_KEY environment variable set
    - docs/knowledge_base.md exists
    - Python dependencies installed (pip install -r requirements.txt)

Output:
    - Updates backend/knowledge/ai_knowledge_summary.md
    - Console feedback on success/failure
"""
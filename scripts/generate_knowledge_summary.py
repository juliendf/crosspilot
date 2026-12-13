#!/usr/bin/env python3
"""
Knowledge Base Summarization Script

This script uses Gemini AI to generate a concise, structured summary
from the comprehensive knowledge base document, optimized for AI prompts.
"""

import os
import json
from pathlib import Path
from google import genai
from google.genai import types
from dotenv import load_dotenv

# Load environment variables from backend/.env before creating the client.
env_path = Path(__file__).parent.parent / "backend" / ".env"
load_dotenv(env_path)
api_key = os.getenv("GEMINI_API_KEY")
client = genai.Client(api_key=api_key) if api_key else None

def main():
    """Main function to generate knowledge summary."""
    print("🔄 Loading environment and configuring Gemini...")

    if not api_key:
        print("❌ Error: GEMINI_API_KEY not found in environment variables")
        return False

    print("📖 Reading knowledge base...")

    # Read knowledge base
    kb_path = Path(__file__).parent.parent / "docs" / "knowledge_base.md"
    if not kb_path.exists():
        print(f"❌ Error: Knowledge base not found at {kb_path}")
        return False

    try:
        with open(kb_path, "r", encoding="utf-8") as f:
            knowledge_content = f.read()
    except Exception as e:
        print(f"❌ Error reading knowledge base: {e}")
        return False

    print("🤖 Generating optimized summary...")

    # System instruction for summarization
    system_instruction = """You are an expert AI prompt engineer specializing in condensing technical training documents for fitness coaching AIs. Your task is to create concise, structured summaries that capture essential knowledge while maintaining accuracy and usability for AI-driven workout generation and coaching.

Guidelines:
- Extract core training philosophy and principles
- Include fitness level classifications and scaling strategies
- Capture standard equipment weights and specifications
- Document session templates and workout structures
- List movement standards and technical cues
- Include programming logic and periodization concepts
- Use clear markdown structure with headers and bullet points
- Keep total length under 60 lines
- Prioritize information density over completeness
- Use consistent formatting and terminology
- Ensure all key concepts are represented
- Structure for easy parsing by AI models
- Use standardized language and abbreviations
- Include quantifiable metrics where possible
- Maintain trademark compliance (avoid "Hyrox", "CrossFit")
- Start with ## Core Philosophy section
- Include tables for weights and classifications
- End with programming guidelines"""

    # Configure generation
    generation_config = types.GenerateContentConfig(
        temperature=0.3,  # Lower temperature for more consistent summaries
        max_output_tokens=2000,
        system_instruction=system_instruction,
    )

    # Create user prompt
    user_prompt = f"""Analyze this comprehensive training methodology document and create a structured summary optimized for AI prompts.

DOCUMENT CONTENT:
{knowledge_content}

Remember: Keep it under 60 lines, focus on essentials, use markdown formatting with headers, bullets, and tables where appropriate."""

    try:
        # Generate summary
        response = client.models.generate_content(
            model="gemini-2.5-flash-lite",
            contents=user_prompt,
            config=generation_config,
        )
        summary_content = response.text.strip()

        # Basic validation
        lines = summary_content.split('\n')
        if len(lines) > 60:
            print(f"⚠️  Warning: Generated summary is {len(lines)} lines (target <60)")

        # Check for required sections
        required_sections = ["Core Philosophy", "Fitness Levels", "Standard Race Weights", "Session Templates", "Movement Standards"]
        missing_sections = []
        for section in required_sections:
            if f"## {section}" not in summary_content and f"### {section}" not in summary_content:
                missing_sections.append(section)

        if missing_sections:
            print(f"⚠️  Warning: Missing sections: {', '.join(missing_sections)}")

        print("💾 Writing summary to file...")

        # Write to target location
        output_path = Path(__file__).parent.parent / "backend" / "knowledge" / "ai_knowledge_summary.md"
        output_path.parent.mkdir(exist_ok=True)

        with open(output_path, "w", encoding="utf-8") as f:
            f.write("# Hyrox AI Coach Knowledge Base\n\n")
            f.write(summary_content)
            f.write("\n")

        print(f"✅ Success! Summary generated and saved to {output_path}")
        print(f"📊 Summary length: {len(lines)} lines")

        return True

    except Exception as e:
        print(f"❌ Error generating summary: {e}")
        return False

if __name__ == "__main__":
    success = main()
    exit(0 if success else 1)
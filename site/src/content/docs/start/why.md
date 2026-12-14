---
title: Why CrossPilot
description: Hybrid Hyrox/CrossFit training that adapts to you, self-hosted, with your choice of AI backend.
---

CrossPilot is an open-source training platform for hybrid athletes — people who mix Hyrox races, CrossFit WODs and running in the same week. It generates personalized training sessions, paces them with a built-in smart timer, coaches you through them in an interactive chat, and builds adaptive multi-week training plans.

Everything runs in a single Docker container on hardware you control, with the AI backend of your choice.

## The problem it solves

Generic workout generators and whiteboard WODs ignore context. A hybrid athlete's training has to account for:

- **Race calendar** — a race simulation eight weeks out is not a Tuesday session two days after a hard strength day.
- **Equipment reality** — hotel gym, garage setup, full box: the session should fit what exists.
- **Recovery and feedback** — what you completed, skipped, and how hard it felt last week changes what comes next.

CrossPilot handles this with adaptive plans: sessions are generated on demand from your plan skeleton, your recent completed and skipped sessions, and the perceived difficulty you report.

## The four pillars

### AI workout generation

Sessions are generated around your fitness level, target intensity and focus — 16 presets spanning long intensity, running, race simulation, functional skills, weight loss, strength & tech, Olympic power, gymnastic skill, metcon grind, base strength, functional bodybuilding, sweat, metabolism, duo partner, easy recovery and grip — plus the equipment you declare. Every workout comes with a timer configuration matched to its format.

### Smart timer

The timer configures itself per format: `FOR_TIME` (count-up with target time), `AMRAP` (countdown round counter), `EMOM` (per-minute rounds) and `TABATA` (work/rest intervals). You press start and train.

### Coach H chat

A streaming AI coach that knows the workout currently on screen. Ask it to adjust intensity or duration, swap exercises for your equipment, explain movement standards, or give a pacing strategy. When the endpoint supports tools, Coach H modifies the workout **in place, mid-conversation** — the change lands on the same workout card, not in a chat bubble.

### Adaptive training plans

Generate a multi-week plan skeleton, then generate each session individually when you get to it. Each generation receives adaptive context from your recent feedback, so a skipped week bends the plan instead of breaking it.

## Self-hosted by design

- **Single container.** One image runs the FastAPI backend and serves the built React app. One `docker compose up -d`.
- **Your database.** SQLite persisted to a `./data` volume by default; PostgreSQL with one extra compose file.
- **Bring your own model.** Gemini by default, or any OpenAI-compatible endpoint: OpenAI, OpenRouter, or a local Ollama or LM Studio. Point it at Ollama and your training data never leaves your machine.
- **No telemetry.** Nothing phones home.

## Open source

CrossPilot is licensed under [AGPL-3.0](https://github.com/juliendf/crosspilot/blob/main/LICENSE): free to self-host and modify, and anyone offering it as a network service must make their modified source available.

Next: [the quickstart](/start/quickstart/) gets you from zero to a running instance in three steps.

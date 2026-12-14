---
title: Your first workout
description: Generate a session, run it with the smart timer, and coach it live with Coach H.
---

This page walks through the core loop: generate, run, adjust.

## Generate a session

Open the app at `http://localhost:8000` and go to the workout generator. You choose:

- **Fitness level** — beginner to advanced.
- **Intensity** — how hard the session should hit.
- **Focus** — one of 16 presets (long intensity, race simulation, strength & tech, Olympic power, gymnastic skill, metcon grind, duo partner, grip, …) or none.
- **Equipment** — what you actually have available.

The result is a structured session with a title, blocks, and a `timerConfig` derived from its format. Save it to your library (workout history) when you like it.

## Run it with the smart timer

The timer reads the workout format and configures itself:

| Format | Behaviour |
|---|---|
| `FOR_TIME` | Count-up clock with a target time to finish under. |
| `AMRAP` | Countdown clock with round counter — as many rounds as possible. |
| `EMOM` | Every minute on the minute, one round per interval. |
| `TABATA` | Alternating work/rest intervals. |

No manual setup: the timer knows the time caps and intervals from the workout.

## Coach it live with Coach H

Open the chat on a workout and Coach H sees the current session. Useful prompts:

- *"I only have 30 minutes — cut it down."*
- *"No rower available, swap it for something on the bike."*
- *"This is too hot for tomorrow after yesterday's session — lower the intensity."*
- *"What's a good pacing strategy for the run portions?"*

Responses stream in. When the AI endpoint supports tool calling, Coach H can **modify the workout in place** mid-conversation — you see the workout card update rather than a suggested text version. If your endpoint does not support tools, set `AI_SUPPORTS_TOOLS=false` and the coach advises in chat instead (see [AI providers](/self-hosting/ai-providers/)).

## Adaptive training plans

For structured training over weeks:

1. **Generate a plan** from the training plan page — a multi-week skeleton based on your profile and goal. Free-tier instances keep one active plan; paid tiers can keep several.
2. **Generate sessions on demand.** Each session is generated when you reach it, with adaptive context from your recent completed and skipped sessions and the perceived difficulty you reported. Cached sessions that you already generated cost no quota.
3. **Close the loop.** After training, mark the session completed or skipped, set its perceived difficulty and add notes. The next generation uses that feedback.

## Where your data lives

Every saved workout, plan and feedback entry is stored in your own database — `./data/crosspilot.db` with the default SQLite setup, or your PostgreSQL instance. Nothing leaves your deployment except the AI requests you configure, which go only to the provider you chose.

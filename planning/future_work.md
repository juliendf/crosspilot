Future Work: Reliable Workout Updates via Chat
Date: 2026-02-01

Context
- During an interactive chat, the AI coach can propose workout edits (e.g., "replace Wall Balls with Kettlebell Swings"). In some cases the model responds conversationally but does not invoke the `update_workout` tool, so the frontend never receives a `workout_update` event and the UI does not reflect the change.

Problem
- The system must reliably propagate coach-driven workout edits to the UI and persist them when appropriate. Current mitigations: backend fallback generation and frontend confirmation handling. These are pragmatic but incomplete.

Proposed Improvements (prioritized)
1. Tool-First Prompting (High) — Update system instructions and response schema so the model always issues an explicit `update_workout` tool call when suggesting or applying workout changes. This reduces need for heuristic fallbacks.
2. Persist Updates (High) — When a `workout_update` is emitted and the user confirms, automatically save a draft/updated workout in the workout store (with metadata: modifiedBy, modificationReason, timestamp). Allow user to explicitly save final version later.
3. Robust Intent Parsing (Medium) — Replace simple regex heuristics with a small intent-classifier (lightweight rule-based or ML) to detect modification intent/confirms in chat history to reduce false positives/negatives.
4. Audit Trail & Versioning (Medium) — Add versioning to workouts in the workout store so modifications are recorded (previous versions retained) and can be reverted or inspected in history.
5. Integration Tests (Low) — Add an integration test that mocks the Gemini/chat stream and asserts frontend receives `workout_update` events under conversational and tool-call flows.

Acceptance Criteria
- The frontend updates the displayed workout when the coach suggests an edit and the user confirms, every time for the tested flows.
- A new workout record is created (or existing draft updated) when an update is applied, with modification metadata.
- No regressions in existing generator behavior or session duration preservation.

Related Files & Areas
- backend/services/gemini_service.py (tool handling, fallback logic, logging)
- backend/api/routes/chat.py (SSE streaming response)
- frontend/src/components/WorkoutChat.tsx (confirmation handling, pendingModification)
- frontend/src/components/CustomWorkout.tsx (onUpdate handler and save flow)
- backend/services/storage_service.py (save draft/persist)

Notes
- Keep initial changes small and observable (log markers) then iterate. Coordinate any schema changes with frontend types (`frontend/src/types.ts`).
- If we automate persistence, be careful with write frequency and user intent (draft vs final save) to avoid polluting users' history.

Owner: @julien (suggested)

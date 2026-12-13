# Backend Code Quality Review

> Branch: `feature-betaFixes` — reviewed 2026-03-19

---

## Summary

| Category | Severity | Count | Example |
|---|---|---|---|
| `print()` instead of structured logging | Medium | 14+ | `workouts.py:65`, `firestore_service.py:95` |
| Bare exception handlers | High | 5+ | `auth.py:59`, `rate_limit.py:162` |
| Missing input validation / prompt injection | High | 2 | `gemini_service.py:111`, `feedback.py` |
| Authorization inconsistencies | High | 3 | `workouts.py:168`, `wods.py:31`, `admin.py:24` |
| Sensitive data in error responses | Medium | 3 | `auth.py:62`, `feedback.py:36` |
| In-memory rate limiter (not multi-instance safe) | High | 1 | `rate_limit.py:193` |
| N+1 queries in admin | Medium | 1 | `admin_service.py:33–45` |
| Silent failures | Medium | 2 | `admin_service.py:125`, `rate_limit.py:165` |
| Hardcoded model name mismatch | Low | 1 | `gemini_service.py:420` |
| Test gaps on critical error paths | Medium | — | rate limit fail-open, streaming errors |

---

## 1. Logging

**Issue:** `print()` is used throughout instead of Python's `logging` module. Production logs are unstructured, unfilterable, and not routed to Cloud Logging.

Affected files:
- `api/deps.py:21`
- `api/routes/workouts.py:48, 65, 77, 83, 127, 142, 155, 174`
- `api/routes/users.py:39, 62, 113`
- `services/firestore_service.py:95, 173, 190, 203, 223, 267, 280, 298, 311, 319, 330, 344, 365, 376`
- `services/admin_service.py:30, 45, 77`
- `services/gemini_service.py:74, 84, 596, 598`

**Fix:** Replace all `print()` with `logger = logging.getLogger(__name__)` per module, use `logger.info/warning/error/exception`.

---

## 2. Security

### 2.1 Error messages leak internals

- `api/middleware/auth.py:62` — `detail=f"Authentication failed: {e}"` sends the raw exception to the client.
- `api/routes/workouts.py:128` — `detail=f"Failed to save workout: {str(e)}"` same issue.

**Fix:** Return generic messages to clients (`"Authentication failed"`, `"Internal error"`), log the actual exception server-side.

### 2.2 Prompt injection risk

- `services/gemini_service.py:111` — User input embedded directly into Gemini prompt with no sanitization:
  ```python
  "user_input": f"Original Workout Context: {json.dumps(context_obj)}. Modification: {instr}",
  ```

**Fix:** Sanitize/truncate `instr` before injecting into prompts. Consider a maximum length and a character whitelist or a prompt injection detection step.

### 2.3 Authorization gaps

- `api/routes/workouts.py:168–169` — Workout ownership is validated post-fetch (compare `userId` after Firestore read). An attacker with a valid session can enumerate workout IDs.
  - **Fix:** Scope the Firestore query by `userId` at retrieval time.
- `api/routes/wods.py:31–41` — `/api/wods/today` accepts unauthenticated requests (not necessarily wrong, but undocumented design decision).
- `api/routes/admin.py:18–27` — `admin_profile` dependency is declared but never used inside `update_user()` and `delete_user()`. No audit log of who performed the action.

### 2.4 Feedback userId exposure

- `api/routes/feedback.py:36` — `userId` is stored in `FeedbackRecord`. Comment acknowledges anonymity concern but the admin route `GET /api/feedback/admin` returns it in full. Either enforce anonymity or document the decision.

---

## 3. Error Handling

### 3.1 Rate limiter fail-open

- `api/middleware/rate_limit.py:162–165` — On any Firestore exception, the rate limit check silently passes (`return True`). A DB outage gives every user unlimited access with no alert.
  - **Fix:** Log at `ERROR` level and consider a fallback deny-by-default or circuit breaker.

- `services/firestore_service.py:161–165` — Same fail-open pattern in `check_rate_limit()` with only a `print()`.

### 3.2 Auth middleware

- `api/middleware/auth.py:59–64` — Catches all exceptions with `except Exception`. Firebase-specific errors (e.g., token revoked vs. network error) are indistinguishable.

### 3.3 Admin partial failure

- `services/admin_service.py:123–126` — `delete_user_service()` silently continues if Firebase Auth deletion fails. If Auth deletion fails after Firestore deletion succeeds, the user account is orphaned in Firebase Auth.
  - **Fix:** Either wrap in a transaction-like pattern (delete Auth first, then Firestore) or raise on Auth failure.

### 3.4 Masked exception in WODs

- `services/firestore_service.py:301–319` — `get_recent_wods()` catches `e2` but re-raises the original `e`, masking the true error context from the retry path.

---

## 4. Architecture

### 4.1 In-memory chat rate limiter not multi-instance safe

- `api/middleware/rate_limit.py:193` — `chat_limiter` is a module-level `InMemoryRateLimiter` singleton. On Cloud Run with multiple instances, each instance has its own counter — the per-minute limit is not enforced globally.
  - **Fix:** Use Firestore or Redis for distributed rate limiting, consistent with the weekly quota approach.

### 4.2 Hardcoded model name inconsistency

- `services/gemini_service.py:420` — Model `"gemini-2.5-flash-lite"` is hardcoded here, while `CLAUDE.md` documents `gemini-2.0-flash-exp`.
  - **Fix:** Centralise the model name in config/env var.

### 4.3 No centralised config/settings

- Beta code validation uses `os.getenv("BETA_CODE")` inline in `api/routes/users.py`. No Pydantic `Settings` model or central config.
  - **Fix:** Add a `config.py` with a `Settings` class (Pydantic `BaseSettings`) to validate env vars at startup.

---

## 5. Performance

### 5.1 N+1 in admin user list

- `services/admin_service.py:33–45` — `list_users_service()` fetches all Firestore users then batches Firebase Auth lookups. For large user sets this creates multiple sequential round trips.
  - **Fix:** Accept as-is for small beta scale; revisit before scaling.

### 5.2 Firestore composite index not explicit

- `services/firestore_service.py:119–120` — `where('userId', '==', ...).order_by('createdAt')` requires a composite index. No index is defined in Terraform IaC.
  - **Fix:** Add explicit index definitions in `firestore.indexes.json` or Terraform.

---

## 6. Testing

### 6.1 No test for rate limit fail-open

No test exercises the path where Firestore raises an exception during `check_rate_limit()`. The current behavior (fail-open silently) is both untested and likely wrong for production.

### 6.2 No test for streaming error handling

Chat streaming error path (`api/routes/chat.py`) is not covered. An exception mid-stream would leave the client connection in an unknown state.

### 6.3 Admin authorization negative tests incomplete

`tests/test_admin.py` should verify 403 for non-admin users on every admin endpoint. Spot-check this coverage.

---

## 7. Minor / Low

- `api/middleware/rate_limit.py:6–7` — Duplicate comment `# Rate limit configuration`.
- `services/firestore_service.py:243–264` — Batch deletion limited to 400 (conservative vs. Firestore's 500 max). Fine, but comment why.
- Inconsistent field naming: Firestore documents mix `camelCase` (`activeDays`, `totalWorkoutsGenerated`) with Python `snake_case` models — no serialization layer normalises this.

---

## Priority Order

1. **High / fix before prod traffic:**
   - Distributed rate limiter (multi-instance)
   - Error messages leaking internals
   - Rate limit fail-open (silent, no alert)
   - Prompt injection in Gemini service
   - Auth error broad catch exposing details

2. **Medium / fix in this sprint:**
   - Replace all `print()` with structured logging
   - Admin orphan on partial delete
   - Firestore workout query scoped by userId
   - Test coverage: rate limit fail-open + streaming errors

3. **Low / backlog:**
   - Central config/settings module
   - Firestore composite index in IaC
   - Feedback userId anonymisation decision
   - Model name env var

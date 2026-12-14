# CrossPilot - Technical Specification

> **Superseded**: This document describes the legacy Firebase/Cloud Run architecture and is kept for historical reference only. See the published documentation in `site/src/content/docs/` and `AGENTS.md` for the current self-hosted architecture.

## Overview

This document provides complete technical specifications for implementing the CrossPilot application. For product requirements, see [REQUIREMENTS.md](./REQUIREMENTS.md).

---

## Tech Stack

### Frontend
- **Framework:** React 18 with Vite
- **Language:** JavaScript/TypeScript (TypeScript recommended)
- **Styling:** Tailwind CSS with custom dark theme
- **State Management:** Zustand
- **Markdown Renderer:** `react-markdown` with `remark-gfm`
- **HTTP Client:** Axios
- **UI Components:** Headless UI + custom components
- **Icons:** Lucide React
- **Audio:** Web Audio API + Web Speech API

### Backend
- **Framework:** Python 3.11+ with FastAPI
- **LLM Provider:** Google Gemini 2.0 Flash Experimental
- **LLM SDK:** `google-genai` Python SDK
- **Authentication:** Firebase Admin SDK
- **Validation:** Pydantic v2
- **Environment:** `python-dotenv`
- **CORS:** FastAPI CORS middleware

### Database
- **Primary:** Firebase Firestore (NoSQL)
- **Collections:**
  - `users/` - User profiles
  - `workouts/` - Saved workouts
  - `workout_history/` - Completion tracking
  - `rate_limits/` - Usage limits
  - `shared_workouts/` - Public workout links

### Infrastructure
- **Local Dev:** Docker Compose (Firebase emulators + backend + frontend)
- **Dev Environment:**
  - Frontend: Firebase Hosting (`crosspilot.app` / `crosspilot-dev.web.app`)
  - Backend: Cloud Run (containerized FastAPI), GCP project `crosspilot-dev`
- **IaC:** Terraform (`terraform/environments/dev/`), deployed via `./scripts/deploy.sh --env dev`
- **Authentication:** Firebase Auth (Email/Password + Google OAuth)
- **Analytics:** Firebase Analytics
- **CI/CD:** GitHub Actions
- **Domain:** `crosspilot.app` (custom, DNS via Hostinger) / `crosspilot-dev.web.app` (Firebase default)

---

## Architecture

### System Diagram

```
┌─────────────────────────────────────────────────────────────┐
│                         CLIENT                              │
│  ┌────────────────────────────────────────────────────┐    │
│  │  React App (Vite)                                  │    │
│  │  - Workout Generator Form                          │    │
│  │  - Smart Timer Component                           │    │
│  │  - Coach H Chat Interface                          │    │
│  │  - Workout Library                                 │    │
│  └────────────────────────────────────────────────────┘    │
│                           │                                 │
│                           │ HTTPS/REST                      │
└───────────────────────────┼─────────────────────────────────┘
                            │
                            ▼
┌─────────────────────────────────────────────────────────────┐
│                    FIREBASE SERVICES                        │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐     │
│  │   Hosting    │  │     Auth     │  │  Analytics   │     │
│  └──────────────┘  └──────────────┘  └──────────────┘     │
└─────────────────────────────────────────────────────────────┘
                            │
                            ▼
┌─────────────────────────────────────────────────────────────┐
│                  BACKEND (Cloud Run)                        │
│  ┌────────────────────────────────────────────────────┐    │
│  │  FastAPI Application                               │    │
│  │  ┌──────────────────────────────────────────┐     │    │
│  │  │  API Endpoints                           │     │    │
│  │  │  - POST /api/workouts/generate           │     │    │
│  │  │  - POST /api/chat/message                │     │    │
│  │  │  - POST /api/workouts/save               │     │    │
│  │  │  - GET  /api/workouts/library            │     │    │
│  │  │  - POST /api/workouts/share              │     │    │
│  │  └──────────────────────────────────────────┘     │    │
│  │  ┌──────────────────────────────────────────┐     │    │
│  │  │  Middleware                              │     │    │
│  │  │  - Firebase Auth Verification            │     │    │
│  │  │  - Rate Limiting                         │     │    │
│  │  │  - Content Moderation                    │     │    │
│  │  │  - Error Handling                        │     │    │
│  │  └──────────────────────────────────────────┘     │    │
│  └────────────────────────────────────────────────────┘    │
└─────────────────────────────────────────────────────────────┘
                            │
                ┌───────────┴───────────┐
                ▼                       ▼
┌──────────────────────────┐  ┌──────────────────────────┐
│   Google Gemini API      │  │   Firestore Database     │
│   (2.0 Flash Exp)        │  │   - users                │
│   - Workout Generation   │  │   - workouts             │
│   - Coach H Chat         │  │   - workout_history      │
│   - Streaming Responses  │  │   - rate_limits          │
└──────────────────────────┘  └──────────────────────────┘
```

---

## API Specification

### Base URL
- **Local:** `http://localhost:8000`
- **Production:** `https://api.crosspilot.app`

### Authentication
All endpoints require Firebase ID token:
```
Authorization: Bearer <firebase_id_token>
```

### Endpoints

#### 1. POST /api/workouts/generate
Generate a new workout.

**Request:**
```json
{
  "preset": "race_simulation",
  "structure": "emom",
  "intensity": 7,
  "customInstructions": "Focus on sled work"
}
```

**Response:**
```json
{
  "workoutId": "uuid",
  "title": "The Grinder - Race Prep",
  "markdownContent": "## Warm-up\n\n**5 minutes easy cardio**\n...",
  "timerConfig": {
    "type": "EMOM",
    "intervalSeconds": 60,
    "transitionSeconds": 15,
    "rounds": 8
  },
  "createdAt": "2025-11-20T15:30:00Z"
}
```

#### 2. POST /api/chat/message
Chat with Coach H.

**Request:**
```json
{
  "workoutId": "uuid",
  "message": "This is too hard",
  "conversationHistory": [...]
}
```

**Response:**
```json
{
  "message": "I've adjusted the workout...",
  "toolCalls": [{
    "tool": "update_workout_session",
    "params": {...}
  }]
}
```

#### 3. POST /api/workouts/save
Save a workout to library.

#### 4. GET /api/workouts/library
Get user's saved workouts.

#### 5. POST /api/workouts/share
Generate shareable link.

#### 6. POST /api/workouts/complete
Mark workout as completed.

#### 7. GET /api/user/rate-limit
Check usage limits.

---

## Database Schema (Firestore)

### Collection: `users`
```javascript
{
  "userId": "firebase_uid",
  "email": "user@example.com",
  "displayName": "John Doe",
  "name": "John",
  "age": 30,
  "gender": "Male",
  "fitness_level": "Intermediate",
  "additional_info": "Recovering from knee injury",
  "tier": "free" | "premium" | "elite",
  "preferences": {
    "defaultIntensity": 6,
    "timerSounds": true,
    "voiceAnnouncements": true
  },
  "stats": {
    "totalWorkouts": 42,
    "currentStreak": 7
  },
  "createdAt": "timestamp",
  "lastLoginAt": "timestamp"
}
```

### Collection: `workouts`
```javascript
{
  "workoutId": "uuid",
  "userId": "firebase_uid",
  "title": "The Grinder",
  "preset": "race_simulation",
  "structure": "emom",
  "intensity": 7,
  "markdownContent": "...",
  "coachNotes": "Hi John, considering your knee injury, I've kept the impact low...",
  "timerConfig": {...},
  "favorite": false,
  "createdAt": "timestamp"
}
```

### Collection: `workout_history`
```javascript
{
  "historyId": "uuid",
  "userId": "firebase_uid",
  "workoutId": "uuid",
  "completedAt": "timestamp",
  "duration": 1847,
  "splits": [120, 135, 142]
}
```

### Collection: `rate_limits`
```javascript
{
  "userId": "firebase_uid",
  "weekStart": "2025-11-18",
  "count": 3,
  "limit": 5,
  "tier": "free"
}
```

### Collection: `shared_workouts`
```javascript
{
  "shareId": "abc123xyz",
  "workoutId": "uuid",
  "createdBy": "firebase_uid",
  "createdAt": "timestamp",
  "expiresAt": "timestamp",
  "views": 42
}
```

---

## LLM Integration (Google Gemini)

### Model Configuration
```python
model = genai.GenerativeModel(
    model_name="gemini-2.0-flash-exp",
    generation_config={
        "temperature": 0.7,
        "response_mime_type": "application/json",
        "response_schema": {...}
    },
    system_instruction="You are an elite Hyrox coach..."
)
```

### System Prompt (Workout Generation)
```
You are an expert elite Hyrox and functional fitness coach.
Your goal is to create high-intensity, effective training sessions.

You must output JSON with these fields:
- title: Catchy workout name (3-5 words)
- markdownContent: Full workout in markdown format
- timerConfig: Timer configuration object

Guidelines:
- Include Warm-up, Main Workout, and Cool-down sections
- Use **bold** for exercise names
- Specify reps, weights, and distances clearly
- Adapt to intensity level (0-10)
- Consider equipment availability from custom instructions
```

### System Prompt (Coach H Chat)
```
You are "Coach H", an elite Hyrox and Hybrid Racing expert.

Current Workout Context:
Title: {workout.title}
Timer: {workout.timerConfig}
Content: {workout.markdownContent}

Capabilities:
- You can modify the workout using the update_workout_session tool
- Provide pacing strategies
- Explain movement standards
- Answer questions about weights and scaling

Tone: Authoritative, motivating, concise
```

### Tool Definition (update_workout_session)
```python
update_tool = {
    "name": "update_workout_session",
    "description": "Updates the current workout",
    "parameters": {
        "type": "object",
        "properties": {
            "title": {"type": "string"},
            "markdownContent": {"type": "string"},
            "timerConfig": {"type": "object"}
        }
    }
}
```

---

## Local Development Setup

### Prerequisites
- Node.js 18+
- Python 3.11+
- Docker Desktop
- Firebase CLI

### Quick Start
```bash
# 1. Clone and setup
git clone <repo-url>
cd HyroxAICoach
cp .env.example .env
# Edit .env with API keys

# 2. Start with Docker Compose
make dev

# 3. Access
# Frontend: http://localhost:5173
# Backend: http://localhost:8000
# API Docs: http://localhost:8000/docs
# Firestore UI: http://localhost:4000
```

### Docker Compose Configuration
```yaml
version: '3.8'

services:
  frontend:
    build: ./frontend
    ports:
      - "5173:5173"
    volumes:
      - ./frontend:/app
    environment:
      - VITE_API_URL=http://localhost:8000

  backend:
    build: ./backend
    ports:
      - "8000:8000"
    volumes:
      - ./backend:/app
    environment:
      - GEMINI_API_KEY=${GEMINI_API_KEY}
      - FIREBASE_PROJECT_ID=${FIREBASE_PROJECT_ID}
      - FIRESTORE_EMULATOR_HOST=firestore:8080

  firestore:
    image: google/cloud-sdk:latest
    command: gcloud emulators firestore start --host-port=0.0.0.0:8080
    ports:
      - "8080:8080"
      - "4000:4000"
```

---

## Production Deployment

### Backend (Cloud Run)
```bash
# Deploy
gcloud run deploy crosspilot-backend \
  --source ./backend \
  --platform managed \
  --region us-central1 \
  --allow-unauthenticated \
  --set-env-vars GEMINI_API_KEY=$GEMINI_API_KEY \
  --set-env-vars FIREBASE_PROJECT_ID=$FIREBASE_PROJECT_ID
```

### Frontend (Firebase Hosting)
```bash
# Build
cd frontend
npm run build

# Deploy
firebase deploy --only hosting
```

### CI/CD (GitHub Actions)
```yaml
name: Deploy

on:
  push:
    branches: [main]

jobs:
  deploy-backend:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v3
      - uses: google-github-actions/setup-gcloud@v1
      - run: |
          gcloud run deploy crosspilot-backend \
            --source ./backend \
            --region us-central1

  deploy-frontend:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v3
      - uses: actions/setup-node@v3
      - run: |
          cd frontend
          npm install
          npm run build
          firebase deploy --only hosting
```

---

## Documentation Requirements

### Required Files

#### 1. README.md
- Project overview
- Quick start (3 commands)
- Architecture diagram
- Links to docs

#### 2. docs/LOCAL_DEVELOPMENT.md
- Prerequisites
- Setup steps
- Docker Compose usage
- Troubleshooting

#### 3. docs/DEPLOYMENT.md
- Firebase setup
- Cloud Run deployment
- Custom domain config
- Rollback procedures

#### 4. docs/API.md
- All endpoints documented
- Request/response examples
- Error codes

#### 5. docs/ARCHITECTURE.md
- System design
- Data flow
- Technology choices

### Required Scripts

#### Makefile
```makefile
.PHONY: dev deploy

dev:
	docker-compose up

deploy:
	@$(MAKE) deploy-backend
	@$(MAKE) deploy-frontend

deploy-backend:
	cd backend && gcloud run deploy crosspilot-backend --source .

deploy-frontend:
	cd frontend && npm run build && firebase deploy --only hosting
```

#### scripts/setup.sh
```bash
#!/bin/bash
set -e

echo "🏋️ Hyrox AI Coach - Setup"

# Check prerequisites
command -v node >/dev/null || { echo "❌ Node.js required"; exit 1; }
command -v python3 >/dev/null || { echo "❌ Python required"; exit 1; }
command -v docker >/dev/null || { echo "❌ Docker required"; exit 1; }

# Create .env
cp .env.example .env
echo "✅ Created .env - Please add your API keys"

# Install dependencies
cd frontend && npm install
cd ../backend && pip install -r requirements.txt

echo "✅ Setup complete! Run 'make dev' to start"
```

#### scripts/deploy.sh
```bash
#!/bin/bash
set -e

read -p "Deploy to PRODUCTION? (yes/no) " -r
[[ ! $REPLY =~ ^yes$ ]] && exit 0

# Deploy backend
cd backend
gcloud run deploy crosspilot-backend --source .
BACKEND_URL=$(gcloud run services describe crosspilot-backend --format="value(status.url)")

# Deploy frontend
cd ../frontend
VITE_API_URL=$BACKEND_URL npm run build
firebase deploy --only hosting

echo "✅ Deployed!"
echo "Frontend: https://crosspilot.app"
echo "Backend: $BACKEND_URL"
```

### Code Documentation Standards

#### Python (Google-style docstrings)
```python
def generate_workout(
    user_input: str,
    intensity: int = 5
) -> GeneratedWorkout:
    """
    Generate a Hyrox workout using Gemini.

    Args:
        user_input: Custom instructions
        intensity: Level 0-10

    Returns:
        GeneratedWorkout object

    Raises:
        HTTPException: If generation fails

    Example:
        >>> workout = await generate_workout("Focus on sleds", 7)
    """
    pass
```

#### TypeScript (JSDoc)
```typescript
/**
 * Generates a workout by calling the backend API.
 *
 * @param preset - Workout preset ID
 * @param intensity - Level 0-10
 * @returns Promise resolving to GeneratedWorkout
 *
 * @example
 * ```typescript
 * const workout = await generateWorkout("race_simulation", 7);
 * ```
 */
export const generateWorkout = async (
  preset: string,
  intensity: number
): Promise<GeneratedWorkout> => {
  // ...
};
```

---

## Environment Variables

### Frontend (.env)
```bash
VITE_API_URL=http://localhost:8000
VITE_FIREBASE_API_KEY=your_key
VITE_FIREBASE_AUTH_DOMAIN=your-project.firebaseapp.com
VITE_FIREBASE_PROJECT_ID=your-project-id
VITE_FIREBASE_STORAGE_BUCKET=your-project.appspot.com
VITE_FIREBASE_MESSAGING_SENDER_ID=123456789
VITE_FIREBASE_APP_ID=1:123456789:web:abcdef
```

### Backend (.env)
```bash
GEMINI_API_KEY=your_gemini_key
FIREBASE_PROJECT_ID=your-project-id
FIRESTORE_EMULATOR_HOST=localhost:8080
ENVIRONMENT=development
ALLOWED_ORIGINS=http://localhost:5173
```

---

## Security

### API Key Management
- ✅ Gemini API key stored server-side only
- ✅ Firebase config can be public (client SDK)
- ✅ Never expose service account keys

### Authentication
- ✅ Firebase ID tokens verified on every request
- ✅ Tokens expire after 1 hour
- ✅ Refresh tokens handled by Firebase SDK

### Rate Limiting
- ✅ 5 workouts/week for free tier
- ✅ Tracked per user in Firestore
- ✅ Resets Monday 00:00 UTC

### Content Moderation
- ✅ Filter profanity in custom instructions
- ✅ Detect dangerous patterns (injury risk)
- ✅ Reject overly long inputs (>500 chars)

### Firestore Security Rules
```javascript
rules_version = '2';
service cloud.firestore {
  match /databases/{database}/documents {
    match /users/{userId} {
      allow read, write: if request.auth.uid == userId;
    }

    match /workouts/{workoutId} {
      allow read, write: if request.auth.uid == resource.data.userId;
    }

    match /shared_workouts/{shareId} {
      allow read: if true;
      allow write: if request.auth != null;
    }
  }
}
```

---

## Monitoring & Analytics

### Firebase Analytics Events
```typescript
// Track workout generation
analytics.logEvent('workout_generated', {
  preset: 'race_simulation',
  intensity: 7,
  structure: 'emom'
});

// Track chat usage
analytics.logEvent('chat_message_sent', {
  workoutId: 'uuid'
});

// Track timer usage
analytics.logEvent('timer_started', {
  timerType: 'EMOM'
});
```

### Error Tracking
```python
# Backend error logging
import logging

logger = logging.getLogger(__name__)

try:
    workout = await generate_workout(...)
except Exception as e:
    logger.error(f"Workout generation failed: {e}")
    raise HTTPException(status_code=500, detail=str(e))
```

---

## Success Criteria

A new developer should be able to:
1. ✅ Clone the repo
2. ✅ Run `./scripts/quickstart.sh`
3. ✅ Have working local environment in < 10 minutes
4. ✅ Understand codebase from documentation
5. ✅ Deploy to production using `make deploy`

---

## References

- **Product Requirements:** [REQUIREMENTS.md](./REQUIREMENTS.md)
- **API Documentation:** Auto-generated at `/docs` (FastAPI Swagger UI)
- **Firebase Console:** https://console.firebase.google.com/
- **Google Cloud Console:** https://console.cloud.google.com/

---

**Document Version:** 1.0
**Last Updated:** 2025-11-20
**Owner:** Engineering Team

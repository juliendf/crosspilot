# CrossPilot - Product Requirements

> **Superseded**: This document describes the legacy Firebase/Cloud Run architecture and is kept for historical reference only. Product-level UI details here (such as the 8 preset options and Structure Type selector) are also superseded — see `frontend/src/components/CustomWorkout.tsx`, `backend/services/preset_mapping.py`, `site/src/content/docs/`, and `AGENTS.md` for the current self-hosted application.

## Project Overview

**Role:** Act as a Senior Product Manager and Lead Architect  
**Goal:** Build a "CrossPilot" web application - an AI-powered hybrid training session generator  
**Theme:** High-performance, dark-mode aesthetic (Cyberpunk/Industrial fitness), utilizing AI to generate structured training sessions

**Target Audience:** Hyrox athletes, CrossFit enthusiasts, and functional fitness practitioners

**Timeline:** MVP in 2 weeks

**Deployment:** 
- Local: Docker Compose
- Production: Firebase (Hosting + Cloud Run)
- Domain: crosspilot.app

---

## Core Concept

The application allows users to generate custom Hyrox/Functional Fitness workouts based on specific preferences. The output is not just text; it is a **structured data object** that renders a formatted workout view and automatically configures a complex interval timer.

### Key Differentiators
1. **AI-Powered Generation** - Uses Google Gemini 2.0 Flash to create personalized workouts
2. **Smart Timer** - Automatically configures based on workout type (FOR_TIME, AMRAP, EMOM, TABATA)
3. **Interactive Coach** - AI chat that can modify workouts in real-time
4. **Structured Data** - JSON output drives both UI and timer logic

---

## Visual Design System & UX

### Color Palette
- **Base:** Dark mode (Zinc-950/Black background)
- **Accents:** Bright Yellow/Gold (Hex `#EAB308`) to mimic official Hyrox branding
- **Text:** Off-white/grey for readability

### Typography
- Clean, modern sans-serif (e.g., **Inter**)

### Layout

#### Landing State
- A centralized, clean form to input preferences
- 4 distinct input sections (see below)

#### Result State
- **Split-screen dashboard:**
  - **Left/Main (2/3 width):** The Workout Card
    - Timer at top (large, prominent)
    - Formatted workout text below (markdown rendered)
  - **Right/Side (1/3 width):** AI Chat interface ("Coach H")

---

## User Input Requirements (The Form)

The user must be able to configure the workout using **four distinct inputs:**

### 1. Focus Presets (Selectable Cards)
8 preset options displayed as cards with icons:

- **Race Simulation:** Run + Station structure mimicking official race
- **Engine Builder:** Aerobic capacity focus (running, rowing, skiing)
- **Strength Bias:** Heavy sleds, lunges, wall balls - minimal running
- **Compromised Run:** Running immediately after leg fatigue
- **Station Pure:** No running, functional stations only
- **Grip & Pull:** Posterior chain focus (Carry, Sled Pull)
- **Duo Partner:** IGOUGO formats for 2 people
- **30min Express:** High intensity, 30-minute time cap

**UX:** User can select 0 or 1 preset (optional)

### 2. Structure Type (Selectable Buttons)
4 timer structure options:

- **For Time:** Standard stopwatch count up
- **AMRAP:** Count down from fixed duration
- **EMOM:** Interval timer (Work/Rest or Work/Transition)
- **Tabata:** High-intensity short intervals (e.g., 20s work/10s rest)

**UX:** User can select 0 or 1 structure (optional)

### 3. Intensity Slider (0-10)
Visual slider with color-coded zones:

- **0-3 (Green):** Recovery/Scaled (lighter weights, form focus)
- **4-6 (Yellow):** Standard/Open (standard race weights)
- **7-10 (Red):** Pro/Elite (heavier weights, aggressive pacing)

**UX:** Default value = 5

### 4. Custom Instructions (Text Area)
Free text input for specific requests:
- Examples: "I have an injury," "I don't have a rower," "Focus on wall ball fatigue"
- Max length: 500 characters

**UX:** Optional, placeholder text with examples

---

## AI Generation Logic

### Trigger
When the user clicks **"Generate"** button

### Process
1. Combine user inputs into a structured prompt
2. Send to Google Gemini 2.0 Flash
3. LLM acts as "Elite Hyrox Coach" persona
4. Returns structured JSON (validated against schema)
5. Display workout + configure timer

### Input Context to AI
Combine the selected:
- Preset (e.g., "Race Simulation")
- Structure Type (e.g., "EMOM")
- Intensity Level (0-10, maps to weight recommendations)
- Custom Instructions

### Required Output Format (JSON Schema)

```json
{
  "title": "Catchy workout name (3-5 words)",
  "markdownContent": "Full workout in markdown:\n- ## Warm-up\n- ## Main Workout\n- ## Cool-down\n- Use **bold** for exercises",
  "timerConfig": {
    "type": "FOR_TIME | AMRAP | EMOM | TABATA",
    "durationMinutes": 20,
    "intervalSeconds": 60,
    "restSeconds": 10,
    "transitionSeconds": 15,
    "rounds": 8
  }
}
```

### Weight Guidelines by Intensity
- **0-3 (Recovery):** 50% of standard weights
- **4-6 (Standard):** Men 2x20kg sleds, Women 2x10kg sleds, 10kg wall ball
- **7-10 (Pro):** Men 2x25kg sleds, Women 2x15kg sleds, 14kg wall ball

---

## The Smart Timer (Functional Requirement)

The timer is not a simple clock; it must **adapt based on the `timerConfig`** returned by the AI.

### Visuals
- Large digital display (prominent, easy to read)
- **Color-coded states:**
  - **Yellow (#EAB308)** = Work
  - **Blue** = Rest/Transition
  - **Green** = Finished

### Logic
- **FOR_TIME:** Counts UP from 00:00 (stopwatch)
- **AMRAP:** Counts DOWN from `durationMinutes` to 0
- **EMOM:** Handles cycles of:
  - Work (intervalSeconds)
  - Transition (transitionSeconds)
  - Next Round
  - Repeat for `rounds`
- **TABATA:** Handles cycles of:
  - Work (intervalSeconds)
  - Rest (restSeconds)
  - Repeat for `rounds`

### Controls
- **Play/Pause** - Start/stop timer
- **Reset** - Reset to initial state
- **Split/Lap** - Record current time to a list (for tracking rounds)
- **Skip Interval** - Jump from Work to Rest or vice versa (useful for adjustments)

### Audio/Voice
- **Sound effects:** Beeps for interval changes (440Hz work start, 220Hz rest start)
- **Voice announcements:** "Work!", "Rest!", "3... 2... 1... Go!", "Workout complete!"
- **Implementation:** Web Speech API + Web Audio API

---

## The AI Coach Chat (Interactive Feature)

A persistent chat interface resides next to the generated workout.

### Persona
- **Name:** "Coach H"
- **Tone:** Authoritative, motivating, concise
- **Style:** Uses fitness terminology, occasional emojis (💪, 🔥, ⚡)

### Context Awareness
- The bot must know the details of the current workout generated
- Has access to workout title, content, timer config, and user's intensity level

### Tool Capability (Crucial)
The bot must have a function/tool definition called **`update_workout_session`**.

**Use Cases:**
- User says "This is too hard" → Bot reduces intensity, regenerates workout
- User says "Swap running for biking" → Bot replaces exercises
- User says "Make it shorter" → Bot reduces rounds/duration
- User says "Add more strength work" → Bot modifies exercises

**Result:**
- The application UI updates immediately with the new workout and timer settings **without refreshing the page**
- Smooth transition, no page reload

### Quick Actions
Chips/buttons for common questions:
- "Pacing strategy?"
- "Movement standards?"
- "What weight for lunges?"
- "How to scale this?"

---

## User Features

### Authentication
- **Required:** Yes (Firebase Auth)
- **Methods:** Email/Password + Google OAuth
- **Flow:** Users must log in to generate workouts

### Workout Library
Users can:
- **Save workouts** (explicit action, not automatic)
- **Favorite/bookmark** workouts
- **View history** of saved workouts
- **Share workouts** via link (public, expires after 30 days)
- **Track completed workouts** (mark as done, record time/splits)

### Progress Tracking
- Total workouts generated
- Total workouts completed
- Current streak (consecutive days)
- Longest streak
- This week's workouts

### Rate Limiting
- **Free Tier:** 7 workouts per week (resets Monday 00:00 UTC)
- **Premium Tier:** 30 workouts per week
- **Elite Tier:** Unlimited workouts
- **Chat:** Unlimited for all users
- **Timer:** Unlimited for all users

---

## Technical Constraints

### Responsive Design
- Must work on mobile, tablet, and desktop
- Mobile-first approach
- Breakpoints: 640px (sm), 768px (md), 1024px (lg)

### Performance
- Workout generation: < 5 seconds
- Chat response: Streaming (appears word-by-word)
- Timer: 60 FPS, no lag

### Error Handling
- Graceful UI if AI fails to generate valid JSON
- Retry mechanism (1 automatic retry)
- Fallback to pre-built workout templates if all retries fail
- Clear error messages to user

### Accessibility
- Keyboard navigation for timer controls
- ARIA labels for screen readers
- Color contrast ratios meet WCAG 2.1 AA
- Focus management

---

## Success Metrics (KPIs)

### User Acquisition
- Sign-ups per week
- Conversion rate (visitor → sign-up)

### Engagement
- Daily Active Users (DAU)
- Weekly Active Users (WAU)
- Average workouts generated per user
- Chat interaction rate (% of users who use chat)
- Timer usage rate (% of generated workouts that use timer)
- Workout completion rate

### Retention
- Day 1, 7, 30 retention rates
- Churn rate
- Average session duration

### Monetization (Future)
- **Free → Premium conversion rate**
- **Premium:** $9.99/month - 30 workouts/week, advanced AI coach, priority support
- **Elite:** $19.99/month - Unlimited workouts, pro-level coaching, early access
- Monthly Recurring Revenue (MRR)
- Customer Lifetime Value (LTV)

---

## Future Enhancements (Post-MVP)

### Phase 2 Features
- **Workout Programs:** Multi-week training plans
- **Progress Tracking:** Charts and analytics
- **Social Features:** Follow friends, leaderboards
- **Mobile Apps:** React Native iOS/Android
- **Wearable Integration:** Apple Watch, Garmin
- **Video Demos:** Exercise form videos
- **Nutrition Tracking:** Meal planning integration
- **Community Workouts:** Public workout library

### Monetization (Pro Tier)
- **Price:** $9.99/month or $99/year
- **Features:**
  - Unlimited workout generation
  - Advanced analytics
  - Workout export (PDF, CSV, calendar)
  - Priority support
  - Early access to new features
  - Custom branding (white-label for coaches)

---

## User Stories

### As a Hyrox athlete, I want to...
1. Generate race-specific training sessions so I can prepare for competition
2. Adjust workout intensity based on my recovery state
3. Save my favorite workouts for later use
4. Track my progress over time

### As a fitness enthusiast, I want to...
1. Get varied workouts without planning them myself
2. Have a timer that automatically configures for my workout
3. Ask questions about pacing and form
4. Share workouts with my training partners

### As a coach, I want to...
1. Generate workouts for my athletes quickly
2. Customize workouts based on equipment availability
3. Share workout links with my clients
4. Track which workouts my clients complete

---

## Non-Functional Requirements

### Security
- API keys stored server-side only
- Firebase Auth tokens verified on every request
- Input sanitization (prevent injection attacks)
- Content moderation for user inputs
- Rate limiting per user

### Reliability
- 99% uptime target
- Automatic error recovery
- Graceful degradation if LLM is unavailable

### Scalability
- Support 1,000 concurrent users
- Handle 10,000 workouts generated per day
- Firestore can scale automatically

### Maintainability
- Comprehensive documentation (see TECHNICAL_SPEC.md)
- Code follows style guides (Python: PEP8, TypeScript: ESLint)
- All functions have docstrings/JSDoc
- Clear separation of concerns

---

## Out of Scope (MVP)

- ❌ Mobile native apps (web only for MVP)
- ❌ Offline mode
- ❌ Payment processing (Pro tier is future)
- ❌ Video content
- ❌ Social features (following, leaderboards)
- ❌ Workout programs (multi-week plans)
- ❌ Nutrition tracking
- ❌ Wearable integration

---

## References

- **Technical Specification:** See [TECHNICAL_SPEC.md](./TECHNICAL_SPEC.md)
- **API Documentation:** Generated from FastAPI (available at `/docs`)

---

**Document Version:** 1.0  
**Last Updated:** 2025-11-20  
**Owner:** Product Team

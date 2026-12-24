# Daily Reader: original plan (P0-P6)

> History only. Parts of this no longer exist: git commits of editions, Todoist, the Sunday special and the static HTML site.

## Goal
Every day Nadeem gets one colorful, interactive, kids-newspaper-style HTML edition that is fun enough to actually read.
- It replaces the separate Lafzi English alerts and the AI-interview chat alerts.
- One Todoist task, **"📰 Reading Task"**, links to the day's edition, and he ticks it when he's done.
- The edition covers all reading-related habits except book reading.
- Everything runs end to end on oracle-arm with a cron job: content from Ollama Cloud models, graphics from code, and no Grok Bot tokens.

## Non-negotiables
- **Mobile first and fully responsive.** It also has to look great on desktop, which is where he mostly reads.
- **Deterministic wherever possible.** Templates, schedulers and puzzle generators are code. Models write only the content, and their output must be strict JSON checked against a schema.
- **Responses are stored in Postgres,** and the next editions adapt to them through spaced repetition and difficulty.
- **2–3 genuine GitHub commits per day** to the main branch of a repo under `nadeemcite`, authored with his GitHub email. Details are in the Daily flow.
- **Low cost.** OpenAI image generation is allowed only for rare, special assets, such as a weekly cover image.
- **Privacy.** Response pages are behind a secret link token or simple auth, and personal answers are never published in raw form. The public repo gets only score summaries.

## Edition sections (v1)
1. **Masthead.** Date, edition number, streak flame, yesterday's score.
2. **Word Wall (English).**
   - One new word, picked from the Lafzi word bank (my-lab `20_Learning/Improve English/Improve English Resources/word-bank.md`, about 120 words, most of them overdue) or a new word.
   - Meaning, a Hinglish hint, two example sentences, and pronunciation with Web Speech API text-to-speech.
   - An animated SVG or canvas illustration.
   - A "make your own sentence" box, which the model grades with short feedback.
3. **Tech Word.**
   - One AI/ML concept or term with a 15–30 second animation, made in three.js (interactive) or pre-rendered with Manim (mp4/webm).
   - A one-line "how to say it in an interview".
4. **Interview Arena.**
   - The day's AI interview question, reused from the ai-interview-daily repo format: question, hint, then the model answer.
   - He types an answer first, the model scores it 1–5 with "you missed", and then the model answer unlocks.
5. **Read-Aloud Corner.**
   - A 150–200 word fun story or news piece.
   - A record button (MediaRecorder) and speech-to-text, run on the server with Whisper on Ollama or OpenAI as a minimal fallback.
   - It highlights the words he stumbled on.
6. **Puzzle Page.**
   - A crossword or word search built from recent and overdue words.
   - A 3-question quiz (MCQ plus fill-in-the-blank).
   - "Spot the wrong word".
   - Puzzles are generated deterministically in code. Models supply only the clues.
7. **Comic Strip.** A 3-panel SVG comic that uses the day's word. Model output is a JSON script, and the SVG comes from templates.
8. **Fun Fact / Paper Flashback.** A one-paragraph flashback to a paper from his "100 Research Papers That Changed AI" series, with a link.
9. **Submit and Score.** One "I'm done" button stores everything, updates the streak and badges, and triggers the response commit.

**Sunday special.** A weekly mega-quiz on the week's words, a report card, and a cover image made with OpenAI.

## Architecture
```mermaid
flowchart LR
  cron[cron 21:00 local] --> gen[generator.py]
  gen -->|content JSON| ollama[(Ollama Cloud models)]
  gen -->|word due list| db[(Postgres readout)]
  gen --> render[renderer: Jinja2 + SVG/canvas/three.js; Manim for clips]
  render --> site[static edition /e/YYYY-MM-DD]
  render --> git1[commit 1: content] --> git2[commit 2: assets]
  gen --> todoist[Todoist API: '📰 Reading Task']
  user((Nadeem)) --> site --> api[FastAPI: /api/response]
  api --> db
  api -->|grading| ollama
  api --> git3[commit 3: daily score summary]
```
- **Server:** oracle-arm, folder `projects/readout`, behind the existing reverse proxy at `read.devnadeem.com`.
- **Backend:** FastAPI (Python). The frontend is static HTML/CSS/JS from templates, with no heavy SPA.
- **DB:** the DigitalOcean Postgres cluster, a new database `readout` (SSL with the CA certificate).
  - Tables: `editions`, `items`, `responses`, `words` (spaced repetition state), `streaks`.
- **Secrets:** all in Google Cloud Secret Manager. These are the Ollama key, the OpenAI key, the readout DB URL, a Todoist API token, the GitHub push token or deploy key, and the edition auth token.
- **Spaced repetition** follows Lafzi's rules (my-lab `CLAUDE.md`/`MEMORY.md`): missed is +1 day, close is +3, correct is +7, then +14, then +30.
- **Timing:**
  - Nadeem sleeps at about 2–4 AM.
  - The edition is generated in the evening. The Todoist task is due at 1:30 AM the next day, with an evening reminder.
  - Use his local timezone: Asia/Bangkok until 20 Dec 2026, then Asia/Kolkata.

## Daily flow
1. Cron runs `generator.py`. It picks the due words, the tech word and the interview question, then calls Ollama for strict JSON and validates it.
2. If validation fails, it retries once with a different model. If that fails too, it falls back to a smaller "lite" edition, so an edition is never missed.
3. It renders the HTML and assets, then commits the content (commit 1) and the assets (commit 2).
4. It creates the Todoist task in his Inbox:
   - Content "📰 Reading Task", with the edition link in the description.
   - Label `reading`, due 1:30 AM the next day.
5. Nadeem reads the edition and submits it. The responses are stored and graded, and the score summary is committed (commit 3).
6. If generation or the push fails, alert Bob (Raghav will relay) so Nadeem hears about it.

## Phases (each phase gets tests, an AI audit, and its own commit)
- **P0.** Workflow diagram, repo scaffold, DB schema and migrations, secrets wiring.
- **P1.** A static sample edition with hand-filled JSON content and all sections, visually polished, mobile and desktop. **Review checkpoint: Nadeem approves the look.**
- **P2.** Generator: Ollama JSON content with schemas and validation, deterministic puzzle generation, word-bank import from my-lab, spaced repetition.
- **P3.** Backend: response API, grading, streaks and badges, auth token. Deploy at read.devnadeem.com.
- **P4.** Animations: SVG/canvas word art, three.js tech scenes, Manim clip pipeline, comic templates.
- **P5.** Automation: cron, Todoist task, 3-commit flow, failure alerts, Sunday special.
- **P6.** Containerization (Docker), GitHub Actions CI, README, and a conclusion report.

## Model use
- **Content model.** Pick the best Ollama Cloud model on a small quality check, with deepseek-v4.1-flash, kimi-k3 or glm-5.x as candidates. It is configurable in `config.yaml`.
- **Grading.** A cheap, fast model.
- **Build agent.** t3 with Opus 5.5 builds it, supervised by Raghav, token-efficiently: one batched brief per phase and a short summary at the end of each phase.

## Topic selection logic (added 17 Dec)
The code picks what goes into each edition, and the model only writes the content for what was picked.
- **English word.** The most overdue word in the spaced-repetition table, seeded from Lafzi's word bank. If no word is due, a new one. Puzzles also use 2–3 other due words.
- **Tech word and interview question.**
  - Follow the next topic in `topics.yaml`, a syllabus that includes RAG, agents, transformers, evals, fine-tuning and system design.
  - Both items share that day's topic, and the DB prevents repeats.
- **Read-aloud story.** Has a theme for each weekday:
  - Mon: AI news. Tue: science. Wed: history. Thu: tech story. Fri: funny. Sat: travel or sports. Sun: special.
  - It uses the day's English word.
- **Paper flashback.** Goes through the 100 Research Papers series in order.
- **Adaptation.**
  - If an interview score is below 3, that topic comes back in 3–4 days.
  - A word he gets wrong comes back the next day.

## Curiosity Inbox (Nadeem's "jaanna hai" backlog)
Nadeem can save anything he read or wants to learn without it appearing that day.
- **The only way to capture an item:** an optional "Kuch naya jaanna hai?" box on every edition, which posts to `/api/wish`. There is no Todoist integration for wishes, and none should be built.
- **Storage.** A `wishes` table with these columns: text, source, added_at, priority (normal/high), status (queued/used), and used_in_edition.
- **Scheduling.**
  - The picker never uses a wish on the day it is added. The earliest is the next edition.
  - It uses at most 1 wish per edition and at least 1 every 3 days when the queue isn't empty. High priority goes first, then oldest first.
  - The wish becomes the day's "Tumne poocha tha" feature, or replaces the Tech Word or the story theme when it fits.
- **Visibility.** Every edition shows a "coming soon" count of queued wishes.

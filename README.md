# Cairo University Pharmacy Classroom Bot

A Telegram bot and study pipeline for third-year (Semester 5) Clinical Pharm D students at Cairo University. It monitors Google Classroom and course channels, tracks deadlines, and turns lecture slides into source-grounded English study guides, 30-question MCQ sets, and single-page Olive Seed revision sheets.

## Architecture

- **`check.py` & `api/index.py`**: Telegram bot handlers, Google Classroom and Gmail sync, interactive quiz polling, and Vercel serverless webhook endpoints.
- **`source_coverage_engine.py`**: Extracts page-by-page manifests from lecture PDFs, maps slide ranges into topics, generates structured topic cards and MCQs, and verifies source coverage.
- **`question_job.py` & `questions_generator.py`**: Bounded, deadline-aware 30-question MCQ generator with batch salvage, top-up rounds, and post-validation A/B/C/D answer balancing.
- **`pdf_generator.py`**: ReportLab PDF renderer for lecture study companions and printable MCQ booklets.
- **`olive_seed.py`**: High-density visual revision sheet generator (`Olive Seed` / `بذرة الزيتونة`).
- **`humanizer_engine.py`**: Deterministic anti-AI-slop filter and prompt ruleset based on the 55-pattern Humanizer specification. Strips AI vocabulary, throat-clearing openers, em-dash prose clusters, and chatbot artifacts while preserving clinical terms, dosages, and HTML tags.
- **`durable_cache.py`**: Content-addressed cache for extracted PDF manifests, summaries, and question sets.

## Screenshots

| Main Menu | Summary PDF Delivery | Olive Seed Sheet |
| :---: | :---: | :---: |
| <img src="docs/screenshots/01-navigation/01-main-menu.png" alt="Main Menu" width="240" /> | <img src="docs/screenshots/02-lecture-summaries-and-olive-seed/04-summary-pdf-delivery.png" alt="Summary PDF Delivery" width="240" /> | <img src="docs/screenshots/02-lecture-summaries-and-olive-seed/05-olive-seed-revision-sheet.png" alt="Olive Seed Sheet" width="240" /> |

| AI Lecture Transcript PDF | Nearest Quiz & Schedule | Deadline Reminders |
| :---: | :---: | :---: |
| <img src="docs/screenshots/03-recordings-and-ai-transcription/03-ai-transcript-pdf-delivery.png" alt="AI Transcript Delivery" width="240" /> | <img src="docs/screenshots/04-schedule-reminders-and-tools/01-nearest-quiz-schedule.png" alt="Nearest Quiz Schedule" width="240" /> | <img src="docs/screenshots/04-schedule-reminders-and-tools/02-reminders-settings.png" alt="Deadline Reminders" width="240" /> |

Browse all 15 organized feature captures in the [Screenshots Gallery](docs/screenshots/README.md).

## Environment Setup

1. Copy `.env.example` to `.env`:
   ```powershell
   Copy-Item .env.example .env
   ```
2. Fill in your own credentials in `.env` (`TELEGRAM_BOT_TOKEN` or `BOT_TOKEN`, `GROQ_API_KEY`, `CHAT_ID`, and Google OAuth credentials via `reauth.py` / `GOOGLE_TOKEN_JSON`).
3. Never commit `.env`, `token.json`, or `credentials.json` (all ignored via `.gitignore`).
4. When deploying to Vercel, Railway, Render, or a VPS, set these values directly in the host's Environment Variables / Secrets settings rather than uploading `.env`.

## Running Tests

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s . -p "test_*.py" -v
```

## License

MIT License — see [LICENSE](LICENSE).

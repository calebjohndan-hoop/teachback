# Security

## Reporting a problem

Please use **Security → Report a vulnerability** on this repo so it stays private until it's fixed. If you don't see that button, open an issue that says only that you've found a security problem, without the details.

## What could go wrong, and what the app does about it

The risks are named after the [OWASP Top 10 for LLM applications](https://genai.owasp.org/llm-top-10/).

| Risk | What TeachBack does | Where |
| --- | --- | --- |
| **Prompt injection** in a message or uploaded notes | Learner text is wrapped as data. Attempts to demand marks are stopped before the examiner sees them. Invisible characters that can hide instructions are removed. Even if the examiner is fooled, a mark still needs a quote that code can find in the learner's own words. | `prompts.py`, `engine.py`, `quotes.py`, `coach.py` |
| **Unbounded consumption** (someone using up the shared Gemini key) | Limits per visitor, per network address and for everyone together. Messages, notes and recordings have a maximum size. | `limits.py`, `coach.py` |
| **Leaking secrets** | The key lives in Streamlit secrets, never in the repo. Raw API errors go to the log, not the screen. What learners write isn't logged. | `llm.py`, `coach.py` |
| **Unsafe output** (AI or learner text turning into HTML) | Everything is escaped before it's shown. | `app.py` |
| **Dangerous uploads** | The contents have to match the file name. Oversized archives and XML entity tricks are refused. PDFs stop at 150 pages. Files are read in memory and never saved or run. | `coach.py` |
| **Edited save data** | Progress is stored in the learner's browser, so it is checked field by field when it's loaded. An unfinished lesson's marks are proved again from its messages. | `progress.py` |
| **Misinformation** | Marks are measured in public (see the README). Corrections are labelled as AI-written. | `marking_test/` |

These are covered by tests in `test_security.py`, `test_progress.py`, `test_marking.py` and `test_quotes.py`. CodeQL scans the code on every push to main.

## What it doesn't do

- There are no accounts. Anyone using the same browser can see the marks saved in it, and can clear them from the sidebar.
- The limits are kept in memory, so they start again when the app restarts.
- What you type, say or upload goes to Google's Gemini API. Don't share anything private.

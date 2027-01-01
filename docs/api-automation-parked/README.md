# iNEWS approval-free automation — PARKED on feature branch

**Status: parked. Live is untouched until Elite approves promotion.**
Nothing here runs on main. No cron/Action was disabled or changed.
No real API key was used or requested in building this.

## Why
Elite is not always available on mobile to approve Muse GitHub pushes,
so Live Wire went stale. This design moves summary generation into
GitHub Actions with free AI API keys, split across jobs so quotas
never compete.

## Architecture / quota maths
| Job | Runs | Requests | Primary | Fallback |
|---|---|---|---|---|
| Live Wire | 96/day (15 min) | 1 batched/run (all 20 summaries) ≈ 96/day | Gemini Flash-Lite (~500 free/day reported) | Groq → OpenRouter |
| Daily edition | 1/night | a few batched (main+district together) | Gemini Flash, better model (~20 free/day is enough) | Groq → OpenRouter |

If every provider is missing/failing: previous feed/edition is kept
untouched, run fails loudly in logs. Headline-repeat summaries are
never published. Model names are env-configurable
(`GEMINI_LIVEWIRE_MODEL`, `GEMINI_EDITION_MODEL`, `GROQ_MODEL`,
`OPENROUTER_MODEL`) — verify against provider consoles before promotion,
free tiers rename models and change limits.

## Rules enforced in code
Live Wire (`collector/livewire_ai.py`): Admin snapshot first
(`admin/snapshot.json`); if `collected` >30 min old also RSS pool.
Tamil Nadu only, Tamil only; skip astrology, cinema, duplicates,
English duplicates, trivia/evergreen, no-TN-signal, petrol/diesel/
gold/silver price stories. Prefer <3h, 3–6h fill only, never >6h
(publish fewer than 10). Original published times, newest first.
Short Tamil title + 3–5 line Tamil summary, no source, summary not
repeating title (validated), facts only from source (prompt contract).
District independent of direction selector, district-specific,
deduplicated against main, district field preserved. Current
livewire.json / district-livewire.json format unchanged.

Edition (`collector/edition_ai.py`, design + validator, not run):
exactly 60 categorised Tamil stories, Top 5 + Watch Today outside
the 60, bullets, verified trending only, abbreviations expanded,
no source links, AM/PM. On promotion: pull latest main, edit
`tn-ta/index.html` + `tn-ta/district/index.html` in place preserving
Live Wire code, dated archives with same-date district rewrites +
live Panchangam link, ready before 5am IST, verify Pages before
calling live.

## Elite: add secrets (never send keys in chat)
GitHub repo `sak-world/iNEWS` → Settings → Secrets and variables →
Actions → New repository secret, one each:
`GEMINI_API_KEY`, `GROQ_API_KEY`, `OPENROUTER_API_KEY`
(Gemini from Google AI Studio; Groq and OpenRouter from their consoles.
Start with Gemini + Groq; OpenRouter is third fallback.)

## Test on this branch (not live)
Workflow YAML is parked beside this README as `livewire-ai.yml.txt`
and `edition-ai.yml.txt` because Muse's GitHub connector cannot push
workflow files. To test: copy each to `.github/workflows/` **on this
branch** (drop `.txt`), then Actions tab → run workflow_dispatch on
branch `feature/api-automation-parked`. The Live Wire workflow is
guarded to refuse running on main. Check the run log: provider used,
counts, or loud failure keeping previous feed.

## Promote later (only on Elite's word)
1. Merge branch → main (workflows copied into `.github/workflows/`).
2. Watch one full day: Live Wire freshness, summary quality, quota.
3. Only then retire the Muse collector cron / basic Action summary
   path — name the tradeoff first, never silently.
Rollback: revert the merge commit; previous Muse collector + basic
Action resume exactly as before. Feeds keep their format throughout.

## Tests
`python3 -m unittest discover -s collector/tests` — offline, mocked
AI: filtering (price/astrology/cinema/English/duplicate/no-TN),
freshness bands, fewer-than-10, newest-first, original times,
district zero-overlap, stale-snapshot pool fallback, summary-not-
repeating-title, provider fallback order, no-key keeps previous,
edition 60/Top5/Watch/links/AM-PM validation, archive rewrites.

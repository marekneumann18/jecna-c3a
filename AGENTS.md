# AGENTS.md

This file provides repository context and conventions for AI coding agents working in `jecna-c3a`.

## Project Overview
**Ječná Suplování & Rozvrh C3a** is a web application and notification tool for class **C3a** at SPŠE Ječná. It displays:
- **Schedule & Substitutions**: Merges the static regular timetable (`timetable_c3a.json`) with live substitution data from `https://jecnarozvrh.jzitnik.dev/versioned/v3`.
- **iCanteen Lunch Menu**: Scrapes the Ječná school canteen menu from `https://strav.nasejidelna.cz/0341/login`, matches dish images (via Bing Image Search, or optional Google Custom Search / Unsplash APIs), and serves it as JSON.
- **Shared Tasks**: Class homework/test tracker backed by Firebase Firestore with `localStorage` (`jecna_c3a_tasks`) fallback.
- **Discord Notifications**: Sends formatted embeds to a Discord webhook when substitutions or `takesPlace` actions change for the target class.

## Git Workflow (Required for Every Task)
Always follow this sequence when making changes:
1. Pull the latest changes on `main` (`git checkout main && git pull origin main`).
2. Create a new branch for the task (`git checkout -b <branch-name>`).
3. Do the work on that branch.
4. Commit the changes on the branch.
5. Merge the branch back into `main` (`git checkout main && git merge <branch-name>`), and clean up the branch (`git branch -d <branch-name>`).

## Repository Layout & Key Files
- `index.html` & `static/index.html`: Single-file frontend (HTML/CSS/JS). Attempts local `/api/*` endpoints first, then falls back to direct client-side fetching (`https://jecnarozvrh.jzitnik.dev/versioned/v3`, `./timetable_c3a.json`, `./canteen_menu.json`).
- `timetable_c3a.json` & `static/timetable_c3a.json`: Regular weekly timetable for `C3a` (days `"0"`–`"4"`, periods `"1"`–`"10"`) and subject mappings.
- `canteen_menu.json` & `static/canteen_menu.json`: Cached iCanteen menu JSON with matched dish image URLs.
- `server.py`: Local `ThreadingHTTPServer` (default port `8080`, configurable via CLI arg or `config.json`). Serves static files from `static/`, exposes `/api/data`, `/api/config`, `/api/timetable`, `/api/menu`, `/api/test-discord`, `/api/check-now`, and runs a background watcher thread.
- `supl_service.py`: Substitution fetcher, parser, change detector, and Discord webhook notifier. Uses only Python stdlib (`urllib`, `json`, `hashlib`, `re`).
- `state/supl_state.json`: Persistent notification state — per date `{"sent": ["in_work", "final"], "final_hash": "…"}` records which phases were already sent plus the hash of the last sent final schedule (used to detect later corrections). **Tracked in git** so the state survives between GitHub Actions runs; without it every run re-sends the same message. Entries older than 21 days are pruned automatically, and the loader still accepts the older plain-list format.
- `canteen_service.py`: iCanteen HTML scraper, meal name cleaner, image matcher, and optional standalone HTTP server (default port `8082`). Writes output to both `canteen_menu.json` and `static/canteen_menu.json`.
- `api/menu.js` & `vercel.json`: Node.js Vercel serverless function for `/api/menu` (mirrors `canteen_service.py` scraping/image-matching logic).
- `canteen_worker.js`: Cloudflare Workers alternative for `/api/menu`.
- `config.json`: Runtime configuration (`target_class`, `check_interval_seconds`, `port`, `notify_on_in_work`, `notify_on_final_update`, `selected_group`). Keep `discord_webhook_url` empty here — the environment variable `DISCORD_WEBHOOK_URL` (set from `secrets.DISCORD_WEBHOOK_URL` in Actions) overrides it.
- `.github/workflows/discord-notifier.yml`: Runs `python3 supl_service.py --cron` every 30 min Mon–Fri (05:00–19:00 UTC) using `secrets.DISCORD_WEBHOOK_URL`, then commits the updated `state/supl_state.json` back to `main` (`permissions: contents: write`). Manual *Run workflow* with `test: true` runs `--force` instead, which posts clearly marked 🧪 embeds without touching the state — the way to verify the webhook secret after rotating it.
- `.github/workflows/canteen-updater.yml`: Runs `python3 canteen_service.py --fetch` Mon–Fri at 05:00 UTC and commits updated `canteen_menu.json` and `static/canteen_menu.json`.

## Critical Conventions & Gotchas
1. **Keep Root and `static/` Synchronized**:
   - `server.py` serves static assets from `static/` (`STATIC_DIR`).
   - GitHub Pages and Vercel serve from the repository root (`/`).
   - Because of this dual-mode setup, `index.html`, `timetable_c3a.json`, and `canteen_menu.json` are duplicated in both the root directory and `static/`.
   - **Rule**: Whenever you modify `index.html`, `timetable_c3a.json`, or `canteen_menu.json`, copy/sync the exact same changes to the counterpart in `static/` (or root) and verify with `diff -q`.
2. **Zero External Python Dependencies**:
   - `server.py`, `supl_service.py`, and `canteen_service.py` intentionally use only the Python 3 standard library so GitHub Actions and local environments run without `pip install`. Do not introduce third-party Python packages unless necessary and documented.
3. **Dual-Mode Frontend Compatibility**:
   - Any new `/api/*` feature added to `server.py` should gracefully degrade in static mode (GitHub Pages) inside `index.html`.
4. **Canteen Scraper Parity**:
   - The iCanteen scraping and Bing image-matching logic is implemented in three places: `canteen_service.py` (Python), `api/menu.js` (Vercel Node.js), and `canteen_worker.js` (Cloudflare Worker). Keep parsing/URL normalization changes aligned across them if modifying canteen behavior.
5. **Sensitive / Stateful Files**:
   - `config.json` is tracked in git and **must not contain a real Discord webhook URL** — keep `discord_webhook_url` empty in the committed file. GitHub Actions reads `secrets.DISCORD_WEBHOOK_URL`; local runs set the `DISCORD_WEBHOOK_URL` environment variable (it overrides `config.json`). The repo is public, so a committed webhook URL is a spammable credential.
   - `state/supl_state.json` is tracked in git on purpose: the GitHub Actions runner is ephemeral, so the notification state must live in the repository. Do not add it to `.gitignore`.
6. **Notification Budget (2 phases + one update per day and class)**:
   - `supl_service.py` sends at most one message for the `in_work` phase (předběžný rozvrh v přípravě) and one for the `final` phase. Repeats and later content tweaks inside the same phase are suppressed via `state/supl_state.json`, so the cron can run as often as needed.
   - Additionally, exactly one `🔄` update is sent per further change of an already sent final schedule (`final_hash` in the state file). `notify_on_final_update: false` in `config.json` disables it.
   - `notify_on_in_work: false` in `config.json` skips the příprava message and keeps only the final one.
   - Never send when `has_changes` is false (nothing for the target class) — that keeps quiet days silent, except for a `🔄` update that clears the changes again.

## Common Commands
- **Run local server** (from `jecna-c3a/`):
  ```bash
  python3 server.py 8080
  ```
- **Run substitution check once** (`--force` sends test notifications regardless of the state, `--dry-run` only prints what would be sent):
  ```bash
  python3 supl_service.py
  python3 supl_service.py --dry-run
  python3 supl_service.py --force
  ```
- **Run tests** (checks the "max 2 messages per day" rule; uses a temporary state file):
  ```bash
  python3 -m unittest test_supl_service -v
  ```
- **Fetch & update iCanteen menu JSONs** (updates both root and `static/`):
  ```bash
  python3 canteen_service.py --fetch
  python3 canteen_service.py --fetch --no-images
  ```
- **Verify root and `static/` files are in sync**:
  ```bash
  diff -q index.html static/index.html
  diff -q timetable_c3a.json static/timetable_c3a.json
  diff -q canteen_menu.json static/canteen_menu.json
  ```

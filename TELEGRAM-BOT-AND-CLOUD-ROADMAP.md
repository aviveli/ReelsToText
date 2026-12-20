# Telegram Bot, Multi-Platform and Cloud Roadmap

This roadmap orders the next stages of ReelsToText:

- A Telegram bot that receives shared reel links from several users.
- Support for TikTok and Facebook links, not only Instagram.
- Per-user storage of recommendation lists, then a combined list per destination and a map view.
- Cloud hosting, so the bot works when the personal computer is off.

## Does SoClip support TikTok and Facebook?

Yes. SoClip's `POST /v1/media` endpoint accepts TikTok, Instagram, X (Twitter) and Facebook URLs, including `fb.watch` and app share links. It returns the same response format for every platform (see [soclip.dev/docs](https://soclip.dev/docs)). You do not need another API.

Two limits apply:

- **Public posts only.** Private posts, posts in closed groups and posts that need a login do not work.
- **Instagram-only code.** `src\reels_to_text\soclip.py` handles only Instagram URLs now (`normalize_instagram_url`, `resolve_instagram_url`, `download_instagram_video`). The URL normalization and validation must change. The SoClip request itself stays the same.

## Roadmap

The order follows what each step depends on. Make each step a separate OpenSpec change.

| # | Step | Why at this point |
|---|---|---|
| 0 | **Commit current work, then archive.** The workspace has uncommitted changes, including the untracked `soclip.py`, `final_reply.py` and `tests/test_soclip.py`. Review and test them, then commit. After that, archive the completed OpenSpec changes `add-tool-driven-agent` (28/28 tasks) and `uploaded-video-recommendations` (30/30 tasks). | Committing gives a clean baseline that you can return to. Archiving is only administrative: it moves the finished changes out of the active list and merges their specs. |
| 1 | **Support TikTok and Facebook links.** Detect the platform, normalize and expand share links, then call SoClip. Add tests for each URL format. | Small and low-risk. All later steps benefit when every link type works. |
| 2 | **Local Telegram bot for one user (you).** Run it on your PC in long-polling mode. The bot receives a link, replies "processing…", runs the pipeline in the background, and then sends the Hebrew summary. Handle errors such as private posts and unsupported links. | Proves the bot works before you add storage or cloud complexity. |
| 3 | **Per-user storage and several users.** Save each user's processed links and results by Telegram user ID (SQLite is sufficient at first). Add `/list`, an allowlist of permitted users, a daily limit per user, and duplicate-link detection. | Several users need results stored per user. The limits control SoClip and LLM costs. |
| 4 | **Move to the cloud.** Package the bot as a container and change Telegram to webhooks. Options: Azure Container Apps, Fly.io, Railway or a small VM. Move secrets to environment variables or a secret store. Use a database that stays after restarts (managed Postgres, or SQLite on a persistent disk). Add logging and alerts. | Moving is easiest after the storage design is stable. From this point, the bot collects real data when your PC is off. |
| 5 | **Combined list per destination.** Group each user's recommendations by country, city and category. Merge duplicate places, but keep each source reel. This follows the plan in `SINGLE-REEL-TO-DESTINATION-GUIDE-ROADMAP.md`. | Needs enough stored data first, which steps 3 and 4 supply. |
| 6 | **Map view.** Get coordinates for each place (Google Places or OpenStreetMap/Nominatim). Start with a KML or GeoJSON export that you can import into Google My Maps. Add a web map later. | Coordinates are useful only after step 5 merges duplicate places. |

## When to use OpenSpec explore

Explore only some steps. Run each exploration right before you start that step, not all at once up front:

- **Not all steps together:** later steps depend on what you learn earlier. Decisions for steps 4–6 made now will probably be out of date by the time you reach them.
- **Not no steps:** steps 3, 4 and 5 involve real design choices. Getting them wrong means a data migration or rework later.

| Step | Explore? | Reason |
|---|---|---|
| 0. Commit and archive | **No** | Nothing to plan. |
| 1. TikTok and Facebook links | **No.** Go straight to `openspec-propose`. | The scope is clear: URL formats, normalization and tests. |
| 2. Local Telegram bot | **Optional, short** | Look quickly at the bot's replies, what happens if you send several links at once, and error messages. The rest is already decided in this roadmap. |
| 3. Per-user storage and several users | **Yes** | The key design step: the data model, user allowlist, daily limits and duplicate links. Also plan the destination and place fields that steps 5 and 6 will need. |
| 4. Cloud | **Yes** | Choosing a host, the cost, the database, secrets and webhooks involves real tradeoffs. |
| 5. Combined list per destination | **Yes** | You need rules for grouping and for merging duplicate places. These are hard to get right. |
| 6. Map | **Combine with step 5**, or a short explore | The main question is where coordinates come from. That depends on what step 5 decides. |

## Prepare in step 3 for steps 5 and 6

To prevent a data migration later:

- Store the full raw `result.json` together with structured rows for each recommendation.
- Give those rows destination and place fields from the start.

Then you can rebuild steps 5 and 6 from the original results each time the merge rules change.

## Alternative order: always-on sooner

If the bot must run continuously sooner, do step 4 directly after step 2 with one user, then do step 3 in the cloud. The disadvantage: the database migration then occurs in the cloud, not on your PC.

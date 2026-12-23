# Architecture

Modular monolith, one asyncio process: aiogram long polling, a broadcast worker and a scheduler worker.

```
bot/ (handlers, keyboards, FSM)  ->  services/ + language/  ->  database/ (models, repositories)
workers/ (broadcast, scheduler)  ->  services/             ->  integrations/ (gemini, telegram)
core/ (errors, logging, security)  <- used by every layer
```

`container.py` builds every service once and hands it to handlers (dependency injection).
Handlers only parse input, call services and render Persian replies.

## Decisions
| # | Decision | Reason |
|---|----------|--------|
| 1 | Persistent scheduler is a small DB polling loop, not APScheduler | The task row and the broadcast job are created in one SQLite transaction, so a task cannot run twice. One dependency fewer. |
| 2 | Every transaction starts with `BEGIN IMMEDIATE` | Serialises writers and avoids SQLite snapshot-upgrade errors. Transactions are short and never span API calls. |
| 3 | Broadcast job stores a snapshot of the advertisement | Editing an ad cannot change a campaign already in flight. |
| 4 | Partial unique index: one active job per advertisement | Database-level duplicate-campaign protection. |
| 5 | A send with unknown outcome (network error, 5xx, crash mid-send) is marked `unknown` and never resent automatically | Telegram has no idempotency key; a human checks the channel and chooses. |
| 6 | A channel added by someone who is not a system admin is registered **inactive** | Otherwise a stranger could add the bot and receive every advertisement. |
| 7 | Only the owner approves linguistic knowledge; admin submissions stay `pending` | Human-approved data is the source of truth. |
| 8 | AI output must keep every URL and number and add none; a human still approves it | Automatic checks cannot verify claims written in words. |
| 9 | Schedules missed by more than `SCHEDULE_GRACE_HOURS` are failed, not sent late | A stale advertisement should not be published by surprise. |
| 10 | FSM state is stored in SQLite | Unfinished dialogs survive restarts; draft messages are saved as they arrive. |
| 11 | Gemini model is configurable (`GEMINI_MODEL`, default `gemini-flash-latest`) | Model names change over time. |

## Telegram API limitations
- A bot cannot list the channels it belongs to; only `my_chat_member` updates (or manual registration) reveal them.
- Delivery is not transactional and has no idempotency key.
- Albums: 2-10 items; photo/video may mix, documents and audios only with their own kind; no inline keyboard.
- Text limit 4096, caption limit 1024 (counted in UTF-16 units). Video notes and voice buttons/captions are limited: video notes take no caption.
- About 30 messages/second globally and fewer per chat; `retry_after` is honoured.
- Custom emoji entities may be dropped or rejected for bots without that right.
- `file_id` values are valid only for the bot that received them.

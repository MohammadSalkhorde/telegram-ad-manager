# Implementation status (2026-12-23)

"Tested" means covered by the automated suite (41 tests) with fake Telegram and Gemini.

| Area | State |
|---|---|
| Config, logging, migrations, startup/shutdown | done; startup smoke-tested with a fake transport |
| Owner/admin roles, authorization | done, tested |
| Channel registration, permissions, list/search/test/history | done; registration tested, buttons crawled |
| Advertisements: messages, media, albums, preview, edit, templates | done, tested |
| Gemini client, encrypted keys, failover, quota groups | done; tested with a fake client |
| Achomi engine: profiles, knowledge, conflicts, retrieval, feedback, evaluation | done, tested |
| Broadcast worker: retry, idempotency, recovery, cancel | done, tested |
| Scheduling | done, tested |
| Reports, settings, backup | done |
| Persian interface | done; dispatcher tests and button crawl |

## Not verified
- No real Telegram bot or Gemini key has been used; `GeminiClient` itself is not exercised.
- Not run on Linux (the code uses only portable APIs).
- Restore was checked once by hand, not by the test suite.

## Known limitations
- One bot process per database.
- Unsupported message types: stickers, polls, locations, contacts, dice.
- Only URL buttons are kept from forwarded messages.
- AI validation checks links, numbers, usernames and e-mails; claims written in words need human review.
- Knowledge search and retrieval scan approved rows in memory: fine for thousands of entries, not millions.
- Evaluation similarity is character-based, not a measure of fluency.

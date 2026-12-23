# Database design

SQLite, WAL, foreign keys on. All timestamps are naive UTC. Schema: `database/models/`, migrations: `database/migrations/`.

| Group | Tables |
|---|---|
| People and channels | `admins`, `channels` |
| Advertisements | `advertisements` 1-N `advertisement_messages` 1-1 `message_media`; `ad_templates` |
| Delivery | `broadcast_jobs` 1-N `broadcast_targets` 1-N `broadcast_message_deliveries`; `scheduled_tasks` |
| AI | `gemini_keys`, `ai_requests` |
| Language | `language_profiles`, `language_samples`, `language_dictionary`, `language_corrections`, `language_conversations`, `language_history`, `language_feedback`, `language_test_cases`, `language_evaluations`, `knowledge_fts` (FTS5) |
| System | `activity_logs`, `system_settings`, `fsm_states` |

Key constraints: unique `admins.telegram_id`, `channels.chat_id`, `(job_id, channel_id)`, `(target_id, position)`,
`(advertisement_id, position)`; partial unique index on `broadcast_jobs(advertisement_id)` for `pending`/`running`;
check constraints on every status column. Advertisements and knowledge rows are soft-deleted (`deleted_at`);
every knowledge change stores the previous row in `language_history`.

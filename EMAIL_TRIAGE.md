# Critical email triage setup

Email triage is triggered by the owner-only `/email` Telegram command. It fetches at most five unread messages from the last 30 days, filters automated/list/promotional and self-sent mail, then uses Gemini first and OpenRouter as fallback. Classification is fail-closed: only an explicit critical category can produce a draft.

Configure these GitHub Actions repository secrets (or environment variables locally): `EMAIL_ADDRESS`, `EMAIL_IMAP_USERNAME`, `EMAIL_IMAP_PASSWORD`, `EMAIL_SMTP_USERNAME`, `EMAIL_SMTP_PASSWORD`, `GEMINI_API_KEY` and/or `OPENROUTER_API_KEY`, `EXTERNAL_SUPABASE_URL`, and `SUPABASE_SERVICE_ROLE_KEY`. Optional IMAP/SMTP host, port, mailbox values have defaults. Apply the migration `supabase/migrations/20261205000000_create_email_triage_messages.sql` before use.

By default, the bot only sends a summary and draft to Telegram. The owner approves sending with `/emailreply message-id`. `EMAIL_AUTO_REPLY=true` explicitly enables automatic replies for critical messages. The database table intentionally has no client-facing RLS policy, and a server-only Supabase service role is required. For Gmail, enable IMAP and use an app password. Keep credentials out of the repository and logs.

-- Durable idempotency and owner-approved reply drafts for email triage.
create table if not exists public.email_triage_messages (
    message_id text primary key,
    sender text not null,
    status text not null check (status in (
        'processing', 'ignored', 'not_critical', 'analysis_failed', 'pending',
        'sending', 'send_failed', 'replied'
    )),
    summary text not null default '',
    draft text not null default '',
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);

alter table public.email_triage_messages enable row level security;
-- No client-facing policies are defined. The server-side service role is required.

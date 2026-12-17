-- Persist the time a reply was actually sent; failed attempts are never logged as replies.
alter table public.email_triage_messages
    add column if not exists replied_at timestamptz;

update public.email_triage_messages
set replied_at = updated_at
where status = 'replied' and replied_at is null;

create index if not exists email_triage_messages_replied_at_idx
    on public.email_triage_messages (replied_at desc)
    where replied_at is not null;

-- M3: link an assistant reply to the user message it answers.
-- Enables idempotent chat retries: at most one assistant reply per user message
-- per conversation.

alter table public.messages
  add column reply_to_message_id uuid
    references public.messages (id) on delete set null,
  add constraint messages_reply_not_self check (
    reply_to_message_id is distinct from id
  );

create unique index messages_reply_unique
  on public.messages (conversation_id, reply_to_message_id)
  where reply_to_message_id is not null;

create index messages_reply_to_idx
  on public.messages (reply_to_message_id)
  where reply_to_message_id is not null;

comment on column public.messages.reply_to_message_id is
  'For assistant messages: the user message this reply answers.';

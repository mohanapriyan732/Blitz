-- M3: keyword search over memories without embeddings.
-- A generated tsvector + GIN index gives ranked full-text retrieval; pgvector
-- stays deferred until the embedding pipeline is designed and tested.

alter table public.memories
  add column content_tsv tsvector
    generated always as (to_tsvector('simple'::regconfig, content)) stored;

create index memories_content_tsv_idx
  on public.memories using gin (content_tsv);

comment on column public.memories.content_tsv is
  'Generated full-text index of content (simple dictionary, no stemming).';

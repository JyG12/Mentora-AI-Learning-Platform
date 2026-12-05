-- Run manually AFTER chunks contain data. Not inside a transaction.
-- psql -v ON_ERROR_STOP=1 -f scripts/create_chunks_hnsw.sql
set search_path = public, extensions;
do $$
begin
  if not exists (select 1 from public.chunks limit 1) then
    raise exception 'Load chunks before creating the HNSW index';
  end if;
end $$;
create index concurrently if not exists chunks_embedding_hnsw_idx
  on public.chunks using hnsw (embedding vector_cosine_ops);
analyze public.chunks;

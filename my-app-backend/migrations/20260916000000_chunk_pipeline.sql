-- Person 4. Apply AFTER 20260915000200_documents_chunks.sql.
-- "position" is quoted throughout: Postgres treats the bare word as the
-- position(...) function keyword in column lists.
-- Required: UUID keys, chunks.embedding vector(768), unique(extraction_id, position).
-- psql -v ON_ERROR_STOP=1 -f migrations/20260916000000_chunk_pipeline.sql
begin;
set local search_path = public, extensions;

-- Fail early rather than silently accepting a different embedding dimension.
do $$
begin
  if not exists (
    select 1 from pg_attribute
    where attrelid = 'public.chunks'::regclass and attname = 'embedding'
      and format_type(atttypid, atttypmod) = 'vector(768)'
  ) then
    raise exception 'Person 4 requires chunks.embedding vector(768)';
  end if;
end $$;

create or replace function public.replace_extraction_chunks(p_extraction_id uuid, p_chunks jsonb)
returns setof public.chunks
language plpgsql security invoker
set search_path = public, extensions, pg_temp
as $$
declare
  target_document uuid;
  extraction_status text;
begin
  -- Serialize regeneration for the same extraction. Exceptions roll back the
  -- deletion and insertion together, preserving the old set on any failure.
  select e.document_id, e.status into target_document, extraction_status
  from public.document_extractions e
  where e.extraction_id = p_extraction_id for update;
  if not found or extraction_status <> 'succeeded' then
    raise exception 'Chunks require an existing succeeded extraction';
  end if;
  if p_chunks is null or jsonb_typeof(p_chunks) <> 'array' then
    raise exception 'p_chunks must be an array';
  end if;
  if exists (
    select 1 from jsonb_array_elements(p_chunks) with ordinality as item(value, n)
    where jsonb_typeof(value) <> 'object'
      or (value->>'position')::int is distinct from n - 1
      or coalesce(length(btrim(value->>'text')), 0) = 0
      or coalesce(length(value->>'chunker_version'), 0) = 0
      or coalesce((value->>'token_count')::int, -1) < 0
      or coalesce(jsonb_array_length(value->'source_block_ids'), 0) = 0
      or coalesce(jsonb_array_length(value->'embedding'), 0) <> 768
  ) then
    raise exception 'Invalid chunk fields, dimensions, or positions';
  end if;
  delete from public.chunks where extraction_id = p_extraction_id;
  return query
    insert into public.chunks (
      document_id, extraction_id, "position", text, embedding,
      source_block_ids, chunker_version, token_count
    )
    select target_document, p_extraction_id, r."position", r.text,
      r.embedding::vector(768), r.source_block_ids, r.chunker_version, r.token_count
    from jsonb_to_recordset(p_chunks) as r(
      "position" integer, text text, embedding real[], source_block_ids text[],
      chunker_version text, token_count integer
    )
    returning *;
end $$;

create or replace function public.match_chunks(query_embedding vector(768), document_ids uuid[], k integer)
returns table (
  chunk_id uuid, document_id uuid, extraction_id uuid, "position" integer,
  text text, source_block_ids text[], similarity double precision
)
language plpgsql stable security invoker
set search_path = public, extensions, pg_temp
as $$
begin
  if k is null or k < 1 or k > 100 then
    raise exception 'k must be between 1 and 100';
  end if;
  if query_embedding is null or vector_dims(query_embedding) <> 768
      or vector_norm(query_embedding) = 0 then
    raise exception 'query_embedding must be a nonzero 768-dimensional vector';
  end if;
  -- Empty/null document_ids means no documents, never unrestricted access.
  -- Only the active succeeded extraction participates in normal search.
  return query
    select c.chunk_id, c.document_id, c.extraction_id, c."position",
      c.text, c.source_block_ids, 1 - (c.embedding <=> query_embedding)
    from public.chunks c
    join public.document_extractions e on e.extraction_id = c.extraction_id
      and e.document_id = c.document_id
    where c.document_id = any(document_ids)
      and e.is_active and e.status = 'succeeded' and c.embedding is not null
    order by c.embedding <=> query_embedding
    limit k;
end $$;

-- The calling backend enforces ownership; browser roles cannot call these RPCs.
revoke all on function public.replace_extraction_chunks(uuid, jsonb) from public, anon, authenticated;
revoke all on function public.match_chunks(vector, uuid[], integer) from public, anon, authenticated;
grant execute on function public.replace_extraction_chunks(uuid, jsonb) to service_role;
grant execute on function public.match_chunks(vector, uuid[], integer) to service_role;
commit;

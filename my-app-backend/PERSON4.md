# Person 4: chunking and embeddings

## Share with Person 1 before applying migrations

Use **`gemini-embedding-001`, 768 dimensions, `vector(768)`**, with cosine
distance. Document embeddings use `RETRIEVAL_DOCUMENT`; queries use
`RETRIEVAL_QUERY`. Both are normalized to unit length. This is a fixed contract:
changing models requires regenerating all embeddings, even if dimensions match.

Person 1 owns the three base tables, RLS, models, and their migration. Their
schema must provide UUID IDs, the specified chunk columns, and
`unique (extraction_id, position)`. Person 4's migration depends on that schema
and deliberately fails if it is absent or the vector dimension is wrong.

Apply Person 1's migration first, then:

```powershell
psql $env:DATABASE_URL -v ON_ERROR_STOP=1 -f migrations/20260916000000_chunk_pipeline.sql
```

The RPC functions use invoker permissions and allow only `service_role` calls.
Person 1 must grant that role access to the pipeline tables. These helpers are
internal: the backend must verify ownership before chunking or searching.
No public HTTP chunking/search route is added until that ownership integration exists.

## AI service

The team's existing AI service was not present in this checkout. `ai_service/`
is a standalone embedding service, or register its `embeddings_bp` blueprint
in the existing Flask AI service. It also needs `chunking.py` for shared constants
and vector validation. It does not implement chat or document extraction.

From this backend directory, in a separate terminal/environment:

```powershell
python -m pip install -r ai_service/requirements.txt
Copy-Item ai_service/.env.example ai_service/.env.local
# Fill in GEMINI_API_KEY and a long random AI_SERVICE_TOKEN in that file.
python -m ai_service.app
```

Backend `.env.local`: set the same `AI_SERVICE_TOKEN`, `AI_SERVICE_URL`, and
server-only `SUPABASE_SECRET_KEY`. Keep `GEMINI_API_KEY` in the AI service only.
The standalone service binds to localhost; use private networking and HTTPS
when the backend and AI service run on different hosts.

`POST /embeddings` takes `{ "texts": ["..."], "task_type": "RETRIEVAL_DOCUMENT" }`
with `Authorization: Bearer <AI_SERVICE_TOKEN>`. It accepts up to 32 texts per
request and returns `{model, dimensions, embeddings}` in input order.
`RETRIEVAL_QUERY` is also supported. Invalid requests return 400, missing/bad
authorization 401, missing configuration 503, and provider failures 502.

## Connect Persons 2 and 3

Person 3 supplies `get_extraction_payload(extraction_id) -> dict`. Pass that
function into the pipeline; the chunker never reads inline/storage payload fields.
After Person 2 has saved and marked an extraction succeeded:

```python
from document_chunks import create_chunks, search_chunks
from your_storage_module import get_extraction_payload  # replace with Person 3's module

# First verify the current user owns this extraction's document.
rows = create_chunks(extraction_id, get_extraction_payload=get_extraction_payload)

# Supply ONLY document IDs already authorized for the current user.
matches = search_chunks("What is kinetic energy?", authorized_document_ids, k=10)
```

Chunk creation does not change extraction status or activation. It supports
any succeeded extraction, including a historical one. Search returns chunks
only from active succeeded extractions. If an extraction is activated before
its chunks are ready, that document has no search results until chunking succeeds.
The pipeline returns saved chunk rows; errors propagate so the caller can retry.
All embeddings are generated before one transactional replacement RPC. Retries
replace the complete chunk set, including removing stale trailing positions.
Concurrent saves for one extraction serialize using its row lock. Last save wins.

## Chunking behavior

- Sort pages by positive, unique `page_number`; preserve each page's block order.
- Reject duplicate/empty block IDs and malformed payloads. Empty blocks are skipped.
- Include text and distinct LaTeX. Group headings forward and equations with nearby
  text when the group fits. A hard size limit takes precedence for oversized groups.
- Default maximum: 2,000 characters (configurable down to 32 through `max_chars`).
  Split long blocks at spaces where possible, retaining their IDs in every fragment.
- Positions start at zero. `chunker_version` includes algorithm, character limit,
  and token estimate method. `token_count = ceil(characters / 4)` is an estimate,
  not Gemini's tokenizer count. Character limits do not guarantee a token limit
  for all languages; provider rejection leaves existing chunks unchanged.
- Empty valid extraction payloads produce an empty chunk set.

## Index after loading data

```powershell
psql $env:DATABASE_URL -v ON_ERROR_STOP=1 -f scripts/create_chunks_hnsw.sql
```

This creates a cosine HNSW index concurrently, outside a transaction. Search
works exactly before the index exists. HNSW is approximate; selective document
filters can return fewer than `k` results. Tune search settings/iterative scans
for your deployed pgvector version and measured data distribution if needed.

## Tests and references

```powershell
python -m unittest discover -s tests -v
```

Unit tests use fake provider/database responses. Live Gemini and PostgreSQL
integration require configured credentials and Person 1's migration.

- [Google embedding model](https://ai.google.dev/gemini-api/docs/models/gemini-embedding-001)
- [Embedding tasks and normalization](https://ai.google.dev/gemini-api/docs/embeddings)
- [pgvector indexes and filtering](https://github.com/pgvector/pgvector)

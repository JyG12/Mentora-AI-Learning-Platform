"""Person 4 pipeline. Call only after the backend checks document ownership."""

from uuid import UUID

from chunking import DEFAULT_MAX_CHARS, chunk_payload, validate_embedding


def embed_texts(texts: list[str], task_type="RETRIEVAL_DOCUMENT") -> list[list[float]]:
    """Embed with the backend's Gemini client (gemini.embed_texts, batched),
    validated and normalised to unit length."""
    import gemini

    if task_type not in ("RETRIEVAL_DOCUMENT", "RETRIEVAL_QUERY"):
        raise ValueError("task_type must be RETRIEVAL_DOCUMENT or RETRIEVAL_QUERY")
    vectors = gemini.embed_texts(list(texts), task_type)
    if len(vectors) != len(texts):
        raise ValueError("Embedding provider returned the wrong number of vectors")
    return [validate_embedding(v) for v in vectors]


def create_chunks(extraction_id, *, get_extraction_payload, client=None, max_chars=DEFAULT_MAX_CHARS):
    """Inject Person 3's get_extraction_payload(extraction_id) function.

    Generate everything before atomically replacing this extraction's chunks.
    A Gemini failure leaves existing chunks untouched. Does not activate versions.
    """
    from repositories import get_chunk_extraction, replace_extraction_chunks

    extraction_id = UUID(str(extraction_id))
    extraction = get_chunk_extraction(extraction_id, client=client)
    if extraction is None or extraction["status"] != "succeeded":
        raise ValueError("Chunks require a succeeded extraction")
    drafts = chunk_payload(get_extraction_payload(extraction_id), max_chars)
    vectors = embed_texts([draft.text for draft in drafts])
    if len(vectors) != len(drafts):  # zip(strict=True) needs Python 3.10; the venv is 3.9
        raise ValueError("Embedding count does not match chunk count")
    rows = [
        {"position": position, "text": draft.text, "embedding": embedding,
         "source_block_ids": draft.source_block_ids,
         "chunker_version": draft.chunker_version, "token_count": draft.token_count}
        for position, (draft, embedding) in enumerate(zip(drafts, vectors))
    ]
    return replace_extraction_chunks(extraction_id, rows, client=client)


def search_chunks(query: str, document_ids: list, k=10, *, client=None):
    """document_ids MUST already be authorized by the calling backend route."""
    from repositories import match_chunks

    if not isinstance(query, str) or not query.strip() or len(query) > DEFAULT_MAX_CHARS:
        raise ValueError("Query must contain 1 to 2000 characters")
    if type(k) is not int or not 1 <= k <= 100:
        raise ValueError("k must be between 1 and 100")
    ids = [UUID(str(value)) for value in document_ids]
    if not ids:
        return []
    vector = embed_texts([query], "RETRIEVAL_QUERY")[0]
    return match_chunks(vector, ids, k, client=client)

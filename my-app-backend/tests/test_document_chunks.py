import math
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

from document_chunks import create_chunks, embed_texts, search_chunks


class PipelineTests(unittest.TestCase):
    def setUp(self):
        self.extraction_id = uuid4()
        self.payload = {"pages": [{"page_number": 1, "blocks": [
            {"block_id": "page_1_block_1", "block_type": "paragraph", "text": "hello"}
        ]}]}

    @patch("repositories.replace_extraction_chunks")
    @patch("repositories.get_chunk_extraction", return_value={"status": "succeeded"})
    @patch("document_chunks.embed_texts", return_value=[[1.0] * 768])
    def test_pipeline_uses_loader_and_atomic_save(self, embed, get, save):
        loader = Mock(return_value=self.payload)
        save.return_value = [{"chunk_id": "saved"}]
        self.assertEqual(create_chunks(self.extraction_id, get_extraction_payload=loader), save.return_value)
        loader.assert_called_once_with(self.extraction_id)
        row = save.call_args.args[1][0]
        self.assertEqual(row["position"], 0)
        self.assertEqual(row["source_block_ids"], ["page_1_block_1"])
        self.assertEqual(row["text"], "hello")

    @patch("repositories.replace_extraction_chunks")
    @patch("repositories.get_chunk_extraction", return_value={"status": "succeeded"})
    @patch("document_chunks.embed_texts", side_effect=RuntimeError("provider down"))
    def test_provider_failure_never_writes(self, embed, get, save):
        with self.assertRaises(RuntimeError):
            create_chunks(self.extraction_id, get_extraction_payload=Mock(return_value=self.payload))
        save.assert_not_called()

    @patch("repositories.get_chunk_extraction", return_value={"status": "pending"})
    def test_pending_extraction_never_loads(self, get):
        loader = Mock()
        with self.assertRaises(ValueError):
            create_chunks(self.extraction_id, get_extraction_payload=loader)
        loader.assert_not_called()

    @patch("document_chunks.embed_texts")
    def test_empty_search_does_not_call_provider(self, embed):
        self.assertEqual(search_chunks("question", []), [])
        embed.assert_not_called()

    @patch("gemini.embed_texts")
    def test_validates_and_normalises_provider_vectors(self, embed):
        embed.return_value = [[2.0] * 768] * 33
        vectors = embed_texts(["hello"] * 33)
        self.assertEqual(len(vectors), 33)
        self.assertAlmostEqual(math.hypot(*vectors[0]), 1.0)
        embed.assert_called_once_with(["hello"] * 33, "RETRIEVAL_DOCUMENT")
        embed.return_value = [[1.0] * 768]  # one vector for two texts
        with self.assertRaises(ValueError):
            embed_texts(["hello", "world"])
        embed.return_value = [[1.0] * 10]
        with self.assertRaises(ValueError):
            embed_texts(["hello"])
        with self.assertRaises(ValueError):
            embed_texts(["hello"], task_type="CLASSIFICATION")


if __name__ == "__main__":
    unittest.main()

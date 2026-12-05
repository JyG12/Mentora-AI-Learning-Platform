import math
from types import SimpleNamespace
import unittest

from chunking import EMBEDDING_MODEL
from unittest.mock import patch

from ai_service.app import create_app


class EmbeddingServiceTests(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict("os.environ", {"AI_SERVICE_TOKEN": "test", "GEMINI_API_KEY": "fake"})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.client = create_app().test_client()
        self.headers = {"Authorization": "Bearer test"}

    def test_auth_and_validation(self):
        self.assertEqual(self.client.post("/embeddings", json={"texts": ["hello"]}).status_code, 401)
        for body in ([], {}, {"texts": []}, {"texts": ["x" * 2001]}, {"texts": ["x"], "task_type": "other"}):
            self.assertEqual(self.client.post("/embeddings", json=body, headers=self.headers).status_code, 400)

    @patch("google.genai.Client")
    def test_model_dimensions_task_and_normalization(self, factory):
        provider = factory.return_value.__enter__.return_value
        provider.models.embed_content.return_value = SimpleNamespace(embeddings=[SimpleNamespace(values=[2.0] * 768)])
        response = self.client.post("/embeddings", json={"texts": ["hello"], "task_type": "RETRIEVAL_QUERY"}, headers=self.headers)
        self.assertEqual(response.status_code, 200)
        self.assertAlmostEqual(math.hypot(*response.json["embeddings"][0]), 1.0)
        kwargs = provider.models.embed_content.call_args.kwargs
        self.assertEqual(kwargs["model"], EMBEDDING_MODEL)
        self.assertEqual(kwargs["config"].output_dimensionality, 768)
        self.assertEqual(kwargs["config"].task_type, "RETRIEVAL_QUERY")

    @patch("google.genai.Client")
    def test_provider_failure_returns_generic_error(self, factory):
        provider = factory.return_value.__enter__.return_value
        provider.models.embed_content.side_effect = RuntimeError("sensitive provider details")
        response = self.client.post("/embeddings", json={"texts": ["hello"]}, headers=self.headers)
        self.assertEqual(response.status_code, 502)
        self.assertNotIn("sensitive", response.get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()

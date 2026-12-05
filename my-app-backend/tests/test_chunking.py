import math
import unittest

from chunking import chunk_payload, validate_embedding


def block(id, text, kind="paragraph", **kwargs):
    return {"block_id": id, "text": text, "block_type": kind, **kwargs}


def payload(*blocks):
    return {"pages": [{"page_number": 1, "blocks": list(blocks)}]}


class ChunkingTests(unittest.TestCase):
    def test_page_order_and_provenance(self):
        data = {"pages": [
            {"page_number": 4, "blocks": [block("page_4_block_1", "second")]},
            {"page_number": 1, "blocks": [block("page_1_block_1", "first")]},
        ]}
        chunk = chunk_payload(data)[0]
        self.assertEqual(chunk.text, "first\n\nsecond")
        self.assertEqual(chunk.source_block_ids, ["page_1_block_1", "page_4_block_1"])

    def test_heading_moves_with_content(self):
        chunks = chunk_payload(payload(block("a", "a" * 26), block("h", "Heading", "heading"), block("p", "body")), 32)
        self.assertEqual(chunks[1].source_block_ids, ["h", "p"])

    def test_equation_with_neighbors_and_latex(self):
        chunk = chunk_payload(payload(block("a", "Energy"), block("b", "", "equation", latex="E=mc^2"), block("c", "Explanation")))[0]
        self.assertIn("E=mc^2", chunk.text)
        self.assertEqual(chunk.source_block_ids, ["a", "b", "c"])

    def test_oversized_block_is_lossless(self):
        original = "word " * 60 + "終" * 50
        chunks = chunk_payload(payload(block("a", original)), 32)
        self.assertEqual("".join(c.text for c in chunks), original)
        self.assertTrue(all(len(c.text) <= 32 and c.source_block_ids == ["a"] for c in chunks))

    def test_empty_and_invalid(self):
        self.assertEqual(chunk_payload({"pages": []}), [])
        for data in ({}, payload(block("a", "x"), block("a", "y")), {"pages": [{"page_number": 0, "blocks": []}]}):
            with self.assertRaises(ValueError):
                chunk_payload(data)

    def test_configuration_is_versioned(self):
        a = chunk_payload(payload(block("a", "hello")), 32)[0]
        b = chunk_payload(payload(block("a", "hello")), 64)[0]
        self.assertNotEqual(a.chunker_version, b.chunker_version)
        self.assertEqual(a.token_count, 2)

    def test_vectors(self):
        vector = validate_embedding([2.0] * 768)
        self.assertAlmostEqual(math.hypot(*vector), 1.0)
        for bad in ([0.0] * 768, [float("nan")] * 768, [1.0] * 5):
            with self.assertRaises(ValueError):
                validate_embedding(bad)


if __name__ == "__main__":
    unittest.main()


class MarkdownAdapterTests(unittest.TestCase):
    def test_pages_and_blocks_from_extractor_markdown(self):
        from chunking import markdown_to_payload

        md = "<!-- page 1 -->\n# Week 3\n\nNewton's laws.\n\n$$F = ma$$\n\n<!-- page 2 -->\nWork and energy."
        payload = markdown_to_payload(md)
        self.assertEqual([p["page_number"] for p in payload["pages"]], [1, 2])
        first = payload["pages"][0]["blocks"]
        self.assertEqual([b["block_type"] for b in first], ["heading", "paragraph", "equation"])
        self.assertEqual(first[0]["block_id"], "page_1_block_1")
        # The adapter's output is what the chunker consumes.
        chunks = chunk_payload(payload)
        self.assertEqual(len(chunks), 1)
        self.assertIn("Work and energy.", chunks[0].text)

    def test_markdown_without_markers_is_one_page(self):
        from chunking import markdown_to_payload

        payload = markdown_to_payload("just text\n\nmore text")
        self.assertEqual(len(payload["pages"]), 1)
        self.assertEqual(len(payload["pages"][0]["blocks"]), 2)
        self.assertEqual(markdown_to_payload("   "), {"pages": []})

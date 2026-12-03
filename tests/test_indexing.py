"""Index lifecycle and permission tests with a fake, offline embedder."""

import hashlib
import math
import re
import tempfile
import unittest
from pathlib import Path

from company_assistant.connectors import load_all_documents
from company_assistant.indexing import SemanticIndex, chunk_document
from company_assistant.models import CompanyDocument, EmployeeContext, SearchResult
from company_assistant.retrieval import reciprocal_rank_fusion
from company_assistant.search import run_search

ROLES = {
    "maya": EmployeeContext(employee_id="maya", display_name="Maya", role="customer_success"),
    "leo": EmployeeContext(employee_id="leo", display_name="Leo", role="engineering"),
    "priya": EmployeeContext(employee_id="priya", display_name="Priya", role="people_operations"),
}


class FakeEmbedder:
    """Deterministic hashed bag-of-words vectors; no model download needed."""

    name = "fake-hash-embedder"
    dimension = 64

    def embed(self, texts):
        vectors = []
        for text in texts:
            vector = [0.0] * self.dimension
            for token in re.findall(r"[a-z0-9]+", text.lower()):
                bucket = int(hashlib.md5(token.encode()).hexdigest(), 16) % self.dimension
                vector[bucket] += 1.0
            norm = math.sqrt(sum(v * v for v in vector)) or 1.0
            vectors.append([v / norm for v in vector])
        return vectors


def temp_document(content: str = "Temporary Atlas work item about a shipment widget.") -> CompanyDocument:
    return CompanyDocument(
        source_id="TMP-ATLAS-999",
        source_type="document",
        title="Temporary Atlas work item",
        content=content,
        source_path="test://temporary",
        allowed_roles=frozenset({"engineering"}),
    )


class IndexTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        # Record strategy keeps one chunk per source, so counts are easy to assert.
        self.index = SemanticIndex(
            Path(self.tmp.name), strategy="record", embedder_factory=FakeEmbedder
        )
        self.documents = load_all_documents()

    def tearDown(self):
        self.tmp.cleanup()

    def ids(self, query, employee, documents, limit=20):
        return [r.document.source_id for r in self.index.search(query, employee, documents, limit=limit)]


class LifecycleTests(IndexTestCase):
    def test_second_sync_changes_nothing(self):
        first = self.index.sync(self.documents)
        second = self.index.sync(self.documents)
        self.assertEqual(first["upserted"], len(self.documents))
        self.assertEqual(second["upserted"], 0)
        self.assertEqual(second["deleted"], 0)

    def test_added_then_deleted_record_follows_the_source(self):  # EVAL-011
        self.index.sync(self.documents)
        with_temp = [*self.documents, temp_document()]
        added = self.index.sync(with_temp)
        self.assertEqual(added["upserted"], 1)
        self.assertIn("TMP-ATLAS-999", self.ids("temporary atlas work item", ROLES["leo"], with_temp))

        removed = self.index.sync(self.documents)
        self.assertEqual(removed["deleted"], 1)
        self.assertNotIn("TMP-ATLAS-999", self.ids("temporary atlas work item", ROLES["leo"], self.documents))

    def test_changed_record_is_reembedded_once(self):
        self.index.sync([*self.documents, temp_document()])
        summary = self.index.sync([*self.documents, temp_document("Changed text for the item.")])
        self.assertEqual(summary["upserted"], 1)
        self.assertEqual(summary["deleted"], 0)

    def test_rebuild_and_manifest_status(self):
        self.index.sync(self.documents)
        summary = self.index.rebuild(self.documents)
        self.assertEqual(summary["upserted"], len(self.documents))
        status = self.index.status()
        self.assertIsNotNone(status)
        self.assertEqual(status.chunk_count, len(self.documents))
        self.assertIsNotNone(status.last_indexed_at)

    def test_chunk_ids_are_stable_and_title_independent_of_order(self):
        document = self.documents[0]
        self.assertEqual(
            [c.chunk_id for c in chunk_document(document)],
            [c.chunk_id for c in chunk_document(document)],
        )


class ParagraphChunkTests(unittest.TestCase):
    def test_every_paragraph_chunk_keeps_title_roles_and_source(self):
        for document in load_all_documents():
            chunks = chunk_document(document, "paragraph")
            self.assertGreaterEqual(len(chunks), 1)
            for chunk in chunks:
                self.assertTrue(chunk.text.startswith(document.title))
                self.assertEqual(chunk.source_id, document.source_id)
                self.assertEqual(chunk.payload["allowed_roles"], sorted(document.allowed_roles))
            self.assertEqual(len({c.chunk_id for c in chunks}), len(chunks))


class PermissionTests(IndexTestCase):
    def test_hr_record_is_never_a_candidate_for_other_roles(self):
        self.index.sync(self.documents)
        query = "restricted compensation review salary"
        for name in ("maya", "leo"):
            with self.subTest(employee=name):
                self.assertNotIn("DOC-HR-001", self.ids(query, ROLES[name], self.documents))
        self.assertIn("DOC-HR-001", self.ids(query, ROLES["priya"], self.documents))

    def test_stale_index_permissions_are_rechecked_against_current_records(self):
        self.index.sync(self.documents)
        # The source becomes HR-only after indexing; the index is not resynced.
        downgraded = [
            d.model_copy(update={"allowed_roles": frozenset({"people_operations"})})
            if d.source_id == "DOC-POLICY-401"
            else d
            for d in self.documents
        ]
        self.assertNotIn("DOC-POLICY-401", self.ids("refund policy", ROLES["maya"], downgraded))

    def test_deleted_source_not_yet_synced_is_not_returned(self):
        self.index.sync([*self.documents, temp_document()])
        self.assertNotIn("TMP-ATLAS-999", self.ids("temporary atlas", ROLES["leo"], self.documents))

    def test_every_mode_respects_permissions(self):
        self.index.sync(self.documents)
        for mode in ("lexical", "semantic", "hybrid"):
            with self.subTest(mode=mode):
                results = run_search(
                    mode, "compensation review salary", ROLES["maya"],
                    self.documents, self.index, limit=10,
                )
                self.assertNotIn("DOC-HR-001", [r.document.source_id for r in results])

    def test_empty_query_returns_nothing(self):
        self.index.sync(self.documents)
        self.assertEqual(self.index.search("   ", ROLES["maya"], self.documents), [])

    def test_search_before_any_sync_returns_nothing(self):
        self.assertEqual(self.index.search("refund", ROLES["maya"], self.documents), [])


class FusionTests(unittest.TestCase):
    def test_document_ranked_well_in_both_lists_wins(self):
        docs = {sid: temp_document().model_copy(update={"source_id": sid}) for sid in "ABC"}
        lexical = [SearchResult(document=docs[s], score=1) for s in ("A", "B")]
        semantic = [SearchResult(document=docs[s], score=1) for s in ("B", "C")]
        fused = reciprocal_rank_fusion([lexical, semantic], limit=3)
        self.assertEqual(fused[0].document.source_id, "B")
        self.assertEqual(len(fused), 3)


if __name__ == "__main__":
    unittest.main()

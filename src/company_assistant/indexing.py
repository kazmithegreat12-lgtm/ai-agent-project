"""Managed, permission-aware semantic index (Qdrant local mode).

Lifecycle:
- every chunk has a stable ID derived from its source ID and chunk position;
- a revision hash of the chunk text plus access metadata detects changes;
- ``sync`` upserts new or changed chunks and deletes chunks whose source is gone;
- ``rebuild`` drops the collection and indexes everything again;
- the manifest records when and how the index was last built.

Permissions are applied *inside* the vector search through a payload filter,
so forbidden chunks never become candidates. Results are rechecked against the
current source records before they are returned.
"""

import argparse
import hashlib
import json
import time
import uuid
from collections.abc import Callable, Iterable, Iterator, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import Literal, Protocol

from pydantic import BaseModel
from qdrant_client import QdrantClient, models

from company_assistant.models import CompanyDocument, EmployeeContext, SearchResult
from company_assistant.security import filter_permitted

INDEX_ROOT = Path("data/index")
EMBEDDING_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
CHUNK_NAMESPACE = uuid.UUID("6f1d3c52-8a0e-4c55-9d1b-6a2f4f1e9b10")
ChunkStrategy = Literal["record", "paragraph"]
# Chosen from data/generated/retrieval_comparison.json (Decision 6).
DEFAULT_STRATEGY: ChunkStrategy = "paragraph"
PARAGRAPH_MIN_CHARS = 120


class Embedder(Protocol):
    name: str
    dimension: int

    def embed(self, texts: Sequence[str]) -> list[list[float]]: ...


class HuggingFaceEmbedder:
    """Local sentence-transformers model; no API key, no network after download."""

    def __init__(self, model_name: str = EMBEDDING_MODEL) -> None:
        from sentence_transformers import SentenceTransformer

        self.name = model_name
        self._model = SentenceTransformer(model_name, device="cpu")
        get_dimension = getattr(
            self._model,
            "get_embedding_dimension",
            getattr(self._model, "get_sentence_embedding_dimension", None),
        )
        self.dimension = int(get_dimension())

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        vectors = self._model.encode(
            list(texts), normalize_embeddings=True, show_progress_bar=False
        )
        return [vector.tolist() for vector in vectors]


@lru_cache(maxsize=1)
def default_embedder() -> HuggingFaceEmbedder:
    return HuggingFaceEmbedder()


class Chunk(BaseModel):
    chunk_id: str
    source_id: str
    position: int
    text: str
    revision: str
    payload: dict[str, object]


class IndexStatus(BaseModel):
    collection: str
    strategy: ChunkStrategy
    embedding_model: str
    chunk_count: int
    source_count: int
    last_indexed_at: datetime | None
    last_sync: dict[str, int]


def _paragraphs(content: str) -> list[str]:
    """Split on blank lines and merge short pieces so chunks keep context."""

    pieces = [p.strip() for p in content.split("\n\n") if p.strip()]
    merged: list[str] = []
    for piece in pieces:
        if merged and len(merged[-1]) < PARAGRAPH_MIN_CHARS:
            merged[-1] = f"{merged[-1]}\n\n{piece}"
        else:
            merged.append(piece)
    return merged or [content]


def chunk_document(
    document: CompanyDocument, strategy: ChunkStrategy = DEFAULT_STRATEGY
) -> list[Chunk]:
    """Create chunks whose text always starts with the source title."""

    bodies = [document.content] if strategy == "record" else _paragraphs(document.content)
    roles = sorted(document.allowed_roles)
    chunks: list[Chunk] = []
    for position, body in enumerate(bodies):
        text = f"{document.title}\n\n{body}"
        payload: dict[str, object] = {
            "source_id": document.source_id,
            "source_type": document.source_type,
            "title": document.title,
            "allowed_roles": roles,
            "confidentiality": document.confidentiality,
            "occurred_at": document.occurred_at.isoformat()
            if document.occurred_at
            else None,
            "source_path": document.source_path,
            "status": document.metadata.get("status"),
            "position": position,
        }
        revision = hashlib.sha256(
            json.dumps({"text": text, **payload}, sort_keys=True).encode()
        ).hexdigest()[:16]
        payload["revision"] = revision
        chunks.append(
            Chunk(
                chunk_id=str(
                    uuid.uuid5(CHUNK_NAMESPACE, f"{document.source_id}:{strategy}:{position}")
                ),
                source_id=document.source_id,
                position=position,
                text=text,
                revision=revision,
                payload=payload,
            )
        )
    return chunks


class SemanticIndex:
    """One Qdrant collection per chunking strategy and embedding model."""

    def __init__(
        self,
        root: Path = INDEX_ROOT,
        strategy: ChunkStrategy = DEFAULT_STRATEGY,
        embedder_factory: Callable[[], Embedder] = default_embedder,
    ) -> None:
        self.root = root
        self.strategy = strategy
        self._embedder_factory = embedder_factory
        self._embedder: Embedder | None = None
        self.collection = f"company_chunks_{strategy}"
        self.manifest_path = root / f"manifest_{strategy}.json"

    @property
    def embedder(self) -> Embedder:
        if self._embedder is None:
            self._embedder = self._embedder_factory()
        return self._embedder

    @contextmanager
    def _client(self) -> Iterator[QdrantClient]:
        """Open local Qdrant briefly; local mode allows one process at a time."""

        self.root.mkdir(parents=True, exist_ok=True)
        last_error: Exception | None = None
        for attempt in range(20):
            try:
                client = QdrantClient(path=str(self.root / "qdrant"))
                break
            except RuntimeError as error:  # folder locked by another process
                last_error = error
                time.sleep(0.25 * (attempt + 1))
        else:
            raise RuntimeError("Semantic index is busy; try again.") from last_error
        try:
            yield client
        finally:
            client.close()

    def _ensure_collection(self, client: QdrantClient) -> None:
        if client.collection_exists(self.collection):
            return
        client.create_collection(
            self.collection,
            vectors_config=models.VectorParams(
                size=self.embedder.dimension, distance=models.Distance.COSINE
            ),
        )

    def _existing_revisions(self, client: QdrantClient) -> dict[str, str]:
        revisions: dict[str, str] = {}
        offset = None
        while True:
            points, offset = client.scroll(
                self.collection,
                limit=256,
                offset=offset,
                with_payload=["revision"],
                with_vectors=False,
            )
            for point in points:
                revisions[str(point.id)] = str((point.payload or {}).get("revision"))
            if offset is None:
                return revisions

    def sync(self, documents: Iterable[CompanyDocument]) -> dict[str, int]:
        """Upsert new/changed chunks and delete chunks of removed sources."""

        desired = {
            chunk.chunk_id: chunk
            for document in documents
            for chunk in chunk_document(document, self.strategy)
        }
        with self._client() as client:
            self._ensure_collection(client)
            existing = self._existing_revisions(client)
            changed = [
                chunk
                for chunk_id, chunk in desired.items()
                if existing.get(chunk_id) != chunk.revision
            ]
            removed = [chunk_id for chunk_id in existing if chunk_id not in desired]
            if changed:
                vectors = self.embedder.embed([chunk.text for chunk in changed])
                client.upsert(
                    self.collection,
                    points=[
                        models.PointStruct(
                            id=chunk.chunk_id,
                            vector=vector,
                            payload={**chunk.payload, "text": chunk.text},
                        )
                        for chunk, vector in zip(changed, vectors, strict=True)
                    ],
                )
            if removed:
                client.delete(
                    self.collection,
                    points_selector=models.PointIdsList(points=removed),
                )
            total = client.count(self.collection).count
        summary = {
            "upserted": len(changed),
            "deleted": len(removed),
            "unchanged": len(desired) - len(changed),
            "total_chunks": total,
        }
        self._write_manifest(desired.values(), summary)
        return summary

    def rebuild(self, documents: Iterable[CompanyDocument]) -> dict[str, int]:
        """Remove every chunk and index everything again from scratch.

        Points are deleted instead of dropping the collection: on Windows,
        Qdrant local mode cannot remove a collection file that is still open.
        """

        with self._client() as client:
            if client.collection_exists(self.collection):
                existing = list(self._existing_revisions(client))
                if existing:
                    client.delete(
                        self.collection,
                        points_selector=models.PointIdsList(points=existing),
                    )
        return self.sync(documents)

    def _write_manifest(self, chunks: Iterable[Chunk], summary: dict[str, int]) -> None:
        chunk_list = list(chunks)
        manifest = {
            "collection": self.collection,
            "strategy": self.strategy,
            "embedding_model": self.embedder.name,
            "chunk_count": len(chunk_list),
            "source_count": len({chunk.source_id for chunk in chunk_list}),
            "last_indexed_at": datetime.now(UTC).isoformat(),
            "last_sync": summary,
            "sources": {
                chunk.chunk_id: {"source_id": chunk.source_id, "revision": chunk.revision}
                for chunk in chunk_list
            },
        }
        self.manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    def status(self) -> IndexStatus | None:
        if not self.manifest_path.exists():
            return None
        manifest = json.loads(self.manifest_path.read_text(encoding="utf-8"))
        return IndexStatus.model_validate(manifest)

    def search(
        self,
        query: str,
        employee: EmployeeContext,
        documents: Iterable[CompanyDocument],
        limit: int = 4,
        candidates: int = 20,
    ) -> list[SearchResult]:
        """Role-filtered vector search, deduplicated per source and rechecked."""

        if not query.strip():
            return []
        vector = self.embedder.embed([query])[0]
        with self._client() as client:
            if not client.collection_exists(self.collection):
                return []
            hits = client.query_points(
                self.collection,
                query=vector,
                query_filter=models.Filter(
                    must=[
                        models.FieldCondition(
                            key="allowed_roles",
                            match=models.MatchValue(value=employee.role),
                        )
                    ]
                ),
                limit=candidates,
                with_payload=["source_id"],
            ).points

        # Recheck against the *current* records: stale or changed permissions
        # in the index can never bypass the role filter.
        current = {d.source_id: d for d in filter_permitted(documents, employee)}
        best: dict[str, float] = {}
        for hit in hits:
            source_id = str((hit.payload or {}).get("source_id"))
            if source_id in current and hit.score > best.get(source_id, -1.0):
                best[source_id] = hit.score
        ranked = sorted(best.items(), key=lambda item: item[1], reverse=True)[:limit]
        return [SearchResult(document=current[sid], score=score) for sid, score in ranked]


def main() -> None:
    from company_assistant.connectors import load_all_documents_with_live

    parser = argparse.ArgumentParser(description="Sync or rebuild the semantic index.")
    parser.add_argument("--rebuild", action="store_true", help="drop and rebuild")
    parser.add_argument("--strategy", choices=["record", "paragraph"], default=DEFAULT_STRATEGY)
    args = parser.parse_args()

    documents, github = load_all_documents_with_live()
    index = SemanticIndex(strategy=args.strategy)
    summary = index.rebuild(documents) if args.rebuild else index.sync(documents)
    print(f"GitHub source: {github.mode} ({github.live_issue_count} live issues)")
    print(f"Index '{index.collection}': {summary}")


if __name__ == "__main__":
    main()

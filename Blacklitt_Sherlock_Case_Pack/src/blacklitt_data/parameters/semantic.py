"""Page-cited semantic retrieval using the Sentence Transformers + Chroma pattern.

The local-store structure is adapted from the MIT-licensed Financial_Multi_Agent
repository at commit 9eae931b9603b1d9fbab16f7107d3902bede4fdf. It retains the
existing Blacklitt chunk IDs, company, period and page provenance.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any


DEFAULT_EMBEDDING_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
SEMANTIC_MATCH_THRESHOLD = 0.62
SEMANTIC_MARGIN = 0.06


class SemanticEvidenceIndex:
    """Persist a run-local vector index and return page-cited nearest evidence."""

    def __init__(
        self, chunks: list[dict[str, Any]], *, store: Path,
        model_name: str = DEFAULT_EMBEDDING_MODEL,
    ) -> None:
        self._chunks = {item["chunk_id"]: item for item in chunks}
        self.model_name = model_name
        self._model: Any = None
        self.audit_rows: list[dict[str, Any]] = []
        try:
            import chromadb
        except ImportError as exc:
            raise RuntimeError(
                "Semantic retrieval requires the optional semantic dependencies. "
                "Install with: .venv\\Scripts\\python.exe -m pip install -e '.[semantic]'"
            ) from exc
        store.mkdir(parents=True, exist_ok=True)
        self.store = store
        self._collection = chromadb.PersistentClient(path=str(store)).get_or_create_collection(
            name="evidence_chunks", metadata={"hnsw:space": "cosine"},
        )
        self._upsert(chunks)

    def _encoder(self) -> Any:
        if self._model is None:
            try:
                from sentence_transformers import SentenceTransformer
            except ImportError as exc:
                raise RuntimeError(
                    "Semantic retrieval requires the optional semantic dependencies. "
                    "Install with: .venv\\Scripts\\python.exe -m pip install -e '.[semantic]'"
                ) from exc
            self._model = SentenceTransformer(self.model_name)
        return self._model

    def _upsert(self, chunks: list[dict[str, Any]]) -> None:
        if not chunks:
            return
        model = self._encoder()
        for start in range(0, len(chunks), 128):
            batch = chunks[start:start + 128]
            embeddings = model.encode_document(
                [item["text"] for item in batch], convert_to_numpy=True, normalize_embeddings=True,
            ).tolist()
            self._collection.upsert(
                ids=[item["chunk_id"] for item in batch],
                documents=[item["text"] for item in batch],
                embeddings=embeddings,
                metadatas=[
                    {
                        "symbol": item["symbol"], "period": item["period"],
                        "page": int(item["page"]), "document_type": item["document_type"],
                        "source_file": item["source_file"],
                    }
                    for item in batch
                ],
            )

    def search(self, *, symbol: str, period: str, query: str, limit: int = 5) -> list[dict[str, Any]]:
        if not any(
            item["symbol"] == symbol and item["period"] == period for item in self._chunks.values()
        ):
            return []
        query_embedding = self._encoder().encode_query(query, convert_to_numpy=True, normalize_embeddings=True)
        result = self._collection.query(
            query_embeddings=[query_embedding.tolist()],
            n_results=limit,
            where={"$and": [{"symbol": symbol}, {"period": period}]},
            include=["distances"],
        )
        rows = []
        for chunk_id, distance in zip(result.get("ids", [[]])[0], result.get("distances", [[]])[0]):
            source = self._chunks[chunk_id]
            rows.append({**source, "semantic_score": round(1 - float(distance), 4)})
        self.audit_rows.append(
            {
                "symbol": symbol, "period": period, "query": query,
                "model": self.model_name,
                "matches": [
                    {"chunk_id": row["chunk_id"], "page": row["page"], "score": row["semantic_score"]}
                    for row in rows
                ],
            }
        )
        return rows

    def classify_dropdown(
        self, definition: dict[str, Any], evidence: list[dict[str, Any]],
    ) -> tuple[str | None, float | None, list[str]]:
        """Map evidence to a controlled option only when its similarity is clear."""
        options = definition["value_spec"].get("allowed_values", [])
        if not options or not evidence:
            return None, None, []
        model = self._encoder()
        option_texts = []
        for option in options:
            phrases = [option.get("label", ""), option.get("definition", ""), *option.get("aliases", [])]
            option_texts.append(" ".join(str(value) for value in phrases if value))
        from sentence_transformers import util

        option_embeddings = model.encode_query(option_texts, convert_to_tensor=True, normalize_embeddings=True)
        evidence_embeddings = model.encode_document(
            [item["text"] for item in evidence], convert_to_tensor=True, normalize_embeddings=True,
        )
        scores = util.cos_sim(option_embeddings, evidence_embeddings)
        best = [float(scores[index].max()) for index in range(len(options))]
        ordered = sorted(enumerate(best), key=lambda item: (-item[1], item[0]))
        winning_index, winning_score = ordered[0]
        runner_up = ordered[1][1] if len(ordered) > 1 else -1.0
        if winning_score < SEMANTIC_MATCH_THRESHOLD:
            return None, winning_score, ["semantic_match_below_threshold"]
        if winning_score - runner_up < SEMANTIC_MARGIN:
            return None, winning_score, ["semantic_dropdown_values_too_close"]
        return str(options[winning_index]["code"]), winning_score, ["semantic_dropdown_match"]

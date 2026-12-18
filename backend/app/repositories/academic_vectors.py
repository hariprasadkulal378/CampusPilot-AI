import hashlib
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import chromadb

from app.core.config import get_settings


class AcademicVectorStoreError(Exception):
    pass


@dataclass(frozen=True)
class RetrievedChunk:
    material_id: str
    filename: str
    page_number: int
    chunk_index: int
    text: str
    distance: float | None = None


class AcademicVectorStore:
    def __init__(self, path: Path, embedding_model: str) -> None:
        path.mkdir(parents=True, exist_ok=True)
        collection_suffix = hashlib.sha256(embedding_model.encode("utf-8")).hexdigest()[:16]
        try:
            client = chromadb.PersistentClient(path=str(path))
            self._collection = client.get_or_create_collection(
                name=f"campuspilot_academic_{collection_suffix}",
                metadata={"hnsw:space": "cosine", "embedding_model": embedding_model},
                embedding_function=None,
            )
        except chromadb.errors.ChromaError as error:
            raise AcademicVectorStoreError("Could not open the academic vector collection") from error

    def add_material(
        self,
        material_id: str,
        filename: str,
        chunks: list[tuple[int, int, str]],
        embeddings: list[list[float]],
    ) -> None:
        try:
            self._collection.upsert(
                ids=[f"{material_id}:{chunk_index}" for chunk_index, _, _ in chunks],
                documents=[text for _, _, text in chunks],
                embeddings=embeddings,
                metadatas=[
                    {
                        "material_id": material_id,
                        "filename": filename,
                        "page_number": page_number,
                        "chunk_index": chunk_index,
                    }
                    for chunk_index, page_number, _ in chunks
                ],
            )
        except chromadb.errors.ChromaError as error:
            raise AcademicVectorStoreError("Could not index the study material") from error

    def search(
        self,
        embedding: list[float],
        limit: int,
        material_ids: list[str] | None = None,
    ) -> list[RetrievedChunk]:
        where = {"material_id": {"$in": material_ids}} if material_ids else None
        try:
            matching = self._collection.get(where=where, limit=1, include=["metadatas"])
            if not matching["ids"]:
                return []
            result = self._collection.query(
                query_embeddings=[embedding],
                n_results=limit,
                where=where,
                include=["documents", "metadatas", "distances"],
            )
        except chromadb.errors.ChromaError as error:
            raise AcademicVectorStoreError("Could not search the academic vector collection") from error
        documents = result["documents"][0] if result["documents"] else []
        metadatas = result["metadatas"][0] if result["metadatas"] else []
        distances = result["distances"][0] if result["distances"] else []
        chunks: list[RetrievedChunk] = []
        for document, metadata, distance in zip(documents, metadatas, distances):
            if document is None or metadata is None:
                continue
            chunks.append(
                RetrievedChunk(
                    material_id=str(metadata["material_id"]),
                    filename=str(metadata["filename"]),
                    page_number=int(metadata["page_number"]),
                    chunk_index=int(metadata["chunk_index"]),
                    text=document,
                    distance=float(distance) if distance is not None else None,
                )
            )
        return chunks

    def get_material_chunks(self, material_id: str, limit: int) -> list[RetrievedChunk]:
        try:
            result = self._collection.get(
                where={"material_id": material_id},
                limit=limit,
                include=["documents", "metadatas"],
            )
        except chromadb.errors.ChromaError as error:
            raise AcademicVectorStoreError("Could not load indexed study material") from error
        documents = result["documents"] or []
        metadatas = result["metadatas"] or []
        chunks = [
            RetrievedChunk(
                material_id=str(metadata["material_id"]),
                filename=str(metadata["filename"]),
                page_number=int(metadata["page_number"]),
                chunk_index=int(metadata["chunk_index"]),
                text=document,
            )
            for document, metadata in zip(documents, metadatas)
            if document is not None and metadata is not None
        ]
        return sorted(chunks, key=lambda chunk: chunk.chunk_index)

    def delete_material(self, material_id: str) -> None:
        try:
            self._collection.delete(where={"material_id": material_id})
        except chromadb.errors.ChromaError as error:
            raise AcademicVectorStoreError("Could not remove partially indexed study material") from error


@lru_cache(maxsize=8)
def get_academic_vector_store(embedding_model: str) -> AcademicVectorStore:
    return AcademicVectorStore(get_settings().academic_vector_store_path, embedding_model)

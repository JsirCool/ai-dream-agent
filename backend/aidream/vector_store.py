from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Protocol
from urllib import request


@dataclass
class VectorHit:
    id: str
    score: float
    payload: dict[str, Any]


class VectorStore(Protocol):
    def upsert(self, collection: str, points: list[dict[str, Any]]) -> None:
        ...

    def search(self, collection: str, vector: list[float], filters: dict[str, Any], limit: int) -> list[VectorHit]:
        ...


class KeywordVectorStore:
    def upsert(self, collection: str, points: list[dict[str, Any]]) -> None:
        return None

    def search(self, collection: str, vector: list[float], filters: dict[str, Any], limit: int) -> list[VectorHit]:
        return []


class QdrantVectorStore:
    def __init__(self, base_url: str) -> None:
        self.base_url = base_url.rstrip("/")

    def upsert(self, collection: str, points: list[dict[str, Any]]) -> None:
        data = json.dumps({"points": points}).encode("utf-8")
        req = request.Request(
            f"{self.base_url}/collections/{collection}/points?wait=true",
            data=data,
            method="PUT",
            headers={"Content-Type": "application/json"},
        )
        with request.urlopen(req, timeout=10) as response:
            if response.status >= 400:
                raise RuntimeError(f"Qdrant upsert failed: {response.status}")

    def search(self, collection: str, vector: list[float], filters: dict[str, Any], limit: int) -> list[VectorHit]:
        data = json.dumps(
            {
                "vector": vector,
                "filter": filters,
                "limit": limit,
                "with_payload": True,
            }
        ).encode("utf-8")
        req = request.Request(
            f"{self.base_url}/collections/{collection}/points/search",
            data=data,
            method="POST",
            headers={"Content-Type": "application/json"},
        )
        with request.urlopen(req, timeout=10) as response:
            payload = json.loads(response.read().decode("utf-8"))
        return [
            VectorHit(
                id=str(item.get("id", "")),
                score=float(item.get("score", 0) or 0),
                payload=item.get("payload") if isinstance(item.get("payload"), dict) else {},
            )
            for item in payload.get("result", [])
        ]


def build_vector_store(qdrant_url: str) -> VectorStore:
    if qdrant_url.strip():
        return QdrantVectorStore(qdrant_url)
    return KeywordVectorStore()

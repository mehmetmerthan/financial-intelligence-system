"""Stored requests (decision D38): every LLM call is kept as content-addressed blobs, enough to rebuild it exactly.

Blob 0 is the request head (system text incl. the mandate, tools, output schema, model and parameters); each further
blob is one message (incl. the memory brief and prepared inputs). Shared parts are stored once.
"""
from __future__ import annotations

import json

from sqlalchemy.orm import Session

from company.services.database.repositories import Blobs

from .providers.base import LLMRequest, canonical_json


def store_request(s: Session, req: LLMRequest) -> list[str]:
    return [Blobs.put(s, canonical_json(req.head()))] + [Blobs.put(s, canonical_json(m)) for m in req.messages]


def load_request(s: Session, blob_hashes: list[str]) -> LLMRequest:
    if not blob_hashes:
        raise ValueError("a stored request has at least its head blob")
    head = json.loads(Blobs.get(s, blob_hashes[0]))
    return LLMRequest.from_parts(head, [json.loads(Blobs.get(s, h)) for h in blob_hashes[1:]])

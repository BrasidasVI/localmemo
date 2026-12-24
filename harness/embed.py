#!/usr/bin/env python3
"""Meaning scores for rank_sections, from a small embedding model run by Ollama on this computer.

An embedding model writes nothing: it turns a passage into a list of numbers, and passages about the same
thing get similar numbers. Each document is embedded once and cached; a question costs one short call."""
from __future__ import annotations

import hashlib
import json
import urllib.request
from pathlib import Path

import numpy as np

BATCH = 64
# How each model was trained to be addressed (from the models' own cards).
STYLES = {
    "embeddinggemma": ("task: search result | query: {q}", "title: {title} | text: {text}"),
    "qwen3-embedding": ("Instruct: Given a legal question, retrieve the provisions that answer it or change the answer\n"
                        "Query: {q}", "{title}\n{text}"),
}


class Embedder:
    def __init__(self, model: str, host: str = "http://127.0.0.1:11434", cpu: bool = False):
        self.model, self.host = model, host.rstrip("/")
        self.options = {"num_gpu": 0} if cpu else {}         # cpu: leave the graphics card to other work
        self.ask, self.tell = STYLES.get(model.split(":")[0], ("{q}", "{title}\n{text}"))

    def vectors(self, texts: list[str]) -> np.ndarray:
        rows = []
        for a in range(0, len(texts), BATCH):
            body = json.dumps({"model": self.model, "input": texts[a:a + BATCH], "truncate": True,
                               "options": self.options}).encode()
            req = urllib.request.Request(f"{self.host}/api/embed", body, {"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=600) as resp:
                rows += json.load(resp)["embeddings"]
        v = np.asarray(rows, dtype=np.float32)
        return v / np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-9)

    def document(self, ranker, cache: Path) -> np.ndarray:
        """One vector per passage of the ranker, read from `cache` when text and model are unchanged."""
        doc = ranker.doc
        texts = [self.tell.format(title=doc.nodes[i].get("label") or "none", text=" ".join(doc.text[a:b].split()))
                 for i, a, b in ranker.passages]
        name = hashlib.sha256("\x00".join([self.model, *texts]).encode()).hexdigest()[:24]
        path = cache / f"{name}.npy"
        if path.exists():
            return np.load(path)
        v = self.vectors(texts)
        cache.mkdir(parents=True, exist_ok=True)
        np.save(path, v)
        return v

    def meaning(self, question: str, vectors: np.ndarray, keep: int = 400) -> dict[int, float]:
        """Passage index -> 0..1: how far its similarity stands above the document's typical passage."""
        s = vectors @ self.vectors([self.ask.format(q=question)])[0]
        mid = float(np.median(s))
        top = np.argsort(-s)[:keep]
        span = max(1e-6, float(s[top[0]]) - mid)
        return {int(k): (float(s[k]) - mid) / span for k in top}

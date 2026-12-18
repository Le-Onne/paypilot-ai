"""Embedding functions: text -> vector of numbers.

An embedding model maps text to a point in a high-dimensional space so that
texts with similar *meaning* land close together. "Card declined by bank" and
"issuer refused the authorization" share few words but get nearby vectors.
Search then means: embed the question, find the nearest chunk vectors.

Two options, picked with the EMBEDDING_MODEL setting:

- "default": ChromaDB's built-in all-MiniLM-L6-v2 model (384 dimensions). It
  runs locally on the CPU with ONNX Runtime, so there is no API key and no
  cost. The first use downloads the model (~80 MB) to ~/.cache/chroma.
- "hashing": a tiny keyword-based embedder with no download. It only matches
  words, not meaning, so it is for fast offline tests, not for real use.

Important: the same embedding function must be used to index and to search.
Vectors from two different models are not comparable. If you change the
model, rebuild the index.
"""

import hashlib
import math
import re

import numpy as np
from chromadb.api.types import Documents, EmbeddingFunction, Embeddings
from chromadb.utils.embedding_functions import DefaultEmbeddingFunction, register_embedding_function

_TOKEN = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


@register_embedding_function
class HashingEmbeddingFunction(EmbeddingFunction[Documents]):
    """Bag-of-words "embedding" using the hashing trick.

    Each lower-cased word (and each pair of neighbouring words) is hashed to
    one of `dimensions` slots; the vector counts the hits and is normalised to
    length 1, so cosine similarity measures word overlap. Deterministic and
    instant, which is what unit tests need.
    """

    def __init__(self, dimensions: int = 512):
        self.dimensions = dimensions

    def __call__(self, input: Documents) -> Embeddings:
        return [self._embed(text) for text in input]

    def _embed(self, text: str) -> np.ndarray:
        tokens = _TOKEN.findall(text.lower())
        features = tokens + [f"{a} {b}" for a, b in zip(tokens, tokens[1:])]
        vector = np.zeros(self.dimensions, dtype=np.float32)
        for feature in features:
            digest = hashlib.md5(feature.encode("utf-8")).digest()
            vector[int.from_bytes(digest[:4], "little") % self.dimensions] += 1.0
        norm = math.sqrt(float(np.dot(vector, vector)))
        return vector / norm if norm else vector

    # The methods below let ChromaDB save and restore this function's settings.
    @staticmethod
    def name() -> str:
        return "paypilot-hashing"

    def get_config(self) -> dict:
        return {"dimensions": self.dimensions}

    @staticmethod
    def build_from_config(config: dict) -> "HashingEmbeddingFunction":
        return HashingEmbeddingFunction(dimensions=config.get("dimensions", 512))

    def default_space(self) -> str:
        return "cosine"


def get_embedding_function(name: str) -> EmbeddingFunction:
    if name == "default":
        return DefaultEmbeddingFunction()
    if name == "hashing":
        return HashingEmbeddingFunction()
    raise ValueError(f"Unknown embedding model {name!r}. Use 'default' or 'hashing'.")

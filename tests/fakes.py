"""Deterministic stand-in for the embedding model: bag-of-words hashed into a vector."""

import re
import zlib

import numpy as np

from memory.embedder import EmbedderUnavailable


class FakeEmbedder:
    def __init__(self, name="fake", available=True):
        self.name = name
        self.available = available
        self.calls = 0

    def __call__(self, texts):
        self.calls += 1
        if not self.available:
            raise EmbedderUnavailable("offline")
        out = np.zeros((len(texts), 256), dtype=np.float32)
        for row, text in enumerate(texts):
            for word in re.findall(r"\w+", text.lower()):
                out[row, zlib.crc32(word.encode()) % 256] += 1
        return out

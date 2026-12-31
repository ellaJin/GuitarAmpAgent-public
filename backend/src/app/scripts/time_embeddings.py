# scripts/time_embeddings.py
# Measure embedding speed: one-by-one (old way) vs. parallel (new way),
# and check both give the same vectors.
# Run: docker compose exec backend python -u -m app.scripts.time_embeddings
import math
import time

from app.llm.customize_class.QWen_embeddings import QWenEmbeddings

N = 16
texts = [f"Helix LT manual test sentence number {i}: set the delay time and mix." for i in range(N)]


def cosine(a, b):
    dot = sum(x * y for x, y in zip(a, b))
    return dot / (math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b)))


emb = QWenEmbeddings()

t0 = time.perf_counter()
old = [emb._embed(t) for t in texts]
old_s = time.perf_counter() - t0

t0 = time.perf_counter()
new = emb.embed_documents(texts)
new_s = time.perf_counter() - t0

same = min(cosine(a, b) for a, b in zip(old, new))
print(f"{N} texts")
print(f"One by one (old): {old_s:.1f} s")
print(f"Parallel   (new): {new_s:.1f} s  ({old_s / new_s:.1f}x faster)")
print(f"Same vectors? lowest cosine similarity = {same:.4f} (1.0000 = identical)")

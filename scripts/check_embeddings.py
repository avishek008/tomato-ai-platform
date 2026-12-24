"""Smoke test with public example sentences only."""
import argparse
import asyncio
import math
import resource
from time import perf_counter

from backend.gateway.cache.embeddings import MiniLM, files, DIM


async def main(download):
    try:
        files()
        print("Using cached model and tokenizer")
    except FileNotFoundError:
        if not download:
            raise SystemExit("Missing files. Run with --download to provision them.")
        files(download=True)
    start = perf_counter()
    model = await asyncio.to_thread(MiniLM)
    print(f"Load {perf_counter()-start:.2f}s")
    question = "How can I get a refund for my order?"
    vectors = []
    for text in (question, question, "How do I request a refund on my purchase?",
                 "What is the weather forecast for tomorrow?",
                 "How can I cancel a refund for my order?"):
        start = perf_counter()
        v = await model.embed(text)
        if v is None or len(v) != DIM or not math.isclose(math.hypot(*v), 1, abs_tol=1e-6):
            raise RuntimeError("Invalid vector")
        vectors.append(v)
        print(f"{len(v)} dimensions in {(perf_counter()-start)*1000:.1f} ms")
    scores = [sum(a*b for a, b in zip(vectors[0], v)) for v in vectors[1:]]
    for key, score in zip(("repeat", "paraphrase", "unrelated", "different intent"), scores):
        print(f"{key}: {score:.6f}")
    print(f"Peak process RSS {resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024:.1f} MiB")
    if scores[0] < .9999 or scores[1] <= scores[2]:
        raise RuntimeError("Similarity check failed")
    print("PASS")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--download", action="store_true")
    asyncio.run(main(parser.parse_args().download))

"""Download every model at Docker build time (standalone: no app imports, no database needed).
A download failure only prints a warning (that model then downloads on first use); an import error fails the build."""
import os
import sys
from pathlib import Path


def step(name, fn):
    try:
        fn()
        print(f"ok: {name}")
    except ImportError:
        raise                       # a broken install must fail the build, never be hidden as a warning
    except Exception as exc:  # noqa: BLE001  (network trouble etc.)
        print(f"WARNING: {name} not prefetched ({type(exc).__name__}: {exc}); it will download on first use",
              file=sys.stderr)


def dense():
    from sentence_transformers import SentenceTransformer
    SentenceTransformer(os.getenv("DENSE_MODEL", "BAAI/bge-small-en-v1.5"))


def sparse():
    from fastembed import SparseTextEmbedding
    SparseTextEmbedding(model_name=os.getenv("SPARSE_MODEL", "Qdrant/bm25"))


def rerank():
    from flashrank import Ranker
    Ranker(model_name=os.getenv("RERANK_MODEL", "ms-marco-MiniLM-L-12-v2"),
           cache_dir=os.getenv("RERANK_CACHE_DIR", "/opt/flashrank"))


def guard():
    from llm_guard.input_scanners import PromptInjection
    PromptInjection()


def docling():
    from docling.utils.model_downloader import download_models
    download_models(output_dir=Path(os.getenv("DOCLING_ARTIFACTS_PATH", "/opt/docling-models")))


if __name__ == "__main__":
    for name, fn in [("dense embeddings", dense), ("sparse embeddings", sparse), ("reranker", rerank),
                     ("llm-guard injection model", guard), ("docling models", docling)]:
        step(name, fn)
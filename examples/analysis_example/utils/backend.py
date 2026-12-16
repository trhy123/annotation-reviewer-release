"""Use only the adjacent, version-matched analysis modules."""
from functools import lru_cache
import hashlib
from importlib import import_module
import json
from pathlib import Path


@lru_cache(maxsize=1)
def backend_provenance():
    root = Path(__file__).resolve().parent
    result = json.loads((root / "_release.json").read_text(encoding="utf-8"))
    if result["api_version"] != 2:
        raise ValueError("This project requires analysis geometry API 2.")
    for name, digest in result["files"].items():
        raw = (root / name).read_bytes().replace(b"\r\n", b"\n")
        if hashlib.sha256(raw).hexdigest() != digest:
            raise ValueError(f"Inconsistent utils copy: {name}. Replace the entire utils directory.")
    return result


def backend_module(name):
    backend_provenance()
    return import_module("." + name.split(".")[-1], __package__)

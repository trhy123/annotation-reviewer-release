"""Resolve the packaged backend or the geometry in a Reviewer development checkout."""
from functools import lru_cache
from importlib import import_module, resources
from importlib.metadata import version
import hashlib
import json
from pathlib import Path
import sys
import tomllib


_ROOT = Path(__file__).resolve().parent.parent.parent.parent
_BUILD = Path("packaging/analysis_backend/pyproject.toml")


@lru_cache(maxsize=1)
def backend_provenance():
    if (_ROOT / _BUILD).is_file():
        spec = tomllib.loads((_ROOT / _BUILD).read_text(encoding="utf-8"))
        files = {name: hashlib.sha256((_ROOT / name).read_bytes().replace(b"\r\n", b"\n")).hexdigest()
                 for name in spec["tool"]["ar-analysis-geometry"]["modules"]}
        return {"version": spec["project"]["version"], "api_version": 1, "layout": "source_checkout",
                "files": files, "sha256": hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()}
    try:
        package = resources.files("ar_analysis_geometry")
    except ModuleNotFoundError:
        raise ModuleNotFoundError(
            "Install ar-analysis-geometry from the example's backend directory before running analysis."
        ) from None
    result = json.loads(package.joinpath("_release.json").read_text(encoding="utf-8"))
    if result["api_version"] != 1 or version("ar-analysis-geometry") != result["version"]:
        raise ValueError("This example requires a matching installation of analysis geometry API version 1.")
    for path, expected in result["files"].items():
        content = package.joinpath(*path.split("/")).read_bytes()
        if hashlib.sha256(content).hexdigest() != expected:
            raise ValueError(f"Installed analysis geometry file has changed: {path}")
    return result


@lru_cache(maxsize=None)
def backend_module(name):
    if backend_provenance()["layout"] == "source_checkout":
        root = str(_ROOT)
        if root not in sys.path:
            sys.path.insert(0, root)
        module = import_module(name)
        if not Path(module.__file__).resolve().is_relative_to(_ROOT):
            raise ImportError(f"Expected {name} from the Reviewer checkout at {_ROOT}")
        return module
    return import_module(f"ar_analysis_geometry.{name}")

from __future__ import annotations

"""Typed scale calibration shared by Annotation Reviewer and analysis code.

The module distinguishes five final metric model classes:
``uniform``, ``projective_1d``, ``local_field``, ``affine`` and
``homography``.  User-drawn calibration lines may exist without any length;
those lines can still participate in explicit real-angle constraints.  Image
angles are never treated as real-plane angles unless the user records such a
constraint.

Lengths and angles come from observations. A complete directional ruler can
also support a conditional plane using a declared transverse scale at the first
tick. Historical models remain separately reproducible.
"""

import copy
import hashlib
import json
import math
from typing import Any, Iterable, Sequence

import numpy as np

DISPLAY_DECIMALS = 3
MODEL_TYPES = ("uniform", "projective_1d", "local_field", "affine", "homography")
LINE_FIT_TYPES = ("uniform_1d", "projective_1d")
DEFAULT_SPACE = "source"
VALID_SPACES = {"source", "camera_canvas"}

# Numerical/model-selection tolerances.  These are intentionally strict enough
# that a user-entered scale variation is not silently collapsed to uniform.
UNIFORM_REL_TOL = 1.0e-4
RANK_REL_TOL = 1.0e-7
FIT_LENGTH_REL_TOL = 0.01
FIT_ANGLE_DEG_TOL = 0.5
HOMOGRAPHY_IMPROVEMENT_RATIO = 0.80
LM_MAX_ITER = 80
_INPUT_TO_SCALE = "input_to_scale_px"
UNIFORM_SCALE = 'uniform-v2'
PLANAR_SCALE = 'plane-v2'
RULER_PLANE = 'restricted-ruler-v2'
FIXED_LOCAL_FIELD = 'fixed-local-field-v2'
RULER_LINE = 'ruler-line-v2'
SCALE_EVIDENCE = 'scale-evidence-v2'
FIT_RESULT_VERSION = 'scale-fit-result-v1'
HISTORICAL_DIRECTIONAL_MODELS = {'projective_1d', 'ruler_1d', 'scale_evidence'}
ANALYSIS_CROSS_AXIS = 'analysis_compatibility_default_equal_cross_axis'  # historical source tag
UPGRADE_CROSS_AXIS = 'upgrade_default_equal_cross_axis'
CONFIRMED_CROSS_AXIS = 'user_confirmed_equal_cross_axis'
MEASURED_CROSS_AXIS = 'measured_cross_axis'
SCALE_REVIEW_VERSIONS = {UNIFORM_SCALE, FIXED_LOCAL_FIELD, RULER_LINE, SCALE_EVIDENCE, PLANAR_SCALE, RULER_PLANE}


class _DerivedCalibration(dict):
    """A normalized in-memory calibration. Serialized mappings are always validated."""


def _finite_float(value: Any, default: float = math.nan) -> float:
    try:
        out = float(value)
    except (TypeError, ValueError):
        return default
    return out if math.isfinite(out) else default


def _trapezoid(y: Any, x: Any, *, axis: int = -1) -> Any:
    """NumPy 1.x/2.x compatible trapezoidal integration."""
    integrate = getattr(np, "trapezoid", None)
    if integrate is None:
        integrate = getattr(np, "trapz")
    return integrate(y, x=x, axis=axis)


def compact_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=True, separators=(",", ":"))


def _copy_jsonable(value: Any) -> Any:
    return json.loads(json.dumps(value))


def _point(raw: Any) -> list[float] | None:
    try:
        x, y = raw[:2]
    except Exception:
        return None
    xf, yf = _finite_float(x), _finite_float(y)
    if not (math.isfinite(xf) and math.isfinite(yf)):
        return None
    return [float(xf), float(yf)]


def _straighten_line_points(points: Sequence[Sequence[float]]) -> list[list[float]]:
    """Project all intermediate control points onto the endpoint-defined straight line.

    A calibration line is semantically one physical straight ruler/radius.  Middle
    points are tick/control positions on that same line, never polyline vertices.
    Keeping them exactly collinear prevents one slightly misplaced middle click from
    creating artificial 2-D directions and falsely increasing affine/homography
    constraint rank.
    """
    pts = np.asarray(points, dtype=float)
    if pts.ndim != 2 or pts.shape[0] < 2 or pts.shape[1] < 2:
        return [[float(v[0]), float(v[1])] for v in points]
    a = pts[0, :2].copy()
    b = pts[-1, :2].copy()
    d = b - a
    denom = float(np.dot(d, d))
    if denom <= 1e-12:
        return [[float(v[0]), float(v[1])] for v in pts[:, :2]]
    if len(pts) == 2:
        return [[float(a[0]), float(a[1])], [float(b[0]), float(b[1])]]
    raw_t = np.asarray([float(np.dot(pt[:2] - a, d) / denom) for pt in pts], dtype=float)
    raw_t[0], raw_t[-1] = 0.0, 1.0
    # Preserve point order and keep every middle point strictly between its
    # neighbors.  Normal user edits are already ordered; this is primarily a
    # defensive cleanup for legacy/non-collinear saved data.
    eps = min(1e-5, 0.1 / max(2, len(pts)))
    t = raw_t.copy()
    for i in range(1, len(t) - 1):
        lo = t[i - 1] + eps
        hi = 1.0 - eps * (len(t) - 1 - i)
        t[i] = min(max(float(t[i]), lo), hi)
    for i in range(len(t) - 2, 0, -1):
        hi = t[i + 1] - eps
        lo = eps * i
        t[i] = min(max(float(t[i]), lo), hi)
    out = [a + float(tv) * d for tv in t]
    return [[float(v[0]), float(v[1])] for v in out]


def _normalize_length_records(raw: Any, point_count: int) -> list[dict[str, float | int]]:
    """Normalize sparse segment-length records.

    New canonical form is ``[{"segment": i, "cm": value}, ...]``.  Legacy
    dense ``segments_cm=[...]`` is accepted and converted.
    """
    max_seg = max(0, int(point_count) - 1)
    result: dict[int, float] = {}
    if raw is None:
        return []
    if isinstance(raw, dict):
        raw = [raw]
    if isinstance(raw, (list, tuple)):
        # New sparse object form.
        if any(isinstance(item, dict) for item in raw):
            for item in raw:
                if not isinstance(item, dict):
                    continue
                idx = int(_finite_float(item.get("segment"), -1))
                cm = _finite_float(item.get("cm"))
                if 0 <= idx < max_seg and math.isfinite(cm) and cm > 0:
                    result[idx] = float(cm)
        else:
            # Legacy dense list.
            for idx, value in enumerate(raw[:max_seg]):
                cm = _finite_float(value)
                if math.isfinite(cm) and cm > 0:
                    result[idx] = float(cm)
    return [{"segment": int(idx), "cm": float(result[idx])} for idx in sorted(result)]


def _length_map(line: dict[str, Any]) -> dict[int, float]:
    return {
        int(item["segment"]): float(item["cm"])
        for item in list(line.get("lengths_cm", []) or [])
        if isinstance(item, dict)
        and 0 <= int(_finite_float(item.get("segment"), -1)) < max(0, len(line.get("points", [])) - 1)
        and math.isfinite(_finite_float(item.get("cm")))
        and _finite_float(item.get("cm")) > 0
    }


def _missing_ticks(line, points):
    lengths = line.get('lengths_cm')
    if lengths is None:
        lengths = line.get('segments_cm', line.get('segment_cm'))
    entries = [lengths] if isinstance(lengths, dict) else lengths if isinstance(lengths, (tuple, list)) else []
    count = max(2, len(line.get('raw_observations') or ()))
    if entries and line.get('role') != 'direction_only':
        last_segment = max(int(_finite_float(value.get('segment'), -1)) if isinstance(value, dict) else index
                           for index, value in enumerate(entries))
        count = max(count, last_segment + 2)
    missing = set(line.get('missing_ruler_points') or ())
    missing.update(i for i, point in enumerate(points) if point is None)
    if len(points) < count:
        missing.add(len(points))
    return sorted(missing)


def normalize_line(line: Any, *, fallback_id: str | None = None) -> dict[str, Any] | None:
    if not isinstance(line, dict):
        return None
    raw_points = [_point(raw) for raw in line.get('points', ()) or ()]
    points = [point for point in raw_points if point is not None]
    if len(points) < 2:
        return None
    saved_clicks = line.get('raw_click_points')
    if isinstance(saved_clicks, (list, tuple)):
        if len(saved_clicks) == len(raw_points):
            saved_clicks = [click for click, point in zip(saved_clicks, raw_points) if point is not None]
        if len(saved_clicks) == len(points):
            points_before_projection = [(_point(click) or point) for click, point in zip(saved_clicks, points)]
        else:
            points_before_projection = points
    else:
        points_before_projection = points
    points = _straighten_line_points(points)
    line_id = str(line.get("id", fallback_id or "") or fallback_id or "").strip()
    if not line_id:
        line_id = "L1"
    raw_lengths = line.get("lengths_cm")
    if raw_lengths is None:
        raw_lengths = line.get("segments_cm", line.get("segment_cm"))
    lengths = _normalize_length_records(raw_lengths, len(points))
    # Legacy total length: distribute only when every segment was implicitly
    # intended to be known.  New lines never use length_cm as a default.
    if raw_lengths is None and not lengths and "length_cm" in line:
        total = _finite_float(line.get("length_cm"))
        if math.isfinite(total) and total > 0:
            pix = [
                math.hypot(points[i + 1][0] - points[i][0], points[i + 1][1] - points[i][1])
                for i in range(len(points) - 1)
            ]
            denom = sum(pix)
            if denom > 1e-12:
                lengths = [
                    {"segment": i, "cm": float(total * length / denom)}
                    for i, length in enumerate(pix)
                ]
    out = {k: copy.deepcopy(v) for k, v in line.items() if k not in {
        'id', 'points', 'raw_click_points', 'lengths_cm', 'segments_cm', 'segment_cm', 'length_cm', 'fit',
        'raw_observations', 'reference_frame', 'placement_frame',
    }}
    out.update(id=line_id, points=points)
    if not np.allclose(points_before_projection, points, atol=1e-10, rtol=0.):
        out['raw_click_points'] = points_before_projection
    # Preserve the intent of an old explicitly supplied but invalid interval
    # across normalization, so a later angle reference cannot reclassify it.
    if not lengths and out.get('role') is None and any(
            k in line and line[k] is not None and
            not (isinstance(line[k], (list, tuple)) and len(line[k]) == 0)
            for k in ('length_cm', 'lengths_cm', 'segments_cm', 'segment_cm')):
        out['role'] = 'metric_ruler'
    if lengths:
        out["lengths_cm"] = lengths
        if raw_lengths is None and len(points) > 2:
            # A historical total is not evidence of individual intervals.
            out['legacy_total_length_only_cm'] = float(line['length_cm'])
    missing = _missing_ticks(line, raw_points)
    if missing:
        out['missing_ruler_points'] = missing
    for key in ("reference_frame", "placement_frame"):
        frame = line.get(key)
        if type(frame) is int and frame > 0:
            out[key] = frame
    observed = line.get('raw_observations')
    if isinstance(observed, list) and len(observed) == len(raw_points):
        entries = []
        for canonical, raw in zip(raw_points, observed):
            if canonical is None:
                continue
            src = _point(raw.get('source_px')) if isinstance(raw, dict) else None
            frame = raw.get('frame') if isinstance(raw, dict) else None
            entries.append(dict(raw, source_px=src, frame=frame) if src is not None and type(frame) is int and frame > 0 else None)
        if any(entry is not None for entry in entries):
            out['raw_observations'] = entries
    return out


def normalize_constraint(value: Any) -> dict[str, Any] | None:
    if not isinstance(value, dict):
        return None
    kind = str(value.get("type", "") or "").strip().lower()
    if kind != "angle":
        return None
    line_a = str(value.get("line_a", "") or "").strip()
    line_b = str(value.get("line_b", "") or "").strip()
    deg = _finite_float(value.get("deg"))
    if not line_a or not line_b or line_a == line_b or not math.isfinite(deg) or not (0.0 < deg < 180.0):
        return None
    dir_a = 1 if int(_finite_float(value.get("dir_a"), 1)) >= 0 else -1
    dir_b = 1 if int(_finite_float(value.get("dir_b"), 1)) >= 0 else -1
    # Canonicalize the equivalent ray pair so the first line always uses its
    # stored positive direction.  Flipping both rays preserves the same angle.
    if dir_a < 0:
        dir_a = 1
        dir_b = -dir_b
    return {
        "type": "angle",
        "line_a": line_a,
        "dir_a": int(dir_a),
        "line_b": line_b,
        "dir_b": int(dir_b),
        "deg": float(deg),
    }


def normalize_lines(lines: Iterable[Any] | None) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    used: set[str] = set()
    for idx, raw in enumerate(list(lines or []), start=1):
        line = normalize_line(raw, fallback_id=f"L{idx}")
        if line is None:
            continue
        base = str(line["id"])
        candidate = base
        suffix = 2
        while candidate in used:
            candidate = f"{base}_{suffix}"
            suffix += 1
        line["id"] = candidate
        used.add(candidate)
        out.append(line)
    return out


def line_length_observations(lines: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    obs: list[dict[str, Any]] = []
    for line in lines:
        if line.get("role") == "direction_only":
            continue
        points = list(line.get("points", []) or [])
        for item in list(line.get("lengths_cm", []) or []):
            if not isinstance(item, dict):
                continue
            idx = int(_finite_float(item.get("segment"), -1))
            cm = _finite_float(item.get("cm"))
            if not (0 <= idx < len(points) - 1 and math.isfinite(cm) and cm > 0):
                continue
            p0 = np.asarray(points[idx], dtype=float)
            p1 = np.asarray(points[idx + 1], dtype=float)
            pix = float(np.linalg.norm(p1 - p0))
            if pix <= 1e-12:
                continue
            obs.append({
                "line_id": str(line["id"]),
                "segment": int(idx),
                "p0": p0,
                "p1": p1,
                "delta": p1 - p0,
                "pixel_length": pix,
                "cm": float(cm),
                "px_per_cm": float(pix / cm),
            })
    return obs


def line_direction(line: dict[str, Any], direction: int = 1) -> np.ndarray | None:
    points = np.asarray(line.get("points", []), dtype=float)
    if points.ndim != 2 or len(points) < 2:
        return None
    vec = points[-1] - points[0]
    norm = float(np.linalg.norm(vec))
    if norm <= 1e-12:
        return None
    return vec / norm * (1.0 if int(direction) >= 0 else -1.0)


def _contiguous_known_runs(line: dict[str, Any]) -> list[tuple[int, int]]:
    """Return point-index runs [start,end] whose intervening segments are known."""
    n = len(line.get("points", []))
    if n < 2:
        return []
    known = set(_length_map(line))
    runs: list[tuple[int, int]] = []
    i = 0
    while i < n - 1:
        if i not in known:
            i += 1
            continue
        start = i
        while i < n - 1 and i in known:
            i += 1
        runs.append((start, i))
    return runs


def _fit_line_run(line: dict[str, Any], start_point: int, end_point: int) -> dict[str, Any] | None:
    points_all = np.asarray(line.get("points", []), dtype=float)
    lengths = _length_map(line)
    if not (0 <= start_point < end_point < len(points_all)):
        return None
    points = points_all[start_point : end_point + 1]
    seg_cm = [lengths[i] for i in range(start_point, end_point)]
    if not seg_cm or any(not math.isfinite(v) or v <= 0 for v in seg_cm):
        return None
    real_cm = np.concatenate([[0.0], np.cumsum(np.asarray(seg_cm, dtype=float))])
    direction = points[-1] - points[0]
    norm = float(np.linalg.norm(direction))
    if norm <= 1e-12 or real_cm[-1] <= 0:
        return None
    unit = direction / norm
    u = (points - points[0]) @ unit
    # Keep run orientation from point order.
    if u[-1] < u[0]:
        unit = -unit
        u = (points - points[0]) @ unit
    model = "uniform_1d"
    a = float((u[-1] - u[0]) / real_cm[-1])
    b = float(u[0])
    c = 0.0
    if len(points) >= 3:
        design = np.column_stack([real_cm, np.ones(len(real_cm)), -u * real_cm])
        try:
            coeff, _, rank, _ = np.linalg.lstsq(design, u, rcond=None)
            aa, bb, cc = [float(v) for v in coeff]
            denom = cc * real_cm + 1.0
            determinant = aa - bb * cc
            if int(rank) >= 3 and np.isfinite(coeff).all() and abs(determinant) > 1e-12 and np.all(np.abs(denom) > 1e-9):
                a, b, c = aa, bb, cc
                if abs(c) > 1e-10:
                    model = "projective_1d"
        except Exception:
            pass
    return {
        "type": model,
        "line_id": str(line["id"]),
        "start_point": int(start_point),
        "end_point": int(end_point),
        "origin_px": [float(points[0, 0]), float(points[0, 1])],
        "unit_px": [float(unit[0]), float(unit[1])],
        "coeff": [float(a), float(b), float(c)],
        "length_cm": float(real_cm[-1]),
        "point_indices": list(range(start_point, end_point + 1)),
    }


def line_metric_fits(line: dict[str, Any]) -> list[dict[str, Any]]:
    if line.get('role') == 'direction_only':
        return []
    return [fit for run in _contiguous_known_runs(line) if (fit := _fit_line_run(line, *run)) is not None]


def fit_bar(bar: Any) -> dict[str, Any] | None:
    """Backward-compatible single-line fit used by existing render code.

    Returns the longest contiguous metric run.  Angle-only lines therefore
    return ``None`` here but are preserved by ``normalize_line``/serialization.
    """
    line = normalize_line(bar)
    if line is None:
        return None
    fits = line_metric_fits(line)
    if not fits:
        return None
    fit = max(fits, key=lambda f: int(f["end_point"]) - int(f["start_point"]))
    out = {**line, **fit}
    # Legacy dense ``segments_cm`` for old overlay code only when the chosen run
    # covers the whole line; canonical serialization never writes it.
    lm = _length_map(line)
    if len(lm) == len(line["points"]) - 1:
        out["segments_cm"] = [lm[i] for i in range(len(line["points"]) - 1)]
    scales = sample_bar_scales(out, 65)
    if scales.size:
        out["mean_px_per_cm"] = float(np.mean(scales))
        out["range_px_per_cm"] = [float(np.min(scales)), float(np.max(scales))]
    out["model"] = "projective_1d" if out["type"] == "projective_1d" else "linear_1d"
    return out


def bar_u_at_cm(fitted_bar: dict[str, Any], distance_cm: Any) -> float:
    a, b, c = [float(v) for v in fitted_bar.get("coeff", [math.nan] * 3)]
    r = _finite_float(distance_cm)
    denom = c * r + 1.0
    if not math.isfinite(r) or abs(denom) <= 1e-12:
        return math.nan
    return float((a * r + b) / denom)


def bar_cm_at_u(fitted_bar: dict[str, Any], u: Any) -> float:
    a, b, c = [float(v) for v in fitted_bar.get("coeff", [math.nan] * 3)]
    uf = _finite_float(u)
    denom = uf * c - a
    if not math.isfinite(uf) or abs(denom) <= 1e-12:
        return math.nan
    return float((b - uf) / denom)


def bar_scale_at_cm(fitted_bar: dict[str, Any], distance_cm: Any) -> float:
    a, b, c = [float(v) for v in fitted_bar.get("coeff", [math.nan] * 3)]
    r = _finite_float(distance_cm)
    denom = c * r + 1.0
    if not math.isfinite(r) or abs(denom) <= 1e-12:
        return math.nan
    value = abs((a - b * c) / (denom * denom))
    return float(value) if math.isfinite(value) and value > 0 else math.nan


def bar_point_at_cm(fitted_bar: dict[str, Any], distance_cm: Any) -> tuple[float, float] | None:
    u = bar_u_at_cm(fitted_bar, distance_cm)
    if not math.isfinite(u):
        return None
    ox, oy = [float(v) for v in fitted_bar["origin_px"]]
    ux, uy = [float(v) for v in fitted_bar["unit_px"]]
    return float(ox + ux * u), float(oy + uy * u)


def sample_bar_scales(fitted_bar: dict[str, Any], count: int = 65) -> np.ndarray:
    length = _finite_float(fitted_bar.get("length_cm"), 0.0)
    if length <= 0:
        return np.empty(0, dtype=float)
    values = np.asarray([
        bar_scale_at_cm(fitted_bar, r)
        for r in np.linspace(0.0, length, max(2, int(count)))
    ], dtype=float)
    return values[np.isfinite(values) & (values > 0)]


def bar_local_scale_at_pixel(fitted_bar: dict[str, Any], x: Any, y: Any, *, clamp: bool = True) -> float:
    xf, yf = _finite_float(x), _finite_float(y)
    if not (math.isfinite(xf) and math.isfinite(yf)):
        return math.nan
    ox, oy = [float(v) for v in fitted_bar["origin_px"]]
    ux, uy = [float(v) for v in fitted_bar["unit_px"]]
    u = (xf - ox) * ux + (yf - oy) * uy
    r = bar_cm_at_u(fitted_bar, u)
    if not math.isfinite(r):
        return math.nan
    if clamp:
        r = min(max(0.0, r), float(fitted_bar.get("length_cm", 0.0)))
    return bar_scale_at_cm(fitted_bar, r)


def _projective_1d_basis(cal: dict[str, Any]) -> dict[str, Any] | None:
    """Return the neutral 2-D extension used for a single gradient line.

    The entered line fully determines scale variation along itself.  The
    unobserved cross-line direction is extended as an equal-distance strip:
    for a mostly vertical ruler, equal-depth strips are horizontal (parallel
    to the UI/Axis X direction); for a mostly horizontal ruler they are
    vertical.  This deliberately avoids letting a tiny visual tilt of the
    ruler rotate the scale field diagonally across the whole image.
    """
    if not isinstance(cal, dict) or calibration_type(cal) != "projective_1d":
        return None
    fits = _metric_line_fits(cal)
    if not fits:
        return None
    projective = [fit for fit in fits if fit.get("type") == "projective_1d"]
    fit = max(projective or fits, key=lambda f: float(f.get("length_cm", 0.0)))
    u = np.asarray(fit.get("unit_px", [math.nan, math.nan]), dtype=float)
    if u.shape != (2,) or not np.isfinite(u).all() or float(np.linalg.norm(u)) <= 1e-12:
        return None
    u = u / float(np.linalg.norm(u))
    # Cross-strip direction is locked to the closest screen/Axis axis.  This
    # makes a near-vertical ruler produce horizontal metric rows rather than a
    # diagonally drifting field.
    if abs(float(u[1])) >= abs(float(u[0])):
        cross = np.asarray([1.0, 0.0], dtype=float)
        cross_is_x = True
    else:
        cross = np.asarray([0.0, 1.0], dtype=float)
        cross_is_x = False
    B = np.column_stack([u, cross])
    det = float(np.linalg.det(B))
    if abs(det) <= 1e-9:
        return None
    return {"fit": fit, "u": u, "cross": cross, "inv_basis": np.linalg.inv(B), "cross_is_x": cross_is_x}


def _projective_1d_explains_lengths(
    lines: Sequence[dict[str, Any]],
    lengths: Sequence[dict[str, Any]],
    *,
    coordinate_space: str,
) -> bool:
    """Whether the neutral extension of existing 1-D evidence explains all lengths."""
    candidate = _DerivedCalibration({
        "type": "projective_1d",
        "space": str(coordinate_space or DEFAULT_SPACE),
        "lines": list(lines),
    })
    if _projective_1d_basis(candidate) is None:
        return False
    for obs in lengths:
        points = np.asarray([obs["p0"], obs["p1"]], dtype=float)
        mapped = _projective_1d_pixel_to_metric(
            candidate,
            points[:, 0],
            points[:, 1],
            origin_px=(0.0, 0.0),
        )
        if mapped is None:
            return False
        metric = np.column_stack(mapped)
        predicted = float(np.linalg.norm(metric[1] - metric[0]))
        expected = float(obs["cm"])
        if not math.isfinite(predicted) or abs(predicted - expected) / max(expected, 1.0e-12) > FIT_LENGTH_REL_TOL:
            return False
    return True


def _projective_1d_qv(frame: dict[str, Any], x: Any, y: Any) -> tuple[np.ndarray, np.ndarray]:
    xx, yy = np.broadcast_arrays(np.asarray(x, dtype=float), np.asarray(y, dtype=float))
    origin = np.asarray(frame["fit"]["origin_px"], dtype=float)
    dx = xx - origin[0]
    dy = yy - origin[1]
    inv = np.asarray(frame["inv_basis"], dtype=float)
    q = inv[0, 0] * dx + inv[0, 1] * dy
    v = inv[1, 0] * dx + inv[1, 1] * dy
    return q, v


def _projective_1d_scale_for_q(frame: dict[str, Any], q: np.ndarray) -> np.ndarray:
    fit = frame["fit"]
    a, b, c = [float(v) for v in fit["coeff"]]
    den = q * c - a
    r = np.divide(b - q, den, out=np.full(q.shape, np.nan, dtype=float), where=np.abs(den) > 1e-12)
    r = np.clip(r, 0.0, float(fit["length_cm"]))
    den2 = c * r + 1.0
    scale = np.divide(abs(a - b * c), den2 * den2, out=np.full(r.shape, np.nan), where=np.abs(den2) > 1e-12)
    scale[~np.isfinite(scale) | (scale <= 0)] = np.nan
    return scale


def _projective_1d_pixel_to_metric(
    cal: dict[str, Any],
    x: Any,
    y: Any,
    *,
    origin_px: tuple[float, float],
) -> tuple[np.ndarray, np.ndarray] | None:
    frame = _projective_1d_basis(cal)
    if frame is None:
        return None
    q, v = _projective_1d_qv(frame, x, y)
    q0, v0 = _projective_1d_qv(frame, np.asarray(origin_px[0]), np.asarray(origin_px[1]))
    fit = frame["fit"]
    # Convert q (image coordinate along the ruler basis) to entered real cm.
    a, b, c = [float(z) for z in fit["coeff"]]
    def q_to_r(qv: np.ndarray) -> np.ndarray:
        den = qv * c - a
        return np.divide(b - qv, den, out=np.full(np.asarray(qv).shape, np.nan), where=np.abs(den) > 1e-12)
    r = q_to_r(q)
    r0 = q_to_r(np.asarray(q0))
    scale = _projective_1d_scale_for_q(frame, q)
    scale0 = _projective_1d_scale_for_q(frame, np.asarray(q0))
    cross_raw = np.divide(v, scale, out=np.full(np.broadcast(q, v).shape, np.nan), where=np.isfinite(scale) & (scale > 0))
    cross0 = np.divide(v0, scale0, out=np.full(np.broadcast(np.asarray(v0), np.asarray(scale0)).shape, np.nan), where=np.isfinite(scale0) & (scale0 > 0))
    cross_cm = cross_raw - cross0
    along_cm = r - r0
    if bool(frame["cross_is_x"]):
        return cross_cm, along_cm
    return along_cm, cross_cm


def _projective_1d_metric_to_pixel(
    cal: dict[str, Any],
    x_cm: Any,
    y_cm: Any,
    *,
    origin_px: tuple[float, float],
) -> tuple[np.ndarray, np.ndarray] | None:
    frame = _projective_1d_basis(cal)
    if frame is None:
        return None
    fit = frame["fit"]
    q0, v0 = _projective_1d_qv(frame, np.asarray(origin_px[0]), np.asarray(origin_px[1]))
    r0 = bar_cm_at_u(fit, float(np.asarray(q0)))
    scale0 = float(np.asarray(_projective_1d_scale_for_q(frame, np.asarray(q0))))
    if not math.isfinite(r0) or not math.isfinite(scale0) or scale0 <= 0:
        return None
    cross0 = float(np.asarray(v0)) / scale0
    xc, yc = np.broadcast_arrays(np.asarray(x_cm, dtype=float), np.asarray(y_cm, dtype=float))
    if bool(frame["cross_is_x"]):
        cross_cm, along_cm = xc, yc
    else:
        along_cm, cross_cm = xc, yc
    r = r0 + along_cm
    a, b, c = [float(z) for z in fit["coeff"]]
    den = c * r + 1.0
    q = np.divide(a * r + b, den, out=np.full(r.shape, np.nan), where=np.abs(den) > 1e-12)
    # Use the same bounded cross-scale as the forward mapping beyond the ruler.
    scale = _projective_1d_scale_for_q(frame, q)
    v = (cross_cm + cross0) * scale
    origin = np.asarray(fit["origin_px"], dtype=float)
    u = np.asarray(frame["u"], dtype=float)
    cross = np.asarray(frame["cross"], dtype=float)
    px = origin[0] + q * u[0] + v * cross[0]
    py = origin[1] + q * u[1] + v * cross[1]
    return px, py


def bar_perpendicular_distance_px(fitted_bar: dict[str, Any], x: float, y: float) -> float:
    pts = np.asarray(fitted_bar.get("points", []), dtype=float)
    if pts.ndim != 2 or len(pts) < 2:
        return math.inf
    p = np.array([float(x), float(y)], dtype=float)
    best = math.inf
    for a, b in zip(pts[:-1], pts[1:]):
        ab = b - a
        denom = float(np.dot(ab, ab))
        if denom <= 1e-12:
            d = float(np.linalg.norm(p - a))
        else:
            t = min(1.0, max(0.0, float(np.dot(p - a, ab) / denom)))
            d = float(np.linalg.norm(p - (a + t * ab)))
        best = min(best, d)
    return best


def _effectively_uniform(values: np.ndarray, rel_tol: float = UNIFORM_REL_TOL) -> bool:
    values = np.asarray(values, dtype=float)
    values = values[np.isfinite(values) & (values > 0)]
    if values.size <= 1:
        return True
    mean = float(np.mean(values))
    return float(np.max(values) - np.min(values)) <= max(5e-4, abs(mean) * float(rel_tol))


def _line_lookup(lines: Sequence[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {str(line["id"]): line for line in lines}


def _matrix_from_params(params: np.ndarray, model: str) -> np.ndarray:
    p = np.asarray(params, dtype=float)
    if model == "affine":
        if p.size != 3:
            raise ValueError("affine requires 3 metric parameters")
        a = math.exp(float(p[0]))
        b = float(p[1])
        c = math.exp(float(p[2]))
        return np.asarray([[a, b, 0.0], [0.0, c, 0.0], [0.0, 0.0, 1.0]], dtype=float)
    if model == "homography":
        if p.size != 5:
            raise ValueError("homography requires 5 metric parameters")
        a = math.exp(float(p[0]))
        b = float(p[1])
        c = math.exp(float(p[2]))
        qx, qy = float(p[3]), float(p[4])
        return np.asarray([[a, b, 0.0], [0.0, c, 0.0], [qx, qy, 1.0]], dtype=float)
    raise ValueError(model)



def _params_from_matrix(H: np.ndarray, model: str) -> np.ndarray | None:
    """Recover the canonical optimizer parameters from a stored matrix."""
    h = np.asarray(H, dtype=float)
    if h.shape != (3, 3) or not np.isfinite(h).all():
        return None
    scale = float(h[2, 2])
    if abs(scale) <= 1e-15:
        return None
    h = h / scale
    a = float(h[0, 0])
    c = float(h[1, 1])
    if a <= 0 or c <= 0:
        return None
    base = [math.log(a), float(h[0, 1]), math.log(c)]
    if model == "affine":
        return np.asarray(base, dtype=float)
    if model == "homography":
        return np.asarray(base + [float(h[2, 0]), float(h[2, 1])], dtype=float)
    return None

def _apply_matrix(H: np.ndarray, points: np.ndarray) -> np.ndarray:
    pts = np.asarray(points, dtype=float)
    flat = pts.reshape(-1, 2)
    hom = np.column_stack([flat, np.ones(len(flat), dtype=float)])
    out = hom @ np.asarray(H, dtype=float).T
    denom = out[:, 2]
    xy = np.full((len(flat), 2), np.nan, dtype=float)
    good = np.isfinite(denom) & (np.abs(denom) > 1e-12)
    xy[good] = out[good, :2] / denom[good, None]
    return xy.reshape(pts.shape)


def _residual_vector(params: np.ndarray, model: str, lengths: list[dict[str, Any]], constraints: list[dict[str, Any]], lines: Sequence[dict[str, Any]]) -> np.ndarray:
    H = _matrix_from_params(params, model)
    residuals: list[float] = []
    # Normalize lengths by their stated size so one 100-cm segment does not
    # numerically dominate many 5-cm segments.
    for obs in lengths:
        mapped = _apply_matrix(H, np.vstack([obs["p0"], obs["p1"]]))
        if not np.isfinite(mapped).all():
            residuals.append(1e6)
            continue
        pred = float(np.linalg.norm(mapped[1] - mapped[0]))
        residuals.append((pred - float(obs["cm"])) / max(float(obs["cm"]), 1e-9))
    lookup = _line_lookup(lines)
    for con in constraints:
        if con.get("type") != "angle":
            continue
        la, lb = lookup.get(str(con.get("line_a"))), lookup.get(str(con.get("line_b")))
        if la is None or lb is None:
            continue
        da = line_direction(la, int(con.get("dir_a", 1)))
        db = line_direction(lb, int(con.get("dir_b", 1)))
        if da is None or db is None:
            continue
        # Transform local line directions using two nearby image points so the
        # projective Jacobian is naturally evaluated at each line midpoint.
        def mapped_dir(line: dict[str, Any], d: np.ndarray) -> np.ndarray | None:
            pts = np.asarray(line["points"], dtype=float)
            base = np.mean(pts, axis=0)
            mapped = _apply_matrix(H, np.vstack([base, base + d]))
            if not np.isfinite(mapped).all():
                return None
            v = mapped[1] - mapped[0]
            n = float(np.linalg.norm(v))
            return v / n if n > 1e-12 else None
        va, vb = mapped_dir(la, da), mapped_dir(lb, db)
        if va is None or vb is None:
            residuals.append(1e6)
            continue
        cosv = float(np.clip(np.dot(va, vb), -1.0, 1.0))
        pred_deg = math.degrees(math.acos(cosv))
        residuals.append((pred_deg - float(con["deg"])) / 45.0)
    return np.asarray(residuals, dtype=float)


def _finite_difference_jacobian(params: np.ndarray, model: str, lengths: list[dict[str, Any]], constraints: list[dict[str, Any]], lines: Sequence[dict[str, Any]]) -> np.ndarray:
    p = np.asarray(params, dtype=float)
    base = _residual_vector(p, model, lengths, constraints, lines)
    if base.size == 0:
        return np.empty((0, p.size), dtype=float)
    J = np.zeros((base.size, p.size), dtype=float)
    for j in range(p.size):
        step = 1e-6 * max(1.0, abs(float(p[j])))
        pp = p.copy(); pp[j] += step
        pm = p.copy(); pm[j] -= step
        rp = _residual_vector(pp, model, lengths, constraints, lines)
        rm = _residual_vector(pm, model, lengths, constraints, lines)
        J[:, j] = (rp - rm) / (2.0 * step)
    return J


def _rank_condition(J: np.ndarray, n_params: int) -> tuple[int, float, list[float]]:
    if J.size == 0 or J.shape[0] == 0:
        return 0, math.inf, []
    try:
        s = np.linalg.svd(J, compute_uv=False)
    except Exception:
        return 0, math.inf, []
    if s.size == 0 or not np.isfinite(s).any():
        return 0, math.inf, []
    top = float(np.nanmax(s))
    tol = max(np.finfo(float).eps * max(J.shape) * top, RANK_REL_TOL * top)
    rank = int(np.sum(s > tol))
    positive = s[s > tol]
    condition = float(positive[0] / positive[-1]) if positive.size >= 2 else (1.0 if positive.size == 1 else math.inf)
    return min(rank, int(n_params)), condition, [float(v) for v in s]


def _initial_affine_params(lengths: list[dict[str, Any]]) -> np.ndarray:
    scales = np.asarray([obs["px_per_cm"] for obs in lengths], dtype=float)
    s = float(np.nanmedian(scales)) if scales.size and np.isfinite(scales).any() else 1.0
    cm_per_px = 1.0 / max(s, 1e-9)
    return np.asarray([math.log(cm_per_px), 0.0, math.log(cm_per_px)], dtype=float)


def _lm_fit(model: str, lengths: list[dict[str, Any]], constraints: list[dict[str, Any]], lines: Sequence[dict[str, Any]], initial: np.ndarray, *, weights=1.) -> dict[str, Any]:
    p = np.asarray(initial, dtype=float).copy()
    lam = 1e-3
    r = _residual_vector(p, model, lengths, constraints, lines) * weights
    best_cost = float(np.dot(r, r)) if r.size else math.inf
    converged = False
    for _ in range(LM_MAX_ITER):
        J = _finite_difference_jacobian(p, model, lengths, constraints, lines) * np.reshape(weights, (-1, 1))
        if J.size == 0:
            break
        A = J.T @ J + lam * np.eye(len(p))
        g = J.T @ r
        try:
            step = np.linalg.solve(A, -g)
        except np.linalg.LinAlgError:
            break
        if float(np.linalg.norm(step)) < 1e-10:
            converged = True
            break
        trial = p + step
        tr = _residual_vector(trial, model, lengths, constraints, lines) * weights
        cost = float(np.dot(tr, tr)) if tr.size else math.inf
        if math.isfinite(cost) and cost < best_cost:
            p, r, best_cost = trial, tr, cost
            lam = max(1e-9, lam * 0.35)
        else:
            lam = min(1e9, lam * 5.0)
    J = _finite_difference_jacobian(p, model, lengths, constraints, lines) * np.reshape(weights, (-1, 1))
    rank, condition, singular = _rank_condition(J, len(p))
    H = _matrix_from_params(p, model)
    return {
        "params": p,
        "matrix": H,
        "residuals": r,
        "cost": best_cost,
        "converged": converged,
        "rank": rank,
        "condition": condition,
        "singular_values": singular,
    }


def _constraint_fit_summary(H: np.ndarray, lengths: list[dict[str, Any]], constraints: list[dict[str, Any]], lines: Sequence[dict[str, Any]]) -> dict[str, Any]:
    length_errors: list[float] = []
    length_rel: list[float] = []
    length_residuals, angle_residuals = [], []
    for obs in lengths:
        entry = dict(line=obs["line_id"], segment=obs["segment"], expected_cm=obs["cm"], predicted_cm=None)
        length_residuals.append(entry)
        mapped = _apply_matrix(H, np.vstack([obs["p0"], obs["p1"]]))
        if not np.isfinite(mapped).all():
            continue
        pred = float(np.linalg.norm(mapped[1] - mapped[0]))
        err = pred - float(obs["cm"])
        entry.update(predicted_cm=pred, error_cm=err, relative_error=err / float(obs["cm"]))
        length_errors.append(err)
        length_rel.append(err / max(float(obs["cm"]), 1e-9))
    angle_errors: list[float] = []
    lookup = _line_lookup(lines)
    for con in constraints:
        entry = dict(line_a=con["line_a"], line_b=con["line_b"], expected_deg=con["deg"], predicted_deg=None)
        angle_residuals.append(entry)
        la, lb = lookup.get(str(con.get("line_a"))), lookup.get(str(con.get("line_b")))
        if la is None or lb is None:
            continue
        da = line_direction(la, int(con.get("dir_a", 1))); db = line_direction(lb, int(con.get("dir_b", 1)))
        if da is None or db is None:
            continue
        def md(line: dict[str, Any], d: np.ndarray) -> np.ndarray | None:
            pts = np.asarray(line["points"], dtype=float); base = np.mean(pts, axis=0)
            mapped = _apply_matrix(H, np.vstack([base, base + d]))
            if not np.isfinite(mapped).all(): return None
            v = mapped[1] - mapped[0]; n = float(np.linalg.norm(v))
            return v / n if n > 1e-12 else None
        va, vb = md(la, da), md(lb, db)
        if va is None or vb is None: continue
        pred = math.degrees(math.acos(float(np.clip(np.dot(va, vb), -1.0, 1.0))))
        entry.update(predicted_deg=pred, error_deg=pred - float(con["deg"]))
        angle_errors.append(pred - float(con["deg"]))
    return {
        "length_residuals": length_residuals,
        "angle_residuals": angle_residuals,
        "invalid_count": len(lengths) + len(constraints) - len(length_errors) - len(angle_errors),
        "fit_rms_cm": float(math.sqrt(np.mean(np.square(length_errors)))) if length_errors else math.nan,
        "max_abs_length_error_cm": float(np.max(np.abs(length_errors))) if length_errors else math.nan,
        "mean_abs_length_rel_error": float(np.mean(np.abs(length_rel))) if length_rel else math.nan,
        "angle_rms_deg": float(math.sqrt(np.mean(np.square(angle_errors)))) if angle_errors else math.nan,
        "max_abs_angle_error_deg": float(np.max(np.abs(angle_errors))) if angle_errors else math.nan,
    }



def _cross_validate_matrix_lengths(
    model: str,
    lengths: list[dict[str, Any]],
    constraints: list[dict[str, Any]],
    lines: Sequence[dict[str, Any]],
    full_params: np.ndarray, *, weights=None, include_angles=False, support=None,
) -> dict[str, Any]:
    """Predict held-out evidence when the training constraints still define the model.

    This is UI/QC only.  It never changes the selected model or downstream
    scientific values.  A small cap keeps live Scale editing responsive.
    """
    required = 3 if model == "affine" else 5
    if len(lengths) + len(constraints) <= required:
        return {}
    count = len(lengths) + (len(constraints) if include_angles else 0)
    indices = sorted(set(np.linspace(0, count - 1, min(count, 12)).round().astype(int)))
    errors_pct: list[float] = []
    predictions = []
    angle_predictions = []
    invalid_holdouts = 0
    for holdout in indices:
        angle_index = holdout - len(lengths)
        is_angle = angle_index >= 0
        train = lengths if is_angle else [obs for i, obs in enumerate(lengths) if i != holdout]
        train_angles = [obs for i, obs in enumerate(constraints) if i != angle_index] if is_angle else constraints
        initial = np.asarray(full_params, dtype=float).copy()
        J0 = _finite_difference_jacobian(initial, model, train, train_angles, lines)
        rank0, _condition0, _ = _rank_condition(J0, required)
        if rank0 < required:
            continue
        train_weights = 1. if weights is None else np.delete(weights, holdout)
        fit = _lm_fit(model, train, train_angles, lines, initial, weights=train_weights)
        if fit is None or int(fit.get("rank", 0)) < required:
            continue
        matrix = np.asarray(fit['matrix'], dtype=float)
        if support is not None and not _same_projection_branch(matrix, support, (0., 0.)).all():
            invalid_holdouts += 1
            continue
        if is_angle:
            angle = _constraint_fit_summary(matrix, [], [constraints[angle_index]], lines)['angle_residuals'][0]
            if angle['predicted_deg'] is None:
                invalid_holdouts += 1
            else:
                angle_predictions.append(angle)
            continue
        obs = lengths[holdout]
        mapped = _apply_matrix(matrix, np.vstack([obs["p0"], obs["p1"]]))
        if not np.isfinite(mapped).all():
            invalid_holdouts += 1
            continue
        predicted = float(np.linalg.norm(mapped[1] - mapped[0]))
        actual = float(obs["cm"])
        if actual > 0 and math.isfinite(predicted):
            errors_pct.append(abs(predicted - actual) / actual * 100.0)
            predictions.append(dict(line=obs["line_id"], segment=obs["segment"], expected_cm=actual,
                                    predicted_cm=predicted, error_pct=errors_pct[-1]))
    report = {}
    if errors_pct:
        report.update(cv_length_error_pct=float(np.mean(errors_pct)), cv_max_length_error_pct=float(np.max(errors_pct)),
                      cv_n_holdouts=len(errors_pct), cv_length_predictions=predictions)
    if include_angles:
        report.update(cv_angle_predictions=angle_predictions, cv_invalid_holdouts=invalid_holdouts)
    return report


def _mapped_length_click_sigma(matrix, observation, click_sigma_px):
    """Propagate independent endpoint click noise through the fitted map (cm)."""
    points = np.asarray([observation['p0'], observation['p1']], dtype=float)
    mapped = _apply_matrix(matrix, points)
    vector = mapped[1] - mapped[0]
    distance = float(np.linalg.norm(vector))
    if not math.isfinite(distance) or distance <= 1e-12:
        return math.inf
    direction = vector / distance
    jacobians = [_matrix_jacobian_px_to_cm(matrix, *point) for point in points]
    if any(j is None for j in jacobians):
        return math.inf
    return float(click_sigma_px * math.sqrt(sum(np.square(direction @ j).sum() for j in jacobians)))


def _mapped_angle_click_sigma(matrix, constraint, lookup, click_sigma_px):
    """First-order angular uncertainty of two independently clicked line endpoints.

    A projective map preserves a line's direction along its image. The angle
    derivative of atan2 avoids the acos singularity at 0 and 180 degrees.
    This is an observation-noise model, not a confidence interval for H.
    """
    variance = 0.
    for key in ('line_a', 'line_b'):
        points = np.asarray(lookup[constraint[key]]['points'], dtype=float)[[0, -1]]
        mapped = _apply_matrix(matrix, points)
        vector = mapped[1] - mapped[0]
        norm2 = float(np.dot(vector, vector))
        if not math.isfinite(norm2) or norm2 <= 1e-20:
            return math.inf
        derivative = np.array([-vector[1], vector[0]]) / norm2
        for point in points:
            jacobian = _matrix_jacobian_px_to_cm(matrix, *point)
            if jacobian is None:
                return math.inf
            variance += float(np.square(derivative @ jacobian).sum())
    return math.degrees(click_sigma_px * math.sqrt(variance))


def _observation_review_limits(report, matrix, lengths, constraints, lines,
                               click_sigma_px, length_tol, angle_tol):
    """Use the stated tolerance floor OR propagated 3-sigma click error.

    The previous fitter included click noise in its objective but discarded it
    when applying a fixed angle cutoff. Keep tolerances as absolute review
    floors; do not multiply the user's length/angle tolerance by three.
    """
    lookup = _line_lookup(lines)
    reasons, normalized = [], []
    for row, obs in zip(report.get('length_residuals', []), lengths):
        sigma = _mapped_length_click_sigma(matrix, obs, click_sigma_px)
        limit = max(length_tol * obs['cm'], 3. * sigma)
        error = abs(row.get('error_cm', math.inf))
        ratio = error / limit if math.isfinite(limit) and limit > 0 else math.inf
        severity = 'error' if ratio > 1. else ('warning' if error > length_tol * obs['cm'] else 'ok')
        row.update(propagated_click_sigma_cm=sigma if math.isfinite(sigma) else None,
                   limit_cm=limit if math.isfinite(limit) else None, normalized_error=ratio if math.isfinite(ratio) else None,
                   severity=severity, suspect_rulers=[row['line']] if severity != 'ok' else [])
        normalized.append(ratio)
        if severity == 'error':
            reasons.append('maximum_length_residual')
    for row, con in zip(report.get('angle_residuals', []), constraints):
        sigma = _mapped_angle_click_sigma(matrix, con, lookup, click_sigma_px)
        limit = max(angle_tol, 3. * sigma)
        error = abs(row.get('error_deg', math.inf))
        ratio = error / limit if math.isfinite(limit) and limit > 0 else math.inf
        severity = 'error' if ratio > 1. else ('warning' if error > angle_tol else 'ok')
        row.update(propagated_click_sigma_deg=sigma if math.isfinite(sigma) else None,
                   limit_deg=limit if math.isfinite(limit) else None, normalized_error=ratio if math.isfinite(ratio) else None,
                   severity=severity, suspect_rulers=[row['line_a'], row['line_b']] if severity != 'ok' else [])
        normalized.append(ratio)
        if severity == 'error':
            reasons.append('maximum_angle_residual')
    report['residual_policy'] = 'tolerance_floor_or_propagated_3sigma_click_v1'
    worst = max(normalized, default=0.)
    report['max_normalized_error'] = worst if math.isfinite(worst) else None
    report['suspect_rulers'] = sorted({name for row in report.get('length_residuals', []) + report.get('angle_residuals', [])
                                      for name in row.get('suspect_rulers', [])})
    report['review_reasons'] = (['noise_tolerated_residual'] if any(
        row.get('severity') == 'warning' for row in report.get('length_residuals', []) + report.get('angle_residuals', [])) else [])
    return list(dict.fromkeys(reasons))


def _candidate_report(fit, rank, required, length_tol, angle_tol, *, check_convergence=False,
                      observation_context=None):
    reasons = []
    if rank < required:
        reasons.append('insufficient_rank')
    report = {"rank": rank, "required_rank": required, "rejection_reasons": reasons}
    if fit is None:
        return report
    for key in ("length_residuals", "angle_residuals", "invalid_count", "converged"):
        report[key] = fit[key]
    for key in ("condition", "fit_rms_cm", "max_abs_length_error_cm", "mean_abs_length_rel_error",
                "angle_rms_deg", "max_abs_angle_error_deg"):
        if math.isfinite(value := _finite_float(fit.get(key))):
            report[key] = value
    if fit["invalid_count"]:
        reasons.append('invalid_evidence_prediction')
    if observation_context is None:
        if report.get('mean_abs_length_rel_error', math.inf) > length_tol:
            reasons.append('mean_length_residual')
        if report.get('max_abs_angle_error_deg', 0.) > angle_tol:
            reasons.append('maximum_angle_residual')
    else:
        reasons.extend(_observation_review_limits(report, *observation_context,
                                                  length_tol, angle_tol))
    if check_convergence and not fit['converged']:
        reasons.append('solver_not_converged')
    return report

def _condition_label(condition: float, rank: int, required: int) -> str:
    if rank < required or not math.isfinite(condition):
        return "Degenerate"
    if condition <= 50:
        return "Good"
    if condition <= 500:
        return "Weak"
    if condition <= 5000:
        return "Poor"
    return "Degenerate"


def _line_fit_samples(lines: Sequence[dict[str, Any]]) -> np.ndarray:
    samples: list[np.ndarray] = []
    for line in lines:
        for fit in line_metric_fits(line):
            vals = sample_bar_scales(fit, 65)
            if vals.size:
                samples.append(vals)
        # Isolated known segments still contribute their constant local scale.
        for obs in line_length_observations([line]):
            samples.append(np.asarray([float(obs["px_per_cm"])], dtype=float))
    return np.concatenate(samples) if samples else np.empty(0, dtype=float)


def _matrix_jacobian_px_to_cm(H: np.ndarray, x: float, y: float) -> np.ndarray | None:
    h = np.asarray(H, dtype=float)
    den = h[2, 0] * x + h[2, 1] * y + h[2, 2]
    if not math.isfinite(float(den)) or abs(float(den)) <= 1e-12:
        return None
    nx = h[0, 0] * x + h[0, 1] * y + h[0, 2]
    ny = h[1, 0] * x + h[1, 1] * y + h[1, 2]
    d2 = den * den
    J = np.asarray([
        [(h[0, 0] * den - nx * h[2, 0]) / d2, (h[0, 1] * den - nx * h[2, 1]) / d2],
        [(h[1, 0] * den - ny * h[2, 0]) / d2, (h[1, 1] * den - ny * h[2, 1]) / d2],
    ], dtype=float)
    return J if np.isfinite(J).all() else None


def matrix_principal_px_per_cm(H: np.ndarray, x: float, y: float) -> tuple[float, float] | None:
    J = _matrix_jacobian_px_to_cm(H, float(x), float(y))
    if J is None:
        return None
    s = np.linalg.svd(J, compute_uv=False)  # cm / px
    if s.size < 2 or np.any(~np.isfinite(s)) or np.any(s <= 0):
        return None
    px_per_cm = 1.0 / s
    return float(np.min(px_per_cm)), float(np.max(px_per_cm))


def _supported_points(lines: Sequence[dict[str, Any]]) -> np.ndarray:
    pts = [p for line in lines for p in list(line.get("points", []) or [])]
    return np.asarray(pts, dtype=float) if pts else np.empty((0, 2), dtype=float)


def _matrix_scale_summary(H: np.ndarray, lines: Sequence[dict[str, Any]]) -> tuple[float, tuple[float, float]]:
    pts = _supported_points(lines)
    if pts.size == 0:
        pts = np.asarray([[0.0, 0.0]], dtype=float)
    # Sample the bounding box as well as exact control points.
    xmin, ymin = np.min(pts, axis=0); xmax, ymax = np.max(pts, axis=0)
    grid = np.asarray([[x, y] for x in np.linspace(xmin, xmax, 7) for y in np.linspace(ymin, ymax, 7)], dtype=float)
    samples = np.vstack([pts, grid])
    vals: list[float] = []
    for x, y in samples:
        pair = matrix_principal_px_per_cm(H, float(x), float(y))
        if pair:
            vals.extend(pair)
    arr = np.asarray(vals, dtype=float)
    arr = arr[np.isfinite(arr) & (arr > 0)]
    if not arr.size:
        return math.nan, (math.nan, math.nan)
    return float(np.mean(arr)), (float(np.min(arr)), float(np.max(arr)))


def _serialize_fit(fit: dict[str, Any]) -> dict[str, Any]:
    if fit.get("type") == "projective_1d":
        return {"type": "projective_1d", "coeff": [round(float(v), 12) for v in fit.get("coeff", [])]}
    scales = sample_bar_scales(fit, 3)
    scale = float(np.mean(scales)) if scales.size else math.nan
    return {"type": "uniform_1d", "scale_px_per_cm": round(scale, 12)} if math.isfinite(scale) and scale > 0 else {"type": "uniform_1d"}


def derive_calibration(
    bars: Iterable[Any] | None,
    fallback_scale_px_per_cm: Any = math.nan,
    *,
    coordinate_space: str = DEFAULT_SPACE,
    constraints: Iterable[Any] | None = None,
) -> float | dict[str, Any] | None:
    """Derive the simplest defensible metric model from entered information.

    ``bars`` is retained as a backward-compatible argument name; canonical
    serialized output uses ``lines``.
    """
    lines = normalize_lines(bars)
    valid_ids = {str(line["id"]) for line in lines}
    cons = [c for raw in list(constraints or []) if (c := normalize_constraint(raw)) is not None and c["line_a"] in valid_ids and c["line_b"] in valid_ids]
    fallback = _finite_float(fallback_scale_px_per_cm)
    lengths = line_length_observations(lines)

    # No metric length: preserve geometry/angle evidence if present, but there
    # is no absolute scale unless a fallback scalar already exists.
    if not lengths:
        if not lines and not cons:
            return float(fallback) if math.isfinite(fallback) and fallback > 0 else None
        out: dict[str, Any] = _DerivedCalibration({
            "type": "local_field",
            "space": str(coordinate_space or DEFAULT_SPACE),
            "lines": lines,
        })
        if cons:
            out["constraints"] = cons
        if math.isfinite(fallback) and fallback > 0:
            out["mean"] = float(fallback)
            out["range"] = [float(fallback), float(fallback)]
        out["diagnostics"] = calibration_diagnostics_from_parts(lines, cons, lengths, selected_type="local_field")
        return out

    px_scales = np.asarray([obs["px_per_cm"] for obs in lengths], dtype=float)
    mean_simple = float(np.mean(px_scales))

    # 1-D evidence summary.
    metric_lines = [line for line in lines if _length_map(line)]
    full_fits = [(line, line_metric_fits(line)) for line in metric_lines]
    any_projective_1d = any(any(fit.get("type") == "projective_1d" for fit in fits) for _, fits in full_fits)

    def fit_acceptable(fit: dict[str, Any] | None, required: int) -> bool:
        if fit is None or fit["invalid_count"] or int(fit.get("rank", 0)) < required:
            return False
        # Conditioning is a review/QC diagnostic, not a reason to discard or
        # downgrade user-entered metric evidence.  The analysis treats entered
        # lengths/angles as authoritative.  Residuals are used only to decide
        # whether this mathematical model can actually satisfy those inputs.
        rel = _finite_float(fit.get("mean_abs_length_rel_error"), math.inf)
        ang = _finite_float(fit.get("max_abs_angle_error_deg"), 0.0)
        return rel <= FIT_LENGTH_REL_TOL and (not cons or ang <= FIT_ANGLE_DEG_TOL)

    selected_type: str
    matrix: np.ndarray | None = None
    selected_fit: dict[str, Any] | None = None

    # Uniform is allowed only when all length observations agree and all angle
    # constraints are already consistent with image angles under isotropic map.
    uniform_ok = _effectively_uniform(px_scales)
    if uniform_ok and cons:
        lookup = _line_lookup(lines)
        for con in cons:
            da = line_direction(lookup[con["line_a"]], con["dir_a"])
            db = line_direction(lookup[con["line_b"]], con["dir_b"])
            if da is None or db is None:
                uniform_ok = False; break
            image_deg = math.degrees(math.acos(float(np.clip(np.dot(da, db), -1.0, 1.0))))
            if abs(image_deg - float(con["deg"])) > FIT_ANGLE_DEG_TOL:
                uniform_ok = False; break

    projective_1d_ok = bool(
        any_projective_1d
        and not cons
        and _projective_1d_explains_lengths(lines, lengths, coordinate_space=coordinate_space)
    )

    aff_fit: dict[str, Any] | None = None
    hom_fit: dict[str, Any] | None = None
    aff_ok = False
    hom_ok = False
    if not ((uniform_ok and not any_projective_1d) or projective_1d_ok):
        # Expensive 2-D fitting is only needed when simpler models cannot
        # explain the entered evidence.
        aff_init = _initial_affine_params(lengths)
        aff_rank0, _, _ = _rank_condition(
            _finite_difference_jacobian(aff_init, "affine", lengths, cons, lines), 3
        )
        aff_fit = _lm_fit("affine", lengths, cons, lines, aff_init) if aff_rank0 >= 3 else None
        if aff_fit is not None:
            aff_fit.update(_constraint_fit_summary(aff_fit["matrix"], lengths, cons, lines))
        hom_init = np.concatenate([aff_fit["params"] if aff_fit is not None else aff_init, [0.0, 0.0]])
        hom_rank0, _, _ = _rank_condition(
            _finite_difference_jacobian(hom_init, "homography", lengths, cons, lines), 5
        )
        hom_fit = _lm_fit("homography", lengths, cons, lines, hom_init) if hom_rank0 >= 5 else None
        if hom_fit is not None:
            hom_fit.update(_constraint_fit_summary(hom_fit["matrix"], lengths, cons, lines))
        aff_ok = fit_acceptable(aff_fit, 3)
        hom_ok = fit_acceptable(hom_fit, 5)

    if uniform_ok and not any_projective_1d:
        selected_type = "uniform"
    elif projective_1d_ok:
        selected_type = "projective_1d"
    elif hom_ok and aff_ok:
        aff_rel = max(_finite_float(aff_fit.get("mean_abs_length_rel_error"), 0.0), 1e-12)
        hom_rel = max(_finite_float(hom_fit.get("mean_abs_length_rel_error"), 0.0), 0.0)
        # Keep affine unless projective terms materially improve the metric fit.
        if hom_rel < aff_rel * HOMOGRAPHY_IMPROVEMENT_RATIO and float(np.linalg.norm(hom_fit["params"][3:])) > 1e-10:
            selected_type, selected_fit, matrix = "homography", hom_fit, hom_fit["matrix"]
        else:
            selected_type, selected_fit, matrix = "affine", aff_fit, aff_fit["matrix"]
    elif hom_ok:
        selected_type, selected_fit, matrix = "homography", hom_fit, hom_fit["matrix"]
    elif aff_ok:
        selected_type, selected_fit, matrix = "affine", aff_fit, aff_fit["matrix"]
    elif len(metric_lines) == 1 and any_projective_1d:
        selected_type = "projective_1d"
    elif len(metric_lines) == 1 and _effectively_uniform(px_scales):
        selected_type = "uniform"
    else:
        selected_type = "local_field"

    # Preserve all original lines; add a compact derived fit only when the full
    # line has one contiguous metric run covering all of its points.
    lines_out: list[dict[str, Any]] = []
    for line in lines:
        item = copy.deepcopy(line)
        fits = line_metric_fits(line)
        full = next((f for f in fits if int(f["start_point"]) == 0 and int(f["end_point"]) == len(line["points"]) - 1), None)
        if full is not None:
            item["fit"] = _serialize_fit(full)
        lines_out.append(item)

    out: dict[str, Any] = _DerivedCalibration({
        "type": selected_type,
        "space": str(coordinate_space or DEFAULT_SPACE),
        "lines": lines_out,
    })
    if cons:
        out["constraints"] = cons
    if matrix is not None:
        mean, bounds = _matrix_scale_summary(matrix, lines)
        out["mean"] = float(mean)
        if math.isfinite(bounds[0]) and math.isfinite(bounds[1]) and not _effectively_uniform(np.asarray(bounds)):
            out["range"] = [float(bounds[0]), float(bounds[1])]
        out["matrix_px_to_cm"] = matrix.tolist()
    else:
        samples = _line_fit_samples(lines)
        if not samples.size:
            samples = px_scales
        mean = float(np.mean(samples)) if samples.size else mean_simple
        out["mean"] = mean
        lo, hi = float(np.min(samples)), float(np.max(samples))
        if not _effectively_uniform(np.asarray([lo, hi])):
            out["range"] = [lo, hi]
    out["diagnostics"] = calibration_diagnostics_from_parts(
        lines, cons, lengths, selected_type=selected_type,
        affine_fit=aff_fit, homography_fit=hom_fit,
    )
    if selected_type in {"affine", "homography"} and selected_fit is not None:
        out["diagnostics"].update(
            _cross_validate_matrix_lengths(
                selected_type, lengths, cons, lines, np.asarray(selected_fit["params"], dtype=float)
            )
        )
    diagnostic = out['diagnostics']
    diagnostic['fit_status'] = {'local_field': 'legacy_local_field', 'projective_1d': 'along_line_with_legacy_cross_scale'}.get(
        selected_type, 'constraints_compatible')
    if aff_fit is not None or hom_fit is not None:
        diagnostic['candidates'] = {
            model: _candidate_report(fit, diagnostic[f'{model}_rank'], required,
                                     FIT_LENGTH_REL_TOL, FIT_ANGLE_DEG_TOL)
            for model, fit, required in (('affine', aff_fit, 3), ('homography', hom_fit, 5))
        }
    return out


def calibration_diagnostics_from_parts(
    lines: Sequence[dict[str, Any]], constraints: Sequence[dict[str, Any]], lengths: Sequence[dict[str, Any]], *,
    selected_type: str,
    affine_fit: dict[str, Any] | None = None,
    homography_fit: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if affine_fit is None and lengths:
        ai = _initial_affine_params(list(lengths))
        J = _finite_difference_jacobian(ai, "affine", list(lengths), list(constraints), lines)
        ar, ac, _ = _rank_condition(J, 3)
    else:
        ar = int(affine_fit.get("rank", 0)) if affine_fit else 0
        ac = float(affine_fit.get("condition", math.inf)) if affine_fit else math.inf
    if homography_fit is None and lengths:
        hi = np.concatenate([_initial_affine_params(list(lengths)), [0.0, 0.0]])
        J = _finite_difference_jacobian(hi, "homography", list(lengths), list(constraints), lines)
        hr, hc, _ = _rank_condition(J, 5)
    else:
        hr = int(homography_fit.get("rank", 0)) if homography_fit else 0
        hc = float(homography_fit.get("condition", math.inf)) if homography_fit else math.inf
    chosen = homography_fit if selected_type == "homography" else affine_fit if selected_type == "affine" else None
    condition = float(chosen.get("condition", math.inf)) if chosen else (ac if ar >= 3 else hc if hr >= 5 else math.inf)
    required = 5 if selected_type == "homography" else 3 if selected_type == "affine" else 0
    label = _condition_label(condition, required, required) if required else "—"
    out: dict[str, Any] = {
        "absolute_scale": bool(lengths),
        "line_count": int(len(lines)),
        "length_count": int(len(lengths)),
        "angle_count": int(len(constraints)),
        "affine_rank": int(ar),
        "affine_dof": 3,
        "homography_rank": int(hr),
        "homography_dof": 5,
        "condition": label,
    }
    if math.isfinite(condition):
        out["condition_number"] = float(condition)
    if chosen:
        for key in ("fit_rms_cm", "max_abs_length_error_cm", "mean_abs_length_rel_error", "angle_rms_deg", "max_abs_angle_error_deg"):
            value = _finite_float(chosen.get(key))
            if math.isfinite(value):
                out[key] = float(value)
    return out


def _saved_run(value):
    """Validate stored numerical coefficients without estimating them from clicks."""
    if not isinstance(value, dict) or value.get('type') not in LINE_FIT_TYPES:
        return None
    try:
        origin = np.asarray(value['origin_px'], dtype=float).reshape(2)
        axis = np.asarray(value['unit_px'], dtype=float).reshape(2)
        coeff = np.asarray(value['coeff'], dtype=float).reshape(3)
        length = float(value['length_cm'])
        a, b, c = coeff
        if (not np.isfinite(np.r_[origin, axis, coeff, length]).all() or length <= 0
                or abs(np.linalg.norm(axis) - 1.) > 1e-6 or a-b*c <= 0 or 1+c*length <= 1e-9):
            return None
    except (KeyError, TypeError, ValueError):
        return None
    return dict(copy.deepcopy(value), origin_px=origin.tolist(), unit_px=axis.tolist(),
                coeff=coeff.tolist(), length_cm=length)


def _saved_runs_from_lines(lines):
    """Decode historical serialized line.fit records; never infer missing fits."""
    result = []
    for line in lines:
        if line.get('role') == 'direction_only' or not _length_map(line):
            continue
        points = np.asarray(line['points'], dtype=float)
        known = _length_map(line)
        if set(known) != set(range(len(points)-1)):
            return None
        payload = line.get('fit')
        if not isinstance(payload, dict):
            return None
        length = float(sum(known.values()))
        direction = points[-1] - points[0]
        span = float(np.linalg.norm(direction))
        if span <= 1e-12:
            return None
        if payload.get('type') == 'uniform_1d':
            coeff = [_finite_float(payload.get('scale_px_per_cm')), 0., 0.]
        elif payload.get('type') == 'projective_1d':
            coeff = payload.get('coeff')
        else:
            return None
        decoded = _saved_run(dict(type=payload['type'], line_id=line['id'], start_point=0,
            end_point=len(points)-1, origin_px=points[0].tolist(), unit_px=(direction/span).tolist(),
            length_cm=length, coeff=coeff, point_indices=list(range(len(points)))))
        if decoded is None:
            return None
        result.append(decoded)
    return result or None


def load_saved_calibration(value, fallback_scale_px_per_cm=math.nan):
    """Load final Scale parameters only. No solver, model choice or evidence fit.

    Historical matrices/scalars and complete serialized line fits can be replayed
    directly. A raw-evidence-only payload requires an explicit Reviewer/upgrade
    step; analysis never silently fits a replacement.
    """
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            value = _finite_float(value)
    numeric = _finite_float(value)
    if math.isfinite(numeric) and numeric > 0:
        return float(numeric)
    if value is None or isinstance(value, dict) and not value:
        numeric = _finite_float(fallback_scale_px_per_cm)
        return float(numeric) if math.isfinite(numeric) and numeric > 0 else None
    if not isinstance(value, dict):
        return None
    if value.get('geometry_engine_version') not in SCALE_REVIEW_VERSIONS | {None}:
        return None
    if value.get('fit_result_version') not in (None, FIT_RESULT_VERSION):
        return None
    out = copy.deepcopy(value)
    model = out.get('type')
    if model == 'scalar':
        model = out['type'] = 'uniform'
    if model not in set(MODEL_TYPES) | {'ruler_1d', 'scale_evidence'}:
        return None
    # Keep saved fit payloads while normalizing their descriptive observations.
    # normalize_line discards historical line.fit, so restore that value explicitly.
    lines = []
    sealed = out.get('fit_result_version') == FIT_RESULT_VERSION
    for index, raw in enumerate(out.get('lines', out.get('bars', [])) or []):
        if not isinstance(raw, dict):
            return None
        if sealed:
            # Evidence is immutable provenance, not something to straighten again
            # while loading a committed solution (which would change its hash).
            points = raw.get('points')
            if not raw.get('id') or not isinstance(points, list) or len(points) < 2 or any(_point(p) is None for p in points):
                return None
            line = copy.deepcopy(raw)
        else:
            line = normalize_line(raw, fallback_id=f'L{index+1}')
            if line is None:
                return None
            if isinstance(raw.get('fit'), dict):
                line['fit'] = copy.deepcopy(raw['fit'])
        lines.append(line)
    out['lines'] = lines
    if _INPUT_TO_SCALE in out:
        try:
            transform = np.asarray(out[_INPUT_TO_SCALE], dtype=float).reshape(3, 3)
            if not np.isfinite(transform).all() or np.linalg.matrix_rank(transform) != 3:
                return None
        except (TypeError, ValueError):
            return None
    if model == 'uniform':
        mean = _finite_float(out.get('mean'))
        if not math.isfinite(mean) or mean <= 0:
            return None
        if (not out.get('fit_result_version') and out.get('range') is not None
                and not np.allclose(out['range'], mean, rtol=1e-9, atol=1e-12)):
            return None
        out['mean'] = mean
        out['matrix_px_to_cm'] = np.diag([1./mean, 1./mean, 1.]).tolist()
    elif model in ('affine', 'homography'):
        try:
            matrix = np.asarray(out.get('matrix_px_to_cm', out.get('matrix')), dtype=float).reshape(3, 3)
            if not np.isfinite(matrix).all() or np.linalg.matrix_rank(matrix) != 3:
                return None
            if out.get('geometry_engine_version') in {PLANAR_SCALE, RULER_PLANE}:
                _measurement_polygon(out.get('measurement_roi_px'))
        except (TypeError, ValueError):
            return None
        out['matrix_px_to_cm'] = matrix.tolist()
    elif model == 'scale_evidence':
        pass
    else:
        runs_key = 'fitted_field_runs' if model == 'local_field' else 'fitted_line_runs'
        stored = out.get(runs_key)
        if stored is not None:
            runs = [_saved_run(run) for run in stored] if isinstance(stored, list) else None
            if not runs or any(run is None for run in runs):
                return None
        else:
            # The historical unfixed field also mixed extra per-interval runs
            # into multi-tick rulers. A lone line.fit does not persist all those
            # final constituents; require an explicit upgrade, never rebuild them
            # from clicks inside analysis.
            if (model == 'local_field' and out.get('geometry_engine_version') != FIXED_LOCAL_FIELD
                    and any(len(line.get('points', [])) > 2 and _length_map(line) for line in lines)):
                return None
            runs = _saved_runs_from_lines(lines)
        if model == 'ruler_1d' and isinstance(out.get('ruler_fit'), dict):
            ruler = _saved_run(out['ruler_fit'])
            if ruler is None:
                return None
            runs = [ruler]
        if not runs:
            return None
        out[runs_key] = runs
        if model == 'ruler_1d':
            if len(runs) != 1:
                return None
            ruler = dict(out.get('ruler_fit') or runs[0])
            positive = np.asarray(out.get('positive_direction_px', ruler.get('positive_direction_px', [])), dtype=float)
            sigma = _finite_float(out.get('click_sigma_px', ruler.get('click_sigma_px')))
            if positive.shape != (2,) or not np.isfinite(positive).all() or sigma <= 0 or not math.isfinite(sigma):
                return None
            dot = float(positive @ np.asarray(runs[0]['unit_px']))
            if abs(dot) < 1e-12:
                return None
            ruler.update(runs[0], axis_sign=float(np.sign(dot)), click_sigma_px=sigma,
                         positive_direction_px=positive.tolist())
            out['ruler_fit'] = ruler
        if model == 'local_field' and out.get('geometry_engine_version') == FIXED_LOCAL_FIELD:
            try:
                rect = np.asarray(out['field_domain_px'], dtype=float).reshape(4)
                anchor = np.asarray(out['field_anchor_px'], dtype=float).reshape(2)
                softening = float(out['field_softening_px'])
                if (not np.isfinite(np.r_[rect, anchor, softening]).all() or not (rect[2:] > rect[:2]).all()
                        or not ((rect[:2] <= anchor) & (anchor <= rect[2:])).all() or softening <= 0):
                    return None
            except (KeyError, TypeError, ValueError):
                return None
    out['fit_result_version'] = FIT_RESULT_VERSION
    out.setdefault('fit_engine_version', 'stored-parameters-replay-v1')
    return _DerivedCalibration(out)


def _json_numbers(value):
    if isinstance(value, np.ndarray):
        return [_json_numbers(item) for item in value.tolist()]
    if isinstance(value, np.generic):
        return value.item()
    if isinstance(value, dict):
        return {str(key): _json_numbers(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [_json_numbers(item) for item in value]
    return copy.deepcopy(value)


def declared_uniform_scale(value: float) -> dict[str, Any]:
    return dict(type='uniform', mean=float(value), geometry_engine_version=UNIFORM_SCALE,
                uniform_basis='user_declared_uniform')


def normalize_calibration(value: Any, fallback_scale_px_per_cm: Any = math.nan) -> float | dict[str, Any] | None:
    if isinstance(value, _DerivedCalibration):
        return value
    if isinstance(value, str):
        text = value.strip()
        if not text:
            value = None
        else:
            try:
                value = json.loads(text)
            except Exception:
                numeric = _finite_float(text)
                value = numeric if math.isfinite(numeric) else None
    numeric = _finite_float(value)
    if math.isfinite(numeric) and numeric > 0:
        return float(numeric)
    if isinstance(value, dict):
        if 'fit_result_version' in value:
            return load_saved_calibration(value, fallback_scale_px_per_cm)
        engine = value.get('geometry_engine_version')
        if engine is not None and engine not in SCALE_REVIEW_VERSIONS:
            return None
        if _INPUT_TO_SCALE in value:
            source = dict(value)
            transform = source.pop(_INPUT_TO_SCALE)
            return rebase_calibration(normalize_calibration(source, fallback_scale_px_per_cm), transform)
        cal_type = str(value.get("type", "") or "").strip().lower()
        if cal_type == "scalar":
            cal_type = "uniform"
        raw_lines = value.get("lines", value.get("bars", []))
        lines = normalize_lines(raw_lines)
        valid_ids = {str(line["id"]) for line in lines}
        constraints = [
            c for raw in list(value.get("constraints", []) or [])
            if (c := normalize_constraint(raw)) is not None and c["line_a"] in valid_ids and c["line_b"] in valid_ids
        ]
        space = str(value.get("space", DEFAULT_SPACE) or DEFAULT_SPACE)
        if space not in VALID_SPACES:
            space = DEFAULT_SPACE
        if engine == UNIFORM_SCALE:
            mean = _finite_float(value.get('mean'))
            if not math.isfinite(mean) or mean <= 0:
                return None
            return _DerivedCalibration(dict(value, lines=lines, type='uniform', mean=mean, space=space,
                                            matrix_px_to_cm=np.diag([1 / mean, 1 / mean, 1.]).tolist()))
        if engine == FIXED_LOCAL_FIELD:
            return fixed_local_field(value, anchor_px=value.get('field_anchor_px'),
                                     domain_px=value.get('field_domain_px'), softening_px=value.get('field_softening_px'))
        if engine == RULER_LINE:
            measured = [line for line in lines if line.get('role') != 'direction_only']
            if len(measured) != 1:
                return None
            try:
                cal = ruler_line_calibration(measured[0], positive_direction_px=value['positive_direction_px'],
                                             click_sigma_px=float(value['click_sigma_px']))
            except (KeyError, TypeError, ValueError):
                return None
            cal.update(lines=lines, constraints=constraints)
            for key in ('camera_geometry_fingerprint', 'excluded_lines', 'original_constraints', 'dimension_intent'):
                if key in value:
                    cal[key] = copy.deepcopy(value[key])
            return cal
        if engine == SCALE_EVIDENCE:
            return unreviewed_scale_evidence(lines, constraints, review=value.get('diagnostics'),
                                             camera_fingerprint=value.get('camera_geometry_fingerprint'))
        # Preserve explicit matrix models as authoritative, while retaining all
        # raw lines/constraints used to create them.
        matrix = value.get("matrix_px_to_cm", value.get("matrix"))
        if engine in {PLANAR_SCALE, RULER_PLANE}:
            try:
                _measurement_polygon(value.get('measurement_roi_px'))
            except (TypeError, ValueError):
                return None
        if cal_type in {"affine", "homography"} and matrix is not None:
            try:
                H = np.asarray(matrix, dtype=float).reshape(3, 3)
            except Exception:
                H = None
            if H is not None and np.isfinite(H).all() and abs(float(np.linalg.det(H))) > 1e-15:
                out: dict[str, Any] = _DerivedCalibration(copy.deepcopy(value))
                out.pop('_runtime_derived', None)
                out.update({
                    "type": cal_type,
                    "space": space,
                    "lines": lines,
                    "matrix_px_to_cm": H.tolist(),
                })
                if constraints:
                    out["constraints"] = constraints
                mean = _finite_float(value.get("mean"), _finite_float(fallback_scale_px_per_cm))
                bounds = value.get("range")
                if not (math.isfinite(mean) and mean > 0):
                    mean, auto_bounds = _matrix_scale_summary(H, lines)
                    bounds = auto_bounds
                if math.isfinite(mean) and mean > 0:
                    out["mean"] = float(mean)
                if isinstance(bounds, (list, tuple)) and len(bounds) >= 2:
                    lo, hi = _finite_float(bounds[0]), _finite_float(bounds[1])
                    if math.isfinite(lo) and math.isfinite(hi) and lo > 0 and hi > 0 and not _effectively_uniform(np.asarray([lo, hi])):
                        out["range"] = [min(lo, hi), max(lo, hi)]
                saved_diag = copy.deepcopy(value.get("diagnostics", {}))
                if saved_diag:
                    out["diagnostics"] = saved_diag
                else:
                    length_obs = line_length_observations(lines)
                    fit_obj = None
                    params = _params_from_matrix(H, cal_type)
                    if params is not None:
                        J = _finite_difference_jacobian(params, cal_type, length_obs, constraints, lines)
                        required = 3 if cal_type == "affine" else 5
                        rank, condition, singular = _rank_condition(J, required)
                        fit_obj = {
                            "params": params,
                            "matrix": H,
                            "rank": rank,
                            "condition": condition,
                            "singular_values": singular,
                        }
                        fit_obj.update(_constraint_fit_summary(H, length_obs, constraints, lines))
                    out["diagnostics"] = calibration_diagnostics_from_parts(
                        lines, constraints, length_obs, selected_type=cal_type,
                        affine_fit=fit_obj if cal_type == "affine" else None,
                        homography_fit=fit_obj if cal_type == "homography" else None,
                    )
                    if fit_obj is not None:
                        out["diagnostics"].update(
                            _cross_validate_matrix_lengths(cal_type, length_obs, constraints, lines, params)
                        )
                return out
            # Never reinterpret an explicitly stored, invalid matrix as another model.
            return None
        # Re-derive non-matrix types from raw evidence.  This makes old
        # line_scale/multi_line payloads transparently migrate to the new model.
        fallback = value.get("mean", fallback_scale_px_per_cm)
        derived = derive_calibration(lines, fallback, coordinate_space=space, constraints=constraints)
        if derived is not None:
            if isinstance(derived, dict) and cal_type in {"uniform", "projective_1d", "local_field"}:
                changed_type = derived['type'] != cal_type
                derived["type"] = cal_type
                derived.pop("matrix_px_to_cm", None)
                mean = _finite_float(value.get("mean"))
                if mean > 0:
                    derived["mean"] = mean
                if "range" in value:
                    derived["range"] = copy.deepcopy(value["range"])
                if changed_type and cal_type == 'local_field':
                    derived['diagnostics']['fit_status'] = 'legacy_local_field'
                for key in value.keys() - derived.keys() - {'_runtime_derived', 'bars', 'matrix', 'matrix_px_to_cm'}:
                    derived[key] = copy.deepcopy(value[key])
            return derived
    fallback = _finite_float(fallback_scale_px_per_cm)
    return float(fallback) if math.isfinite(fallback) and fallback > 0 else None


def rebase_calibration(value: Any, input_to_scale_px: Any) -> dict[str, Any] | None:
    """Express a fixed calibration in another pixel space without refitting it."""
    cal = normalize_calibration(value)
    if cal is None:
        return None
    try:
        matrix = np.asarray(input_to_scale_px, dtype=float).reshape(3, 3)
        if not np.isfinite(matrix).all() or np.linalg.matrix_rank(matrix) != 3:
            return None
    except (TypeError, ValueError, np.linalg.LinAlgError):
        return None
    view = (_DerivedCalibration(cal) if isinstance(cal, dict)
            else _DerivedCalibration(type="uniform", mean=float(cal), lines=[], space=DEFAULT_SPACE))
    if _INPUT_TO_SCALE in view:
        matrix = np.asarray(view[_INPUT_TO_SCALE], dtype=float) @ matrix
    view[_INPUT_TO_SCALE] = matrix.tolist()
    return view


def _calibration_view_parts(cal):
    native = _DerivedCalibration(cal)
    matrix = np.asarray(native.pop(_INPUT_TO_SCALE), dtype=float)
    if native["type"] == "uniform" and not (native.get("lines") or native.get("matrix_px_to_cm")
                                            or native.get("measurement_roi_px")):
        native = native["mean"]
    return native, matrix


def planar_calibration_matrix(value):
    """Return the input-pixel to absolute-centimetre matrix for a planar calibration."""
    cal = normalize_calibration(value)
    if isinstance(cal, (int, float)):
        return np.diag([1. / cal, 1. / cal, 1.])
    if cal is None:
        return None
    if _INPUT_TO_SCALE in cal:
        native, view = _calibration_view_parts(cal)
        matrix = planar_calibration_matrix(native)
        return None if matrix is None else matrix @ view
    matrix = cal.get('matrix_px_to_cm')
    return np.asarray(matrix, dtype=float) if matrix is not None else None


def planar_metric_points(value, points, origin_px):
    """Project finite points on the calibrated branch, independently of measurement support."""
    cal = normalize_calibration(value)
    points = np.asarray(points, dtype=float).reshape(-1, 2)
    matrix = planar_calibration_matrix(cal)
    origin = np.asarray(origin_px, dtype=float).reshape(1, 2)
    mapped = _apply_matrix(matrix, points) - _apply_matrix(matrix, origin)[0]
    valid = _same_projection_branch(matrix, points, origin[0])
    if isinstance(cal, dict) and cal.get('measurement_roi_px') is not None:
        roi = _measurement_polygon(cal['measurement_roi_px'])
        native, view = _calibration_view_parts(cal) if _INPUT_TO_SCALE in cal else (cal, np.eye(3))
        native_matrix = planar_calibration_matrix(native)
        valid &= _same_projection_branch(native_matrix, _apply_matrix(view, origin), roi.mean(axis=0))[0]
    if isinstance(cal, dict) and _INPUT_TO_SCALE in cal:
        valid &= _same_projection_branch(np.asarray(cal[_INPUT_TO_SCALE]), points, origin[0])
    mapped[~valid] = np.nan
    return mapped


def extend_measurement_domain(value, points):
    """Grow automatic support in Scale reference pixels, preserving every fitted coefficient."""
    if (not isinstance(value, dict) or (value.get('scale_editor') or {}).get('area', 'canvas') != 'canvas'
            or _INPUT_TO_SCALE in value or value.get('space', 'source') != 'source'):
        return value
    field = value.get('geometry_engine_version') == FIXED_LOCAL_FIELD
    if field:
        if value.get('field_domain_review') != 'sampled_no_fold':
            return value
        x0, y0, x1, y1 = value['field_domain_px']
    elif value.get('measurement_roi_px') is not None:
        roi = np.asarray(value['measurement_roi_px'], float)
        (x0, y0), (x1, y1) = roi.min(axis=0), roi.max(axis=0)
        if {tuple(p) for p in roi} != {(x0, y0), (x0, y1), (x1, y0), (x1, y1)}:
            return value
    else:
        return value
    pts = np.asarray(points, float).reshape(-1, 2)
    pts = pts[np.isfinite(pts).all(axis=1)]
    if not field:
        matrix = planar_calibration_matrix(value)
        if matrix is None:
            return value
        pts = pts[_same_projection_branch(matrix, pts, ((x0+x1)/2, (y0+y1)/2))]
    if not len(pts):
        return value
    left, top = np.minimum((x0, y0), pts.min(axis=0)).tolist()
    right, bottom = np.maximum((x1, y1), pts.max(axis=0)).tolist()
    rect = [left, top, right, bottom]
    if rect == [x0, y0, x1, y1]:
        return value
    corners = [[left, top], [right, top], [right, bottom], [left, bottom]]
    if field:
        trial = dict(value, field_domain_px=rect)
        if not _regular_field_domain(trial):
            return value
        if 'measurement_roi_px' in trial:
            trial['measurement_roi_px'] = corners
    else:
        from ar_analysis_geometry.core.camera_geometry import projection_domain_mask
        if not projection_domain_mask([matrix], corners)[0]:
            return value
        trial = dict(value, measurement_roi_px=corners)
    return _DerivedCalibration(trial) if isinstance(value, _DerivedCalibration) else trial


def calibration_measurement_domain(value, points):
    """Test the saved support in its definition frame. Legacy models lack a declared ROI."""
    cal = normalize_calibration(value)
    points = np.asarray(points, dtype=float).reshape(-1, 2)
    if isinstance(cal, dict) and _INPUT_TO_SCALE in cal:
        cal, matrix = _calibration_view_parts(cal)
        points = _apply_matrix(matrix, points)
    valid = np.isfinite(points).all(axis=1)
    if not isinstance(cal, dict):
        return valid if cal is not None else np.zeros(len(points), dtype=bool)
    if cal.get('geometry_engine_version') == FIXED_LOCAL_FIELD:
        valid &= _field_domain_mask(cal, points)
    roi = cal.get('measurement_roi_px')
    if roi is None:
        return valid
    polygon = _measurement_polygon(roi)
    edges = np.roll(polygon, -1, axis=0) - polygon
    delta = points[:, None, :] - polygon
    cross = edges[:, 0] * delta[:, :, 1] - edges[:, 1] * delta[:, :, 0]
    tolerance = 1e-8 * np.maximum(1., np.linalg.norm(edges, axis=1))
    return valid & ((cross >= -tolerance).all(axis=1) | (cross <= tolerance).all(axis=1))


def _measurement_polygon(points):
    polygon = np.asarray(points, dtype=float).reshape(-1, 2)
    edges = np.roll(polygon, -1, axis=0) - polygon
    after = np.roll(edges, -1, axis=0)
    turns = edges[:, 0] * after[:, 1] - edges[:, 1] * after[:, 0]
    if len(polygon) < 3 or not np.isfinite(polygon).all() or not ((turns > 0).all() or (turns < 0).all()):
        raise ValueError('Measurement ROI must be a finite convex polygon')
    return polygon


def calibration_metric_evidence(value):
    """Describe the evidence supporting coordinates from a saved Scale fit."""
    cal = normalize_calibration(value)
    model = calibration_type(cal)
    data = cal if isinstance(cal, dict) else {}
    version = data.get('geometry_engine_version', 'legacy-scale-v1')
    quality = {
        PLANAR_SCALE: 'plane_constraints_compatible',
        RULER_PLANE: 'conditional_plane',
        FIXED_LOCAL_FIELD: 'exploratory_local_field',
        RULER_LINE: 'longitudinal_only',
        SCALE_EVIDENCE: 'observations_only',
    }.get(version, {'uniform': 'uniform_scale_assumption', 'local_field': 'legacy_local_field',
                   'projective_1d': 'legacy_cross_scale_assumption'}.get(model, 'legacy_unreviewed'))
    validation_level = data.get('diagnostics', {}).get('validation_level')
    if validation_level in ('conditional_minimum_constraints', 'conditional_uncertain_validation'):
        quality = 'conditional_plane_constraints'
    if data.get('cross_scale_source') in {ANALYSIS_CROSS_AXIS, UPGRADE_CROSS_AXIS}:
        quality = 'conditional_legacy_first_tick'
    return dict(version=version, model=model, quality=quality,
                fit_status=data.get('diagnostics', {}).get('fit_status', 'unreviewed'),
                validation_level=validation_level,
                roi_px=data.get('measurement_roi_px'), field_domain_px=data.get('field_domain_px'),
                observation_hull_px=calibration_observation_hull(cal),
                assumptions={key: data[key] for key in ('positive_direction_px', 'cross_direction_px',
                    'cross_scale_px_per_cm', 'cross_scale_reference_px', 'cross_scale_basis', 'cross_scale_assumption',
                    'uniform_basis', 'field_anchor_px', 'cross_scale_source', 'cross_scale_assumption_version',
                    'primary_ruler_id', 'original_scale_sha256', 'original_scale_model', 'dimension_intent',
                    'camera_geometry_fingerprint') if key in data})


def saved_scale_review_reasons(calibration):
    """Return saved uncertainties that merit review for any Scale model."""
    if not isinstance(calibration, dict):
        return []
    diagnostics = calibration.get('diagnostics') or {}
    reasons = diagnostics.get('review_reasons') or calibration.get('review_reasons') or ()
    informational = {'noise_tolerated_ruler_observation', 'noise_tolerated_residual'}
    review = set(reasons) - informational
    level = diagnostics.get('validation_level')
    if isinstance(level, str) and level.startswith('conditional_'):
        review.add(level)
    return sorted(review)


def _uniform_matrix(lengths, weights):
    ratios = np.asarray([obs['px_per_cm'] for obs in lengths])
    squared = np.square(weights[:len(lengths)])
    cm_per_px = float(np.dot(ratios, squared) / np.dot(np.square(ratios), squared))
    return np.diag([cm_per_px, cm_per_px, 1.])


def _uniform_plane_candidate(lengths, constraints, lines, weights, length_tol, angle_tol, click_sigma):
    directions = np.asarray([obs['delta'] / obs['pixel_length'] for obs in lengths])
    spatial = np.linalg.svd(directions, compute_uv=False)
    independent = len(spatial) == 2 and spatial[-1] > max(
        .05, 4 * click_sigma / max(obs['pixel_length'] for obs in lengths))
    matrix = _uniform_matrix(lengths, weights)
    summary = _constraint_fit_summary(matrix, lengths, constraints, lines)
    report = _candidate_report(dict(summary, converged=True, condition=1.), 1, 1, length_tol, angle_tol,
        observation_context=(matrix, lengths, constraints, lines, click_sigma))
    if not independent:
        report['rejection_reasons'].append('insufficient_directional_evidence')
    report.update(domain_valid=True, matrix_px_to_cm=matrix.tolist(), objective='observation_uncertainty')
    return report


def _validate_plane_rulers(model, lengths, angles, lines, weights, support, seed):
    """Withhold whole rulers; distinguish contradiction from weak prediction.

    A minimum-size training set can fit its inputs exactly yet predict a removed
    ruler very imprecisely. Dividing that error only by the removed observation's
    noise falsely labels uncertainty as a conflicting measurement. Include the
    local parameter sensitivity, report it separately, and reserve automatic
    validation for sufficiently precise predictions. This linearized diagnostic
    is conservative review evidence, not a calibrated confidence interval.
    """
    ids = sorted({row['line_id'] for row in lengths} | {c[key] for c in angles for key in ('line_a', 'line_b')})
    length_rows, angle_rows, rulers, invalid = [], [], [], []
    skipped, uncertain = [], []
    if len(ids) > 12:
        ids = [ids[i] for i in np.linspace(0, len(ids) - 1, 12, dtype=int)]
    n = len(lengths)
    required = dict(uniform=1, affine=3, homography=5)[model]
    for ruler in ids:
        length_held = np.array([row['line_id'] == ruler for row in lengths], dtype=bool)
        angle_held = np.array([ruler in (row['line_a'], row['line_b']) for row in angles], dtype=bool)
        train = [row for row, held in zip(lengths, length_held) if not held]
        train_angles = [row for row, held in zip(angles, angle_held) if not held]
        if not train or len(train) + len(train_angles) < required:
            skipped.append(dict(ruler_id=ruler, reason='insufficient_training_constraints'))
            continue
        train_weights = weights[~np.r_[length_held, angle_held]]
        if model == 'uniform':
            matrix = _uniform_matrix(train, train_weights)
            # Derivative with respect to log(cm per normalized pixel).
            design = np.asarray([row['px_per_cm'] * matrix[0, 0] for row in train])[:, None]
            design *= train_weights[:len(train), None]
        else:
            design = _finite_difference_jacobian(seed, model, train, train_angles, lines) * train_weights[:, None]
            rank, condition, _ = _rank_condition(design, required)
            if _condition_label(condition, rank, required) not in ('Good', 'Weak'):
                skipped.append(dict(ruler_id=ruler, reason='weak_training_design', rank=rank,
                                    condition=float(condition) if math.isfinite(condition) else None))
                continue
            fitted = _lm_fit(model, train, train_angles, lines, seed, weights=train_weights)
            if (not fitted['converged']
                    or _condition_label(fitted['condition'], fitted['rank'], required) not in ('Good', 'Weak')):
                invalid.append(ruler)
                continue
            matrix = fitted['matrix']
            design = _finite_difference_jacobian(fitted['params'], model, train, train_angles, lines) * train_weights[:, None]
        if not _same_projection_branch(matrix, support, (0., 0.)).all():
            invalid.append(ruler)
            continue
        measured = [row for row, held in zip(lengths, length_held) if held]
        measured_angles = [row for row, held in zip(angles, angle_held) if held]
        validation = _constraint_fit_summary(matrix, measured, measured_angles, lines)
        if validation['invalid_count']:
            invalid.append(ruler)
            continue
        covariance = np.linalg.pinv(design.T @ design)
        if model == 'uniform':
            prediction_design = np.r_[
                [row['px_per_cm'] * matrix[0, 0] for row in measured], np.zeros(len(measured_angles))][:, None]
        else:
            prediction_design = _finite_difference_jacobian(fitted['params'], model, measured, measured_angles, lines)
        model_sigma = np.sqrt(np.maximum(0., np.einsum('ij,jk,ik->i', prediction_design, covariance, prediction_design)))
        held_weights = weights[np.r_[length_held, angle_held]]
        observation_sigma = 1. / held_weights
        predictive_sigma = np.hypot(observation_sigma, model_sigma)
        # Three observation sigmas define the practical prediction budget.
        # Broad model uncertainty cannot turn a poor prediction into automatic acceptance.
        weak = model_sigma > 3. * observation_sigma
        if weak.any():
            uncertain.append(ruler)
        rulers.append(ruler)
        combined = validation['length_residuals'] + validation['angle_residuals']
        for index, row in enumerate(combined):
            is_length = index < len(measured)
            multiplier = row['expected_cm'] if is_length else 45.
            error = row['error_cm'] if is_length else row['error_deg']
            limit = float(3. * predictive_sigma[index] * multiplier)
            normalized = abs(error) / limit
            precise = not bool(weak[index])
            decorated = dict(row, held_out_ruler=ruler, normalized_error=normalized,
                             observation_sigma=float(observation_sigma[index] * multiplier),
                             model_prediction_sigma=float(model_sigma[index] * multiplier),
                             predictive_limit=limit, prediction_precise=precise,
                             severity='error' if precise and normalized > 1. else
                                      ('warning' if not precise else 'ok'))
            if is_length:
                decorated['error_pct'] = 100. * abs(error) / row['expected_cm']
                length_rows.append(decorated)
            else:
                angle_rows.append(decorated)
    return dict(cv_length_predictions=length_rows, cv_angle_predictions=angle_rows, cv_rulers=rulers,
                cv_n_rulers=len(rulers), cv_invalid_holdouts=len(invalid), cv_invalid_rulers=invalid, cv_n_holdouts=len(length_rows),
                cv_skipped_rulers=skipped, cv_uncertain_rulers=uncertain,
                cv_max_length_error_pct=max((row['error_pct'] for row in length_rows), default=None),
                cv_max_angle_error_deg=max((abs(row['error_deg']) for row in angle_rows), default=None),
                cv_policy='ruler_holdout_predictive_sensitivity_v1')


def _plane_roi_disagreement(m0, m1, roi):
    a, b = [_apply_matrix(m, roi) for m in (m0, m1)]
    first, second = np.triu_indices(len(roi), 1)
    da = np.linalg.norm(a[first] - a[second], axis=1)
    db = np.linalg.norm(b[first] - b[second], axis=1)
    distance = float(np.max(np.abs(da - db) / np.maximum(np.minimum(da, db), 1e-12)))
    local = []
    for x, y in np.vstack((roi, roi.mean(axis=0), (roi + np.roll(roi, -1, axis=0)) / 2)):
        j0, j1 = (_matrix_jacobian_px_to_cm(m, x, y) for m in (m0, m1))
        if j0 is None or j1 is None:
            return distance, math.inf
        try:
            values = np.linalg.svd(np.linalg.solve(j0.T, j1.T).T, compute_uv=False)
        except np.linalg.LinAlgError:
            return distance, math.inf
        local.append(float(np.max(np.maximum(values, 1. / values) - 1.)))
    return distance, max(local)


def _ruler_click_review(line, along, off_line, click_sigma_px):
    """Review a whole straight ruler without treating every tick as a new hard 3-sigma test.

    Endpoints define the displayed line. At fraction t, its first-order
    perpendicular error adds (1-t)^2 + t^2 endpoint variances to a tick's own
    variance. Use this conservative bound for the two residual components and
    a Bonferroni radial Gaussian threshold over all ticks. This is an engineering
    noise model (99% family-wise coverage under its assumptions), not 99%
    confidence in a physical scale or permission to estimate noise from the fit.
    """
    points = np.asarray(line['points'], dtype=float)
    axis = line_direction(line)
    span = float(np.linalg.norm(points[-1] - points[0]))
    fractions = np.clip((points - points[0]) @ axis / span, 0., 1.)
    propagated = float(click_sigma_px) * np.sqrt(1. + (1. - fractions)**2 + fractions**2)
    count = len(points)
    alpha = .01
    multiplier = math.sqrt(2. * math.log(count / alpha))
    limits = multiplier * propagated
    total = np.hypot(along, off_line)
    rows = []
    for index in range(count):
        ratio = float(total[index] / limits[index])
        rows.append(dict(ruler_id=line['id'], point_index=index,
                         along_px=float(abs(along[index])), off_line_px=float(abs(off_line[index])),
                         total_px=float(total[index]), propagated_sigma_px=float(propagated[index]),
                         limit_px=float(limits[index]), normalized_error=ratio,
                         severity='error' if ratio > 1. else
                                  ('warning' if total[index] > 3. * click_sigma_px else 'ok')))
    return dict(policy='ruler_familywise_click_v1', familywise_alpha=alpha,
                click_sigma_px=float(click_sigma_px), point_count=count,
                max_normalized_error=max(row['normalized_error'] for row in rows), points=rows,
                review_reasons=['noise_tolerated_ruler_observation']
                    if any(row['severity'] == 'warning' for row in rows) else [])


def _planar_raw_click_diagnostics(lines, click_sigma_px):
    diagnostics = []
    for line in lines:
        if 'raw_click_points' not in line or (axis := line_direction(line)) is None:
            continue
        clicks = np.asarray(line['raw_click_points'], dtype=float)
        projected = np.asarray(line['points'], dtype=float)
        delta = clicks - projected
        along = np.abs(delta @ axis)
        off_line = np.abs(delta @ [-axis[1], axis[0]])
        review = _ruler_click_review(line, along, off_line, click_sigma_px)
        worst = max(review['points'], key=lambda row: row['normalized_error'])
        index = worst['point_index']
        diagnostics.append(dict(worst, policy=review['policy'], familywise_alpha=review['familywise_alpha'], observation_review=review,
                                raw_click_px=clicks[index].tolist(), projected_px=projected[index].tolist()))
    return diagnostics


def fit_planar_calibration(bars, constraints, *, pixel_corners, click_sigma_px=1.,
                           length_rel_tol=FIT_LENGTH_REL_TOL, angle_deg_tol=FIT_ANGLE_DEG_TOL,
                           model_disagreement_rel=0.01, requested='auto'):
    """Fit explicitly requested physical plane candidates and retain rejected evidence."""
    lines, _ = prepare_ruler_evidence(bars, constraints or ())
    if not math.isfinite(click_sigma_px) or click_sigma_px <= 0:
        raise ValueError('Planar calibration requires positive click uncertainty')
    raw_diagnostics = _planar_raw_click_diagnostics(lines, click_sigma_px)
    worst = max(raw_diagnostics, key=lambda item: item['normalized_error'], default=None)
    if worst and worst['total_px'] > worst['limit_px']:
        return dict(status='invalid_ruler_observation', calibration=None, candidates={},
                    ruler_observation_error=worst, raw_click_diagnostics=raw_diagnostics,
                    ruler_observation_reviews=[row['observation_review'] for row in raw_diagnostics])
    lengths_native = line_length_observations(lines)
    if not lengths_native:
        return dict(status='no_absolute_length', calibration=None, candidates={}, raw_click_diagnostics=raw_diagnostics)
    lookup = _line_lookup(lines)
    cons = [c for raw in constraints or () if (c := normalize_constraint(raw))
            and c['line_a'] in lookup and c['line_b'] in lookup]
    roi = _measurement_polygon(pixel_corners)
    evidence = np.concatenate([np.asarray(line['points'], dtype=float) for line in lines])
    support = np.vstack((roi, evidence))
    thresholds = np.asarray([click_sigma_px, length_rel_tol, angle_deg_tol, model_disagreement_rel])
    if len(roi) < 3 or not np.isfinite(support).all() or not np.all(np.isfinite(thresholds) & (thresholds > 0)):
        raise ValueError('Planar calibration requires a finite ROI and positive review tolerances')
    center = evidence.mean(axis=0)
    span = float(np.ptp(evidence, axis=0).max())
    input_to_normalized = np.array([[1 / span, 0., -center[0] / span], [0., 1 / span, -center[1] / span], [0., 0., 1.]])
    normalized = [dict(line, points=((np.asarray(line['points']) - center) / span).tolist()) for line in lines]
    lengths = line_length_observations(normalized)
    # The click component models independent endpoint noise within each observation.
    # Shared endpoints make residuals correlated, so these weights do not imply independent validation.
    relative_sigma = [math.hypot(length_rel_tol, math.sqrt(2.) * click_sigma_px / row['pixel_length'])
                      for row in lengths_native]
    angle_sigma = []
    for con in cons:
        a, b = (np.asarray(lookup[con[key]]['points']) for key in ('line_a', 'line_b'))
        pixel_noise = math.sqrt(2.) * click_sigma_px * math.hypot(1 / np.linalg.norm(a[-1] - a[0]),
                                                                 1 / np.linalg.norm(b[-1] - b[0]))
        angle_sigma.append(math.hypot(angle_deg_tol, math.degrees(pixel_noise)) / 45.)
    weights = 1. / np.asarray(relative_sigma + angle_sigma)
    initial = _initial_affine_params(lengths)
    fits, candidates = {}, {'uniform': _uniform_plane_candidate(
        lengths_native, cons, lines, weights, length_rel_tol, angle_deg_tol, click_sigma_px)}
    for model, required in (('affine', 3), ('homography', 5)):
        seed = initial if model == 'affine' else np.r_[fits.get('affine', {}).get('params', initial), 0., 0.]
        jacobian = _finite_difference_jacobian(seed, model, lengths, cons, normalized) * weights[:, None]
        rank, design_condition, _ = _rank_condition(jacobian, required)
        fitted = None
        if rank < required:
            candidates[model] = _candidate_report(None, rank, required, length_rel_tol, angle_deg_tol)
            continue
        trials = []
        for objective, weighting in (('observation_uncertainty', weights), ('relative_constraints', None)):
            fitted = _lm_fit(model, lengths, cons, normalized, seed, weights=1. if weighting is None else weighting)
            matrix = fitted['matrix_px_to_cm'] = fitted['matrix'] @ input_to_normalized
            fitted.update(_constraint_fit_summary(matrix, lengths_native, cons, lines))
            report = _candidate_report(fitted, fitted['rank'], required, length_rel_tol, angle_deg_tol,
                check_convergence=True,
                observation_context=(matrix, lengths_native, cons, lines, click_sigma_px))
            report['design_condition'] = float(design_condition)
            if any(_condition_label(cond, required, required) in {'Poor', 'Degenerate'}
                   for cond in (design_condition, fitted['condition'])):
                report['rejection_reasons'].append('ill_conditioned')
            report.update(objective=objective, matrix_px_to_cm=matrix.tolist(),
                          domain_valid=bool(_same_projection_branch(matrix, support, center).all()))
            if not report['domain_valid']:
                report['rejection_reasons'].append('projective_domain')
            trials.append((fitted, report, weighting))
            if not report['rejection_reasons']:
                break
        fitted, report, weighting = min(trials, key=lambda item: (
            len(item[1]['rejection_reasons']), _finite_float(item[1].get('max_normalized_error'), math.inf)))
        fits[model] = fitted
        candidates[model] = dict(report, tried_objectives=[trial_report for _, trial_report, _ in trials])
    for name, report in candidates.items():
        # Scalar constraint count is not an independent sample count. Equal
        # count and parameter rank means no residual redundancy.
        report['constraint_count'] = len(lengths_native) + len(cons)
        report['residual_redundancy'] = max(0, report['constraint_count'] - report['required_rank'])
        report['validation_status'] = 'insufficient_validation'
        if report['rejection_reasons']:
            continue
        report.update(_validate_plane_rulers(name, lengths, cons, normalized, weights, (support - center) / span,
                                             fits.get(name, {}).get('params')))
        for quantity in ('length', 'angle'):
            if any(row['severity'] == 'error' for row in report[f'cv_{quantity}_predictions']):
                report['rejection_reasons'].append(f'held_out_{quantity}_residual')
        if report['rejection_reasons']:
            report['validation_status'] = 'held_out_mismatch'
        elif report['cv_uncertain_rulers']:
            report['validation_status'] = 'uncertain_prediction'
            report.setdefault('review_reasons', []).append('held_out_prediction_uncertain')
        elif report['cv_n_rulers'] >= 2 and not report['cv_invalid_holdouts']:
            report['validation_status'] = 'held_out'
        if report['cv_skipped_rulers'] or report['cv_invalid_holdouts']:
            report.setdefault('review_reasons', []).append('some_rulers_not_independently_validated')
    accepted = [model for model, report in candidates.items() if not report['rejection_reasons']]
    result = dict(calibration=None, candidates=candidates, requested_model=requested, status='no_compatible_plane',
                  raw_click_diagnostics=raw_diagnostics,
                  ruler_observation_reviews=[row['observation_review'] for row in raw_diagnostics],
                  assumptions=dict(click_sigma_px=click_sigma_px, length_rel_tol=length_rel_tol,
                                   angle_deg_tol=angle_deg_tol, model_disagreement_rel=model_disagreement_rel),
                  measurement_roi_px=roi.tolist())
    # Compare compatible candidates even when the user explicitly chooses one.
    # This is a sensitivity diagnostic, not a new rejection rule.
    comparisons = []
    for i, a in enumerate(accepted):
        for b in accepted[i + 1:]:
            distance, local = _plane_roi_disagreement(
                np.asarray(candidates[a]['matrix_px_to_cm']),
                np.asarray(candidates[b]['matrix_px_to_cm']), roi)
            comparisons.append(dict(first=a, second=b,
                distance_rel=float(distance) if math.isfinite(distance) else None,
                local_scale_rel=float(local) if math.isfinite(local) else None))
    result['roi_model_comparisons'] = comparisons
    if requested != 'auto':
        accepted = [name for name in accepted if name == requested]
    if not accepted:
        return result
    if len(accepted) > 1:
        comparisons = [_plane_roi_disagreement(np.asarray(candidates[a]['matrix_px_to_cm']),
                       np.asarray(candidates[b]['matrix_px_to_cm']), roi)
                       for i, a in enumerate(accepted) for b in accepted[i + 1:]]
        disagreement, local_max = map(max, zip(*comparisons))
        result['max_roi_relative_distance_disagreement'] = disagreement
        result['max_roi_relative_local_scale_disagreement'] = local_max if math.isfinite(local_max) else None
        if max(disagreement, local_max) > model_disagreement_rel:
            result['status'] = 'model_ambiguous'
            return result
    model = accepted[0]
    if requested == 'auto' and model != 'uniform' and candidates[model]['validation_status'] != 'held_out':
        result['status'] = 'complex_model_needs_independent_validation'
        return result
    result['status'] = 'constraints_compatible'
    result['validation_level'] = ('cross_validated' if candidates[model]['validation_status'] == 'held_out'
        else ('conditional_uncertain_validation' if candidates[model]['validation_status'] == 'uncertain_prediction'
              else 'conditional_minimum_constraints'))
    result['review_reasons'] = candidates[model].get('review_reasons', []).copy()
    if any(row['severity'] == 'warning' for row in raw_diagnostics):
        result['review_reasons'].append('noise_tolerated_ruler_observation')
    result['selected_model'] = model
    diag = calibration_diagnostics_from_parts(lines, cons, lengths_native, selected_type=model,
                                              affine_fit=fits.get('affine'), homography_fit=fits.get('homography'))
    diag.update({k: v for k, v in result.items() if k != 'calibration'}, fit_status=result['status'])
    if model == 'uniform':
        result['calibration'] = normalize_calibration(dict(type='uniform', lines=lines, constraints=cons,
            mean=1. / candidates[model]['matrix_px_to_cm'][0][0], geometry_engine_version=UNIFORM_SCALE,
            fit_engine_version='plane-fit-7512-click-family-v1',
            uniform_basis='measured_multiple_directions', measurement_roi_px=roi.tolist(), diagnostics=diag))
        return result
    result['calibration'] = normalize_calibration(dict(type=model, lines=lines, constraints=cons,
        matrix_px_to_cm=candidates[model]['matrix_px_to_cm'], geometry_engine_version=PLANAR_SCALE,
        fit_engine_version='plane-fit-7512-click-family-v1',
        measurement_roi_px=roi.tolist(), diagnostics=diag))
    return result


class RulerIntervalError(ValueError):
    """Incomplete ruler evidence, with the exact missing adjacent intervals."""
    def __init__(self, ruler_id, missing_segments):
        self.ruler_id = ruler_id
        self.missing_segments = tuple(missing_segments)
        super().__init__(f"{ruler_id}: missing lengths for intervals " +
                         ", ".join(str(i + 1) for i in self.missing_segments))


class RulerPointError(ValueError):
    def __init__(self, ruler_id, missing_points):
        self.ruler_id = ruler_id
        self.missing_points = tuple(missing_points)
        super().__init__(f"{ruler_id}: missing ticks " + ", ".join(str(i + 1) for i in missing_points))


class RulerLengthConflict(ValueError):
    def __init__(self, ruler_id, segment, expected_cm, predicted_cm):
        self.ruler_id, self.segment = ruler_id, segment
        self.expected_cm, self.predicted_cm = expected_cm, predicted_cm
        super().__init__(f'{ruler_id} interval {segment + 1}: expected {expected_cm:g} cm, '
                         f'predicted {predicted_cm:.4g} cm using the reference ruler.')


class RulerAngleConflict(ValueError):
    """A typed angle disagreement so UI/batch can identify both bars without parsing text."""
    def __init__(self, line_a, line_b, expected_deg, predicted_deg, limit_deg):
        self.line_a, self.line_b = line_a, line_b
        self.expected_deg, self.predicted_deg = float(expected_deg), float(predicted_deg)
        self.limit_deg = float(limit_deg) if limit_deg is not None else math.nan
        super().__init__(f'{line_a} / {line_b}: the ruler plane conflicts with the recorded angle. '
                         f'Expected {self.expected_deg:g} deg, predicted {self.predicted_deg:.4g} deg; '
                         f'limit {self.limit_deg:.4g} deg.')


def prepare_ruler_evidence(bars, constraints):
    """Classify direction bars and validate declared ticks and measured intervals before a new fit."""
    angle_lines = {c[key] for raw in constraints if (c := normalize_constraint(raw)) is not None
                   for key in ('line_a', 'line_b')}
    lines, measured = [], []
    for index, raw in enumerate(bars, 1):
        if not isinstance(raw, dict):
            raise RulerPointError(f'L{index}', [0, 1])
        name = str(raw.get('id') or f'L{index}')
        raw_points = raw.get('points') or ()
        missing = _missing_ticks(raw, [_point(point) for point in raw_points])
        if missing:
            raise RulerPointError(name, missing)
        line = normalize_line(raw, fallback_id=name)
        if line_direction(line) is None:
            raise ValueError(f'{name}: ruler endpoints coincide.')
        role = line.get('role')
        # An empty historical list contains no declared interval. In contrast,
        # [None], zero, or an explicitly declared metric role is incomplete evidence.
        has_lengths = any(k in raw and raw[k] is not None and
                          not (isinstance(raw[k], (list, tuple)) and len(raw[k]) == 0)
                          for k in ('length_cm', 'lengths_cm', 'segments_cm', 'segment_cm'))
        if role == 'direction_only' or (role is None and not has_lengths and name in angle_lines):
            line['role'] = 'direction_only'
        else:
            # Straightening is for display, not permission to reorder measured
            # ticks. A reversed/coincident interval needs correction even when
            # the dislocation happens to lie within the declared noise budget.
            clicks = np.asarray(line.get('raw_click_points', line['points']), dtype=float)
            if np.any(np.diff((clicks - clicks[0]) @ line_direction(line)) <= 1e-9):
                raise ValueError(f'{name}: measured ticks must remain in strictly increasing order.')
            known = {} if 'legacy_total_length_only_cm' in line else _length_map(line)
            gaps = sorted(set(range(len(raw_points) - 1)) - known.keys())
            if gaps:
                raise RulerIntervalError(name, gaps)
            measured.append(line)
        lines.append(line)
    return lines, measured


def parallel_ruler_reference(measured, angle_deg_tol=FIT_ANGLE_DEG_TOL):
    """Choose the ruler with the most observations, then the longest observed span."""
    if not measured:
        return None
    main = max(measured, key=lambda line: (len(line['points']),
                                          np.linalg.norm(np.subtract(line['points'][-1], line['points'][0]))))
    axis = line_direction(main)
    limit = math.cos(math.radians(angle_deg_tol))
    return main if all(abs(float(axis @ line_direction(line))) >= limit for line in measured) else None


class RulerObservationError(ValueError):
    def __init__(self, ruler_id, point_index, along_px, off_line_px, limit_px):
        self.ruler_id = ruler_id
        self.point_index = point_index
        self.along_px = float(along_px)
        self.off_line_px = float(off_line_px)
        self.limit_px = limit_px
        self.total_px = math.hypot(self.along_px, self.off_line_px)
        super().__init__(f'{ruler_id} point {point_index + 1}: combined residual {self.total_px:.3f} px '
                         f'(along {self.along_px:.3f} px, off-line {self.off_line_px:.3f} px) '
                         f'exceeds the accepted click-error limit {limit_px:.3f} px')


def _refine_ruler_coefficients(real_cm, observed_px, coefficients):
    """Minimize geometric pixel residuals for a new fit; never alter stored legacy fits.

    The historical linear system is only an initializer: it minimizes denominator-
    weighted algebraic error, which can bias a strongly graded noisy ruler.
    Normalized three-parameter LM keeps the optimization small and NumPy-only.
    """
    length = float(real_cm[-1])
    span = max(float(np.ptp(observed_px)), 1.)
    t, measured = real_cm / length, observed_px / span
    a, b, c = coefficients
    params = np.array([a * length / span, b / span, c * length], dtype=float)
    damping = 1e-3
    for _ in range(60):
        a, b, c = params
        denominator = 1. + c * t
        if np.any(denominator <= 1e-9) or a - b*c <= 1e-12:
            return list(coefficients)
        predicted = (a*t + b) / denominator
        residual = measured - predicted
        jacobian = np.column_stack((t/denominator, 1./denominator, -t*predicted/denominator))
        normal = jacobian.T @ jacobian
        try:
            step = np.linalg.solve(normal + damping * np.diag(np.maximum(np.diag(normal), 1e-12)),
                                   jacobian.T @ residual)
        except np.linalg.LinAlgError:
            break
        trial = params + step
        den = 1. + trial[2] * t
        if np.any(den <= 1e-9) or trial[0] - trial[1]*trial[2] <= 1e-12:
            damping *= 10.
            continue
        trial_residual = measured - (trial[0]*t + trial[1]) / den
        if np.dot(trial_residual, trial_residual) < np.dot(residual, residual):
            params = trial
            damping = max(damping / 3., 1e-12)
            if np.linalg.norm(step) <= 1e-11 * (1. + np.linalg.norm(params)):
                break
        else:
            damping *= 10.
            if damping > 1e12:
                break
    return [float(params[0] * span / length), float(params[1] * span), float(params[2] / length)]


def fit_ruler_line(line, *, positive_direction_px, click_sigma_px=1., explicit_projection=False):
    """Determine the signed along-ruler metric from measured consecutive ticks."""
    lines, measured = prepare_ruler_evidence([line], [])
    if not measured:
        raise ValueError('A measured ruler is required.')
    normalized, = lines
    fits = line_metric_fits(normalized)
    if not fits or fits[0]['end_point'] != len(normalized['points']) - 1:
        raise ValueError('The ruler has no nondegenerate continuous measured run')
    fit = fits[0]
    positive = np.asarray(positive_direction_px, dtype=float).reshape(2)
    points = np.asarray(normalized['points'])
    q = (points - points[0]) @ fit['unit_px']
    s = np.r_[0., np.cumsum([_length_map(normalized)[i] for i in range(len(points) - 1)])]
    linear_residual = q - q[-1] * s / s[-1]
    direction = float(positive @ fit['unit_px'])
    if not math.isfinite(direction) or abs(direction) < 1e-10 or not math.isfinite(click_sigma_px) or click_sigma_px <= 0:
        raise ValueError('Supply an along-line positive direction and positive click uncertainty')
    # An explicit three-tick projection has enough observations to solve exactly.
    # Auto still prefers uniform spacing within the declared click uncertainty.
    tolerance = 1e-7 if explicit_projection and len(points) == 3 else math.sqrt(2.) * click_sigma_px
    if np.max(np.abs(linear_residual)) <= tolerance:
        fit.update(type='uniform_1d', coeff=[q[-1] / s[-1], 0., 0.])
    elif len(points) > 3:
        fit['coeff'] = _refine_ruler_coefficients(s, q, fit['coeff'])
    a, b, c = fit['coeff']
    if 1 + c * s[-1] <= 1e-9 or a - b * c <= 0 or np.any(np.diff(q) <= 0):
        raise ValueError('The fitted ruler is not monotonic over the observed interval')
    residual = q - (a * s + b) / (1 + c * s)
    clicks = np.asarray(normalized.get('raw_click_points', normalized['points']), dtype=float)
    if clicks.shape != points.shape or not np.isfinite(clicks).all():
        raise ValueError('Invalid ruler observation')
    axis = np.asarray(fit['unit_px'])
    raw_delta = clicks - points[0]
    along_residual = raw_delta @ axis - (a * s + b) / (1 + c * s)
    off_line = np.abs(raw_delta @ [-axis[1], axis[0]])
    review = _ruler_click_review(normalized, along_residual, off_line, click_sigma_px)
    worst = max(review['points'], key=lambda row: row['normalized_error'])
    if worst['severity'] == 'error':
        raise RulerObservationError(normalized['id'], worst['point_index'], worst['along_px'],
                                    worst['off_line_px'], worst['limit_px'])
    return dict(fit, positive_direction_px=positive.tolist(), axis_sign=float(np.sign(direction)),
                click_sigma_px=click_sigma_px, residual_px=residual.tolist(), observation_review=review,
                fit_engine_version='ruler-geometric-click-family-v1', line=normalized)


def ruler_cross_axis_preset(line, *, click_sigma_px=1.):
    """Suggest a transverse ratio. An incomplete fit supplies only a display estimate."""
    line = normalize_line(line)
    if line is None:
        raise ValueError('A ruler with at least two points is required.')
    points = np.asarray(line['points'])
    direction = points[-1] - points[0]
    length = np.linalg.norm(direction)
    if length <= 1e-9:
        raise ValueError('The ruler direction is degenerate.')
    unit = direction / length
    try:
        fit = fit_ruler_line(line, positive_direction_px=direction, click_sigma_px=click_sigma_px)
        # The stored reference is the clicked first point (q=0), not the fitted
        # s=0 location (q=b). They differ after a noisy multi-tick least-squares fit.
        scale = bar_local_scale_at_pixel(fit, *points[0], clamp=False)
        provisional = False
    except ValueError:
        first_cm = _length_map(line).get(0)
        scale = float((points[1] - points[0]) @ unit / first_cm) if first_cm else math.nan
        provisional = True
    if not math.isfinite(scale) or scale <= 0:
        raise ValueError('A valid first interval is needed for the transverse estimate.')
    return dict(angle_deg=math.degrees(math.atan2(-unit[0], unit[1])), scale_px_per_cm=scale,
                reference_px=points[0].tolist(), provisional=provisional)


def ruler_line_calibration(line, *, positive_direction_px, click_sigma_px=1., explicit_projection=False):
    ruler = fit_ruler_line(line, positive_direction_px=positive_direction_px, click_sigma_px=click_sigma_px,
                           explicit_projection=explicit_projection)
    points = ruler['line']['points']
    mean = np.linalg.norm(np.subtract(points[-1], points[0])) / ruler['length_cm']
    return _DerivedCalibration(type='ruler_1d', space=DEFAULT_SPACE, lines=[ruler['line']], mean=float(mean),
                               geometry_engine_version=RULER_LINE, fit_engine_version=ruler['fit_engine_version'], ruler_fit=ruler,
                               positive_direction_px=ruler['positive_direction_px'], click_sigma_px=click_sigma_px,
                               diagnostics=dict(absolute_scale=True, line_count=1, length_count=len(points)-1,
                                                fit_status=ruler['type'], residual_px=ruler['residual_px'],
                                                ruler_observation_reviews=[ruler['observation_review']],
                                                review_reasons=ruler['observation_review']['review_reasons']))


def single_ruler_auto_mode(ruler, *, equal_cross_scale=True, reverse_direction=False):
    """Choose only after the measured ruler has passed its numerical fit.

    A manual transverse scale or a reversed along-axis convention must not be
    silently discarded by switching to the image-aligned Uniform model.
    """
    if ruler['ruler_fit']['type'] == 'uniform_1d' and equal_cross_scale and not reverse_direction:
        return 'uniform'
    return 'restricted'


def ruler_axis_positions(value, points):
    """Signed centimetres from the first tick, within the observed ruler and click band."""
    cal = normalize_calibration(value)
    points = np.asarray(points, dtype=float).reshape(-1, 2)
    if isinstance(cal, dict) and _INPUT_TO_SCALE in cal:
        cal, matrix = _calibration_view_parts(cal)
        points = _apply_matrix(matrix, points)
    ruler = cal['ruler_fit']
    direction = np.asarray(ruler['unit_px'])
    delta = points - ruler['origin_px']
    q = delta @ direction
    cross = delta @ [-direction[1], direction[0]]
    a, b, c = ruler['coeff']
    with np.errstate(divide='ignore', invalid='ignore'):
        s = (q - b) / (a - c * q)
    along_valid = (s >= -1e-9) & (s <= ruler['length_cm'] + 1e-9)
    if ruler.get('observation_review', {}).get('policy') == 'ruler_familywise_click_v1':
        # A geometric fit can place s=0/length slightly beyond an accepted clicked
        # endpoint (b need not be zero). Support is the observed pixel interval;
        # do not turn accepted endpoints into NaN or clip their metric values.
        line = ruler.get('line') or next((line for line in cal['lines']
            if line['id'] == ruler['line_id']), None)
        if line is not None:
            observed_q = (np.asarray(line['points'])[[0, -1]] - ruler['origin_px']) @ direction
            along_valid = (q >= min(observed_q) - 1e-9) & (q <= max(observed_q) + 1e-9)
    valid = (np.abs(cross) <= 3 * ruler['click_sigma_px']) & along_valid & np.isfinite(s)
    return np.where(valid, s * ruler['axis_sign'], np.nan)


def unreviewed_scale_evidence(lines, constraints, *, review=None, camera_fingerprint=None):
    lines = normalize_lines(lines)
    lengths = line_length_observations(lines)
    if not lines:
        return None
    diagnostics = dict(absolute_scale=bool(lengths), line_count=len(lines), length_count=len(lengths),
                       angle_count=len(constraints), fit_status='review_required' if lengths else 'no_absolute_length')
    diagnostics.update(review or {})
    result = _DerivedCalibration(type='scale_evidence', space=DEFAULT_SPACE, lines=lines, constraints=list(constraints),
                                 geometry_engine_version=SCALE_EVIDENCE, diagnostics=diagnostics,
                                 camera_geometry_fingerprint=camera_fingerprint)
    if lengths:
        result['mean'] = float(np.mean([obs['px_per_cm'] for obs in lengths]))
    return result


def restricted_ruler_calibration(ruler, *, cross_direction_px, cross_scale_px_per_cm,
                                 cross_scale_reference_px, pixel_corners):
    """Construct a plane conditional on a supplied cross-axis direction and scale."""
    cross = np.asarray(cross_direction_px, dtype=float).reshape(2)
    reference = np.asarray(cross_scale_reference_px, dtype=float).reshape(2)
    if not np.isfinite(cross).all() or not np.isfinite(reference).all() or np.linalg.norm(cross) <= 1e-12:
        raise ValueError('Invalid cross-axis direction or reference position')
    cross /= np.linalg.norm(cross)
    basis = np.column_stack((ruler['unit_px'], cross))
    if abs(np.linalg.det(basis)) <= 1e-6 or not math.isfinite(cross_scale_px_per_cm) or cross_scale_px_per_cm <= 0:
        raise ValueError('Cross-axis direction must be independent and its scale must be positive')
    px_to_qv = np.eye(3)
    px_to_qv[:2, :2] = np.linalg.inv(basis)
    px_to_qv[:2, 2] = -px_to_qv[:2, :2] @ ruler['origin_px']
    a, b, c = ruler['coeff']
    q_at_reference = px_to_qv[0, :2] @ reference + px_to_qv[0, 2]
    k = (a - c * q_at_reference) / cross_scale_px_per_cm
    sign = ruler['axis_sign']
    matrix = np.array([[0., k, 0.], [sign, 0., -b * sign], [-c, 0., a]]) @ px_to_qv
    roi = _measurement_polygon(pixel_corners)
    support = np.vstack((roi, ruler['line']['points'], reference))
    if len(roi) < 3 or not _same_projection_branch(matrix, support, ruler['origin_px']).all():
        raise ValueError('Restricted ruler plane crosses a projective horizon in the requested domain')
    return normalize_calibration(dict(type='homography' if c else 'affine', lines=[ruler['line']],
        matrix_px_to_cm=matrix.tolist(), geometry_engine_version=RULER_PLANE,
        measurement_roi_px=roi.tolist(), positive_direction_px=ruler['positive_direction_px'],
        cross_direction_px=cross.tolist(), cross_scale_px_per_cm=cross_scale_px_per_cm,
        cross_scale_reference_px=reference.tolist(), diagnostics=dict(fit_status='assumed_cross_axis',
            residual_px=ruler['residual_px'], click_sigma_px=ruler['click_sigma_px'],
            ruler_observation_reviews=[ruler.get('observation_review', {})],
            review_reasons=ruler.get('observation_review', {}).get('review_reasons', []))))


def fit_directional_scale(lines, measured, constraints, *, pixel_corners, requested='auto',
                          click_sigma_px=1., length_rel_tol=FIT_LENGTH_REL_TOL, angle_deg_tol=FIT_ANGLE_DEG_TOL,
                          reverse=False, cross=None, assumption_source=CONFIRMED_CROSS_AXIS):
    """Fit the reference ruler and test every retained length and angle against its plane."""
    main = parallel_ruler_reference(measured, angle_deg_tol)
    if main is None:
        raise ValueError('Ruler-based Scale requires measured parallel rulers.')
    direction = line_direction(main) * (-1 if reverse else 1)
    ruler = ruler_line_calibration(main, positive_direction_px=direction, click_sigma_px=click_sigma_px,
                                   explicit_projection=requested == 'restricted')
    ruler_reviews = [ruler['ruler_fit']['observation_review']]
    for check in measured:
        if check is not main:
            checked = fit_ruler_line(check, positive_direction_px=line_direction(check), click_sigma_px=click_sigma_px)
            ruler_reviews.append(checked['observation_review'])
    mode = (single_ruler_auto_mode(ruler, equal_cross_scale=cross is None, reverse_direction=reverse)
            if requested == 'auto' else requested)
    a, b, c = ruler['ruler_fit']['coeff']
    if cross is None:
        axis = line_direction(main)
        transverse = dict(cross_direction_px=[float(axis[1]), float(-axis[0])],
                          cross_scale_px_per_cm=bar_local_scale_at_pixel(ruler['ruler_fit'], *main['points'][0], clamp=False),
                          cross_scale_reference_px=main['points'][0])
        source = assumption_source
    else:
        transverse = cross
        source = MEASURED_CROSS_AXIS
    if mode == 'uniform':
        if c or cross is not None:
            raise ValueError('Measured intervals do not support Uniform.')
        cal = normalize_calibration(dict(type='uniform', mean=ruler['mean'],
            measurement_roi_px=_measurement_polygon(pixel_corners).tolist(), geometry_engine_version=UNIFORM_SCALE,
            uniform_basis='confirmed_isotropic'))
    else:
        cal = restricted_ruler_calibration(ruler['ruler_fit'], pixel_corners=pixel_corners, **transverse)
    lengths = line_length_observations(lines)
    matrix = planar_calibration_matrix(cal)
    for line in lines:
        if not _same_projection_branch(matrix, np.asarray(line['points']), main['points'][0]).all():
            raise ValueError(f"{line['id']}: the ruler crosses the projection horizon.")
    summary = _constraint_fit_summary(matrix, lengths, constraints, lines)
    _observation_review_limits(summary, matrix, lengths, constraints, lines,
                               click_sigma_px, length_rel_tol, angle_deg_tol)
    # The fitted primary ruler's interval residual is the difference between two
    # already reviewed tick residuals. It is not an independent third observation.
    # Propagate those same per-tick budgets, rather than failing the whole ruler
    # again under an unrelated per-interval 3-sigma cutoff. This exceptional path
    # is a conditional warning, never an independent accuracy claim. Other rulers
    # continue to test the reference plane with their ordinary observation limits.
    main_review = ruler['ruler_fit']['observation_review']
    for observation, result in zip(lengths, summary['length_residuals']):
        if result['line'] == main['id'] and result['severity'] == 'error' and result['predicted_cm'] is not None:
            index = result['segment']
            ends = np.asarray([observation['p0'], observation['p1']])
            mapped = _apply_matrix(matrix, ends)
            delta = mapped[1] - mapped[0]
            direction_cm = delta / np.linalg.norm(delta)
            jacobians = [_matrix_jacobian_px_to_cm(matrix, *point) for point in ends]
            if all(j is not None for j in jacobians):
                budget = sum(main_review['points'][index + offset]['limit_px'] *
                             np.linalg.norm(direction_cm @ jacobian)
                             for offset, jacobian in enumerate(jacobians))
                if math.isfinite(budget) and abs(result['error_cm']) <= budget:
                    result.update(base_limit_cm=result['limit_cm'], limit_cm=float(budget),
                                  normalized_error=float(abs(result['error_cm']) / budget),
                                  severity='warning', review_basis='shared_primary_tick_budget')
                    summary['review_reasons'].append('shared_ruler_interval_tolerance')
        if result['predicted_cm'] is None or result['severity'] == 'error':
            raise RulerLengthConflict(result['line'], result['segment'], result['expected_cm'],
                                      result['predicted_cm'] if result['predicted_cm'] is not None else math.nan)
    for result in summary['angle_residuals']:
        if result['predicted_deg'] is None or result['severity'] == 'error':
            raise RulerAngleConflict(result['line_a'], result['line_b'], result['expected_deg'],
                                     result['predicted_deg'] if result['predicted_deg'] is not None else math.nan,
                                     result['limit_deg'])
    cal.update(transverse, lines=lines, constraints=constraints, primary_ruler_id=main['id'],
               fit_engine_version=ruler['ruler_fit']['fit_engine_version'],
               cross_scale_assumption='equal_at_first_tick' if cross is None else 'measured',
               cross_scale_assumption_version='first-tick-v1' if cross is None else 'measured-v1',
               cross_scale_source=source, fit_tolerances=dict(click_sigma_px=click_sigma_px,
                   length_rel_tol=length_rel_tol, angle_deg_tol=angle_deg_tol))
    cal.setdefault('diagnostics', {}).update(
        absolute_scale=True, line_count=len(lines), length_count=len(lengths), angle_count=len(constraints),
        fit_status='confirmed_isotropic' if mode == 'uniform' else 'assumed_cross_axis',
        length_residuals=summary['length_residuals'], angle_residuals=summary['angle_residuals'],
        residual_policy=summary['residual_policy'],
        max_normalized_error=max([row['normalized_error'] for row in
            summary['length_residuals'] + summary['angle_residuals']] or [0.]),
        validation_level='conditional_ruler_observations' if 'shared_ruler_interval_tolerance' in
            summary['review_reasons'] else 'declared_ruler_assumption',
        ruler_observation_reviews=ruler_reviews,
        review_reasons=sorted(set(summary['review_reasons'] + [reason for review in ruler_reviews
                                                             for reason in review['review_reasons']])))
    return cal, mode


def scale_definition_fingerprint(value):
    # Historical evidence can contain NaN for an unmeasured length.
    payload = json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(',', ':'))
    return hashlib.sha256(payload.encode('ascii')).hexdigest()


def needs_directional_scale_compatibility(value):
    """Identify old incomplete-direction evidence, not explicitly defined 2-D fields.

    Old implicit Local field payloads with only parallel measured rulers lack
    independent transverse evidence. Explicit field definitions (including a
    fixed field with one ruler) and nonparallel metric observations stay saved.
    This is a compatibility policy, not a test of absolute physical accuracy.
    """
    if not isinstance(value, dict) or value.get('dimension_intent') == '1d_only':
        return False
    if value.get('type') in HISTORICAL_DIRECTIONAL_MODELS:
        return True
    if value.get('type') != 'local_field' or value.get('geometry_engine_version') is not None:
        return False
    if any(value.get(key) is not None for key in (
            'field_anchor_px', 'field_domain_px', 'field_softening_px',
            'matrix_px_to_cm', 'matrix', 'cross_direction_px',
            'cross_scale_px_per_cm', 'cross_scale_reference_px')):
        return False
    raw_lines = value.get('lines', value.get('bars')) or []
    lines = normalize_lines(raw_lines)
    measured = [line for line in lines if line.get('role') != 'direction_only' and _length_map(line)]
    # Incomplete implicit fields with a declared metric ruler must reach the
    # evidence checker rather than being accepted from a historical mean alone.
    metric_intent = any(isinstance(line, dict) and line.get('role') != 'direction_only' and (
        line.get('role') == 'metric_ruler' or any(k in line and line[k] is not None and
        not (isinstance(line[k], (list, tuple)) and len(line[k]) == 0)
        for k in ('length_cm', 'lengths_cm', 'segments_cm', 'segment_cm'))) for line in raw_lines)
    if not measured:
        return metric_intent
    return bool(all(line_direction(line) is not None for line in measured)
                and parallel_ruler_reference(measured) is not None)


def resolve_effective_scale_calibration(value, fallback=math.nan, *, image_size=None, camera_active=False,
                                        mode='analysis_compatibility'):
    """Load committed parameters for analysis; fit only in explicit upgrade_candidate mode."""
    if mode not in ('analysis_compatibility', 'saved', 'upgrade_candidate'):
        raise ValueError(f'Unknown Scale policy {mode!r}')
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            pass
    original = value if isinstance(value, dict) else {}
    model = original.get('type')
    if original.get('geometry_engine_version') not in SCALE_REVIEW_VERSIONS | {None}:
        return None, dict(status='unsupported_scale_version')
    directional = needs_directional_scale_compatibility(original)
    if mode != 'upgrade_candidate':
        if mode != 'saved' and directional:
            return None, dict(status='needs_scale_upgrade', saved_model=model,
                              reason='directional_model_requires_committed_2d_solution')
        normal = load_saved_calibration(value, fallback)
        if normal is None and original:
            return None, dict(status='needs_scale_upgrade', saved_model=model,
                              reason='missing_or_invalid_final_scale_parameters')
        return normal, dict(status='saved_model' if normal is not None else 'no_scale')
    if not directional:
        normal = normalize_calibration(value, fallback)
        return normal, dict(status='saved_model' if normal is not None else 'no_scale')

    lines = original.get('lines', original.get('bars')) or []
    constraints = [c for entry in original.get('constraints') or () if (c := normalize_constraint(entry)) is not None]
    if original.get('space', DEFAULT_SPACE) != DEFAULT_SPACE or _INPUT_TO_SCALE in original:
        return None, dict(status='missing_source_scale_reference')
    try:
        lines, measured = prepare_ruler_evidence(lines, constraints)
        if not measured:
            return unreviewed_scale_evidence(lines, constraints), dict(status='no_absolute_length')
        refs = {line.get('reference_frame') for line in lines}
        if camera_active and (None in refs or len(refs) != 1):
            return None, dict(status='missing_source_scale_reference')
        roi = original.get('measurement_roi_px')
        if roi is None:
            width, height = image_size or (None, None)
            width, height = _finite_float(width), _finite_float(height)
            if not (width > 0 and height > 0 and math.isfinite(width) and math.isfinite(height)):
                return None, dict(status='missing_measurement_area')
            roi = [[0., 0.], [width, 0.], [width, height], [0., height]]
        cross_keys = ('cross_direction_px', 'cross_scale_px_per_cm', 'cross_scale_reference_px')
        cross = None
        if any(key in original for key in cross_keys) and original.get('cross_scale_assumption') != 'equal_at_first_tick':
            cross = {key: original[key] for key in cross_keys}
        main = parallel_ruler_reference(measured)
        if main is None:
            return None, dict(status='insufficient_directional_evidence')
        axis = line_direction(main)
        reverse = np.dot(original.get('positive_direction_px', axis), axis) < 0
        cal, _ = fit_directional_scale(lines, measured, constraints, pixel_corners=roi,
            requested='restricted' if model == 'projective_1d' or cross is not None else 'auto',
            reverse=reverse, cross=cross, assumption_source=UPGRADE_CROSS_AXIS,
            click_sigma_px=float(original.get('click_sigma_px', 1.)))
    except RulerIntervalError as exc:
        return None, dict(status='incomplete_ruler_intervals', ruler_id=exc.ruler_id, intervals=list(exc.missing_segments))
    except RulerPointError as exc:
        return None, dict(status='missing_ruler_points', ruler_id=exc.ruler_id, points=list(exc.missing_points))
    except RulerAngleConflict as exc:
        return None, dict(status='ruler_review_required', reason='angle_constraint_conflict', detail=str(exc),
                          line_a=exc.line_a, line_b=exc.line_b, expected_deg=exc.expected_deg,
                          predicted_deg=exc.predicted_deg if math.isfinite(exc.predicted_deg) else None,
                          limit_deg=exc.limit_deg if math.isfinite(exc.limit_deg) else None)
    except (ValueError, KeyError, TypeError, ArithmeticError, np.linalg.LinAlgError) as exc:
        return None, dict(status='ruler_review_required', detail=str(exc))
    cal['original_scale_sha256'] = scale_definition_fingerprint(value)
    cal['original_scale_model'] = model
    for key in ('camera_geometry_fingerprint', 'excluded_lines', 'original_constraints', 'cross_scale_basis'):
        if key in original:
            cal[key] = copy.deepcopy(original[key])
    return cal, dict(status='derived_directional_scale',
                     review_reasons=cal.get('diagnostics', {}).get('review_reasons', []))


def calibration_lines(value: Any) -> list[dict[str, Any]]:
    cal = normalize_calibration(value)
    if not isinstance(cal, dict):
        return []
    return [copy.deepcopy(line) for line in cal.get("lines", []) if isinstance(line, dict)]


def calibration_bars(value: Any) -> list[dict[str, Any]]:
    """Backward-compatible alias."""
    return calibration_lines(value)


def calibration_constraints(value: Any) -> list[dict[str, Any]]:
    cal = normalize_calibration(value)
    if not isinstance(cal, dict):
        return []
    return [copy.deepcopy(c) for c in cal.get("constraints", []) if isinstance(c, dict)]


def calibration_type(value: Any) -> str:
    cal = normalize_calibration(value)
    if isinstance(cal, (int, float)):
        return "uniform"
    if isinstance(cal, dict):
        return str(cal.get("type", "local_field") or "local_field")
    return "none"


def calibration_mean_scale(value: Any, fallback: Any = math.nan) -> float:
    cal = normalize_calibration(value, fallback)
    if isinstance(cal, (int, float)):
        return float(cal)
    if isinstance(cal, dict):
        mean = _finite_float(cal.get("mean"))
        if math.isfinite(mean) and mean > 0:
            return float(mean)
        raw = cal.get("range")
        if isinstance(raw, (list, tuple)) and len(raw) >= 2:
            lo, hi = _finite_float(raw[0]), _finite_float(raw[1])
            if math.isfinite(lo) and math.isfinite(hi) and lo > 0 and hi > 0:
                return float((lo + hi) / 2.0)
    fb = _finite_float(fallback)
    return float(fb) if math.isfinite(fb) and fb > 0 else math.nan


def calibration_range(value: Any, fallback: Any = math.nan) -> tuple[float, float] | None:
    cal = normalize_calibration(value, fallback)
    if isinstance(cal, (int, float)):
        return float(cal), float(cal)
    if isinstance(cal, dict):
        raw = cal.get("range")
        if isinstance(raw, (list, tuple)) and len(raw) >= 2:
            lo, hi = _finite_float(raw[0]), _finite_float(raw[1])
            if math.isfinite(lo) and math.isfinite(hi) and lo > 0 and hi > 0:
                return min(lo, hi), max(lo, hi)
        mean = _finite_float(cal.get("mean"))
        if math.isfinite(mean) and mean > 0:
            return mean, mean
    return None


def calibration_display_text(value: Any, *, decimals: int = DISPLAY_DECIMALS) -> str:
    cal = normalize_calibration(value)
    if cal is None:
        return ""
    if isinstance(cal, (int, float)):
        return f"{float(cal):.{decimals}f}".rstrip("0").rstrip(".")
    bounds = calibration_range(cal)
    if bounds is None:
        return ""
    lo, hi = bounds
    if _effectively_uniform(np.asarray([lo, hi])):
        return f"{(lo + hi) / 2.0:.{decimals}f}".rstrip("0").rstrip(".")
    return f"[{lo:.{decimals}f}, {hi:.{decimals}f}]"


def calibration_diagnostics(value: Any) -> dict[str, Any]:
    cal = normalize_calibration(value)
    if isinstance(cal, (int, float)):
        return {
            "absolute_scale": True,
            "line_count": 0,
            "length_count": 0,
            "angle_count": 0,
            "affine_rank": 0,
            "affine_dof": 3,
            "homography_rank": 0,
            "homography_dof": 5,
            "condition": "Good",
        }
    if not isinstance(cal, dict):
        return {
            "absolute_scale": False,
            "line_count": 0,
            "length_count": 0,
            "angle_count": 0,
            "affine_rank": 0,
            "affine_dof": 3,
            "homography_rank": 0,
            "homography_dof": 5,
            "condition": "—",
        }
    diag = cal.get("diagnostics")
    if isinstance(diag, dict):
        return copy.deepcopy(diag)
    lines = calibration_lines(cal); cons = calibration_constraints(cal); lengths = line_length_observations(lines)
    return calibration_diagnostics_from_parts(lines, cons, lengths, selected_type=calibration_type(cal))


def _same_projection_branch(matrix, points, origin):
    row = matrix[2]
    reference = np.asarray(origin, dtype=float) @ row[:2] + row[2]
    denominator = points @ row[:2] + row[2]
    return denominator * np.sign(reference) > 1e-9 * max(1., abs(reference))


def calibration_to_json_value(value: Any, fallback_scale_px_per_cm: Any = math.nan) -> float | dict[str, Any] | None:
    """Persist the final numerical solution and the original evidence together.

    Called by Reviewer/upgrade after fitting. Analysis-loaded objects already
    carry the stored solution, so serializing a contract does not refit them.
    Final coefficients retain their double precision; rounding them and solving
    the rounded clicks again would change the accepted calibration on reload.
    """
    cal = normalize_calibration(value, fallback_scale_px_per_cm)
    if isinstance(cal, (int, float)):
        return float(cal)
    if not isinstance(cal, dict):
        return None
    out = _json_numbers({k: v for k, v in cal.items() if k != '_runtime_derived'})
    model = out['type']
    if model == 'local_field' and 'fitted_field_runs' not in out:
        out['fitted_field_runs'] = _json_numbers(_local_field_scale_fits(cal))
    elif model in ('projective_1d', 'ruler_1d') and 'fitted_line_runs' not in out:
        out['fitted_line_runs'] = _json_numbers([cal['ruler_fit']] if model == 'ruler_1d' else _metric_line_fits(cal))
    out['fit_result_version'] = FIT_RESULT_VERSION
    out.setdefault('fit_engine_version', 'scale-accepted-parameters-v1')
    return out


def _metric_line_fits(cal: dict[str, Any]) -> list[dict[str, Any]]:
    if 'fitted_line_runs' in cal:
        return copy.deepcopy(cal['fitted_line_runs'])
    fits: list[dict[str, Any]] = []
    for line in cal.get("lines", []) or []:
        fits.extend(line_metric_fits(line))
    return fits


def _fit_distance_to_run(fit: dict[str, Any], x: np.ndarray, y: np.ndarray) -> np.ndarray:
    ox, oy = [float(v) for v in fit["origin_px"]]
    ux, uy = [float(v) for v in fit["unit_px"]]
    # Clamp projection to the fitted run endpoints for distance weighting.
    u = (x - ox) * ux + (y - oy) * uy
    u0 = bar_u_at_cm(fit, 0.0); u1 = bar_u_at_cm(fit, float(fit["length_cm"]))
    lo, hi = min(u0, u1), max(u0, u1)
    uc = np.clip(u, lo, hi)
    qx = ox + uc * ux; qy = oy + uc * uy
    return np.hypot(x - qx, y - qy)


def _run_scale_array(fit: dict[str, Any], x: np.ndarray, y: np.ndarray) -> np.ndarray:
    ox, oy = [float(v) for v in fit["origin_px"]]
    ux, uy = [float(v) for v in fit["unit_px"]]
    a, b, c = [float(v) for v in fit["coeff"]]
    u = (x - ox) * ux + (y - oy) * uy
    den = u * c - a
    r = np.divide(b - u, den, out=np.full(np.broadcast(x, y).shape, np.nan), where=np.abs(den) > 1e-12)
    r = np.clip(r, 0.0, float(fit["length_cm"]))
    den2 = c * r + 1.0
    scale = np.divide(abs(a - b * c), den2 * den2, out=np.full(r.shape, np.nan), where=np.abs(den2) > 1e-12)
    scale[~np.isfinite(scale) | (scale <= 0)] = np.nan
    return scale


def calibration_local_scale_array(value: Any, x: Any, y: Any, fallback: Any = math.nan) -> np.ndarray:
    xx, yy = np.broadcast_arrays(np.asarray(x, dtype=float), np.asarray(y, dtype=float))
    cal = normalize_calibration(value, fallback)
    if isinstance(cal, (int, float)):
        return np.full(xx.shape, float(cal), dtype=float)
    if not isinstance(cal, dict):
        return np.full(xx.shape, np.nan, dtype=float)
    if _INPUT_TO_SCALE in cal:
        native, matrix = _calibration_view_parts(cal)
        p = np.column_stack((xx.ravel(), yy.ravel()))
        native_px = _apply_matrix(matrix, p)
        scales = calibration_local_scale_array(native, native_px[:, 0], native_px[:, 1], fallback)
        # Convert native px/cm to input px/cm using the Jacobian area ratio.
        den = p @ matrix[2, :2] + matrix[2, 2]
        with np.errstate(invalid='ignore', divide='ignore'):
            input_scale = scales * np.sqrt(np.abs(den ** 3 / np.linalg.det(matrix)))
        input_scale[~np.isfinite(native_px).all(axis=1)] = np.nan
        return input_scale.reshape(xx.shape)
    typ = calibration_type(cal)
    if typ in {'ruler_1d', 'scale_evidence'}:
        return np.full(xx.shape, np.nan, dtype=float)
    if typ == "projective_1d":
        frame = _projective_1d_basis(cal)
        if frame is not None:
            q, _v = _projective_1d_qv(frame, xx, yy)
            out = _projective_1d_scale_for_q(frame, q)
            mean = calibration_mean_scale(cal, fallback)
            out[~np.isfinite(out) | (out <= 0)] = mean
            return out
    if typ in {"uniform", "affine", "homography"} and cal.get("matrix_px_to_cm") is not None:
        H = np.asarray(cal["matrix_px_to_cm"], dtype=float)
        out = np.full(xx.shape, np.nan, dtype=float)
        it = np.nditer([xx, yy, out], op_flags=[["readonly"], ["readonly"], ["writeonly"]])
        for xv, yv, ov in it:
            pair = matrix_principal_px_per_cm(H, float(xv), float(yv))
            ov[...] = math.sqrt(pair[0] * pair[1]) if pair else math.nan
        out = it.operands[2]
        mean = calibration_mean_scale(cal, fallback)
        out[~np.isfinite(out) | (out <= 0)] = mean
        if cal.get('measurement_roi_px') is not None:
            inside = calibration_measurement_domain(cal, np.column_stack((xx.ravel(), yy.ravel())))
            out[~inside.reshape(out.shape)] = np.nan
        return out
    return _local_field_scale_array(cal, xx, yy, _local_field_scale_fits(cal),
                                    calibration_mean_scale(cal, fallback))


def _local_field_scale_fits(cal):
    if 'fitted_field_runs' in cal:
        return copy.deepcopy(cal['fitted_field_runs'])
    fits = _metric_line_fits(cal)
    # Include isolated known segments as local uniform runs.
    for line in cal.get("lines", []) or []:
        known = _length_map(line); pts = line.get("points", [])
        runs = line_metric_fits(line)
        covered = ({idx for fit in runs for idx in range(fit['start_point'], fit['end_point'])}
                   if cal.get('geometry_engine_version') == FIXED_LOCAL_FIELD
                   else {int(f['start_point']) for f in runs})
        for idx, cm in known.items():
            if idx in covered:
                continue
            p0, p1 = np.asarray(pts[idx], dtype=float), np.asarray(pts[idx + 1], dtype=float)
            vec = p1 - p0; pix = float(np.linalg.norm(vec))
            if pix <= 1e-12: continue
            unit = vec / pix
            fits.append({
                "type": "uniform_1d", "origin_px": p0.tolist(), "unit_px": unit.tolist(),
                "coeff": [pix / cm, 0.0, 0.0], "length_cm": cm,
            })
    return fits


def _local_field_scale_array(cal, xx, yy, fits, mean):
    if not fits:
        return np.full(xx.shape, mean, dtype=float)
    soft_px = float(cal.get('field_softening_px', 24.0))
    weighted = np.zeros(xx.shape, dtype=float); weights = np.zeros(xx.shape, dtype=float)
    for fit in fits:
        scale = _run_scale_array(fit, xx, yy)
        distance = _fit_distance_to_run(fit, xx, yy)
        weight = 1.0 / (soft_px * soft_px + distance * distance)
        valid = np.isfinite(scale) & (scale > 0) & np.isfinite(weight)
        weighted[valid] += scale[valid] * weight[valid]
        weights[valid] += weight[valid]
    out = np.divide(weighted, weights, out=np.full(xx.shape, mean, dtype=float), where=weights > 0)
    out[~np.isfinite(out) | (out <= 0)] = mean
    return out


def fixed_local_field(value, *, anchor_px, domain_px, softening_px=None):
    """Freeze an exploratory field's integration anchor and assess its domain numerically."""
    base = {k: v for k, v in value.items() if k not in {'geometry_engine_version', 'field_domain_review'}}
    native = normalize_calibration(base)
    if not isinstance(native, dict) or native['type'] != 'local_field' or not line_length_observations(native['lines']):
        raise ValueError('An exploratory field needs a saved local field with measured lengths')
    rect = np.asarray(domain_px, dtype=float).reshape(4)
    anchor = np.asarray(anchor_px, dtype=float).reshape(2)
    extent = rect[2:] - rect[:2]
    softening = float(np.min(extent) * .025 if softening_px is None else softening_px)
    if (not np.isfinite(rect).all() or not (extent > 0).all() or not np.isfinite(anchor).all()
            or not ((rect[:2] <= anchor) & (anchor <= rect[2:])).all() or not math.isfinite(softening) or softening <= 0):
        raise ValueError('Invalid integration anchor, measurement rectangle, or field softening distance')
    cal = _DerivedCalibration(native, geometry_engine_version=FIXED_LOCAL_FIELD,
                              field_anchor_px=anchor.tolist(), field_domain_px=rect.tolist(),
                              field_softening_px=softening)
    valid = _regular_field_domain(cal)
    cal['field_domain_review'] = 'sampled_no_fold' if valid else 'fold_or_invalid_derivative'
    cal['diagnostics'] = dict(cal.get('diagnostics', {}), fit_status='exploratory_fixed_field',
                              domain_status=cal['field_domain_review'])
    return cal


def _regular_field_domain(cal):
    rect = np.asarray(cal['field_domain_px'], dtype=float)
    extent = rect[2:] - rect[:2]
    softening = cal['field_softening_px']
    # Resolve features at the softening scale. Also check each queried point below.
    nx, ny = np.clip(np.ceil(extent / softening) + 1, 33, 129).astype(int)
    x, y = np.meshgrid(np.linspace(rect[0], rect[2], nx), np.linspace(rect[1], rect[3], ny))
    determinant = np.linalg.det(_field_jacobian(cal, np.column_stack((x.ravel(), y.ravel()))))
    return bool(np.isfinite(determinant).all() and (determinant > 1e-12).all())


def _field_jacobian(cal, points):
    rect = np.asarray(cal['field_domain_px'], dtype=float)
    step = max(1e-6, float(np.min(rect[2:] - rect[:2])) * 1e-5)
    x, y = np.eye(2) * step
    anchor = cal['field_anchor_px']
    batches = _local_field_integral(cal, np.concatenate((points + x, points - x, points + y, points - y)), anchor, 64)
    xp, xm, yp, ym = np.split(batches, 4)
    return np.stack(((xp - xm) / (2 * step), (yp - ym) / (2 * step)), axis=-1)


def _field_domain_mask(cal, points):
    rect = np.asarray(cal['field_domain_px'], dtype=float)
    return ((rect[:2] <= points) & (points <= rect[2:])).all(axis=1)


def calibration_local_scale(value: Any, x: Any, y: Any, fallback: Any = math.nan) -> float:
    arr = calibration_local_scale_array(value, np.asarray([_finite_float(x)]), np.asarray([_finite_float(y)]), fallback)
    return float(arr.reshape(-1)[0]) if arr.size else math.nan


def _integrate_axis(value: Any, start: float, end: float, fixed: float, *, horizontal: bool, samples: int = 48) -> float:
    if math.isclose(float(start), float(end), abs_tol=1e-12):
        return 0.0
    coords = np.linspace(float(start), float(end), max(8, int(samples)) + 1)
    if horizontal:
        sx = calibration_local_scale_array(value, coords, np.full(coords.shape, float(fixed)))
    else:
        sx = calibration_local_scale_array(value, np.full(coords.shape, float(fixed)), coords)
    inv = np.divide(1.0, sx, out=np.full_like(sx, np.nan), where=np.isfinite(sx) & (sx > 0))
    if not np.isfinite(inv).all():
        mean = calibration_mean_scale(value)
        return float((end - start) / mean) if math.isfinite(mean) and mean > 0 else math.nan
    return float(_trapezoid(inv, coords))


def pixel_to_metric(value: Any, x: Any, y: Any, *, origin_px: tuple[float, float] = (0.0, 0.0), samples: int = 48) -> tuple[float, float] | None:
    xf, yf = _finite_float(x), _finite_float(y)
    if not (math.isfinite(xf) and math.isfinite(yf)):
        return None
    cal = normalize_calibration(value)
    if cal is None:
        return None
    if isinstance(cal, dict) and cal['type'] in {'ruler_1d', 'scale_evidence'}:
        return None
    ox, oy = float(origin_px[0]), float(origin_px[1])
    if isinstance(cal, dict) and (_INPUT_TO_SCALE in cal or cal.get('geometry_engine_version') == FIXED_LOCAL_FIELD):
        point = pixels_to_metric(cal, np.array([[xf, yf]]), origin_px=(ox, oy), samples=samples)[0]
        return tuple(point) if np.isfinite(point).all() else None
    if isinstance(cal, (int, float)):
        return (float((xf - ox) / cal), float((yf - oy) / cal))
    typ = calibration_type(cal)
    if typ == "projective_1d":
        mapped = _projective_1d_pixel_to_metric(cal, np.asarray(xf), np.asarray(yf), origin_px=(ox, oy))
        if mapped is not None:
            mx, my = mapped
            xv = float(np.asarray(mx)); yv = float(np.asarray(my))
            return (xv, yv) if math.isfinite(xv) and math.isfinite(yv) else None
    if typ in {"uniform", "affine", "homography"} and cal.get("matrix_px_to_cm") is not None:
        point = pixels_to_metric(cal, np.array([[xf, yf]]), origin_px=(ox, oy))[0]
        return tuple(point) if np.isfinite(point).all() else None
    x_cm = _integrate_axis(cal, ox, xf, yf, horizontal=True, samples=samples)
    y_cm = _integrate_axis(cal, oy, yf, xf, horizontal=False, samples=samples)
    return (float(x_cm), float(y_cm)) if math.isfinite(x_cm) and math.isfinite(y_cm) else None


def pixels_to_metric(value: Any, xy: np.ndarray, *, origin_px: tuple[float, float] = (0.0, 0.0), samples: int = 32, chunk_size: int = 20000) -> np.ndarray:
    pts = np.asarray(xy, dtype=float)
    if pts.ndim != 2 or pts.shape[1] != 2:
        return np.empty((0, 2), dtype=float)
    cal = normalize_calibration(value)
    if isinstance(cal, (int, float)):
        return (pts - np.asarray(origin_px, dtype=float)) / float(cal)
    if not isinstance(cal, dict):
        return np.full(pts.shape, np.nan)
    if _INPUT_TO_SCALE in cal:
        native, matrix = _calibration_view_parts(cal)
        origin = _apply_matrix(matrix, np.asarray([origin_px]))[0]
        mapped = pixels_to_metric(native, _apply_matrix(matrix, pts), origin_px=tuple(origin), samples=samples,
                                  chunk_size=chunk_size)
        mapped[~_same_projection_branch(matrix, pts, origin_px)] = np.nan
        return mapped
    typ = calibration_type(cal)
    if typ in {'ruler_1d', 'scale_evidence'}:
        return np.full(pts.shape, np.nan)
    if typ == "projective_1d":
        mapped = _projective_1d_pixel_to_metric(cal, pts[:, 0], pts[:, 1], origin_px=origin_px)
        if mapped is not None:
            mx, my = mapped
            return np.column_stack([np.asarray(mx, dtype=float), np.asarray(my, dtype=float)])
    if typ in {"uniform", "affine", "homography"} and cal.get("matrix_px_to_cm") is not None:
        H = np.asarray(cal["matrix_px_to_cm"], dtype=float)
        mapped = _apply_matrix(H, pts)
        origin = _apply_matrix(H, np.asarray([origin_px], dtype=float))[0]
        mapped = mapped - origin
        mapped[~_same_projection_branch(H, pts, origin_px)] = np.nan
        if cal.get('measurement_roi_px') is not None:
            mapped[~calibration_measurement_domain(cal, pts)] = np.nan
        return mapped
    if cal.get('geometry_engine_version') == FIXED_LOCAL_FIELD:
        mapped = np.full(pts.shape, np.nan)
        if cal['field_domain_review'] != 'sampled_no_fold' or not _field_domain_mask(cal, np.asarray([origin_px]))[0]:
            return mapped
        inside = _field_domain_mask(cal, pts)
        if inside.any():
            supported, index = np.unique(np.vstack((origin_px, pts[inside])), axis=0, return_inverse=True)
            absolute = _local_field_integral(cal, supported, cal['field_anchor_px'], 64, chunk_size)
            jac = _field_jacobian(cal, supported)
            regular = np.isfinite(jac).all(axis=(1, 2)) & (np.linalg.det(jac) > 1e-12)
            index = index.ravel()
            origin_index, point_indices = index[0], index[1:]
            if regular[origin_index]:
                valid = regular[point_indices]
                mapped[np.flatnonzero(inside)[valid]] = absolute[point_indices[valid]] - absolute[origin_index]
        return mapped
    return _local_field_integral(cal, pts, origin_px, samples, chunk_size)


def _local_field_integral(cal, pts, origin_px, samples, chunk_size=20000):
    result = np.full(pts.shape, np.nan, dtype=float)
    ox, oy = float(origin_px[0]), float(origin_px[1])
    n = max(8, int(samples)); t = np.linspace(0.0, 1.0, n + 1)[None, :]
    fits = _local_field_scale_fits(cal)
    mean = calibration_mean_scale(cal)
    for start in range(0, len(pts), max(1, int(chunk_size))):
        block = pts[start : start + max(1, int(chunk_size))]
        x = block[:, 0:1]; y = block[:, 1:2]
        xp = ox + (x - ox) * t; yf = np.broadcast_to(y, xp.shape)
        sx = _local_field_scale_array(cal, xp, yf, fits, mean)
        invx = np.divide(1.0, sx, out=np.full_like(sx, np.nan), where=np.isfinite(sx) & (sx > 0))
        yp = oy + (y - oy) * t; xf = np.broadcast_to(x, yp.shape)
        sy = _local_field_scale_array(cal, xf, yp, fits, mean)
        invy = np.divide(1.0, sy, out=np.full_like(sy, np.nan), where=np.isfinite(sy) & (sy > 0))
        result[start:start+len(block), 0] = _trapezoid(invx, xp, axis=1)
        result[start:start+len(block), 1] = _trapezoid(invy, yp, axis=1)
    return result


def metrics_to_pixel(
    value: Any,
    metric_xy: np.ndarray,
    *,
    origin_px: tuple[float, float] = (0.0, 0.0),
    iterations: int = 12,
) -> np.ndarray:
    """Batch inverse mapping used by grid rendering."""
    target = np.asarray(metric_xy, dtype=float)
    if target.ndim != 2 or target.shape[1] != 2:
        return np.empty((0, 2), dtype=float)
    cal = normalize_calibration(value)
    if cal is None:
        return np.full(target.shape, np.nan, dtype=float)
    if isinstance(cal, dict) and cal['type'] in {'ruler_1d', 'scale_evidence'}:
        return np.full(target.shape, np.nan)
    origin = np.asarray(origin_px, dtype=float)
    if isinstance(cal, (int, float)):
        return origin + target * float(cal)
    if _INPUT_TO_SCALE in cal:
        native, matrix = _calibration_view_parts(cal)
        origin_native = _apply_matrix(matrix, origin.reshape(1, 2))[0]
        points = metrics_to_pixel(native, target, origin_px=tuple(origin_native), iterations=iterations)
        mapped = _apply_matrix(np.linalg.inv(matrix), points)
        mapped[~_same_projection_branch(matrix, mapped, origin)] = np.nan
        return mapped
    typ = calibration_type(cal)
    if typ == "projective_1d":
        mapped = _projective_1d_metric_to_pixel(
            cal, target[:, 0], target[:, 1], origin_px=(float(origin[0]), float(origin[1]))
        )
        if mapped is not None:
            return np.column_stack(mapped)
    if typ in {"uniform", "affine", "homography"} and cal.get("matrix_px_to_cm") is not None:
        H = np.asarray(cal["matrix_px_to_cm"], dtype=float)
        try:
            inverse = np.linalg.inv(H)
        except np.linalg.LinAlgError:
            return np.full(target.shape, np.nan, dtype=float)
        metric_origin = _apply_matrix(H, origin.reshape(1, 2))[0]
        points = _apply_matrix(inverse, target + metric_origin)
        points[~_same_projection_branch(H, points, origin)] = np.nan
        if cal.get('measurement_roi_px') is not None:
            points[~calibration_measurement_domain(cal, points)] = np.nan
        return points

    if cal.get('geometry_engine_version') == FIXED_LOCAL_FIELD:
        points = np.full(target.shape, np.nan)
        if cal['field_domain_review'] != 'sampled_no_fold' or not _field_domain_mask(cal, origin.reshape(1, 2))[0]:
            return points
        origin_jac = np.linalg.det(_field_jacobian(cal, origin.reshape(1, 2)))[0]
        if not math.isfinite(origin_jac) or origin_jac <= 1e-12:
            return points
        rect = np.asarray(cal['field_domain_px'], dtype=float)
        good = np.isfinite(target).all(axis=1)
        desired = target[good]
        guess = np.clip(origin + desired * calibration_mean_scale(cal), rect[:2], rect[2:])
        anchor = cal['field_anchor_px']
        datum = _local_field_integral(cal, origin.reshape(1, 2), anchor, 64)[0]
        pending = np.arange(len(guess))
        for _ in range(max(8, int(iterations))):
            j = _field_jacobian(cal, guess[pending])
            error = desired[pending] - (_local_field_integral(cal, guess[pending], anchor, 64) - datum)
            distance = np.linalg.norm(error, axis=1)
            refine = np.isfinite(distance) & (distance > 1e-7) & (np.linalg.det(j) > 1e-12)
            if not refine.any():
                break
            indices = pending[refine]
            step = np.linalg.solve(j[refine], error[refine, :, None])[..., 0]
            current = guess[indices]
            next_guess = np.clip(current + step, rect[:2], rect[2:])
            pending = indices[np.any(next_guess != current, axis=1)]
            guess[indices] = next_guess
            if not len(pending):
                break
        error = _local_field_integral(cal, guess, anchor, 64) - datum - desired
        determinant = np.linalg.det(_field_jacobian(cal, guess))
        valid = np.isfinite(error).all(axis=1) & (np.linalg.norm(error, axis=1) <= 1e-6) & (determinant > 1e-12)
        guess[~valid] = np.nan
        points[good] = guess
        return points

    mean = calibration_mean_scale(cal, 1.0)
    points = origin + target * mean
    for _ in range(max(4, int(iterations))):
        current = pixels_to_metric(cal, points, origin_px=(float(origin[0]), float(origin[1])), samples=16)
        error = target - current
        scale = calibration_local_scale_array(cal, points[:, 0], points[:, 1], mean)
        correction = error * scale[:, None]
        valid = np.isfinite(correction).all(axis=1)
        if not valid.any():
            break
        points[valid] += correction[valid]
        if float(np.nanmax(np.linalg.norm(correction[valid], axis=1))) < 1.0e-3:
            break
    points[~np.isfinite(points).all(axis=1)] = np.nan
    return points


def metric_to_pixel(value: Any, x_cm: Any, y_cm: Any, *, origin_px: tuple[float, float] = (0.0, 0.0), iterations: int = 36) -> tuple[float, float] | None:
    xc, yc = _finite_float(x_cm), _finite_float(y_cm)
    if not (math.isfinite(xc) and math.isfinite(yc)):
        return None
    mapped = metrics_to_pixel(
        value,
        np.asarray([[xc, yc]], dtype=float),
        origin_px=origin_px,
        iterations=max(4, min(20, int(iterations))),
    )
    if mapped.shape != (1, 2) or not np.isfinite(mapped[0]).all():
        return None
    return float(mapped[0, 0]), float(mapped[0, 1])


def axis_offset_cm(value: Any, origin_coord_px: float, target_coord_px: float, fixed_coord_px: float, *, horizontal: bool, samples: int = 64) -> float:
    cal = normalize_calibration(value)
    if isinstance(cal, dict) and cal['type'] in {'ruler_1d', 'scale_evidence'}:
        return math.nan
    if isinstance(cal, dict) and calibration_type(cal) == "projective_1d":
        if horizontal:
            p0 = pixel_to_metric(cal, origin_coord_px, fixed_coord_px, origin_px=(origin_coord_px, fixed_coord_px))
            p1 = pixel_to_metric(cal, target_coord_px, fixed_coord_px, origin_px=(origin_coord_px, fixed_coord_px))
            return float(p1[0] - p0[0]) if p0 is not None and p1 is not None else math.nan
        p0 = pixel_to_metric(cal, fixed_coord_px, origin_coord_px, origin_px=(fixed_coord_px, origin_coord_px))
        p1 = pixel_to_metric(cal, fixed_coord_px, target_coord_px, origin_px=(fixed_coord_px, origin_coord_px))
        return float(p1[1] - p0[1]) if p0 is not None and p1 is not None else math.nan
    if isinstance(cal, dict) and calibration_type(cal) in {"affine", "homography"} and cal.get("matrix_px_to_cm") is not None:
        if horizontal:
            p0 = pixel_to_metric(cal, origin_coord_px, fixed_coord_px, origin_px=(origin_coord_px, fixed_coord_px))
            p1 = pixel_to_metric(cal, target_coord_px, fixed_coord_px, origin_px=(origin_coord_px, fixed_coord_px))
        else:
            p0 = pixel_to_metric(cal, fixed_coord_px, origin_coord_px, origin_px=(fixed_coord_px, origin_coord_px))
            p1 = pixel_to_metric(cal, fixed_coord_px, target_coord_px, origin_px=(fixed_coord_px, origin_coord_px))
        if p0 is None or p1 is None:
            return math.nan
        sign = 1.0 if float(target_coord_px) >= float(origin_coord_px) else -1.0
        return sign * math.hypot(float(p1[0]-p0[0]), float(p1[1]-p0[1]))
    return _integrate_axis(cal, float(origin_coord_px), float(target_coord_px), float(fixed_coord_px), horizontal=horizontal, samples=samples)


def axis_pixel_for_offset_cm(value: Any, origin_coord_px: float, target_cm: float, fixed_coord_px: float, lower_px: float, upper_px: float, *, horizontal: bool, iterations: int = 32) -> float:
    cal = normalize_calibration(value)
    if cal is None:
        return math.nan
    target = float(target_cm); origin = float(origin_coord_px)
    if abs(target) <= 1e-12:
        return origin
    lo_bound, hi_bound = sorted((float(lower_px), float(upper_px)))
    if target > 0: lo, hi = max(origin, lo_bound), hi_bound
    else: lo, hi = lo_bound, min(origin, hi_bound)
    if hi < lo: return math.nan
    flo = axis_offset_cm(cal, origin, lo, fixed_coord_px, horizontal=horizontal) - target
    fhi = axis_offset_cm(cal, origin, hi, fixed_coord_px, horizontal=horizontal) - target
    if not (math.isfinite(flo) and math.isfinite(fhi)) or flo*fhi > 0: return math.nan
    for _ in range(max(8, int(iterations))):
        mid = (lo+hi)/2
        fm = axis_offset_cm(cal, origin, mid, fixed_coord_px, horizontal=horizontal, samples=36) - target
        if not math.isfinite(fm): return math.nan
        if abs(fm) <= 1e-7: return float(mid)
        if flo*fm <= 0: hi, fhi = mid, fm
        else: lo, flo = mid, fm
    return float((lo+hi)/2)


def axis_ticks(calibration, origin: float, fixed: float, extent: float, step_cm: float, *,
               horizontal: bool, minimum: float = 0.) -> list[tuple[float, float]]:
    """Locate all visible ticks on one image axis, evaluating each trial in a batch."""
    scalar = isinstance(calibration, (int, float))
    if scalar:
        first_cm, last_cm = (minimum - origin) / calibration, (extent - origin) / calibration
    else:
        first_cm = axis_offset_cm(calibration, origin, minimum, fixed, horizontal=horizontal)
        last_cm = axis_offset_cm(calibration, origin, extent, fixed, horizontal=horizontal)
    if not (math.isfinite(first_cm) and math.isfinite(last_cm)):
        return []
    first = math.ceil(min(first_cm, last_cm) / step_cm)
    last = math.floor(max(first_cm, last_cm) / step_cm)
    # Near a projective horizon the metric extent can greatly exceed the image resolution.
    capacity = max(1, math.ceil(extent - minimum) + 1)
    stride = max(1, (last - first + capacity) // capacity)
    indices = range(-(-first // stride) * stride, last + 1, stride)
    sign = 1 if horizontal else -1
    if scalar:
        return [(origin + n * step_cm * calibration, sign * n * step_cm) for n in indices if n]

    targets = np.asarray([n * step_cm for n in indices if n], dtype=float)
    if not targets.size:
        return []
    # Match the single-tick solver's brackets, including when the origin is off screen.
    lo = np.where(targets > 0, max(minimum, origin), minimum)
    hi = np.where(targets < 0, min(extent, origin), extent)
    lo_cm = np.where(lo == origin, 0., first_cm)
    hi_cm = np.where(hi == origin, 0., last_cm)
    valid = (lo <= hi) & (targets >= np.minimum(lo_cm, hi_cm)) & (targets <= np.maximum(lo_cm, hi_cm))
    targets, lo, hi, lo_cm, hi_cm = (a[valid] for a in (targets, lo, hi, lo_cm, hi_cm))
    if not targets.size:
        return []
    axis = 0 if horizontal else 1
    origin_xy = (origin, fixed) if horizontal else (fixed, origin)
    matrix_model = calibration.get("matrix_px_to_cm") is not None
    points = np.full((len(targets), 2), float(fixed))
    for iteration in range(38):
        # Interpolation converges quickly on smooth rulers. Bisection bounds the
        # remaining error even on a steep local scale field.
        if iteration < 6:
            fraction = np.divide(targets - lo_cm, hi_cm - lo_cm, out=np.full_like(lo, .5), where=lo_cm != hi_cm)
            pos = lo + np.clip(fraction, 0., 1.) * (hi - lo)
        else:
            pos = (lo + hi) * .5
        points[:, axis] = pos
        metric = pixels_to_metric(calibration, points, origin_px=origin_xy, samples=36)
        distances = (np.copysign(np.hypot(metric[:, 0], metric[:, 1]), pos - origin)
                     if matrix_model else metric[:, axis])
        done = np.abs(distances - targets) <= 1e-7
        finite = np.isfinite(distances)
        if np.all(done | ~finite):
            break
        same_side = (distances < targets) == (lo_cm < targets)
        lo, lo_cm = np.where(done | same_side, pos, lo), np.where(done | same_side, distances, lo_cm)
        hi, hi_cm = np.where(done | ~same_side, pos, hi), np.where(done | ~same_side, distances, hi_cm)
        lo[~finite] = hi[~finite] = np.nan
    return [(float(p), float(sign * t)) for p, t in zip(pos[finite], targets[finite])]


def axis_distance_cm(value: Any, x: float, y: float, target_coord_px: float, *, horizontal: bool, samples: int = 36) -> float:
    d = axis_offset_cm(value, x if horizontal else y, target_coord_px, y if horizontal else x, horizontal=horizontal, samples=samples)
    return abs(float(d)) if math.isfinite(d) else math.nan


def frame_relative_bounds_cm(value: Any, x: float, y: float, frame_width_px: float, frame_height_px: float) -> tuple[float, float, float, float]:
    return (
        -axis_distance_cm(value, x, y, 0.0, horizontal=True),
        axis_distance_cm(value, x, y, frame_width_px, horizontal=True),
        -axis_distance_cm(value, x, y, 0.0, horizontal=False),
        axis_distance_cm(value, x, y, frame_height_px, horizontal=False),
    )


def local_size_cm(value: Any, x: Any, y: Any, width_px: Any, height_px: Any) -> tuple[float, float]:
    cal = normalize_calibration(value)
    H = planar_calibration_matrix(cal)
    if H is not None:
        J = _matrix_jacobian_px_to_cm(H, _finite_float(x), _finite_float(y))
        if J is not None:
            vx = J @ np.asarray([_finite_float(width_px), 0.0]); vy = J @ np.asarray([0.0, _finite_float(height_px)])
            return float(np.linalg.norm(vx)), float(np.linalg.norm(vy))
    s = calibration_local_scale(cal, x, y)
    return (_finite_float(width_px)/s, _finite_float(height_px)/s) if math.isfinite(s) and s > 0 else (math.nan, math.nan)


def nice_tick_step_cm(px_per_cm: float, screen_scale: float = 1.0, target_px: float = 65.0) -> float:
    effective = max(1e-9, float(px_per_cm) * max(1e-9, float(screen_scale)))
    raw = max(1e-9, float(target_px) / effective)
    exponent = math.floor(math.log10(raw)); base = 10.0**exponent; fraction = raw/base
    nice = 1.0 if fraction <= 1 else 2.0 if fraction <= 2 else 5.0 if fraction <= 5 else 10.0
    return float(nice*base)


def _clip_half_plane(polygon, distances):
    clipped = []
    for a, b, da, db in zip(polygon, np.roll(polygon, -1, axis=0), distances, np.roll(distances, -1)):
        if da >= 0:
            clipped.append(a)
        if (da >= 0) != (db >= 0) and da != 0 and db != 0:
            clipped.append(a + (b - a) * (da / (da - db)))
    return np.asarray(clipped, dtype=float).reshape(-1, 2)


def clip_projection_branch(polygon, matrix, origin):
    """Retain the piece with the chosen sign, at a safe distance from its pole."""
    row = np.asarray(matrix, dtype=float)[2]
    reference = np.asarray(origin) @ row[:2] + row[2]
    polygon = np.asarray(polygon, dtype=float).reshape(-1, 2)
    if not math.isfinite(reference) or abs(reference) <= 1e-9 or not len(polygon):
        return np.empty((0, 2))
    distances = (polygon @ row[:2] + row[2]) * np.sign(reference)
    threshold = 2e-9 * max(1., abs(reference))
    return _clip_half_plane(polygon, distances - threshold)


def _clip_grid_polygon(polygon, domain):
    """Intersect the visible polygon with the saved convex support."""
    edges = np.roll(domain, -1, axis=0) - domain
    side = np.sign(edges[0, 0] * edges[1, 1] - edges[0, 1] * edges[1, 0])
    for origin, edge in zip(domain, edges):
        if len(polygon) < 3:
            break
        relative = polygon - origin
        distances = side * (edge[0] * relative[:, 1] - edge[1] * relative[:, 0])
        polygon = _clip_half_plane(polygon, distances)
    return polygon


def calibration_observation_hull(value):
    """Convex extent of the points used in the fit. A ruler can have a line hull."""
    import cv2

    lines = calibration_lines(value)
    points = [point for line in lines for point in line['points']]
    if not points:
        return []
    return cv2.convexHull(np.asarray(points, dtype=np.float32)).reshape(-1, 2).tolist()


def clip_calibration_roi(value, polygon):
    """Clip a reference-space polygon to the plane's declared measurement ROI."""
    cal = normalize_calibration(value)
    polygon = np.asarray(polygon, dtype=float).reshape(-1, 2)
    if not isinstance(cal, dict) or cal.get('measurement_roi_px') is None:
        return polygon
    roi = _measurement_polygon(cal['measurement_roi_px'])
    if _INPUT_TO_SCALE in cal:
        to_input = np.linalg.inv(np.asarray(cal[_INPUT_TO_SCALE], dtype=float))
        if not _same_projection_branch(to_input, roi, roi[0]).all():
            return np.empty((0, 2))
        roi = _apply_matrix(to_input, roi)
    return _clip_grid_polygon(polygon, roi)


def grid_display_polygon(value, polygon, origin, scope='canvas'):
    """Restrict display by math, and by scientific or observation support only on request."""
    cal = normalize_calibration(value)
    polygon = np.asarray(polygon, dtype=float).reshape(-1, 2)
    if scope == 'measurement':
        polygon = clip_calibration_roi(cal, polygon)
    elif scope == 'evidence':
        hull = calibration_observation_hull(cal)
        if len(hull) < 3:
            return np.empty((0, 2))
        if isinstance(cal, dict) and _INPUT_TO_SCALE in cal:
            inverse = np.linalg.inv(cal[_INPUT_TO_SCALE])
            if not _same_projection_branch(inverse, np.asarray(hull), hull[0]).all():
                return np.empty((0, 2))
            hull = _apply_matrix(inverse, np.asarray(hull))
        polygon = _clip_grid_polygon(polygon, np.asarray(hull))
    if isinstance(cal, dict) and _INPUT_TO_SCALE in cal:
        polygon = clip_projection_branch(polygon, cal[_INPUT_TO_SCALE], origin)
    plane = planar_calibration_matrix(cal)
    if plane is not None:
        if not np.isfinite(planar_metric_points(cal, [origin], origin)).all():
            return np.empty((0, 2))
        polygon = clip_projection_branch(polygon, plane, origin)
    return polygon


def _planar_grid_segments(polygon, xs, ys):
    """Clip metric grid lines to the projected viewport before inverse mapping."""
    next_points = np.roll(polygon, -1, axis=0)
    for axis, ticks in enumerate((xs, ys)):
        for tick in ticks:
            a, b = polygon[:, axis] - tick, next_points[:, axis] - tick
            crossing = ((a < 0) & (b > 0)) | ((a > 0) & (b < 0))
            fraction = a[crossing] / (a[crossing] - b[crossing])
            points = np.vstack((polygon[a == 0], polygon[crossing]
                                + fraction[:, None] * (next_points - polygon)[crossing]))
            if len(points) >= 2:
                along = points[:, 1 - axis]
                if along.min() < along.max():
                    yield points[[along.argmin(), along.argmax()]]


def adaptive_grid_segments(lines, project, tolerance):
    """Bisect curved segments and mixed-validity boundaries in batches."""
    source = np.vstack(lines)
    mapped = project(source)
    boundaries = np.cumsum([len(line) for line in lines])[:-1]
    indices = np.setdiff1d(np.arange(len(source)-1), boundaries-1, assume_unique=True)
    for _ in range(7):
        mids = (source[indices]+source[indices+1])/2
        mid = project(mids)
        left, right = mapped[indices], mapped[indices+1]
        finite = np.column_stack([np.isfinite(v).all(axis=1) for v in (left, mid, right)])
        error = np.linalg.norm(mid-(left+right)/2, axis=1)
        refine = (finite.any(axis=1) & ~finite.all(axis=1)) | (error > tolerance)
        if not refine.any():
            break
        indices = indices[refine]
        insert = indices + 1
        source = np.insert(source, insert, mids[refine], axis=0)
        mapped = np.insert(mapped, insert, mid[refine], axis=0)
        boundaries += np.searchsorted(insert, boundaries)
        starts = indices + np.arange(len(indices))
        indices = np.column_stack((starts, starts+1)).ravel()
    result = []
    for block in np.split(mapped, boundaries):
        finite = np.isfinite(block).all(axis=1)
        for run in np.split(block, np.flatnonzero(finite[1:] != finite[:-1])+1):
            if len(run) >= 2 and np.isfinite(run[0]).all():
                result.append(run.tolist())
    return result


def _bounded_planar_ticks(lower, upper, centre, step, limit):
    """Use wider multiples near a pole without losing the ordinary grid farther away."""
    lo, hi = math.ceil(lower / step), math.floor(upper / step)
    if hi - lo < limit:
        return np.arange(lo, hi + 1, dtype=float) * step
    middle = round(centre / step)
    radius = max(2, limit // 6)
    extent = max(hi - middle, middle - lo)
    shells = max(1, (extent // radius).bit_length())
    per_shell = max(1, (limit - 2 * radius - 1) // (2 * shells))
    levels = set(range(max(lo, middle - radius), min(hi, middle + radius) + 1))
    for index in range(shells):
        start, stop = radius << index, radius << (index + 1)
        stride = 1 << max(0, (max(1, (stop - start + per_shell - 1) // per_shell) - 1).bit_length())
        for a, b in ((middle - stop, middle - start - 1), (middle + start + 1, middle + stop)):
            a, b = max(a, lo), min(b, hi)
            levels.update(range(-(-a // stride) * stride, b + 1, stride))
    return np.asarray(sorted(levels), dtype=float) * step


def origin_axis_rotation(calibration, origin, endpoint, *, y_axis=False, y_up=False):
    """Express a free two-point vector in the metric plane, independently of its datum."""
    if isinstance(calibration, dict) and calibration.get('type') in ('ruler_1d', 'scale_evidence'):
        return None
    if calibration is None:
        direction = np.subtract(endpoint, origin)
    elif planar_calibration_matrix(calibration) is not None:
        direction = planar_metric_points(calibration, [endpoint], origin)[0]
    else:
        direction = pixels_to_metric(calibration, [endpoint], origin_px=origin)[0]
    norm = np.linalg.norm(direction)
    if not np.isfinite(norm) or norm < 1e-12:
        return None
    x, y = direction / norm
    if y_axis:
        x, y = (-y, x) if y_up else (y, -x)
    return np.array([[x, y], [y, -x] if y_up else [-y, x]])


def grid_polylines(
    value: Any,
    width_px: float,
    height_px: float,
    *,
    origin_px: tuple[float, float] = (0.0, 0.0),
    grid_cm: float = 5.0,
    samples: int = 33,
    max_lines: int = 300,
    axis_rotation=None,
    pixel_corners: np.ndarray | None = None,
    scope: str = 'canvas',
) -> list[list[list[float]]]:
    """Return a metric grid in calibration pixel space.

    ``projective_1d`` is extended to a neutral 2-D preview/measurement plane:
    entered perspective variation is used only along the calibration line and
    the unobserved cross direction is treated as an equal-depth strip.  For a
    near-vertical ruler this keeps metric rows parallel to the Axis X direction
    while their pixel width changes with the entered scale gradient.  The grid
    therefore exposes the approximation rather than hiding the unconstrained
    dimension.
    """
    cal = normalize_calibration(value)
    step = _finite_float(grid_cm)
    if cal is None or not math.isfinite(step) or step <= 0:
        return []
    if isinstance(cal, dict) and cal['type'] == 'scale_evidence':
        return []
    w, h = max(1.0, float(width_px)), max(1.0, float(height_px))
    ox, oy = float(origin_px[0]), float(origin_px[1])
    if pixel_corners is None:
        pixel_corners = np.array([[0., 0.], [w, 0.], [w, h], [0., h]])
    pixel_corners = np.asarray(pixel_corners, dtype=float)
    if isinstance(cal, dict) and cal['type'] == 'ruler_1d':
        # Only longitudinal distance is known. Cross-lines are visual guides.
        native, view = _calibration_view_parts(cal) if _INPUT_TO_SCALE in cal else (cal, np.eye(3))
        fit = native['ruler_fit']
        unit = np.asarray(fit['unit_px'])
        basis = np.array([unit, [-unit[1], unit[0]]])
        start = np.asarray(fit['origin_px'])
        polygon = (_apply_matrix(view, pixel_corners) - start) @ basis.T
        length = fit['length_cm']
        a, b, c = fit['coeff']
        along = np.dot(_apply_matrix(view, [[ox, oy]])[0] - start, unit)
        shift = (along-b)/(a-c*along) if abs(a-c*along) > 1e-12 else 0.
        if not 0 <= shift <= length:
            shift = 0.
        step *= max(1, math.ceil(length / step / max(1, max_lines-1)))
        ticks = np.arange(math.ceil(-shift/step), math.floor((length-shift)/step)+1)*step + shift
        positions = (a*ticks+b)/(1+c*ticks)
        inverse = np.linalg.inv(view)
        return [_apply_matrix(inverse, start + line @ basis).tolist()
                for line in _planar_grid_segments(polygon, positions, ())]
    plane = planar_calibration_matrix(cal)
    pixel_corners = grid_display_polygon(cal, pixel_corners, (ox, oy), scope)
    if len(pixel_corners) < 3:
        return []
    boundary_cal, boundary_origin = cal, (ox, oy)
    if isinstance(cal, dict):
        view_matrix = np.asarray(cal.get(_INPUT_TO_SCALE, np.eye(3)), dtype=float)
        if cal.get('geometry_engine_version') == FIXED_LOCAL_FIELD:
            if _INPUT_TO_SCALE in cal:
                boundary_cal, _ = _calibration_view_parts(cal)
                boundary_origin = _apply_matrix(view_matrix, np.array([[ox, oy]]))[0]
            domain = cal['field_domain_px']
            x0, y0, x1, y1 = domain
            field = np.array([[x0, y0], [x1, y0], [x1, y1], [x0, y1]])
            pixel_corners = _clip_grid_polygon(_apply_matrix(view_matrix, pixel_corners), field)
            if len(pixel_corners) < 3:
                return []
            pixel_corners = np.clip(pixel_corners, domain[:2], domain[2:])
    boundary = pixel_corners
    if plane is None:
        # A non-uniform calibration can reach its extrema between two corners.
        t = np.linspace(0., 1., max(2, int(samples)))[:, None, None]
        boundary = pixel_corners + t * (np.roll(pixel_corners, -1, axis=0) - pixel_corners)
    metric_boundary = (planar_metric_points(cal, boundary, (ox, oy)) if plane is not None
                       else pixels_to_metric(boundary_cal, boundary.reshape(-1, 2), origin_px=boundary_origin))
    if axis_rotation is not None:
        metric_boundary = metric_boundary @ np.asarray(axis_rotation).T
    valid = metric_boundary[np.isfinite(metric_boundary).all(axis=1)]
    if len(valid) == 0 or (plane is not None and len(valid) != len(pixel_corners)):
        return []
    xmin, ymin = np.min(valid, axis=0)
    xmax, ymax = np.max(valid, axis=0)
    # Bound the number of lines before allocating, including near a perspective vanishing line.
    span = float(xmax - xmin) + float(ymax - ymin)
    if not math.isfinite(span):
        return []
    ratio = span / max(1, max_lines - 2) / step
    if not math.isfinite(ratio):
        return []
    if plane is not None and ratio > 1:
        centre = planar_metric_points(cal, [pixel_corners.mean(axis=0)], (ox, oy))[0]
        if axis_rotation is not None:
            centre = np.asarray(axis_rotation) @ centre
        xs = _bounded_planar_ticks(xmin, xmax, centre[0], step, max(4, max_lines // 2))
        ys = _bounded_planar_ticks(ymin, ymax, centre[1], step, max(4, max_lines // 2))
    else:
        step *= max(1, math.ceil(ratio))
        xs = np.arange(math.ceil(xmin / step), math.floor(xmax / step) + 1, dtype=float) * step
        ys = np.arange(math.ceil(ymin / step), math.floor(ymax / step) + 1, dtype=float) * step

    if plane is not None:
        metric_lines = list(_planar_grid_segments(valid, xs, ys))
    else:
        n = max(2, int(samples))
        y_samples = np.linspace(ymin, ymax, n)
        x_samples = np.linspace(xmin, xmax, n)
        metric_lines = [np.column_stack([np.full(n, xv), y_samples]) for xv in xs]
        metric_lines.extend(np.column_stack([x_samples, np.full(n, yv)]) for yv in ys)
    if not metric_lines:
        return []
    if axis_rotation is not None:
        metric_lines = [line @ axis_rotation for line in metric_lines]
    if plane is None:
        return adaptive_grid_segments(metric_lines, lambda pts: metrics_to_pixel(cal, pts, origin_px=(ox, oy)), .45)
    try:
        inverse = np.linalg.inv(plane)
    except np.linalg.LinAlgError:
        return []
    metric_origin = _apply_matrix(plane, np.array([[ox, oy]]))[0]
    target = np.vstack(metric_lines)
    mapped = _apply_matrix(inverse, target + metric_origin)
    round_trip = planar_metric_points(cal, mapped, (ox, oy))
    checked = np.isfinite(mapped).all(axis=1) & np.isclose(round_trip, target, rtol=1e-6, atol=1e-7).all(axis=1)
    return mapped.reshape(-1, 2, 2)[checked.reshape(-1, 2).all(axis=1)].tolist()

# Backward compatibility for old caller constant; new lines intentionally have
# no default real length.
DEFAULT_BAR_CM = math.nan

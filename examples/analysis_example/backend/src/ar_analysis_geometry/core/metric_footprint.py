"""Measure the observed image footprint in the same coordinate chart as tracks."""

from dataclasses import dataclass

import numpy as np
import shapely
from shapely.geometry import MultiPolygon, Polygon, box, shape


class FootprintError(ValueError):
    """The projection cannot support a boundary or area estimate."""


@dataclass(frozen=True)
class MetricFootprint:
    measured: Polygon | MultiPolygon | None
    visible: Polygon | MultiPolygon | None
    status: str


def polygon_parts(geometry):
    if isinstance(geometry, Polygon):
        return [] if geometry.is_empty else [geometry]
    return [part for group in getattr(geometry, 'geoms', ()) for part in polygon_parts(group)]


def _polygonal(geometry):
    parts = polygon_parts(geometry)
    return parts[0] if len(parts) == 1 else MultiPolygon(parts)


def _ring_coordinates(ring, project, tolerance, max_length_px):
    source = np.asarray(ring.coords, dtype=float)
    metric = project(source)
    pending = np.arange(len(source) - 1)
    fractions = np.array([.25, .5, .75])[None, :, None]
    for step in range(13):
        start, span = source[pending], source[pending + 1] - source[pending]
        probes = project((start[:, None, :] + span[:, None, :] * fractions).reshape(-1, 2))
        probes = probes.reshape(-1, 3, 2)
        left, right = metric[pending], metric[pending + 1]
        if not np.isfinite(probes).all() or not np.isfinite(metric).all():
            raise FootprintError('invalid_boundary_projection')
        chord = right - left
        relative = probes - left[:, None, :]
        length2 = np.sum(chord * chord, axis=1)
        along = np.divide(np.einsum('ijk,ik->ij', relative, chord), length2[:, None],
                          out=np.zeros((len(chord), 3)), where=length2[:, None] > 0)
        error = np.linalg.norm(relative - along.clip(0., 1.)[:, :, None] * chord[:, None, :], axis=2)
        refine = (error.max(axis=1) > tolerance) | (np.linalg.norm(span, axis=1) > max_length_px)
        if not refine.any():
            return metric
        pending = pending[refine]
        if step == 12 or len(source) + len(pending) > 32768:
            raise FootprintError('boundary_sampling_limit')
        insert = pending + 1
        source = np.insert(source, insert, (source[pending] + source[insert]) / 2, axis=0)
        metric = np.insert(metric, insert, probes[refine, 1], axis=0)
        starts = pending + np.arange(len(pending))
        pending = np.column_stack((starts, starts + 1)).ravel()


def _review_interior(polygon, project, inverse):
    x0, y0, x1, y1 = polygon.bounds
    step = max(1.e-5, min(x1 - x0, y1 - y0) * 1.e-5)
    grid = np.stack(np.meshgrid(np.linspace(x0, x1, 7)[1:-1],
                                np.linspace(y0, y1, 7)[1:-1]), axis=-1).reshape(-1, 2)
    points = np.vstack((grid[shapely.contains_xy(polygon, *grid.T)],
                        np.asarray(polygon.representative_point().coords)))
    clearance = shapely.distance(polygon.boundary, shapely.points(points))
    points = points[clearance > 2 * step]
    if not len(points):
        raise FootprintError('insufficient_interior')
    shifts = np.array([[step, 0.], [-step, 0.], [0., step], [0., -step]])
    samples = project((points[:, None, :] + shifts).reshape(-1, 2)).reshape(-1, 4, 2)
    jacobian = np.stack((samples[:, 0] - samples[:, 1], samples[:, 2] - samples[:, 3]), axis=-1)
    determinant = np.linalg.det(jacobian / (2 * step))
    if (not np.isfinite(determinant).all() or np.any(np.abs(determinant) <= 1.e-12)
            or np.any(determinant * determinant[0] <= 0)):
        raise FootprintError('sampled_fold_or_singular_jacobian')
    mapped = project(points)
    back = inverse(mapped)
    if not np.isfinite(back).all() or np.max(np.linalg.norm(back - points, axis=1)) > .05:
        raise FootprintError('inverse_round_trip')


def project_footprint(source, forward, inverse, *, planar=False, tolerance_cm=.01, max_length_px=64.):
    """Preserve every component and hole, with an explicit rejection if a mapping fails."""
    if source.is_empty or not source.is_valid:
        raise FootprintError('invalid_image_footprint')
    parts = []
    for original in polygon_parts(source):
        rings = [original.exterior, *original.interiors]
        if planar:
            mapped = [forward(np.asarray(ring.coords, dtype=float)) for ring in rings]
        else:
            _review_interior(original, forward, inverse)
            mapped = [_ring_coordinates(ring, forward, tolerance_cm, max_length_px) for ring in rings]
        if not all(np.isfinite(ring).all() for ring in mapped):
            raise FootprintError('invalid_boundary_projection')
        parts.append(Polygon(mapped[0], mapped[1:]))
    result = parts[0] if len(parts) == 1 else MultiPolygon(parts)
    if not result.is_valid or result.is_empty or not np.isfinite(result.area) or result.area <= 0:
        raise FootprintError('invalid_mapped_footprint')
    return result


def _clip_declared_support(engine, calibration, source):
    if not isinstance(calibration, dict):
        return source
    native, view = (engine._calibration_view_parts(calibration)
                    if 'input_to_scale_px' in calibration else (calibration, np.eye(3)))
    # A bounded domain whose inverse crosses a pole cannot be represented as a closed ring.
    support = native.get('measurement_roi_px')
    field = native.get('field_domain_px')
    inverse = np.linalg.inv(view)
    for vertices in (support, np.asarray(box(*field).exterior.coords)[:-1] if field is not None else None):
        if vertices is not None:
            vertices = np.asarray(vertices, dtype=float)
            if not engine._same_projection_branch(inverse, vertices, vertices[0]).all():
                raise FootprintError('support_crosses_projection_pole')
            source = _polygonal(source.intersection(Polygon(engine._apply_matrix(inverse, vertices))))
    return source


def _check_branch(engine, calibration, source, origin):
    vertices = np.vstack([np.asarray(part.exterior.coords) for part in polygon_parts(source)])
    if isinstance(calibration, dict) and 'input_to_scale_px' in calibration:
        calibration, view = engine._calibration_view_parts(calibration)
        if not engine._same_projection_branch(view, vertices, origin).all():
            raise FootprintError('image_crosses_registration_pole')
        vertices = engine._apply_matrix(view, vertices)
        origin = engine._apply_matrix(view, np.asarray([origin]))[0]
    plane = engine.planar_calibration_matrix(calibration)
    if plane is not None and not engine._same_projection_branch(plane, vertices, origin).all():
        raise FootprintError('image_crosses_scale_pole')
    if engine.calibration_type(calibration) == 'projective_1d':
        basis = engine._projective_1d_basis(calibration)
        if basis is None:
            raise FootprintError('invalid_legacy_ruler')
        q, _ = engine._projective_1d_qv(basis, *np.vstack((origin, vertices)).T)
        a, _, c = basis['fit']['coeff']
        denominator = q * c - a
        if np.any(denominator[1:] * np.sign(denominator[0]) <= 1.e-9):
            raise FootprintError('image_crosses_legacy_ruler_pole')


def inverse_coordinates(calibration, metric, origin, *, engine=None):
    """Inverse with a verified residual in the forward chart used for analysis."""
    if engine is None:
        from ar_analysis_geometry.core import scale_calibration as engine
    metric = np.asarray(metric, dtype=float).reshape(-1, 2)
    points = engine.metrics_to_pixel(calibration, metric, origin_px=origin)
    def project(xy):
        return engine.pixels_to_metric(calibration, xy, origin_px=origin)
    error = metric - project(points)
    for _ in range(8):
        active = np.flatnonzero(np.isfinite(error).all(axis=1) & (np.linalg.norm(error, axis=1) > 1.e-6))
        if not len(active):
            break
        seed = points[active]
        delta = np.array([[.01, 0.], [0., .01]])
        jacobian = (project((seed[:, None, :] + delta).reshape(-1, 2)).reshape(-1, 2, 2)
                    - project(seed)[:, None, :]).transpose(0, 2, 1) / .01
        good = np.isfinite(jacobian).all(axis=(1, 2)) & (np.abs(np.linalg.det(jacobian)) > 1.e-12)
        indices = active[good]
        if not len(indices):
            break
        points[indices] += np.linalg.solve(jacobian[good], error[indices, :, None])[..., 0]
        error = metric - project(points)
    points[~np.isfinite(error).all(axis=1) | (np.linalg.norm(error, axis=1) > 1.e-5)] = np.nan
    return points


def measurement_footprint(calibration, source, origin, *, engine=None, tolerance_cm=.01):
    """Return bounded full-view and measurement-support projections with an audit status."""
    if engine is None:
        from ar_analysis_geometry.core import scale_calibration as engine
    cal = engine.normalize_calibration(calibration)
    typ = engine.calibration_type(cal)
    if cal is None or typ in {'ruler_1d', 'scale_evidence'}:
        return MetricFootprint(None, None, 'requires_2d_scale')
    source = source if isinstance(source, (Polygon, MultiPolygon)) else Polygon(source)
    if source.is_empty or not source.is_valid:
        return MetricFootprint(None, None, 'invalid_image_footprint')
    planar = engine.planar_calibration_matrix(cal) is not None
    def inverse(metric):
        return inverse_coordinates(cal, metric, origin, engine=engine)
    def measured_project(xy):
        return engine.pixels_to_metric(cal, xy, origin_px=origin)
    try:
        domain = _clip_declared_support(engine, cal, source)
        if domain.is_empty:
            raise FootprintError('no_measurement_overlap')
        partial = not domain.equals(source)
        _check_branch(engine, cal, domain, origin)
        measured = project_footprint(domain, measured_project, inverse, planar=planar,
                                     tolerance_cm=tolerance_cm)
    except FootprintError as error:
        return MetricFootprint(None, None, str(error))
    except shapely.GEOSException:
        return MetricFootprint(None, None, 'unavailable_footprint_topology')
    visible = measured
    if partial:
        visible = None
        if planar:
            try:
                _check_branch(engine, cal, source, origin)
                visible = project_footprint(source, lambda xy: engine.planar_metric_points(cal, xy, origin),
                                            inverse, planar=True, tolerance_cm=tolerance_cm)
            except (FootprintError, shapely.GEOSException):
                pass
    status = ('partial_measurement_domain' if partial else
              'planar_coordinate_chart' if planar else 'sampled_coordinate_chart')
    return MetricFootprint(measured, visible, status)


def clipped_voronoi(footprint, sites):
    """Clip one cell per distinct in-domain observation; duplicates are explicitly unassigned."""
    if not footprint.is_valid:
        raise FootprintError('invalid_voronoi_footprint')
    points = np.asarray(sites, dtype=float).reshape(-1, 2)
    cells = [None] * len(points)
    valid = np.flatnonzero(np.isfinite(points).all(axis=1))
    valid = valid[shapely.intersects_xy(footprint, *points[valid].T)]
    unique, indices = np.unique(points[valid], axis=0, return_index=True)
    if len(unique) == 1:
        cells[valid[indices[0]]] = footprint
    elif len(unique) > 1:
        tolerance = 1.e-7 * max(1., footprint.area)
        try:
            raw = shapely.voronoi_polygons(shapely.MultiPoint(unique), extend_to=footprint.envelope, ordered=True)
            clipped = shapely.intersection(raw.geoms, footprint)
        except shapely.GEOSException:
            clipped = None
        if (clipped is None or len(clipped) != len(unique) or not shapely.is_valid(clipped).all()
                or abs(float(shapely.area(clipped).sum()) - footprint.area) > tolerance):
            clipped = _clip_bisector_cells(footprint, unique, tolerance)
        for index, geometry in zip(valid[indices], clipped):
            cells[index] = _polygonal(geometry)
    return cells


def _clip_bisector_cells(footprint, sites, tolerance):
    """Rebuild problematic cells from their bisectors, preserving the measurement footprint."""
    envelope = np.asarray(footprint.envelope.exterior.coords)[:-1]
    cells = []
    for i, site in enumerate(sites):
        polygon = envelope.copy()
        for other in np.delete(sites, i, axis=0):
            normal = other - site
            normal /= np.linalg.norm(normal)
            distances = ((site + other) / 2. - polygon) @ normal
            after = np.roll(polygon, -1, axis=0)
            next_distances = np.roll(distances, -1)
            crossing = (distances > 0) & (next_distances < 0) | (distances < 0) & (next_distances > 0)
            cut = polygon[crossing] + ((after - polygon)[crossing] *
                (distances[crossing] / (distances - next_distances)[crossing])[:, None])
            index = np.flatnonzero(crossing)
            polygon = np.insert(polygon, index + 1, cut, axis=0)
            polygon = polygon[np.insert(distances >= 0, index + 1, True)]
            if len(polygon) < 3:
                break
        cells.append(Polygon(polygon) if len(polygon) >= 3 else Polygon())
    try:
        clipped = shapely.intersection(cells, footprint, grid_size=1.e-8)
        coverage = float(shapely.area(shapely.union_all(clipped, grid_size=1.e-8)))
    except shapely.GEOSException as error:
        raise FootprintError('invalid_voronoi_partition') from error
    if (not shapely.is_valid(clipped).all() or abs(coverage-footprint.area) > tolerance
            or abs(float(shapely.area(clipped).sum()) - coverage) > tolerance):
        raise FootprintError('invalid_voronoi_partition')
    return clipped


def signed_boundary_distances(polygon, sites):
    points = np.asarray(sites, dtype=float).reshape(-1, 2)
    result = np.full(len(points), np.nan)
    valid = np.isfinite(points).all(axis=1)
    xy = points[valid]
    distances = shapely.distance(polygon.boundary, shapely.points(xy))
    result[valid] = np.where(shapely.intersects_xy(polygon, *xy.T), distances, -distances)
    return result


def encode_polygon(polygon):
    """Keep the historical JSON ring when it represents the entire footprint."""
    import json

    if isinstance(polygon, Polygon) and not polygon.interiors:
        return json.dumps(np.asarray(polygon.exterior.coords)[:-1].tolist(), separators=(',', ':'))
    return shapely.to_geojson(polygon)


def decode_polygon(value):
    import json

    if not value:
        return None
    try:
        payload = json.loads(value)
        polygon = shape(payload) if isinstance(payload, dict) else Polygon(payload)
        if isinstance(polygon, (Polygon, MultiPolygon)) and polygon.is_valid and not polygon.is_empty:
            return polygon
    except (TypeError, ValueError, shapely.GEOSException):
        return None
    return None

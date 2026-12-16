"""Typed marker definitions and values, shared by annotation readers and the UI."""
import json
import math
import re


FRAME_MARKERS = {
    'analysis_start_frame': ('working_analysis_start_frame', 'set_window', 'start_frame'),
    'analysis_end_frame': ('working_analysis_end_frame', 'set_window', 'end_frame'),
    'capture_frame': ('working_capture_frame', 'set_capture', 'capture_frame'),
}
DEFAULT_TYPES = {
    'analysis_start_frame': ('Start', 'frame', 'First frame of the analysis range.'),
    'analysis_end_frame': ('End', 'frame', 'Last frame of the analysis range.'),
    'capture_frame': ('Capture', 'frame', 'Frame used as the capture and alignment reference.'),
    'origin': ('Origin', 'coordinate', 'Coordinate axis origin and its reference frame.'),
    'x_positive': ('+X', 'direction', 'Positive X direction. Pick the start and end on one frame.'),
    'y_positive': ('+Y', 'direction', 'Positive Y direction. Pick the start and end on one frame.'),
    'hive': ('Hive', 'coordinate', 'Hive entrance and its reference frame.'),
    'captor_id_at_capture': ('Captor', 'box_id', 'ID of the captor at Capture.'),
    'victim_id_at_capture': ('Victim', 'box_id', 'ID of the victim at Capture.'),
    'review_notes': ('Notes', 'text', 'Notes about this annotation segment.'),
}
AXIS_KEYS = ('x_positive', 'y_positive')
LOCKED_MARKERS = ('origin', *AXIS_KEYS)
MARKER_KINDS = {'direction': 'Direction', 'frame': 'Frame', 'coordinate': 'Coordinate', 'box_id': 'Box ID', 'text': 'Text'}
HIVE_REFERENCE = '${origin}'
_ANALYSIS_MARKER = re.compile(r'analysis_(start|end)_frame(?:_([2-9]|[1-9][0-9]+))?')
_REFERENCE = re.compile(r'\$\{([A-Za-z][A-Za-z0-9_]*)\}')
_COLOR = re.compile(r'#[0-9a-fA-F]{6}')
_COORDINATE = re.compile(r'\s*([+-]?\d+(?:\.0+)?)\s*,\s*([+-]?\d+(?:\.0+)?)(?:\s*(?:,\s*([0-9]+)|\(\s*Frame\s*=\s*([0-9]+)\s*\)))?\s*', re.IGNORECASE)


def analysis_boundary(key):
    match = _ANALYSIS_MARKER.fullmatch(key)
    return (match[1], int(match[2] or 1)) if match else None


def analysis_boundary_key(boundary, number):
    return f'analysis_{boundary}_frame' + (f'_{number}' if number > 1 else '')


def default_marker_kind(key):
    if analysis_boundary(key):
        return 'frame'
    definition = DEFAULT_TYPES.get(key)
    return definition[1] if definition else None


def with_origin(rows):
    """Keep the Axis origin canonical while allowing its display settings to vary."""
    result = list(rows)
    for key in LOCKED_MARKERS:
        index = next((i for i, row in enumerate(result) if row['key'] == key), None)
        row = result[index] if index is not None else {}
        canonical = dict(key=key, kind=default_marker_kind(key), name='', tip=row.get('tip', ''),
                         enabled=row.get('enabled', True), style={} if key == 'origin' else row.get('style', {}))
        if index is None:
            insert = 3 if key == 'origin' else next(i for i, r in enumerate(result)
                                                     if r['key'] == 'origin') + LOCKED_MARKERS.index(key)
            result.insert(insert, canonical)
        else:
            result[index] = canonical
    return result


def marker_definitions(session):
    saved = session.working_info_points.get('marker_types')
    return saved if isinstance(saved, list) else getattr(session, 'default_marker_types', None)


def marker_input_kind(key, definitions):
    if key in LOCKED_MARKERS:
        return default_marker_kind(key)
    return next((row['kind'] for row in definitions or () if row['key'] == key), default_marker_kind(key))


def default_marker_types():
    return [dict(key=key, name='', kind=kind, tip='', enabled=True, style={})
            for key, (_, kind, _) in DEFAULT_TYPES.items()]


def clean_marker_style(kind, style):
    if kind == 'direction':
        defaults = dict(start='none', end='arrow', size=14., outline=2., fill='#ffe600', border='#000000')
        style = {key: style.get(key, value) for key, value in defaults.items()}
        if any(style[key] not in ('none', 'arrow', 'circle', 'square') for key in ('start', 'end')):
            raise ValueError('Invalid direction marker style.')
        fields = ('fill', 'border')
    elif kind == 'coordinate':
        defaults = {'symbol': '▲', 'size': 24.0, 'outline': 2.0, 'fill': '#ffe600', 'border': '#000000'}
        style = {**defaults, **style}
        style = {key: style[key] for key in defaults}
        style['symbol'] = str(style['symbol']).strip() or defaults['symbol']
        fields = ('fill', 'border')
    elif kind == 'box_id':
        style = {key: style[key] for key in ('color', 'width') if style.get(key) not in ('', None)}
        fields = ('color',)
    else:
        return {}
    for key in fields:
        if key in style and not _COLOR.fullmatch(str(style[key])):
            raise ValueError('Enter a color in #RRGGBB format.')
    for key in ('size', 'outline', 'width'):
        if key in style:
            try:
                number = float(style[key])
            except (ValueError, TypeError):
                number = math.nan
            if not 0 <= number <= 256 or (key == 'size' and number < 1):
                raise ValueError('Marker size, outline and box width must be in the displayed range.')
            style[key] = number
    return style


def marker_value(session, key, values=None, *, kind=None):
    info = session.working_info_points
    if values is None:
        values = info.get('markers') or {}
    if kind is None:
        kind = marker_input_kind(key, marker_definitions(session))
    if key in FRAME_MARKERS and kind == 'frame':
        return getattr(session, FRAME_MARKERS[key][0])
    if key in ('captor_id_at_capture', 'victim_id_at_capture', 'review_notes') and kind == default_marker_kind(key):
        return info.get(key)
    if key in values:
        value = values[key]
        # Retyping keeps the stored value. An incompatible value is empty in the new editor.
        if kind == 'coordinate' and not (isinstance(value, dict) or reference_key(value)):
            return None
        if kind == 'direction' and not (isinstance(value, dict) and value.get('direction_px')):
            return None
        if kind in ('frame', 'box_id') and (type(value) is not int or (kind == 'frame' and value < 1)):
            return None
        if kind == 'text' and not isinstance(value, str):
            return None
        return value
    if kind == 'coordinate' and key in ('origin', 'hive'):
        x, y = session.working_hive_x_px, session.working_hive_y_px
        hive = dict(x=x, y=y, frame=info.get('hive_reference_frame')) if x is not None and y is not None else None
        origin = info.get('axis_origin')
        if key == 'origin':
            return origin if isinstance(origin, dict) else hive
        return hive if hive is not None and isinstance(origin, dict) and hive != origin else HIVE_REFERENCE
    return None


def extra_analysis_boundaries(session, definitions=None):
    if definitions is None:
        definitions = marker_definitions(session)
    values = session.working_info_points.get('markers') or {}
    keys = values.keys() if definitions is None else (row['key'] for row in definitions if row.get('enabled', True) and row['kind'] == 'frame')
    pairs = {}
    for key in keys:
        boundary = analysis_boundary(key)
        frame = values.get(key)
        if boundary and boundary[1] > 1 and isinstance(frame, int) and frame > 0:
            side, number = boundary
            pairs.setdefault(number, {})[side] = frame
    return [(number, points.get('start'), points.get('end')) for number, points in sorted(pairs.items())]


def reference_key(value):
    match = _REFERENCE.fullmatch(value) if isinstance(value, str) else None
    return match[1] if match is not None else None


def marker_coordinate(session, key, values=None):
    seen = set()
    while key not in seen:
        seen.add(key)
        value = marker_value(session, key, values)
        if isinstance(value, dict) and 'x' in value and 'y' in value:
            return value
        key = reference_key(value)
        if not key:
            break
    return None


def parse_marker_value(kind, text, frame):
    if not isinstance(text, dict):
        text = str(text if text is not None else '').strip()
        if not text:
            return None
    if kind == 'direction':
        if isinstance(text, dict):
            text = marker_text(text)
        match = re.fullmatch(r'\s*(-?\d+)\s*,\s*(-?\d+)\s*(?:--|→|->|,|;)\s*(-?\d+)\s*,\s*(-?\d+)'
                             r'(?:\s*(?:,\s*(\d+)|\(Frame=(\d+)\)))?\s*', text, re.I)
        if not match:
            raise ValueError('Enter x1, y1 -- x2, y2 (Frame=n).')
        x, y, u, v = map(int, match.groups()[:4])
        fid = int(match[5] or match[6] or frame)
        if fid < 1 or (x, y) == (u, v):
            raise ValueError('Choose two different points on the same frame.')
        return dict(x=x, y=y, direction_px=[u, v], frame=fid, kind='direction')
    if kind == 'coordinate':
        if reference_key(text):
            return text
        if isinstance(text, str) and text.startswith('{'):
            try:
                text = json.loads(text)
            except ValueError:
                pass
        if isinstance(text, dict) and {'x', 'y'} <= text.keys():
            text = f"{text['x']}, {text['y']}, {text.get('frame') or frame}"
        match = _COORDINATE.fullmatch(text) if isinstance(text, str) else None
        if match:
            x, y, explicit, shown = match.groups()
            placement = int(explicit or shown or frame)
            if placement >= 1:
                return dict(x=int(x.partition('.')[0]), y=int(y.partition('.')[0]), frame=placement)
        raise ValueError('Enter x, y (Frame=n) or a coordinate reference like ${origin}.')
    if kind in ('frame', 'box_id'):
        if isinstance(text, str) and re.fullmatch(r'[+-]?\d+(?:\.0+)?', text):
            number = int(text.partition('.')[0])
            if kind == 'box_id' or number >= 1:
                return number
        raise ValueError('Enter a positive frame number.' if kind == 'frame' else 'Enter a numeric box ID.')
    return str(text)


def marker_text(value):
    if isinstance(value, dict):
        if value.get('kind') == 'direction':
            u, v = value['direction_px']
            return f"{value['x']}, {value['y']} -- {u}, {v} (Frame={value['frame']})"
        return f"{value['x']}, {value['y']} (Frame={value.get('frame') or 1})"
    return '' if value is None else str(value)


def validate_marker_reference(key, target, coordinate_keys, values):
    seen = {key}
    while target:
        if target in seen:
            raise ValueError('Coordinate marker references cannot form a cycle.')
        if target not in coordinate_keys:
            raise ValueError('The reference must name an existing coordinate marker.')
        seen.add(target)
        target = reference_key(values.get(target))


def reference_markers(info, *, default_origin_frame=1):
    """Resolve saved aliases without moving the axis when Hive is independent."""
    values = dict(info.get('markers') or {})
    hive = values.get('hive')
    if hive is None:
        x, y = (info.get('hive_' + axis + '_px', info.get('nest_' + axis + '_px')) for axis in 'xy')
        if x is not None and y is not None:
            hive = dict(x=x, y=y, frame=info.get('hive_reference_frame'))
    origin = values.get('origin') or info.get('axis_origin')
    if not origin and isinstance(hive, dict):
        origin, hive = hive, '${origin}'
    values['origin'] = origin or dict(x=0., y=0., frame=default_origin_frame, basis='image_origin')
    values['hive'] = hive or '${origin}'
    resolved = {}
    for key, value in values.items():
        point = value
        seen = {key}
        while target := reference_key(point):
            if target in seen:
                point = None
                break
            seen.add(target)
            point = values.get(target)
        if isinstance(point, dict) and 'x' in point and 'y' in point:
            resolved[key] = dict(observation=point, alias=value if isinstance(value, str) else None)
        else:
            resolved[key] = dict(observation=None, alias=value if isinstance(value, str) else None)
    return resolved

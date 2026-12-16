"""Analysis clocks tied to decoded source pictures and independent of Camera."""
import hashlib
from fractions import Fraction
from pathlib import Path

import numpy as np


def source_video_fingerprint(path):
    """Identify the source from its size and byte samples in three locations."""
    with Path(path).open('rb') as stream:
        size = stream.seek(0, 2)
        digest = hashlib.sha256(str(size).encode())
        for offset in (0, size // 2, max(0, size - 65536)):
            stream.seek(offset)
            digest.update(stream.read(65536))
    return digest.hexdigest()


def resolve_analysis_timeline(metadata, camera_review=None, *, confirmed_cfr_fps=None,
                              registered_timeline=None, time_evidence=None, fps_override_reason=None, frame_origin=None):
    """Validate clocks for the same decoded pictures without rebasing spatial coordinates."""
    video = metadata.get('info_video') or {}
    source = metadata.get('geometry_timeline') or {}
    embedded = video.get('geometry_timeline') or {}
    review = (camera_review or {}).get('timeline') or {}
    registered = registered_timeline or {}
    clocks = (source, embedded, review, registered)
    if frame_origin is not None and float(frame_origin) != 1:
        raise ValueError('Reviewer frame_origin must be 1 (decoded_order_1_based).')
    for item in (metadata, video, *clocks):
        if item.get('frame_origin') is not None and float(item['frame_origin']) != 1:
            raise ValueError('Saved frame_origin conflicts with decoded_order_1_based.')
        if item.get('frame_numbering') not in (None, '', 'decoded_order_1_based'):
            raise ValueError('Unsupported frame_numbering for Reviewer pictures.')
    exact = [clock for clock in clocks if clock.get('pts_us')]
    if exact:
        times = exact[0]['pts_us']
        for clock in exact:
            pts = clock['pts_us']
            if (any(type(t) is not int for t in pts) or pts[0] != 0
                    or any(b <= a for a, b in zip(pts, pts[1:]))
                    or clock.get('decoded_picture_count', len(pts)) != len(pts)
                    or (clock.get('end_us') is not None
                        and (type(clock['end_us']) is not int or clock['end_us'] <= pts[-1]))):
                raise ValueError('Invalid decoded-picture PTS or count in analysis timeline.')
            if list(pts) != list(times):
                raise ValueError('Decoded-picture PTS sources conflict.')
        timeline = dict(exact[0])
    else:
        timeline = dict(source or embedded or review or registered)
    for key in ('video_sample_sha256', 'width', 'height', 'end_us', 'decoded_fps'):
        known = {clock[key] for clock in (*clocks, video, metadata) if clock.get(key)}
        if len(known) > 1:
            raise ValueError(f'Analysis timeline sources conflict on {key}.')
        if known:
            timeline[key] = known.pop()
    if exact and 'end_us' in timeline and timeline['end_us'] <= times[-1]:
        raise ValueError('Invalid terminal edge of analysis timeline.')
    # A decoded-picture count is an explicit source domain, including for CFR
    # and Camera Off. Legacy total_frames can be a container estimate, so it is
    # deliberately not used to discard historical observations.
    counts = {len(clock['pts_us']) for clock in exact}
    for provider in (*clocks, video):
        count = provider.get('decoded_picture_count')
        if count is not None:
            if type(count) is not int or count < 1:
                raise ValueError('Invalid decoded-picture count in analysis timeline.')
            counts.add(count)
    if len(counts) > 1:
        raise ValueError('Analysis timeline sources conflict on decoded_picture_count.')
    if counts:
        timeline['decoded_picture_count'] = counts.pop()
    fps = float(timeline.get('fps') or video.get('fps') or metadata.get('fps') or 0.)
    if not np.isfinite(fps) or fps <= 0:
        fps = 0.
    timestamp_source = 'pts' if exact else 'fps_derived' if fps > 0 else 'frame_index'
    nominal = float(video.get('fps') or metadata.get('fps') or source.get('fps') or fps)
    decoded = timeline.get('decoded_fps')
    if decoded:
        cadence = float(Fraction(str(decoded)))
        if cadence <= 0 or not timeline.get('decoded_picture_count'):
            raise ValueError('Invalid decoded CFR clock.')
        if exact and not np.allclose(times, np.arange(len(times))*1e6/cadence, atol=1, rtol=0):
            raise ValueError('Decoded CFR clock conflicts with PTS.')
        if not exact:
            if timeline.get('end_us') is not None and (type(timeline['end_us']) is not int
                    or timeline['end_us'] <= round((timeline['decoded_picture_count']-1)*1e6/cadence)):
                raise ValueError('Invalid terminal edge of decoded CFR clock.')
            fps, timestamp_source = cadence, 'decoded_cfr'
    confirmations = []
    for clock in clocks:
        confirmation = clock.get('cfr_confirmation')
        if confirmation is None:
            continue
        if (not isinstance(confirmation, dict)
                or not isinstance(confirmation.get('evidence'), str)
                or (not confirmation['evidence'].strip() and confirmation.get('source') != 'reviewer')
                or not isinstance(confirmation.get('source'), str) or not confirmation['source'].strip()
                or isinstance(confirmation.get('fps'), bool)):
            raise ValueError('Saved CFR confirmation needs a positive FPS, source and explicit timing evidence.')
        try:
            rate = float(confirmation['fps'])
        except (KeyError, TypeError, ValueError):
            raise ValueError('Saved CFR confirmation needs a positive FPS, source and explicit timing evidence.') from None
        if not np.isfinite(rate) or rate <= 0:
            raise ValueError('Saved CFR confirmation needs a positive FPS, source and explicit timing evidence.')
        confirmations.append((rate, confirmation))
    if confirmations:
        rate, confirmation = confirmations[0]
        if any(not np.isclose(other, rate, rtol=1e-10, atol=0.) for other, _ in confirmations):
            raise ValueError('Saved CFR confirmation sources conflict.')
        if decoded and not np.isclose(cadence, rate, rtol=1e-8):
            raise ValueError('Saved CFR confirmation conflicts with decoded cadence.')
        if not exact and not decoded:
            fps, timestamp_source = rate, 'user_confirmed_cfr' if confirmation['evidence'].strip() else 'fps_derived'
            timeline['cfr_confirmation'] = dict(confirmation, fps=rate)
    supplied = (time_evidence or '').strip()
    ignored = None
    if confirmed_cfr_fps is not None:
        rate = float(confirmed_cfr_fps)
        if isinstance(confirmed_cfr_fps, bool) or not np.isfinite(rate) or rate <= 0:
            raise ValueError('Confirmed decoded-picture FPS must be finite and positive.')
        if exact:
            ignored = 'saved_pts_take_priority'
        else:
            if confirmations and not np.isclose(rate, confirmations[0][0], rtol=1e-10, atol=0.):
                raise ValueError('Confirmed decoded-picture FPS conflicts with the saved CFR confirmation.')
            if decoded and not np.isclose(rate, cadence, rtol=1e-8):
                raise ValueError('Confirmed FPS conflicts with decoded cadence.')
            if not decoded and not confirmations:
                fps = rate
                timestamp_source = 'user_confirmed_cfr' if supplied else 'fps_derived'
                if supplied:
                    timeline['cfr_confirmation'] = dict(fps=rate, source='caller', evidence=supplied)
    # A bare unknown was the placeholder on files without a user choice.
    policies = [c['experiment_time'] for c in clocks if c.get('experiment_time')
                and c['experiment_time'] != {'mode': 'unknown'}
                and c['experiment_time'].get('source') != 'default']
    if any(policy != policies[0] for policy in policies):
        raise ValueError('Conflicting experiment time sources.')
    policy = policies[0] if policies else dict(mode='original', source='default')
    if not policies and supplied and not ignored:
        policy = dict(mode='original', source='caller', evidence=supplied)
    mode = policy.get('mode', 'unknown')
    if mode not in ('unknown', 'original', 'fixed', 'mapped'):
        raise ValueError('Unknown experiment time mode.')
    provisional = any(clock.get('frame_mapping') == 'provisional' for clock in clocks)
    if provisional:
        timeline['frame_mapping'] = 'provisional'
    saved = (policies[0].get('evidence') if policies else None) or (confirmations[0][1]['evidence'] if confirmations else '')
    verified = timestamp_source in ('pts', 'decoded_cfr', 'user_confirmed_cfr')
    available = mode == 'mapped' or (mode in ('original', 'fixed') and (verified or fps > 0))
    proof = bool((policy.get('evidence') or '').strip())
    timeline.update(fps=fps, timestamp_source=timestamp_source, rate_verified=verified,
                    experiment_available=available,
                    experiment_verified=not provisional and available and proof and (verified or mode == 'mapped'),
                    experiment_time=policy,
                    time_diagnostics=dict(provisional_frames=provisional, nominal_fps=nominal if nominal > 0 else None,
                        caller_fps=confirmed_cfr_fps, caller_evidence=supplied, saved_evidence=saved,
                        assumed_cfr=timestamp_source == 'fps_derived',
                        assumed_original=policy.get('source') == 'default',
                        fps_differs=bool(nominal > 0 and fps and not np.isclose(fps, nominal)),
                        fps_override_reason=fps_override_reason, ignored_override=ignored,
                        effective_basis=timestamp_source, experiment_mode=mode))
    if mode != 'mapped' and any(k in policy for k in ('knots', 'experiment_us', 'experiment_end_us')):
        raise ValueError('Select mapped time to use a time mapping.')
    if 'duration_preserved' in policy and type(policy['duration_preserved']) is not bool:
        raise ValueError('duration_preserved must be true or false.')
    if mode in ('mapped', 'fixed') or 'source_frames' in policy:
        experiment_seconds(timeline, np.array([1]))
    return timeline


def experiment_seconds(clock, frames):
    """Return playback and experimental seconds for one-based decoded pictures."""
    frames = np.asarray(frames, dtype=float)
    count = clock.get('decoded_picture_count')
    valid = np.isfinite(frames) & (frames >= 1) & (frames == np.floor(frames))
    if count:
        valid &= frames <= count
    index = frames[valid].astype(int) - 1
    playback = np.full(frames.shape, np.nan)
    if clock.get('pts_us'):
        playback[valid] = np.asarray(clock['pts_us'])[index] / 1e6
    elif clock.get('fps'):
        playback[valid] = index / clock['fps']
    policy = clock.get('experiment_time') or {}
    mode = policy.get('mode')
    elapsed = np.full(frames.shape, np.nan)
    if mode == 'mapped':
        if not count:
            raise ValueError('A mapped clock requires the decoded picture count.')
        if 'knots' in policy:
            pairs = np.asarray(policy['knots'], float)
            if (pairs.ndim != 2 or pairs.shape[1] != 2 or len(pairs) < 2
                    or not np.isfinite(pairs).all() or not np.equal(pairs, np.floor(pairs)).all()
                    or tuple(pairs[0]) != (1, 0) or pairs[-1, 0] != count or (np.diff(pairs, axis=0) <= 0).any()
                    or 'experiment_us' in policy):
                raise ValueError('Use increasing [frame, experiment_us] knots covering all pictures.')
            elapsed[valid] = np.interp(index+1, *pairs.T) / 1e6
        else:
            times = policy.get('experiment_us') or []
            if len(times) != count or times[0] != 0 or any(type(i) is not int for i in times) or any(
                    a >= b for a, b in zip(times, times[1:])):
                raise ValueError('Need one increasing experiment_us timestamp per picture, starting at zero.')
            elapsed[valid] = np.asarray(times)[index] / 1e6
        edge = policy.get('experiment_end_us')
        if edge is not None and (type(edge) is not int or edge <= (pairs[-1, 1] if 'knots' in policy else times[-1])):
            raise ValueError('The experiment terminal edge must follow the last mapped picture.')
    elif mode == 'fixed':
        factor = float(policy.get('factor', 0))
        if not np.isfinite(factor) or factor <= 0:
            raise ValueError('Positive experiment/playback time factor required.')
        if 'capture_fps' in policy:
            rate = float(policy['capture_fps'])
            if not np.isfinite(rate) or rate <= 0 or not np.isclose(rate*factor, clock['fps']):
                raise ValueError('Capture FPS conflicts with the playback rate and factor.')
        elapsed = playback * factor
    elif mode == 'original':
        elapsed = playback.copy()
    if 'source_frames' in policy:
        ids = policy['source_frames']
        if len(ids) != count or any(type(i) is not int or i < 0 for i in ids) or any(a>=b for a,b in zip(ids,ids[1:])):
            raise ValueError('Source frame correspondence must cover every decoded picture in order.')
    return playback, elapsed


def analysis_window(metadata):
    """Resolve duplicate boundary fields without treating a blank as an override."""
    bounds = {}
    for key in ('analysis_start_frame', 'analysis_end_frame'):
        values = {float(item[key]) for item in (metadata, metadata.get('info_points') or {},
                  metadata.get('info_video') or {}) if item.get(key) is not None and str(item[key]).strip()}
        if len(values) > 1 or any(n < 1 or not n.is_integer() for n in values):
            raise ValueError(f'Invalid or conflicting {key}.')
        if values:
            bounds[key] = int(values.pop())
    if bounds.get('analysis_start_frame', 1) > bounds.get('analysis_end_frame', np.inf):
        raise ValueError('Analysis start exceeds end.')
    return bounds


def decoded_clock(times, stream, nominal_fps, first_pts):
    """Compress only if the fraction reproduces every decoded microsecond."""
    data = dict(pts_us=times, decoded_picture_count=len(times), pts_time_base='1/1000000',
                first_pts_s=first_pts, stream=dict(stream), fps_source='session_nominal')
    for candidate in (stream.get('avg_frame_rate'), stream.get('r_frame_rate'), nominal_fps):
        try:
            rate = Fraction(str(candidate))
        except (ValueError, ZeroDivisionError):
            continue
        if rate <= 0 or len(times) < 3:
            continue
        if np.array_equal(np.rint(np.arange(len(times)) * (1e6/float(rate))), times):
            data.update(decoded_fps=str(rate), pts_us=[], timestamp_source='decoded_cfr',
                        fps=float(rate), fps_source='verified_decoded_intervals')
            break
    if stream.get('duration_ts') and stream.get('time_base'):
        edge = round(int(stream['duration_ts'])*Fraction(stream['time_base'])*1_000_000)
        if edge > times[-1]:
            data['end_us'] = edge
    return data

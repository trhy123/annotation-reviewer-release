"""General-purpose, experiment-agnostic animal trajectory utilities."""
from .readers import load_trajectory
from .preprocessing import flag_outliers, interpolate_short_gaps, assign_segments, smooth_tracks
from .movement import calculate_kinematics, classify_stationary, summarize_bouts
from .direction import direction_persistence, path_curvature

__version__ = "0.2.0"

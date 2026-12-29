"""trace-diff: Coding Agent session diagnostics and diff engine."""

from .analyzer import analyze_steps, estimate_cost_usd
from .diff import diff_sessions
from .parsers import parse_trace_file, parse_trace_text

__version__ = "0.1.1"

__all__ = [
    "__version__",
    "analyze_steps",
    "diff_sessions",
    "estimate_cost_usd",
    "parse_trace_file",
    "parse_trace_text",
]

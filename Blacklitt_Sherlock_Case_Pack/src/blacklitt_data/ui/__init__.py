"""Local, read-only web UI over the collection, analysis and parameter run folders.

Run with ``python -m blacklitt_data.ui`` from the case-pack folder. The UI never
writes to the pipeline stores; reviewer decisions go to a separate ``ui_store``.
"""

from .data import Workspace

__all__ = ["Workspace"]

"""Start the Blacklitt UI: ``python -m blacklitt_data.ui [--port 8765]``."""

from __future__ import annotations

import argparse
from pathlib import Path

from .data import Workspace
from .server import serve


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m blacklitt_data.ui",
                                description="Read-only web UI over Blacklitt run folders")
    p.add_argument("--document-store", type=Path, default=Path("document_store"))
    p.add_argument("--analysis-store", type=Path, default=Path("analysis_store"))
    p.add_argument("--parameter-store", type=Path, default=Path("parameter_store"))
    p.add_argument("--ui-store", type=Path, default=Path("ui_store"),
                   help="where reviewer decisions are written (never the pipeline stores)")
    p.add_argument("--host", default="127.0.0.1", help="keep localhost unless you mean to share it")
    p.add_argument("--port", type=int, default=8765)
    args = p.parse_args(argv)
    ws = Workspace(args.document_store, args.analysis_store, args.parameter_store, args.ui_store)
    httpd = serve(ws, args.host, args.port)
    print(f"Blacklitt UI on http://{args.host}:{httpd.server_address[1]}  (Ctrl+C to stop)", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

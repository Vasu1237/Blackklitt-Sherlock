from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def _page_text(pdf_path: Path) -> list[dict[str, Any]]:
    from pypdf import PdfReader

    reader = PdfReader(str(pdf_path))
    return [
        {"page": index, "text": (page.extract_text() or "").strip()}
        for index, page in enumerate(reader.pages, start=1)
    ]


def extract_document(pdf_path: Path, output_dir: Path, use_docling: bool = True) -> dict[str, Any]:
    """Create page-cited text and, when installed, Docling structured output."""
    output_dir.mkdir(parents=True, exist_ok=True)
    pages = _page_text(pdf_path)
    (output_dir / "pages.json").write_text(json.dumps(pages, indent=2), encoding="utf-8")
    fallback_markdown = "\n\n".join(
        f"<!-- page:{page['page']} -->\n\n{page['text']}" for page in pages if page["text"]
    )
    markdown = fallback_markdown
    method = "pypdf"
    docling_error = None
    if use_docling:
        try:
            from docling.document_converter import DocumentConverter

            result = DocumentConverter().convert(str(pdf_path))
            markdown = result.document.export_to_markdown()
            method = "docling+pypdf-page-ledger"
            try:
                (output_dir / "document.json").write_text(
                    json.dumps(result.document.export_to_dict(), indent=2, default=str), encoding="utf-8"
                )
            except Exception:
                pass
        except Exception as exc:
            docling_error = f"{type(exc).__name__}: {exc}"[:500]
    (output_dir / "document.md").write_text(markdown, encoding="utf-8")
    metadata = {
        "status": "ok" if markdown.strip() else "empty",
        "method": method,
        "pages": len(pages),
        "characters": len(markdown),
        "docling_error": docling_error,
    }
    (output_dir / "document_metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    return metadata

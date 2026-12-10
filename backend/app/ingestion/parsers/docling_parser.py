"""Layout-aware parsing of .pdf/.docx/.html/.md with IBM Docling.

Output is Markdown per page (tables preserved as Markdown tables). Formats without real pages
(docx, html, md) come back as a single page 1.

NOTE: first use downloads Docling's layout/table models from Hugging Face; pre-download them in the
worker image (`docling-tools models download`) so the worker does not need network at runtime.
"""
import os
from functools import lru_cache
from pathlib import Path

from app.core.config import settings
from app.ingestion.chunker import PageText


@lru_cache(maxsize=1)
def get_converter():
    from docling.datamodel.base_models import InputFormat
    from docling.datamodel.pipeline_options import PdfPipelineOptions
    from docling.document_converter import DocumentConverter, PdfFormatOption

    opts = PdfPipelineOptions(do_ocr=settings.docling_ocr, do_table_structure=True)
    artifacts = os.getenv("DOCLING_ARTIFACTS_PATH")        # set in the Docker image (models baked in)
    if artifacts and Path(artifacts).exists():
        opts.artifacts_path = artifacts
    return DocumentConverter(
        format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=opts)}
    )


def parse_with_docling(path: Path) -> list[PageText]:
    doc = get_converter().convert(str(path)).document
    page_numbers = sorted(doc.pages.keys()) if getattr(doc, "pages", None) else []
    pages: list[PageText] = []
    for p in page_numbers:
        md = doc.export_to_markdown(page_no=p)
        if md.strip():
            pages.append(PageText(p, md))
    if pages:
        return pages
    md = doc.export_to_markdown()
    return [PageText(1, md)] if md.strip() else []

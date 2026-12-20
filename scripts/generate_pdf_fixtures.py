#!/usr/bin/env python3
"""Generate deterministic synthetic PDF fixtures.

The PDFs contain only fictional AWRE sample text. Encrypted output uses a
documented fixture password and is not a real secret.
"""

from __future__ import annotations

from io import BytesIO
from pathlib import Path

from pypdf import PdfReader, PdfWriter

REPO_ROOT = Path(__file__).resolve().parents[1]
FIXTURE_PDF_PASSWORD = "awre-fixture-password"


def _escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def build_text_pdf(pages: list[str]) -> bytes:
    font_id = 3 + 2 * len(pages)
    objects: list[tuple[int, str]] = []
    page_ids: list[int] = []
    content_items: list[tuple[int, str]] = []
    next_id = 3
    for text in pages:
        page_ids.append(next_id)
        content_items.append((next_id + 1, text))
        next_id += 2

    kids = " ".join(f"{page_id} 0 R" for page_id in page_ids)
    objects.append((1, "<< /Type /Catalog /Pages 2 0 R >>"))
    objects.append((2, f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>"))
    for page_id, (content_id, text) in zip(page_ids, content_items, strict=True):
        objects.append(
            (
                page_id,
                (
                    "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                    f"/Contents {content_id} 0 R /Resources << /Font << /F1 {font_id} 0 R >> >> >>"
                ),
            )
        )
        lines = _escape(text).split("\n")
        ops = ["BT /F1 12 Tf 72 720 Td"]
        for index, line in enumerate(lines):
            if index:
                ops.append("0 -16 Td")
            ops.append(f"({line}) Tj")
        ops.append("ET")
        stream = "\n".join(ops)
        objects.append(
            (
                content_id,
                f"<< /Length {len(stream.encode('latin-1'))} >>\nstream\n{stream}\nendstream",
            )
        )
    objects.append((font_id, "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"))

    output = bytearray(b"%PDF-1.4\n")
    offsets = {0: 0}
    for number, content in objects:
        offsets[number] = len(output)
        output.extend(f"{number} 0 obj\n{content}\nendobj\n".encode("latin-1"))
    xref_pos = len(output)
    output.extend(f"xref\n0 {font_id + 1}\n".encode())
    output.extend(b"0000000000 65535 f \n")
    for number in range(1, font_id + 1):
        output.extend(f"{offsets[number]:010d} 00000 n \n".encode())
    output.extend(
        (
            f"trailer\n<< /Size {font_id + 1} /Root 1 0 R >>\n"
            f"startxref\n{xref_pos}\n%%EOF\n"
        ).encode()
    )
    return bytes(output)


def build_blank_pdf() -> bytes:
    writer = PdfWriter()
    writer.add_blank_page(width=612, height=792)
    buffer = BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def encrypt_pdf(data: bytes, password: str) -> bytes:
    reader = PdfReader(BytesIO(data))
    writer = PdfWriter()
    writer.append(reader)
    writer.encrypt(password)
    buffer = BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def main() -> None:
    contract_text = (
        "SYNTHETIC CONTRACT\n"
        "Document ID: SYN-CONTRACT-001\n"
        "Contract ID: CTR-1001\n"
        "Vendor: Northwind Demo Supplies LLC\n"
        "Buyer: Contoso Example Buyer Ltd\n"
        "Effective Date: 2026-01-15\n"
        "Currency: USD\n"
        "Total Contract Value: 1250.00\n"
        "Payment Terms: Net 30\n"
        "This document is fictional."
    )
    invoice_text = (
        "SYNTHETIC INVOICE\n"
        "Document ID: SYN-INVOICE-001\n"
        "Invoice ID: INV-2001\n"
        "Vendor: Northwind Demo Supplies LLC\n"
        "Invoice Date: 2026-02-01\n"
        "Currency: USD\n"
        "Total Amount: 1250.00\n"
        "Contract Reference: CTR-1001\n"
        "This document is fictional."
    )
    write_bytes(
        REPO_ROOT / "samples/contracts/valid-contract-001.pdf",
        build_text_pdf([contract_text]),
    )
    write_bytes(
        REPO_ROOT / "samples/invoices/matching-invoice-001.pdf",
        build_text_pdf([invoice_text]),
    )
    write_bytes(
        REPO_ROOT / "samples/pdf/multi-page-001.pdf",
        build_text_pdf(
            [
                "SYNTHETIC MULTI-PAGE DOCUMENT\nDocument ID: SYN-MULTIPAGE-001\nPage 1 of 2",
                "Page 2 of 2\nContract Reference: CTR-1001\nThis document is fictional.",
            ]
        ),
    )
    write_bytes(
        REPO_ROOT / "samples/pdf/malformed-001.pdf",
        b"%PDF-1.4\nthis is not a valid pdf body\n",
    )
    write_bytes(REPO_ROOT / "samples/pdf/no-text-001.pdf", build_blank_pdf())
    write_bytes(
        REPO_ROOT / "samples/pdf/encrypted-001.pdf",
        encrypt_pdf(build_text_pdf([contract_text]), FIXTURE_PDF_PASSWORD),
    )
    page_limit_pages = [f"Synthetic page {index}" for index in range(1, 4)]
    write_bytes(
        REPO_ROOT / "samples/pdf/page-limit-001.pdf",
        build_text_pdf(page_limit_pages),
    )


if __name__ == "__main__":
    main()

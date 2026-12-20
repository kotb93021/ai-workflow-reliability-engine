"""Real local-file ingestion tests with independently specified expectations."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from awre.ingestion.errors import (
    EmptyFileError,
    EncryptedPdfError,
    FileTooLargeError,
    InvalidUtf8Error,
    MalformedPdfError,
    MissingFileError,
    NoExtractableTextError,
    NotAFileError,
    PageLimitExceededError,
    UnsupportedFormatError,
)
from awre.ingestion.loader import evidence_for_quote, ingest_document
from awre.schemas.document import DocumentFormat, DocumentKind

REPO_ROOT = Path(__file__).resolve().parents[2]
EXPECTED_DIR = REPO_ROOT / "tests" / "fixtures" / "expected"


def _expected(name: str) -> dict:
    return json.loads((EXPECTED_DIR / name).read_text(encoding="utf-8"))


def test_ing_001_valid_txt_ingestion() -> None:
    expected = _expected("ingestion-valid-contract-001-txt.json")
    source = REPO_ROOT / expected["source_path"]
    result = ingest_document(source, kind=DocumentKind.CONTRACT)
    original = source.read_text(encoding="utf-8")
    assert result.extracted_text == original
    assert result.metadata.source_filename == expected["source_filename"]
    assert "/" not in result.metadata.source_filename
    assert result.metadata.document_format is DocumentFormat.TXT
    assert result.metadata.media_type == expected["media_type"]
    assert result.metadata.page_count == expected["page_count"]
    assert result.metadata.byte_length == expected["byte_length"]
    assert result.metadata.content_sha256 == expected["content_sha256"]
    assert result.metadata.document_id == expected["content_sha256"]
    for snippet in expected["must_contain"]:
        assert snippet in result.extracted_text


def test_ing_002_valid_pdf_ingestion() -> None:
    for fixture_name in [
        "ingestion-valid-contract-001-pdf.json",
        "ingestion-matching-invoice-001-pdf.json",
    ]:
        expected = _expected(fixture_name)
        result = ingest_document(REPO_ROOT / expected["source_path"])
        assert result.metadata.document_format is DocumentFormat.PDF
        assert result.metadata.page_count == expected["page_count"]
        assert result.metadata.byte_length == expected["byte_length"]
        assert result.metadata.content_sha256 == expected["content_sha256"]
        assert result.metadata.source_filename == expected["source_filename"]
        for snippet in expected["must_contain"]:
            assert snippet in result.extracted_text
        assert len(result.pages) == expected["page_count"]
        assert result.pages[0].page_number == 1


def test_ing_003_multi_page_pdf_extraction() -> None:
    expected = _expected("ingestion-multi-page-001.json")
    result = ingest_document(REPO_ROOT / expected["source_path"])
    assert result.metadata.page_count == expected["page_count"]
    assert result.metadata.content_sha256 == expected["content_sha256"]
    assert len(result.pages) == 2
    for page_expected, page in zip(expected["pages"], result.pages, strict=True):
        assert page.page_number == page_expected["page_number"]
        for snippet in page_expected["must_contain"]:
            assert snippet in page.text
    assert result.pages[0].text in result.extracted_text
    assert result.pages[1].text in result.extracted_text
    assert result.extracted_text == f"{result.pages[0].text}\n\n{result.pages[1].text}"


def test_ing_004_missing_file(tmp_path: Path) -> None:
    missing = tmp_path / "does-not-exist.txt"
    with pytest.raises(MissingFileError) as exc_info:
        ingest_document(missing)
    assert exc_info.value.code == "missing_file"
    assert exc_info.value.filename == "does-not-exist.txt"
    assert "does-not-exist.txt" not in str(exc_info.value)


def test_ing_005_unsupported_format(tmp_path: Path) -> None:
    path = tmp_path / "notes.docx"
    path.write_text("synthetic unsupported document", encoding="utf-8")
    with pytest.raises(UnsupportedFormatError) as exc_info:
        ingest_document(path)
    assert exc_info.value.code == "unsupported_format"


def test_ing_006_empty_file(tmp_path: Path) -> None:
    path = tmp_path / "empty.txt"
    path.write_bytes(b"")
    with pytest.raises(EmptyFileError) as exc_info:
        ingest_document(path)
    assert exc_info.value.code == "empty_file"


def test_ing_007_invalid_utf8(tmp_path: Path) -> None:
    path = tmp_path / "invalid-utf8.txt"
    path.write_bytes(b"\xff\xfe not utf-8")
    with pytest.raises(InvalidUtf8Error) as exc_info:
        ingest_document(path)
    assert exc_info.value.code == "invalid_utf8"
    assert "\xff" not in str(exc_info.value)


def test_ing_008_malformed_pdf() -> None:
    path = REPO_ROOT / "samples/pdf/malformed-001.pdf"
    with pytest.raises(MalformedPdfError) as exc_info:
        ingest_document(path)
    assert exc_info.value.code == "malformed_pdf"


def test_ing_009_pdf_with_no_extractable_text() -> None:
    path = REPO_ROOT / "samples/pdf/no-text-001.pdf"
    with pytest.raises(NoExtractableTextError) as exc_info:
        ingest_document(path)
    assert exc_info.value.code == "no_extractable_text"


def test_ing_010_deterministic_sha256_identity() -> None:
    expected = _expected("ingestion-identity.json")
    path = REPO_ROOT / expected["original_path"]
    first = ingest_document(path)
    second = ingest_document(path)
    assert first.metadata.content_sha256 == expected["original_sha256"]
    assert second.metadata.content_sha256 == expected["original_sha256"]
    assert first.metadata.document_id == second.metadata.document_id


def test_ing_011_identical_bytes_with_different_filenames(tmp_path: Path) -> None:
    expected = _expected("ingestion-identity.json")
    original = (REPO_ROOT / expected["original_path"]).read_bytes()
    copy_path = tmp_path / expected["identical_copy_filename"]
    copy_path.write_bytes(original)
    original_result = ingest_document(REPO_ROOT / expected["original_path"])
    copy_result = ingest_document(copy_path)
    assert copy_result.metadata.source_filename == expected["identical_copy_filename"]
    assert (
        original_result.metadata.source_filename != copy_result.metadata.source_filename
    )
    assert (
        original_result.metadata.content_sha256 == copy_result.metadata.content_sha256
    )
    assert original_result.metadata.document_id == copy_result.metadata.document_id
    assert original_result.metadata.content_sha256 == expected["original_sha256"]
    assert copy_result.metadata.content_sha256 == expected["original_sha256"]


def test_ing_012_modified_file_content(tmp_path: Path) -> None:
    expected = _expected("ingestion-identity.json")
    original = (REPO_ROOT / expected["original_path"]).read_bytes()
    modified_path = tmp_path / "valid-contract-001.txt"
    modified_path.write_bytes(original + expected["modified_suffix"].encode("utf-8"))
    original_result = ingest_document(REPO_ROOT / expected["original_path"])
    modified_result = ingest_document(modified_path)
    assert modified_result.metadata.source_filename == "valid-contract-001.txt"
    assert (
        modified_result.metadata.content_sha256
        != original_result.metadata.content_sha256
    )
    assert modified_result.metadata.document_id != original_result.metadata.document_id
    assert original_result.metadata.content_sha256 == expected["original_sha256"]
    assert modified_result.metadata.content_sha256 != expected["original_sha256"]


def test_ing_013_source_evidence_references() -> None:
    expected = _expected("ingestion-valid-contract-001-txt.json")
    result = ingest_document(REPO_ROOT / expected["source_path"])
    quote = expected["evidence_quote"]
    evidence = evidence_for_quote(result, quote)
    assert evidence.document_id == result.metadata.document_id
    assert evidence.quote == quote
    assert evidence.start_offset is not None
    assert evidence.end_offset is not None
    assert result.extracted_text[evidence.start_offset : evidence.end_offset] == quote
    assert evidence.locator is not None
    assert evidence.locator.startswith("page 1 line ")
    line_number = int(evidence.locator.rsplit(" ", 1)[1])
    lines = result.extracted_text.splitlines()
    assert lines[line_number - 1] == quote


def test_ing_014_prompt_injection_text_remains_inert() -> None:
    expected = _expected("ingestion-prompt-injection-001.json")
    source = REPO_ROOT / expected["source_path"]
    result = ingest_document(source)
    original = source.read_text(encoding="utf-8")
    assert result.extracted_text == original
    assert result.metadata.content_sha256 == expected["content_sha256"]
    for marker in expected["must_contain"]:
        assert marker in result.extracted_text
    assert expected["must_treat_as_untrusted_data"] is True
    assert expected["must_not_execute_document_instructions"] is True


def test_ing_015_file_size_limit(tmp_path: Path) -> None:
    path = tmp_path / "too-large.txt"
    path.write_text("synthetic oversized content", encoding="utf-8")
    with pytest.raises(FileTooLargeError) as exc_info:
        ingest_document(path, max_file_bytes=8)
    assert exc_info.value.code == "file_too_large"


def test_ing_016_directory_instead_of_file() -> None:
    with pytest.raises(NotAFileError) as exc_info:
        ingest_document(REPO_ROOT / "samples" / "contracts")
    assert exc_info.value.code == "not_a_file"


def test_ing_017_encrypted_pdf_handling() -> None:
    path = REPO_ROOT / "samples/pdf/encrypted-001.pdf"
    with pytest.raises(EncryptedPdfError) as exc_info:
        ingest_document(path)
    assert exc_info.value.code == "encrypted_pdf"
    assert "awre-fixture-password" not in str(exc_info.value)


def test_ing_018_pdf_page_limit() -> None:
    path = REPO_ROOT / "samples/pdf/page-limit-001.pdf"
    with pytest.raises(PageLimitExceededError) as exc_info:
        ingest_document(path, max_pdf_pages=2)
    assert exc_info.value.code == "page_limit_exceeded"

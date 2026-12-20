"""Deterministic field verification against labeled source text.

Expected source values are parsed from the ingested document. They are not
derived from the model extraction. A located quote is not enough: the quote
must support the claimed field.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Protocol

from awre.ingestion.loader import IngestionResult
from awre.schemas.document import DocumentKind
from awre.schemas.evidence import SourceEvidenceReference
from awre.schemas.fields import FieldPresence
from awre.validation.evidence import (
    LocationStatus,
    claimed_page_from_locator,
    locate_quote,
)
from awre.validation.models import (
    FieldVerificationResult,
    FieldVerificationStatus,
    LocatedEvidence,
    SourceSpan,
)
from awre.validation.normalization import (
    MoneyParseStatus,
    collapse_whitespace,
    money_values_equal,
    parse_source_currency,
    parse_source_money,
)
from awre.validation.rules import (
    AMOUNT_FIELD_NAMES,
    CONFLICTING_TOTAL_LABELS,
    NON_TOTAL_AMOUNT_LABELS,
    SUPPORTED_LAYOUT_LABELS,
    VerificationRules,
)


@dataclass(frozen=True)
class LabeledValue:
    label: str
    value: str
    page_number: int
    line_number: int
    start_offset: int
    end_offset: int
    line_text: str


def layout_is_supported(
    ingested: IngestionResult, kind: DocumentKind, rules: VerificationRules
) -> bool:
    labels = {item.label for item in parse_labeled_values(ingested)}
    required_labels = {
        label
        for field_name in rules.required_fields(kind)
        for label in rules.field_labels(kind).get(field_name, ())
    }
    return bool(labels & required_labels) or bool(labels & SUPPORTED_LAYOUT_LABELS)


def parse_labeled_values(ingested: IngestionResult) -> list[LabeledValue]:
    found: list[LabeledValue] = []
    for page in ingested.pages:
        cursor = page.start_offset
        for line_number, line in enumerate(
            page.text.splitlines(keepends=True), start=1
        ):
            raw_line = line.rstrip("\r\n")
            stripped = raw_line.strip()
            if ":" in stripped:
                label, value = stripped.split(":", 1)
                label = label.strip()
                value = value.strip()
                if label:
                    start = ingested.extracted_text.find(raw_line, cursor)
                    if start < 0:
                        start = cursor
                    found.append(
                        LabeledValue(
                            label=label,
                            value=value,
                            page_number=page.page_number,
                            line_number=line_number,
                            start_offset=start,
                            end_offset=start + len(raw_line),
                            line_text=raw_line,
                        )
                    )
            cursor += len(line)
    return found


def _values_for_labels(
    labeled: list[LabeledValue], labels: tuple[str, ...]
) -> list[LabeledValue]:
    wanted = {label.lower() for label in labels}
    return [item for item in labeled if item.label.lower() in wanted]


class VerifiableField(Protocol):
    """A field whose presence and claimed value can be checked independently of its type."""

    @property
    def presence(self) -> FieldPresence: ...

    @property
    def value(self) -> object: ...

    @property
    def evidence(self) -> list[SourceEvidenceReference]: ...


def _extracted_text(field: VerifiableField) -> str | None:
    if field.value is None:
        return None
    if isinstance(field.value, Decimal):
        return format(field.value, "f")
    return str(field.value)


def _candidate_quote(
    field: VerifiableField,
) -> tuple[str | None, int | None, str | None]:
    if not field.evidence:
        return None, None, None
    evidence = field.evidence[0]
    return (
        evidence.quote,
        claimed_page_from_locator(evidence.locator),
        evidence.document_id,
    )


def _span_from_label(item: LabeledValue) -> SourceSpan:
    return SourceSpan(
        start_offset=item.start_offset,
        end_offset=item.end_offset,
        page_number=item.page_number,
        original_quote=item.line_text,
    )


def _result(
    *,
    field_name: str,
    extracted: str | None,
    source: str | None,
    status: FieldVerificationStatus,
    reason_code: str,
    explanation: str,
    document_id: str,
    rule_id: str,
    located: LocatedEvidence | None = None,
    page_number: int | None = None,
    span: SourceSpan | None = None,
    quote: str | None = None,
) -> FieldVerificationResult:
    return FieldVerificationResult(
        field_name=field_name,
        original_extracted_value=extracted,
        observed_source_value=source,
        status=status,
        reason_code=reason_code,
        explanation=explanation,
        document_id=document_id,
        page_number=page_number
        if page_number is not None
        else (located.page_number if located else None),
        source_span=span if span is not None else (located.span if located else None),
        original_quote=quote
        if quote is not None
        else (located.original_quote if located else None),
        located_evidence=located,
        rule_id=rule_id,
    )


def _label_for_occurrence(
    labeled: list[LabeledValue],
    start_offset: int,
    end_offset: int,
) -> LabeledValue | None:
    covering = [
        item
        for item in labeled
        if item.start_offset <= start_offset and end_offset <= item.end_offset + 1
    ]
    if covering:
        return covering[0]
    nearest = [
        item
        for item in labeled
        if item.start_offset <= start_offset < item.end_offset
        or start_offset <= item.start_offset < end_offset
    ]
    return nearest[0] if nearest else None


def _quote_supports_field(
    field_name: str,
    labels: tuple[str, ...],
    occurrence_label: LabeledValue | None,
) -> tuple[bool, str, str]:
    if occurrence_label is None:
        return (
            False,
            "WRONG_FIELD_EVIDENCE",
            "located quote is not attached to a documented field label",
        )
    label = occurrence_label.label
    if field_name in AMOUNT_FIELD_NAMES:
        if label in NON_TOTAL_AMOUNT_LABELS or label.lower() in {
            item.lower() for item in NON_TOTAL_AMOUNT_LABELS
        }:
            reason = (
                "SUBTOTAL_USED_AS_TOTAL"
                if label.lower() == "subtotal"
                else "WRONG_FIELD_EVIDENCE"
            )
            return (
                False,
                reason,
                f"quote belongs to {label}, which is not the claimed total field",
            )
        if label in CONFLICTING_TOTAL_LABELS:
            return (
                False,
                "WRONG_FIELD_EVIDENCE",
                "quote uses an undocumented total label",
            )
    allowed = {item.lower() for item in labels}
    if label.lower() not in allowed:
        return (
            False,
            "WRONG_FIELD_EVIDENCE",
            "located quote supports a different source field",
        )
    return (
        True,
        "EVIDENCE_SUPPORTS_FIELD",
        "located quote is attached to the claimed field label",
    )


def _independent_source_observation(
    field_name: str,
    labeled: list[LabeledValue],
    labels: tuple[str, ...],
) -> tuple[
    str | None,
    FieldVerificationStatus | None,
    str | None,
    str | None,
    LabeledValue | None,
]:
    matches = _values_for_labels(labeled, labels)
    if field_name in AMOUNT_FIELD_NAMES:
        conflicting = _values_for_labels(labeled, CONFLICTING_TOTAL_LABELS)
        combined = matches + [item for item in conflicting if item not in matches]
        distinct = {
            collapse_whitespace(item.value)
            for item in combined
            if item.value not in {"", "[MISSING]"}
        }
        if len(distinct) > 1:
            return (
                None,
                FieldVerificationStatus.AMBIGUOUS,
                "CONFLICTING_SOURCE_VALUES",
                "source contains conflicting total labels or values",
                None,
            )
        matches = combined or matches
    if not matches:
        return (
            None,
            FieldVerificationStatus.MISSING,
            "FIELD_LABEL_MISSING" if field_name != "currency" else "MISSING_CURRENCY",
            "required source label is absent",
            None,
        )
    usable = [item for item in matches if item.value not in {"", "[MISSING]"}]
    if not usable:
        return (
            None,
            FieldVerificationStatus.MISSING,
            "MISSING_REQUIRED_FIELD",
            "source label is present but the value is missing",
            matches[0],
        )
    distinct_values = {collapse_whitespace(item.value) for item in usable}
    if len(distinct_values) > 1:
        return (
            None,
            FieldVerificationStatus.AMBIGUOUS,
            "CONFLICTING_SOURCE_VALUES",
            "duplicate source labels carry different values",
            None,
        )
    chosen = usable[0]
    if field_name in AMOUNT_FIELD_NAMES:
        parsed = parse_source_money(chosen.value)
        if parsed.status is MoneyParseStatus.AMBIGUOUS:
            return (
                chosen.value,
                FieldVerificationStatus.AMBIGUOUS,
                "AMBIGUOUS_MONEY_FORMAT",
                parsed.reason,
                chosen,
            )
        if parsed.status is not MoneyParseStatus.PARSED or parsed.amount is None:
            return (
                chosen.value,
                FieldVerificationStatus.UNVERIFIABLE,
                "UNSUPPORTED_MONEY_FORMAT",
                parsed.reason,
                chosen,
            )
        return (format(parsed.amount, "f"), None, None, None, chosen)
    if field_name == "currency":
        currency = parse_source_currency(chosen.value)
        if currency is None:
            return (
                chosen.value,
                FieldVerificationStatus.UNVERIFIABLE,
                "BARE_OR_UNSUPPORTED_CURRENCY",
                "source currency is not an explicit three-letter code",
                chosen,
            )
        return (currency, None, None, None, chosen)
    return (chosen.value, None, None, None, chosen)


def verify_field(
    *,
    ingested: IngestionResult,
    kind: DocumentKind,
    field_name: str,
    field: VerifiableField,
    labeled: list[LabeledValue],
    rules: VerificationRules,
    layout_supported: bool,
) -> FieldVerificationResult:
    document_id = ingested.metadata.document_id
    extracted = _extracted_text(field)
    rule_id = f"{rules.version}:{kind.value}:{field_name}"
    labels = rules.field_labels(kind).get(field_name, ())

    if not layout_supported:
        return _result(
            field_name=field_name,
            extracted=extracted,
            source=None,
            status=FieldVerificationStatus.UNVERIFIABLE,
            reason_code="UNSUPPORTED_LAYOUT",
            explanation="document layout is outside the documented labeled synthetic formats",
            document_id=document_id,
            rule_id=rule_id,
        )

    source_value, source_status, source_reason, source_explanation, source_item = (
        _independent_source_observation(field_name, labeled, labels)
    )

    if field.presence is FieldPresence.UNCERTAIN:
        return _result(
            field_name=field_name,
            extracted=extracted,
            source=source_value,
            status=FieldVerificationStatus.AMBIGUOUS,
            reason_code="EXTRACTION_UNCERTAIN",
            explanation="extracted field is marked uncertain and cannot be fully verified",
            document_id=document_id,
            rule_id=rule_id,
            page_number=None if source_item is None else source_item.page_number,
            span=None if source_item is None else _span_from_label(source_item),
            quote=None if source_item is None else source_item.line_text,
        )

    if field.presence is FieldPresence.MISSING or field.value is None:
        status = FieldVerificationStatus.MISSING
        reason = (
            "MISSING_REQUIRED_FIELD" if field_name != "currency" else "MISSING_CURRENCY"
        )
        explanation = "extracted required field is missing"
        if source_status is FieldVerificationStatus.MISSING:
            explanation = "required field is missing from the extraction and from the source labels"
        return _result(
            field_name=field_name,
            extracted=None,
            source=source_value,
            status=status,
            reason_code=reason,
            explanation=explanation,
            document_id=document_id,
            rule_id=rule_id,
            page_number=None if source_item is None else source_item.page_number,
            span=None if source_item is None else _span_from_label(source_item),
            quote=None if source_item is None else source_item.line_text,
        )

    if source_status is not None:
        return _result(
            field_name=field_name,
            extracted=extracted,
            source=source_value,
            status=source_status,
            reason_code=source_reason or "UNVERIFIABLE_SOURCE",
            explanation=source_explanation or "source field could not be established",
            document_id=document_id,
            rule_id=rule_id,
            page_number=None if source_item is None else source_item.page_number,
            span=None if source_item is None else _span_from_label(source_item),
            quote=None if source_item is None else source_item.line_text,
        )

    quote, claimed_page, evidence_document_id = _candidate_quote(field)
    if quote is None:
        return _result(
            field_name=field_name,
            extracted=extracted,
            source=source_value,
            status=FieldVerificationStatus.EVIDENCE_NOT_FOUND,
            reason_code="EVIDENCE_QUOTE_NOT_FOUND",
            explanation="extraction did not supply a candidate quote",
            document_id=document_id,
            rule_id=rule_id,
        )

    location = locate_quote(
        ingested,
        quote,
        claimed_page=claimed_page,
        evidence_document_id=evidence_document_id,
    )
    if location.status is LocationStatus.DOCUMENT_MISMATCH:
        return _result(
            field_name=field_name,
            extracted=extracted,
            source=source_value,
            status=FieldVerificationStatus.EVIDENCE_MISMATCH,
            reason_code=location.reason_code,
            explanation=location.explanation,
            document_id=document_id,
            rule_id=rule_id,
        )
    if location.status is LocationStatus.PAGE_NOT_FOUND:
        return _result(
            field_name=field_name,
            extracted=extracted,
            source=source_value,
            status=FieldVerificationStatus.EVIDENCE_MISMATCH,
            reason_code=location.reason_code,
            explanation=location.explanation,
            document_id=document_id,
            rule_id=rule_id,
        )
    if location.status is LocationStatus.PAGE_MISMATCH:
        return _result(
            field_name=field_name,
            extracted=extracted,
            source=source_value,
            status=FieldVerificationStatus.EVIDENCE_MISMATCH,
            reason_code=location.reason_code,
            explanation=location.explanation,
            document_id=document_id,
            rule_id=rule_id,
        )
    if location.status is LocationStatus.AMBIGUOUS:
        contexts = []
        for occurrence in location.occurrences:
            label = _label_for_occurrence(
                labeled, occurrence.start_offset, occurrence.end_offset
            )
            contexts.append(
                None if label is None else (label.label, label.value, label.page_number)
            )
        unique_contexts = {item for item in contexts}
        if len(unique_contexts) > 1 or any(item is None for item in unique_contexts):
            return _result(
                field_name=field_name,
                extracted=extracted,
                source=source_value,
                status=FieldVerificationStatus.AMBIGUOUS,
                reason_code="REPEATED_AMBIGUOUS_EVIDENCE",
                explanation="repeated quote appears in different contexts and was not assigned arbitrarily",
                document_id=document_id,
                rule_id=rule_id,
            )
        return _result(
            field_name=field_name,
            extracted=extracted,
            source=source_value,
            status=FieldVerificationStatus.AMBIGUOUS,
            reason_code="REPEATED_AMBIGUOUS_EVIDENCE",
            explanation="repeated quote was not assigned to an arbitrary occurrence",
            document_id=document_id,
            rule_id=rule_id,
        )
    if location.status is not LocationStatus.LOCATED or location.located is None:
        status = FieldVerificationStatus.EVIDENCE_NOT_FOUND
        return _result(
            field_name=field_name,
            extracted=extracted,
            source=source_value,
            status=status,
            reason_code=location.reason_code,
            explanation=location.explanation,
            document_id=document_id,
            rule_id=rule_id,
        )

    located = location.located
    occurrence_label = _label_for_occurrence(
        labeled, located.span.start_offset, located.span.end_offset
    )
    supports, support_reason, support_explanation = _quote_supports_field(
        field_name, labels, occurrence_label
    )
    if not supports:
        contradicted = False
        if (
            field_name in AMOUNT_FIELD_NAMES
            and source_value is not None
            and extracted is not None
        ):
            source_money = parse_source_money(source_value)
            extracted_money = parse_source_money(extracted)
            if (
                source_money.amount is not None
                and extracted_money.amount is not None
                and not money_values_equal(source_money.amount, extracted_money.amount)
            ):
                contradicted = True
        return _result(
            field_name=field_name,
            extracted=extracted,
            source=source_value,
            status=(
                FieldVerificationStatus.CONTRADICTED
                if contradicted
                else FieldVerificationStatus.EVIDENCE_MISMATCH
            ),
            reason_code=support_reason,
            explanation=support_explanation,
            document_id=document_id,
            rule_id=rule_id,
            located=located,
        )

    if field_name in AMOUNT_FIELD_NAMES:
        extracted_money = parse_source_money(extracted or "")
        source_money = parse_source_money(source_value or "")
        if extracted_money.amount is None or source_money.amount is None:
            return _result(
                field_name=field_name,
                extracted=extracted,
                source=source_value,
                status=FieldVerificationStatus.UNVERIFIABLE,
                reason_code="UNSUPPORTED_MONEY_FORMAT",
                explanation="amount could not be compared with documented money rules",
                document_id=document_id,
                rule_id=rule_id,
                located=located,
            )
        if not money_values_equal(extracted_money.amount, source_money.amount):
            extracted_digits = (extracted or "").replace(".", "")
            source_digits = format(source_money.amount, "f").replace(".", "")
            reason = (
                "NUMERIC_SUBSTRING_INSUFFICIENT"
                if extracted_digits
                and extracted_digits in source_digits
                and extracted_money.amount != source_money.amount
                else "VALUE_CONTRADICTED"
            )
            return _result(
                field_name=field_name,
                extracted=extracted,
                source=source_value,
                status=FieldVerificationStatus.CONTRADICTED,
                reason_code=reason,
                explanation="independently parsed source amount differs from the extracted claim",
                document_id=document_id,
                rule_id=rule_id,
                located=located,
            )
        if source_money.currency_code and extracted_money.currency_code:
            if source_money.currency_code != extracted_money.currency_code:
                return _result(
                    field_name=field_name,
                    extracted=extracted,
                    source=source_value,
                    status=FieldVerificationStatus.CONTRADICTED,
                    reason_code="CURRENCY_CONTRADICTED",
                    explanation="amount currency code differs from the source amount currency",
                    document_id=document_id,
                    rule_id=rule_id,
                    located=located,
                )
    elif collapse_whitespace(extracted or "") != collapse_whitespace(
        source_value or ""
    ):
        return _result(
            field_name=field_name,
            extracted=extracted,
            source=source_value,
            status=FieldVerificationStatus.CONTRADICTED,
            reason_code="VALUE_CONTRADICTED"
            if field_name != "currency"
            else "CURRENCY_CONTRADICTED",
            explanation="independently observed source value differs from the extracted claim",
            document_id=document_id,
            rule_id=rule_id,
            located=located,
        )

    return _result(
        field_name=field_name,
        extracted=extracted,
        source=source_value,
        status=FieldVerificationStatus.VERIFIED,
        reason_code="VERIFIED_AGAINST_SOURCE",
        explanation="independently located evidence supports the claimed field value",
        document_id=document_id,
        rule_id=rule_id,
        located=located,
    )


def source_values_for_kind(
    ingested: IngestionResult,
    kind: DocumentKind,
    rules: VerificationRules,
) -> dict[str, str | None]:
    labeled = parse_labeled_values(ingested)
    observed: dict[str, str | None] = {}
    for field_name, labels in rules.field_labels(kind).items():
        value, status, _, _, _ = _independent_source_observation(
            field_name, labeled, labels
        )
        observed[field_name] = None if status is not None else value
    return observed

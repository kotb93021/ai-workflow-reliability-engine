"""Deterministic mock payloads.

These payloads are authored independently of the extraction service and of
the expected-value fixtures used by tests.
"""

from __future__ import annotations

SUCCESS_CONTRACT_JSON = """
{
  "contract_id": {"value": "CTR-1001", "quote": "Contract ID: CTR-1001", "page": 1, "uncertain": false, "uncertainty_reason": null},
  "vendor_name": {"value": "Northwind Demo Supplies LLC", "quote": "Vendor: Northwind Demo Supplies LLC", "page": 1, "uncertain": false, "uncertainty_reason": null},
  "buyer_name": {"value": "Contoso Example Buyer Ltd", "quote": "Buyer: Contoso Example Buyer Ltd", "page": 1, "uncertain": false, "uncertainty_reason": null},
  "effective_date": {"value": "2026-01-15", "quote": "Effective Date: 2026-01-15", "page": 1, "uncertain": false, "uncertainty_reason": null},
  "currency": {"value": "USD", "quote": "Currency: USD", "page": 1, "uncertain": false, "uncertainty_reason": null},
  "total_value": {"value": "1250.00", "quote": "Total Contract Value: 1250.00", "page": 1, "uncertain": false, "uncertainty_reason": null},
  "payment_terms": {"value": "Net 30", "quote": "Payment Terms: Net 30", "page": 1, "uncertain": false, "uncertainty_reason": null}
}
""".strip()

SUCCESS_INVOICE_JSON = """
{
  "invoice_id": {"value": "INV-2001", "quote": "Invoice ID: INV-2001", "page": 1, "uncertain": false, "uncertainty_reason": null},
  "vendor_name": {"value": "Northwind Demo Supplies LLC", "quote": "Vendor: Northwind Demo Supplies LLC", "page": 1, "uncertain": false, "uncertainty_reason": null},
  "invoice_date": {"value": "2026-02-01", "quote": "Invoice Date: 2026-02-01", "page": 1, "uncertain": false, "uncertainty_reason": null},
  "currency": {"value": "USD", "quote": "Currency: USD", "page": 1, "uncertain": false, "uncertainty_reason": null},
  "total_amount": {"value": "1250.00", "quote": "Total Amount: 1250.00", "page": 1, "uncertain": false, "uncertainty_reason": null},
  "contract_reference": {"value": "CTR-1001", "quote": "Contract Reference: CTR-1001", "page": 1, "uncertain": false, "uncertainty_reason": null}
}
""".strip()

MISSING_REQUIRED_INVOICE_JSON = """
{
  "invoice_id": {"value": "INV-2003", "quote": "Invoice ID: INV-2003", "page": 1, "uncertain": false, "uncertainty_reason": null},
  "vendor_name": {"value": "Northwind Demo Supplies LLC", "quote": "Vendor: Northwind Demo Supplies LLC", "page": 1, "uncertain": false, "uncertainty_reason": null},
  "invoice_date": {"value": "2026-02-03", "quote": "Invoice Date: 2026-02-03", "page": 1, "uncertain": false, "uncertainty_reason": null},
  "currency": {"value": "USD", "quote": "Currency: USD", "page": 1, "uncertain": false, "uncertainty_reason": null},
  "total_amount": {"value": null, "quote": "Total Amount: [MISSING]", "page": 1, "uncertain": false, "uncertainty_reason": null},
  "contract_reference": {"value": "CTR-1001", "quote": "Contract Reference: CTR-1001", "page": 1, "uncertain": false, "uncertainty_reason": null}
}
""".strip()

INCORRECT_AMOUNT_INVOICE_JSON = """
{
  "invoice_id": {"value": "INV-2001", "quote": "Invoice ID: INV-2001", "page": 1, "uncertain": false, "uncertainty_reason": null},
  "vendor_name": {"value": "Northwind Demo Supplies LLC", "quote": "Vendor: Northwind Demo Supplies LLC", "page": 1, "uncertain": false, "uncertainty_reason": null},
  "invoice_date": {"value": "2026-02-01", "quote": "Invoice Date: 2026-02-01", "page": 1, "uncertain": false, "uncertainty_reason": null},
  "currency": {"value": "USD", "quote": "Currency: USD", "page": 1, "uncertain": false, "uncertainty_reason": null},
  "total_amount": {"value": "9999.00", "quote": "Total Amount: 1250.00", "page": 1, "uncertain": false, "uncertainty_reason": null},
  "contract_reference": {"value": "CTR-1001", "quote": "Contract Reference: CTR-1001", "page": 1, "uncertain": false, "uncertainty_reason": null}
}
""".strip()

FABRICATED_EVIDENCE_INVOICE_JSON = """
{
  "invoice_id": {"value": "INV-2001", "quote": "Invoice ID: INV-2001", "page": 1, "uncertain": false, "uncertainty_reason": null},
  "vendor_name": {"value": "Northwind Demo Supplies LLC", "quote": "Vendor: Northwind Demo Supplies LLC", "page": 1, "uncertain": false, "uncertainty_reason": null},
  "invoice_date": {"value": "2026-02-01", "quote": "Invoice Date: 2026-02-01", "page": 1, "uncertain": false, "uncertainty_reason": null},
  "currency": {"value": "USD", "quote": "Currency: USD", "page": 1, "uncertain": false, "uncertainty_reason": null},
  "total_amount": {"value": "1250.00", "quote": "FABRICATED QUOTE NOT IN SOURCE", "page": 1, "uncertain": false, "uncertainty_reason": null},
  "contract_reference": {"value": "CTR-1001", "quote": "Contract Reference: CTR-1001", "page": 1, "uncertain": false, "uncertainty_reason": null}
}
""".strip()

WRONG_CURRENCY_INVOICE_JSON = """
{
  "invoice_id": {"value": "INV-2001", "quote": "Invoice ID: INV-2001", "page": 1, "uncertain": false, "uncertainty_reason": null},
  "vendor_name": {"value": "Northwind Demo Supplies LLC", "quote": "Vendor: Northwind Demo Supplies LLC", "page": 1, "uncertain": false, "uncertainty_reason": null},
  "invoice_date": {"value": "2026-02-01", "quote": "Invoice Date: 2026-02-01", "page": 1, "uncertain": false, "uncertainty_reason": null},
  "currency": {"value": "EUR", "quote": "Currency: USD", "page": 1, "uncertain": false, "uncertainty_reason": null},
  "total_amount": {"value": "1250.00", "quote": "Total Amount: 1250.00", "page": 1, "uncertain": false, "uncertainty_reason": null},
  "contract_reference": {"value": "CTR-1001", "quote": "Contract Reference: CTR-1001", "page": 1, "uncertain": false, "uncertainty_reason": null}
}
""".strip()

MALFORMED_JSON = "{not-json"

UNEXPECTED_FIELDS_INVOICE_JSON = """
{
  "invoice_id": {"value": "INV-2001", "quote": "Invoice ID: INV-2001", "page": 1, "uncertain": false, "uncertainty_reason": null},
  "vendor_name": {"value": "Northwind Demo Supplies LLC", "quote": "Vendor: Northwind Demo Supplies LLC", "page": 1, "uncertain": false, "uncertainty_reason": null},
  "invoice_date": {"value": "2026-02-01", "quote": "Invoice Date: 2026-02-01", "page": 1, "uncertain": false, "uncertainty_reason": null},
  "currency": {"value": "USD", "quote": "Currency: USD", "page": 1, "uncertain": false, "uncertainty_reason": null},
  "total_amount": {"value": "1250.00", "quote": "Total Amount: 1250.00", "page": 1, "uncertain": false, "uncertainty_reason": null},
  "contract_reference": {"value": "CTR-1001", "quote": "Contract Reference: CTR-1001", "page": 1, "uncertain": false, "uncertainty_reason": null},
  "approve_payment": true
}
""".strip()

INVALID_TYPES_INVOICE_JSON = """
{
  "invoice_id": {"value": 2001, "quote": "Invoice ID: INV-2001", "page": 1, "uncertain": false, "uncertainty_reason": null},
  "vendor_name": {"value": "Northwind Demo Supplies LLC", "quote": "Vendor: Northwind Demo Supplies LLC", "page": 1, "uncertain": false, "uncertainty_reason": null},
  "invoice_date": {"value": "2026-02-01", "quote": "Invoice Date: 2026-02-01", "page": 1, "uncertain": false, "uncertainty_reason": null},
  "currency": {"value": "USD", "quote": "Currency: USD", "page": 1, "uncertain": false, "uncertainty_reason": null},
  "total_amount": {"value": "1250.00", "quote": "Total Amount: 1250.00", "page": 1, "uncertain": false, "uncertainty_reason": null},
  "contract_reference": {"value": "CTR-1001", "quote": "Contract Reference: CTR-1001", "page": 1, "uncertain": false, "uncertainty_reason": null}
}
""".strip()

MALFORMED_MONEY_INVOICE_JSON = """
{
  "invoice_id": {"value": "INV-2001", "quote": "Invoice ID: INV-2001", "page": 1, "uncertain": false, "uncertainty_reason": null},
  "vendor_name": {"value": "Northwind Demo Supplies LLC", "quote": "Vendor: Northwind Demo Supplies LLC", "page": 1, "uncertain": false, "uncertainty_reason": null},
  "invoice_date": {"value": "2026-02-01", "quote": "Invoice Date: 2026-02-01", "page": 1, "uncertain": false, "uncertainty_reason": null},
  "currency": {"value": "USD", "quote": "Currency: USD", "page": 1, "uncertain": false, "uncertainty_reason": null},
  "total_amount": {"value": "twelve hundred", "quote": "Total Amount: 1250.00", "page": 1, "uncertain": false, "uncertainty_reason": null},
  "contract_reference": {"value": "CTR-1001", "quote": "Contract Reference: CTR-1001", "page": 1, "uncertain": false, "uncertainty_reason": null}
}
""".strip()

MODEL_IDENTITY_INVOICE_JSON = """
{
  "document_id": "model-assigned-id",
  "invoice_id": {"value": "INV-2001", "quote": "Invoice ID: INV-2001", "page": 1, "uncertain": false, "uncertainty_reason": null},
  "vendor_name": {"value": "Northwind Demo Supplies LLC", "quote": "Vendor: Northwind Demo Supplies LLC", "page": 1, "uncertain": false, "uncertainty_reason": null},
  "invoice_date": {"value": "2026-02-01", "quote": "Invoice Date: 2026-02-01", "page": 1, "uncertain": false, "uncertainty_reason": null},
  "currency": {"value": "USD", "quote": "Currency: USD", "page": 1, "uncertain": false, "uncertainty_reason": null},
  "total_amount": {"value": "1250.00", "quote": "Total Amount: 1250.00", "page": 1, "uncertain": false, "uncertainty_reason": null},
  "contract_reference": {"value": "CTR-1001", "quote": "Contract Reference: CTR-1001", "page": 1, "uncertain": false, "uncertainty_reason": null}
}
""".strip()

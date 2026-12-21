# ADR-028: Local operations dashboard architecture

- Status: Accepted
- Date: 2026-12-21
- Task: Day 005 Task 001
- Requirements: REQ-094 to REQ-107

## Context

The local API already exposes health, metrics, workflow history, review decisions and invoice records. Operators still had to read JSON or Swagger to understand a stored execution. A dashboard that invented its own business rules, or that presented HTTP 200 as success, would hide the existing contracts.

## Decision

The dashboard is a same-origin client of the existing FastAPI application. It is served at `/dashboard` from `src/awre/dashboard/static`. The frontend is semantic HTML, CSS and modular JavaScript using the native Fetch API. It does not use React, a separate frontend server, a CDN or external fonts.

The dashboard does not read SQLite, call a provider, or reimplement routing, money comparison, deduplication or review transitions. Server validation remains authoritative. Untrusted API and document values are written with `textContent`.

Dashboard responses receive a same-origin Content-Security-Policy. API documentation keeps its existing Swagger assets, so that stricter policy is not applied globally.

Browser tests that need Chromium are an explicit `dashboard_browser` suite. The default Python suite and GitHub Actions stay offline and do not install a browser.

## Consequences

The local prototype can be demonstrated at `http://127.0.0.1:8000/dashboard`. It remains unauthenticated and loopback-only. Human review is not financial approval, and no payment action exists.

The dashboard cannot show a source-document preview, live stage progress, n8n health, or statistics that the API does not persist.

# Architecture Decision Records

This directory contains Architecture Decision Records (ADRs) for KRX Signal
Engine (provisional name; redeveloped from `gpt-quant-v2`).

## What is an ADR?

An ADR is a document that captures an important architectural decision made along with its context and consequences.

## ADR Index

| ID | Title | Status | Date |
|----|-------|--------|------|
| [ADR-001](001-clean-architecture.md) | Clean Architecture with DDD | Accepted | 2024-01-15 |
| [ADR-002](002-timescaledb.md) | Use TimescaleDB for Time-Series Data | Accepted | 2024-01-15 |
| [ADR-003](003-event-driven.md) | Event-Driven Architecture | Accepted | 2024-01-15 |
| [ADR-004](004-mcp-integration.md) | MCP Tool Interface for AI Agents | Accepted | 2024-01-15 |
| [ADR-005](005-abstract-broker.md) | Abstract Broker Interface | Accepted | 2024-01-15 |
| [ADR-006](006-kiwoom-broker.md) | KiwoomBroker as the Korean-Equity Broker Adapter | Accepted | 2026-09-07 |
| [ADR-007](007-typed-config-and-schemas.md) | Typed runtime env, named constants and ledger schemas | Accepted | 2026-12-07 |

## Template

New ADRs should follow the sections of [ADR-007](007-typed-config-and-schemas.md).

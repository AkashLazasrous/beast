# ADR-0003: Keep sessions in the database

**Date**: 2026-01-13
**Status**: accepted
**Deciders**: Mira Tolvan

## Context
Customers were logged out whenever we started a second server.

## Decision
We keep login sessions in the main database.

## Alternatives considered
- A separate memory store. Rejected for now: one more system to look after.

## Consequences
About 40 more small reads per second on the database.

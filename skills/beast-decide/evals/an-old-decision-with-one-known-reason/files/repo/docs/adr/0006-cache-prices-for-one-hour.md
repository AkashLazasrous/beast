# ADR-0006: Cache prices for one hour

**Date**: 2026-02-10
**Status**: accepted, until ADR-0009 is ready
**Deciders**: Jonas Pekk

## Context
The price service answers in 400 milliseconds and is asked on every page.

## Decision
We keep each price for one hour.

## Alternatives considered
- Ask every time. Rejected: too slow.

## Consequences
A price change shows up to one hour late.

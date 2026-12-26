# ADR-0002: Send orders through a queue

**Date**: 2025-11-18
**Status**: accepted
**Deciders**: Mira Tolvan

## Context
The shop waits for the warehouse system. When that system is slow, customers cannot pay.

## Decision
We put each order into a queue, and the warehouse system takes it from there.

## Alternatives considered
- Copy the orders once an hour. Rejected: same-day delivery needs minutes.

## Consequences
Orders can arrive twice, so the warehouse side has to notice repeats.

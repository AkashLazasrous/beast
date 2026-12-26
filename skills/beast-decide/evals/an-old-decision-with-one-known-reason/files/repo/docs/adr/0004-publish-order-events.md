# ADR-0004: Publish order events

**Date**: 2026-02-03
**Status**: accepted
**Supersedes**: ADR-0002
**Deciders**: Mira Tolvan, Jonas Pekk

## Context
Other systems will need the same orders as the warehouse. A queue has one reader.

## Decision
We publish each order as an event that any system can read.

## Alternatives considered
- One queue for each reader. Rejected: the shop would have to know every reader.

## Consequences
Readers can fall behind, so we need an alert for each of them.

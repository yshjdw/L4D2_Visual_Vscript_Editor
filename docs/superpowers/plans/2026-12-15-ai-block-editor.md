# AI block editor 26.20 Implementation Plan

> **For agentic workers:** Use superpowers:subagent-driven-development to implement this plan task-by-task.

**Goal:** Build the first usable version of provider-backed visual editing, explanations and built-in projects.

**Architecture:** Provider adapters normalize network events. A project-scoped tool session edits a detached draft. Qt presents the draft, handles approvals and commits one validated snapshot. Existing project serialization, generation and export stay authoritative.

**Tech Stack:** Python 3.10+, PySide6, SQLite, Windows credential store, unittest.

**Spec:** [AI editor](../specs/2026-12-15-ai-block-editor-design.md)

## Global Constraints

Keep keys outside projects. Enforce scope per request and tool. Favor native visual blocks. Preserve existing projects. Keep all network calls off the GUI thread.

## Review Focus

Check interrupted streams, stale drafts, selection leakage, raw-code bypasses and template overwrites. For each task run its failing test first, implement, then rerun with hydrated fixtures.

## Tasks

- [x] Test five provider protocols plus custom connections, implement adapters and credential-backed settings, and verify streaming, invalid parameters and failure paths.
- [x] Test scope, invalid edits, interdependent block operations, diagnostics and raw restrictions. Implement isolated tool sessions and compare context profiles.
- [x] Test comment round trips and four example journeys. Implement canvas comments, code generation and editable built-in templates.
- [x] Test sidebar and real menu paths with deterministic external responses. Integrate settings, prompts, bounded history, live draft, cancellation, apply, undo and project switching.
- [x] Exercise desktop verification, run full unittest discovery with the optional Squirrel CLI, inspect output and document verification limits.

## Verification on 2026-12-16

Windows offscreen Qt and a local HTTP fixture covered the desktop workflows. The TraceLine export matched its preview. Unittest ran 486 cases with the Squirrel 3.2 CLI, including all four built-in projects. Two historical project fixtures were unavailable and skipped. Existing SQLite connection warnings appeared in the legacy suite. Real provider usage and in-game behavior have not been measured.

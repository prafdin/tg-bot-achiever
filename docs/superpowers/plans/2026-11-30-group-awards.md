# Group Awards Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Apply a unique immutable group achievement from a private deployment file and show it in profiles, its detail page, and the next daily digest.

**Architecture:** A JSON file supplies slug, name, description and Telegram IDs. A CLI validates it against the access list; SQLite stores the award and its members atomically. Existing web and digest flows read the stored award.

**Tech Stack:** Python, SQLite, Starlette, pytest.

**Spec:** PRODUCT_CONCEPT.md

## Global Constraints

- A group award is issued once in total and its name, description, and membership cannot change.
- Consent is irrelevant to manual group awards and is not modified.
- A group award appears alongside personal awards and in the next daily digest.

## Review Focus

- Reapplying a file must not duplicate an award or digest.
- A changed file for an issued slug must fail without mutating history.
- IDs outside the access list and colliding built-in slugs must fail.
- A digest already sent today must schedule the award for tomorrow.
- The group page must remain protected and show only allowed members.

### Task 1: Storage and import

**Files:** `app/store.py`, `app/group_awards.py`, `tests/test_group_awards.py`

- [ ] Write tests for validation, atomic persistence, immutable reapply, consent independence, and digest timing.
- [ ] Run tests and observe expected failure.
- [ ] Add schema, store API, and JSON CLI.
- [ ] Run tests to green.

### Task 2: Web and digest

**Files:** `app/web.py`, `app/templates/achievement.html`, `tests/test_group_awards.py`

- [ ] Write profile, protected detail, and digest tests; observe failure.
- [ ] Add group awards to existing displays and digest.
- [ ] Run full pytest and diff check.

# Tiktoker Achievement Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Award «Тиктокерский» once after 50 observed messages containing Shorts, Reels, or TikTok video links.

**Architecture:** Extract qualifying links from Telegram `url` and `text_link` entities in memory. Persist one row per qualifying message for idempotent counting, then issue a permanent award during the daily check. Integrate the award into existing profile, detail, gallery, and digest paths.

**Tech Stack:** Python 3.10+, SQLite, Starlette, pytest.

**Spec:** `docs/superpowers/specs/2026-12-08-tiktoker-achievement-design.md`

## Global Constraints

- 50 distinct messages, at most one count per message; only matching short-video links.
- Respect existing consent and observation filters. Store no URL or text.
- Daily one-time award; keep historical awards and show only after first issue.
- Copy: «Тиктокерский», «Коллективная деградация налажена», «За 50 скинутых рилсиков».
- Image: `https://storage.yandexcloud.net/achievements.prafdin.space/tiktok.webp`.

## Review Focus

- A domain lookalike or unrelated URL must not count.
- Multiple links and repeated delivery of one message count once.
- `text_link` and Unicode before a URL must work with UTF-16 offsets.
- Replies and consent changes must follow current observation rules.
- The new award must appear in profile, detail, gallery and digest only after award.

### Task 1: Recognize short-video links

**Files:** Create `app/short_videos.py`; create `tests/test_short_videos.py`.

**Interfaces:** `has_short_video_link(message: dict) -> bool` reads `text` and `entities` and returns whether any qualifying URL exists.

- [ ] Write parameterized tests for supported platforms, nonmatching domains/paths, `text_link`, multiple entities, and UTF-16 offsets.
- [ ] Run tests and confirm failure because module/function is absent.
- [ ] Implement URL extraction and exact host/path matching, without network calls.
- [ ] Run focused tests and confirm pass; commit.

### Task 2: Count messages and award

**Files:** Modify `app/store.py`; modify `tests/test_store.py`; update `PRODUCT_CONCEPT.md` and `app/templates/data_policy.html`.

**Interfaces:** `Store.record_message(...)` calls `has_short_video_link`; `Store.tiktoker_award_day(user_id)` returns date or `None`.

- [ ] Write tests for 50 distinct messages, duplicates, consent, replies, daily one-time award, and digest.
- [ ] Run tests and confirm expected failure.
- [ ] Add `short_video_messages` and `tiktoker_awards` tables, count with existing consent filters, and include the award in digest and discovery queries.
- [ ] Update product concept and data policy; run focused tests and commit.

### Task 3: Show the award

**Files:** Modify `app/web.py`; modify `tests/test_web.py`.

- [ ] Write tests for hidden-before-award and detail/profile/gallery/image-after-award.
- [ ] Run tests and confirm expected failure.
- [ ] Add the award to web registries and views with exact copy and image.
- [ ] Run full suite and `git diff --check`; commit.

### Task 4: Integrate

- [ ] Review final diff and test results, then publish through the established PR, build, release and manual deploy workflows if deployment is authorized.

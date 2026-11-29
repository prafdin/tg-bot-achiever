# Automatic version and release flow implementation plan

> **For agentic workers:** Use `superpowers:executing-plans` to implement this plan task by task.

**Goal:** Propose version bumps automatically, publish a verifiable GitHub Release after the corresponding main build succeeds, and keep both deployments manual and release based.

**Architecture:** Release Please opens a version PR from Conventional Commits and creates the GitHub Release after its merge. A separate workflow starts only after a successful main build has completed; it runs Release Please and reconciles the GitHub Release with `release.json` and the versioned GHCR tag. Both environments use the same version and pinned image through the existing deployment handler. No workflow invokes deployment.

**Tech Stack:** GitHub Actions, Release Please v4 pinned by commit SHA, GH CLI, Bash, Python 3, Docker/GHCR.

**Spec:** Decisions in the 2026-11-30 conversation: automatic version bump; GitHub Release before stage; stage and production deployments only by explicit manual command.

## Constraints

- Preserve the `release.json` checks that bind version, successful main build, commit and pinned image.
- Keep `vMAJOR.MINOR.PATCH` tags and the existing GitHub Release format.
- Stage and production must accept a published version, never automatically deploy.
- Do not expose secrets or weaken the forced SSH command.
- The last existing release is `v0.5.2`; its manifest bootstrap version is `0.5.2`.

## Tasks

### Task 1: Automatic version PR and release after build

**Files:** `.github/workflows/auto-release.yml`, `release-please-config.json`, `.release-please-manifest.json`, `README.md`.

- [ ] Add a pinned Release Please action in a workflow triggered by completion of a successful main build, with `contents: write` and `pull-requests: write`.
- [ ] Configure the Python strategy to update `pyproject.toml` and generate a version PR from Conventional Commits, bootstrapped at `0.5.2`.
- [ ] Ensure only a completed successful main build can create a release and no step invokes deployment.
- [ ] Document `fix:`/`feat:` commit naming, version PR review, automatic Release and manual deployment order.
- [ ] Verify workflow syntax and inspect the first live version PR.

### Task 2: Complete the GitHub Release with the tested image

**Files:** `.github/scripts/release.sh`, `.github/scripts/select-release-run.sh`, release workflow/tests as needed.

- [ ] Write a failing test for a GitHub Release that exists without `release.json`.
- [ ] Make the script fetch tags created during the release workflow, verify the existing tag and upload `release.json` when absent; keep idempotent handling when present. Reconcile the asset on a rerun even when Release Please no longer reports a newly created release; if a versioned image tag exists, recover its source run ID from the OCI label, otherwise select the first successful build for the tag commit SHA.
- [ ] Preserve digest and image label verification and refuse conflicting release data.
- [ ] Run shell syntax and behavioral tests; verify the live release has `release.json` and the image tag points to the tested digest.

### Task 3: Manual stage deployment by release version

**Files in `tg-bot-achiever-deploy`:** `.github/workflows/deploy.yml`, `deploy.sh`, `server/deploy-entrypoint.py`, `README.md`, tests.

- [ ] Write a failing test for `deploy stage VERSION` and rejection of `deploy stage RUN_ID`.
- [ ] Change the forced command and workflow to use the existing `semantic_release()` checks for both environments.
- [ ] Keep environment isolation and rollback behavior; document that both deployment buttons require a published version.
- [ ] Run tests, install the handler on the VM, and manually deploy a released version to stage for validation. Do not deploy production.

### Task 4: End to end verification

- [ ] Confirm the version PR contains a new `pyproject.toml` version and passes build checks; merge it to exercise the release path.
- [ ] Confirm GitHub Release, tag, `release.json`, and GHCR digest agree.
- [ ] Confirm the stage container runs that release and HTTPS responds.
- [ ] Confirm production remains on its prior image and both repositories are clean.

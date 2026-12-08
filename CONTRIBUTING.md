# Contributing to Orbit GPU Cloud

**English** · [简体中文](CONTRIBUTING.zh-CN.md)

Thanks for taking the time to contribute. This guide covers the local workflow,
the rules the test suite enforces, and the places where new code usually belongs.

- [Ways to contribute](#ways-to-contribute)
- [Development setup](#development-setup)
- [Project conventions](#project-conventions)
- [Adding a GPU slice profile](#adding-a-gpu-slice-profile)
- [Adding an adapter](#adding-an-adapter)
- [Testing before you push](#testing-before-you-push)
- [Commit and pull request](#commit-and-pull-request)
- [Documentation and i18n](#documentation-and-i18n)

## Ways to contribute

- Bug reports: include the API response, the browser console output and, when
  relevant, the manifest the platform generated (`Environments → View manifest`).
- Feature requests: describe the workflow you are trying to support, not only
  the screen you want. Most features here touch the capacity ledger and RBAC.
- Code: bug fixes, new vendor support, new slice profiles, UI polish, docs.

Security issues should be reported privately to the maintainers instead of in a
public issue.

## Development setup

Requirements: Python 3.11+, [uv](https://docs.astral.sh/uv/), Node.js 18+ and npm.

```bash
make bootstrap     # uv sync + npm install
make dev           # API :8600 with reload, Vite :5173
make start         # single port: API serves the built frontend on :8600
```

The backend starts in **demo mode** with a seeded SQLite database. It never
touches a real cluster until you switch to `live` and enable integrations.

Demo accounts (password `orbit123`): `admin` (platform admin), `alice` / `bob` /
`frank` (tenant admins), `carol` / `erin` (developers), `dave` (viewer).

Resetting state:

```bash
make clean && make dev
```

## Project conventions

The layering is deliberate — please keep it intact:

| Layer | Location | Rule |
| --- | --- | --- |
| Routes | `backend/api/routes/` | Validate input, call a service, return JSON. No SQL. |
| Services | `backend/services/` | Business logic, transactions, capacity ledger, manifests. |
| Adapters | `backend/adapters/` | All external I/O (`kubectl`, HTTP APIs). Services never shell out directly. |
| Schema | `backend/db.py` | Add a table/column **and** a `COLUMN_MIGRATIONS` entry. |
| UI | `web/src/` | Pages compose `ui.jsx` primitives; no emoji, inline SVG icons only. |

Other expectations:

- Convention over configuration: new behaviour gets a sensible default in
  `config/platform.simple.yaml`; expert knobs go to `platform.advanced.yaml`.
- Money and capacity are numbers, never strings. Capacity is measured in **card
  equivalents** and may be fractional (`0.1429` for a 1/7 MIG slice).
- Any write that reserves capacity must release it symmetrically on failure,
  stop, cancel or delete. Call `conn.rollback()` before compensating, otherwise
  the open write transaction blocks the release on a second connection.
- Every module opens with a one-line docstring, and public functions explain the
  invariant they own rather than restating the signature. Route handlers carry a
  docstring too: FastAPI publishes it as the operation description in `/api/docs`.
- Every user-visible string needs `en` and `zh` entries in `web/src/i18n.jsx`.

## Adding a GPU slice profile

Profiles live in one place: `backend/services/slicing.py` (`CATALOG`). A row is:

```python
(gpu_type, key, name, kind, fraction, memory_mb, per_card, runtime,
 primary_resource, memory_resource, cores_resource, notes)
```

Example — a 2g.20gb MIG profile on H100:

```python
("NVIDIA H100 80GB", "mig-2g.20gb", "MIG 2g.20gb", "mig", 2 / 7, 20480, 3,
 "nvidia/mig", "nvidia.com/mig-2g.20gb", None, None, "3 slices per card"),
```

Checklist:

1. `fraction` must be the slice size in card equivalents (1/7, 0.25, …). The
   ledger charges and refunds exactly this value.
2. `memory_mb` is per slice and is used for `gpumem`-style resource requests.
3. `runtime` describes who enforces isolation: `nvidia/mig`, `hami`,
   `hami-ascend`, `amd-gpu-operator`, `device-plugin`.
4. Add the model to `CARD_MEMORY_MB` if it is a new GPU type.
5. `uv run python scripts/smoke_test.py` must still pass — it asserts that a
   4 × MIG request charges 4/7 of a card.

## Adding an adapter

1. Implement `health()` and `sync()` (and `apply(manifest, context)` if the
   adapter can submit workloads) in `backend/adapters/`.
2. Register it in `backend/adapters/registry.py`.
3. Return a degraded result instead of raising when the cluster is unreachable;
   the UI renders adapter health from `GET /integrations`.
4. Document the configuration keys in `config/platform.advanced.yaml.example`.

## Testing before you push

All three checks are expected to be green:

```bash
make smoke          # API + RBAC + slicing + multi-cluster (server must be running)
make ui-test        # 7 headless-browser phases, screenshots in outputs/ui/
make deploy-check   # deployment assets + API manifest parity (no kubectl needed)
```

Notes:

- `make smoke` is stateful: it registers a cluster and creates workloads, then
  cleans up. Run it against a demo database.
- `make ui-test` iterates phases 1–7. Phase 5 and phase 7 purge their own
  `iter-*` artifacts first, so repeated runs stay deterministic. If you add a
  phase, append it to the loop in the `Makefile` and to the README test table.
- UI changes should be checked in both themes and at 390 px width; the harness
  covers English and Chinese headings.

## Commit and pull request

- Keep commits focused; a bug fix and a refactor belong in separate commits.
- Subject line in the imperative mood, ≤ 72 characters, e.g.
  `Charge slice fractions in the capacity ledger`.
- Describe **why** in the body, and list the commands you ran.
- PR checklist:
  - [ ] `make smoke`, `make ui-test`, `make deploy-check` pass
  - [ ] no new console errors or failed requests
  - [ ] `en` + `zh` strings added
  - [ ] schema changes include a migration
  - [ ] screenshots refreshed if the UI changed (`node web/capture_screenshots.mjs`)

## Documentation and i18n

- `README.md` is the English entry point; `README.zh-CN.md` mirrors it in
  Chinese. Update both in the same PR.
- Screenshots are generated, not hand-edited:
  `cd web && node capture_screenshots.mjs` writes to `docs/screenshots/`.
- Use the same nouns across UI and docs: *cluster*, *slice / GPU slicing*,
  *environment*, *job*, *inference service*, *card equivalent*.

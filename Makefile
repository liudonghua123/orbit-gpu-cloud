.PHONY: bootstrap dev start build smoke ui-test deploy-check screenshots clean

bootstrap:
	bash scripts/bootstrap.sh

dev:
	bash scripts/dev.sh

start:
	bash scripts/start.sh

# Build the frontend only (the API serves web/dist in single-port mode).
build:
	cd web && npm run build

smoke:
	uv run python scripts/smoke_test.py

# 7 phases of headless-browser iteration against the running server.
ui-test:
	cd web && for phase in 1 2 3 4 5 6 7 8; do node ui_iterate.mjs $$phase || exit 1; done

# Structural checks for the multi-node deployment assets (no kubectl needed).
deploy-check:
	uv run python scripts/check_deploy.py --api http://127.0.0.1:8600

# Regenerate docs/screenshots/*.png from a freshly seeded database.
screenshots:
	cd web && node capture_screenshots.mjs

clean:
	rm -f data/orbit.db data/orbit.db-shm data/orbit.db-wal
	rm -rf web/dist

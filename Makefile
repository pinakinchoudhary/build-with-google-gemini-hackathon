include .env
export

.PHONY: test test-firestore seed bq-setup run deploy-voice deploy-oversight cost teardown

test:            ## unit tests (rules, schemes)
	uv run pytest -q
test-firestore:  ## integration test of the two-phase write against Firestore (resets demo data)
	RUN_FIRESTORE_TESTS=1 uv run pytest -q tests/test_flow_firestore.py
seed:            ## reset demo data (also what the UI's "Reset demo data" runs)
	uv run python -m asha_tai.seed
bq-setup:
	uv run python scripts/bq_setup.py
run:             ## local voice service on http://localhost:8080
	uv run uvicorn asha_tai.voice.server:app --port 8080 --reload
deploy-voice:
	./deploy/deploy_voice.sh
deploy-oversight:
	uv run --group deploy python deploy/deploy_oversight.py
cost:            ## estimated model spend from the usage collection
	uv run python scripts/cost.py
teardown:        ## delete everything that can bill (asks first)
	./scripts/teardown.sh

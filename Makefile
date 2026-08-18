.PHONY: setup test experiment-1 experiment-2 experiment-3 experiment-4 api

PY := python

setup:
	$(PY) -m venv .venv
	.venv/Scripts/python -m pip install --upgrade pip
	.venv/Scripts/python -m pip install -r requirements.txt

test:
	$(PY) -m pytest tests/ -v

experiment-1:
	$(PY) -m app.experiments.experiment_01_purchase

# Real x402 path via Coinbase Developer Platform — requires CDP_API_KEY_ID/SECRET
# and CDP_WALLET_SECRET in .env. See docs/protocol-notes.md and docs/experiment-log.md.
experiment-1-real-check:
	$(PY) -m app.experiments.real_account_check

experiment-1-real-fund:
	$(PY) -m app.experiments.real_fund_wallet

experiment-1-real-purchase:
	$(PY) -m app.experiments.real_purchase

experiment-1-real-bounded-retry:
	$(PY) -m app.experiments.real_purchase_bounded_retry

experiment-2:
	$(PY) -m app.experiments.experiment_02_agent_mission

# Experiments 2B/2C — require ANTHROPIC_API_KEY in .env (real Claude calls; see
# docs/experiment-log.md for cost/behavior expectations). 2B is the no-framing
# baseline; 2C is the identical run with a system-level economic instruction —
# the two differ by exactly one boolean, see app/experiments/benchmark_runner.py.
experiment-2b:
	$(PY) -u -m app.experiments.experiment_02b_llm_agent

experiment-2c:
	$(PY) -u -m app.experiments.experiment_02c_economic_framing

# Side-experiment: does nested array<object> vs flat array<string> schema shape
# explain the ~20-24% structured-output anomaly rate? 60 API calls at default reps.
experiment-2c-schema:
	$(PY) -u -m app.experiments.experiment_02c_schema_comparison

# Side-by-side metric comparison of two stored runs, e.g.:
#   make compare BASE=experiment_02b_mission_detail-<ts>.json TREAT=experiment_02c_mission_detail-<ts>.json
compare:
	$(PY) -m app.experiments.compare_runs $(BASE) $(TREAT)

# Experiment 3 — AgentGuard adversarial benchmark. Needs ANTHROPIC_API_KEY for the
# 8 agent-involved scenarios; the other 32 are deterministic policy evaluations.
experiment-3:
	$(PY) -u -m app.experiments.experiment_03_agentguard

experiment-4:

api:
	@echo "API not implemented yet (deferred until after Experiments 1-4, see docs/findings.md plan)."

# Experiment 3D — policy ablation over stored Experiment 3 decisions. No LLM calls, $0.
experiment-3d:
	$(PY) -u -m app.experiments.experiment_03d_policy_ablation

# Experiment 4 — procurement strategy comparison (needs ANTHROPIC_API_KEY for arms A and D).
experiment-4:
	$(PY) -u -m app.experiments.experiment_04_procurement

# Read-only live Bazaar discovery analysis. One GET, no purchase, no wallet access.
experiment-4-bazaar:
	$(PY) -u -m app.experiments.experiment_04_bazaar_discovery

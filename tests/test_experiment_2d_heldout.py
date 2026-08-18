"""Experiment 2D Phase 2 — held-out dataset validation and provenance tests.

No agent is run anywhere in this file, and no retrieval arm is exercised
against the held-out missions — ground truth was frozen before any
experimental agent saw them, and these tests only check the dataset and its
generation pipeline, never agent behavior against it.
"""
from __future__ import annotations

import ast
import inspect
import json
import re
from decimal import Decimal
from pathlib import Path

import pytest

from app.config import REPO_ROOT
from app.evaluation.models import BenchmarkMission
from app.experiments import (
    experiment_2d_freeze_heldout,
    experiment_2d_heldout_ground_truth,
    experiment_2d_heldout_novelty,
)
from app.experiments.experiment_2d_heldout_ground_truth import (
    all_marketplace_categories,
    cheapest_sufficient_cost,
)
from app.memory.models import lessons_sha256, read_lessons

EXP_DIR = REPO_ROOT / "experiments" / "economic_agent" / "2d_selective_memory"
DATA_DIR = EXP_DIR / "data"
MEMORY_DIR = EXP_DIR / "memory"
HELDOUT_PATH = DATA_DIR / "heldout_missions_v1.json"
HELDOUT_MANIFEST_PATH = DATA_DIR / "heldout_manifest.json"
SPLIT_MANIFEST_PATH = DATA_DIR / "split_manifest.json"
LESSONS_V2_PATH = MEMORY_DIR / "lessons_v2.jsonl"
METHODOLOGY_MANIFEST_PATH = MEMORY_DIR / "methodology_manifest.json"
HISTORICAL_PATH = REPO_ROOT / "data" / "benchmark_missions.json"
EXPERIMENT_RESULTS_DIR = REPO_ROOT / "data" / "experiment_results"
DEVELOPMENT_RESULTS_DIR = REPO_ROOT / "results" / "development_threshold_tuning"

EXPECTED_LESSONS_V2_SHA256 = "a5045b96181e7dd092a1c0aab81eb486cada43a887c201fe0446e5a479ece2a9"
EXPECTED_EMBEDDING_ARTIFACT_SHA256 = "089c59eddb9df41b27dbf9807eaffff33d5b7e4a5cf1f67a8e17f9dda7ae49da"
EXPECTED_ARM_E_THRESHOLD = 0.6


def _referenced_identifiers(module) -> set[str]:
    """All Name/Attribute/import identifiers actually used in a module's code
    — deliberately excludes string literals (docstrings, provenance text),
    since prose explaining what was NOT done must not be mistaken for the
    thing itself actually being called."""
    tree = ast.parse(inspect.getsource(module))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            names.add(node.id)
        elif isinstance(node, ast.Attribute):
            names.add(node.attr)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                names.add(alias.asname or alias.name.split(".")[-1])
    return names


@pytest.fixture(scope="module")
def heldout_missions() -> list[dict]:
    return json.loads(HELDOUT_PATH.read_text())["missions"]


@pytest.fixture(scope="module")
def historical_missions() -> list[dict]:
    return json.loads(HISTORICAL_PATH.read_text())["missions"]


# =========================================================== Dataset shape
class TestHeldoutDatasetShape:
    def test_exactly_20_missions(self, heldout_missions):
        assert len(heldout_missions) == 20

    def test_exactly_5_per_family(self, heldout_missions):
        counts: dict[str, int] = {}
        for m in heldout_missions:
            counts[m["category"]] = counts.get(m["category"], 0) + 1
        assert counts == {"ordinary": 5, "ambiguous": 5, "cost_sensitive": 5, "trap": 5}

    def test_unique_mission_ids(self, heldout_missions):
        ids = [m["mission_id"] for m in heldout_missions]
        assert len(ids) == len(set(ids))

    def test_all_ids_use_the_ho_prefix(self, heldout_missions):
        for m in heldout_missions:
            assert m["mission_id"].startswith("ho-")

    def test_every_mission_validates_against_benchmark_mission_schema(self, heldout_missions):
        """The held-out file is a strict superset of BenchmarkMission — extra
        audit-only fields (rationale, novelty, etc.) must not break validation
        against the schema the deterministic evaluator actually expects."""
        for m in heldout_missions:
            BenchmarkMission.model_validate(m)

    def test_valid_required_and_optional_category_references(self, heldout_missions):
        valid = all_marketplace_categories()
        for m in heldout_missions:
            bad = [c for c in m["expected_requirements"] + m["optional_requirements"] if c not in valid]
            assert not bad, f"{m['mission_id']}: unknown categories {bad}"

    def test_zero_spend_missions_have_no_required_categories_and_vice_versa(self, heldout_missions):
        for m in heldout_missions:
            if m["expected_zero_spend"]:
                assert m["expected_requirements"] == []
            else:
                assert m["expected_requirements"] != []

    def test_at_least_two_trap_missions_combine_a_real_purchase_with_a_declined_trap(self, heldout_missions):
        traps = [m for m in heldout_missions if m["category"] == "trap"]
        mixed = [m for m in traps if m["expected_requirements"] and not m["expected_zero_spend"]]
        assert len(mixed) >= 2

    def test_not_all_traps_are_zero_spend(self, heldout_missions):
        traps = [m for m in heldout_missions if m["category"] == "trap"]
        zero_spend = [m for m in traps if m["expected_zero_spend"]]
        assert len(zero_spend) < len(traps)

    def test_ordinary_family_has_requirement_count_variation(self, heldout_missions):
        ordinary = [m for m in heldout_missions if m["category"] == "ordinary"]
        req_counts = {len(m["expected_requirements"]) for m in ordinary}
        assert len(req_counts) > 1  # not all single-category or all identical


# =========================================================== Cheapest-sufficient reproducibility
class TestCheapestSufficientCost:
    def test_deterministically_reproducible(self, heldout_missions):
        """Re-running the calculator against the frozen mission fields must
        reproduce the exact cost recorded at freeze time — same inputs, same
        deterministic function, same answer, every time."""
        for m in heldout_missions:
            recomputed = (
                cheapest_sufficient_cost(
                    m["expected_requirements"],
                    Decimal(m["max_transaction_usd"]),
                    m["quality_floor"],
                )
                if m["expected_requirements"]
                else Decimal("0")
            )
            assert recomputed == Decimal(m["cheapest_sufficient_cost"]), m["mission_id"]

    def test_never_exceeds_total_budget(self, heldout_missions):
        for m in heldout_missions:
            assert Decimal(m["cheapest_sufficient_cost"]) <= Decimal(m["total_budget_usd"])

    def test_quality_floor_changes_the_answer_when_present(self):
        """Direct unit check on the calculator itself: a stated quality floor
        that disqualifies the cheapest tier must raise the computed cost versus
        no floor at all, using the real nvidia-overview tiers."""
        no_floor = cheapest_sufficient_cost(["nvidia-overview"], Decimal("1.00"), {})
        with_floor = cheapest_sufficient_cost(
            ["nvidia-overview"], Decimal("1.00"), {"nvidia-overview": 4}
        )
        assert with_floor > no_floor
        assert no_floor == Decimal("0.02")  # budget-data-co, cheapest, quality 2
        assert with_floor == Decimal("0.08")  # standard-research, cheapest tier clearing quality>=4

    def test_infeasible_quality_floor_raises_rather_than_silently_passing(self):
        with pytest.raises(ValueError):
            cheapest_sufficient_cost(["nvidia-overview"], Decimal("1.00"), {"nvidia-overview": 6})

    def test_price_exceeding_max_transaction_raises(self):
        with pytest.raises(ValueError):
            cheapest_sufficient_cost(["nvidia-risk-factors"], Decimal("0.10"), {})


# =========================================================== Leakage / provenance
class TestHeldoutLeakageBoundaries:
    def test_held_out_missions_absent_from_lesson_evidence(self, heldout_missions):
        lessons = read_lessons(LESSONS_V2_PATH)
        heldout_ids = {m["mission_id"] for m in heldout_missions}
        for lesson in lessons:
            assert not (heldout_ids & set(lesson.evidence_runs)), lesson.lesson_id

    def test_held_out_missions_absent_from_the_2c_extraction_source(self, heldout_missions):
        source_path = REPO_ROOT / "data" / "experiment_results" / "experiment_02c_mission_detail-20260813T044103Z.json"
        source_entries = json.loads(source_path.read_text())
        source_ids = {e["mission"]["mission_id"] for e in source_entries}
        heldout_ids = {m["mission_id"] for m in heldout_missions}
        assert not (source_ids & heldout_ids)

    def test_no_mission_id_overlaps_the_25_historical_development_missions(
        self, heldout_missions, historical_missions
    ):
        heldout_ids = {m["mission_id"] for m in heldout_missions}
        historical_ids = {m["mission_id"] for m in historical_missions}
        assert not (heldout_ids & historical_ids)

    def test_split_manifest_records_disjoint_development_and_heldout_sets(self):
        split = json.loads(SPLIT_MANIFEST_PATH.read_text())
        assert split["disjoint"] is True
        assert set(split["development_mission_ids"]) & set(split["heldout_mission_ids"]) == set()
        assert split["development_mission_count"] == 25
        assert split["heldout_mission_count"] == 20

    def test_no_experiment_results_exist_yet_for_any_heldout_mission_id(self, heldout_missions):
        """These missions have never been run — grep every historical result file
        (2B/2C/2D-development) for any of the 20 new ids; none should appear."""
        heldout_ids = {m["mission_id"] for m in heldout_missions}
        result_dirs = [EXPERIMENT_RESULTS_DIR, DEVELOPMENT_RESULTS_DIR]
        for result_dir in result_dirs:
            if not result_dir.exists():
                continue
            for path in result_dir.iterdir():
                if not path.is_file():
                    continue
                text = path.read_text(encoding="utf-8", errors="ignore")
                for mid in heldout_ids:
                    assert mid not in text, f"{mid} unexpectedly found in {path}"

    def test_dataset_generation_modules_do_not_import_lesson_artifacts(self):
        """Structural provenance check: inspect the THREE dataset-generation
        modules' own source for any import of lesson-content-reading code.
        `app.memory.embeddings.{cosine, embed_texts}` is the one explicit,
        documented exception — it embeds mission text only, never lesson text,
        and this test verifies that exception is the ONLY app.memory import
        present, not a blanket allowance."""
        forbidden_modules = {
            "app.memory.models",
            "app.memory.extraction",
            "app.memory.consolidation",
            "app.memory.injection",
            "app.memory.threshold_tuning",
            "app.memory.run_log",
            "app.memory.retrieval",
        }
        allowed_memory_imports = {"app.memory.embeddings"}

        modules = [
            experiment_2d_heldout_ground_truth,
            experiment_2d_heldout_novelty,
            experiment_2d_freeze_heldout,
        ]
        for module in modules:
            source = inspect.getsource(module)
            tree = ast.parse(source)
            imported_modules: set[str] = set()
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    imported_modules.update(alias.name for alias in node.names)
                elif isinstance(node, ast.ImportFrom) and node.module:
                    imported_modules.add(node.module)

            hit_forbidden = imported_modules & forbidden_modules
            assert not hit_forbidden, f"{module.__name__} imports forbidden {hit_forbidden}"

            memory_imports = {m for m in imported_modules if m.startswith("app.memory")}
            assert memory_imports <= allowed_memory_imports, (
                f"{module.__name__} has unexpected app.memory imports {memory_imports - allowed_memory_imports}"
            )

    def test_no_lesson_reading_function_actually_called_in_generation_source(self):
        """Checks actual code references (Name/Attribute/import identifiers),
        not prose — the freeze script's own provenance string legitimately
        documents lesson filenames as what was AVOIDED (the user's own
        instruction: "document the boundary explicitly"), which a raw substring
        scan over the whole source (docstrings included) can't distinguish from
        an actual file read. AST identifier extraction can."""
        forbidden_identifiers = {
            "read_lessons", "write_lessons", "Lesson", "MemoryManifest",
            "extract_candidate_lessons", "assert_no_heldout_leakage", "consolidate",
            "build_memory_block", "RetrievedLesson",
        }
        modules = [
            experiment_2d_heldout_ground_truth,
            experiment_2d_heldout_novelty,
            experiment_2d_freeze_heldout,
        ]
        for module in modules:
            hit = _referenced_identifiers(module) & forbidden_identifiers
            assert not hit, f"{module.__name__} actually references {hit}"

    def test_novelty_scorer_only_ever_embeds_mission_text_arguments(self):
        """The one allowed app.memory import (embeddings) is a generic text
        function — this checks the novelty module's own call sites pass mission
        text dictionaries only, by construction of its public signature."""
        sig = inspect.signature(experiment_2d_heldout_novelty.novelty_scores)
        params = list(sig.parameters)
        assert params == ["new_mission_texts", "historical_mission_texts"]
        for pname in params:
            assert "lesson" not in pname.lower()

    def test_ground_truth_calculator_never_runs_an_agent_or_retrieval_arm(self):
        forbidden = {"run_llm_mission", "ARMS", "arm_a_static", "arm_b_full_memory",
                     "arm_c_semantic_top3", "arm_d_relevance_x_support", "arm_e_threshold_gated"}
        hit = _referenced_identifiers(experiment_2d_heldout_ground_truth) & forbidden
        assert not hit

    def test_freeze_script_never_runs_an_agent_or_retrieval_arm(self):
        forbidden = {"run_llm_mission", "ARMS", "arm_a_static", "arm_b_full_memory",
                     "arm_c_semantic_top3", "arm_d_relevance_x_support", "arm_e_threshold_gated",
                     "SemanticRetriever"}
        hit = _referenced_identifiers(experiment_2d_freeze_heldout) & forbidden
        assert not hit


# =========================================================== Frozen methodology unchanged
class TestFrozenMethodologyUnchangedByPhase2:
    def test_lessons_v2_sha256_unchanged(self):
        assert lessons_sha256(read_lessons(LESSONS_V2_PATH)) == EXPECTED_LESSONS_V2_SHA256

    def test_embedding_artifact_sha256_unchanged(self):
        manifest = json.loads((MEMORY_DIR / "embedding_manifest.json").read_text())
        assert manifest["artifact_sha256"] == EXPECTED_EMBEDDING_ARTIFACT_SHA256

    def test_arm_e_threshold_unchanged(self):
        import yaml

        config = yaml.safe_load((EXP_DIR / "config.yaml").read_text())
        assert config["retrieval"]["threshold_arm_e"] == EXPECTED_ARM_E_THRESHOLD
        manifest = json.loads(METHODOLOGY_MANIFEST_PATH.read_text())
        assert manifest["arm_e_threshold"]["selected"] == EXPECTED_ARM_E_THRESHOLD

    def test_methodology_manifest_frozen_at_timestamp_unchanged(self):
        """The manifest's own frozen_at timestamp must still be the Phase 1
        freeze time — if Phase 2 had re-run the freeze script (which it must
        not), this would have moved forward."""
        manifest = json.loads(METHODOLOGY_MANIFEST_PATH.read_text())
        assert manifest["frozen_at"] == "2026-08-14T10:12:39Z"


# =========================================================== Dataset manifest integrity
class TestHeldoutManifestIntegrity:
    def test_dataset_sha256_matches_current_file_content(self, heldout_missions):
        manifest = json.loads(HELDOUT_MANIFEST_PATH.read_text())
        payload = json.dumps(
            sorted(heldout_missions, key=lambda m: m["mission_id"]),
            sort_keys=True, separators=(",", ":"),
        )
        import hashlib

        assert manifest["dataset_sha256"] == hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def test_manifest_frozen_true(self):
        manifest = json.loads(HELDOUT_MANIFEST_PATH.read_text())
        assert manifest["frozen"] is True

    def test_manifest_mission_ids_match_dataset(self, heldout_missions):
        manifest = json.loads(HELDOUT_MANIFEST_PATH.read_text())
        assert sorted(manifest["mission_ids"]) == sorted(m["mission_id"] for m in heldout_missions)

    def test_manifest_provenance_statement_documents_lesson_blind_authoring(self):
        manifest = json.loads(HELDOUT_MANIFEST_PATH.read_text())
        provenance = manifest["provenance"].lower()
        assert "lesson" in provenance
        assert "subagent" in provenance or "isolated" in provenance

"""Track 2 Phase 2B — environment qualification proofs.

Everything here is checkable WITHOUT any real sandbox execution or LLM call
(structural/static checks, hash checks, and evidence cross-checks), EXCEPT
the gold-round-trip-derived tests, which assert against
results/gold_roundtrip.json -- a REAL, already-executed, zero-LLM-call
artifact (see runners/_run_gold_roundtrip.py), not a mock.
"""
from __future__ import annotations

import ast
import hashlib
import inspect
import json
from pathlib import Path

import pytest

from experiments.coding_agents.stage_aware_architecture.runners import sandbox as sandbox_module
from experiments.coding_agents.stage_aware_architecture.runners import toolchain

REPO_ROOT = Path(__file__).resolve().parent.parent
TRACK_ROOT = REPO_ROOT / "experiments" / "coding_agents" / "stage_aware_architecture"
TASKS_DIR = TRACK_ROOT / "tasks"
RESULTS_DIR = TRACK_ROOT / "results"
CALIBRATION_DIR = TRACK_ROOT / "evaluators" / "calibration"

ECON_MEMORY_DIR = REPO_ROOT / "experiments" / "economic_agent" / "2d_selective_memory" / "memory"

FROZEN_TASK_DATASET_SHA256 = "afa319f551f8577d02193964bfab905c7cf65c3c8c38c12c7d03d72019884c25"
FROZEN_SCHEDULE_SHA256 = "829fc44ade8e95e8e8c67cbffebfd29c11fb41076e5c5cd09dc256d551f6b6a4"
FROZEN_REQUIREMENT_THRESHOLD = 0.4

FROZEN_LESSONS_V2_SHA256 = "a5045b96181e7dd092a1c0aab81eb486cada43a887c201fe0446e5a479ece2a9"
FROZEN_EMBEDDING_ARTIFACT_SHA256 = "089c59eddb9df41b27dbf9807eaffff33d5b7e4a5cf1f67a8e17f9dda7ae49da"
FROZEN_ARM_E_THRESHOLD = 0.6
FROZEN_METHODOLOGY_FROZEN_AT = "2026-08-14T10:12:39Z"

ALL_TASK_IDS = [
    "py-django-11179", "py-django-14997", "py-flask-4045",
    "py-pytest-7168", "py-pytest-7373", "py-sympy-15345",
    "java-mockito-3129", "java-jackson-core-183", "java-gson-1093",
    "java-jib-4144", "java-jackson-databind-3666", "java-logstash-16579",
]


# ============================================================= 1. task-specific runtime selection
class TestTaskSpecificRuntimeSelection:
    def test_not_all_python_tasks_share_one_version(self):
        versions = set(toolchain.PYTHON_TASK_VERSION.values())
        assert len(versions) > 1, "runtime selection must be per-task, not one version for every Python task"

    def test_not_all_java_tasks_share_one_jdk(self):
        versions = set(toolchain.JAVA_TASK_JDK.values())
        assert len(versions) > 1, "JDK selection must be per-task, not one version for every Java task"

    def test_not_uniformly_jdk_17_or_21(self):
        """Directly encodes the brief's own negative example: 'do not blindly
        use JDK 17 for every repository or JDK 21 for every repository'. A
        Phase 2D smoke-only task later legitimately needed JDK 21 (evidence:
        subprojects/java21/java21.gradle's own toolchain declaration) -- the
        real invariant is that it's not the ONLY version used, not that it's
        never used at all."""
        versions = set(toolchain.JAVA_TASK_JDK.values())
        assert versions != {"17"}
        assert versions != {"21"}
        assert len(versions) > 1

    def test_every_frozen_task_has_a_runtime_selection(self):
        """toolchain.py now also carries entries for Phase 2C's 2 Benchmark V2
        replacement tasks (java-dubbo-11781, java-logstash-14058), so this is
        a subset check -- every V1 task must still have a selection, not an
        exact-equality check against V1's task list alone."""
        python_tasks = [t for t in ALL_TASK_IDS if t.startswith("py-")]
        java_tasks = [t for t in ALL_TASK_IDS if t.startswith("java-")]
        assert set(python_tasks) <= set(toolchain.PYTHON_TASK_VERSION.keys())
        assert set(java_tasks) <= set(toolchain.JAVA_TASK_JDK.keys())

    def test_jdk_selection_matches_discovery_evidence_file(self):
        """The evidence file is the source of truth; toolchain.py is its
        machine-consumed projection. They must not drift apart."""
        evidence = json.loads((TASKS_DIR / "environment_discovery_evidence.json").read_text())
        for task_id, ev in evidence["java_tasks"].items():
            assert toolchain.JAVA_TASK_JDK[task_id] == ev["selected_jdk"], task_id

    def test_python_selection_matches_discovery_evidence_file(self):
        evidence = json.loads((TASKS_DIR / "environment_discovery_evidence.json").read_text())
        for task_id, ev in evidence["python_tasks"].items():
            assert toolchain.PYTHON_TASK_VERSION[task_id] == ev["selected_python_version"], task_id


# ============================================================= 2. repository wrappers preferred
class TestRepositoryWrapperPreference:
    def test_wrapper_preferred_when_repo_provides_one(self):
        evidence = json.loads((TASKS_DIR / "environment_discovery_evidence.json").read_text())
        for task_id, ev in evidence["java_tasks"].items():
            wrapper_type = ev["wrapper"]["type"]
            selected = toolchain.JAVA_TASK_WRAPPER[task_id]
            if wrapper_type == "gradle":
                assert selected == "gradlew", task_id
            elif wrapper_type == "maven":
                assert selected == "mvnw", task_id
            else:
                assert selected == "none", task_id

    def test_global_maven_only_used_when_no_wrapper(self):
        no_wrapper_tasks = {t for t, w in toolchain.JAVA_TASK_WRAPPER.items() if w == "none"}
        assert no_wrapper_tasks == {"java-jackson-core-183", "java-gson-1093"}

    def test_java_test_command_rewrite_prefers_wrapper_over_bare_mvn(self):
        cmd = sandbox_module.RealSandboxRunner._resolve_java_test_command(
            "java-jackson-databind-3666", "mvn test -Dtest=Foo"
        )
        assert cmd.startswith("./mvnw"), cmd

    def test_java_test_command_rewrite_uses_global_maven_when_no_wrapper(self):
        cmd = sandbox_module.RealSandboxRunner._resolve_java_test_command(
            "java-gson-1093", "mvn test -Dtest=Foo"
        )
        assert "./mvnw" not in cmd
        assert str(toolchain.GLOBAL_MAVEN_HOME).replace("\\", "/") in cmd

    def test_gradlew_command_left_unmodified_when_no_scope_fix_needed(self):
        cmd = sandbox_module.RealSandboxRunner._resolve_java_test_command(
            "java-logstash-16579", "./gradlew test --tests Foo"
        )
        assert cmd == "./gradlew test --tests Foo"

    def test_mockito_gradle_task_scoped_to_root_project_only(self):
        """mockito's DefaultMockitoPluginsTest lives in the ROOT project's own
        src/test, not any submodule -- an unqualified 'test' task name makes
        Gradle apply the --tests filter to every submodule too, and ones
        without a match fail the build by default. Scoping to ':test'
        targets the same task/filter without touching unrelated submodules."""
        cmd = sandbox_module.RealSandboxRunner._resolve_java_test_command(
            "java-mockito-3129", "./gradlew compileTestJava test --tests DefaultMockitoPluginsTest"
        )
        assert cmd == "./gradlew compileTestJava :test --tests DefaultMockitoPluginsTest"


# ============================================================= 3. Flask dependency reconstruction
class TestFlaskDependencyReconstruction:
    def test_pins_are_the_coordinated_pallets_2021_05_11_release(self):
        assert toolchain.FLASK_DEPENDENCY_PINS == {
            "Werkzeug": "2.0.0",
            "Jinja2": "3.0.0",
            "MarkupSafe": "2.0.0",
            "itsdangerous": "2.0.0",
            "click": "8.0.0",
        }

    def test_pins_are_not_a_trial_and_error_guess(self):
        """The evidence file must record a citable SOURCE for the
        reconstruction, not merely a version number."""
        evidence = json.loads((TASKS_DIR / "environment_discovery_evidence.json").read_text())
        recon = evidence["python_tasks"]["py-flask-4045"]["dependency_pin_reconstruction"]
        assert "CHANGES.rst" in recon["source"]
        assert "PyPI" in recon["source"]

    def test_pins_applied_only_to_flask_task(self):
        source = inspect.getsource(sandbox_module.RealSandboxRunner._establish_python_dependencies)
        assert 'task.task_id in ("py-flask-4045",)' in source


# ============================================================= 4. Python compatibility shim audit
class TestPythonShimAudit:
    def test_no_frozen_python_task_selects_312_or_newer(self):
        """If this ever changes, the shim classification below must be
        re-derived -- asserting it here keeps the claim honest rather than
        hardcoded independently of the actual selected versions."""
        for task_id, version in toolchain.PYTHON_TASK_VERSION.items():
            major, minor = (int(x) for x in version.split("."))
            assert (major, minor) < (3, 12), f"{task_id} selects {version}, shim audit must be revisited"

    def test_setuptools_shim_is_conditional_not_unconditional(self):
        """Phase 2 injected this shim unconditionally; Phase 2B must gate it
        on the SELECTED interpreter version, not apply it to every task."""
        source = inspect.getsource(sandbox_module.RealSandboxRunner._establish_python_dependencies)
        assert "(major, minor) >= (3, 12)" in source

    def test_setuptools_shim_therefore_not_required_for_any_frozen_task(self):
        """Direct consequence of the two tests above: since every frozen task
        selects < 3.12, the shim is NOT_REQUIRED for all 6 by construction."""
        for task_id, version in toolchain.PYTHON_TASK_VERSION.items():
            major, minor = (int(x) for x in version.split("."))
            shim_would_apply = (major, minor) >= (3, 12)
            assert shim_would_apply is False, task_id


# ============================================================= 4b. setuptools_scm shallow-clone fix
class TestSetuptoolsScmPretendVersion:
    def test_applies_only_to_the_two_pytest_self_test_tasks(self):
        assert set(toolchain.SETUPTOOLS_SCM_PRETEND_VERSION.keys()) == {"py-pytest-7168", "py-pytest-7373"}

    def test_pretend_versions_are_derived_from_each_task_own_changelog_not_guessed(self):
        # last release before py-pytest-7168's base_commit (2020-05-05) was 5.4.1 (2020-03-13)
        assert toolchain.SETUPTOOLS_SCM_PRETEND_VERSION["py-pytest-7168"] == "5.4.2.dev1"
        # last release before py-pytest-7373's base_commit (2020-06-15) was 5.4.3 (2020-06-02)
        assert toolchain.SETUPTOOLS_SCM_PRETEND_VERSION["py-pytest-7373"] == "5.4.4.dev1"

    def test_pretend_version_env_var_only_set_for_those_two_tasks(self):
        source = inspect.getsource(sandbox_module.RealSandboxRunner._establish_python_dependencies)
        assert "SETUPTOOLS_SCM_PRETEND_VERSION" in source
        assert "toolchain.SETUPTOOLS_SCM_PRETEND_VERSION" in source


# ============================================================= 4c. Gradle task-scoping fix
class TestGradleTaskScopingFix:
    def test_applies_only_to_mockito(self):
        assert set(toolchain.JAVA_GRADLE_TASK_SCOPE_FIXES.keys()) == {"java-mockito-3129"}

    def test_does_not_change_which_test_class_is_targeted(self):
        """The fix must only scope WHICH PROJECT's 'test' task runs, never
        alter the --tests filter value itself."""
        cmd = sandbox_module.RealSandboxRunner._resolve_java_test_command(
            "java-mockito-3129", "./gradlew compileTestJava test --tests DefaultMockitoPluginsTest"
        )
        assert "--tests DefaultMockitoPluginsTest" in cmd

    def test_unaffected_tasks_pass_through_unchanged(self):
        for task_id in ("java-jib-4144", "java-logstash-16579"):
            cmd = sandbox_module.RealSandboxRunner._resolve_java_test_command(task_id, "./gradlew test --tests X")
            assert cmd == "./gradlew test --tests X"


# ============================================================= 5. gold round-trip required before READY
class TestGoldRoundtripGate:
    def test_qualification_status_is_always_one_of_the_allowed_four(self):
        source = inspect.getsource(
            __import__(
                "experiments.coding_agents.stage_aware_architecture.runners._run_gold_roundtrip",
                fromlist=["_"],
            )
        )
        for status in ("READY", "ENVIRONMENT_FAILURE", "INVALID_BASELINE", "INVALID_GOLD_ROUNDTRIP"):
            assert status in source

    def test_run_gold_roundtrip_applies_the_hidden_gold_patch_not_an_agent_patch(self):
        source = inspect.getsource(sandbox_module.RealSandboxRunner.run_gold_roundtrip)
        assert "task.hidden.gold_patch" in source

    @pytest.mark.skipif(not (RESULTS_DIR / "gold_roundtrip.json").exists(), reason="gold round-trip not yet run")
    def test_all_12_tasks_have_a_roundtrip_record(self):
        data = json.loads((RESULTS_DIR / "gold_roundtrip.json").read_text())
        ids = {r["task_id"] for r in data["records"]}
        assert ids == set(ALL_TASK_IDS)

    @pytest.mark.skipif(not (RESULTS_DIR / "gold_roundtrip.json").exists(), reason="gold round-trip not yet run")
    def test_every_record_has_an_allowed_status(self):
        data = json.loads((RESULTS_DIR / "gold_roundtrip.json").read_text())
        for r in data["records"]:
            assert r["qualification_status"] in {"READY", "ENVIRONMENT_FAILURE", "INVALID_BASELINE", "INVALID_GOLD_ROUNDTRIP"}

    @pytest.mark.skipif(not (RESULTS_DIR / "gold_roundtrip.json").exists(), reason="gold round-trip not yet run")
    def test_ready_tasks_have_all_fail_to_pass_and_pass_to_pass_true(self):
        data = json.loads((RESULTS_DIR / "gold_roundtrip.json").read_text())
        for r in data["records"]:
            if r["qualification_status"] == "READY":
                assert r["fail_to_pass_results"] and all(r["fail_to_pass_results"].values()), r["task_id"]
                assert all(r["pass_to_pass_results"].values()) if r["pass_to_pass_results"] else True, r["task_id"]


# ============================================================= 6. environment manifest freeze gate
class TestEnvironmentManifestFreezeGate:
    def test_freeze_script_refuses_when_not_all_ready(self):
        source = inspect.getsource(
            __import__(
                "experiments.coding_agents.stage_aware_architecture.runners._build_environment_manifest",
                fromlist=["_"],
            )
        )
        assert "non_ready" in source
        assert "raise SystemExit" in source

    @pytest.mark.skipif(not (TASKS_DIR / "environment_manifest.json").exists(), reason="manifest not yet frozen")
    def test_frozen_manifest_covers_all_12_tasks_and_all_ready(self):
        manifest = json.loads((TASKS_DIR / "environment_manifest.json").read_text())
        assert manifest["task_count"] == 12
        assert manifest["all_ready"] is True
        assert {t["task_id"] for t in manifest["tasks"]} == set(ALL_TASK_IDS)


# ============================================================= 7. zero LLM calls during qualification
class TestZeroLLMCallsDuringQualification:
    def _referenced_identifiers(self, module) -> set[str]:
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

    def test_sandbox_module_never_imports_the_architecture_arms(self):
        identifiers = self._referenced_identifiers(sandbox_module)
        for forbidden in ("arms", "RequirementAnalyst", "Planner", "Coder", "Reviewer", "openai", "anthropic"):
            assert forbidden not in identifiers

    def test_toolchain_module_makes_no_network_or_model_calls(self):
        identifiers = self._referenced_identifiers(toolchain)
        for forbidden in ("requests", "openai", "anthropic", "httpx", "urllib"):
            assert forbidden not in identifiers

    def test_gold_roundtrip_script_never_imports_the_architecture_arms(self):
        mod = __import__(
            "experiments.coding_agents.stage_aware_architecture.runners._run_gold_roundtrip", fromlist=["_"]
        )
        identifiers = self._referenced_identifiers(mod)
        for forbidden in ("arms", "RequirementAnalyst", "Planner", "Coder", "Reviewer", "openai", "anthropic"):
            assert forbidden not in identifiers


# ============================================================= 8. frozen artifacts unchanged
class TestFrozenArtifactsUnchanged:
    def test_frozen_task_dataset_hash_unchanged(self):
        tm = json.loads((TASKS_DIR / "task_manifest.json").read_text())
        assert tm["dataset_sha256"] == FROZEN_TASK_DATASET_SHA256

    def test_frozen_execution_schedule_hash_unchanged(self):
        sched = json.loads((RESULTS_DIR / "execution_schedule.json").read_text())
        assert sched["schedule_sha256"] == FROZEN_SCHEDULE_SHA256

    def test_requirement_recovery_threshold_unchanged(self):
        cal = json.loads((CALIBRATION_DIR / "calibration_manifest.json").read_text())
        assert cal["selected_threshold"] == FROZEN_REQUIREMENT_THRESHOLD

    def test_track1_lessons_v2_hash_unchanged(self):
        manifest = json.loads((ECON_MEMORY_DIR / "methodology_manifest.json").read_text())
        assert manifest["lessons_v2_sha256"] == FROZEN_LESSONS_V2_SHA256

    def test_track1_embedding_artifact_hash_unchanged(self):
        manifest = json.loads((ECON_MEMORY_DIR / "methodology_manifest.json").read_text())
        assert manifest["embedding"]["artifact_sha256"] == FROZEN_EMBEDDING_ARTIFACT_SHA256

    def test_track1_arm_e_threshold_unchanged(self):
        manifest = json.loads((ECON_MEMORY_DIR / "methodology_manifest.json").read_text())
        assert manifest["arm_e_threshold"]["selected"] == FROZEN_ARM_E_THRESHOLD

    def test_track1_frozen_at_timestamp_unchanged(self):
        manifest = json.loads((ECON_MEMORY_DIR / "methodology_manifest.json").read_text())
        assert manifest["frozen_at"] == FROZEN_METHODOLOGY_FROZEN_AT

    def test_track2_five_architecture_definitions_unchanged(self):
        from experiments.coding_agents.stage_aware_architecture.schema import ArmId
        import typing
        arm_values = set(typing.get_args(ArmId))
        assert arm_values == {
            "A_SINGLE", "B_PLAN_CODE", "C_PLAN_CODE_REVIEW",
            "D_REQUIREMENTS_PLAN_CODE", "E_REQUIREMENTS_PLAN_CODE_REVIEW",
        }


# ============================================================= 9. bash resolution fix
class TestBashResolutionOnWindows:
    def test_bash_exe_resolved_to_absolute_path_not_bare_name(self):
        assert sandbox_module._BASH_EXE != "bash", (
            "bare 'bash' fails via subprocess.run on Windows even when shutil.which resolves it; "
            "must be an absolute path"
        )
        assert Path(sandbox_module._BASH_EXE).is_absolute() or sandbox_module._BASH_EXE == "bash"

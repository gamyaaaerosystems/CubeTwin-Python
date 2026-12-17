"""Source explorer, safe function registry, tutorial code, lifecycle content and code hygiene."""

import ast
import subprocess
import sys
import unittest
from pathlib import Path

from curriculum.lifecycle import GATES, ROLES, STAGES
from curriculum.tutorial import CHAPTERS, CODE_DIR
from explorer.function_registry import EXPERIMENTS as FUNCTION_EXPERIMENTS, run_experiment
from explorer.source_analysis import project_index

ROOT = Path(__file__).resolve().parent.parent


def project_files():
    skip = {"__pycache__", ".git", "build", "dist", "venv", ".venv"}
    return [p for p in ROOT.rglob("*.py") if not skip.intersection(p.relative_to(ROOT).parts)]


class SourceExplorerTests(unittest.TestCase):
    def test_discovers_every_package(self):
        index = project_index()
        for package in ("hardware", "firmware", "communication", "digital_twin", "software", "simulation", "ui",
                        "experiments", "explorer", "curriculum", "tests"):
            self.assertIn(package, index.packages(), package)
        self.assertIsNotNone(index.find_function("simulation/engine.py", "SimulationEngine.step"))

    def test_source_viewer_content_matches_file(self):
        index = project_index()
        self.assertEqual(index.source("hardware/battery.py"), (ROOT / "hardware/battery.py").read_text(encoding="utf-8"))
        info = index.find_function("hardware/battery.py", "update_soc")
        lines = index.source("hardware/battery.py").splitlines()
        self.assertIn("def update_soc", lines[info.lineno - 1])

    def test_paths_outside_project_refused(self):
        self.assertIsNone(project_index().path_of("../../etc/passwd"))

    def test_function_registry_runs_and_agrees(self):
        for experiment in FUNCTION_EXPERIMENTS:
            with self.subTest(experiment=experiment.key):
                self.assertTrue(run_experiment(experiment, {}).ok)

    def test_function_registry_rejects_code(self):
        outcome = run_experiment(FUNCTION_EXPERIMENTS[0], {"soc": "__import__('os')"})
        self.assertFalse(outcome.ok)


class HygieneTests(unittest.TestCase):
    def test_no_eval_or_exec_anywhere(self):
        for path in project_files():
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                    self.assertNotIn(node.func.id, ("eval", "exec"), f"{path}:{node.lineno}")

    def test_every_python_file_has_a_module_docstring(self):
        for path in project_files():
            tree = ast.parse(path.read_text(encoding="utf-8"))
            doc = ast.get_docstring(tree)
            self.assertTrue(doc and len(doc) > 20, f"{path.relative_to(ROOT)} lacks a meaningful module docstring")


class CurriculumTests(unittest.TestCase):
    def test_lifecycle_content(self):
        self.assertEqual(len(STAGES), 18)
        self.assertEqual(len(GATES), 11)
        self.assertEqual(len(ROLES), 14)
        for stage in STAGES:
            for name in ("purpose", "activities", "responsibilities", "inputs", "outputs", "deliverables", "dependencies",
                         "skills", "tools", "verification", "risks", "review_criteria", "twin_contribution", "project_modules"):
                self.assertTrue(getattr(stage, name), f"stage {stage.number}: {name}")

    def test_tutorial_chapters_complete(self):
        self.assertEqual([c.number for c in CHAPTERS], list(range(1, 16)))
        for chapter in CHAPTERS:
            self.assertTrue(chapter.path.exists(), chapter.file)

    def test_tutorial_code_runs(self):
        """Run each chapter's file exactly as a student would (separate process, its own folder)."""
        for chapter in CHAPTERS:
            with self.subTest(chapter=chapter.number):
                proc = subprocess.run([sys.executable, chapter.file], cwd=CODE_DIR, capture_output=True, text=True,
                                      timeout=60)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertTrue(proc.stdout.strip())


if __name__ == "__main__":
    unittest.main()

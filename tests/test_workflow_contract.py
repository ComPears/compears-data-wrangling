import re
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class WorkflowContractTests(unittest.TestCase):
    def test_daily_matrix_contains_only_active_retailers(self):
        from config.paths import all_catalog_paths, store_config
        from scripts.run_full_scrape_all import STORES
        workflow = (ROOT / ".github/workflows/update_stores.yaml").read_text()
        matrix_text = workflow.split("        include:\n", 1)[1].split("\n    steps:", 1)[0]
        matrix = re.findall(
            r"^          - country: (\w+)\n"
            r"            store: ([\w-]+)\n"
            r"            playwright: (?:true|false)\n(?=          - country: |\s*\Z)",
            matrix_text,
            re.M,
        )
        active = [(c, s) for c, s, _ in all_catalog_paths()
                  if not store_config(c, s).get("retirement_reason")]
        self.assertCountEqual(matrix, active)
        self.assertCountEqual(STORES, active)
        self.assertNotIn(("nl", "coop"), STORES)

    def test_publish_collects_errors_without_allowing_failed_publication(self):
        workflow = (ROOT / ".github/workflows/update_stores.yaml").read_text()
        for name in ("Validate and publish store availability",):
            block = workflow.split(f"- name: {name}\n", 1)[1].split("- name:", 1)[0]
            self.assertIn("!cancelled() && steps.sanitize.outcome == 'success'", block)
            self.assertNotIn("continue-on-error", block)
        manifest = workflow.split("- name: Build confidence-scored comparison index\n", 1)[1].split("- name:", 1)[0]
        self.assertNotIn("always()", manifest)
        self.assertNotIn("continue-on-error", manifest)
        self.assertIn("--available-only", manifest)
        self.assertIn("git add catalog-availability.json", workflow)
        self.assertIn("name: refresh-quality-${{ matrix.country }}-${{ matrix.store }}", workflow)

    def test_test_output_is_buffered_to_avoid_fake_actions_annotations(self):
        workflow = (ROOT / ".github/workflows/update_stores.yaml").read_text()
        self.assertIn("unittest discover -s tests -t . -v -b", workflow)
        ci = (ROOT / ".github/workflows/ci.yml").read_text()
        self.assertRegex(ci, r"ComPears/automation/\.github/workflows/python-ci\.yml@[a-f0-9]{40}")
        from scripts.replay_publish_pipeline import publish_steps
        step = next(step for step in publish_steps() if step.name == "Run catalog regression tests")
        self.assertIn("-b", step.command)

    def test_ignored_quality_report_is_force_added_for_publish(self):
        ignored_paths = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
        workflow = (ROOT / ".github/workflows/update_stores.yaml").read_text(
            encoding="utf-8"
        )

        self.assertIn("data-quality-report.json", ignored_paths)
        self.assertIn("git add -f data-quality-report.json", workflow)

    def test_bot_sensitive_uk_stores_use_headed_chrome_under_xvfb(self):
        workflow = (ROOT / ".github/workflows/update_stores.yaml").read_text(
            encoding="utf-8"
        )

        self.assertIn("matrix.store == 'tesco' || matrix.store == 'sainsburys'", workflow)
        self.assertIn("PLAYWRIGHT_HEADED:", workflow)
        self.assertIn("runner=(xvfb-run -a)", workflow)

    def test_uk_diagnostics_are_uploaded_even_when_scraping_fails(self):
        workflow = (ROOT / ".github/workflows/update_stores.yaml").read_text()
        self.assertIn("UK_DIAGNOSTICS_DIR: ${{ github.workspace }}/artifacts/search-diagnostics", workflow)
        self.assertIn("if: always() && matrix.country == 'uk'", workflow)
        self.assertIn("name: search-diagnostics-${{ matrix.country }}-${{ matrix.store }}", workflow)

    def test_full_refresh_verification_cannot_publish(self):
        workflow = (ROOT / ".github/workflows/verify_tesco.yaml").read_text()
        self.assertIn("contents: read", workflow)
        self.assertIn("persist-credentials: false", workflow)
        self.assertIn("xvfb-run -a python scripts/verify_tesco_refresh.py", workflow)
        self.assertNotIn("git push", workflow)
        self.assertNotIn("gh workflow", workflow)
        self.assertNotIn("secrets.", workflow)


if __name__ == "__main__":
    unittest.main()

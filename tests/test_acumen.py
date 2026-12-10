"""Regression tests for source/skills/product-thinking/scripts/acumen.py.

The fixture is a clean project: every check passes. Each test breaks one thing
in a temporary copy and asserts the exact finding. Run: python3 -m unittest discover tests
"""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ACUMEN = os.path.join(HERE, "..", "source", "skills", "product-thinking", "scripts", "acumen.py")
FIXTURE = os.path.join(HERE, "fixture")
ARTIFACTS = os.path.join(HERE, "artifacts")


def run(*args, cwd):
    p = subprocess.run([sys.executable, ACUMEN, *args], cwd=cwd, capture_output=True, text=True)
    return p.returncode, p.stdout + p.stderr


class Project(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.root = os.path.join(self.tmp, "p")
        shutil.copytree(FIXTURE, self.root)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def edit(self, rel, old, new):
        path = os.path.join(self.root, rel)
        with open(path, encoding="utf-8") as f:
            text = f.read()
        self.assertIn(old, text, f"{old!r} not in {rel}")
        with open(path, "w", encoding="utf-8") as f:
            f.write(text.replace(old, new, 1))

    def write(self, rel, text):
        with open(os.path.join(self.root, rel), "w", encoding="utf-8") as f:
            f.write(text)

    def check(self):
        return run("check", cwd=self.root)


class TestCheck(Project):
    def test_fixture_is_clean(self):
        code, out = self.check()
        self.assertEqual(code, 0, out)

    def test_context_reports_health(self):
        code, out = run("context", cwd=self.root)
        self.assertEqual(code, 0, out)
        self.assertIn("health: OK", out)
        self.assertIn("2 features", out)

    def test_unknown_persona_in_feature(self):
        self.edit(".acumen/features/search-notes.md", "`weekly-reporter`", "`admin`")
        code, out = self.check()
        self.assertEqual(code, 1)
        self.assertIn("persona: admin not found", out)

    def test_removed_event_is_drift(self):
        self.edit("app/search/page.tsx", "'search_performed'", "'search_done'")
        code, out = self.check()
        self.assertEqual(code, 1)
        self.assertIn("event: search_performed not found", out)

    def test_metric_outside_registry(self):
        self.edit(".acumen/features/search-notes.md", "`search-success-rate`", "`searches`")
        code, out = self.check()
        self.assertEqual(code, 1)
        self.assertIn("metric: searches not found", out)

    def test_confidence_is_computed(self):
        self.edit(".acumen/value.md", "| unknown | Likely |", "| unknown | Proven |")
        code, out = self.check()
        self.assertEqual(code, 1)
        self.assertIn("the columns compute 'Likely'", out)

    def test_persona_limit_and_fields(self):
        self.edit(".acumen/personas.md", "## Prioritization", "## Admin\n\n- **Job**: seats\n\n## Prioritization")
        code, out = self.check()
        self.assertEqual(code, 1)
        self.assertIn("persona 'Admin' missing **Context**", out)

    def test_value_chain_role(self):
        self.edit(".acumen/value-chain.md", "| Own |", "| Helps |")
        code, out = self.check()
        self.assertEqual(code, 1)
        self.assertIn("Our role must be Own, Assist, or None", out)

    def test_broken_never_rule_gives_path(self):
        self.edit(".acumen/features/states/subscription.md",
                  "| * | canceled |", "| canceled | active | support reactivates | admin | — | none |\n| * | canceled |")
        code, out = self.check()
        self.assertEqual(code, 1)
        self.assertIn("never: canceled -> active BROKEN via canceled -[support reactivates]-> active", out)

    def test_unreachable_state(self):
        self.edit(".acumen/features/states/subscription.md",
                  "- `canceled` — No access [end]", "- `canceled` — No access [end]\n- `legacy` — Old plan [derived]")
        code, out = self.check()
        self.assertEqual(code, 1)
        self.assertIn("'legacy' can't be reached from any start state", out)

    def test_stale_index_then_write(self):
        self.edit(".acumen/features/billing-settings.md", "owner: unowned", "owner: @sam")
        code, out = self.check()
        self.assertEqual(code, 1)
        self.assertIn("README index is stale", out)
        code, _ = run("check", "--write", cwd=self.root)
        self.assertEqual(run("check", cwd=self.root)[0], 0)


class TestLint(Project):
    def lint(self, name, old=None, new=None):
        src = os.path.join(ARTIFACTS, name)
        dst = os.path.join(self.tmp, name)
        with open(src, encoding="utf-8") as f:
            text = f.read()
        if old is not None:
            self.assertIn(old, text)
            text = text.replace(old, new, 1)
        with open(dst, "w", encoding="utf-8") as f:
            f.write(text)
        return run("lint", dst, cwd=self.root)

    def test_good_increment(self):
        code, out = self.lint("increment-good.md")
        self.assertEqual(code, 0, out)

    def test_bet_one_sentence(self):
        code, out = self.lint("increment-good.md", "before 10:00.", "before 10:00. It is great.")
        self.assertEqual(code, 1)
        self.assertIn("bet-one-sentence", out)

    def test_missing_baseline(self):
        code, out = self.lint("increment-good.md", "| Success | 62% |", "| Success | [current] |")
        self.assertIn("missing-baseline", out)
        self.assertIn("placeholder", out)

    def test_two_success_metrics(self):
        code, out = self.lint("increment-good.md", "| Counter |", "| Success |")
        self.assertIn("one-success-metric", out)

    def test_proof_in_prose(self):
        code, out = self.lint("increment-good.md", "| `saved_search_run` |", "| track usage |")
        self.assertEqual(code, 1)
        self.assertIn("Usage proof must be an exact literal", out)

    def test_small_scope(self):
        code, out = self.lint("increment-good.md", "## Product Parts", "## Wireframes\n\nA sketch.\n\n## Product Parts")
        self.assertIn("size-scope", out)

    def test_slop_tells(self):
        code, out = self.lint("increment-good.md", "**Default behavior:**",
                              "Users want a seamless list, etc.\n\n**Default behavior:**")
        for rule in ("unsupported-claim", "buzzword", "vague-scope"):
            self.assertIn(rule, out)

    def test_bet_block_required(self):
        code, out = self.lint("increment-good.md", "- **For:** Weekly Reporter\n", "")
        self.assertEqual(code, 1)
        self.assertIn("bet-slot", out)

    def test_bet_measure_needs_baseline(self):
        code, out = self.lint("increment-good.md", "62% → 75%", "goes up")
        self.assertEqual(code, 1)
        self.assertIn("measure needs baseline", out)

    def test_bet_unknown_is_a_warning(self):
        code, out = self.lint("increment-good.md", "`search-success-rate` 62% → 75%", "unknown")
        self.assertEqual(code, 0, out)
        self.assertIn("bet-unknown", out)

    def test_bet_registries(self):
        code, out = self.lint("increment-good.md", "**For:** Weekly Reporter", "**For:** Power user")
        self.assertIn("bet-persona", out)
        code, out = self.lint("increment-good.md", "`search-success-rate` 62%", "`report-time` 62%")
        self.assertIn("bet-metric", out)

    def test_agents_block(self):
        code, out = run("agents", cwd=self.root)
        self.assertEqual(code, 1)
        self.assertIn("absent", out)
        code, out = run("agents", "--write", cwd=self.root)
        self.assertEqual(code, 0, out)
        with open(os.path.join(self.root, "CLAUDE.md"), encoding="utf-8") as f:
            text = f.read()
        self.assertIn("state the bet", text)
        run("agents", "--write", cwd=self.root)
        with open(os.path.join(self.root, "CLAUDE.md"), encoding="utf-8") as f:
            self.assertEqual(f.read().count("acumen:agents:start"), 1)

    def test_good_critique(self):
        code, out = self.lint("critique-good.md")
        self.assertEqual(code, 0, out)

    def test_critique_total(self):
        code, out = self.lint("critique-good.md", "**30/40**", "**32/40**")
        self.assertEqual(code, 1)
        self.assertIn("the scores add up to 30/40", out)

    def test_critique_verdict(self):
        code, out = self.lint("critique-good.md", "**Tighten it**", "**Tighten it** or Ship it")
        self.assertIn("verdict", out)


if __name__ == "__main__":
    unittest.main()

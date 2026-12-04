"""Local regression tests for release metadata and tag checks."""

import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from scripts import release


HISTORY = "# 变更日志\n\n## v0.1.1\n\n- 修复入座感应\n\n## v0.1.0\n\n- 首次发布\n"
NEW_SECTION = "## v0.1.2\n\n### 新增\n\n- 日常看板\n"


class ReleaseFixture(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.manifest = self.root / "custom_components/laifen_l1_pro/manifest.json"
        self.manifest.parent.mkdir(parents=True)
        self.changelog = self.root / "CHANGELOG.md"
        self.changelog.write_text(HISTORY, encoding="utf-8")
        self.write_version("0.1.1")

    def write_version(self, version):
        self.manifest.write_text(
            json.dumps({"domain": "laifen_l1_pro", "version": version}, indent=2) + "\n",
            encoding="utf-8",
        )

    def git(self, *args):
        return subprocess.run(
            ["git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
             "-c", "commit.gpgsign=false", "-c", "tag.gpgsign=false", *args],
            cwd=self.root, capture_output=True, text=True, check=True,
        ).stdout


class PrepareTest(ReleaseFixture):
    def setUp(self):
        super().setUp()
        self.git("init", "--initial-branch=main")
        self.git("add", ".")
        self.git("commit", "-m", "chore: previous release")
        self.git("tag", "v0.1.1")
        self.git("commit", "--allow-empty", "-m", "feat: add dashboard")

    @patch.object(release, "generate_draft", return_value=NEW_SECTION)
    def test_prepare_inserts_only_new_version_and_keeps_existing_history(self, draft):
        release.prepare(self.root, "0.1.2", "v0.1.1")
        self.assertEqual(
            json.loads(self.manifest.read_text(encoding="utf-8")),
            {"domain": "laifen_l1_pro", "version": "0.1.2"},
        )
        self.assertEqual(
            self.changelog.read_text(encoding="utf-8"),
            "# 变更日志\n\n" + NEW_SECTION + "\n" + HISTORY.split("\n\n", 1)[1],
        )
        self.assertEqual(self.git("tag").splitlines(), ["v0.1.1"])
        draft.assert_called_once_with(self.root, "v0.1.2", "v0.1.1")

    @patch.object(release, "generate_draft", return_value=NEW_SECTION)
    def test_repeat_keeps_edited_notes_and_does_not_generate_again(self, draft):
        release.prepare(self.root, "0.1.2", "v0.1.1")
        edited = self.changelog.read_text(encoding="utf-8").replace("日常看板", "已审核的说明")
        self.changelog.write_text(edited, encoding="utf-8")

        release.prepare(self.root, "0.1.2", "v0.1.1")

        self.assertEqual(self.changelog.read_text(encoding="utf-8"), edited)
        self.assertEqual(draft.call_count, 1)

    @patch.object(release, "generate_draft", return_value=NEW_SECTION)
    def test_retry_fills_missing_log_after_version_write(self, draft):
        self.write_version("0.1.2")
        release.prepare(self.root, "0.1.2", "v0.1.1")
        self.assertIn(NEW_SECTION, self.changelog.read_text(encoding="utf-8"))
        draft.assert_called_once()

    @patch.object(release, "generate_draft")
    def test_retry_fills_missing_version_without_touching_curated_log(self, draft):
        prepared = "# 变更日志\n\n" + NEW_SECTION + "\n" + HISTORY.split("\n\n", 1)[1]
        self.changelog.write_text(prepared, encoding="utf-8")
        release.prepare(self.root, "0.1.2", "v0.1.1")
        self.assertEqual(self.changelog.read_text(encoding="utf-8"), prepared)
        self.assertEqual(json.loads(self.manifest.read_text(encoding="utf-8"))["version"], "0.1.2")
        draft.assert_not_called()

    @patch.object(release, "generate_draft", return_value="## v0.9.0\n\n- Wrong version\n")
    def test_invalid_draft_leaves_both_release_files_as_they_were(self, _draft):
        before = (self.manifest.read_bytes(), self.changelog.read_bytes())
        with self.assertRaises(release.ReleaseError):
            release.prepare(self.root, "0.1.2", "v0.1.1")
        self.assertEqual((self.manifest.read_bytes(), self.changelog.read_bytes()), before)

    def test_rejects_a_version_whose_tag_already_exists(self):
        self.git("tag", "v0.1.2")
        with self.assertRaisesRegex(release.ReleaseError, "already exists"):
            release.prepare(self.root, "0.1.2", "v0.1.1")

    @patch.object(release, "generate_draft", return_value=NEW_SECTION)
    def test_prepares_after_an_intro_that_contains_a_fenced_heading(self, draft):
        intro = "# 变更日志\n\n```text\n## v0.1.2\n```\n\n"
        self.changelog.write_text(intro + HISTORY.split("\n\n", 1)[1], encoding="utf-8")

        release.prepare(self.root, "0.1.2", "v0.1.1")

        self.assertTrue(self.changelog.read_text(encoding="utf-8").startswith(intro + NEW_SECTION))
        draft.assert_called_once()


class CheckTest(ReleaseFixture):
    def setUp(self):
        super().setUp()
        self.write_version("0.1.2")

    def test_extracts_exact_version_and_excludes_other_sections(self):
        self.changelog.write_text(
            "# 变更日志\n\n## v0.1.20\n\n- Other release\n\n"
            + NEW_SECTION + "\n" + HISTORY.split("\n\n", 1)[1],
            encoding="utf-8",
        )
        self.assertEqual(release.release_notes(self.root, "v0.1.2"), "### 新增\n\n- 日常看板\n")

    def test_tag_must_match_manifest_version(self):
        with self.assertRaisesRegex(release.ReleaseError, "manifest version"):
            release.release_notes(self.root, "v0.1.3")

    def test_code_fences_do_not_end_a_release_or_count_as_a_duplicate(self):
        notes = (
            "### 兼容与迁移\n\n"
            "````yaml\n## Example comment\n```\n## v0.1.2\n````\n\n"
            "~~~text\n## More examples\n~~~\n\n- Keep this change in the release.\n"
        )
        self.changelog.write_text("# 变更日志\n\n## v0.1.2\n\n" + notes + "\n## v0.1.1\n\n- Older\n",
                                  encoding="utf-8")

        self.assertEqual(release.release_notes(self.root, "v0.1.2"), notes)

    def test_tag_must_use_stable_version_format(self):
        for tag in ("0.1.2", "v00.1.2", "v0.1.2-rc.1"):
            with self.subTest(tag=tag), self.assertRaisesRegex(release.ReleaseError, "vX.Y.Z"):
                release.release_notes(self.root, tag)

    def test_rejects_missing_duplicate_or_empty_section(self):
        for contents, message in (
            (HISTORY, "missing"),
            (HISTORY + "\n" + NEW_SECTION + "\n" + NEW_SECTION, "duplicate"),
            (HISTORY + "\n## v0.1.2\n  \n", "empty"),
            (HISTORY + "\n## v0.1.2\n\n### 新增\n", "empty"),
        ):
            with self.subTest(message=message):
                self.changelog.write_text(contents, encoding="utf-8")
                with self.assertRaisesRegex(release.ReleaseError, message):
                    release.release_notes(self.root, "v0.1.2")


class PublishTest(ReleaseFixture):
    def setUp(self):
        super().setUp()
        self.write_version("0.1.2")
        self.changelog.write_text("# 变更日志\n\n" + NEW_SECTION, encoding="utf-8")
        self.git("init", "--initial-branch=main")
        self.git("add", ".")
        self.git("commit", "-m", "chore(release): prepare 0.1.2")
        self.git("tag", "-a", "v0.1.2", "-m", "v0.1.2")
        self.git("init", "--bare", "remote.git")
        self.git("remote", "add", "origin", str(self.root / "remote.git"))
        self.git("push", "origin", "refs/tags/v0.1.2")
        self.notes = self.root / "release-notes.md"

    @patch.object(release, "github", create=True)
    def test_publishes_once_and_reuses_release_on_retry(self, gh):
        body = "### 新增\n\n- 日常看板\n"
        url = "https://example.invalid/releases/tag/v0.1.2"
        gh.side_effect = [
            "[[]]", url + "\n",
            json.dumps([[], [{"tag_name": "v0.1.2", "draft": False, "prerelease": False,
                              "body": body, "html_url": url}]]),
        ]

        self.assertEqual(release.publish(self.root, "v0.1.2", "owner/repo", self.notes), url)
        self.assertEqual(self.notes.read_text(encoding="utf-8"), body)
        self.assertEqual(release.publish(self.root, "v0.1.2", "owner/repo", self.notes), url)
        self.assertEqual(gh.call_count, 3)
        self.assertEqual(gh.call_args_list[1].args[:5],
                         (self.root, "release", "create", "v0.1.2", "--verify-tag"))

    @patch.object(release, "github", create=True)
    def test_rejects_conflicting_release_records(self, gh):
        for draft, prerelease, body in (
            (True, False, "### 新增\n\n- 日常看板\n"),
            (False, True, "### 新增\n\n- 日常看板\n"),
            (False, False, "- Another release"),
        ):
            with self.subTest(draft=draft, prerelease=prerelease, body=body):
                gh.reset_mock()
                gh.return_value = json.dumps([[{
                    "tag_name": "v0.1.2", "draft": draft, "prerelease": prerelease, "body": body,
                }]])
                with self.assertRaisesRegex(release.ReleaseError, "conflicting"):
                    release.publish(self.root, "v0.1.2", "owner/repo", self.notes)
                gh.assert_called_once()

    @patch.object(release, "github", create=True)
    def test_refuses_to_publish_after_the_remote_tag_moves(self, gh):
        original_commit = self.git("rev-parse", "HEAD").strip()
        self.git("commit", "--allow-empty", "-m", "test: different commit")
        self.git("push", "origin", "+HEAD:refs/tags/v0.1.2")
        self.git("checkout", "--detach", original_commit)

        with self.assertRaisesRegex(release.ReleaseError, "no longer points"):
            release.publish(self.root, "v0.1.2", "owner/repo", self.notes)
        gh.assert_not_called()


if __name__ == "__main__":
    unittest.main()

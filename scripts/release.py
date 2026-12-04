"""Prepare, validate, and publish tag-based integration releases."""

import argparse
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile


MANIFEST = Path("custom_components/laifen_l1_pro/manifest.json")
CHANGELOG = Path("CHANGELOG.md")
VERSION = re.compile(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)")
RELEASE_HEADING = re.compile(r"^## ([^\n]+)$", re.MULTILINE)
CODE_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")


class ReleaseError(Exception):
    """A release file or Git ref failed validation."""


def version_parts(version: str) -> tuple[int, ...]:
    match = VERSION.fullmatch(version)
    if match is None:
        raise ReleaseError(f"Expected a stable X.Y.Z version, got {version!r}")
    return tuple(map(int, match.groups()))


def version_for_tag(tag: str) -> str:
    if not tag.startswith("v") or VERSION.fullmatch(tag[1:]) is None:
        raise ReleaseError(f"Expected a stable vX.Y.Z tag, got {tag!r}")
    return tag[1:]


def read_manifest(root: Path) -> dict:
    manifest = json.loads((root / MANIFEST).read_text(encoding="utf-8"))
    if not isinstance(manifest, dict) or not isinstance(manifest.get("version"), str):
        raise ReleaseError(f"Missing manifest version in {MANIFEST}")
    return manifest


def release_headings(changelog: str) -> list[re.Match[str]]:
    """Find Markdown release headings outside fenced examples."""
    headings = []
    fence = ""
    offset = 0
    for line in changelog.splitlines(keepends=True):
        if marker := CODE_FENCE.match(line):
            delimiter, info = marker.groups()
            if fence:
                if delimiter.startswith(fence) and not info.strip():
                    fence = ""
            elif delimiter.startswith("~") or "`" not in info:
                fence = delimiter
        elif not fence and (heading := RELEASE_HEADING.match(changelog, offset)):
            headings.append(heading)
        offset += len(line)
    return headings


def version_section(changelog: str, tag: str) -> str | None:
    headings = release_headings(changelog)
    matches = [index for index, heading in enumerate(headings) if heading.group(1) == tag]
    if not matches:
        return None
    if len(matches) > 1:
        raise ReleaseError(f"CHANGELOG.md contains a duplicate section for {tag}")
    index = matches[0]
    end = headings[index + 1].start() if index + 1 < len(headings) else len(changelog)
    notes = changelog[headings[index].end():end].strip()
    if not any(line.strip() and not line.lstrip().startswith(("#", "<!--")) for line in notes.splitlines()):
        raise ReleaseError(f"CHANGELOG.md contains an empty section for {tag}")
    return notes + "\n"


def release_notes(root: Path, tag: str) -> str:
    version = version_for_tag(tag)
    manifest_version = read_manifest(root)["version"]
    if version != manifest_version:
        raise ReleaseError(f"Tag {tag} does not match manifest version {manifest_version}")
    notes = version_section((root / CHANGELOG).read_text(encoding="utf-8"), tag)
    if notes is None:
        raise ReleaseError(f"CHANGELOG.md is missing the section for {tag}")
    return notes


def git_predicate(root: Path, *arguments: str) -> bool:
    result = subprocess.run(
        ("git", *arguments), cwd=root, capture_output=True, encoding="utf-8",
    )
    if result.returncode not in (0, 1):
        result.check_returncode()
    return result.returncode == 0


def generate_draft(root: Path, tag: str, previous_tag: str) -> str:
    return command_output(
        root, "git-cliff", "--config", "cliff.toml",
        "--tag-pattern", f"^{re.escape(previous_tag)}$",
        "--unreleased", "--tag", tag, "--strip", "all",
    )


def write_atomic(path: Path, contents: str) -> None:
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", dir=path.parent, encoding="utf-8", newline="\n", delete=False,
        ) as output:
            temporary_path = Path(output.name)
            output.write(contents)
        temporary_path.replace(path)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def prepare(root: Path, version: str, previous_tag: str) -> None:
    new_version = version_parts(version)
    previous_version = version_parts(version_for_tag(previous_tag))
    manifest = read_manifest(root)
    current_version = version_parts(manifest["version"])
    if new_version <= previous_version or new_version < current_version:
        raise ReleaseError("The target version must exceed the previous release and not downgrade the manifest")

    tag = f"v{version}"
    if git_predicate(root, "show-ref", "--verify", "--quiet", f"refs/tags/{tag}"):
        raise ReleaseError(f"Tag {tag} already exists")
    previous_ref = f"refs/tags/{previous_tag}"
    if not git_predicate(root, "show-ref", "--verify", "--quiet", previous_ref):
        raise ReleaseError(f"Previous tag {previous_tag} is missing; fetch the release tags first")
    if not git_predicate(root, "merge-base", "--is-ancestor", previous_ref, "HEAD"):
        raise ReleaseError(f"Previous tag {previous_tag} is not an ancestor of HEAD")

    changelog = (root / CHANGELOG).read_text(encoding="utf-8")
    notes = version_section(changelog, tag)
    if notes is None:
        draft = generate_draft(root, tag, previous_tag)
        notes = version_section(draft, tag)
        if notes is None or len(release_headings(draft)) != 1:
            raise ReleaseError(f"git-cliff did not produce one release section for {tag}")
        first_release = next(iter(release_headings(changelog)), None)
        offset = first_release.start() if first_release else len(changelog)
        intro = changelog[:offset].rstrip()
        history = changelog[offset:]
        changelog = f"{intro}\n\n## {tag}\n\n{notes}"
        if history:
            changelog += f"\n{history}"
        write_atomic(root / CHANGELOG, changelog)

    if current_version != new_version:
        manifest["version"] = version
        write_atomic(root / MANIFEST, json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")


def command_output(root: Path, *arguments: str) -> str:
    return subprocess.run(
        arguments, cwd=root, check=True, capture_output=True, encoding="utf-8",
    ).stdout


def github(root: Path, *arguments: str) -> str:
    return command_output(root, "gh", *arguments)


def verify_remote_tag(root: Path, tag: str) -> None:
    ref = f"refs/tags/{tag}"
    peeled = f"{ref}^{{}}"
    head = command_output(root, "git", "rev-parse", "HEAD").strip()
    remote_refs = {}
    for line in command_output(root, "git", "ls-remote", "origin", ref, peeled).splitlines():
        oid, name = line.split("\t", 1)
        remote_refs[name] = oid
    if (remote_refs.get(peeled) or remote_refs.get(ref)) != head:
        raise ReleaseError(f"Remote tag {tag} no longer points to the checked-out commit")


def publish(root: Path, tag: str, repository: str, notes_path: Path) -> str:
    notes = release_notes(root, tag)
    verify_remote_tag(root, tag)
    pages = json.loads(
        github(root, "api", "--paginate", "--slurp", f"/repos/{repository}/releases?per_page=100"),
    )
    matches = [item for page in pages for item in page if item["tag_name"] == tag]
    if matches:
        existing = matches[0]
        if (len(matches) != 1 or existing["draft"] or existing["prerelease"]
                or (existing["body"] or "").replace("\r\n", "\n").strip() != notes.strip()):
            raise ReleaseError(f"GitHub has a conflicting release for {tag}")
        return existing["html_url"]

    write_atomic(notes_path, notes)
    verify_remote_tag(root, tag)
    return github(
        root, "release", "create", tag, "--verify-tag", "--repo", repository,
        "--title", tag, "--notes-file", str(notes_path.resolve()),
    ).strip()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    subcommands = parser.add_subparsers(dest="command", required=True)
    prepare_command = subcommands.add_parser("prepare", help="update the manifest and changelog")
    prepare_command.add_argument("version")
    prepare_command.add_argument("--since", required=True, help="previous published tag")
    check_command = subcommands.add_parser("check", help="validate a tag and extract its release notes")
    check_command.add_argument("--tag", required=True)
    check_command.add_argument("--notes-file", required=True, type=Path)
    publish_command = subcommands.add_parser("publish", help="publish the checked-out tag through GitHub CLI")
    publish_command.add_argument("--tag", required=True)
    publish_command.add_argument("--repo", required=True)
    publish_command.add_argument("--notes-file", required=True, type=Path)
    arguments = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    try:
        if arguments.command == "prepare":
            prepare(root, arguments.version, arguments.since)
            print(f"Prepared v{arguments.version} in {MANIFEST} and {CHANGELOG}")
        elif arguments.command == "check":
            notes = release_notes(root, arguments.tag)
            write_atomic(arguments.notes_file, notes)
        else:
            print(publish(root, arguments.tag, arguments.repo, arguments.notes_file))
    except subprocess.CalledProcessError as error:
        print(f"Release: {error.stderr.strip() or error}", file=sys.stderr)
        return 1
    except (ReleaseError, OSError, ValueError) as error:
        print(f"Release: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

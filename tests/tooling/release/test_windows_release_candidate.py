"""
以临时 Git 仓验证 Windows 候选重放和发布历史的边界。
"""

import subprocess
from pathlib import Path

import pytest

from scripts import windows_release_candidate as sync


def commit_file(repo: Path, filename: str, content: str, message: str) -> str:
    """
    在测试仓提交一个文本文件并返回完整 SHA。
    """
    path = repo / filename
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    sync.git(repo, "add", filename)
    sync.git(repo, "commit", "-m", message)
    return sync.git(repo, "rev-parse", "HEAD")


@pytest.fixture
def branches(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, str]:
    """
    构造上游、当前补丁链以及只保留历史的旧合并提交。
    """
    repo = tmp_path
    sync.git(repo, "init", "--initial-branch=upstream")
    sync.git(repo, "config", "user.name", "Windows CI Test")
    sync.git(repo, "config", "user.email", "windows-ci@example.invalid")
    base = commit_file(repo, "version.py", "APP_VERSION = 'v3.3.1'\n", "Upstream v3.3.1")
    sync.git(repo, "switch", "-c", "retired")
    retired = commit_file(repo, "obsolete.txt", "excluded\n", "Retired Windows patch")
    sync.git(repo, "switch", "-c", "v3-static", base)
    commit_file(repo, "windows.txt", "kept\n", "Active Windows patch")
    sync.git(repo, "merge", "--no-ff", "--strategy=ours", retired, "-m", "Prior publication")
    published = sync.git(repo, "rev-parse", "HEAD")
    monkeypatch.setattr(sync, "_INITIAL_PUBLICATION", published)
    monkeypatch.setattr(sync, "_INITIAL_UPSTREAM", base)
    return repo, published


def publish_upstream(repo: Path, version: str, *, snapshot_file: str | None = None) -> tuple[str, str]:
    """
    构造一个稳定版，并可选生成脱离上游 v3 的发布快照。
    """
    sync.git(repo, "switch", "upstream")
    source = commit_file(repo, "version.py", f"APP_VERSION = '{version}'\n", version)
    if not snapshot_file:
        return source, source
    sync.git(repo, "switch", "--detach", source)
    release = commit_file(repo, snapshot_file, "snapshot\n", "build(plugin-market): sync default from MoviePilot-Wiki@123456abcdef")
    return source, release


def test_replays_only_first_parent_patches_and_keeps_existing_release(branches: tuple[Path, str]) -> None:
    """
    第二次自动同步也不重放发布合并的另一父链。
    """
    repo, published = branches
    source, release = publish_upstream(repo, "v3.3.2", snapshot_file="app/runtime/config.py")
    sync.git(repo, "switch", "--detach", published)
    result = sync.prepare(repo, published, source, release, "v3.3.2")
    assert result is not None
    candidate = result["candidate"]
    assert result["source"] == source
    assert sync.git(repo, "rev-parse", "v3-static") == published
    assert sync.git(repo, "rev-parse", f"{candidate}^2") == published
    assert sync.git(repo, "rev-parse", f"{candidate}^{{tree}}") == sync.git(repo, "rev-parse", f"{candidate}^1^{{tree}}")
    assert set(sync.git(repo, "ls-tree", "--name-only", candidate).splitlines()) == {"version.py", "windows.txt"}

    next_source, next_release = publish_upstream(repo, "v3.3.3")
    sync.git(repo, "switch", "--detach", candidate)
    next_result = sync.prepare(repo, candidate, next_source, next_release, "v3.3.3")
    assert next_result is not None
    assert sync.git(repo, "rev-parse", "HEAD^2") == candidate
    assert sync.is_ancestor(repo, next_source, "HEAD^1")
    assert sync.git(repo, "rev-list", "--count", f"{next_source}..HEAD^1") == "1"


def test_same_stable_version_does_not_change_checkout(branches: tuple[Path, str]) -> None:
    """
    已跟到相同版本时不生成候选。
    """
    repo, published = branches
    upstream = sync.git(repo, "rev-parse", "upstream")
    assert sync.prepare(repo, published, upstream, upstream, "v3.3.1") is None
    assert sync.git(repo, "rev-parse", "HEAD") == published


def test_rejects_unrecognized_release_snapshot(branches: tuple[Path, str]) -> None:
    """
    不把带额外改动的上游快照静默丢弃。
    """
    repo, published = branches
    source, release = publish_upstream(repo, "v3.3.2", snapshot_file="unsafe-extra.txt")
    sync.git(repo, "switch", "--detach", published)
    with pytest.raises(ValueError, match="快照结构变化"):
        sync.prepare(repo, published, source, release, "v3.3.2")
    assert sync.git(repo, "rev-parse", "HEAD") == published


def test_conflicting_patch_never_moves_published_branch(branches: tuple[Path, str]) -> None:
    """
    冲突须失败，发布引用仍指向原来的提交。
    """
    repo, published = branches
    publish_upstream(repo, "v3.3.2")
    upstream = commit_file(repo, "windows.txt", "conflicting\n", "Conflicting upstream patch")
    sync.git(repo, "switch", "--detach", published)
    with pytest.raises(subprocess.CalledProcessError):
        sync.prepare(repo, published, upstream, upstream, "v3.3.2")
    assert sync.git(repo, "rev-parse", "v3-static") == published
    assert sync.git(repo, "diff", "--name-only", "--diff-filter=U") == "windows.txt"

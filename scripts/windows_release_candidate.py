"""
以固定的上游稳定版重放 Windows 补丁，生成可快进发布的候选提交。
"""

import argparse
import json
import os
import re
import subprocess
from pathlib import Path


_INITIAL_PUBLICATION = "8158f976a83160266216e7c01b81b00d78a13716"
_INITIAL_UPSTREAM = "4ac05eda753533bf8975ec49f55c48febc901520"
_SHA = re.compile(r"[0-9a-f]{40}")
_VERSION = re.compile(r"v3\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)")
_SNAPSHOT = re.compile(r"build\(plugin-market\): sync default from MoviePilot-Wiki@[0-9a-f]{12}")


def git(repo: Path, *args: str) -> str:
    """
    在隔离的候选检出中执行 Git，禁止执行 hooks 或签名程序。
    """
    return subprocess.check_output(
        ["git", "-c", f"core.hooksPath={os.devnull}", "-c", "commit.gpgSign=false", *args],
        cwd=repo,
        text=True,
    ).strip()


def is_ancestor(repo: Path, older: str, newer: str) -> bool:
    """
    检查提交祖先关系，区分非祖先与 Git 执行失败。
    """
    try:
        git(repo, "merge-base", "--is-ancestor", older, newer)
    except subprocess.CalledProcessError as error:
        if error.returncode != 1:
            raise
        return False
    return True


def app_version(repo: Path, revision: str) -> tuple[int, ...]:
    """
    从 Git 对象提取稳定版本，不执行目标版本代码。
    """
    source = git(repo, "show", f"{revision}:version.py")
    match = re.search(r"^APP_VERSION\s*=\s*['\"](v3\.\d+\.\d+)['\"]\s*$", source, re.M)
    if not match or not _VERSION.fullmatch(match[1]):
        raise ValueError(f"未找到有效的 V3 稳定版版本号：{revision}")
    return tuple(map(int, match[1][1:].split(".")))


def version_sort_key(tag: str) -> tuple[int, ...]:
    """
    校验稳定版 tag 并转换为数字版本。
    """
    if not _VERSION.fullmatch(tag):
        raise ValueError(f"不是 V3 稳定版 tag：{tag}")
    return tuple(map(int, tag[1:].split(".")))


def release_source(repo: Path, release: str, upstream: str) -> str:
    """
    只在识别到上游发布流程的市场快照时取其父提交。
    """
    fields = git(repo, "show", "-s", "--format=%P%n%s", release).splitlines()
    if _SNAPSHOT.fullmatch(fields[-1]):
        parents = fields[0].split()
        changed = git(repo, "diff", "--name-only", f"{release}^1", release)
        if len(parents) != 1 or changed != "app/runtime/config.py":
            raise ValueError("上游发布快照结构变化，需要人工指定并核对同步目标")
        source = parents[0]
    else:
        source = release
    if not is_ancestor(repo, source, upstream):
        raise ValueError("稳定版源码不在上游 v3 历史中")
    return source


def previous_base(repo: Path, published: str) -> str:
    """
    沿已发布分支第一父链确定最近一次同步来源。
    """
    merges = git(repo, "rev-list", "--first-parent", "--merges", published).splitlines()
    for merge in merges:
        if merge == _INITIAL_PUBLICATION:
            return _INITIAL_UPSTREAM
        value = git(repo, "show", "-s", "--format=%(trailers:key=Windows-Sync-Base,valueonly)", merge)
        if value:
            if not _SHA.fullmatch(value) or not is_ancestor(repo, value, f"{merge}^1"):
                raise ValueError(f"无效的历史同步锚点：{merge}")
            if git(repo, "rev-parse", f"{merge}^{{tree}}") != git(repo, "rev-parse", f"{merge}^1^{{tree}}"):
                raise ValueError(f"发布合并修改了已经验证的树：{merge}")
            return value
    raise ValueError("找不到可信的 Windows 上游锚点，停止自动重放")


def prepare(repo: Path, published: str, upstream: str, release: str, tag: str) -> dict[str, str] | None:
    """
    在当前检出中生成候选。无更高稳定版时不修改检出。
    """
    target_version = version_sort_key(tag)
    if not all(_SHA.fullmatch(sha) for sha in (published, upstream, release)):
        raise ValueError("发布分支、上游和 tag 必须先解析为完整提交 SHA")
    if git(repo, "rev-parse", "HEAD") != published or git(repo, "status", "--porcelain"):
        raise ValueError("只允许在与发布分支一致、且干净的专用检出中生成候选")
    source = release_source(repo, release, upstream)
    if app_version(repo, source) != target_version:
        raise ValueError("稳定版 tag 与源码 APP_VERSION 不一致")
    if app_version(repo, published) >= target_version:
        return None
    base = previous_base(repo, published)
    if not is_ancestor(repo, base, source):
        raise ValueError("新上游与旧基线发生分叉，需要人工同步")
    commits = git(repo, "rev-list", "--reverse", "--first-parent", f"{base}..{published}").splitlines()
    git(repo, "switch", "--detach", source)
    for commit in commits:
        parents = git(repo, "show", "-s", "--format=%P", commit).split()
        tree, prior_tree = git(repo, "rev-parse", f"{commit}^{{tree}}", f"{commit}^1^{{tree}}").splitlines()
        if tree == prior_tree:
            continue
        mainline = ("-m", "1") if len(parents) > 1 else ()
        git(repo, "cherry-pick", "--empty=drop", *mainline, commit)
    if app_version(repo, "HEAD") != target_version:
        raise ValueError("Windows 补丁改变了上游版本号")
    tree = git(repo, "rev-parse", "HEAD^{tree}")
    git(
        repo, "merge", "--no-ff", "--strategy=ours", published,
        "-m", f"chore(windows): retain published history for {tag}",
        "-m", f"Windows-Sync-Base: {source}\nWindows-Sync-Release: {release}",
    )
    candidate = git(repo, "rev-parse", "HEAD")
    if git(repo, "rev-parse", "HEAD^2") != published or git(repo, "rev-parse", "HEAD^{tree}") != tree:
        raise ValueError("发布合并不是预期的双亲提交或没有保留已重放的树")
    return {"candidate": candidate, "published": published, "source": source, "release": release, "tag": tag}


def main() -> None:
    """
    供 CI 调用；候选 SHA 通过 JSON 返回，不推送仓库。
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    parser.add_argument("--published", required=True)
    parser.add_argument("--upstream", required=True)
    parser.add_argument("--release", required=True)
    parser.add_argument("--tag", required=True)
    args = parser.parse_args()
    try:
        result = prepare(args.repo, args.published, args.upstream, args.release, args.tag)
    except (ValueError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"候选未生成（发布分支未更改）：{error}\n")
    print(json.dumps(result))


if __name__ == "__main__":
    main()

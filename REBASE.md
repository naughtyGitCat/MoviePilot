# 同步 Windows 分支与上游 v3

`v3-static` 在上游 `v3` 之上保留 Windows NSSM 安装版适配；不替换上游的 Docker/CLI 实现。

## 当前同步基线

- 目标：`14b9ea6d3e43df14ab595d31b20821167428ccbd`（v3.1.8 发布后的 v3 提交）。
- 旧基线：`e40b9a044bbd67b3399ff2935d66418d906e1251`（v3.0.7）。
- 原 Windows 分支：`3965f8aab13eb9adab64065b1de9c2d29fd8f236`。
- 本地备份：`v3-static-backup-20261020-1900`。
- 上次同步时，上游已推进到 `43424e592`，比固定目标多 2 个提交，未纳入当时的同步。

## 2026-12-07 同步候选

- 本地 `sync/v3-static-20261207` 基于 `upstream/v3` 的 `4ac05eda753533bf8975ec49f55c48febc901520`，重放了 6 个 fork 提交。
- 原 `v3-static` 和备份 `v3-static-backup-20261207` 均指向 `351695e395646dbf6e379dd80ec8b30eb8f6cd28`。
- 正式 v3.3.1 tag 指向 `b7ceb95d48e3b3bb8f44b9f69d63cb1f0fdb3c74`，含发布流程生成的插件市场配置提交，不等同于本次同步的分支头。

## 必须保留的适配

| 入口 | 行为 |
|---|---|
| `app/runtime/config.py` | `PORT` 默认 3000、`AUTO_UPDATE_RESOURCE` 默认 False；保留上游 `Field` 元数据和显式配置覆盖。 |
| `app/runtime/state.py::_windows_restart` | 从 `Path(__file__).resolve().parents[3]` 定位安装根，依次查找 `RebotMP.exe`、`RebotMP.bat`、`MoviePilot-V3.exe`；仅最后者使用 `-c restart`。 |
| `app/adapters/system/resource.py`、`app/adapters/system/update.py` | Windows 的站点资源由安装包成套更新，即使开启 `AUTO_UPDATE_RESOURCE` 也不检查热更新。下载与安装校验拒绝含 Windows 原生扩展的资源包，避免留下不能安装的部分清单；其他平台仍使用上游的完整包流程。 |
| `app/factory.py::mount_frontend` | 仅在 `MOVIEPILOT_SERVE_FRONTEND=true` 时托管前端，路径使用 `get_runtime_setting("FRONTEND_PATH")`；目录或 index 缺失时不挂载；在 factory 内部实现以避免新增模块改变宿主架构依赖基线。 |
| `app/factory.py::create_app` | 保留上游中间件、CORS、动态文档和生命周期，在返回应用前调用前端挂载。 |

静态前端只在路由器未匹配 GET/HEAD 时回退，不覆盖已有路由的 404，也不接管 API（包括自定义 `API_V1_STR`）、CookieCloud、health、docs 或 `/assets`。
后端错误仍由框架调度原异常处理器，保留协议格式、状态码及 headers；不能反向导入 factory。
前端文件路径必须限制在配置目录内，目录外符号链接不能泄露文件。

以下历史修复已在上游，不重复移植：

- Windows fsproxy 匿名管道等待：上游 #6459 / `c0222ee7d`。
- 订阅旧 tmdbid 来源兼容：上游 #6460 / `a79e00f1e`。
- `FileURI.from_uri` Windows 盘符处理。
- 直接运行的模块导入路径、电视剧特典无集数降噪。

## 自动生成候选、人工发布

1. 后端 `Prepare Windows Sync Candidate` 每天检查上游最新稳定版，也可手动输入 `v3.x.y`。若 tag 指向上游发布流程额外生成的插件市场快照，只重放到其已确认的 `upstream/v3` 源码父提交；无法确认则停止。借助上一轮 `Windows-Sync-Base` 和第一父链，仅重放当前有效补丁。首次启用从 `8158f976a` 的已知锚点接续。
2. 依赖锁、架构边界、Windows 专项及宿主测试通过后，登记 `sync/windows/<上游版本>/<原 v3-static 完整 SHA>`。该引用不覆盖、不强推，指向最终可发布的双亲提交；当前 `v3-static` 是第二父提交，同一棵源码树来自第一父提交。冲突或测试失败均不会生成远程候选，也不会移动正式分支。
3. Windows 安装器仓定期找以上候选；手动构建也须提供固定的后端完整 SHA。它先用当前正式安装包安装，再在 GitHub 托管的临时 Windows runner 里覆盖安装候选，验证 SQLite 数据保留、NSSM 启动与重启、原生站点扩展和前端／API 路由。成功只上传带清单和摘要的候选产物，不创建 Release。
4. 确认验收记录后，再将正式分支**快进到同一候选 SHA**，不要用 GitHub 的 squash 或普通 PR 合并重做候选提交。随后在安装器仓 `v3` 分支手动运行 `Windows Candidate and Release`，只填 `candidate_run_id`。发布只使用原产物；如果后端 SHA 尚未正式快进、产物校验失败，或上一个正式 V3 安装包已变化，工作流会拒绝发布。

官方插件 `main` 的契约观察仍独立运行，不刷新基线来让同步变绿。这里的 Windows 烟测只使用临时数据库和空插件环境；生产升级前另行核验实际使用的插件，并备份原安装包、配置和迁移前的 SQLite。安装包发布不触发生产升级。

## 手动同步流程

先核对干净工作区及当前分支，不自动丢弃已有改动。下面的 SHA 和分支名称必须换成本轮记录值；备份名称必须唯一，不使用 `branch -f` 覆盖旧备份。

```bash
export DEVELOPER_DIR=/Library/Developer/CommandLineTools
cd ~/github/MoviePilot

git status --short --branch
git fetch --no-tags upstream +refs/heads/v3:refs/remotes/upstream/v3
# 固定并记录目标 SHA，避免后续验证期间跟随移动的分支。
git rev-parse upstream/v3

git branch v3-static-backup-<时间戳> v3-static
git switch -c sync/v3-static-<时间戳> v3-static
git rebase --onto <目标SHA> <旧上游基线SHA>
```

冲突处理只迁移必要差异，不整文件采用 ours/theirs：

- 配置已经使用 `Field(default=..., description=...)`，只改默认值，不能退回旧版裸赋值。
- 重启函数保留上游 Docker/CLI 分支，只调整 Windows 安装布局。
- Windows 不生成资源热更新清单；其他平台保留上游完整包和下载地址验证。
- factory 保留上游所有新路由/中间件；静态挂载放在应用装配完成后。

遇到无法解决的冲突可 `git rebase --abort`；原分支和备份仍可用。验证不通过时保留同步分支，不移动 `v3-static`。

## 验证

遵循 `AGENTS.md`、`docs/testing.md`、目标版本 CI 和依赖规则，使用 Python 3.14+、uv 0.12.5+。
环境与上游锁文件一致，不为本机安装修改 `uv.lock`；测试必须隔离配置、数据库、网络和真实重启进程。

```bash
uv sync --locked
uv lock --check
uv sync --locked --offline --inexact --no-dev --check

# 先检查依赖边界，再运行行为测试。
uv run --locked --no-sync pytest \
  tests/contracts/architecture/test_architecture_dependencies.py \
  tests/contracts/architecture/test_architecture_adapter_imports.py -q
uv run --locked --no-sync pytest \
  tests/adapters/system/test_windows_adaptations.py \
  tests/adapters/system/test_system_update_manager.py \
  tests/integration/resources/test_resource_v3.py \
  tests/integration/system/test_system_utils.py \
  tests/integration/system/test_health_probes.py \
  tests/api/response/test_api_response.py \
  tests/api/documentation/test_api_docs_routes.py \
  tests/startup/factory/test_factory_cors.py -q

uv run --locked --no-sync python tests/run.py
uv run --locked --no-sync python scripts/startup/performance.py --check --repeat 3

git range-diff <旧基线>..<旧Windows分支SHA> <目标SHA>..HEAD
git diff --check
git merge-base --is-ancestor <目标SHA> HEAD
```

另按项目规则运行改动文件 pylint、适用架构快照和 ratchet；依赖变化还需要锁定依赖漏洞审计。
失败必须调查，不通过刷新 baseline、删测试或修改锁文件掩盖。

Windows 专项检查默认值/配置覆盖、RebotMP 顺序及安装路径、`.pyd` 筛选、前端开关与 SPA、
路径穿越、错误格式及 headers、动态文档开关和 CORS。语法检查或 macOS mock 测试不能代替
真实 Windows 服务重启与扩展 ABI 验证；没有执行的检查必须明确列为未验证。

全部适用检查通过后，确认 `v3-static` 仍停在原始 SHA，再更新本地引用并切回。
保留备份分支，交付报告记录准确提交及各检查结果。

## 推送、构建与部署是独立阶段

本地同步不自动授权推送、构建或升级服务。获得对应授权后，推送前重新核对远端分支和变化。
`v3-static` 是默认分支，不强推。以已验证的重放分支为发布合并的第一父提交，保留原 `v3-static`
为第二父提交，并核对合并后的树等于已验证的树。下次重放从发布合并的第一父提交开始，
不要重放仅用于保留历史的发布合并。
安装包由 `naughtyGitCat/Windows-MoviePilot` 的 `v3` 分支 `build.yml` 构建候选，仅手动发布分支会调用有写权限的 `release.yml`。定时构建只识别上面登记的候选；手动同步产生的 SHA 要么登记为候选，要么在确认推进 `v3-static` 后显式发起候选构建。GitHub 定时任务只运行默认分支上的工作流。安装器仓保留 `v2` 为默认分支时，仍可在已有的 `build.yml` 上选择 `v3` 手动构建或发布；若要启用自动打包，需要单独把安装器默认分支切到 `v3`。

## Windows 安装布局约定

- AppId：`{{4f3f88b6-1f79-4d2b-9a4d-mp2static}}`。
- 安装目录：`C:\Program Files (x86)\MoviePilot`，源码在其下的 `MoviePilot` 目录。
- NSSM 服务名：`MoviePilot-V2`。
- 内嵌解释器目录仍名为 `Python3.11`，既有安装包实际使用 Python 3.14.7；名称用于兼容覆盖升级。
- 站点扩展和数据位于 `app/application/site/`，匹配解释器 ABI。
- 前后端同端口 3000；不改用 developer-wlj 的面板安装器。

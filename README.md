# 智慧树 AI 课程自动学习

针对这门课：`https://ai-smart-course-student-pro.zhihuishu.com/singleCourse/knowledgeStudy/2095803302608044032/268619`
（马克思主义基本原理2026年秋冬学期，8 个主题、101 个知识点、536 条资源）

按知识点处理视频、文本和 PPT 资源，每处理一条就**重新读取**平台状态，只有平台把它记为完成才继续下一条。一次运行默认最多处理 3 个知识点，下次运行自动跳过平台已完成的部分。

> 已实测通过：`run --max-knowledge 1` 让「什么是马克思主义？」这个知识点的 PPT、文本、视频三条必学资源全部变为已学，知识点进度从 0 变成 100。这批视频没有弹窗题，不需要额外答题就能算完成。

## 命令

在本目录运行（本工作区已有 `zhs` 虚拟环境）：

```powershell
& '..\.deps\zhs-env\Scripts\python.exe' -m zhs_automation.cli plan
& '..\.deps\zhs-env\Scripts\python.exe' -m zhs_automation.cli login
& '..\.deps\zhs-env\Scripts\python.exe' -m zhs_automation.cli status
& '..\.deps\zhs-env\Scripts\python.exe' -m zhs_automation.cli run --max-knowledge 3
```

| 命令 | 是否联网 | 作用 |
| --- | --- | --- |
| `plan` | 否 | 只解析课程链接、报告 Cookie 来源，不访问任何接口 |
| `login` | 是 | 在终端显示二维码，扫码登录后把 Cookie 写入 `--cookies-file` |
| `status` | 是（只读） | 读取课程名、已学/待学知识点数 |
| `run` | 是（会写入） | 逐个知识点上报学习进度，并复查平台是否真的记录了完成 |

常用参数：`--workers` 并行处理的知识点数量（默认 4，1 为串行）；`--course-url` 换另一门 AI 课程；`--cookies-file` 指定 Cookie 文件；`--max-knowledge 0` 表示本次跑完所有待学知识点；`--retries` 单个资源重试次数；`--speed` 播放速度（最高 2 倍，默认 1.5）；`--log-level` 第三方库日志级别（默认 `WARNING`，日志走 stderr，标准输出保持 JSON）。

退出码：`0` 全部成功；`1` 运行异常（含登录态失效）；`2` 配置错误或有资源未被平台确认。

默认从本工作区的 `data/zhs/.zhs/cookies.json` 读取登录态；该文件不存在时读写本目录的 `.zhs/cookies.json`。`login` 会把 Cookie 写到同一位置，并把二维码 PNG 保存在旁边（可用 `--qr-image` 改路径）。程序不会打印 Cookie 内容。在独立仓库或其他机器运行时，使用 Python 3.13 或 3.14，并在本目录执行 `python -m pip install .`；也可把 Cookie JSON 做 Base64 后放入环境变量 `ZHS_COOKIES_B64`。

## 这门课的实测结构

| 项目 | 数值 |
| --- | --- |
| 知识点 | 101（8 个主题，其中「绪论」8 个） |
| 必学资源（`resourcesSyncType=1`） | 288：PPT 94、文本 101、视频 93 |
| 选学资源（`resourcesSyncType=0`） | 248：视频 105、外部资料链接 140 |
| 单个知识点的典型构成 | 1 个 PPT + 1 段文本 + 1 个视频（约 10 分钟）+ 若干选学链接 |
| 平台「已完成」标志 | `studyProgress = 100`（不是 101） |

**耗时是真实播放时间**：视频按每 2 秒上报一次、每次前进 `speed × 2` 秒，所以 1.5 倍速实际约 1.4 倍播放速度，一个知识点约 7～8 分钟，93 个必学视频合计约 10 小时。因此默认分批（`--max-knowledge 3`），靠重复运行推进；`--speed 2` 可以再快一点。

## 与 xuexitongshuake 的对应关系

| xuexitongshuake | 本项目 |
| --- | --- |
| `main.py` 调度 `api/base.py` 的接口 | `zhs_automation/cli.py` 调度 `zhs_automation/api.py` |
| 读取章节、任务卡片、媒体信息 | `AiCourseApi.course_info` / `list_resources` |
| 模拟客户端上报视频进度 | `zhs.ai.video.AiVideoPlayer.play_video` |
| 文档/阅读任务直接标记完成 | `AiCourseApi.complete_resource` |
| 题库 + AI 答题处理章节测验 | **未接入**：本项目不做作业、考试和章节测验 |
| GitHub Actions 定时运行 | `.github/workflows/study.yml`（本机与云端同一套命令） |

差别在于**核验**：本项目不假设上报一定生效，每条资源写完都会重新读一次 `list-knowledge-resource`；未变成完成就记为失败并给出排查提示，不会静默跳过。单条资源失败可用 `--retries` 重试，重试后仍需平台复查通过。

## 为什么自己解析接口而不用 `zhs` 的模型

固定版本的 `pjm314159/zhs` 用严格的 pydantic 模型解析知识点资源，其中 `resourcesUrl` 不接受 `null`；这门课有 103 条文本资源的该字段就是 `null`，调用它的 `list_knowledge_resources` 会直接抛 `ValidationError`。`zhs_automation/api.py` 因此自己解析网关原始 JSON（字段缺失/`null`/数字混用字符串都能容错），并为偶发的 `429/5xx` 加了指数退避重试。视频播放、扫码登录、加密通道等仍复用 `zhs`。

## GitHub Actions（已跑通）

独立私有仓库：[`add1cter/zhs-automation`](https://github.com/add1cter/zhs-automation)。工作流 `study.yml` 在仓库根目录，每天北京时间 02:00 自动运行，也可手动触发：

```powershell
gh workflow run study.yml --repo add1cter/zhs-automation
gh run list --repo add1cter/zhs-automation --limit 3
```

首次云端运行结果（2026-12-01）：**22.6 分钟**，处理 3 个知识点，`failed: []`，待学知识点 99 → 96。

- 登录态放在仓库 Secret `ZHS_COOKIES_B64`（Cookie JSON 的 Base64），代码里不出现 Cookie 或账号密码。
- 更新 Secret：`python -c "import base64,pathlib;print(base64.b64encode(pathlib.Path('.zhs/cookies.json').read_bytes()).decode())" | gh secret set ZHS_COOKIES_B64 --repo add1cter/zhs-automation`
- 会话失效（401/403）时，本机跑一次 `login` 扫码，然后重新更新 Secret。
- 私有仓库 Actions 每月 2000 分钟免费额度；按每次 22.6 分钟、每天一次算约 700 分钟/月，够用。想跑得更快可以改成一天两次，或把 `--max-knowledge` 调大（单次上限受 `timeout-minutes: 330` 约束）。
- 本目录同时是这个仓库的本地工作副本（`origin` 指向它），改完 `git push` 即生效。注意本机 `git` 全局凭据里存的是另一个 GitHub 账号（`blindcreeper`，GitHub 报 `account suspended`），所以本仓库用 repo 级配置 `credential.helper = !gh auth git-credential` 走 `gh` 的 `add1cter` 令牌。

## 已知范围与风险

- 本课程走 AI 知识图谱课程接口（`kg-ai-run.zhihuishu.com`）。资源类型按 `(resourcesType, resourcesDistributeType)` 分类：视频 `2/2`、`1/3`，文本 `2/1`，PPT `1/4`，外部资料链接 `2/5`。遇到其他组合只报告、不标记完成。
- 选学资源（`resourcesSyncType != 1`）默认跳过，其中外部资料链接只计数（`references`）。
- **已用 Craft Anything 抓包核对前端接口**：用 `web-walkthrough-record` 在带登录态的 Chrome 里抓了课程页的完整请求，并从 `assets/courseUrl-*.js` 导出学生端接口目录交叉核对，结果见 [docs/frontend-endpoints.md](docs/frontend-endpoints.md)。结论：学生端没有「视频内弹窗答题」接口，视频完成只由 `studyRecord/report` 的 `lastWatchTime` 决定。播放 40 秒实测只触发 `studyRecord/report` 与 `studyRecord/study` 两个接口，约 10 秒一次；本项目上报频率约 2 秒，是唯一明显区别于官方客户端的特征。未用 REA。
- 依赖 `zhs` 为 GPL-3.0-only。分发或公开衍生实现时请遵守其许可证。
- 自动化学习可能违反平台用户协议，账号风险由使用者自行承担。

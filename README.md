# 智慧树 AI 课程自动学习

自动完成智慧树「AI 知识图谱课程」的知识点学习：视频、文本、PPT 三类必学资源全部处理，完成后复查平台是否真的记为已完成。

默认课程：`https://ai-smart-course-student-pro.zhihuishu.com/singleCourse/knowledgeStudy/2095803302608044032/268619`

## 功能

- **按知识点学习**：读取课程知识点 → 逐个处理必学资源（视频播放上报、文本/PPT 标记完成）→ 复查平台状态
- **不复述成功**：每条资源写完立刻重新读取，平台没记为完成就算失败，不静默跳过
- **并发**：`--workers` 个线程同时处理不同知识点，每个线程一条独立会话（实测 4 并发处理 8 个知识点约为串行的 1/4 时间）
- **重试**：`--retries` 控制单条资源尝试次数，重试后仍需平台复查通过
- **扫码登录**：`login` 在终端显示二维码，自动保存登录态，不打印 Cookie
- **断点续跑**：平台已完成的知识点自动跳过，任意中断后重跑即可
- **云端定时**：GitHub Actions 每天自动跑一次，登录态放 Secret
- **不做的事**：作业、考试、章节测验一律不碰

## 快速开始

```bash
pip install .
zhs-automation login      # 扫码登录，写入 .zhs/cookies.json
zhs-automation status     # 只看进度，不写入
zhs-automation run        # 开始学习
```

**只用 GitHub 网页登录**：每位用户使用自己的**私有仓库**，不要共用一个仓库的登录态。第一次使用时，在 GitHub 网页创建仅授权该仓库、具备仓库 `Secrets: Read and write` 权限的 fine-grained personal access token，然后到仓库 `Settings → Secrets and variables → Actions` 新建 Secret `ZHS_SECRET_WRITER_TOKEN`，填入该 token。之后到 `Actions → 网页扫码登录 → Run workflow`；运行页面会出现“打开登录二维码”链接。用智慧树 App 扫码并在手机上确认，工作流会自动把登录态保存为 `ZHS_COOKIES_B64`。二维码约 3 分钟过期，过期后重新运行即可。

GitHub 登录工作流会暂时把**二维码图片**放在专用分支，结束后删除分支；不会把 Cookie 提交到仓库或打印到日志。登录成功后再运行 `Actions → 刷课`。仓库目前为私有仓库，其他用户需要先获得项目访问权限，或在项目公开后创建自己的私有副本。

**支持两种课程**：

| 平台 | 链接形状 | 命令 |
| --- | --- | --- |
| AI 知识图谱课 | `ai-smart-course-student-pro.zhihuishu.com/singleCourse/knowledgeStudy/{courseId}/{classId}` | `run` |
| 知到共享课 | `wisdom-mooc.zhihuishu.com/study/index?recruitAndCourseId=xxx` | `zhidao` |

`zhidao` 会按章节播放全部视频，**包含视频内弹窗题自动作答**（平台在题目数据里直接给出正确选项，不需要 LLM）：

```bash
zhs-automation zhidao --course-url "https://wisdom-mooc.zhihuishu.com/study/index?recruitAndCourseId=xxx" --dry-run  # 先看章节和视频
zhs-automation zhidao --course-url "https://wisdom-mooc.zhihuishu.com/study/index?recruitAndCourseId=xxx"            # 开始播放
```

**换一门 AI 课程**：`courses` 列出所有 AI 课程，把其中的 `url` 传给 `--course-url`：

```bash
zhs-automation courses                                  # 列出课程
zhs-automation run --course-url "<上面打印的 url>"
```

**账号密码登录**（可选，默认仍是扫码）：

```bash
export ZHS_USERNAME='手机号'; export ZHS_PASSWORD='密码'
zhs-automation login --password
```

账号密码走智慧树 CAS 表单。异地登录（例如 GitHub Actions 的境外 IP）会触发手机验证码和异常登录验证，无法无人值守，所以云端仍建议用扫码得到的 Cookie。

| 命令 | 联网 | 作用 |
| --- | --- | --- |
| `plan` | 否 | 解析课程链接、报告登录态来源，不访问接口 |
| `login` | 是 | 扫码登录并保存 Cookie（加 `--password` 改用账号密码） |
| `courses` | 只读 | 列出账号下的 AI 课程及其 id，用来挑课程 |
| `status` | 只读 | 读取课程名、已学/待学知识点数 |
| `run` | 写入 | 处理待学知识点并复查 |

| 参数 | 默认 | 说明 |
| --- | --- | --- |
| `--max-knowledge` | 3 | 本次最多处理的知识点数，`0` = 全部 |
| `--workers` | 4 | 并行知识点数，`1` = 串行 |
| `--speed` | 1.5 | 播放速度，最高 2 |
| `--retries` | 1 | 单条资源尝试次数 |
| `--course-url` | 默认课程 | 换另一门 AI 课程 |
| `--cookies-file` | `.zhs/cookies.json` | 登录态位置 |
| `--log-level` | WARNING | 第三方库日志级别（输出到 stderr，stdout 保持 JSON） |

退出码：`0` 成功；`1` 运行异常（含 401/403 登录态失效）；`2` 配置错误或有资源未被平台确认。

## 工作原理

```
读知识点列表 (course-basic)
   ↓
逐条资源：视频 → play_video 上报进度；文本/PPT → complete_resource
   ↓
复查 list-knowledge-resource，platform 记为完成才继续
   ↓
读一次 course-basic，输出 pending_after
```

`api.py` 直接解析网关原始 JSON，不用 `zhs` 的资源模型——固定版本的 pydantic 模型不接受 `resourcesUrl: null`，而本课程有 103 条文本资源该字段就是 `null`。同时为偶发的 `429/5xx` 加了指数退避。视频播放、扫码登录、加密通道仍复用 [`pjm314159/zhs`](https://github.com/pjm314159/zhs)。

## GitHub Actions

`.github/workflows/study.yml`：

```yaml
name: 刷课

on:
  push:
    branches: [ main ]
  workflow_dispatch:
  # 每天北京时间 02:00 自动跑一次
  schedule:
    - cron: "0 18 * * *"

permissions:
  contents: read

concurrency:
  group: zhs-study
  cancel-in-progress: false

jobs:
  Start:
    runs-on: ubuntu-latest
    timeout-minutes: 330 # 单次上限 5.5 小时，全量运行约 60～90 分钟
    steps:
      - name: 拷贝代码
        uses: actions/checkout@v4

      - name: 设置python环境
        uses: actions/setup-python@v5
        with:
          python-version: '3.13'

      - name: 安装依赖包
        run: python -m pip install .

      - name: Run zhs_automation
        env:
          ZHS_COOKIES_B64: ${{ secrets.ZHS_COOKIES_B64 }} # 登录态只放 Secret，不写进代码
        run: |
          python -m zhs_automation.cli run \
            --max-knowledge 0 \
            --workers 6 \
            --retries 2 \
            --speed 2
```

**配置登录态**：按上面的“只用 GitHub 网页登录”流程，先设置 `ZHS_SECRET_WRITER_TOKEN`，再运行“网页扫码登录”工作流。它会自动更新 `ZHS_COOKIES_B64`；无需在日志里复制 Cookie。

**手动触发与查看**：

```bash
gh workflow run study.yml
gh run list --limit 3
gh run view --log          # 看运行日志
```

**会话失效**：智慧树返回 401/403 时，重新运行“网页扫码登录”工作流并扫码即可。

**额度**：私有仓库每月 2000 分钟。一次全量运行约 60～90 分钟（6 并发），每天一次仍在额度内；不需要时可手动禁用工作流。

## 实测数据

课程结构（马克思主义基本原理 2026 秋冬）：

| 项目 | 数值 |
| --- | --- |
| 知识点 | 101（8 个主题） |
| 必学资源 | 288：PPT 94、文本 101、视频 93 |
| 选学资源 | 248：视频 105、外部资料链接 140 |
| 剩余必学视频总时长 | 约 5 小时（平均每条 3.4 分钟） |
| 平台「已完成」标志 | `studyProgress = 100` |

运行记录：

| 时间 | 配置 | 结果 |
| --- | --- | --- |
| 2026-12-01 本机 | 1 个知识点，串行 | 3 条必学资源全部完成，进度 0 → 100 |
| 2026-12-01 本机 | 8 个知识点，4 并发 | 全部完成，`failed: []`，约 15 分钟 |
| 2026-12-01 云端 | 3 个知识点，串行 | 22.6 分钟，`failed: []` |

## 已知限制

- 只支持 AI 知识图谱课程（`kg-ai-run.zhihuishu.com` 这套接口），知到共享课走另一套接口，本项目不适配。
- 资源类型按 `(resourcesType, resourcesDistributeType)` 判定：视频 `2/2`、`1/3`，文本 `2/1`，PPT `1/4`，外部资料链接 `2/5`。其他组合只报告、不标记完成。
- 选学资源默认跳过，外部资料链接只计数（`references`）。
- 视频必须真实播放时长：上报是按时推进的，无法跳着报。所以耗时约等于视频总时长 ÷ 播放倍速。
- 上报频率约 2 秒一次，官方网页播放器约 10 秒一次——这是当前唯一明显区别于真人客户端的特征。接口依据见 [docs/frontend-endpoints.md](docs/frontend-endpoints.md)（用 Craft Anything 抓包核对，学生端确认没有视频内弹窗答题接口）。
- 依赖 `zhs` 为 GPL-3.0-only，分发请遵守其许可证。
- 自动化学习可能违反平台用户协议，账号风险自行承担。

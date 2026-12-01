# 前端接口清单（抓包 + bundle 交叉核对）

来源：`ai-smart-course-student-pro` 的 Vue bundle `assets/courseUrl-*.js` 里的接口目录函数表，
并用 Craft Anything `web-walkthrough-record` 在工作区实际页面抓包核对（页面加载 + 点击知识单元）。

| 前端方法 | 路径 | 本项目是否使用 |
| --- | --- | --- |
| getListNodeResourcesNew | `/run/gateway/t/stu/resources/list-knowledge-resource` | 是（`api.list_resources`） |
| getVideoTimes | `/run/gateway/t/stu/resources-lab/get-video-time` | 是（播放前取时长） |
| （videoPlayer） | `/run/gateway/t/stu/studyRecord/report` | 是（`AiVideoPlayer` 上报进度） |
| （videoPlayer） | `/run/gateway/t/stu/studyRecord/completed` | 是（`api.complete_resource`） |

## 学生端存在但本项目未使用

| 前端方法 | 路径 |
| --- | --- |
| addQuestion | `/add-map-question` |
| batchImportQuestion | `/batch_import_question` |
| courseKnowledgeDic | `/knowledge-study/get-course-knowledge-dic` |
| deduplicationQuestion | `/deduplication-question` |
| delMapQuestion | `/del-map-question` |
| editQuestion | `/edit-map-question` |
| examineQuestion | `/examine-map-question` |
| getAccessKey | `/knowledge-study/get-access-key` |
| getListNodeResourcesNew | `/resources/list-knowledge-resource` |
| getListNodeResourcesWithStatus | `/resources/list-knowledge-resource` |
| getMapQuestionStats | `/get-map-question-stats` |
| getMapTaskQuestionStats | `/get-map-task-question-stats` |
| getMyTaskQuestionCount | `/get-my-task-question-count` |
| getMyTaskQuestionStats | `/get-my-task-question-stats` |
| getNodeAttrsStandard | `/question/list-node-question` |
| getNodeQuestionStats | `/get-node-question-stats` |
| getPPTDetail | `/resources-lab/get-ppt-detail-v2` |
| getPPTPages | `/resources-lab/get-ppt-page` |
| getQuestionDetail1 | `/get-question-detail` |
| getQuestiontype | `/get-node-questiontype-stats` |
| getStudentDetail | `/run/gateway/t/v1/profession/studyRecord/getStudentDetail` |
| getTaskQuestionLog | `/get-task-question-log` |
| getVideoById | `/video/initVideoNew` |
| getVideoTimes | `/resources-lab/get-video-time` |
| listNodeQuestion | `/question/list-node-question` |
| preDeduplicationQuestion | `/pre-deduplication-question` |
| queryKnowledgeFreeExam | `/knowledge-study/query-knowledge-free-exam` |
| queryStudyTotalTime | `/studyRecord/get-knowledge-video-time` |
| questionParse | `/question-parse` |
| searchMapQuestion | `/search-map-question` |
| searchNodeQuestion | `/search-node-question` |
| searchTaskQuestion | `/search-task-question` |
| sendMitaReport | `/studyRecord/mita-report` |
| setCompletedStatus | `/studyRecord/completed` |
| setReport | `/studyRecord/report` |
| setupStudy | `/studyRecord/study` |
| similarityQuestion | `/list-map-similarity-question` |
| startCreatePagerByKenoledgeId | `/exam/questions-paper` |
| studyDurationAnalysisDto | `/run/gateway/t/v1/profession/studyRecord/studyDurationAnalysisDto` |
| submitNodeQuestion | `/submit-node-question-answer` |

## 结论要点

- 学生端**没有**「视频内弹窗答题」接口，视频完成只看 `studyRecord/report` 的 `lastWatchTime`；
  与「纯进度上报就能把视频记成已完成」的实测一致。
- 题目相关接口属于知识点题目（`question/list-node-question`、`submit-node-question-answer`）
  和作业试卷（`exam/questions-paper`），是独立的学习环节，不属于播放流程。
- 播放器另有一个 `video/initVideoNew`（`kg-ai-run` 域名）；本项目复用的 `zhs` 走的是 `newbase.zhihuishu.com/video/initVideo`，
  只是打个「开始播放」的标记，实测不影响进度落库。
- `studyRecord/study`、`studyRecord/mita-report` 未被本项目调用：当前 `report` 已被平台接受并落库（两次实测）。
## 复现方式（Craft Anything）

```powershell
# 1. 下载并校验（0.6.1 windows-x64-portable，SHA256 见 SHA256SUMS.txt）
# 2. 起一个可连 CDP 的 Chrome
& 'C:\Program Files\Google\Chrome\Application\chrome.exe' --headless=new `
  --remote-debugging-port=9222 --user-data-dir=/tmp/ca-profile about:blank

# 3. 用登录 Cookie 按原始 domain 精确写进浏览器（Storage.setCookies）
& '..\.deps\zhs-env\Scripts\python.exe' tools\seed_cdp_cookies.py

# 4. 抓包（--deep 才能用浏览器工具；工作流默认是 clean-room）
craft-anything-cli.exe --deep --allow-run web-walkthrough-record --json @params.json
```

`params.json` 形如：

```json
{
  "cdp_endpoint": "http://127.0.0.1:9222",
  "headless": true,
  "capture_network": true,
  "keep_bodies": {"request_body": true, "response_body": true},
  "capture": {"at_end": ["accessibility", "dom"]},
  "actions": [
    {"kind": "goto", "url": "https://ai-smart-course-student-pro.zhihuishu.com/singleCourse/knowledgeStudy/2095803302608044032/268619"},
    {"kind": "wait", "ms": 12000}
  ]
}
```

注意点：

- `web-walkthrough-record` 的入参是**顶层字段**，而 `web-walkthrough-check` 要包一层 `{"script": {...}}`，两者不一致。
- `wait` 的字段是 `ms`；`capture.at_end` 可选值只有 `screenshot`/`dom`/`accessibility`/`history`/`storage_keys`。
- 工具默认 clean-room 模式，`web_walkthrough_record`、`web_recording_show` 等会被拒绝，必须加 `--deep`。
- 浏览器 Cookie 必须按原 `domain`（`.zhihuishu.com` / `passport.zhihuishu.com`）写入；工具自带的 `--storage.cookies` 只能按 URL 写 host-only Cookie，跨子域会掉登录态，所以改用 CDP `Storage.setCookies`。
- 抓包文件含会话数据（加密请求体），只保存在临时目录，不提交进仓库。

## 播放期的真实请求（已抓到）

在官方播放器里真实播放 40 秒（`web-page-watch` + `web-walkthrough-record --keep-bodies`），只出现两个业务接口，各 4 次：

| 接口 | 频率 | 备注 |
| --- | --- | --- |
| `POST /run/gateway/t/stu/studyRecord/report` | 约每 10 秒一次 | 进度上报，本项目已使用 |
| `POST /run/gateway/t/stu/studyRecord/study` | 约每 10 秒一次 | 官方客户端额外发的「学习时长」上报，本项目**未**调用 |

请求体是 `{"secretStr": "...", "date": <毫秒时间戳>}`，与 `zhs` 的 ai_key 加密信封一致（密文前缀 `rHDmITNtGfF3aPGakcbNtJLkDTF3CUYSflQKDhzHnLg`），说明我们的加解密方式与官方前端相同。

**没有任何答题接口**：播放 40 秒里没有 `question/*`、`submit-node-question-answer`、`exam/questions-paper`。视频内弹窗答题在这门课不存在。

### 与本项目的差异（值得注意）

| 项目 | 官方播放器 | 本项目（复用 `zhs`） |
| --- | --- | --- |
| 上报频率 | 约 10 秒 | 约 2 秒（每跳前进 `speed × 2` 秒） |
| `studyRecord/study` | 每次一起发 | 不发 |

上报频率高 5 倍是当前唯一「和真人不一样」的明显特征。`studyRecord/study` 的加密请求体无法解开，字段只能猜，所以**没有**加进项目——现有 `report` 已足够让资源与知识点落库（两次实测）。如果以后出现「进度不生效」，第一个要试的就是补上 `study` 并放宽到 10 秒节奏。

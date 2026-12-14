"""Bounded AI course runner using the pinned zhs protocol implementation.

No network request occurs until the user selects `login`, `status` or `run`.
"""

from __future__ import annotations

import argparse
import base64
import binascii
import json
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

DEFAULT_COURSE_URL = (
    "https://ai-smart-course-student-pro.zhihuishu.com/"
    "singleCourse/knowledgeStudy/2095803302608044032/268619"
)
COURSE_PATH = re.compile(r"/singleCourse/knowledgeStudy/(\d+)/(\d+)/?")

# 平台没有把资源记为完成时的解释：这是最需要人工核对的失败类型。
UNCONFIRMED_HINT = (
    "平台未记录该资源完成：视频可能含弹窗题未答、平台要求真实观看时长，"
    "或接口字段已变化。请先在浏览器里核对这一条资源。"
)


@dataclass(frozen=True)
class Course:
    course_id: int
    class_id: int


class UnconfirmedResource(RuntimeError):
    """写入请求已发出，但平台复查后仍显示资源未完成。"""


def clean_url(url: str) -> str:
    """去掉首尾空白和误粘进来的引号。"""
    return (url or "").strip().strip("'\"")


def parse_course(url: str) -> Course:
    url = clean_url(url)
    parsed = urlsplit(url)
    if parsed.hostname == ZHIDAO_HOST:
        raise ValueError("这是知到共享课链接，请改用 zhidao 命令（工作流里把 platform 设为 zhidao）")
    if parsed.scheme != "https" or parsed.hostname != "ai-smart-course-student-pro.zhihuishu.com":
        raise ValueError("仅接受智慧树 AI 课程的 HTTPS 页面链接")
    if parsed.username or parsed.password or parsed.port or parsed.query or parsed.fragment:
        raise ValueError("课程链接不能包含用户信息、端口、查询参数或片段")
    matched = COURSE_PATH.fullmatch(parsed.path)
    if not matched:
        raise ValueError("课程链接需为 /singleCourse/knowledgeStudy/{courseId}/{classId}")
    return Course(*(int(value) for value in matched.groups()))


ZHIDAO_HOST = "wisdom-mooc.zhihuishu.com"
ZHIDAO_RAC = re.compile(r"^[0-9a-fA-F]{16,128}$")


def parse_zhidao_url(url: str) -> str:
    """从知到共享课学习页链接里取出 recruitAndCourseId（即 zhs 需要的 rac_id）。"""
    url = clean_url(url)
    parsed = urlsplit(url)
    if parsed.scheme != "https" or parsed.hostname != ZHIDAO_HOST:
        raise ValueError("仅接受 https://wisdom-mooc.zhihuishu.com 的共享课链接")
    if not parsed.path.startswith("/study/index"):
        raise ValueError("共享课链接需为 /study/index?recruitAndCourseId=...")
    values = parse_qs(parsed.query).get("recruitAndCourseId") or []
    if not values or not ZHIDAO_RAC.fullmatch(values[0]):
        raise ValueError("链接里缺少合法的 recruitAndCourseId 参数")
    return values[0]


def cookie_rows(path: Path | None) -> list[dict]:
    encoded = os.environ.get("ZHS_COOKIES_B64")
    if encoded:
        try:
            raw = base64.b64decode(encoded, validate=True).decode("utf-8")
        except (binascii.Error, UnicodeDecodeError) as exc:
            raise ValueError("ZHS_COOKIES_B64 不是有效的 UTF-8 Base64") from exc
    elif path and path.is_file():
        raw = path.read_text(encoding="utf-8")
    else:
        raise FileNotFoundError("没有登录 Cookie：请先运行 login 扫码登录，或设置 ZHS_COOKIES_B64")
    try:
        rows = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError("登录 Cookie 文件不是有效 JSON") from exc
    if not isinstance(rows, list) or not rows or any(not isinstance(row, dict) for row in rows):
        raise ValueError("登录 Cookie 格式应为非空的对象列表")
    return rows


def write_cookie_rows(rows: list[dict], path: Path) -> None:
    """写入登录 Cookie，并尽量收紧文件权限。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def default_cookie_path() -> Path:
    local = Path(__file__).resolve().parents[2] / "data" / "zhs" / ".zhs" / "cookies.json"
    return local if local.is_file() else Path(".zhs/cookies.json")


def _attempt_resource(api, player, course, knowledge_id, resource, verify_delay: float) -> None:
    if resource.kind == "video":
        if not resource.file_id:
            raise ValueError("视频缺少 fileId")
        player.play_video(course.course_id, course.class_id, resource.file_id,
                          knowledge_id, schedule=resource.schedule, threshold=100)
    else:
        api.complete_resource(course, knowledge_id, resource.uid)
    if verify_delay:
        time.sleep(verify_delay)
    fresh = api.list_resources(course, knowledge_id)
    checked = next((item for item in fresh if item.uid == resource.uid), None)
    if checked is None or checked.study_status != 1:
        raise UnconfirmedResource("平台尚未确认资源完成")


def study_knowledge(api, player, course: Course, knowledge, *, verify_delay: float = 2.0,
                    retries: int = 1) -> dict:
    """逐条资源上报，并在平台复查通过后才记为完成。"""
    resources = api.list_resources(course, knowledge.knowledge_id)
    result = {"knowledge_id": knowledge.knowledge_id, "name": knowledge.name,
              "completed": [], "failed": [], "unsupported": [], "references": 0}
    for resource in resources:
        if resource.study_status == 1:
            continue
        if resource.kind == "reference":
            result["references"] += 1  # 外部参考资料链接，平台不要求完成
            continue
        if not resource.required:
            continue
        label = resource.label()
        if resource.kind == "unsupported":
            result["unsupported"].append(label)
            continue
        last_error: Exception | None = None
        for _ in range(max(1, retries)):
            try:
                _attempt_resource(api, player, course, knowledge.knowledge_id, resource, verify_delay)
            except Exception as exc:  # noqa: BLE001 - 逐条资源隔离失败原因
                last_error = exc
                continue
            result["completed"].append(label)
            last_error = None
            break
        if last_error is not None:
            failure = {**label, "error": f"{type(last_error).__name__}: {last_error}"}
            if isinstance(last_error, UnconfirmedResource):
                failure["hint"] = UNCONFIRMED_HINT
            result["failed"].append(failure)
    return result


def process_batch(course: Course, selected: list, open_session, args) -> list[dict]:
    """按 xuexitongshuake 的做法用线程池并行处理知识点，每个线程一条独立会话。"""
    from zhs.ai.video import AiVideoPlayer

    from zhs_automation.api import AiCourseApi

    if not selected:
        return []
    if args.workers <= 1:
        session = open_session()
        try:
            return [study_knowledge(AiCourseApi(session), AiVideoPlayer(session, speed=args.speed),
                                    course, row, retries=args.retries) for row in selected]
        finally:
            session.close()

    def work(row):
        session = open_session()
        try:
            api = AiCourseApi(session)
            player = AiVideoPlayer(session, speed=args.speed)
            return study_knowledge(api, player, course, row, retries=args.retries)
        except Exception as exc:  # noqa: BLE001 - 单个知识点失败不影响其它线程
            return {"knowledge_id": row.knowledge_id, "name": row.name, "completed": [],
                    "failed": [{"id": None, "name": row.name, "kind": "knowledge",
                                "error": f"{type(exc).__name__}: {exc}"}],
                    "unsupported": [], "references": 0}
        finally:
            session.close()

    results: list[dict] = [None] * len(selected)  # type: ignore[list-item]
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {pool.submit(work, row): index for index, row in enumerate(selected)}
        for future in as_completed(futures):
            index = futures[future]
            results[index] = future.result()
    return results


def build_config(args: argparse.Namespace):
    """构造 zhs 配置，并把第三方库日志压到 stderr 的指定级别。"""
    from zhs.config import AppConfig
    from zhs.logger import setup_logging

    config = AppConfig()
    config.display.log_level = args.log_level
    setup_logging(config)
    return config


def _login_credentials(args: argparse.Namespace) -> tuple[str, str]:
    """密码只从环境变量或交互输入读取，不进参数列表（避免进程列表泄漏）。"""
    import getpass

    username = os.environ.get("ZHS_USERNAME", "").strip()
    password = os.environ.get("ZHS_PASSWORD", "")
    if not (username and password):
        if not sys.stdin.isatty():
            raise ValueError("没有账号密码：请设置 ZHS_USERNAME 与 ZHS_PASSWORD 环境变量")
        try:
            username = username or input("智慧树账号（手机号/学号）：").strip()
            password = password or getpass.getpass("智慧树密码：")
        except EOFError as exc:
            raise ValueError("没有账号密码：请设置 ZHS_USERNAME 与 ZHS_PASSWORD 环境变量") from exc
    if not username or not password:
        raise ValueError("账号或密码为空")
    return username, password


def do_login_password(args: argparse.Namespace) -> int:
    """用账号密码走 CAS 表单登录（异地登录可能要求手机验证码）。"""
    import httpx

    from zhs.config import AppConfig
    from zhs.utils.cookie import cookies_to_list

    config = AppConfig()
    username, password = _login_credentials(args)
    passport = config.urls.passport
    service = f"{config.urls.base}/login/gologin"
    login_url = f"{passport}/login?service={service}"

    with httpx.Client(timeout=30.0, follow_redirects=False,
                      headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}) as client:
        page = client.get(login_url)
        html = page.text
        hidden = dict(re.findall(r'<input type="hidden" name="(lt|execution)" value="([^"]*)"', html))
        if "lt" not in hidden:
            print("登录页没有找到 CAS 令牌，页面结构可能已变", file=sys.stderr)
            return 1
        form = {"username": username, "password": password, "_eventId": "submit", **hidden}
        resp = client.post(login_url, data=form)
        location = resp.headers.get("location", "")
        body = resp.text if resp.status_code == 200 else ""

        if "ticket=" in location:
            client.get(location, follow_redirects=True)
        elif "abnormalLogin" in body or "异常登录" in body:
            print("平台要求异常登录验证（手机验证码）：GitHub Actions 的境外 IP 基本必然触发，"
                  "无法无人值守完成。", file=sys.stderr)
            return 1
        elif "验证码" in body or "captcha" in body.lower():
            print("平台要求图形/短信验证码，无法自动完成。", file=sys.stderr)
            return 1
        else:
            print(f"登录未成功：HTTP {resp.status_code}，Location={location[:120] or '（空）'}",
                  file=sys.stderr)
            return 1

        rows = cookies_to_list(client.cookies)
        if not any(row["name"] in ("CASLOGC", "CASTGC", "jt-cas") for row in rows):
            print("登录后没有拿到 SSO Cookie，可能账号密码有误", file=sys.stderr)
            return 1
        write_cookie_rows(rows, args.cookies_file)
        print(json.dumps({"login": "ok", "method": "password", "cookies_file": str(args.cookies_file),
                          "cookie_count": len(rows)}, ensure_ascii=False, indent=2))
        return 0


def do_zhidao(args: argparse.Namespace) -> int:
    """知到共享课：按章节播放全部视频，包含视频内弹窗题作答。"""
    from zhs.session import ZhsSession
    from zhs.utils.cookie import list_to_cookies
    from zhs.zhidao.course import ZhidaoCourseManager
    from zhs.zhidao.video import ZhidaoVideoPlayer

    rac_id = parse_zhidao_url(args.course_url)
    session = ZhsSession(build_config(args))
    try:
        session.cookies = list_to_cookies(cookie_rows(args.cookies_file))
        manager = ZhidaoCourseManager(session)
        ctx = manager.get_context(rac_id)
        course = ctx.course
        videos = [video for lesson in
                  [v for chapter in ctx.chapters for v in chapter.video_lessons]
                  for video in [lesson] + list(lesson.video_small_lessons)]
        done = [v for v in videos if v.watch_state == 1]
        report = {"rac_id": rac_id,
                  "course_name": course.course_info.name if course.course_info else course.course_name,
                  "chapters": len(ctx.chapters), "videos": len(videos),
                  "finished": len(done),
                  "total_minutes": round(sum(v.video_sec for v in videos) / 60)}
        if args.dry_run:
            report["chapters_detail"] = [
                {"chapter": chapter.name,
                 "lessons": [{"lesson": lesson.name, "videos": len(lesson.video_small_lessons) or 1,
                              "finished": sum(1 for v in [lesson] + list(lesson.video_small_lessons)
                                              if v.watch_state == 1)}
                             for lesson in chapter.video_lessons]}
                for chapter in ctx.chapters]
            print(json.dumps(report, ensure_ascii=False, indent=2))
            return 0

        from zhs.exceptions import CaptchaRequired, TimeLimitExceeded

        player = ZhidaoVideoPlayer(session, speed=args.speed)
        # 逐个小视频播放，支持 --max-videos 分批，并把验证码当成可预期的外部闸门
        todo = []
        for chapter in ctx.chapters:
            for lesson in chapter.video_lessons:
                for small in ([lesson] if not lesson.video_small_lessons else lesson.video_small_lessons):
                    if small.watch_state != 1:
                        todo.append(small)
        limit = args.max_videos if args.max_videos > 0 else len(todo)
        report["planned"] = min(limit, len(todo))
        played = 0
        stopped = None
        captcha_hits = 0
        for small in todo[:limit]:
            attempt = 0
            while True:
                try:
                    player.play_video(rac_id, small.video_id, ctx)
                except CaptchaRequired:
                    attempt += 1
                    captcha_hits += 1
                    if args.captcha_wait_minutes <= 0 or attempt > args.captcha_retries:
                        stopped = "captcha_required"
                        break
                    print("\n[需要验证码] 请在浏览器打开这门课并通过验证码，"
                          f"程序将在 {args.captcha_wait_minutes} 分钟后重试 "
                          f"第 {attempt}/{args.captcha_retries} 次…", flush=True)
                    time.sleep(args.captcha_wait_minutes * 60)
                    continue
                except TimeLimitExceeded:
                    stopped = "time_limit"
                    break
                played += 1
                break
            if stopped:
                break
        report["captcha_hits"] = captcha_hits
        report["played"] = played
        if stopped:
            report["stopped_reason"] = stopped
            report["hint"] = ("平台要求验证码，无法自动通过。已完成的进度会保留；"
                              "建议降低速度（--speed 1）、缩小每批数量，隔一段时间再跑。")
        after = manager.get_context(rac_id, force=True)
        videos_after = [v for lesson in [x for c in after.chapters for x in c.video_lessons]
                        for v in [lesson] + list(lesson.video_small_lessons)]
        report["finished_after"] = sum(1 for v in videos_after if v.watch_state == 1)
        report["videos_after"] = len(videos_after)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        if report.get("stopped_reason"):
            return 0  # 平台侧闸门，非程序错误；进度已保留，下次继续
        return 0 if report["finished_after"] >= report["finished"] + report["planned"] else 2
    finally:
        session.close()


def do_courses(args: argparse.Namespace) -> int:
    """列出账号下的 AI 课程，方便挑一门来刷。"""
    from zhs.session import ZhsSession
    from zhs.utils.cookie import list_to_cookies

    from zhs_automation.api import ai_courses

    session = ZhsSession(build_config(args))
    try:
        session.cookies = list_to_cookies(cookie_rows(args.cookies_file))
        found = ai_courses(session)
        print(json.dumps({"count": len(found), "courses": found}, ensure_ascii=False, indent=2))
        return 0 if found else 1
    finally:
        session.close()


def do_login(args: argparse.Namespace) -> int:
    """扫码登录并把 Cookie 写到指定位置。"""
    from zhs.login import LoginManager
    from zhs.session import ZhsSession
    from zhs.utils.cookie import cookies_to_list

    config = build_config(args)
    qr_image = args.qr_image or args.cookies_file.parent / "login-qr.png"
    session = ZhsSession(config)
    try:
        manager = LoginManager(session, config)

        def qr_callback(img: bytes) -> None:
            qr_image.parent.mkdir(parents=True, exist_ok=True)
            qr_image.write_bytes(img)
            print(f"请用智慧树 App 扫码登录。二维码图片：{qr_image}", flush=True)
            try:
                from zhs.utils.display import show_qrcode_img

                show_qrcode_img(img)
            except Exception as exc:  # noqa: BLE001 - 终端渲染失败不影响扫码
                print(f"（终端无法显示二维码：{type(exc).__name__}，请打开上面的图片扫描）", flush=True)

        def on_scanned() -> None:
            print("已扫码，请在手机上点击确认。", flush=True)

        result = manager.login_with_qr(qr_callback, on_scanned=on_scanned, image_path=str(qr_image))
        if not result.success or result.cookies is None:
            print("登录失败：二维码过期或未在手机上确认", file=sys.stderr)
            return 1
        rows = cookies_to_list(result.cookies)
        write_cookie_rows(rows, args.cookies_file)
        print(json.dumps({"login": "ok", "cookies_file": str(args.cookies_file),
                          "cookie_count": len(rows)}, ensure_ascii=False, indent=2))
        return 0
    finally:
        session.close()


def execute(args: argparse.Namespace) -> int:
    if args.command == "zhidao":
        return do_zhidao(args)
    course = parse_course(args.course_url)
    if args.command == "plan":
        print(json.dumps({"course_id": str(course.course_id), "class_id": str(course.class_id),
                          "cookie_source": "environment" if os.environ.get("ZHS_COOKIES_B64") else str(args.cookies_file),
                          "network_requests": False}, ensure_ascii=False, indent=2))
        return 0
    if args.command == "login":
        return do_login_password(args) if args.password else do_login(args)
    if args.command == "courses":
        return do_courses(args)
    if args.command == "zhidao":
        return do_zhidao(args)

    from zhs.ai.video import AiVideoPlayer
    from zhs.session import ZhsSession
    from zhs.utils.cookie import list_to_cookies

    from zhs_automation.api import AiCourseApi

    config = build_config(args)
    cookies = cookie_rows(args.cookies_file)

    def open_session():
        session = ZhsSession(config)
        session.cookies = list_to_cookies(cookies)
        return session

    session = open_session()
    try:
        api = AiCourseApi(session)
        course_name, knowledge = api.course_info(course)
        pending = [row for row in knowledge if not row.complete]
        report = {"course_id": str(course.course_id), "class_id": str(course.class_id),
                  "course_name": course_name, "pending_before": len(pending),
                  "total_knowledge": len(knowledge)}
        if args.command == "status":
            print(json.dumps(report, ensure_ascii=False, indent=2))
            return 0
        selected = pending if args.max_knowledge == 0 else pending[:args.max_knowledge]
        report["selected"] = len(selected)
        report["workers"] = args.workers
        report["processed"] = process_batch(course, selected, open_session, args)
        _, after = api.course_info(course)
        report["pending_after"] = sum(not row.complete for row in after)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        if any(item["failed"] or item["unsupported"] for item in report["processed"]):
            return 2
        return 0
    finally:
        session.close()


def _configure_output() -> None:
    """管道/重定向时统一用 UTF-8，避免中文在 GBK 控制台里变成乱码。"""
    for stream in (sys.stdout, sys.stderr):
        encoding = (getattr(stream, "encoding", "") or "").lower()
        if not stream.isatty() and encoding.replace("-", "") != "utf8":
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except (AttributeError, ValueError):
                pass


def _auth_hint(exc: Exception) -> bool:
    response = getattr(exc, "response", None)
    return getattr(response, "status_code", None) in (401, 403)


def main(argv: list[str] | None = None) -> int:
    _configure_output()
    parser = argparse.ArgumentParser(description="智慧树 AI 课程自动学习（单课程、分批、逐项核验）")
    parser.add_argument("command", choices=("plan", "login", "courses", "status", "run", "zhidao"))
    parser.add_argument("--course-url", default=os.environ.get("ZHS_COURSE_URL") or DEFAULT_COURSE_URL)
    parser.add_argument("--cookies-file", type=Path, default=default_cookie_path())
    parser.add_argument("--qr-image", type=Path, default=None, help="扫码登录时二维码 PNG 的保存位置")
    parser.add_argument("--dry-run", action="store_true", help="zhidao 只列章节和视频，不播放")
    parser.add_argument("--max-videos", type=int, default=0,
                        help="zhidao 本次最多播放几个视频，0 = 全部")
    parser.add_argument("--captcha-wait-minutes", type=int, default=0,
                        help="zhidao 撞到验证码后等待多少分钟再重试，0 = 立即退出")
    parser.add_argument("--captcha-retries", type=int, default=3,
                        help="zhidao 验证码重试次数")
    parser.add_argument("--password", action="store_true",
                        help="login 使用账号密码（读 ZHS_USERNAME/ZHS_PASSWORD 环境变量或交互输入）")
    parser.add_argument("--max-knowledge", type=int, default=3, help="本次最多处理的知识点数量，0 表示全部")
    parser.add_argument("--retries", type=int, default=1, help="单个资源的尝试次数")
    parser.add_argument("--workers", type=int, default=4, help="并行处理的知识点数量（1 = 串行）")
    parser.add_argument("--speed", type=float, default=1.5)
    parser.add_argument("--log-level", default="WARNING",
                        choices=("DEBUG", "INFO", "WARNING", "ERROR"),
                        help="第三方库日志级别（输出到 stderr）")
    args = parser.parse_args(argv)
    if args.max_videos < 0 or args.captcha_wait_minutes < 0 or args.captcha_retries < 0:
        parser.error("--max-videos / --captcha-wait-minutes / --captcha-retries 不能为负")
    if args.max_knowledge < 0 or args.retries < 1 or not 0 < args.speed <= 2 or args.workers < 1:
        parser.error("--max-knowledge 不能为负；--retries 至少为 1；--speed 必须在 (0, 2] 之间；--workers 至少为 1")
    try:
        return execute(args)
    except (FileNotFoundError, ValueError) as exc:
        print(f"配置错误：{exc}", file=sys.stderr)
        return 2
    except Exception as exc:
        print(f"运行失败：{type(exc).__name__}: {exc}", file=sys.stderr)
        if _auth_hint(exc):
            print("登录态已失效（401/403）：请先运行 login 重新扫码登录。", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

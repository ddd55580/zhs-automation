import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from zhs_automation.api import AiCourseApi, KnowledgeNode, ResourceNode, _as_int, _as_str
from zhs_automation.cli import (
    Course,
    parse_zhidao_url,
    _auth_hint,
    cookie_rows,
    parse_course,
    study_knowledge,
    write_cookie_rows,
)


def resource(uid, kind, status=0, sync=1):
    return ResourceNode(uid=uid, name=f"资源 {uid}", type=kind[0], distribute_type=kind[1],
                        sync_type=sync, file_id=uid, url="", study_status=status, schedule=0)


class FakeManager:
    """按顺序返回预设的资源列表快照，模拟平台状态变化。"""

    def __init__(self, *snapshots):
        self.snapshots = list(snapshots)
        self.calls = []

    def list_resources(self, _course, _knowledge_id):
        if len(self.snapshots) > 1:
            return self.snapshots.pop(0)
        return self.snapshots[0]

    def complete_resource(self, *_args):
        self.calls.append(_args)


class FakePlayer:
    def __init__(self, fail_times=0):
        self.calls = []
        self.fail_times = fail_times

    def play_video(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        if self.fail_times:
            self.fail_times -= 1
            raise RuntimeError("播放中断")


KNOWLEDGE = SimpleNamespace(knowledge_id=3, name="知识点", progress=0)


class CourseTests(unittest.TestCase):
    def test_target_url_keeps_large_course_id_exact(self):
        course = parse_course("https://ai-smart-course-student-pro.zhihuishu.com/"
                              "singleCourse/knowledgeStudy/2095803302608044032/268619")
        self.assertEqual(course, Course(2095803302608044032, 268619))

    def test_rejects_wrong_host_and_extra_query(self):
        for url in (
            "https://example.com/singleCourse/knowledgeStudy/1/2",
            "https://ai-smart-course-student-pro.zhihuishu.com/singleCourse/knowledgeStudy/1/2?token=x",
        ):
            with self.assertRaises(ValueError):
                parse_course(url)

    def test_unknown_resource_is_never_marked_complete(self):
        unknown = resource(7, (9, 9))
        manager = FakeManager([unknown], [unknown])
        outcome = study_knowledge(manager, FakePlayer(), Course(1, 2), KNOWLEDGE, verify_delay=0)
        self.assertEqual(len(outcome["unsupported"]), 1)
        self.assertEqual(manager.calls, [])
        self.assertEqual(outcome["completed"], [])

    def test_video_requires_platform_confirmation(self):
        video = resource(8, (1, 3))
        manager = FakeManager([video], [video])
        player = FakePlayer()
        outcome = study_knowledge(manager, player, Course(1, 2), KNOWLEDGE, verify_delay=0)
        self.assertEqual(video.kind, "video")
        self.assertEqual(len(player.calls), 1)
        self.assertEqual(len(outcome["failed"]), 1)
        self.assertEqual(outcome["completed"], [])
        self.assertIn("hint", outcome["failed"][0])

    def test_completed_resource_is_recorded_when_platform_confirms(self):
        video = resource(8, (1, 3))
        done = resource(8, (1, 3), status=1)
        manager = FakeManager([video], [done])
        outcome = study_knowledge(manager, FakePlayer(), Course(1, 2), KNOWLEDGE, verify_delay=0)
        self.assertEqual(outcome["completed"][0]["id"], 8)
        self.assertEqual(outcome["failed"], [])

    def test_retry_recovers_from_transient_failure(self):
        video = resource(8, (1, 3))
        done = resource(8, (1, 3), status=1)
        manager = FakeManager([video], [done])  # 首次读取为未完成，重试后复查为已完成
        player = FakePlayer(fail_times=1)
        outcome = study_knowledge(manager, player, Course(1, 2), KNOWLEDGE, verify_delay=0, retries=2)
        self.assertEqual(len(player.calls), 2)
        self.assertEqual(len(outcome["completed"]), 1)
        self.assertEqual(outcome["failed"], [])

    def test_single_retry_still_reports_failure(self):
        video = resource(8, (1, 3))
        manager = FakeManager([video], [video])
        player = FakePlayer(fail_times=5)
        outcome = study_knowledge(manager, player, Course(1, 2), KNOWLEDGE, verify_delay=0, retries=2)
        self.assertEqual(len(player.calls), 2)
        self.assertEqual(len(outcome["failed"]), 1)
        self.assertIn("播放中断", outcome["failed"][0]["error"])

    def test_already_completed_and_optional_resources_are_skipped(self):
        finished = resource(1, (1, 3), status=1)
        optional = resource(2, (1, 3), sync=0)
        manager = FakeManager([finished, optional], [finished, optional])
        player = FakePlayer()
        outcome = study_knowledge(manager, player, Course(1, 2), KNOWLEDGE, verify_delay=0)
        self.assertEqual(player.calls, [])
        self.assertEqual(manager.calls, [])
        self.assertEqual(outcome, {"knowledge_id": 3, "name": "知识点", "completed": [],
                                   "failed": [], "unsupported": [], "references": 0})

    def test_external_reference_links_are_counted_not_failed(self):
        reference = resource(9, (2, 5), sync=0)
        manager = FakeManager([reference], [reference])
        outcome = study_knowledge(manager, FakePlayer(), Course(1, 2), KNOWLEDGE, verify_delay=0)
        self.assertEqual(outcome["references"], 1)
        self.assertEqual(outcome["unsupported"], [])
        self.assertEqual(outcome["failed"], [])


class PlatformHintTests(unittest.TestCase):
    def test_shared_course_url_points_to_zhidao_command(self):
        with self.assertRaises(ValueError) as ctx:
            parse_course("https://wisdom-mooc.zhihuishu.com/study/index"
                         "?recruitAndCourseId=4e5d5c58465d4859454a58595f4650475c")
        self.assertIn("zhidao", str(ctx.exception))


class UrlCleaningTests(unittest.TestCase):
    def test_pasted_yaml_junk_is_still_parsed(self):
        messy = ("  course_url:   description: "
                 "'https://wisdom-mooc.zhihuishu.com/study/index?recruitAndCourseId="
                 "4e5d5c58465d4859454a58595f4650475c'  ")
        # 模拟工作流那样只取第一个 http(s) 片段
        import re
        m = re.search(r"https?://[^ '\"]+", messy)
        self.assertIsNotNone(m)
        self.assertEqual(parse_zhidao_url(m.group(0)), "4e5d5c58465d4859454a58595f4650475c")

    def test_surrounding_quotes_are_ignored(self):
        self.assertEqual(parse_zhidao_url(" 'https://wisdom-mooc.zhihuishu.com/study/index"
                                          "?recruitAndCourseId=4e5d5c58465d4859454a58595f4650475c' "),
                         "4e5d5c58465d4859454a58595f4650475c")


class ZhidaoTests(unittest.TestCase):
    def test_shared_course_url_yields_rac_id(self):
        rac = parse_zhidao_url("https://wisdom-mooc.zhihuishu.com/study/index"
                               "?recruitAndCourseId=4e5d5c58465d4859454a58595f4650475c")
        self.assertEqual(rac, "4e5d5c58465d4859454a58595f4650475c")

    def test_rejects_ai_course_url_and_missing_param(self):
        for url in (
            "https://ai-smart-course-student-pro.zhihuishu.com/singleCourse/knowledgeStudy/1/2",
            "https://wisdom-mooc.zhihuishu.com/study/index",
            "https://wisdom-mooc.zhihuishu.com/study/index?recruitAndCourseId=not-hex!",
        ):
            with self.assertRaises(ValueError):
                parse_zhidao_url(url)


class EnvFallbackTests(unittest.TestCase):
    def test_empty_course_url_env_falls_back_to_default(self):
        import os
        from zhs_automation.cli import DEFAULT_COURSE_URL, main

        old = os.environ.get("ZHS_COURSE_URL")
        os.environ["ZHS_COURSE_URL"] = ""
        try:
            # plan 不联网，只用来看参数解析是否回退到默认课程
            self.assertEqual(main(["plan"]), 0)
        finally:
            if old is None:
                os.environ.pop("ZHS_COURSE_URL", None)
            else:
                os.environ["ZHS_COURSE_URL"] = old


class CookieTests(unittest.TestCase):
    def test_round_trip_through_file(self):
        rows = [{"name": "a", "value": "b", "domain": ".zhihuishu.com", "path": "/"}]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "nested" / "cookies.json"
            write_cookie_rows(rows, path)
            self.assertEqual(cookie_rows(path), rows)
            self.assertEqual(json.loads(path.read_text(encoding="utf-8")), rows)

    def test_missing_file_is_reported_as_configuration_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(FileNotFoundError):
                cookie_rows(Path(tmp) / "absent.json")


class RawPayloadTests(unittest.TestCase):
    def test_null_and_missing_fields_do_not_crash(self):
        api = object.__new__(AiCourseApi)

        def fake_query(_path, _payload):
            return {"data": {"resourceList": [
                {"resourcesDetail": {"resourcesUid": "2095803330365947904", "resourcesName": "1.ppt",
                                     "resourcesType": 1, "resourcesDistributeType": 4,
                                     "resourcesSyncType": 1, "resourcesFileId": "1291297125",
                                     "resourcesUrl": None, "resourcesDesc": None},
                 "studyStatus": 0, "schedule": 0},
                {"resourcesDetail": {"resourcesUid": 7, "resourcesName": None,
                                     "resourcesType": 2, "resourcesDistributeType": 1,
                                     "resourcesSyncType": 1, "resourcesFileId": "",
                                     "resourcesUrl": None},
                 "studyStatus": 1},
            ]}}

        api._query = fake_query
        nodes = api.list_resources(Course(1, 2), 3)
        self.assertEqual(nodes[0].uid, 2095803330365947904)
        self.assertEqual(nodes[0].kind, "ppt")
        self.assertEqual(nodes[0].url, "")
        self.assertEqual(nodes[1].name, "")
        self.assertEqual(nodes[1].kind, "text")
        self.assertEqual(nodes[1].study_status, 1)

    def test_mixed_id_types_are_coerced(self):
        self.assertEqual(_as_int("2095803302608044032"), 2095803302608044032)
        self.assertEqual(_as_int(""), 0)
        self.assertEqual(_as_int(None), 0)
        self.assertEqual(_as_int("abc"), 0)
        self.assertEqual(_as_str(None), "")


class ProgressTests(unittest.TestCase):
    def test_platform_marks_completion_at_100(self):
        self.assertTrue(KnowledgeNode(1, "完成", 100).complete)
        self.assertFalse(KnowledgeNode(2, "未完成", 99).complete)
        self.assertFalse(KnowledgeNode(3, "未开始", 0).complete)


class AuthHintTests(unittest.TestCase):
    def test_401_and_403_are_flagged_as_login_problems(self):
        for code in (401, 403):
            exc = RuntimeError("boom")
            exc.response = SimpleNamespace(status_code=code)
            self.assertTrue(_auth_hint(exc))

    def test_other_failures_are_not_reported_as_login_problems(self):
        self.assertFalse(_auth_hint(RuntimeError("boom")))
        exc = RuntimeError("boom")
        exc.response = SimpleNamespace(status_code=500)
        self.assertFalse(_auth_hint(exc))


if __name__ == "__main__":
    unittest.main()

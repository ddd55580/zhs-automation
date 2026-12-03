"""Tolerant read/write layer for the Zhihuishu AI course gateway.

The pinned `zhs` release validates a knowledge-point resource with a strict
pydantic model whose `resourcesUrl` field rejects `null`.  This course returns
`resourcesUrl: null` for its 103 text resources, so that model cannot even list
them.  Everything here parses the raw gateway payload instead and only keeps the
fields the runner actually needs.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

# 资源类型/分发类型的组合 → 处理方式（与 zhs/ai/course.py 的判断保持一致）
VIDEO_KINDS = {(1, 3), (2, 2)}
TEXT_KINDS = {(2, 1)}
PPT_KINDS = {(1, 4)}
REFERENCE_KINDS = {(2, 5)}  # 外部参考资料链接，平台标为选学

# 平台用 studyProgress 的整数百分比表示进度；实测「已完成」是 100 而不是 101。
COMPLETE_PROGRESS = 100


@dataclass(frozen=True)
class KnowledgeNode:
    knowledge_id: int
    name: str
    progress: int

    @property
    def complete(self) -> bool:
        return self.progress >= COMPLETE_PROGRESS


@dataclass(frozen=True)
class ResourceNode:
    uid: int
    name: str
    type: int
    distribute_type: int
    sync_type: int
    file_id: int
    url: str
    study_status: int
    schedule: int

    @property
    def kind(self) -> str:
        pair = (self.type, self.distribute_type)
        if pair in VIDEO_KINDS:
            return "video"
        if pair in TEXT_KINDS:
            return "text"
        if pair in PPT_KINDS:
            return "ppt"
        if pair in REFERENCE_KINDS:
            return "reference"
        return "unsupported"

    @property
    def required(self) -> bool:
        return self.sync_type == 1

    def label(self) -> dict:
        return {"id": self.uid, "name": self.name, "kind": self.kind,
                "type": self.type, "distribute_type": self.distribute_type}


def _as_int(value: Any, default: int = 0) -> int:
    """网关把 id 混用成 int/str/"" 。"""
    if value is None or value == "":
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _as_str(value: Any) -> str:
    return value if isinstance(value, str) else ""


class AiCourseApi:
    """AI 课程网关的读写封装（ai_key 加密通道）。"""

    def __init__(self, session) -> None:
        self._session = session

    def _query(self, path: str, payload: dict[str, Any], *, attempts: int = 3) -> dict[str, Any]:
        """网关偶发 429/5xx，短暂退避后重试；其他错误直接抛出。"""
        url = f"{self._session.urls.ai}{path}"
        delay = 2.0
        for attempt in range(1, attempts + 1):
            try:
                return self._session.zhidao_query(
                    url, payload, key=self._session.crypto.key_bytes("ai_key"), ok_code=200, content_type="json"
                )
            except Exception as exc:  # noqa: BLE001 - 只对可重试状态码退避
                status = getattr(getattr(exc, "response", None), "status_code", None)
                if attempt == attempts or status not in (429, 500, 502, 503, 504):
                    raise
                time.sleep(delay)
                delay *= 2
        raise AssertionError("unreachable")

    def course_info(self, course) -> tuple[str, list[KnowledgeNode]]:
        """返回 (课程名, 知识点列表)。"""
        data = self._query("/run/gateway/t/stu/knowledge-study/course-basic",
                           {"courseId": course.course_id, "classId": course.class_id})["data"]
        nodes: list[KnowledgeNode] = []
        for theme in data.get("cakeThemeList") or []:
            for knowledge in theme.get("knowledgeList") or []:
                nodes.append(KnowledgeNode(
                    knowledge_id=_as_int(knowledge.get("knowledgeId")),
                    name=_as_str(knowledge.get("knowledgeName")),
                    progress=_as_int(knowledge.get("studyProgress")),
                ))
        return _as_str(data.get("courseName")), nodes

    def list_resources(self, course, knowledge_id: int) -> list[ResourceNode]:
        data = self._query("/run/gateway/t/stu/resources/list-knowledge-resource",
                           {"courseId": course.course_id, "classId": course.class_id,
                            "knowledgeId": knowledge_id})["data"]
        nodes: list[ResourceNode] = []
        for item in data.get("resourceList") or []:
            detail = item.get("resourcesDetail") or {}
            nodes.append(ResourceNode(
                uid=_as_int(detail.get("resourcesUid")),
                name=_as_str(detail.get("resourcesName")),
                type=_as_int(detail.get("resourcesType")),
                distribute_type=_as_int(detail.get("resourcesDistributeType")),
                sync_type=_as_int(detail.get("resourcesSyncType")),
                file_id=_as_int(detail.get("resourcesFileId")),
                url=_as_str(detail.get("resourcesUrl")),
                study_status=_as_int(item.get("studyStatus")),
                schedule=_as_int(item.get("schedule")),
            ))
        return nodes

    def complete_resource(self, course, knowledge_id: int, uid: int) -> None:
        self._query("/run/gateway/t/stu/studyRecord/completed",
                    {"courseId": course.course_id, "classId": course.class_id,
                     "knowledgeId": knowledge_id, "resourcesUid": uid, "watchUId": 1})


def ai_courses(session) -> list[dict]:
    """列出账号下的 AI 课程（供选择课程用），字段名容错。"""
    url = f"{session.urls.base}/gateway/t/v1/student/queryStudentAICourseList"
    result = session.zhidao_query(url, {"status": 3}, key=session.crypto.key_bytes("home_key"), ok_code=0)
    rows = result.get("rt") or []
    courses = []
    for item in rows if isinstance(rows, list) else []:
        course_id = _as_int(item.get("courseId") or item.get("scMapUid") or item.get("mapUid"))
        class_id = _as_int(item.get("classId") or item.get("recruitId"))
        name = _as_str(item.get("courseName") or item.get("mapName") or item.get("name"))
        if course_id and class_id:
            courses.append({"course_id": course_id, "class_id": class_id, "name": name,
                            "url": "https://ai-smart-course-student-pro.zhihuishu.com"
                                   f"/singleCourse/knowledgeStudy/{course_id}/{class_id}",
                            "keys": sorted(item.keys())})
    return courses

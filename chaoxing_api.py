#!/usr/bin/env python3
"""
超星学习通 API 客户端
支持: 课程列表、作业查询、批量互评
"""

import argparse
import io
import json
import os
import sys
import warnings
import re
from html import escape, unescape
from pathlib import Path
from typing import Optional
from urllib.parse import parse_qs, urljoin, urlsplit

# Windows GBK 编码兼容
if sys.platform == "win32":
    try:
        if hasattr(sys.stdout, 'buffer') and sys.stdout.encoding != 'utf-8':
            sys.stdout.reconfigure(encoding='utf-8', errors='replace')
        if hasattr(sys.stderr, 'buffer') and sys.stderr.encoding != 'utf-8':
            sys.stderr.reconfigure(encoding='utf-8', errors='replace')
    except Exception:
        pass

warnings.filterwarnings("ignore", message="urllib3 .* doesn't match a supported version!", category=Warning)

import requests


CONFIG_PATH = Path(__file__).resolve().parent / "config.json"
CONFIG_EXAMPLE_PATH = Path(__file__).resolve().parent / "config.example.json"
SECRET_DIR = Path(os.environ.get("CHAOXING_SECRET_DIR", Path.home() / ".secrets"))
CHAOXING_BASE_URL = "https://mooc1-1.chaoxing.com"
CHAOXING_API_URL = "https://mooc1-api.chaoxing.com"


def _read_secret(name: str) -> str:
    path = SECRET_DIR / name
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def load_config() -> dict:
    """凭据优先级：环境变量 > ~/.secrets/chaoxing.{user,pass} > 同目录 config.json。"""
    phone = os.environ.get("CHAOXING_PHONE") or _read_secret("chaoxing.user")
    password = os.environ.get("CHAOXING_PASSWORD") or _read_secret("chaoxing.pass")
    if phone and password:
        return {"chaoxing": {"phone": phone, "password": password}}
    if CONFIG_PATH.exists():
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    print(f"❌ 未找到学习通凭据", file=sys.stderr)
    print(f"   写入 {SECRET_DIR}/chaoxing.user 和 chaoxing.pass（chmod 600），", file=sys.stderr)
    print(f"   或设置 CHAOXING_PHONE / CHAOXING_PASSWORD，", file=sys.stderr)
    print(f"   或复制 {CONFIG_EXAMPLE_PATH.name} 为 {CONFIG_PATH.name} 并填入账号", file=sys.stderr)
    sys.exit(2)


class ChaoxingApi:
    """超星学习通 API 客户端"""

    def __init__(self, config: Optional[dict] = None):
        self.config = config or load_config()
        self.chaoxing_config = self.config.get("chaoxing", {})
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": (
                "Mozilla/5.0 (Linux; Android 12; Pixel 6) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/120.0.0.0 Mobile Safari/537.36"
            ),
        })
        self._logged_in = False

    def _ensure_login(self):
        """确保已登录学习通（使用移动端免验证码接口）"""
        if self._logged_in:
            return

        phone = self.chaoxing_config.get("phone", "")
        password = self.chaoxing_config.get("password", "")

        if not phone or not password:
            print(f"❌ 未配置学习通账号，请编辑 {CONFIG_PATH.name} 填写 chaoxing.phone 和 chaoxing.password", file=sys.stderr)
            sys.exit(1)

        # 学习通移动端登录接口（免验证码）
        login_url = "https://passport2-api.chaoxing.com/v11/loginregister"
        resp = self.session.get(login_url, params={
            "uname": phone,
            "code": password,
            "cx_xxt_passport": "json",
            "loginType": "1",
            "roleSelect": "true",
        })

        if resp.status_code != 200:
            print("❌ 学习通登录请求失败，请检查网络", file=sys.stderr)
            sys.exit(1)

        try:
            result = resp.json()
        except Exception:
            print("❌ 学习通登录响应解析失败", file=sys.stderr)
            sys.exit(1)

        if not result.get("status"):
            mes = result.get("mes", "未知错误")
            print(f"❌ 学习通登录失败: {mes}", file=sys.stderr)
            sys.exit(1)

        # 登录成功后访问 SSO 回调页面，确保 Cookie 完整
        sso_url = result.get("url", "")
        if sso_url:
            self.session.get(sso_url, allow_redirects=True)

        self._logged_in = True

    # ── 课程列表 ──────────────────────────────────────

    def get_courses(self) -> list:
        """获取当前学期课程列表"""
        self._ensure_login()
        try:
            resp = self.session.get(
                f"{CHAOXING_API_URL}/mycourse/backclazzdata",
                params={"courseType": 1, "courseFid": 0},
            )
            data = resp.json()
        except Exception:
            return [{"note": "学习通课程接口暂不可用"}]

        courses = []
        channel_list = data.get("channelList", [])
        for ch in channel_list:
            content = ch.get("content", {})
            course_data = content.get("course", {}).get("data", [])
            if not course_data:
                continue
            info = course_data[0]
            courses.append({
                "id": info.get("id", ""),
                "name": info.get("name", ""),
                "teacher": info.get("teacherfactor", ""),
                "class_id": ch.get("key", ""),
                "school": info.get("schools", ""),
                "cpi": ch.get("cpi", ""),
                "class_name": content.get("name", ""),
                "student_count": content.get("studentcount", 0),
                "is_start": content.get("isstart", False),
            })
        return courses

    def format_courses(self, courses: list) -> str:
        """格式化课程列表输出"""
        if not courses:
            return "📭 暂无学习通课程"

        if len(courses) == 1 and "note" in courses[0]:
            return f"⚠️ {courses[0]['note']}"

        lines = [f"📚 学习通课程（共 {len(courses)} 门）："]
        for c in courses:
            status = "🟢" if c.get("is_start") else "⚪"
            lines.append(
                f"  {status} {c['name']} | {c['teacher']} | {c['school']} | ID: {c['id']}"
            )
        return "\n".join(lines)

    # ── 作业查询 ──────────────────────────────────────

    def _parse_work_page(self, course_id, class_id, cpi, page=1):
        """获取并解析单页作业 HTML"""
        import re
        resp = self.session.get(
            f"{CHAOXING_API_URL}/mooc-ans/work/task-list",
            params={
                "courseId": course_id,
                "classId": class_id,
                "cpi": cpi,
                "pageNum": str(page),
            },
        )
        html = resp.text

        total_page = 1
        tp_match = re.search(r'id="totalPage"[^>]*value="(\d+)"', html)
        if tp_match:
            total_page = int(tp_match.group(1))

        works = []
        for li in re.finditer(
            r'<li\s[^>]*?data="([^"]*?)"\s*data1="([^"]*?)"[^>]*?>(.*?)</li>',
            html, re.DOTALL,
        ):
            data_url = li.group(1)
            data1 = li.group(2)
            content = li.group(3)

            name_match = re.search(r"<p>\s*(.*?)\s*</p>", content, re.DOTALL)
            name = name_match.group(1).strip() if name_match else ""

            spans = re.findall(r"<span[^>]*>(.*?)</span>", content, re.DOTALL)
            status = unescape(spans[0].strip()) if spans else ""
            remaining = spans[1].strip() if len(spans) > 1 else ""

            img_match = re.search(r"task-(\w+?)(?:-gray)?\.png", content)
            work_type = img_match.group(1) if img_match else ""
            is_done = "-gray" in content

            # unescape HTML entities in data URL
            detail_url = data_url.replace("&amp;", "&")

            works.append({
                "name": unescape(name),
                "status": status,
                "remaining": remaining,
                "type_name": {"work": "作业", "eval": "互评"}.get(work_type, work_type),
                "is_done": is_done,
                "taskref_id": data1,
                "detail_url": detail_url,
            })

        return works, total_page

    def get_tasks(self, course_name: str = "", course_keys=None) -> list:
        """
        获取作业列表（通过 work/task-list 页面解析）

        Args:
            course_name: 课程名称筛选
        """
        self._ensure_login()
        all_tasks = []

        try:
            courses_resp = self.session.get(
                f"{CHAOXING_API_URL}/mycourse/backclazzdata",
                params={"courseType": 1, "courseFid": 0},
            )
            courses_data = courses_resp.json()
        except Exception:
            return [{"note": "学习通课程接口暂不可用"}]

        for ch in courses_data.get("channelList", []):
            content = ch.get("content", {})
            course_data = content.get("course", {}).get("data", [])
            if not course_data:
                continue
            info = course_data[0]
            c_name = info.get("name", "")
            c_id = info.get("id", "")
            class_id = ch.get("key", "")
            cpi = ch.get("cpi", "")
            if course_keys is not None and (str(c_id), str(class_id)) not in course_keys:
                continue

            if course_name and course_name not in c_name:
                continue
            if not cpi:
                continue

            page = 1
            while True:
                try:
                    works, total_page = self._parse_work_page(c_id, class_id, cpi, page)
                except Exception:
                    break

                for w in works:
                    w["course"] = c_name
                    all_tasks.append(w)

                if page >= total_page:
                    break
                page += 1

        return all_tasks

    def format_tasks(self, tasks: list) -> str:
        """格式化作业输出"""
        if not tasks:
            return "✅ 暂无学习通作业"

        if len(tasks) == 1 and "note" in tasks[0]:
            return f"⚠️ {tasks[0]['note']}"

        # 分类：未交 > 待互评 > 其他（互斥分类）
        urgent = [t for t in tasks if t["status"] == "未交"]
        peer = [t for t in tasks if t["status"] == "待互评"]
        done = [t for t in tasks if t["status"] not in ("未交", "待互评")]

        lines = [f"📝 学习通作业（共 {len(tasks)} 项）："]
        if urgent:
            lines.append(f"\n  🔴 未交 ({len(urgent)}项)：")
            for t in urgent:
                lines.append(f"     [{t['type_name']}] {t['course']} - {t['name']}")
                if t["remaining"]:
                    lines.append(f"     ⏰ {t['remaining']}")
        if peer:
            lines.append(f"\n  🟡 待互评 ({len(peer)}项)：")
            for t in peer:
                lines.append(f"     [{t['type_name']}] {t['course']} - {t['name']}")
        if done:
            lines.append(f"\n  ✅ 已完成/待批阅 ({len(done)}项)")

        return "\n".join(lines)

    def work_page(self, link, base=CHAOXING_API_URL):
        from bs4 import BeautifulSoup

        url = urljoin(base, link)
        target = urlsplit(url)
        if target.scheme != "https" or target.netloc not in {
            "mooc1-api.chaoxing.com", "mooc1-1.chaoxing.com"
        }:
            raise ValueError("作业页面地址不受支持")
        response = self.session.get(url, timeout=20)
        response.raise_for_status()
        return response.url, BeautifulSoup(response.content, "html.parser", from_encoding="utf-8")

    def work_overview(self, task):
        url, page = self.work_page(task["detail_url"])
        button = page.select_one('input[onclick="jump()"]')
        action = button.get("value", "") if button else ""
        return url, page, action

    def work_questions(self, url, page):
        link = re.search(r"""['"](/work/phone/doHomeWork\?[^'"]+)['"]""", page.decode())
        if not link:
            raise ValueError("找不到答题入口")
        return self.work_page("/mooc-ans" + unescape(link[1]), url)

    def submit_work(self, url, page, answer):
        form = page.select_one("form#submitTest")
        editors = page.select("#submitTest #answerEditor[name]")
        kind = page.select_one("#questionDataType")
        if not form or len(editors) != 1 or not kind or kind.get("value") != "7":
            raise ValueError("当前仅支持单道简答题")
        editor = editors[0]
        question_id = form.select_one('input[name="questionId"]')
        if not question_id or editor["name"] != "answer" + question_id.get("value", ""):
            raise ValueError("答题表单与题目不匹配")
        add_times = page.select_one("#addTimes")
        limit = page.select_one("#limitWorkSubmitTimes")
        if not add_times or not limit:
            raise ValueError("无法确认提交校验状态")
        if int(add_times.get("value") or 0) > int(limit.get("value") or 100):
            raise ValueError("该作业需要在学习通页面完成验证码校验")
        minimum = page.select_one("#minimumWords")
        if minimum and len(answer.strip()) < int(minimum.get("value") or 0):
            raise ValueError("答案字数低于题目要求")
        content = "<p>" + "</p><p>".join(escape(line) or "<br>" for line in answer.splitlines()) + "</p>"
        if not answer.strip() or len(content.encode("utf-16-le")) // 2 > 20000:
            raise ValueError("答案为空或超出作业页面长度限制")
        fields = []
        for field in form.select('input[type="hidden"][name]:not([disabled])'):
            name = field["name"]
            value = field.get("value", "")
            if field is editor:
                value = content
            elif name == "tempSave":
                value = "false"
            fields.append((name, value))
        if not {"tempSave", "enc", "workRelationId", editor["name"]} <= {k for k, _ in fields}:
            raise ValueError("答题表单缺少提交字段")
        origin = urlsplit(url)
        if origin.scheme != "https" or origin.netloc not in {
            "mooc1-api.chaoxing.com", "mooc1-1.chaoxing.com"
        } or origin.path != "/mooc-ans/work/phone/doHomeWork":
            raise ValueError("作业提交地址不受支持")
        endpoint = urljoin(url, "/mooc-ans/work/phone/doNormalHomeWorkSubmit")
        try:
            response = self.session.post(
                endpoint, params={"tempSave": "false"}, data=fields,
                headers={"Referer": url, "X-Requested-With": "XMLHttpRequest"},
                timeout=20, allow_redirects=False,
            )
            response.raise_for_status()
            result = response.json()
        except (requests.RequestException, ValueError):
            raise ValueError("提交结果未确认，请先查询作业状态再决定是否重试") from None
        if not isinstance(result, dict) or result.get("status") not in (True, False):
            raise ValueError("提交回执格式异常，请先查询作业状态")
        if not result["status"]:
            raise ValueError(result.get("msg") or "学习通拒绝提交")
        if result.get("stuStatus") in (5, "5"):
            raise ValueError("学习通返回继续答题状态，请查看作业详情")

    # ── 批量互评 ──────────────────────────────────────

    # 默认评语库
    DEFAULT_COMMENTS = [
        "写得很好，答案完整，步骤清晰。",
        "回答正确，思路清晰，继续加油。",
        "答案准确，表达清楚，很好。",
        "思路正确，解答规范。",
        "完成得很好，答案无误。",
    ]

    def _get_eval_students(self, eval_list_url: str) -> list:
        """从互评列表页获取待批阅学生列表"""
        import re
        resp = self.session.get(eval_list_url)
        html = resp.text

        students = []
        for a in re.finditer(
            r'<a[^>]*onclick="goEval\(this\);"[^>]*data="([^"]*)"[^>]*>',
            html,
        ):
            path = a.group(1).replace("&amp;", "&")
            url = f"{CHAOXING_API_URL}{path}" if path.startswith("/") else path
            students.append({"eval_url": url})

        # Extract student names from <p class="Ptit">NAME<span>... pattern
        names = re.findall(r'<p[^>]*>([^<\s][^<]*)', html)
        for i, s in enumerate(students):
            if i < len(names):
                s["name"] = names[i].strip()

        return students

    def _get_eval_form_data(self, eval_url: str) -> dict:
        """从批阅页面提取表单数据和时间范围"""
        import re
        resp = self.session.get(eval_url)
        html = resp.text

        # extract hidden inputs
        data = {}
        for m in re.finditer(
            r'<input[^>]*id="([^"]*)"[^>]*value="([^"]*)"',
            html,
        ):
            key = m.group(1)
            val = m.group(2)
            if key in ("courseId", "classId", "workAnswerId", "evaluationId",
                        "index", "recordId"):
                data[key] = val

        # 提取互评时间范围 (格式: MM-DD HH:MM 至 MM-DD HH:MM)
        time_match = re.search(
            r'(\d{2}-\d{2}\s+\d{2}:\d{2})\s*至\s*(\d{2}-\d{2}\s+\d{2}:\d{2})',
            html,
        )
        if time_match:
            data["eval_time_range"] = f"{time_match.group(1)} ~ {time_match.group(2)}"
        elif "不在互评时间内" in html:
            data["eval_time_range"] = "已截止"

        return data

    def _submit_evaluation(self, form_data: dict, score: int,
                           comment: str = "") -> dict:
        """提交一份互评"""
        record_id = form_data.get("recordId", "")
        post_data = {
            "courseId": form_data.get("courseId", ""),
            "classId": form_data.get("classId", ""),
            "workAnswerId": form_data.get("workAnswerId", ""),
            "evaluationId": form_data.get("evaluationId", ""),
            "index": form_data.get("index", "0"),
            "recordId": record_id,
            f"score{record_id}": str(score),
            f"comment{record_id}": comment,
            "tempSave": "false",
            "editorValue": f"<p>{comment}</p>" if comment else "",
        }

        resp = self.session.post(
            f"{CHAOXING_API_URL}/mooc-ans/work/phone/evalMark-submit",
            data=post_data,
            headers={
                "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
                "X-Requested-With": "XMLHttpRequest",
                "Accept": "application/json, text/javascript, */*; q=0.01",
            },
        )
        try:
            return resp.json()
        except Exception:
            return {"status": False, "mes": resp.text}

    def batch_review(self, course_name: str = "", score: int = None,
                     comment: str = "", dry_run: bool = False) -> list:
        """
        批量互评

        Args:
            course_name: 按课程名筛选
            score: 评分（不指定则随机 85-95）
            comment: 评语（不指定则随机使用默认评语）
            dry_run: 仅列出待互评项目，不实际提交
        """
        import random
        self._ensure_login()

        # 获取所有待互评任务
        tasks = self.get_tasks(course_name=course_name)
        peer_tasks = [t for t in tasks if t["status"] == "待互评"]

        if not peer_tasks:
            return [{"note": "没有待互评的作业"}]

        if dry_run:
            return peer_tasks

        results = []
        total_students = 0
        success_count = 0
        failed = []

        for task in peer_tasks:
            detail_url = task.get("detail_url", "")
            if not detail_url:
                continue

            course = task["course"]
            task_name = task["name"]
            print(f"\n📝 {course} - {task_name}")

            try:
                students = self._get_eval_students(detail_url)
            except Exception as e:
                print(f"  ⚠️ 获取学生列表失败: {e}")
                failed.append({"task": task_name, "error": str(e)})
                continue

            if not students:
                print("  (无待批阅学生)")
                continue

            # 尝试获取互评时间范围
            time_range = ""
            if students:
                try:
                    form_data = self._get_eval_form_data(students[0]["eval_url"])
                    time_range = form_data.get("eval_time_range", "")
                except Exception:
                    pass
            if time_range:
                print(f"  ⏰ 互评时间: {time_range}")

            for stu in students:
                stu_name = stu.get("name", "未知")
                total_students += 1

                # 评分
                s = score if score is not None else 100

                # 评语
                if comment:
                    c = comment
                else:
                    c = random.choice(self.DEFAULT_COMMENTS)

                print(f"  ➤ {stu_name} → {s}分 ", end="", flush=True)

                try:
                    form_data = self._get_eval_form_data(stu["eval_url"])
                except Exception as e:
                    print(f"❌ 获取表单失败: {e}")
                    failed.append({"student": stu_name, "task": task_name, "error": str(e)})
                    continue

                try:
                    resp = self._submit_evaluation(form_data, s, c)
                except Exception as e:
                    print(f"❌ 提交失败: {e}")
                    failed.append({"student": stu_name, "task": task_name, "error": str(e)})
                    continue

                if resp.get("status"):
                    success_count += 1
                    print("✅")
                else:
                    err_msg = resp.get("mes") or resp.get("msg") or str(resp)
                    print(f"❌ {err_msg}")
                    failed.append({"student": stu_name, "task": task_name, "error": err_msg})

        return [{
            "total_tasks": len(peer_tasks),
            "total_students": total_students,
            "success": success_count,
            "failed": failed,
        }]

    @staticmethod
    def format_batch_result(result: list) -> str:
        """格式化批量互评结果"""
        if not result:
            return "✅ 没有待互评的作业"

        if len(result) == 1 and "note" in result[0]:
            return f"⚠️ {result[0]['note']}"

        # dry_run 模式 - 列出待互评项目
        if isinstance(result[0], dict) and "detail_url" in result[0]:
            lines = [f"📋 待互评项目（共 {len(result)} 项）："]
            for t in result:
                lines.append(f"  🟡 [{t['type_name']}] {t['course']} - {t['name']}")
            return "\n".join(lines)

        r = result[0]
        lines = [
            f"🎉 批量互评完成！",
            f"  作业数: {r['total_tasks']}",
            f"  批阅学生: {r['total_students']}",
            f"  成功: {r['success']}",
            f"  失败: {len(r['failed'])}",
        ]
        if r["failed"]:
            lines.append("\n  失败详情：")
            for f in r["failed"]:
                lines.append(f"    - {f.get('student', '?')} | {f.get('task', '?')} | {f.get('error', '?')}")
        return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description="超星学习通 API")
    subparsers = parser.add_subparsers(dest="command", help="可用命令")

    # 课程列表
    courses_parser = subparsers.add_parser("courses", help="本学期课程列表")
    courses_parser.add_argument("--all-terms", action="store_true", help="显示所有学期")

    # 作业查询
    tasks_parser = subparsers.add_parser("tasks", help="未完成作业")
    tasks_parser.add_argument("--course", type=str, default="", help="按课程名筛选")
    tasks_parser.add_argument("--all-terms", action="store_true", help="查询所有学期")
    tasks_parser.add_argument("--status", choices=("pending", "completed", "continue"),
                              help="仅显示待交、已完成或可继续答题的作业")
    for command, help_text in (
        ("agenda", "汇总本学期作业、课堂活动和考试"),
        ("activities", "查询课堂活动"),
        ("exams", "查询考试列表"),
        ("materials", "查看课程资料首页"),
        ("chapters", "查看课程章节目录"),
    ):
        course_parser = subparsers.add_parser(command, help=help_text)
        course_parser.add_argument("--course", default="", help="按课程名称筛选")
        if command == "agenda":
            course_parser.add_argument("--days", type=int, help="仅显示未来指定天数内到期的项目")
    for command, help_text in (
        ("work-detail", "查看作业详情"),
        ("work-report", "查看作业批阅结果"),
        ("work-submit", "预览或提交单道简答题"),
    ):
        work_parser = subparsers.add_parser(command, help=help_text)
        work_parser.add_argument("--course", default="", help="按课程名筛选")
        work_parser.add_argument("--name", required=command != "work-report", help="完整作业名称")
        if command == "work-submit":
            work_parser.add_argument("--answer-file", required=True, type=Path, help="UTF-8 文本答案")
            work_parser.add_argument("--submit", action="store_true", help="预览后交互确认提交")

    # 批量互评
    eval_parser = subparsers.add_parser("batch-review", help="批量互评")
    eval_parser.add_argument("--course", type=str, default="", help="按课程名筛选")
    eval_parser.add_argument("--score", type=int, default=None, help="评分 (0-100)，不指定则随机 85-95")
    eval_parser.add_argument("--comment", type=str, default="", help="评语，不指定则随机")
    eval_parser.add_argument("--dry-run", action="store_true", help="仅列出不实际提交")

    args = parser.parse_args()
    if args.command == "agenda" and args.days is not None and not 1 <= args.days <= 365:
        parser.error("--days 须为 1 到 365 之间的整数")

    if not args.command:
        parser.print_help()
        return

    api = ChaoxingApi()

    if args.command in ("agenda", "activities", "exams", "materials", "chapters") or (
        args.command in ("courses", "tasks") and not args.all_terms
    ):
        try:
            from chaoxing_space import CourseSpace

            space = CourseSpace(api)
            term, current = space.current_courses()
            print(term)
            if args.command == "courses":
                for course in current:
                    print(course["label"])
                return
            if args.command != "tasks":
                run_space_command(api, space, current, args)
                return
            course_keys = {course["key"] for course in current}
        except (ImportError, ValueError, requests.RequestException):
            raise SystemExit("无法读取本学期课程，请检查学习通登录、网络及 beautifulsoup4 依赖") from None
    else:
        course_keys = None

    if args.command == "courses":
        courses = api.get_courses()
        print(api.format_courses(courses))

    elif args.command == "tasks":
        tasks = api.get_tasks(course_name=args.course, course_keys=course_keys)
        if not args.status or any("note" in task for task in tasks):
            print(api.format_tasks(tasks))
        else:
            statuses = {"已完成"} if args.status == "completed" else {"未交", "待重做"}
            found = False
            for task in tasks:
                if task["type_name"] != "作业" or task["status"] not in statuses:
                    continue
                if args.status == "continue" and api.work_overview(task)[2] != "继续答题":
                    continue
                print(f"{task['course']} | {task['name']} | {task['status']} | {task['remaining']}")
                found = True
            if not found:
                print("没有符合条件的作业")

    elif args.command in ("work-detail", "work-report", "work-submit"):
        try:
            run_work_command(api, args)
        except (ValueError, requests.RequestException, OSError, EOFError, ImportError) as exc:
            if isinstance(exc, requests.RequestException):
                raise SystemExit("读取学习通页面失败，请检查网络和登录状态") from None
            raise SystemExit(str(exc)) from None

    elif args.command == "batch-review":
        result = api.batch_review(
            course_name=args.course,
            score=args.score,
            comment=args.comment,
            dry_run=args.dry_run,
        )
        print(ChaoxingApi.format_batch_result(result))


def run_space_command(api, space, current, args):
    courses = [course for course in current if args.course in course["name"]]
    if not courses:
        print("本学期没有符合条件的课程")
        return

    if args.command == "agenda":
        from chaoxing_space import print_agenda

        print_agenda(api, space, courses, args.days)
        return

    sections = {
        "activities": ("任务",), "exams": ("考试",),
        "materials": ("资料",), "chapters": ("章节",),
    }
    for course in courses:
        try:
            nav = space.navigation(course)
        except (ValueError, requests.RequestException):
            print(f"\n{course['label']} | 课程导航暂不可读")
            continue
        print(f"\n{course['label']}")
        for title in sections[args.command]:
            print(f"  {title}" + ("（当前首页）" if title == "资料" else ""))
            try:
                if title == "任务":
                    rows = space.activities(nav)
                else:
                    rows = space.directory(nav, title)
            except (ValueError, requests.RequestException) as exc:
                message = str(exc) if not isinstance(exc, requests.RequestException) else "页面请求失败"
                print(f"    {message}")
                continue
            for row in rows:
                print("    " + " | ".join(part for part in row if part))
            if not rows:
                print("    暂无条目")


def run_work_command(api, args):
    tasks = api.get_tasks(args.course)
    if tasks and "note" in tasks[0]:
        raise ValueError(tasks[0]["note"])
    matches = [
        task for task in tasks
        if task["type_name"] == "作业" and (not args.name or task["name"] == args.name)
    ]
    if args.command == "work-report" and not args.name:
        matches = [task for task in matches if task["status"] == "已完成"]
    elif len(matches) != 1:
        raise ValueError("未找到唯一作业，请提供完整作业名称并使用 --course 缩小范围")
    if not matches:
        print("没有符合条件的批阅报告")
        return
    for task in matches:
        print(f"{task['course']} | {task['name']} | {task['status']}")
        url, page, action = api.work_overview(task)
        if args.command == "work-report":
            if not urlsplit(url).path.endswith("/selectWorkQuestionYiPiYue"):
                link = re.search(r"""['"](/work/phone/selectWorkQuestionYiPiYue\?[^'"]+)['"]""", page.decode())
                if link:
                    url, page = api.work_page("/mooc-ans" + unescape(link[1]), url)
            if not urlsplit(url).path.endswith("/selectWorkQuestionYiPiYue"):
                print("暂无可读取的批阅报告")
                continue
            report = page.select_one(".conHet")
            print(report.get_text(" ", strip=True) if report else "当前报告未提供可读取的成绩或评语")
            continue

        for item in page.select("h4"):
            print(item.get_text(" ", strip=True))
        summary = next(
            (p.get_text(" ", strip=True) for p in page.select("p")
             if "道题目" in p.get_text()), ""
        )
        if summary:
            print(summary)
        print(action or task["remaining"] or "当前页面无答题入口")
        if action not in ("开始答题", "继续答题"):
            if args.command == "work-submit":
                raise ValueError("该作业当前无法答题")
            continue
        if args.command == "work-submit" and task["status"] not in ("未交", "待重做"):
            raise ValueError("当前作业状态不支持提交")
        if args.command == "work-submit" and not re.search(r"共包含\s*1\s*道题目.*简答题\s*1\s*道", summary):
            raise ValueError("作业概览未确认题型为单道简答题")
        url, page = api.work_questions(url, page)
        questions = page.select(".workWrap")
        for question in questions:
            kind = question.find_previous(class_="titType")
            print(f"{kind.get_text(' ', strip=True) if kind else ''} {question.get_text(' ', strip=True)}")
        if args.command == "work-submit":
            if len(questions) != 1:
                raise ValueError("无法确认页面只包含一道简答题")
            answer = args.answer_file.read_text(encoding="utf-8-sig")
            print("\n答案预览\n" + answer)
            if not args.submit or input("\n输入 SUBMIT 确认交作业：").strip() != "SUBMIT":
                return
            api.submit_work(url, page, answer)
            updated = [
                item["status"] for item in api.get_tasks(task["course"])
                if item.get("detail_url") == task["detail_url"]
                or (item.get("course") == task["course"] and item.get("name") == task["name"]
                    and task["taskref_id"] and item.get("taskref_id") == task["taskref_id"])
            ]
            if len(updated) == 1 and updated[0] in ("待批阅", "已完成", "待互评", "已互评"):
                print(f"已核对作业状态为 {updated[0]}")
            else:
                print("学习通已返回成功回执，列表状态暂未核实，请查看作业详情")


if __name__ == "__main__":
    main()

"""Read the student course space and its current-term course pages."""

import re
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urljoin, urlsplit

import requests
from bs4 import BeautifulSoup

CHINA_TIME = timezone(timedelta(hours=8))


class CourseSpace:
    def __init__(self, api):
        api._ensure_login()
        self.session = api.session

    def page(self, url, *, referer=None, params=None):
        if urlsplit(url).scheme != "https" or not (urlsplit(url).hostname or "").endswith(".chaoxing.com"):
            raise ValueError("课程页面地址不受支持")
        response = self.session.get(url, params=params, headers={"Referer": referer.split("?")[0]} if referer else {},
                                    timeout=15)
        response.raise_for_status()
        return response.url, BeautifulSoup(response.content, "html.parser", from_encoding="utf-8")

    def current_courses(self):
        url, page = self.page("https://i.mooc.chaoxing.com/space/index?ws=1")
        frame = page.select_one("iframe#frame_content[src]")
        if not frame:
            raise ValueError("未找到学习通课程入口，请检查登录状态")
        url, page = self.page(urljoin(url, frame["src"]), referer=url)
        section = page.select_one("#selectddxs p[sectionid]")
        if not section or not section["sectionid"].isdigit() or int(section["sectionid"]) == 0:
            raise ValueError("学习通未返回当前学期")
        school = page.select_one("#selectschoolddxs p[schoolid]")
        url, page = self.page(urljoin(url, "/courselist/coursedata"), referer=url, params={
            "courseType": 2, "sectionId": section["sectionid"], "fid": school["schoolid"] if school else 0,
            "columnId": 0, "classifyId": 0, "selfbuild": 0, "isjwkc": 0,
        })
        courses = []
        for link in page.select("li.zmy_item a.zmy_pic[href]"):
            card = link.find_parent("li")
            fields = parse_qs(urlsplit(link["href"]).query)
            if not fields.get("courseId") or not fields.get("clazzId"):
                continue
            courses.append({
                "key": (fields["courseId"][0], fields["clazzId"][0]),
                "name": next(card.stripped_strings, ""),
                "label": " ".join(card.get_text(" ", strip=True).split()),
                "url": urljoin(url, link["href"]),
            })
        return section.get_text(" ", strip=True), courses

    def navigation(self, course):
        url, page = self.page(course["url"])
        values = {field["id"]: field.get("value", "") for field in page.select("input[id]")}
        links = {link["title"]: link["data-url"] for link in page.select("a[title][data-url]")
                 if link["data-url"] not in ("", "-")}
        if not links or not all(values.get(name) for name in ("courseid", "clazzid", "cpi")):
            raise ValueError("课程导航暂不可读")
        return url, values, links

    def section_page(self, nav, title):
        url, values, links = nav
        if title not in links:
            raise ValueError(f"课程未开放「{title}」")
        params = {key: values.get(key, "") for key in ("courseid", "clazzid", "cpi", "t", "userId", "enc2")}
        params.update(ut="s", stuenc=values.get("enc", ""))
        if title == "任务":
            params["fid"] = values.get("cfid", "")
        elif title == "考试":
            params.update(enc=values.get("examEnc", ""), openc=values.get("openc", ""))
        return self.page(urljoin(url, links[title]), referer=url, params=params)

    def activities(self, nav, pending=False):
        url, _ = self.section_page(nav, "任务")
        _, values, _ = nav
        response = self.session.get(urljoin(url, "/v2/apis/active/student/activelist"), params={
            "fid": values.get("cfid", ""), "courseId": values["courseid"],
            "classId": values["clazzid"], "showNotStartedActive": 1,
        }, headers={"Referer": url, "X-Requested-With": "XMLHttpRequest"}, timeout=15)
        response.raise_for_status()
        result = response.json()
        if result.get("result") != 1 or not isinstance(result.get("data"), dict):
            raise ValueError("课堂活动列表暂不可读")
        rows = []
        for activity in result["data"].get("activeList") or []:
            status = str(activity.get("status"))
            if pending and status not in ("0", "1"):
                continue
            state = {"0": "未开始", "1": "进行中", "2": "已结束"}.get(status, "状态未知")
            rows.append([activity.get("nameOne") or "未命名活动", state,
                         activity_time(activity.get("startTime")), activity_time(activity.get("endTime"))])
        return rows

    def directory(self, nav, title):
        _, page = self.section_page(nav, title)
        selectors = {
            "考试": (".bottomList .right-content", (".overHidden2", ".status")),
            "资料": (".dataBody_td", (".rename_title", ".dataBody_size_stu", ".dataBody_time_stu")),
            "章节": (".chapter_item > .catalog_title", (".catalog_num", ".catalog_name", ".catalog_task")),
        }
        selector, fields = selectors[title]
        if not page.select_one({"考试": ".has-content, .null-data", "资料": ".dataCon",
                                "章节": ".fanyaChapter"}[title]):
            raise ValueError(f"未能读取「{title}」页面")
        rows = []
        for row in page.select(selector):
            values = [text(row, field) for field in fields]
            if title == "考试":
                values.append(labeled_deadline(row.get_text(" ", strip=True)))
            rows.append(values)
        return rows


def text(node, selector):
    field = node.select_one(selector)
    return field.get_text(" ", strip=True) if field else ""


def activity_time(value):
    if value and str(value).isdigit():
        return datetime.fromtimestamp(int(value) / 1000, CHINA_TIME).strftime("%Y-%m-%d %H:%M")
    return ""


DATE_TIME = r"(?:\d{4}-)?\d{1,2}-\d{1,2}\s+\d{1,2}:\d{2}(?::\d{2})?"


def labeled_deadline(value):
    match = re.search(rf"(?:截止|结束)(?:时间)?\s*[：:]?\s*({DATE_TIME})", value)
    return match[1] if match else ""


def agenda_deadline(value, now):
    if not value:
        return None
    date, time = value.split()
    *year, month, day = map(int, date.split("-"))
    clock = [int(part) for part in time.split(":")]
    choices = []
    for candidate in year or (now.year - 1, now.year, now.year + 1):
        try:
            choices.append(datetime(candidate, month, day, *clock, tzinfo=CHINA_TIME))
        except ValueError:
            continue
    return min(choices, key=lambda date: abs(date - now), default=None)


def print_agenda(api, space, courses, days):
    now = datetime.now(CHINA_TIME)
    entries = []
    errors = []
    tasks = api.get_tasks(course_keys={course["key"] for course in courses})
    if tasks and "note" in tasks[0]:
        errors.append(tasks[0]["note"])
    else:
        for task in tasks:
            status = task["status"]
            if status not in ("未交", "待重做", "待互评"):
                continue
            deadline = ""
            action = ""
            if task["type_name"] == "作业":
                try:
                    _, page, action = api.work_overview(task)
                    deadline = labeled_deadline(" ".join(tag.get_text(" ", strip=True)
                                                         for tag in page.select("h4")))
                except (ValueError, requests.RequestException):
                    errors.append(f"{task['course']} · {task['name']}：作业详情暂不可读")
            entries.append((agenda_deadline(deadline, now), False,
                            [task["course"], task["name"], status, task["remaining"], action]))

    for course in courses:
        try:
            nav = space.navigation(course)
        except (ValueError, requests.RequestException):
            errors.append(f"{course['name']}：课程导航暂不可读")
            continue
        for title in ("任务", "考试"):
            if title not in nav[2]:
                continue
            try:
                if title == "任务":
                    rows = [(name, status, end) for name, status, _, end in space.activities(nav, pending=True)]
                else:
                    rows = [row for row in space.directory(nav, title) if row[1] != "已完成"]
            except (ValueError, requests.RequestException):
                errors.append(f"{course['name']}：{title}列表暂不可读")
                continue
            for name, status, end in rows:
                entries.append((agenda_deadline(end, now), status in ("未开始", "未开放", "暂未开放"),
                                [course["name"], name, status]))

    dated = sorted((entry for entry in entries if entry[0] is not None), key=lambda entry: entry[0])
    groups = (
        ("即将到期" if days is None else f"未来 {days} 天到期",
         [entry for entry in dated if not entry[1] and entry[0] >= now
          and (days is None or entry[0] < now + timedelta(days=days))]),
        ("尚未开放", [entry for entry in entries if entry[1]]),
        ("已逾期", [entry for entry in dated if not entry[1] and entry[0] < now]),
        ("暂无截止时间", [entry for entry in entries if entry[0] is None and not entry[1]]),
    )
    for title, rows in groups:
        print(f"\n{title}")
        if not rows:
            print("  暂无条目")
        for deadline, _, details in rows:
            if deadline:
                details = [deadline.strftime("%m-%d %H:%M"), *details]
            print("  " + " | ".join(part for part in details if part))
    if errors:
        print("\n查询未完成")
        for error in errors:
            print("  " + error)

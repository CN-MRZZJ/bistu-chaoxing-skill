# chaoxing — 超星学习通客户端

超星学习通 API，支持课程查询、作业管理和批量互评。

## 快速开始

```bash
cp config.example.json config.json
# 编辑 config.json，填入手机号和密码
python chaoxing_api.py courses
```

## 功能

| 命令 | 说明 |
|------|------|
| `courses` | 本学期课程列表 |
| `tasks` | 作业状态（未交/待互评/已完成） |
| `batch-review` | 批量互评，自动打分+写评语 |

## 用法

```bash
# 课程
python chaoxing_api.py courses

# 作业
python chaoxing_api.py tasks
python chaoxing_api.py tasks --course 高数

# 批量互评
python chaoxing_api.py batch-review --dry-run              # 预览
python chaoxing_api.py batch-review --course 线性代数       # 指定课程
python chaoxing_api.py batch-review --score 100 --comment 很好  # 全量
```

## 本学期课程与待办

先安装依赖：

```powershell
python -m pip install requests beautifulsoup4
```

`courses` 和 `tasks` 默认使用学习通网页版「我学的课」选中的学期。`--all-terms` 可查看全部学期。

```powershell
python chaoxing_api.py courses
python chaoxing_api.py tasks --status pending
python chaoxing_api.py agenda
python chaoxing_api.py agenda --course "课程名"
python chaoxing_api.py agenda --course "课程名" --days 7
python chaoxing_api.py activities --course "课程名"
python chaoxing_api.py exams --course "课程名"
python chaoxing_api.py materials --course "课程名"
python chaoxing_api.py chapters --course "课程名"
```

`agenda` 汇总未交、待重做、待互评作业，尚未开始或进行中的课堂活动，以及列表中未标记为已完成的考试。活动状态表示活动的开放阶段。资料命令列出顶层目录首页，章节命令显示目录和页面提供的任务点状态。

待办按北京时间显示。有截止时间的开放项目按到期顺序排列，`--days 7` 将这组限制为从查询时刻起的未来七天。尚未开放、已逾期和暂无截止时间的项目仍会列出。

## 作业详情、批阅结果与提交

这些命令需要安装 `beautifulsoup4`。在项目根目录运行：

```powershell
python -m pip install beautifulsoup4
python chaoxing_api.py tasks --status pending
python chaoxing_api.py tasks --status completed
python chaoxing_api.py tasks --status continue
python chaoxing_api.py work-detail --course "课程名" --name "完整作业名"
python chaoxing_api.py work-report --course "课程名"
python chaoxing_api.py work-report --course "课程名" --name "完整作业名"
python chaoxing_api.py work-submit --course "课程名" --name "完整作业名" --answer-file answer.txt
python chaoxing_api.py work-submit --course "课程名" --name "完整作业名" --answer-file answer.txt --submit
```

答案文件使用 UTF-8。提交目前支持单道简答题的纯文本答案，带 `--submit` 时还需在预览后键入 `SUBMIT`。遇到验证码时请在学习通页面完成。批阅结果取自学习通当前公开给该学生的报告内容。

## 接口说明

基于超星移动端接口逆向，非官方 API。登录使用 `passport2-api.chaoxing.com/v11/loginregister`（手机号+密码，免验证码）。作业数据通过 HTML 页面解析获取。

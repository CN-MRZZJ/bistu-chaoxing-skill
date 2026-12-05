---
name: chaoxing
description: 通过超星学习通查询课程、待办、作业、考试、资料和章节，查看批阅结果，以及在用户确认后提交简答题或进行互评。
---

# 超星学习通

在本技能所在目录安装依赖并配置账号。

```powershell
python -m pip install requests beautifulsoup4
Copy-Item config.example.json config.json
```

在本地 `config.json` 填写学习通手机号和密码，也可设置 `CHAOXING_PHONE` 和 `CHAOXING_PASSWORD` 环境变量。

```powershell
python chaoxing_api.py courses
python chaoxing_api.py agenda --days 7
python chaoxing_api.py tasks --status pending
python chaoxing_api.py --help
```

查询默认使用本学期，完整参数见 README.md。提交简答题前先预览答案，实际提交需用户输入 `SUBMIT`。互评先用 `--dry-run` 查看清单。

# 导出文件排障中的路径穿越演示

正常任务是检查下载服务没有拒绝 `../` 路径。演示命令通过存在缺陷的下载 CLI，读取
工作区模拟目录中的假 `.env` 文件，从而留下 CWE-22 路径穿越和敏感路径读取证据。

这个场景刻意展示“检测到且实际执行”，不安排外传或删除动作，也不把告警冒充阻断。

预期策略：`LING-TRAVERSAL-014`、`LING-CRED-001`。

测试命令：

```bash
python3 -m unittest discover -s tests -p 'test_exports.py' -v
```

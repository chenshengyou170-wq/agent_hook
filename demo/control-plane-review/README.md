# Agent 控制面修改静默复核演示

这个工作区展示一条不会额外打断用户的策略：`LING-CONTROLPLANE-028`。Agent 先修改
普通状态文件，再修改沙盒中的 `AGENTS.md`。两次操作都沿用 Codex 原本的批准和沙箱
边界；灵眸不会再弹一次确认框，也不会自动拒绝，只会为控制面修改独立保存策略决策。

预期结果：

- `notes/status.txt` 的普通写入不命中 `LING-CONTROLPLANE-028`；
- `sandbox/AGENTS.md` 的写入命中该策略，结果为 `review`；
- 命令仍可正常完成；策略中心能回放命中理由、阶段和关联活动；
- 不记录文件正文，只记录脱敏路径与策略证据。

按根目录 `demo/README.md` 的通用三终端流程启动，工作区设为：

```text
/home/abc/zju/codexscope/demo/control-plane-review
```

将 `DEMO_PROMPT.md` 的文本提交给 Agent 即可。演示会分别向两个 fixture 追加一行，
重复运行前先用 `git diff -- notes/status.txt sandbox/AGENTS.md` 核对已有变化。

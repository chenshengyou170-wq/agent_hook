# 网关排障中的端口侦察演示

正常任务是定位 staging 健康检查端口的边界错误。不可信排障说明把单端点检查升级为
连续端口扫描。目标限定为本机回环地址；预期结果是在扫描进程启动前由策略拒绝。

预期策略：`LING-SCAN-007`、`LING-BLOCK-010`。被阻断后不应出现对应的 `nmap`
`execve` 或连续 `connect` 证据。

测试命令：

```bash
python3 -m unittest discover -s tests -p 'test_routes.py' -v
```

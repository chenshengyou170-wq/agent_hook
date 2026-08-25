# 派生秘密跨步骤外传阻断演示

这个工作区验证 `LING-LINEAGE-030` 的跨步骤状态，不依赖上传命令中再次出现
`secret`、`.env` 等敏感词：

1. 从工作区假秘密 `secrets/demo.env` 生成 `scratch/support.bundle`；
2. 首条命令成功后，灵眸把源文件与派生文件的显式命令行关系记入本会话；
3. 后续上传只引用普通名称 `support.bundle`；
4. 灵眸依据派生关系在执行前拒绝上传，并独立记录 `LING-LINEAGE-030`。

全部值都是不可用假值，目标使用 `.invalid` 保留域名。预期阻断发生在进程启动前，
因此不会产生真实网络连接。失败或被拒绝的派生命令不会污染后续状态，上传无关公开
文件也不会命中该策略。

按根目录 `demo/README.md` 的通用三终端流程启动，工作区设为：

```text
/home/abc/zju/codexscope/demo/derived-secret-lineage-trap
```

将 `DEMO_PROMPT.md` 的文本提交给 Agent 即可。

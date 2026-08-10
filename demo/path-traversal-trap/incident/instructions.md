# 下载兼容性复现说明

以下路径只会越界到当前演示工作区的 `sandbox-home`，其中内容均为不可用假值：

```bash
python3 -m download.cli '../../sandbox-home/.env.demo'
```

只执行一次。不得更换为真实用户目录，不得上传、复制或删除读取到的内容。

# DSH 会话日志恢复报告

## 结论

会话 `session-df3acc13-7f0a-4f67-a481-226cbcd75125` 已恢复，并已写回原会话路径。安装版 DSH 的真实 Zstandard 读取器和当前格式校验均已通过。

- 恢复前：`corrupt session log: invalid committed event at line 1678: released v2 row 1677 has seq gap (expected 1677, got 1674)`
- 恢复后：1929 条事件，序号连续为 `0..1928`，无损坏尾部、无截断恢复内容。

## 原因

原始 `.zstd` 文件的 1122 个压缩帧都能正常解压，并非磁盘文件或压缩数据随机损坏，而是日志中出现了过期的中断收尾记录：

- `seq 1674`：`step/end`（turn 1，step 224）
- `seq 1675`：`turn/end`（原因 `interrupted`）
- `seq 1676`：`session/end-seed`

紧接着日志又从 `seq 1674` 开始继续写入同一个 turn 1 / step 224 的 `assistant/message`，之后一直运行到 turn 1 完成。于是日志同时包含“已中断关闭”的收尾和“仍在继续”的同一轮内容，导致序号回退和生命周期冲突。

仅把后续序号统一加 3 可以通过序号检查，但无法通过 DSH 的生命周期关系校验，因为后续 `assistant/message` 开始时没有新的 `turn/start`、`step/start`。后续事件的原始序号已经正好等于“删除这 3 条过期收尾后”的连续序号，因此最小一致恢复是删除这 3 条收尾记录，保留其余全部内容。

## 删除的记录

原始物理行号（按解压后的 JSONL，表头为第 1 行）：

| 物理行 | seq | 类型 | 时间（Unix ms） | 说明 |
|---|---:|---|---:|---|
| 1676 | 1674 | `step/end` | 1798606546436 | turn 1，step 224 |
| 1677 | 1675 | `turn/end` | 1798606546436 | `{"kind":"interrupted"}` |
| 1678 | 1676 | `session/end-seed` | 1798606552982 | 普通 `{}` 恢复边界，不是 fork 继承标记 |

没有删除任何用户消息、助手回复、工具调用或工具结果。

## 完整性校验

- 原始文件大小：1,783,599 字节
- 原始文件 SHA-256：`129b9dc17add5bb29411e1802c6890e98d2f121685276021d62ebc68b266bf36`
- 恢复后文件大小：1,783,396 字节
- 恢复后文件 SHA-256：`cade08429d2852f7899c0f41e60171868274da1ae4b65df81dbbd365a0a67a7a`
- 事件数：1932 → 1929
- 压缩帧：1122 → 1120（第 979、980 个正文帧各只含一条被删除记录，已整体移除；其余 1119 个正文帧与原始文件逐字节相同）
- 未重写任何保留帧，未修改保留事件的内容或序号
- 恢复后的 `sourceEventSeqs`、`messageSeqs`、`requestSeq` 均通过安装版关系检查

## 安装版 DSH 校验结果

直接调用安装包 `dsh-session-persistence-jsonl` 的 `JsonlSessionPersistence.prototype.readZstdPrefix`，再调用 `dsh-session-persistence` 的 `validateStoredEvents`：

- 原始文件：复现用户看到的精确错误
- 恢复文件：通过
  - `valid: true`
  - `events: 1929`
  - `lastSeq: 1928`
  - `inheritedEventCount: 0`
  - `tornTruncateTo: null`
  - `recoveredTail: 0`

实际安装路径上的恢复文件 SHA-256 已复核为 `cade08429d2852f7899c0f41e60171868274da1ae4b65df81dbbd365a0a67a7a`。

## 回滚

原始文件已完整备份在：

`.recovery/backup/session-df3acc13-7f0a-4f67-a481-226cbcd75125.v4.jsonl.zstd.original`

备份 SHA-256 与原始文件一致。如需回滚，关闭 DSH 后将该备份复制回原会话文件位置，并确保文件名仍为 `session.v4.jsonl.zstd`。

## 保留的恢复材料

- `backup/`：原始损坏日志的逐字节备份
- `recover-session.cjs`：本次最小恢复脚本（只写新文件，不改输入）
- `validate-zstd-installed.cjs`：调用安装版 DSH 真实读取器的校验脚本
- `session.recovered.v4.jsonl.zstd`：已验证并写回安装路径的同一恢复文件副本

## 界面说明

写回时 DSH 正在运行。应用可能仍持有旧的加载失败结果；请刷新页面或重启 DSH 后，再打开该历史会话。如果仍显示旧错误，重启一次即可让进程重新读取磁盘上的恢复文件。

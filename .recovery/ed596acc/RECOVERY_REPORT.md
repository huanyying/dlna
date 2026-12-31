# DSH 会话日志恢复报告（session-ed596acc）

## 结论

会话 `session-ed596acc-4717-4976-ae12-e12e9215132b` 已恢复，并已写回原会话路径。安装版 DSH 的真实 Zstandard 读取器与当前格式校验均已通过。

- 恢复前：`corrupt session log: invalid committed event at line 1656: released v2 row 1655 has seq gap (expected 1655, got 1654)`
- 恢复后：2542 条事件，序号连续为 `0..2541`，无损坏尾部、无截断恢复内容。

## 原因

原始 `.zstd` 文件的 1049 个压缩帧均能正常解压，不是磁盘或压缩帧损坏。日志在 turn 17 正常 `completed` 后写入了一条普通 `session/end-seed {}`，随后下一轮又从 `seq 1654` 开始写入 `agent/inbox/spliced`，与这条恢复边界标记的序号重复。之后 887 条事件全部固定少 1，共 888 条事件处于该偏移。

后续事件的原始序号已经正好等于“删除这条多余 `session/end-seed` 后”的连续序号。因此最小一致恢复是仅移除这条过期边界，保留其余全部内容。会话头部 `isSeeded: true` 和原有继承边界 `seq 758` 的 `session/end-seed {"inherited":true}` 均保持不变。

## 删除的记录

原始物理行号（按解压后的 JSONL，表头为第 1 行）：

| 物理行 | seq | 类型 | 时间（Unix ms） | 数据 |
|---|---:|---|---:|---|
| 1656 | 1654 | `session/end-seed` | 1798634635444 | `{}` |

没有删除任何用户消息、助手回复、工具调用、工具结果、turn 18 之后的事件或 fork 继承标记。

## 完整性校验

- 原始文件大小：2,317,713 字节
- 原始文件 SHA-256：`b7cc3637f07f92b73dbcc92141ca498b2833432dddccf8b24287091de7ce6b42`
- 恢复后文件大小：2,317,630 字节
- 恢复后文件 SHA-256：`1c0735b8a6ca847541c50af1044349ac9a6318ec8a74e76e3f2fbdf4cb62da5d`
- 事件数：2543 → 2542
- 最后事件：`approval/asked`，seq 2541
- 压缩帧：1049 → 1048（第 561 个物理帧、索引 560 仅包含被删除的那一条记录，已整体移除；其余 1047 个正文帧与原始文件逐字节相同）
- 未重写任何保留帧，未修改保留事件的内容或序号
- 恢复后的 `sourceEventSeqs`、`messageSeqs`、`requestSeq` 均通过安装版关系检查

## 安装版 DSH 校验结果

直接调用安装包 `dsh-session-persistence-jsonl` 的 `JsonlSessionPersistence.prototype.readZstdPrefix`，再调用 `dsh-session-persistence` 的 `validateStoredEvents`：

- 原始文件：复现用户看到的精确错误
- 恢复文件：通过
  - `valid: true`
  - `events: 2542`
  - `lastSeq: 2541`
  - `inheritedEventCount: 758`
  - `tornTruncateTo: null`
  - `recoveredTail: 0`

实际安装路径上的恢复文件 SHA-256 已复核为 `1c0735b8a6ca847541c50af1044349ac9a6318ec8a74e76e3f2fbdf4cb62da5d`。

## 回滚

原始文件已完整备份在：

`.recovery/ed596acc/backup/session-ed596acc-4717-4976-ae12-e12e9215132b.v4.jsonl.zstd.original`

备份 SHA-256 与原始文件一致。如需回滚，关闭 DSH 后将该备份复制回原会话文件位置，并确保文件名仍为 `session.v4.jsonl.zstd`。

## 界面说明

写回时 DSH 正在运行。应用可能仍缓存旧的加载失败结果；请刷新页面或重启 DSH 后，再打开该历史会话。

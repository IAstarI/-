---
title: '故事 2.3 取消预约'
type: 'feature'
created: '2026-12-01'
status: 'done'
route: 'oneshot'
review_loop_iteration: 0
context: ['{project-root}/_bmad-output/project-context.md']
---

<frozen-after-approval reason="意图由操作者确认">

## Intent

**问题**　成员需要释放不再使用的未来预约，且个人历史必须保留取消记录。实现对应 FR-07、NFR-02、ADR-005 和故事 2.3。

**方法**　在 `booking_policy.py` 提供 `cancel_booking(connection, event_id, user, now)`。复用 `baseline.py` 确定的 SQLite 表、`sqlite3.Row` 与调用方已开启的 `BEGIN IMMEDIATE`。以参数化查询读取目标，按类型、归属、状态与开始分钟的顺序校验。成功时只修改 `status`，事务和 HTTP 映射交由服务端。

**验收**

- 给定目标缺失或为维护，当提交取消时，返回 `missing`，由服务端映射为 404，数据保持原样。
- 给定目标属于他人，当普通成员或管理员提交取消时，即使目标早已开始或取消也返回 `forbidden`，映射为 403，数据保持原样。
- 给定本人预约已取消，或其开始分钟小于等于 `now`，当提交取消时，返回 `conflict`，映射为 409，数据保持原样。
- 给定本人的有效预约开始分钟严格晚于 `now`，当提交取消时，返回 `cancelled`，映射为 200。历史行其他字段保留，记录退出有效占用集合。调用方可以提交或回滚此次变更。

</frozen-after-approval>

## Implementation Notes

- `booking_policy.py` 用目标主键参数化读取。先确认存在且为 `booking`，再检查 `user_id`，最后检查 `confirmed` 并比较开始分钟。调用方提供整数身份 ID 和固定宽度的北京时间 `YYYY-MM-DDTHH:mm`。成功时按主键更新 `status`。调用期间沿用现有写事务。
- 规约已经确定调用方的 `BEGIN IMMEDIATE` 与 `sqlite3.Row`，所以一次读取和一次状态更新即可。基线的 `run_cancel` 只建立空表，带数据的验证直接复用它的 `SCHEMA`。
- `sprint-status.yaml` 采用 `sprints` 下的 `story-2-3`，没有 BMad 匹配 `story_key` 所需的 `development_status`。保留原始配置。
- 在实验目录用 Python 3.11.9 执行 `python -B -m unittest -v test_booking_policy`，9 项全部通过。使用基线 SQLite 表覆盖空表和缺失目标、维护类型优先、成员和管理员的所有权优先、已取消、开始分钟等于及早于 `now`、管理员取消本人预约、只修改目标行状态、调用方回滚及提交后重新占用。
- 补充使用磁盘 SQLite 和两个独立连接，每个连接开启 `BEGIN IMMEDIATE`。先提交的连接成功取消，后续写事务返回 `conflict`，原预约备注仍保留。

## Review Triage Log

- `medium` 已修复。原先的 9 项验证只在会话中运行，`baseline.run_cancel` 仅创建空表。已加入 `test_booking_policy.py` 和重跑命令，补齐带数据边界以及事务回归证据。
- `low` 已修复。实现使用时间字符串比较，原实现说明容易被理解成校验格式。已在函数文档和实现记录明确 SQLite 事务、身份类型和时间格式由调用方提供。
- `low` 已修复。项目规约要求服务端向成员返回他人预约时将 `owner`、`reason` 设置为 `null`。原史诗上下文只写了隐藏，现已明确这两个字段的响应值。

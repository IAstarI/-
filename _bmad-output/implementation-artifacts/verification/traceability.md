# 研具预约 · 测试追溯

验证环境为 Windows、Python 3.11.9、SQLite 3.45.1、Microsoft Edge 158.0.4370.45、Node.js 18.19.0 和 Playwright 1.58.0。命令从项目根目录执行，测试自行创建临时 SQLite 文件。

```text
python -m unittest discover -s tests -v
node tests/browser-smoke.cjs
```

第二条需要 Node 与 Playwright 浏览器环境。可以用 `BOOKING_PLAYWRIGHT_MODULE` 指明可加载的 Playwright 模块，用 `BOOKING_BROWSER_EXECUTABLE` 指明浏览器可执行文件。项目日常启动和 HTTP 测试只需要 Python。独立启动演示使用 `python app.py --demo --data data/demo.sqlite3`，浏览器访问 `http://127.0.0.1:8000/`。

## 故事验收

| 故事与需求 | 可复现的断言 |
| --- | --- |
| 1.1 · FR-01 | `test_authentication_cookie_logout_and_origin` 和 `login` 校验有效凭据、响应身份字段、HttpOnly Cookie、错误密码 401 和退出后原会话失效。 |
| 1.2 · FR-02 | `test_equipment_lifecycle_and_maintenance_cancellation` 对照目录字段及启用范围。浏览器验证名称和地点检索、分类叠加及清空恢复。 |
| 1.3 · FR-03 | `test_schedule_redacts_other_users_and_returns_only_requested_day` 对照不同日期、预约与维护类别、有效状态和本人及他人的隐私字段。浏览器验证切换日期。 |
| 1.4 · FR-04 | 浏览器刷新后检查账号身份未变化。`test_authentication_cookie_logout_and_origin` 验证匿名会话为空，以及器材和日程 API 均返回 401。 |
| 2.1 · FR-05 | `test_conflicts_use_half_open_intervals_for_booking_and_maintenance` 验证合法空档返回 201。`test_invalid_intervals_and_equipment_are_rejected` 对照失败状态及提交前后的个人记录。 |
| 2.2 · FR-06 | `test_only_owner_can_cancel_and_slot_can_be_booked_again` 对照历史同一 ID、`cancelled`、器材名称及他人记录缺席。 |
| 2.3 · FR-07 | `test_only_owner_can_cancel_and_slot_can_be_booked_again` 验证 404、403、409、失败后的原记录、成功取消和重新占用。实验 A 的 `test_x_final` 另含维护事件类型与事务回滚的领域断言。 |
| 2.4 · FR-08 | `test_conflicts_use_half_open_intervals_for_booking_and_maintenance` 验证重叠、首尾相接和不同器材。同步请求结果见 NFR-01。 |
| 3.1 · FR-09 | `test_equipment_lifecycle_and_maintenance_cancellation` 对照新增字段、默认启用、成员目录及全体记录中的两种类型。`test_member_cannot_manage_equipment_or_see_all_bookings` 验证权限失败及目录无变化。 |
| 3.2 · FR-10 | `test_equipment_lifecycle_and_maintenance_cancellation` 验证未来及进行中的占用阻止停用、停用后隐藏且不可预约、重新启用后可见可预约并保留历史。 |
| 3.3 · FR-11 | `test_maintenance_requires_bounded_reason_and_valid_schedule` 验证原因、时间范围和日程事件类型。重叠与普通成员受限分别由冲突测试和权限测试验证。 |
| 3.4 · FR-12 | `test_equipment_lifecycle_and_maintenance_cancellation` 检查撤销后日程清空、历史保留、时段可复用、重复或开始时撤销的状态码。普通预约 ID 传入维护撤销 API 的断言见 `test_only_owner_can_cancel_and_slot_can_be_booked_again`。 |
| 本地运行 | `test_non_demo_database_persists_and_rejects_demo_reuse` 重启数据库并验证真实模式和演示模式隔离。 |

## 非功能验收

| 需求 | 对应证据 |
| --- | --- |
| NFR-01 · 并发一致性 | `test_concurrent_same_slot_has_one_confirmed_booking` 断言 1 个 HTTP 201、9 个 HTTP 409 以及 1 条有效 SQLite 记录。 |
| NFR-02 · 访问控制 | `test_authentication_cookie_logout_and_origin`、`test_member_cannot_manage_equipment_or_see_all_bookings`、`test_schedule_redacts_other_users_and_returns_only_requested_day` 与 `test_only_owner_can_cancel_and_slot_can_be_booked_again` 覆盖会话、角色、预约所有权及隐私。 |

`http-tests.txt` 与 `browser-tests.txt` 是实际运行记录。两张截图来自本地模拟器材数据和自动浏览器会话。

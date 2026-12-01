# 研具预约 · 测试追溯

验证环境为 Windows、Python 3.11.9、SQLite 3.45.1、Microsoft Edge 和 Playwright。命令从项目根目录执行，测试自行创建临时 SQLite 文件。

```text
python -m unittest discover -s tests -v
node tests/browser-smoke.cjs
```

第二条需要开发者已有 Node 与 Playwright 浏览器环境。可以用 `BOOKING_PLAYWRIGHT_MODULE` 指明可加载的 Playwright 模块和 `BOOKING_BROWSER_EXECUTABLE` 指明浏览器可执行文件。项目日常启动和 HTTP 测试只需要 Python。

| 需求 | 可复现的测试 |
| --- | --- |
| FR-01、FR-04 | `test_authentication_cookie_logout_and_origin`，浏览器登录、退出及 Cookie 会话验证 |
| FR-02、FR-03 | 浏览器日历与地点筛选，`test_schedule_redacts_other_users_and_returns_only_requested_day` |
| FR-05 | `test_invalid_intervals_and_equipment_are_rejected` 和浏览器日期、预约、备注上限 |
| FR-06、FR-07 | `test_only_owner_can_cancel_and_slot_can_be_booked_again` 和浏览器我的预约、取消回显 |
| FR-08、NFR-01 | `test_conflicts_use_half_open_intervals_for_booking_and_maintenance`，`test_concurrent_same_slot_has_one_confirmed_booking`。后者验证 1 个 201、9 个 409 和 1 条有效行。 |
| FR-09、NFR-02 | `test_member_cannot_manage_equipment_or_see_all_bookings`，会话、预约所有权及隐私测试。浏览器管理员新增器材及全体记录。 |
| FR-10、FR-11、FR-12 | `test_equipment_lifecycle_and_maintenance_cancellation` 和浏览器新增维护、撤销、器材归档及重新启用。 |
| 本地运行 | `test_non_demo_database_persists_and_rejects_demo_reuse` 重启数据库并验证真实模式和演示模式隔离。 |

`http-tests.txt` 与 `browser-tests.txt` 是实际运行记录。两张截图来自本地模拟器材数据和自动浏览器会话。

# 研具预约 · 测试追溯

首轮验证环境为 Windows、Python 3.11.9、SQLite 3.45.1、Microsoft Edge 158.0.4370.45、Node.js 18.19.0 和 Playwright 1.58.0。后续各轮的运行版本列在相应记录中。命令从项目根目录执行，测试自行创建临时 SQLite 文件。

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
| 1.3 · FR-03 | `test_schedule_redacts_other_users_and_returns_only_requested_day` 对照日期、占用类型、状态和隐私字段。`test_archived_equipment_is_hidden_from_member_schedule_but_keeps_history` 查停用前后同一事件的可见性。浏览器用例 `verifySlowScheduleDayChange` 在切日慢读与读取失败时检查旧网格可见、不可选；重试并提交后，用新预约编号分别查询新旧日程。[D-031 取舍及结果](../../../decision-log.md#d-031-切日时保留旧网格并暂停选时) · [浏览器实测](browser-tests.txt) |
| 1.4 · FR-04 | 浏览器刷新后检查账号身份未变化。`test_authentication_cookie_logout_and_origin` 验证匿名会话为空，以及器材和日程 API 均返回 401。 |
| 2.1 · FR-05 | `test_conflicts_use_half_open_intervals_for_booking_and_maintenance` 验证合法空档返回 201。`test_invalid_intervals_and_equipment_are_rejected` 对照失败状态及提交前后的个人记录。`test_booking_reason_is_optional_and_limited_after_trimming` 验证可选备注及去除首尾空白后的长度边界。 |
| 2.2 · FR-06 | `test_only_owner_can_cancel_and_slot_can_be_booked_again` 对照历史同一 ID、`cancelled`、器材名称及他人记录缺席。 |
| 2.3 · FR-07 | `test_only_owner_can_cancel_and_slot_can_be_booked_again` 验证 404、403、409、失败后的原记录、成功取消和重新占用。实验 A 的 `test_x_final` 另含维护事件类型与事务回滚的领域断言。 |
| 2.4 · FR-08 | `test_conflicts_use_half_open_intervals_for_booking_and_maintenance` 验证重叠、首尾相接和不同器材。同步请求结果见 NFR-01。 |
| 3.1 · FR-09 | `test_equipment_lifecycle_and_maintenance_cancellation` 对照新增字段、默认启用、成员目录及全体记录中的两种类型。`test_member_cannot_manage_equipment_or_see_all_bookings` 验证权限失败及目录无变化。 |
| 3.2 · FR-10 | `test_equipment_lifecycle_and_maintenance_cancellation` 验证未来及进行中的占用阻止停用、停用后隐藏且不可预约、重新启用后可见可预约并保留历史。新增停用日程回归覆盖预约自然结束后停用、回看原日期及重新启用。 |
| 3.3 · FR-11 | `test_maintenance_requires_bounded_reason_and_valid_schedule` 验证原因、时间范围和日程事件类型。重叠与普通成员受限分别由冲突测试和权限测试验证。 |
| 3.4 · FR-12 | `test_equipment_lifecycle_and_maintenance_cancellation` 由两个管理员分别登记和撤销维护，核对原编号、原登记人、历史状态、时段复用及重复或开始时撤销的状态码。普通预约 ID 传入维护撤销 API 的断言见 `test_only_owner_can_cancel_and_slot_can_be_booked_again`。 |
| 本地运行 | `test_non_demo_database_persists_and_rejects_demo_reuse` 重启数据库并验证真实模式和演示模式隔离。 |

## 非功能验收

| 需求 | 对应证据 |
| --- | --- |
| NFR-01 · 并发一致性 | `test_concurrent_same_slot_has_one_confirmed_booking` 断言 1 个 HTTP 201、9 个 HTTP 409 以及 1 条有效 SQLite 记录。 |
| NFR-02 · 访问控制 | `test_authentication_cookie_logout_and_origin`、`test_member_cannot_manage_equipment_or_see_all_bookings`、`test_schedule_redacts_other_users_and_returns_only_requested_day` 与 `test_only_owner_can_cancel_and_slot_can_be_booked_again` 覆盖会话、角色、预约所有权及隐私。 |

[HTTP 测试记录](http-tests.txt)与[浏览器测试记录](browser-tests.txt)记录了项目技术验收。两张截图来自本地模拟器材数据和自动浏览器会话。12 月 2 日本轮修复后，在 Windows、Python 3.11.9、SQLite 3.45.1 环境执行 `python -B -X utf8 -m unittest discover -s tests -v`，12 项全部通过，耗时 14.720 秒。另行重跑 Edge 浏览器脚本也返回 PASS。

## 器材停用后的三处查询

[PRD 末段](../../planning-artifacts/PRD.md)规定成员日程只展示启用器材，停用器材的预约历史仍供本人和管理员查询。初次评审在临时 SQLite 中创建了一条普通预约（201），将测试时钟置于预约自然结束后，再由管理员停用器材（200）。三处查询均返回了该事件编号。本轮先用新增回归复现成员日程仍含旧记录的问题，修复后按相同条件重跑。

| 用同一事件编号检查 | 评审实测（修复前） | D-023 的回归实测（修复后） |
| --- | --- | --- |
| 成员回看预约当天的日程 `/api/schedule?date=预约日` | 该编号出现 | 接口响应中无该编号。 |
| 预约人查看“我的预约” `/api/bookings?scope=mine` | 该编号出现 | 同一编号、原器材及原 `confirmed` 状态仍可查。 |
| 管理员查看全体记录 `/api/bookings?scope=all` | 该编号出现 | 同一编号及原器材仍可查。 |

回归用例在未来工作日 10:00–10:30 建立预约，固定测试时钟到 10:31 后停用器材，始终重查预约当天。管理员日程仍能查看该记录，重新启用器材后，成员日程也再次返回同一事件。可以用 `python -B -X utf8 -m unittest discover -s tests -k archived_equipment -v` 单独复核。[故事 1.3](../stories/1-3.md)和[故事 3.2](../stories/3-2.md)共用同一回归。

## 交班、冲突、周末及备注的补充验收

12 月 2 日，Codex 在临时演示库通过真实 HTTP 请求复核了交班、跨类型冲突和周末开放三个场景，成员备注通过新增回归复核。[决策日志](../../../decision-log.md#本轮实际技术复核)记录了各项验证对应的业务规则。

| 场景与依据 | 复核操作 | 技术结果与证据 |
| --- | --- | --- |
| 周末领用，FR-05、FR-11 | 查未来周六的日程，试约空闲器材 09:00–09:30，再用管理员账号登记同档维护，最后选择下周一同一器材、同一时段预约。 | 实测依次为 200、400、400、201。[浏览器用例](../../../tests/browser-smoke.cjs)另有周末提示和按钮状态断言。真实使用者的开放安排待确认。 |
| 换班撤维护，FR-12、ADR-005 | 在临时库创建第二个管理员。甲登记未来工作日 15:00–16:00 的维护，乙在开始前撤销，再由成员预约原空档。 | 实测创建 201、乙撤销 200、原 ID 在全体历史中为 `cancelled`、成员重订 201。权限依据见[正式故事 3.4](../stories/3-4.md)。 |
| 交错与相邻，FR-08、ADR-002/003/007 | 成员预约 10:00–11:00，管理员在同一器材先提交 10:30–11:30，再提交 11:00–11:30。 | 实测依次为 201、409、201。SQLite 中该日该器材共有 2 条有效记录。已有 `test_conflicts_use_half_open_intervals_for_booking_and_maintenance` 可覆盖相同边界，见[故事 2.4](../stories/2-4.md)。 |
| 成员备注和维护原因，FR-05、FR-11 | 在独立空档提交空备注、带首尾空白的短备注、去空白后恰为 200 个汉字的备注，再提交 201 个汉字的备注。维护原因另测纯空白。 | 成员预约前三次返回 201，201 个汉字返回 400，个人记录无新增。见 `test_booking_reason_is_optional_and_limited_after_trimming`。维护用例另证纯空白返回 400、合法原因首尾空白被去除。 |

## 预约系统五项取舍的回归证据

2026 年 12 月 2 日，Codex 在每个用例独立的临时磁盘 SQLite 库中启动本机 HTTP 服务。五项专项用例均通过（6.339 秒），随后全套 12 项均通过（13.505 秒）。原有维护用例现由两个不同管理员完成交班。原先的历史运行结果保留在前文和[运行日志](http-tests.txt)。以下是[测试代码](../../../tests/test_app.py)实际核对的业务结果。

| 业务规则 | 验证操作和实测结果 | 用例 |
| --- | --- | --- |
| 预约与维护按半开区间判重 · FR-08 | 同一器材已有 10:00–11:00 的预约。登记 10:30–11:30 的维护返回 409，登记 11:00–14:00 的维护返回 201。再用成员账号验证，13:30–14:30 与这段维护重叠，返回 409，14:00–14:30 首尾相接，返回 201。另一台器材的相同时段可订。 | `test_conflicts_use_half_open_intervals_for_booking_and_maintenance` |
| 10 个请求同时抢一个档期 · FR-08、NFR-01 | 两个成员账号共发起 10 个独立 HTTP 请求，用线程屏障同时提交同一器材和时段。返回 1 个 201、9 个 409。日程仅显示 1 条记录，直接查询 SQLite 也仅有 1 条 `confirmed` 记录。 | `test_concurrent_same_slot_has_one_confirmed_booking` |
| 停用器材要保护未结束占用和既有历史 · FR-03、FR-06、FR-10 | 有未来维护时申请停用返回 409，到其开始分钟再次申请仍返回 409。另用 10:00–10:30 的自然结束预约，在 10:31 停用返回 200。该编号在成员日程消失，在本人历史和管理员全体历史保留。重新启用后恢复展示。 | `test_equipment_lifecycle_and_maintenance_cancellation` 和 `test_archived_equipment_is_hidden_from_member_schedule_but_keeps_history` |
| 本人取消未开始的预约并保留原记录 · FR-06、FR-07 | 成员甲预约后，成员乙或管理员代甲取消均返回 403。时钟置于开始分钟，甲取消返回 409。回到开始前由甲取消，原编号保留且状态为 `cancelled`，重复取消返回 409。乙在释放的同一时段重订返回 201。 | `test_only_owner_can_cancel_and_slot_can_be_booked_again` |
| 接班管理员可撤前任安排的未来维护 · FR-12、NFR-02 | 管理员 `admin` 登记维护返回 201，普通成员撤销返回 403。登录另一个账号 `relief_admin` 撤销同一编号返回 200，逐字段比较确认只有状态变为 `cancelled`。恢复器材可用后成员重订原档返回 201，管理员全体记录中可同时查到原维护和新预约。 | `test_equipment_lifecycle_and_maintenance_cancellation` |

从项目根目录执行以下命令可复跑上述五个测试方法。

```powershell
python -B -X utf8 -m unittest discover -s tests -v -k conflicts_use_half_open -k concurrent_same_slot -k archived_equipment -k equipment_lifecycle -k only_owner_can_cancel
```

## 抢订刷新、维护选时与备注长度回归

12 月 2 日，Codex 在 Windows 临时演示库运行[浏览器回归](../../../tests/browser-smoke.cjs)和[HTTP 与初始化测试](../../../tests/test_app.py)。本轮使用 Edge 158.0.4370.45、Node.js 24.22.1、Playwright 1.62.1、Python 3.12.14、SQLite 3.53.1。完整 HTTP 与初始化套件共 12 项，全数通过，耗时 11.740 秒。Edge 同时覆盖原来的登录、取消、管理和移动端流程。复跑命令及结果已收录在[浏览器日志](browser-tests.txt)和[HTTP 日志](http-tests.txt)。

| 规则 | 操作及实测 |
| --- | --- |
| D-027 · 冲突后看到正确日期的占用 | 成员甲、乙分别打开数字示波器 10:00–10:30 的预约表单。甲提交返回 201，乙提交返回 409。乙的弹窗关闭，当天同一格显示甲的预约编号和占用状态，乙看不到甲的备注。甲的个人历史和管理员全体记录可查到该编号。乙重新选择 10:30–11:00，返回 201 并取得不同编号。 |
| D-028 · 维护列表与未提交期间的新占用 | 首开维护表单时，当天 10:00–10:30 和 10:30–11:00 两段预约已存在，10:00 和 10:30 不能作开始，09:00 开始时最晚可到 10:00。换到有 14:00–15:00 维护的日期，13:30 的结束候选只有 14:00，15:00 可作开始。人为延迟前一日期的真实响应，新日期的选项保持正确。实际创建 13:30–14:00 维护返回 201。又在表单打开后让成员订下 15:00–15:30（201），管理员的同档维护返回 409。日程回到刚提交的日期并显示该预约。 |
| D-028 · 读取失败后恢复 | 浏览器测试分别对维护选时、冲突后刷新模拟一次 503。选时失败时起止均为空，提交按钮禁用。点击“重新读取可用时段”恢复。冲突后读取失败时没有可点的旧空格，仍能看到冲突提示。点击“重新加载”后显示实际占用。 |
| D-029 · 成员备注和维护原因的共同边界 | 在 Edge 预约表单键入 201 个“🔬”，全部可见，提交时显示 200 字符上限提示且未发送预约 POST。实际键入带首尾空格的 200 个“🔬”，返回 201，响应中的备注恰为原 200 个符号。维护原因用“🔧”及全角空格验证同样的 200/201 边界。两类接口直接提交带空白的 200 个符号成功，201 个符号返回 400。 |

本轮还在临时副本中载入 `5f2059d` 的原前端脚本并执行同一套 Edge 测试。旧脚本在“键入 201 个符号后须完整保留原输入”的断言失败。以上结果记录自动化执行情况。两位成员的复核分工及所选方案见[决策日志](../../../decision-log.md)。

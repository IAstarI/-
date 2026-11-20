# 研具预约 · 史诗与故事

## 史诗 1　查找器材与占用

成员能使用自己的身份查阅共享器材和每日占用。退出后关闭对共享资料的访问。

| 故事卡 | 对应需求 | 前置 |
| --- | --- | --- |
| [1.1 登录与退出](../implementation-artifacts/stories/1-1.md) | FR-01 | 无 |
| [1.2 器材目录与筛选](../implementation-artifacts/stories/1-2.md) | FR-02 | 1.1 |
| [1.3 每日时段](../implementation-artifacts/stories/1-3.md) | FR-03 | 1.1、1.2 |
| [1.4 会话恢复与访问拦截](../implementation-artifacts/stories/1-4.md) | FR-04、NFR-02 | 1.1 |

## 史诗 2　预约闭环

成员能提交预约、查看自己的记录并撤销未开始的预约。出现竞态时仍保持唯一占用。

| 故事卡 | 对应需求 | 前置 |
| --- | --- | --- |
| [2.1 提交预约](../implementation-artifacts/stories/2-1.md) | FR-05 | 1.3 |
| [2.2 查看个人记录](../implementation-artifacts/stories/2-2.md) | FR-06 | 2.1 |
| [2.3 取消预约](../implementation-artifacts/stories/2-3.md) | FR-07、NFR-02 | 2.1、2.2 |
| [2.4 一致性保护](../implementation-artifacts/stories/2-4.md) | FR-08、NFR-01 | 2.1 |

## 史诗 3　管理与维护

管理员维护器材与维护占用，管理操作对成员不可用，成员仍能使用同一日程。

| 故事卡 | 对应需求 | 前置 |
| --- | --- | --- |
| [3.1 新增器材与查看全体记录](../implementation-artifacts/stories/3-1.md) | FR-09、NFR-02 | 2.2 |
| [3.2 停用与启用](../implementation-artifacts/stories/3-2.md) | FR-10 | 3.1、2.4 |
| [3.3 登记维护](../implementation-artifacts/stories/3-3.md) | FR-11、FR-08 | 2.4、3.1 |
| [3.4 撤销维护](../implementation-artifacts/stories/3-4.md) | FR-12 | 3.3 |

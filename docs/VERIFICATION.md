# KRD 验证记录

## 1.7.1 全量复审修复（2026-12-14）

- 复审发现并修复 3 处：
  1. `delete_block` 对非今日计划的分组 ID 直接报 `not_found`（先取今天计划再查 ID）。改为先跨活跃计划按 ID 定位，再回退标题匹配。
  2. `chat_weather` 超过 700 字时 `_bounded` 截断 JSON，模型收到非法 JSON。改为优先裁剪 `forecast` / 可选字段，保证合法 JSON。
  3. 前端 `beforeUnmount` 漏移除 `visibilitychange` / `focus` 监听。
  4. 记忆卫生把只含 `rhythm_update` 的小项执行轮误判为规划轮并折叠。现在要求必须含 `rhythm_plan` 才算规划轮。
- 新增回归测试：跨日期删除分组；超长天气块仍是合法 JSON；小项执行轮不被记忆卫生折叠；空闲会话锁被弱引用回收。
- 矩阵：3.1.2 / 3.4.2 / 3.5.0 各 274 项测试通过；smoke / E2E / API / soak / 静态审计通过。

## 1.7.0 规划提交幂等与 create 语义修复（2026-12-13）

- 兼容矩阵调整为「最低支持 3.1.2 + 上一稳定 3.4.2 + 最新 3.5.0」；3.2.0-beta.1 / 3.3.0 同一代 API，不再重复跑。
- 3.1.2 / 3.4.2 / 3.5.0 三套全量 269 项测试全部通过；三套 framework smoke（45 routes / 3 tools）、真实 IM E2E、HTTP API（50 条）全部通过。
- `create` 撞已有计划：不再抛 `revision_conflict`，改为自动按修订执行；内容不同写入真实 diff，内容一致写入 `no_change`；两者都写 `plan_revisions`（`auto_converted=1`）并广播。
- 每一次提交都会留下一条版本，前端逐条可见；`create_missing` 撞已有计划保持静默（不写版本、不广播）。
- 返回新增 `already_effective`、`items`、`titles`（最多 8 个）；`hint` 明确「已生效」并提示下次用 `revise`。
- 只有「未传版本号（0）」或「版本号等于当前版本」才自动转换；传过期版本号仍返回 `revision_conflict`，避免覆盖这期间用户的修改（有专门单测：用户删项后 bot 用旧版本 create 必须被拦下）。
- 迁移：`plan_revisions.auto_converted` additive 落地，旧库自动补列。
- 浏览器实机：变化页第 1/2/3 版逐条显示，`[由创建转为修订]` 与 `[无实际变化]` 标签位于正文区、不遮挡 diff，无 console error。

## 1.6.0 修订幂等与离线补跑审计（2026-12-09）

- 263 pytest × 4 框架（KiraAI 3.1.2 底线 / 3.2.0-beta.1 / 3.3.0 / 3.4.2 最新）全部通过。
- 4 组 framework smoke、真实 IM 工作流 E2E、HTTP API integration 全部通过（routes 45、tools 3、API 50）；3.4.2 的 `get_default_llm(session=...)` 调用已在 E2E 桩中兼容。
- 无 id 修订：同名同时段项继承原 id，diff 为空时不重写小项；改名/改时间仍保留身份；同标题多条不误合并；终态项不继承；`queued/running` 不被取消。
- 多次出现的时间窗（`occurrences>1`）重复提交时，按原抽样时刻顺序继承全部 id，不重抽、不产生取消+新增；`occurrences>1` 未指定 `interval_random` 时按随机间隔处理并保留全部次数，非数字 `occurrences` / 未知 `window_mode` 返回明确 `KRDError`。
- `plan_revisions.source_run_id` 写入验证；`no_change` 版本仍可见；`merge` 模式返回 `invalid_mode`。
- 离线补跑：适配器离线时小项保持 `scheduled` 且不产生 run；超过 `recovery_grace_seconds` 记 `missed`；手动运行返回 `adapter_offline` 且不杀项。
- 性能（3.4.2 本机）：12 项 `compact_state` 约 3.9 ms、`item_prompt` 约 4.3 ms、`next_due` 约 1.0 ms；500 项议程渲染约 3 ms 且随项数线性；单日 3300 条体验时议程查询约 13 ms（`ROW_NUMBER` 按项取最新 2 条，单条高频项不会挤占其他小项）；100 项派发约 228 ms。
- 议程长度用运行计数器累加，不再每行 `join` 全量文本，避免大计划下的平方级开销。
- 浏览器实机：设置页「适配器离线时等待补跑」开关、迟到上限说明、变化页「无实际变化」标签均正常渲染，无 console error。

## 1.5.0 体验上下文追加审计（2026-12-01）

- 244 pytest × 4 框架：KiraAI 3.1.2 / 3.2.0-beta.1 / 3.3.0 / 3.4.0，全部通过。
- 4 组 framework smoke、真实 IM 工作流 E2E、HTTP API integration 全部通过（routes 45、tools 3）。
- release audit、pyflakes、全部前端 JS `node --check`、31 秒 soak 全部通过。
- 浏览器实际渲染：设置页未关联体验/每项条数/总预算字段、体验面板「未关联小项」标签、保存刷新正常，无 console error。
- 性能实测：20 项/20 条体验的 `compact_state` 约 7.8 ms；500 项/1000 条体验的 Agenda 渲染约 1.3 ms；体验按日期查询约 4 ms；`EXPLAIN QUERY PLAN` 命中 `experiences_persona(persona_id,date)` 索引。

验证日期：2026-11-17（Asia/Shanghai）。

## 测试结论

| 范围 | 结果 |
|---|---|
| KiraAI 3.2.0-beta.1 领域/并发/调度/缓存/资源测试 | **129 passed** |
| KiraAI 3.1.2 同一套测试 | **129 passed** |
| 3.2 真实 PluginManager 生命周期 | 通过：3 工具、41 条鉴权 API/页面/静态路由、WS |
| 3.1.2 真实 PluginManager 生命周期 | 同上，通过 |
| 3.2 真实 IM 工作流 E2E | 通过：triggered、finalized、发送与历史边界 |
| 3.1.2 真实 IM 工作流 E2E | 同上，通过；含 `resolve_session` 特征回退 |
| Sustained Chat 最新 main 合批契约 | 通过：原 Message 引用与 extra 保留 |
| Default Chat Z 最新 main 合批契约 | 同上，通过 |
| 长期记忆 Z / 群日报 / 加速器边界 | 契约检查通过 |
| Python compileall + pyflakes | 0 错误 |
| 前端全部 JS `node --check` | 通过 |
| 发布契约审计 | 通过 |
| 浏览器桌面今日/日历/设置与手机布局 | 实际渲染通过 |

## 覆盖的回归点

- 精确时间、跨午夜窗口、DST 不存在时间、随机间隔容量。
- 概率跳过重载不重抽；认领幂等；正常响应与 `<msg/>` 分别落账。
- 用户 busy 不制造 missed；过期与结果不明状态分离。
- 人格切换不关闭旧人格 Run；每日状态与私有体验隔离。
- 日型提示词/配额覆盖；禁止执行、安静投递与必需覆盖分别生效。
- 多日原子回滚；同标题组不重复；已触发历史不可改写。
- 配置 revision 冲突返回 409；自定义模板、头像缓存和图片重编码。
- 动态日程上下文 `persist=False`；notice 短标记按框架默认持久。
- 无 CDN、无天气密钥进入前端、无 `auth=False`、无旧同步会话 API。

## 第二轮完整审计（v1.0.1）

本轮未使用子代理。除上述双版本测试外，执行了以下额外验收：

## 第三轮完整审计（v1.2.18 收尾，2026-11-17）

本轮同样未使用子代理，基于真实 PluginManager、真实 FastAPI HTTP/WS、真实 SQLite 和真实 Chromium 页面完成。

| 验收 | 真实结果 |
|---|---|
| 双版本全量 | KiraAI 3.1.2 / 3.2.0-beta.1 各 **129 passed**；真实 PluginManager、IM E2E、真实 HTTP API、100 项压力全部通过 |
| 行走移除 | `assets/pets/*_walk*.webp` 为 0；源码无 `pet-action-walk`/`pixel-walk`；散步、出门、运动等关键词只触发连续跳跃 |
| 运动中跳跃 | 真实页面连续 3–6 次跳跃，标签保持「运动中」，高度随机、横向仅小偏移、无走路位移 |
| 真实页面闭环 | uvicorn + 真实插件 API + SQLite 页面加载通过；真实浏览器 bootstrap、计划、DayState、主题读写、刷新按钮、WebSocket 均通过 |
| API 全路由探测 | 真实 HTTP 路由通过计划/日历/DayState/配置 revision/模板/资产上传与保护/导出导入/头像/诊断；缺失资产返回结构化错误 |
| WebSocket | 真实 WS ready、ping/pong、config_changed 均到达页面 |
| 刷新按钮 | 真实 API 响应过快时仍保证 ≥420ms 的刷新旋转可见窗口 |
| 默认特效 | 页面默认 `data-motion="full"`，不读取系统 `prefers-reduced-motion`；开屏 `.boot-screen` 不再被隐藏；顶栏特效按钮点击 `full ↔ reduced` 并持久化 |
| 天气当前/预报分离 | 规划/复盘未来日使用目标日预报；目标日 3 小时分时段默认开，比目标更未来的日默认只给日摘要；普通聊天当前开/预报关/2 天；小项可配下一时段 |
| 天气 API | `/v1/weather/forecast` 真实返回逐日与 3 小时分时段；虚拟天气按目标日期复现；预报缺失时省略，不用当前天气冒充 |
| 日历天气 | 日期格显示对应日期预报高低温；日期详情显示日摘要；无预报不显示当前天气 |
| 法定假期自动更新 | 默认 6 小时可配置；当前年/下一年/计划年/按需未来年后台补齐；读取路径不联网、不阻塞；手动「更新法定假期数据」force refresh；不再向 LLM 注入 stale/unavailable |
| 天气 LLM 精简 | 不注入 mode/timezone/source/observed_at/status；目标日/未来日/小项字段与 prompt 语义完整 |
| 删除小项/时段 | 用户与 bot 删除软删除；活动 Plan 移除，revision/history 保留；普通项「跳过本次」仍为 cancelled |
| 整天删除 | 仅 WebUI 用户可用；归档 Plan、保留 DayState；定时规划不受影响；不触发 all-triggered；删除后同日重新规划复用 Plan，无唯一键冲突 |
| Bot 删除权限 | 仅 delete_item/delete_block；无 delete_day/clear_day；低于 min/required coverage 返回结构化错误，事务回滚，需替换或重新规划 |
| Bot 变更可见 | recent_changes 提供 actor/reason/removed/cancelled/其他变更数；skip 的 cancelled 原因也进入当前 Plan 和 review diff |
| 预览删除/跳过契约 | 独立预览页 `/items/{id}/skip` 返回完整 plan；前端跳过/删除/保存均校验 `result.plan`，不会再因空响应把整份计划置空 |
| 实时同步 | 插件页使用 `PluginPageContext.createWebSocket` 携带认证 token；WebSocket 心跳、指数退避重连、回到前台刷新；计划/触发/DayState/配置变更无需手动刷新 |
| 操作防抖 | 立即规划、立即触发、按模板规划共用 5 秒防抖；按钮显示倒计时，重复点击只提示剩余秒数，不发请求 |
| 日历翻月 | 翻月后 `monthAnchor` 保持 `YYYY-MM`；实际点击下月无 `Expected YYYY-MM-DD`；`loadMonth` 对锚点防御性截断 |
| 天气预览 | 虚拟模式无地点可预览；真实模式缺地点显示明确提示；按钮有加载态、成功 toast，结果自动滚动；预览接口不再 TypeError |
| 普通聊天统一上下文 | DayState + Weather + Agenda 文本；date 默认省略，时区日期不一致才显示；跨日 agenda 才显示 date；agenda 项带 8 位 ID/target |
| 桌宠睡眠 | 23:00–06:00 才允许因夜间自动入睡；日程休息/睡觉项任何时间优先；夜间有待执行项不睡；互动唤醒并提高后续随机入睡权重 |
| 桌宠随机事件 | 日程关键词动作与 event 动作进入随机池；首次进入/切换立即响应，后续仍可随机出现 |
| 短 ID | 规划/复盘/执行投影均带 8 位短 ID；解析优先活动计划，历史前缀冲突返回 ambiguous_item 而非误操作 |
| 跨日窗口日期 | window 跨午夜时按计划日期显示；实测 `23:30-01:00` 不再显示随机落点的次日；日期只出现一次 |
| 普通上下文边界 | Agenda 默认 2400 字符，可由 `agenda_max_chars` 配置；100 项时提示 rhythm_view，不无限膨胀 |
| 上下文性能 | 100 项 apply 39.3ms、compact_state 7.7ms；单次约 12 条 DB 读取；40 并发读取 58.7ms、结果一致 |
| 过期计划 | 过期 exact 在解析目标前返回 `schedule_in_past`，无卡死；新增回归测试 |
| 提示词缓存 | 静态工具区连续两次完全一致；`[KRD DayState]` 只注入一次且 `persist=False`；无动态内容写历史 |
| 桌宠方法 | `isLateNight`/`nightSleepEligible` 位于 methods；真实浏览器五页无 `TypeError`；JS 逻辑测试覆盖 23:00、22:00、待办、休息、互动唤醒 |
| 设置页兼容性 | 独立预览页在缺少 `calendar_context` 的旧/精简配置下也能打开设置；六个页签均无 Vue 渲染错误，日历信息栏正常显示 |
| Agenda 设置 | `inject_agenda` 控制普通聊天是否附带清单，`agenda_max_chars` 控制上限；默认开启/2400，保存即热生效 |
| 天气地点 | 天气块新增 `location`；设置桂林市显示 `location: 桂林市`，真实天气使用地理编码地点名，虚拟天气使用虚拟地点 |
| 设置说明 | 规划、时间、日历、会话、天气、数据与诊断的可见字段均补齐简洁小白说明；预览 fixture 同步新字段 |
| 桌宠进度一致性 | Agenda 与 planStats/桌宠均排除 cancelled；取消项不占分母 |
| 短 ID 体验 | rhythm_update 的体验 item_id 支持 8 位短 ID 解析 |
| 最终全量 | 双版本各 129 passed；真实 PluginManager/API/E2E/压力、发布审计、桌宠 JS 测试全部通过 |

| 性能 | 天气预报缺失时只排后台任务，不等待；日历读取仅缓存/内置，自动更新在后台；100 项压力读取约 1.9–3.3ms |
| 天气入口 | 顶栏天气 chip 可点击并打开“设置 → 天气与地点”，不再是无响应图标 |
| 桌宠随机聊天 | 五种桌宠口吻分别生成事项数量、序号、标题、内容、时间、会话；关键词按主题色高亮；会话标题优先、空标题回退 sid、未指定显示执行池自动选 |
| 陪伴互动 | 「聊天」「摸摸」及直接触摸均调用 `buildPetInteraction`，读取真实下一项、时间、内容、会话和进度；五种口吻各 6 套聊天 + 6 套摸摸，句尾无句号；第一位角色第一人称，不自报名字 |
| 天气与动作解耦 | 虚拟天气下桌宠仍按 7 秒轮询切换动作（实测 look → crouch → phone → crouch），天气只额外触发聊天，不进入动作选择分支 |
| 雨伞/围巾道具 | 桌宠 DOM/CSS 无 `pet-umbrella`/`pet-scarf`；动作列表与随机权重不再包含这两类道具 |
| 桌宠缩放 | 下蹲最终 `0.5565`（0.525 × 1.06），睡觉 `0.7225`，左右镜像保留 |
| 响应式 | 1440px 桌面和 390px 手机五视图、五设置页签实际渲染；`scrollWidth == innerWidth`，零 JS 异常 |
| 单文件预览 | `KRD-1.2.18-preview.html` 零外部资源请求、零 JS 错误、启动和页面渲染正常 |
| 长稳 | 31 秒空闲 `data_version 2→2`、零新事件、调度器存活 |
| 头像占位 | 未设置或图片加载失败显示问号头像；上传成功后显示真实头像（`naturalWidth=40`） |
| 陪伴面板 | 使用真实日程：今日完成/总数、进度条、下一项标题/时间/倒计时；不再使用假饱腹/心情 |
| 时间精度 | 当前时间显示到秒；计划时间/日期在秒数非零时自动显示秒 |
| 秒级调度 | exact at、window start/end、规划时刻、禁止/安静/必需覆盖时段、随机间隔和检查间隔 `interval_seconds` 均实测；LLM 可读时间含秒，前端 `type=time step=1` |
| 图标与作者 | `manifest.json` author=`znq19`，icon=`assets/icon.svg`，文件存在且 SVG 可解析 |
| 3.1.2 会话兼容 | `SessionManager.get_sessions()` 无 `kind` 参数时无参读取并按 `dm/gm` 过滤；真实错误已复现并回归 |
| 模板/日型编辑 | 内置与自定义模板可编辑/覆盖/恢复默认；内置日型可保存规则、日期范围、规划/执行提示词，按钮不再触发 Vue 异常 |
| 深色下拉 | 天气/模式等 select option 使用深色背景与浅色文字，浏览器 computed style 验证 |
| 天气凭据 | Provider 切换显示对应字段；A/B 凭据分别保存并切换保留；保存后缓存失效，配置 API 不回传明文 |
| 城市搜索 | Open-Meteo “桂林”自动补“桂林市”，首条为广西桂林；重名显示国家/省/市/区；阳朔县无结果显示，QWeather GeoAPI 作为中国区县补充 |
| 规划目标 | 立即规划传当前选中日期；planning focus.date/reason 明确首要日期；LLM 顶层 items/entries 与扁平 at/start/end 自动归一化 |
| 日历/日型分离 | 日历事实与日型独立；普通农历不发给 bot；发送/显示开关分开；基础日型默认关闭 |
| 多日型 | 同日多个日型按优先级显示与拼接提示词；内置基础日型分区、默认关闭；空值不进入模型上下文 |
| 自定义日型开关 | 自定义日型可停用但保留记录；停用后不解析、不发送名称/提示词，可随时重新开启 |
| 紧凑上下文 | `scheduled_at` 改为短 `at`/必要时 `on`；day_types 合并字符串；移除动态 rules；短 item 引用 12 位；daily_limits 三处一致 |
| 工具 schema | `rhythm_plan` 仅暴露 plans[] + 扁平 items；无具体示例；框架工具注册通过 |
| 模板 | 结构化分组/小项编辑、图标预设/上传、预设模板分区折叠、按模板规划 |
| 头像/图标分离 | `icon.svg` 仅作插件图标并透明化；`avatar.svg` 为问号默认生活头像；WebUI 未设置/失败仍显示问号 |
| 缓存键 | 页面 HTML no-store；前端 API GET 请求使用 no-store；CSS/JS/内置资源带 `?v=1.2.18`；上传资产内容哈希 + immutable |
| 性能/token | 动态 Prompt 仍为尾部 persist=False；静态工具区稳定；首屏不等待 Remote 头像/天气；日历远程刷新后台化 |

真实页面验收使用 `TemporaryDirectory` 与测试人格/会话适配器，但业务数据、插件 API、SQLite 事务、WebSocket 与前端资源均为真实链路；不是业务 mock。

### 本轮外部服务边界


| 验收 | 真实结果 |
|---|---|
| 真实 HTTP API | 双版本通过 bootstrap、非法配置、DayState、计划、人格 diff 隔离、离线投递失败 |
| 生产前端 → 真实 API → SQLite | Chromium 无业务数据 mock：创建/修订/跳过、DayState、设置、日型、模板、上传均通过 |
| 重新进入持久化 | 计划 r3、DayState、配置 r4、头像与横幅均保持；图片实际 `naturalWidth=24` |
| 头像缓存 | 每次进入产生新 `entry`；`/avatar` 为 `no-store`，普通适配器读取使用缓存，进入时强制后台刷新 |
| 图片缓存 | 内容哈希 URL、`ETag`、WebP、`Cache-Control: private, max-age=31536000, immutable` |
| WebSocket | 真实服务诊断 `websocket_clients=1`，变更可到达页面 |
| 并发与原子性 | 同日创建/同版本修订单赢家；12 路规划去重；事务外读不到未提交数据；导入失败全回滚 |
| 100 项压力 | 两版 100/100 入队；保存约 52–99ms，整树读取约 2–3ms，100 项派发约 183–382ms |
| 31 秒空闲长稳 | 跨越人格检测周期；`data_version 2→2`、零新事件、调度器存活，无持续写入 |
| 桌面/手机全视图 | 五视图和五设置页签实际渲染，零 JS 异常；手机日历 6px 溢出已修复并复测 390px 全通过 |

真实浏览器验收还实际发现并修复了原有 mock 未暴露的问题：完整设置携带只读字段导致必败、月份锚生成 `YYYY-MM-DD-01`、模板应用后展示错误日期，以及保存后差异仍指向旧计划。对应静态发布契约已加入 `tests/audit_contract.py`。

### 本轮外部服务边界

尝试真实 Open-Meteo 时，沙箱直连超时、代理 TLS 失败，因此**不声称外部天气服务实测成功**。九 Provider 的解析代码、HTTP 状态检查、超时、缓存、陈旧回退与首屏/调度不等待网络均有本地测试；线上服务仍需按实际网络与账号验收。

## 重复执行

### 领域测试

```sh
cd /path/to/KiraAI
PYTHONPATH=/path/to/KiraAI:/path/to/kira_rhythm_Date \
  python3 -m pytest -q /path/to/kira_rhythm_Date/tests/test_*.py
```

### 真实框架加载

```sh
python3 tests/framework_smoke.py /path/to/KiraAI /path/to/kira_rhythm_Date
```

### 真实 IM 工作流 E2E

```sh
python3 tests/framework_e2e.py /path/to/KiraAI /path/to/kira_rhythm_Date
python3 tests/api_integration.py /path/to/KiraAI /path/to/kira_rhythm_Date
```

百项压力与 31 秒空闲长稳分别使用 `tests/stress_audit.py`、`tests/soak_audit.py`；`tests/run_all.sh` 默认包含双版本单元、真实框架、真实 HTTP API 与百项压力，长稳脚本单独运行以免拖慢每次提交。

### S/Z 与生态契约

`tests/ecosystem_contract.py` 接受 S、Z、长期记忆 Z、群日报、加速器的本地源码根目录。S/Z 测试使用其最新 `origin/main` 的真实 `queue_merge.py`，不是重新实现的假合并器。

### 发布审计

```sh
python3 tests/audit_contract.py .
python3 -m pyflakes main.py krd/*.py
for f in web/js/*.js; do node --check "$f" || exit 1; done
```

## 浏览器验收

`tests/web_fixture.js` 提供可重复的数据装置，用于桌面和移动端实际 Vue 渲染测试。预览页不随生产包保留；生产仅在带 `debug` 查询参数时暴露根实例用于诊断。

## 诚实边界

未使用真实用户 QQ 账号发送消息，未声称外部平台在进程崩溃时绝对恰好一次。发送由真实框架链路与测试传输共同验证；线上适配器、模型和天气服务仍应做用户环境验收。

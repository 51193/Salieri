# Salieri — 设计文档

## 一、项目定位

Salieri 是一个 QQ 群聊 Bot 的**自主唤起网关**。它作为 Satori 协议与 MemoryBridge 之间的中间层：

- **不被动回复**：Bot 不由 @提及强制触发，而是通过闹钟 + @通知双层 Notifier 驱动调度器状态机，自主决定何时观察群聊、何时发言。
- **不做推理**：Bot 的"大脑"完全由 MemoryBridge 提供（LLM 调用 + 记忆检索）。
- **只做管道**：接收消息 → 解析 → 持久化 → 构建提示词 → 发送 MemoryBridge → 解析动作 → 发送消息。

```
┌──────────┐    ┌──────────────┐    ┌──────────────┐    ┌──────────┐
│   QQ     │───→│ Satori 适配器 │───→│   Salieri    │───→│MemoryBridge│
│          │←───│ (localhost:   │←───│(Notifier+    │←───│ (LLM+记忆) │
│          │    │   5600)       │    │ 状态机调度)   │    │(localhost: │
│          │    │   5600)       │    │              │    │(localhost: │
└──────────┘    └──────────────┘    └──────────────┘    │   8000)    │
                                                         └──────────┘
```

## 二、技术栈

| 层 | 选型 | 理由 |
|----|------|------|
| 语言 | Python 3.11+ | 与 MemoryBridge 一致，共享生态、部署模式 |
| Web 框架 | FastAPI + Uvicorn | WebHook 接收端 |
| 异步 HTTP | httpx | Satori API 客户端 + MemoryBridge 客户端 |
| 本地持久化 | aiosqlite | 消息存储，最小依赖 |
| 配置 | pydantic-settings | `.env` 注入，与 MemoryBridge 同模式 |
| 包管理 | uv + pyproject.toml | 与 MemoryBridge 一致 |
| 类型检查 | mypy (strict) | 完整类型覆盖 |
| Lint | ruff | |

### 为何用 Python 而非 C#

系统瓶颈是 I/O（等 LLM 响应、HTTP 调用、DB 写入），而非 CPU。QQ 单群消息量级（每分钟数十到数百条）对 Python asyncio 不构成压力。未来多平台扩展时，Python 异步模型天然适合大量并发连接。

## 三、分层架构

严格遵守单向依赖。依赖方向：`core/` ← `adapters/` ← `server/` ← `main.py`

```
main.py                         # 入口，组装所有组件
  │
  ├── server/                   # 基础设施：WebHook 接收
  │   └── webhook.py            # FastAPI 路由，将外部事件转为内部调用
  │
  ├── adapters/                 # 适配层：外部协议 ↔ 核心接口
  │   ├── satori/               # Satori 协议适配
  │   │   ├── client.py         # HTTP 客户端，实现 IMessageSource / IMessageSink
  │   │   ├── domain.py         # DomainMessage 构造（HTTP 和 WS 共享）
  │   │   ├── elements.py       # 标准元素 dataclass
  │   │   ├── parser.py         # 元素字符串 → 元素对象
  │   │   ├── serializer.py     # 元素对象 → 元素字符串
  │   │   └── ws_client.py      # WebSocket 事件接收
  │   └── bridge/               # MemoryBridge 适配
  │       ├── client.py         # HTTP 客户端，实现 IBrain
  │       └── session.py        # Session 生命周期管理，实现 ISessionManager
  │
  ├── core/                     # 领域核心：不依赖外部协议/框架
  │   ├── ports.py              # 所有接口定义 (ABC)
  │   ├── observer.py           # 消息监听 → 存入 IMessageStore + @检测
  │   ├── notifier.py           # 通知器抽象（AlarmNotifier + MentionNotifier + CombinedNotifier）
  │   ├── scheduler.py          # 调度层状态机（IDLE/THINKING/WAITING）
  │   ├── prompt.py             # 提示词构建（读人格文档 + 指令文档 + 上下文）
  │   ├── brain.py              # 调用 IBrain → 解析结构化输出 → 返回 BotAction 列表
  │   └── actions.py            # 动作执行器（BotAction → IMessageSink）
  │
  ├── store/                    # 持久化适配
  │   └── message_store.py      # SQLite 实现 IMessageStore
  │
  └── config.py                 # 配置（pydantic-settings）
```

### 依赖规则

- `core/ports.py` 定义所有抽象接口。`core/` 其余模块仅依赖 `ports.py` 和 Python 标准库。
- `adapters/` 和 `store/` 实现 `core/ports.py` 中的接口。
- `server/` 使用适配层实现，将外部事件路由到核心。
- `main.py` 做依赖注入：实例化具体实现，注入给核心模块。
- 任何模块不得反向依赖上层模块。不得出现循环导入。

## 四、数据模型

### 4.1 领域消息（核心内部表示）

```python
@dataclass
class DomainMessage:
    message_id: str         # 唯一标识
    channel_id: str
    guild_id: str | None
    user_id: str
    user_display_name: str  # 优先 nick，其次 name
    content_raw: str        # 原始 Satori 元素字符串
    content_text: str       # 提取的纯文本
    elements: list[Element] # 解析后的元素对象
    timestamp: float
```

### 4.2 Satori 元素对象

所有 Satori 标准元素封装为 `@dataclass`，继承自抽象 `Element`：

```
Element (ABC)
├── Text          — 纯文本
├── At            — @提及用户
├── Sharp         — #提及频道
├── Emoji         — 表情
├── Link          — 链接 <a>
├── Image         — 图片
├── Audio         — 音频
├── Video         — 视频
├── File          — 文件
├── Bold          — 粗体 <b>/<strong>
├── Italic        — 斜体 <i>/<em>
├── Underline     — 下划线 <u>/<ins>
├── Strikethrough — 删除线 <s>/<del>
├── Spoiler       — 剧透
├── Code          — 代码
├── Superscript   — 上标
├── Subscript     — 下标
├── LineBreak     — 换行
├── Paragraph     — 段落
├── Message       — 引用/转发消息
├── Quote         — 引用
├── Author        — 作者
└── Button        — 按钮（实验性）
```

核心方法：
- `parse(content: str) -> list[Element]`
- `serialize(elements: list[Element]) -> str`
- `to_plain_text(elements: list[Element]) -> str`

### 4.3 LLM 结构化输出

一行一个 JSON，无嵌套，LLM 输出不封闭对象时可逐行独立解析：

```jsonl
{"type":"send","content":"消息文本"}
{"type":"reply","content":"回复文本","target_id":"msg_abc"}
{"type":"next_glance","content":"fast"}
```

对应领域模型：

```python
@dataclass
class BotAction:
    type: Literal["send", "reply", "next_glance"]
    content: str           # 消息文本 或 next_glance 档位
    target_id: str | None  # reply 时的消息 ID
```

`next_glance` 的 `content` 为速度档位：`fast`（5-10s）/ `middle`（30-60s）/ `long`（60-120s）/ `done`（挂起，等外部唤醒）。`next_glance` 每轮必须包含，调度器据此决定下次检查时间。

### 4.4 MemoryBridge 交互格式

Salieri 的完整上下文窗口构成 MemoryBridge session 中的**一条 user message**：

```
System:  [personality.md 内容] + [instruction.md 内容]
User:    [格式化后的最近 N 条群聊消息]
```

### 4.5 本地持久化 Schema

```sql
CREATE TABLE IF NOT EXISTS messages (
    message_id   TEXT PRIMARY KEY,
    channel_id   TEXT NOT NULL,
    guild_id     TEXT,
    user_id      TEXT NOT NULL,
    user_name    TEXT,
    content      TEXT NOT NULL,   -- 原始元素字符串
    plain_text   TEXT NOT NULL,   -- 提取的纯文本
    timestamp    REAL NOT NULL,
    created_at   TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_timestamp ON messages(timestamp DESC);
CREATE INDEX IF NOT EXISTS idx_channel ON messages(channel_id);
```

### 4.6 MemoryBridge Session 记录

本地区持久化 session snapshot（用于 session 丢失后重建）：

```sql
CREATE TABLE IF NOT EXISTS session_snapshots (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    messages     TEXT NOT NULL,
    sha          TEXT NOT NULL UNIQUE,
    created_at   TEXT NOT NULL DEFAULT (datetime('now'))
);
```

## 五、核心接口定义

### 5.1 ports.py 接口清单

```python
class IMessageStore(ABC):
    """消息持久化"""
    async def save(self, msg: DomainMessage) -> None: ...
    async def get_recent(self, limit: int) -> list[DomainMessage]: ...
    async def get_messages_after(self, cursor_id: str | None, limit: int) -> list[DomainMessage]: ...
    async def prune(self, keep: int) -> int: ...

class IMessageSource(ABC):
    """消息来源（接收侧）"""
    async def fetch_recent(self, channel_id: str, limit: int) -> list[DomainMessage]: ...

class IMessageSink(ABC):
    """消息发送（发送侧）"""
    async def send(self, channel_id: str, content: str, referrer: dict | None) -> DomainMessage: ...

class IBrain(ABC):
    """LLM 大脑"""
    async def consult(
        self, system_prompt: str, user_context: str
    ) -> list[BotAction]: ...
    async def get_session(self) -> dict[str, object]: ...

class IPromptBuilder(ABC):
    """提示词构建"""
    def build(self, context: list[DomainMessage]) -> tuple[str, str]: ...

class ISessionManager(ABC):
    """Session 生命周期管理（bridge 适配层实现）"""
    async def handle_consult_error(
        self, error: Exception,
        get_latest_snapshot: ..., save_snapshot: ...
    ) -> None: ...

class INotifier(ABC):
    """通知器抽象 — 触发调度器唤醒"""
    async def wait(self, stop: asyncio.Event) -> bool: ...
```

## 六、模块详细设计

### 6.1 `core/prompt.py` — 提示词构建

职责：组装 system prompt 和 user context。

System Prompt 构成：
1. 读取 `prompts/personality.md`（若不存在 → 显式失败）
2. 读取 `prompts/instruction.md`（若不存在 → 显式失败）
3. 拼接为：`[personality_content]\n\n[instruction_content]`

User Context 格式（由最近 N 条 DomainMessage 格式化）：
```
[HH:MM] 用户名 (msg_id): 消息纯文本
[HH:MM] 用户名 (msg_id): 消息纯文本
...
```

### 6.2 `core/brain.py` — 大脑

职责：组合 prompt → IBrain → 解析 → BotAction。

流程：
1. `prompt.build(context)` → `(system, user)`
2. `brain.consult(system, user)` → `list[BotAction]`
3. 返回 BotAction 列表

Session 管理由 `bridge/session.py` 内部封装。Brain 还负责 session snapshot 同步（SHA 去重持久化）和看门狗定时同步。

### 6.3 `core/actions.py` — 动作执行器

职责：将 BotAction 翻译为 IMessageSink 调用。

| BotAction.type | IMessageSink 行为 |
|---------------|-------------------|
| `next_glance` | 无操作（调度层使用） |
| `send` | `send(channel_id, content, referrer=None)` |
| `reply` | `send(channel_id, content, referrer={message_id: target_id})` |

### 6.4 `core/observer.py` — 消息监听 + @检测

职责：接收 DomainMessage，存入 IMessageStore。

- 由 WebSocket 适配器驱动（不是主动拉取）
- 每次收到消息事件，转为 DomainMessage，调用 `IMessageStore.save()`
- 收到消息后检查 elements 中是否有 `<at>` 元素匹配 bot 的 user_id 或 `type="all"`
- 若匹配，调用注入的 `on_mention` 回调，触发 MentionNotifier

### 6.5 `core/notifier.py` — 通知器抽象

提供 `INotifier` 接口（`async wait(stop) -> bool`）和三个实现：

| 实现 | 触发源 |
|------|--------|
| `AlarmNotifier` | 随机间隔定时器（idle 唤醒用，默认 30min-3hr） |
| `MentionNotifier` | 被 @ 时通过 `notify()` 设置内部 `asyncio.Event` |
| `ColdStartNotifier` | 启动后仅触发一次，积攒到 `context_window_size` 条消息时唤醒调度器 |
| `CombinedNotifier` | 组合多个子通知器，任一触发即唤醒 |

### 6.6 `adapters/satori/client.py` — Satori HTTP 客户端

实现 `IMessageSource` + `IMessageSink`：

- `fetch_recent()`: 调用 `POST /message.list`，解析返回的消息列表
- `send()`: 调用 `POST /message.create`

### 6.6 `adapters/bridge/session.py` — Session 管理

职责：
- 维护单一 `agent_id` + `session_id`（配置项）
- `ensure_session()`: 如果没有 session，创建；如果 404，从本地 session snapshot 重建
- 会话重建过程对 core 层透明

### 6.7 `adapters/bridge/client.py` — MemoryBridge HTTP 客户端

实现 `IBrain`：

- `consult()`:
  1. 调用 `POST /v1/chat/completions`
  2. 解析响应文本为 `list[BotAction]`（按行 JSON 解析）
  3. 返回 BotAction 列表

请求中不使用流式（`stream=false`），Bot 不需要打字机效果。

### 6.8 `server/webhook.py` — WebHook 接收

FastAPI 路由：`POST /satori/events`

- 验证 `Authorization: Bearer {token}` 请求头
- 验证 `Satori-Opcode: 0`（EVENT）
- 仅处理 `type: "message-created"` 事件
- 提取事件字段 → 构造 DomainMessage → 提交给 Observer

## 七、唤起引擎（状态机 + Notifier）

### 7.1 架构概览

Salieri 的唤起由 **Notifier 抽象层** + **调度器状态机** 驱动：

```
┌─ Notifier 层 ───────────────────────────────────────┐
│  CombinedNotifier(AlarmNotifier, MentionNotifier, ColdStartNotifier)   │
│  任一子通知器触发 → 唤醒调度器                                          │
│                                                                        │
│  AlarmNotifier:        随机间隔 (idle 时 30min-3hr)                    │
│  MentionNotifier:      asyncio.Event，被 @ 时 set                      │
│  ColdStartNotifier:    启动后累积 context_window_size 条消息后触发一次  │
└──────────────────────┬───────────────────────────────┘
                       │ notify
                       ▼
┌─ Scheduler 状态机 ───────────────────────────────────┐
│                                                      │
│  IDLE ──(notify)──→ THINKING                         │
│  THINKING ──(next_glance=done)──→ IDLE               │
│  THINKING ──(next_glance=fast/middle/long)──→ WAITING │
│  WAITING ──(interval elapsed)──→ THINKING             │
│  WAITING ──(notifier fires)─────→ THINKING            │
│                                                      │
│  在 THINKING 期间，外部通知被丢弃                      │
│  在 WAITING 期间，外部通知可中断等待并进入 THINKING      │
└──────────────────────────────────────────────────────┘
```

### 7.2 状态说明

| 状态 | 行为 | 外部通知处理 |
|------|------|-------------|
| IDLE | 等待 CombinedNotifier 唤醒 | 接受 |
| THINKING | fetch context → brain.think → execute actions → sync session | **丢弃** |
| WAITING | asyncio.sleep(next_glance interval)，通知可中断 | **接受并中断等待** |

### 7.3 next_glance 档位

LLM 在每轮响应中必须返回一个 `next_glance` 动作：

| 档位 | 间隔 | 语义 |
|------|------|------|
| `fast` | 5-10s | 正在对话，快速回看 |
| `middle` | 30-60s | 等待回复，中等节奏 |
| `long` | 60-120s | 慢节奏话题 |
| `done` | — | 结束关注，进入 IDLE，等下次外部唤醒 |

各档位上下限通过 `.env` 配置。

### 7.4 调度流程（单次 THINKING）

1. 从 `IMessageStore` 获取 cursor 之后的新消息
2. 调用 `brain.think(messages)` 获取 `BotAction` 列表
3. `ActionExecutor` 执行 send/reply 动作（next_glance 跳过）
4. 更新 cursor 到最新消息的时间戳
5. 等待 1 秒（MemoryBridge BackgroundTask 延迟）
6. 同步 session snapshot
7. 从 actions 中提取 `next_glance`，决定下一个状态

### 7.5 @提及检测

在 `Observer.on_message()` 中检查消息的 elements：
- `At.id == bot_user_id` → 触发 MentionNotifier
- `At.type == "all"` → 触发 MentionNotifier

仅在 Scheduler 处于 IDLE 状态时响应，WAITING 期间可中断等待，THINKING 期间直接丢弃。

### 7.6 冷启动

进程启动时没有上下文积累。ColdStartNotifier 在启动后统计消息数（预热阶段拉取的历史消息 + WebSocket 实时接收的），当数量达到 `context_window_size` 后触发一次调度器，之后永久休眠。这避免了启动后立即用空上下文去咨询 LLM。

## 八、预热流程

启动时 Bot 需要先积累上下文再开始唤起：

1. 通过 `IMessageSource.fetch_recent()` 拉取目标频道最近的历史消息
2. 存入 `IMessageStore`
3. 创建 MemoryBridge session
4. 设置 cursor 初始位置
5. 启动 WebSocket 监听 + session 同步看门狗 + 主循环

预热期间 WebSocket 已启动，实时消息同步存入。

## 九、配置项（`.env`）

```bash
# ── Satori ──
SATORI_BASE_URL=http://localhost:5600
SATORI_TOKEN=amadeus
SATORI_PLATFORM=qq
SATORI_BOT_USER_ID=

# ── MemoryBridge ──
MEMORY_BRIDGE_URL=http://localhost:8000
MEMORY_BRIDGE_TOKEN=

# ── 身份 ──
AGENT_ID=salieri-bot
AGENT_SESSION_ID=default

# ── 闹钟 (idle 唤醒，秒) ──
ALARM_MIN_INTERVAL=1800
ALARM_MAX_INTERVAL=10800

# ── next_glance 各档位 (秒) ──
NEXT_GLANCE_FAST_MIN=5
NEXT_GLANCE_FAST_MAX=10
NEXT_GLANCE_MIDDLE_MIN=30
NEXT_GLANCE_MIDDLE_MAX=60
NEXT_GLANCE_LONG_MIN=60
NEXT_GLANCE_LONG_MAX=120

# ── 上下文 ──
CONTEXT_WINDOW_SIZE=50
MAX_STORED_MESSAGES=500
SYNC_WATCHDOG_INTERVAL=300

# ── 提示词 ──
PERSONALITY_FILE=prompts/personality.md
INSTRUCTION_FILE=prompts/instruction.md

# ── LLM ──
LLM_MODEL=deepseek-chat
```

## 十、MVP 范围

MVP 仅实现最简链路，验证从接收消息到发送消息的完整通道：

**包含**：
- WebHook 接收消息事件 → 解析 → 持久化
- 闹钟 + @通知 Notifier 抽象 → 调度器状态机（IDLE/THINKING/WAITING）
- next_glance 档位控制回看节奏
- Satori 元素解析/序列化（仅核心元素：text, at, quote, img）
- Session 管理（创建/重建）

**不包含**（预留位置）：
- 完整元素库 → 先实现核心元素，其余元素模型预留
- Schedule 层的复杂策略 → 当前为简单 tick 响应
- 多频道支持 → 硬编码单频道
- 按钮/交互事件处理
- 消息编辑/撤回

## 十一、项目结构（终态）

```
Salieri/
├── .env.example
├── .gitignore
├── AGENTS.md
├── pyproject.toml
├── docs/
│   └── DESIGN.md                   # 本文档
├── prompts/
│   ├── personality.md              # 用户编写：Bot 人格描述
│   └── instruction.md             # 用户编写：Bot 行为指令 + 输出格式约束
├── src/
│   └── salieri/
│       ├── __init__.py
│       ├── main.py                 # 入口
│       ├── config.py               # pydantic-settings
│       ├── exceptions.py           # 自定义异常
│       ├── logging.py              # 结构化日志
│       │
│       ├── core/                   # 领域核心
│       │   ├── __init__.py
│       │   ├── ports.py            # 所有抽象接口 (ABC)
│       │   ├── message.py          # DomainMessage dataclass
│       │   ├── action.py           # BotAction dataclass
│       │   ├── observer.py         # 消息监听 → IMessageStore + @检测
│       │   ├── notifier.py         # INotifier + AlarmNotifier + MentionNotifier + CombinedNotifier
│       │   ├── scheduler.py        # 调度层状态机（IDLE/THINKING/WAITING）
│       │   ├── prompt.py           # 提示词构建
│       │   ├── brain.py            # LLM 调用 + 输出解析
│       │   └── actions.py          # 动作执行器
│       │
│       ├── adapters/               # 适配层
│       │   ├── __init__.py
│       │   ├── satori/
│       │   │   ├── __init__.py
│       │   │   ├── client.py       # IMessageSource + IMessageSink
│       │   │   ├── domain.py       # DomainMessage 构造（共享）
│       │   │   ├── elements.py     # 标准元素 dataclass
│       │   │   ├── parser.py       # 元素字符串 → 元素对象
│       │   │   ├── serializer.py   # 元素对象 → 元素字符串
│       │   │   └── ws_client.py    # WebSocket 事件接收
│       │   └── bridge/
│       │       ├── __init__.py
│       │       ├── client.py       # IBrain 实现
│       │       └── session.py      # Session 生命周期，实现 ISessionManager
│       │
│       ├── store/                  # 持久化适配
│       │   ├── __init__.py
│       │   └── message_store.py    # IMessageStore SQLite 实现
│       │
│       └── server/                 # 基础设施
│           ├── __init__.py
│           └── webhook.py          # FastAPI WebHook 路由
│
└── tests/
    ├── __init__.py
    ├── test_actions.py
    ├── test_alarm.py
    ├── test_architecture.py
    ├── test_brain.py
    ├── test_cursor.py
    ├── test_message_store.py
    ├── test_notifier.py
    ├── test_observer.py
    ├── test_parser.py
    ├── test_prompt.py
    ├── test_scheduler.py
    ├── test_serializer.py
    └── test_session.py
```

## 十二、开发阶段（精简后）

### Phase 1: 骨架 + 元素库（先跑通单元测试）
- `pyproject.toml`、`config.py`、`exceptions.py`、`logging.py`
- `core/ports.py`（所有接口）
- `core/message.py`、`core/action.py`（领域数据模型）
- `adapters/satori/elements.py`（核心元素）、`parser.py`、`serializer.py`
- 测试：元素解析/序列化

### Phase 2: 持久化 + WebHook（跑通消息接收链路）
- `store/message_store.py`（SQLite）
- `server/webhook.py`（FastAPI）
- `core/observer.py`
- 测试：消息存储 + WebHook 接收

### Phase 3: MemoryBridge 连接（跑通 LLM 调用链路）
- `adapters/bridge/client.py`（IBrain）
- `adapters/bridge/session.py`
- `core/prompt.py`
- `core/brain.py`
- `core/actions.py`
- `adapters/satori/client.py`（IMessageSink）
- 测试：prompt 构建 + Brain → BotAction + 发送
- prompts/ 模板文件（personality.md + instruction.md）
- **本阶段完成后：完整链路可手动触发跑通**

### Phase 4: 唤起引擎 + 预热（跑通自主唤起）
- `core/notifier.py`（INotifier, AlarmNotifier, MentionNotifier, CombinedNotifier）
- `core/scheduler.py`（调度层状态机）
- `main.py`（组装所有组件）
- `adapters/satori/client.py`（IMessageSource：message.list）
- `adapters/satori/ws_client.py`（WebSocket 事件接收）
- `adapters/satori/domain.py`（DomainMessage 构造，HTTP 与 WS 共享）
- 测试：notifier + scheduler 状态机 + 集成测试

### Phase 5: 扩展（非 MVP）
- 调度层复杂策略（响应 @、突发检测）
- 多频道支持
- 按钮/交互事件

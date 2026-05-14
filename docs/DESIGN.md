# Salieri — 设计文档

## 一、项目定位

Salieri 是一个 QQ 群聊 Bot 的**自主唤起网关**。它作为 Satori 协议与 MemoryBridge 之间的中间层：

- **不被动回复**：Bot 不由 @提及触发，而是通过随机计时器自主决定何时观察群聊、何时发言。
- **不做推理**：Bot 的"大脑"完全由 MemoryBridge 提供（LLM 调用 + 记忆检索）。
- **只做管道**：接收消息 → 解析 → 持久化 → 构建提示词 → 发送 MemoryBridge → 解析动作 → 发送消息。

```
┌──────────┐    ┌──────────────┐    ┌──────────────┐    ┌──────────┐
│   QQ     │───→│ Satori 适配器 │───→│   Salieri    │───→│MemoryBridge│
│          │←───│ (localhost:   │←───│  (WebHook +   │←───│ (LLM+记忆) │
│          │    │   5600)       │    │   唤起引擎)   │    │(localhost: │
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
  │   │   ├── models.py         # Satori 资源对象
  │   │   ├── elements.py       # 标准元素 dataclass
  │   │   ├── parser.py         # 元素字符串 → 元素对象
  │   │   └── serializer.py     # 元素对象 → 元素字符串
  │   └── bridge/               # MemoryBridge 适配
  │       ├── client.py         # HTTP 客户端，实现 IBrain
  │       └── session.py        # Session 生命周期管理
  │
  ├── core/                     # 领域核心：不依赖外部协议/框架
  │   ├── ports.py              # 所有接口定义 (ABC)
  │   ├── observer.py           # 消息监听 → 存入 IMessageStore
  │   ├── evoker.py             # 唤起引擎（依赖 ITimer + IBrain + IPromptBuilder）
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
{"type":"send","content":"消息文本","mention_ids":["user_id1"]}
{"type":"reply","content":"回复文本","target_id":"msg_abc","mention_ids":[]}
```

对应领域模型：

```python
@dataclass
class BotAction:
    type: Literal["send", "reply", "silent"]
    content: str           # 纯文本
    target_id: str | None  # reply 时的消息 ID
    mention_ids: list[str] # @提及的用户 ID 列表
```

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

本地需持久化发给 MemoryBridge 的历史 exchange（用于 session 丢失后重建）：

```sql
CREATE TABLE IF NOT EXISTS bridge_exchanges (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    role         TEXT NOT NULL,     -- 'user' | 'assistant'
    content      TEXT NOT NULL,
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
    async def get_range(self, start: float, end: float) -> list[DomainMessage]: ...
    async def prune(self, keep: int) -> int: ...  # 裁剪，保留最近 N 条

class IMessageSource(ABC):
    """消息来源（接收侧）"""
    async def fetch_recent(self, channel_id: str, limit: int) -> list[DomainMessage]: ...

class IMessageSink(ABC):
    """消息发送（发送侧）"""
    async def send(self, channel_id: str, content: str, referrer: dict | None) -> str: ...
    # 返回 sent message_id

class IBrain(ABC):
    """LLM 大脑"""
    async def consult(
        self, system_prompt: str, user_context: str
    ) -> list[BotAction]: ...
    # 内部处理 session 管理 + MemoryBridge 调用 + 输出解析

class IPromptBuilder(ABC):
    """提示词构建"""
    def build(self, context: list[DomainMessage]) -> tuple[str, str]: ...
    # 返回 (system_prompt, user_context)

class ITimer(ABC):
    """计时器抽象"""
    async def sleep(self, seconds: float) -> None: ...

class IChannelSelector(ABC):
    """群聊选择策略"""
    def select_targets(self) -> list[tuple[str, str]]: ...
    # 返回 [(guild_id, channel_id), ...]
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

行为指令模板从 `instruction.md` 读取（不再硬编码在代码中）。`instruction.md` 包含输出格式说明等。

### 6.2 `core/brain.py` — 大脑

职责：组合 prompt → IBrain → 解析 → BotAction。

流程：
1. `prompt.build(context)` → `(system, user)`
2. `brain.consult(system, user)` → `list[BotAction]`
3. 返回 BotAction 列表

不在此层处理 session 管理——session 管理由 `bridge/session.py` 内部封装。

### 6.3 `core/actions.py` — 动作执行器

职责：将 BotAction 翻译为 IMessageSink 调用。

| BotAction.type | IMessageSink 行为 |
|---------------|-------------------|
| `silent` | 无操作 |
| `send` | `send(channel_id, content_with_mentions, referrer=None)` |
| `reply` | `send(channel_id, content_with_mentions, referrer={message_id: target_id})` |

其中 `content_with_mentions` 将 `mention_ids` 转换为 `<at id="xxx"/>` 元素拼接。

### 6.4 `core/observer.py` — 消息监听

职责：接收 DomainMessage，存入 IMessageStore。

- 由 WebHook 适配器驱动（不是主动拉取）
- 每次收到消息事件，转为 DomainMessage，调用 `IMessageStore.save()`
- WebHook 事件中识别目标频道（由 IChannelSelector 判断是否需要处理）

### 6.5 `adapters/satori/client.py` — Satori HTTP 客户端

实现 `IMessageSource` + `IMessageSink`：

- `fetch_recent()`: 调用 `POST /message.list`，解析返回的消息列表
- `send()`: 调用 `POST /message.create`，附加 referrer（被动请求）

必要请求头：`Authorization: Bearer {token}`, `Satori-Platform: {platform}`, `Satori-User-ID: {bot_user_id}`

### 6.6 `adapters/bridge/session.py` — Session 管理

职责：
- 维护单一 `agent_id` + `session_id`（配置项）
- `ensure_session()`: 如果没有 session，创建；如果 404，从本地 exchange 重建
- 重建方式：读取 `bridge_exchanges` 表中最近的 exchange，作为 `initial_messages` 调用 `POST /v1/sessions`
- 会话重建过程对 core 层透明

### 6.7 `adapters/bridge/client.py` — MemoryBridge HTTP 客户端

实现 `IBrain`：

- `consult()`:
  1. `session.ensure_session()`
  2. 调用 `POST /v1/chat/completions`
  3. 解析响应文本为 `list[BotAction]`（按行 JSON 解析）
  4. 将本次 exchange 存入本地 `bridge_exchanges` 表（user+assistant pair）
  5. 返回 BotAction 列表

请求中不使用流式（`stream=false`），Bot 不需要打字机效果。

### 6.8 `server/webhook.py` — WebHook 接收

FastAPI 路由：`POST /satori/events`

- 验证 `Authorization: Bearer {token}` 请求头
- 验证 `Satori-Opcode: 0`（EVENT）
- 仅处理 `type: "message-created"` 事件
- 提取事件字段 → 构造 DomainMessage → 提交给 Observer
- 不做任何业务判断

## 七、唤起引擎

### 7.1 双级随机计时器

```
长期计时器 (30~120 min 随机)
    ↓ 触发
进入活跃窗口 (5~15 min 随机)
    ↓
短期计时器1 (30~180s 随机) → 唤起 LLM → 执行动作 → 
短期计时器2 (30~180s 随机) → 唤起 LLM → 执行动作 → ...
    ↓ 窗口结束
回到长期计时器等待
```

### 7.2 唤起流程

1. 短期计时器触发
2. 从 `IMessageStore` 获取最近 `CONTEXT_WINDOW_SIZE` 条消息
3. 调用 `core/brain.py` 获取 `BotAction` 列表
4. 调用 `core/actions.py` 依次执行动作
5. 若窗口未结束，重新设定下一个短期计时器

## 八、预热流程

启动时 Bot 需要先积累上下文再开始唤起：

1. 通过 `IMessageSource.fetch_recent()` 拉取目标频道最近的历史消息
2. 存入 `IMessageStore`
3. 等待消息数量达到 `CONTEXT_WINDOW_MIN`
4. 创建 MemoryBridge session（带上近期 exchange）
5. 启动唤起引擎

预热期间 WebHook 已启动，实时消息同步存入。

## 九、配置项（`.env`）

```bash
# ── Satori ──
SATORI_BASE_URL=http://localhost:5600
SATORI_TOKEN=amadeus
SATORI_PLATFORM=qq
SATORI_BOT_USER_ID=

# ── Salieri WebHook ──
SALIERI_HOST=0.0.0.0
SALIERI_PORT=5700
SALIERI_WEBHOOK_TOKEN=

# ── MemoryBridge ──
MEMORY_BRIDGE_URL=http://localhost:8000
MEMORY_BRIDGE_TOKEN=

# ── 身份 ──
AGENT_ID=salieri-bot
AGENT_SESSION_ID=default

# ── 唤起 ──
EVOCATION_LONG_MIN=1800
EVOCATION_LONG_MAX=7200
EVOCATION_WINDOW_MIN=300
EVOCATION_WINDOW_MAX=900
EVOCATION_SHORT_MIN=30
EVOCATION_SHORT_MAX=180

# ── 上下文 ──
CONTEXT_WINDOW_SIZE=50
CONTEXT_WINDOW_MIN=10
MAX_STORED_MESSAGES=500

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
- 手动触发（或简单定时器）→ 构建提示词 → MemoryBridge 调用 → 解析动作 → 发送消息
- Satori 元素解析/序列化（仅核心元素：text, at, quote, img）
- Session 管理（创建/重建）

**不包含**（预留位置）：
- 双级随机计时器 → 用简单定时器或手动触发代替
- 完整元素库 → 先实现核心元素，其余元素模型预留
- 预热逻辑 → 直接用 message.list 获取一次
- IChannelSelector 策略封装 → 硬编码单频道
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
│       │   ├── observer.py         # 消息监听 → IMessageStore
│       │   ├── evoker.py           # 唤起引擎
│       │   ├── prompt.py           # 提示词构建
│       │   ├── brain.py            # LLM 调用 + 输出解析
│       │   └── actions.py          # 动作执行器
│       │
│       ├── adapters/               # 适配层
│       │   ├── __init__.py
│       │   ├── satori/
│       │   │   ├── __init__.py
│       │   │   ├── client.py       # IMessageSource + IMessageSink
│       │   │   ├── models.py       # Satori 资源 dataclass
│       │   │   ├── elements.py     # 标准元素 dataclass
│       │   │   ├── parser.py       # 元素字符串 → 元素对象
│       │   │   └── serializer.py   # 元素对象 → 元素字符串
│       │   └── bridge/
│       │       ├── __init__.py
│       │       ├── client.py       # IBrain 实现
│       │       └── session.py      # Session 生命周期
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
    ├── test_elements.py
    ├── test_parser.py
    ├── test_serializer.py
    ├── test_observer.py
    ├── test_prompt.py
    ├── test_brain.py
    ├── test_actions.py
    ├── test_message_store.py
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
- `core/evoker.py`（双级计时器）
- `main.py`（组装所有组件）
- `adapters/satori/client.py`（IMessageSource：message.list）
- 测试：唤起引擎集成测试

### Phase 5: 扩展（非 MVP）
- 完整元素库（所有标准元素）
- IChannelSelector 策略封装
- 按钮/交互事件
- 多频道支持

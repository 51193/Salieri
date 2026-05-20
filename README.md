# Salieri

QQ 群聊 Bot 的自主唤起网关。作为 Satori 协议与 MemoryBridge 之间的中间层，通过闹钟 + 调度双层结构自主决定何时观察群聊并发言，而非被动等待 @提及。

## 架构

```
┌──────────┐    ┌──────────────┐    ┌──────────────┐    ┌──────────────┐
│   QQ     │───→│ Satori 适配器 │───→│   Salieri    │───→│ MemoryBridge │
│          │←───│ (localhost:   │←───│ (闹钟+调度)   │←───│ (LLM + 记忆)  │
│          │    │   5600)       │    │              │    │ (localhost:  │
└──────────┘    └──────────────┘    └──────────────┘    │   8000)      │
                                                         └──────────────┘
```

Salieri 的职责是"管道"，不做推理：

1. **接收** — 通过 WebSocket 接收 Satori 推送的群聊消息
2. **持久化** — 将消息存入本地 SQLite 数据库
3. **唤起** — 闹钟定时触发调度层，调度层决定是否调用 MemoryBridge 获取 LLM 响应
4. **执行** — 解析 LLM 结构化输出，通过 Satori 向群聊发送/回复消息

详细设计文档见 [`docs/DESIGN.md`](docs/DESIGN.md)。

## 快速开始

> **二进制用户**：从 [GitHub Releases](https://github.com/51193/Salieri/releases) 下载 `salieri.pyz` 即可运行，无需克隆源码。详见 [从 Release 安装](#从-release-安装)。

### 环境要求

- Python 3.11+
- 已部署并运行的 [Satori](https://satori.chat) 和 [MemoryBridge](https://github.com/51193/MemoryBridge)

### 1. 安装

```bash
git clone https://github.com/51193/Salieri
cd Salieri

# 安装 uv 包管理器（如已安装可跳过）
curl -LsSf https://astral.sh/uv/install.sh | sh
source $HOME/.local/bin/env

# 安装项目依赖
uv sync
```

### 2. 初始化

```bash
bash scripts/setup.sh
```

该脚本会：
- 从 `.env.example` 复制生成 `.env`（如不存在）
- 创建本地 SQLite 数据库

也可以手动执行：

```bash
uv run salieri --init    # 创建模板文件 + 数据库 + 注册 MemoryBridge token
```

### 3. 配置

编辑 `.env` 文件，填入连接信息：

```env
# Satori 协议服务器地址
SATORI_BASE_URL=http://localhost:5600
SATORI_TOKEN=your-satori-token
SATORI_BOT_USER_ID=your-bot-qq-id

# MemoryBridge 地址
MEMORY_BRIDGE_URL=http://localhost:8000
MEMORY_BRIDGE_ADMIN_TOKEN=your-admin-token

# LLM 配置（DeepSeek 示例）
LLM_BASE_URL=https://api.deepseek.com
LLM_API_KEY=your-deepseek-api-key
LLM_MODEL=deepseek-chat
```

所有配置项详见 [`.env.example`](.env.example)。

### 4. 配置提示词

Bot 的行为由三个提示词文件定义：

```bash
# prompts/personality.md  — Bot 人格描述
# prompts/instruction.md  — 行为指令 + 输出格式约束
# prompts/memory.md       — 记忆提取指令（传给 MemoryBridge 的 Mem0）
```

这三个文件是**必需的**，缺失任何一个都会导致启动失败。`--init` 会自动创建缺失的文件。
Salieri 在每次唤起时重新读取（支持在线热更新）。

上下文格式约定：
- 以 `[@]` 开头的行——这条消息 @ 了你（需优先回复）
- 以 `>>` 开头的行——你自己发送的消息（无需回复）

### 5. 启动

```bash
uv run salieri
```

启动后 Salieri 会：
1. 加载 MemoryBridge 配置，验证 service token
2. 从 Satori 拉取最近消息作为热机数据
3. 启动 WebSocket 监听
4. 闹钟按配置间隔触发，调度层检查新消息并决定是否唤起 LLM

## 从 Release 安装

从 [GitHub Releases](https://github.com/51193/Salieri/releases) 下载 `salieri.pyz`。

```bash
mkdir -p /opt/salieri && cd /opt/salieri
wget https://github.com/51193/Salieri/releases/latest/download/salieri.pyz
python3 salieri.pyz --init    # 创建模板文件 + 初始化
# 编辑 .env 填入配置
python3 salieri.pyz           # 启动
```

`.pyz` 文件自带所有 Python 依赖，只需系统安装 Python 3.11+。

## 唤起机制

Salieri 采用**闹钟 + 调度双层结构**：

```
┌─ AlarmClock (闹钟层) ────────────────────┐
│  随机间隔 [ALARM_MIN, ALARM_MAX] 秒触发   │
│  未来可扩展：睡觉时间、活跃时段等           │
│         ↓ tick                            │
│  ┌─ Scheduler (调度层) ───────────────┐  │
│  │  当前：每次 tick 都触发一次 LLM 请求  │  │
│  │  未来：自行决定说话频率、响应 @、     │  │
│  │  突发检测、LLM 设置下次检查时间等     │  │
│  └────────────────────────────────────┘  │
└─────────────────────────────────────────┘
```

- **闹钟层**：纯粹的时间通知者，不关心调度逻辑。未来可扩展复杂定时策略（如夜间静默）。
- **调度层**：决定何时说话、说什么。目前简单地响应每次 tick，未来将成为复杂的策略引擎。

每次唤起时，Salieri 将最近 N 条消息（可配置 `CONTEXT_WINDOW_SIZE`）作为上下文，附加在提示词中一起发送给 MemoryBridge。

LLM 通过结构化 JSONL 输出决定行为：

```jsonl
{"type":"send","content":"大家好，今天天气不错"}
{"type":"reply","content":"说得对","target_id":"msg_abc123"}
{"type":"silent"}
```

- `send` — 向群聊发送新消息
- `reply` — 回复指定消息
- `silent` — 不发言（本次激活但不打扰）

## 配置参考

| 环境变量 | 默认值 | 说明 |
|----------|--------|------|
| `SATORI_BASE_URL` | `http://localhost:5600` | Satori 服务器地址 |
| `SATORI_TOKEN` | — | Satori 认证 Token |
| `MEMORY_BRIDGE_URL` | `http://localhost:8000` | MemoryBridge 地址 |
| `AGENT_ID` | `salieri-bot` | Bot 身份标识 |
| `AGENT_SESSION_ID` | `default` | 会话标识 |
| `ALARM_MIN_INTERVAL` | `10` | 闹钟最小间隔（秒） |
| `ALARM_MAX_INTERVAL` | `10` | 闹钟最大间隔（秒） |
| `CONTEXT_WINDOW_SIZE` | `50` | 每次唤起携带的消息数上限 |
| `MAX_STORED_MESSAGES` | `500` | 本地数据库保留的最大消息数 |
| `SYNC_WATCHDOG_INTERVAL` | `300` | 会话同步看门狗间隔（秒） |
| `PERSONALITY_FILE` | `prompts/personality.md` | 人格描述文件路径 |
| `INSTRUCTION_FILE` | `prompts/instruction.md` | 行为指令文件路径 |
| `LLM_MODEL` | `deepseek-chat` | 传递给 MemoryBridge 的模型名 |
| `DB_PATH` | `data/salieri.db` | SQLite 数据库路径 |

## 开发

```bash
uv sync --extra dev         # 安装开发依赖
uv run mypy src/             # 类型检查
uv run ruff check src/ tests/  # Lint
uv run pytest -v             # 运行测试
```

或使用统一构建脚本：

```bash
bash scripts/build.sh --check   # 一键：依赖 + 类型检查 + lint + 测试
bash scripts/build.sh --build   # 构建 .pyz 打包文件
```

## 项目结构

```
src/salieri/
├── __init__.py          # 版本号
├── main.py              # 入口（--init / --version / 默认启动）
├── config.py            # 配置（pydantic-settings）
├── exceptions.py        # 异常层级
├── logging.py           # 结构化日志
├── core/                # 领域核心（不依赖框架/协议）
│   ├── ports.py         # 抽象接口 (ABC)
│   ├── message.py       # DomainMessage 数据类
│   ├── action.py        # BotAction 数据类
│   ├── observer.py      # 消息监听 → 持久化
│   ├── alarm.py         # 闹钟（随机间隔 tick 生成器）
│   ├── scheduler.py     # 调度层（决定何时说话）
│   ├── prompt.py        # 提示词构建
│   ├── brain.py         # MemoryBridge 调用 + JSONL 解析
│   ├── actions.py       # BotAction → 消息发送
│   └── cursor.py        # 消息游标
├── adapters/            # 外部协议适配
│   ├── satori/          # Satori 协议
│   │   ├── client.py    # HTTP 客户端
│   │   ├── ws_client.py # WebSocket 事件接收
│   │   ├── elements.py  # 元素对象 (28 种)
│   │   ├── parser.py    # 字符串 → 元素对象
│   │   └── serializer.py # 元素对象 → 字符串
│   └── bridge/          # MemoryBridge 适配
│       ├── client.py    # HTTP 客户端
│       └── session.py   # 会话生命周期
└── store/               # 持久化
    └── message_store.py # SQLite 实现
```

## 许可

Apache 2.0

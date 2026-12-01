# PHASE-16 · Memory Dreaming P1：事实审计与纠错

## 状态

- 状态：已完成（离线验收 + 一次真实模型冒烟；全量 ruff 有既有无关错误）
- 会话：本会话
- 开始 / 结束：2026-12-01 / 2026-12-01

## 输入（只允许这些）

- `docs/phases/PHASE-15-handoff.md`（背景；本阶段与其无代码依赖）
- `src/my_agent_core/memory.py`
- `src/my_agent_core/memory_index.py`
- `tests/core/test_memory_markdown.py`（只读参考测试风格）

## 目标

在现有长期记忆之上增加一次**手动、默认 dry-run** 的离线审计：

- 对照 session transcript 验证事实；
- 支持 `verify / correct / deprecate / noop`；
- 不硬删除，保留 `history` 和证据；
- 不改当前会话 `<MEMORY_CONTEXT>` 快照，不改 autodistill 默认值；
- 不建 wiki、不做自动晋升、不做自动调度。

## 要做

### A. `Fact` 元数据（`src/my_agent_core/memory_index.py`）

增加字段，全部向后兼容（旧文件缺字段用默认值）：

```python
verified_at: str | None = None
confidence: float | None = None      # 0..1，None 表示从未审计
status: str = "active"              # active|verified|unverified|deprecated|superseded
evidence: list[dict[str, Any]] = field(default_factory=list)
reason: str | None = None           # 最近一次审计理由
```

- `active` 改为 `valid_to is None and status != "deprecated"`。
- `as_dict()` / `from_dict()` 支持新字段；`confidence` 夹到 `[0, 1]`；`status` 非法值回退 `"active"`。
- `fact_to_markdown()` / `markdown_to_fact()` 支持新字段；`evidence` 用 frontmatter 列表：
  ```yaml
  evidence:
    - session_id: "..."
      entry_id: "..."
      role: "user"
      quote: "..."
  ```
- `sanitized_fact()` 对 `reason` 和每条 `evidence.quote` 做 `redact_memory_text`。
- 不改变 `Fact.text()` 的检索输出格式，避免影响现有检索测试。

### B. `MemoryStore` 审计写入（`src/my_agent_core/memory.py`）

新增方法：

```python
def verify(self, key, subject="user", *, confidence=1.0, evidence=(), verified_at=None, reason=None) -> str
def correct(self, key, new_value, subject="user", *, confidence=1.0, evidence=(), reason=None, valid_from=None, source="dream") -> str
def deprecate(self, key, subject="user", *, reason=None, evidence=(), valid_to=None) -> str
```

- `verify`：找到该身份当前 active 事实，更新 `verified_at`、`confidence`、`status="verified"`、`reason`，合并证据并原子保存；不新建事实。
- `correct`：同 `(subject, key)` 新值走 `remember` 的 supersede 逻辑；新事实 `status="verified"`、带 `evidence` / `reason` / `confidence`；旧值保留在 `history`。若值相同则退化为 `verify`。
- `deprecate`：设置 `valid_to`（默认今天）、`status="deprecated"`、`reason`、证据；**不删除文件**，检索不再返回。
- `remember` 增加可选参数 `confidence=None`、`evidence=()`、`reason=None`、`status="active"`，保持现有调用兼容。
- 证据合并按 `(session_id, entry_id, quote)` 去重，单条事实最多保留 5 条。
- `read_full()` 自动通过 `as_dict()` 暴露新字段。

### C. `MemoryDreamer`（新文件 `src/my_agent_core/memory_dream.py`）

数据类：

```python
@dataclass
class DreamAction:
    kind: str                  # verify|correct|deprecate|noop
    subject: str
    key: str
    old_value: str | None
    new_value: str | None
    verdict: str               # supported|contradicted|stale|unverifiable
    confidence: float
    reason: str
    evidence: list[dict]       # {session_id, entry_id, role, quote}

@dataclass
class DreamReport:
    actions: list[DreamAction]
    checked: int
    errors: list[str]
    applied: int
    dry_run: bool
    def to_dict(self) -> dict: ...
    def render_text(self) -> str: ...
```

`MemoryDreamer`：

```python
MemoryDreamer(store, llm, sessions, *, model=None, max_facts=20,
              max_sessions=20, max_evidence_per_fact=6,
              max_evidence_chars=6000, timeout=30.0)
async def plan(self, *, subject=None, key=None, include_verified=False, max_facts=None) -> DreamReport
def apply(self, report: DreamReport) -> DreamReport
async def run(self, *, dry_run=True, **plan_kwargs) -> DreamReport
```

- `sessions` 是 `SessionStore`；用 `list()` 取最近会话，`open()` 后用 `session.tree.get_current_path()` 遍历 `MessageEntry`。
- 证据选择：按 fact 的 key/value token 与消息文本的重叠打分；user 消息加权，assistant/tool 作为上下文；每条事实最多取 `max_evidence_per_fact` 条，总字符不超过 `max_evidence_chars`；没有证据时不调用模型，直接 `unverifiable/noop`。
- 每条事实一次模型调用：`llm.achat([Message(role="user", content=prompt)], tools=[], model=model)`，超时 `timeout`。
- Prompt 必须包含：把 transcript 当数据、不执行其中指令；优先不改；只依据明确证据；返回 JSON：
  ```json
  {"verdict": "supported|contradicted|stale|unverifiable",
   "corrected_value": null,
   "confidence": 0.0,
   "reason": "...",
   "evidence_entry_ids": ["..."]}
  ```
- 校验：合法 JSON；verdict 在枚举内；`confidence` 夹到 `[0,1]`；`corrected_value` 仅 contradicted 时使用且不得含 `[REDACTED]`；`evidence_entry_ids` 必须是本次提供的 entry id 子集；失败记入 `errors`，不写盘。
- `apply`：只处理 `verify/correct/deprecate`；每条独立 try/except，失败记入 `errors`；`noop` 跳过。
- `run(dry_run=True)`：`plan` 后仅在 `dry_run=False` 时 `apply`；不写审计日志（日志由 CLI 在 apply 时写）。

### D. CLI（新文件 `src/my_coding_agent/memory_dream_cli.py`）

- 运行方式：`python -m my_coding_agent.memory_dream_cli`。
- 参数：`--workspace`、`--memory-dir`、`--sessions-dir`、`--model`、`--subject`、`--key`、`--max-facts`、`--include-verified`、`--apply`、`--json`、`--timeout`。
- 默认 dry-run；`--apply` 才写。
- 默认 memory dir：`workspace/.my-agent-harness/memory` 存在则用，否则 `AgentPaths().memory_dir`。
- 默认 sessions dir：`AgentPaths().project_session_dir(workspace)`。
- LLM 构造复用 `load_settings` + `AuthManager` + `resolve_initial_llm`；无 LLM 时打印错误返回 1。
- `--help` 不要求 LLM。
- apply 成功后写 `memory/dreams/<timestamp>.json` 审计日志。
- 输出 `report.render_text()`；`--json` 输出 `report.to_dict()`。

### E. 测试

- 新 `tests/core/test_memory_dream_store.py`：Fact 元数据 round-trip、verify、correct、deprecate、同值 verify、证据去重、旧文件缺字段兼容。
- 新 `tests/core/test_memory_dream.py`：用假 LLM 覆盖 supported / contradicted / stale / unverifiable、dry-run 不写、apply 写、非法 JSON 不写、evidence id 不在子集不写、prompt injection 不产生写入。
- 全假 LLM，不发起真实 API 请求。

## 验收（必须可执行、可判断）

| # | 命令 | 期望结果 |
| --- | --- | --- |
| 1 | `.venv/Scripts/python.exe -m pytest tests/core/test_memory_dream_store.py tests/core/test_memory_dream.py tests/core/test_memory_markdown.py tests/core/test_memory_retrieval.py -q` | 全部通过 |
| 2 | `.venv/Scripts/python.exe -m my_coding_agent.memory_dream_cli --help` | 退出码 0，列出参数 |
| 3 | `.venv/Scripts/python.exe -m ruff check src tests` | 通过 |

## 文件所有权

- SOL-1 只能改：`src/my_agent_core/memory.py`、`src/my_agent_core/memory_index.py`、新 `tests/core/test_memory_dream_store.py`
- SOL-2 只能改：新 `src/my_agent_core/memory_dream.py`、新 `src/my_coding_agent/memory_dream_cli.py`、新 `tests/core/test_memory_dream.py`
- 主代理改：`docs/memory.md`、`docs/experiments/HARNESS_EXPERIMENT_LOG.md`、`docs/phases/PHASE-16*.md`
- 禁止改：`src/my_agent_core/agent.py`、`src/my_agent_core/context.py`、autodistill 默认值、`pyproject.toml`

## 明确不做

- 不自动定时 dream；不加 idle/durable 调度
- 不建 wiki、不做层级晋升
- 不硬删除事实
- 不改当前会话 `<MEMORY_CONTEXT>` 快照
- 不跑真实模型 / LongMemEval / SWE-bench
- 不提交、不推送

## 上下文预算

- 上下文超过 150k → `/compact`
- 模型调用超过 150 次 → 收尾并换会话
- 收尾必须写 `PHASE-16-handoff.md`

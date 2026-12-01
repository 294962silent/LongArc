# PHASE-16 handoff

## 一句话结论

P1 已实现并通过离线验收 + 一次真实模型冒烟：新增手动、默认 dry-run 的 `MemoryDreamer`，可对照 session transcript 对 active facts 做 `verify / correct / deprecate / noop`，`--apply` 才写并生成审计日志。**真实模型只做了 3 条事实的单次机制验证，未跑 LongMemEval / SWE-bench**；全量 `ruff check src tests` 仍受 7 个既有无关错误影响。

## 改了哪些文件

```text
$ git diff --stat -- src/my_agent_core/memory.py src/my_agent_core/memory_index.py
 src/my_agent_core/memory.py       | 164 +++++++++++++++++++++++++++++++++++++-
 src/my_agent_core/memory_index.py |  98 ++++++++++++++++++++++-
 2 files changed, 257 insertions(+), 5 deletions(-)

$ git status --short -- <本阶段文件>
 M src/my_agent_core/memory.py
 M src/my_agent_core/memory_index.py
?? src/my_agent_core/memory_dream.py
?? src/my_coding_agent/memory_dream_cli.py
?? tests/core/test_memory_dream.py
?? tests/core/test_memory_dream_store.py
?? docs/phases/PHASE-16.md
?? docs/memory.md
 M docs/experiments/HARNESS_EXPERIMENT_LOG.md
```

说明：`docs/experiments/HARNESS_EXPERIMENT_LOG.md` 在本阶段开始前已有未提交修改；本阶段只在末尾追加了 `E-MEMORY-DREAM-P1` 一节。未提交、未推送。

## 验收对照

| # | 命令 | 实际输出 / 结果 |
| --- | --- | --- |
| 1 | `.venv/Scripts/python.exe -m pytest tests/core/test_memory_dream.py tests/core/test_memory_dream_store.py tests/core/test_memory_markdown.py tests/core/test_memory_retrieval.py -o addopts="" -q` | `49 passed in 1.27s` |
| 2 | `.venv/Scripts/python.exe -m my_coding_agent.memory_dream_cli --help` | 退出码 0；列出 `--workspace/--memory-dir/--sessions-dir/--model/--subject/--key/--max-facts/--max-sessions/--max-evidence-chars/--timeout/--include-verified/--apply/--json` |
| 3 | `.venv/Scripts/python.exe -m ruff check src/my_agent_core/memory.py src/my_agent_core/memory_index.py src/my_agent_core/memory_dream.py src/my_coding_agent/memory_dream_cli.py tests/core/test_memory_dream.py tests/core/test_memory_dream_store.py` | `All checks passed!` |
| 4 | `.venv/Scripts/python.exe -m pytest tests/core/test_memory*.py tests/core/test_agent.py -o addopts="" -q` | `135 passed in 3.69s` |
| 5 | 临时目录假 LLM 冒烟：`MemoryDreamer.run(dry_run=True)` → `run(dry_run=False)` | `smoke ok: correct applied= 1`；dry-run 不改 active value，apply 后 `PostgreSQL → MySQL` |
| 6 | 真实模型：`python -m my_coding_agent.memory_dream_cli --workspace <temp> --memory-dir <temp>/memory --sessions-dir <temp>/sessions --max-facts 10 --max-sessions 5 --timeout 90 --json`，再加 `--apply` | dry-run：`checked=3, applied=0, errors=0`，actions `correct/noop/verify`；apply：`applied=2, errors=0`；`database PostgreSQL→MySQL`（history 保留，verified 0.98），`test_framework` verified 0.99，`editor` noop；审计日志生成 |

**全量 ruff 的额外事实**：`ruff check src tests` 失败，7 个错误全部在 `tests/experiments/test_context_cache.py`（1×F401、3×E402、3×E741），与本阶段文件无关；未顺手修无关文件。

## 关键实现

- `Fact` 新增 `verified_at / confidence / status / evidence / reason`，Markdown frontmatter 兼容旧文件；`active = valid_to is None and status != "deprecated"`。
- `MemoryStore` 新增 `verify / correct / deprecate / active_facts`；`remember` 增加可选审计参数；`correct` 复用 supersede + `history`，同值退化为 `verify`；`correct` 会写 `verified_at`，避免下一轮重复审计。
- `MemoryDreamer` 只读最近 `max_sessions` 个 session 的当前分支 transcript；证据按词法重叠打分，user 加权；无证据不调用模型；模型返回 JSON，校验 verdict/confidence/`evidence_entry_ids` 子集；apply 逐条隔离失败，不删除事实。
- CLI 默认 dry-run；`--apply` 写 `memory/dreams/<timestamp>.json`；复用 `resolve_initial_llm` 和 `AgentPaths`，不新增依赖、不改 `pyproject.toml`。

## 遗留问题 / 坑

- **真实模型只做了单次冒烟**：`openai/deepseek-v4.1-flash` 在临时 workspace 上跑通 3 条事实（correct/noop/verify，dry-run + apply），但只 1 次运行；未验证不同模型、不同 prompt、复杂/冲突证据下的稳定性与误判率，也未跑 LongMemEval / SWE-bench。
- **没有跨进程锁**：`--apply` 不应与活跃 Agent 并发写同一个 memory 目录；当前没有 `.dream.lock`。
- **证据选择是词法重叠**：语义改写、长消息中段、只出现在中间会话的事实可能选不到，退化为 `noop`。
- **没有自动调度 / wiki / 层级晋升**：这属于后续阶段；当前不自动运行，不改 frozen `<MEMORY_CONTEXT>`。
- **`read_full()` 只返回 active 事实**：`deprecated` 事实文件保留，但 `memory_read` 不会返回；审计需直接读 Markdown 或后续加显式 API。
- **prompt injection 残余风险**：证据白名单 + 值校验能挡住伪造 entry id；若模型服从注入且引用真实 entry id，仍可能写入，需要人工 dry-run 复核。
- **全量 ruff 基线失败**：见上，与本阶段无关。

## 下阶段输入

- 本文件
- `docs/phases/PHASE-16.md`
- 需要额外读的文件（≤3 个）：
  - `src/my_agent_core/memory_dream.py`
  - `src/my_agent_core/memory_distillation.py`
  - `tests/core/test_memory_dream.py`

建议下一阶段 P2：把 autodistill 的“直接写 facts”改成“候选队列”，由 dreaming 做 `candidate → fact` 的确认；同时补 key alias / 重复合并。不要在本阶段基础上直接自动跑 dreaming。

## 明确不要做

- 不要重跑本阶段已通过的验证
- 不要回退本阶段的改动
- 不要自动开启 dreaming / 不要每轮调用模型
- 不要硬删除事实或清理旧 Markdown

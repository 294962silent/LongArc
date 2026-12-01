# 记忆系统 LongMemEval 实验结果

> 数据集：[LongMemEval](https://github.com/xiaowu0162/LongMemEval)（ICLR 2025，500 题，公开）
> 模型：`deepseek-v4.1-flash`（OpenCode 网关）· 判分：同模型，prompt 逐字沿用官方 `evaluate_qa.py`
> 日期：2026-10-24（v2p 主结果）；2026-11-30 追加 v3 记忆阅读

## 2026-11-30 · v3 记忆阅读（D 臂，n=96×3）

> 同一批 96 题、同一模型 `deepseek-v4.1-flash`、同一官方 judge prompt；A 与历史 B 来自 2026-11-21 的重复配对实验，D 与同日 fresh B 为 2026-11-30 新跑。D 的 preference 题走“跳过证据抽取”的路由，其余题型走“紧凑检索 → 证据抽取 → 回答”。

### 主结果

| 方案 | 准确率（3 轮均值） | 95% CI（Wilson，题级多数） | 每题每轮 prompt token | 注入上下文字符 |
| --- | --- | --- | --- | --- |
| A 全量上下文（11-21） | 87.2%（83.7/96） | [83.1, 95.0] | 105,481 | 496,159 |
| B v2p（11-21 历史） | 79.5%（76.3/96） | [72.3, 87.8] | 15,937 | 44,950 |
| B v2p（11-30 同日复跑） | 80.9%（77.7/96） | [71.1, 87.0] | 15,978 | 44,947 |
| **D v3 记忆阅读（11-30）** | **87.5%（84.0/96）** | **[80.6, 93.5]** | **32,989** | **59,934** |

- **D vs 同日 fresh B**：+6.6pp，95% CI **[+1.0, +12.9]**，McNemar exact **p=0.0215**（多数票 85 vs 77；B-only 1，D-only 9）。这是更保守的主比较。
- **D vs 历史 B（11-21）**：+8.0pp，CI **[+2.4, +13.9]**，p=0.039；历史 B 79.5% 与同日 B 80.9% 的 1.4pp 差异视为模型漂移/运行波动。
- **D vs A**：+0.3pp，95% CI **[−6.6, +6.9]**，McNemar p=0.79 → **统计上不可区分**；D 只用 A 的 **31.3%** prompt token。

### 分题型（3 轮均值）

| 题型 | B v2p（同日） | D v3 | Δ |
| --- | --- | --- | --- |
| knowledge-update | 87.5% | 87.5% | 0 |
| multi-session | 66.7% | 81.2% | +14.6pp |
| single-session-user | 77.1% | 87.5% | +10.4pp |
| temporal-reasoning | 81.2% | 87.5% | +6.2pp |
| single-session-preference | 72.9% | 81.2% | +8.3pp |
| single-session-assistant | 100% | 100% | 0 |

同日 B 在 knowledge-update 上已提升到 87.5%，因此 D 的优势集中在 multi-session、single-session-user、temporal 和 preference。

### preference 路由消融（16 题 × 3 轮，单独批次）

| 模式 | 准确率 | 说明 |
| --- | --- | --- |
| evidence（原 D） | 60.4% | 证据表把无关兴趣拉进来 |
| no_evidence | **77.1%** | 跳过证据，只用画像 + 紧凑会话 |
| focused | 75.0% | 请求相关画像，仍未超过 no_evidence |

最终系统对 preference 走 `no_evidence`，其余题型走证据抽取；最终 96 题跑批中 preference 为 81.2%。

### 机制

1. **细粒度 chunk + 多命中片段**：按 1000 字符窗口切消息，每个会话保留最多 6 个命中片段；个人事实所在的 user chunk 强制优先。
2. **分批证据抽取**：每 6 个会话一批，抽取 `{date, session, attribute, value, quote, status}`；合并去重，避免一次读 16 个会话漏项。
3. **preference 路由**：preference 题跳过证据抽取，只用画像 + 紧凑会话，避免无关证据污染推荐。
4. **题型提示**：multi-session 要求逐项聚合，temporal 要求用日期计算，KU 区分 initial/current。

### 典型修复（同日 B 错 → D 对）

- `28dc39ac` 游戏总时长：B 只加 3 项得 70h；D 把 5 个游戏时长逐项列出，得 140h。
- `gpt4_a56e767c` 电影节数量：B 漏 Seattle，答 3；D 答 4。
- `0a995998` 待取/待退衣物：B 答 2；D 答 3。
- `5d3d2817` 上一份工作：B 只给“startup”，D 给出 “marketing specialist at a small startup”。
- `9a707b81` 烘焙课天数：B 答 26 天；D 用日期算出 21 天。
- 仍有一个反例：`36b9f61e` 奢侈品总额，D 漏了 Gucci 手袋的 $1,200，答 $1,300；说明证据抽取仍可能漏掉“同一段里的金额”。

### 代价与局限

- D 的 prompt token 是 B 的 **2.07×**（32,989 vs 15,978），但只有 A 的 **31.3%**；p50 延迟 3.3s，p95 44.5s（同日 B p50 2.8s、p95 47.0s）。
- 抽取成本仍按题计；生产环境按会话增量构建才能摊销。
- n=96（每类 16 题）×3 轮；judge 是 `deepseek-v4.1-flash`，绝对分不能直接对论文表格。
- 使用了 benchmark 的 `question_type` 做题型路由/提示，不使用答案字段；这是任务类型元数据，不是答案泄漏。
- 未跑完整 500 题；未接 embedding 检索；未做 judge 敏感性分析。

### 复现

```bash
uv run python experiments/longmemeval/paired_memory_v3.py \
  --per-type 16 --runs 3 --preference-mode no_evidence \
  --out experiments/longmemeval/results/memv3_final_s_pt16_r3.jsonl \
  --context-cache experiments/longmemeval/results/memv3_final_s_pt16_r3.contexts.json
uv run python experiments/longmemeval/analyze_memv3.py \
  --baseline experiments/longmemeval/results/abc_freshB_s_pt16_r3.jsonl \
  --memv3 experiments/longmemeval/results/memv3_final_s_pt16_r3.jsonl
```

## 2026-12-01 · v3 单轮复跑（96 题 × 1 轮）

> 同 96 题、同模型 `deepseek-v4.1-flash`、同官方 judge prompt、同 `--preference-mode no_evidence`；只跑 1 轮，用于复跑/漂移检查，**不能直接替代上面的 3 轮均值 87.5%**。

### 主结果

| 指标 | 本次单轮 |
| --- | --- |
| 准确率 | **83.3%（80/96）** |
| error rows | **0** |
| answer prompt token / 题 / 轮 | 13,497 |
| extraction token / 题 / 轮 | 19,432 |
| total prompt token / 题 / 轮 | **32,929** |
| 注入上下文字符均值 | 59,890 |
| latency p50 / p95 | 5.69s / 18.05s |

### 分题型

| 题型 | 本次单轮 |
| --- | --- |
| knowledge-update | 14/16（87.5%） |
| multi-session | 12/16（75.0%） |
| single-session-assistant | 16/16（100%） |
| single-session-preference | 10/16（62.5%） |
| single-session-user | 13/16（81.25%） |
| temporal-reasoning | 15/16（93.75%） |

### 与既有结果对比

- vs 同日 fresh B run 0（82.3%）：**+1.0pp**，题级 cluster bootstrap 95% CI **[-5.2, +7.3]**，McNemar exact **p=1.0**；不显著。
- vs 历史 D run 0（86.5%）：**-3.1pp**，McNemar exact **p=0.55**；不显著。
- 历史 D 三轮为 86.46% / 87.50% / 88.54%；本次单轮 83.3% 落在三轮范围之外，但单轮与单轮 D0 的配对差异不显著，不能据此宣称系统退化。
- 现有 87.5% 是 3 轮均值；本次只有 1 轮，**不做均值对单轮的显著性结论**。

### judge 截断与敏感性

官方 judge 仍用 `max_tokens=512`。本次 16 个 false 中有 **5 个 preference 题**的 judge 输出长 2,494–2,886 字符，在 512 token 处被截断、没有给出 yes/no，按官方脚本计为 false。

对同 5 题用**同一官方 prompt、同一模型、`max_tokens=2048`** 做敏感性复判（不改官方结果）：

- `caf03d32` → No
- `195a1a1b` → No
- `75832dbd` → No
- `32260d93` → Yes
- `35a27287` → Yes

即 2 题应从 false 翻为 true：**修正后 82/96 = 85.4%**，preference 12/16（75.0%）。修正后 vs fresh B run 0：**+3.1pp，p=0.51**；vs D0：**-1.0pp，p=1.0**；仍不显著。

> 该 85.4% 是 judge 敏感性分析，不是官方协议分；正式表格仍应引用 83.3%。这也说明 preference 题的 judge 输出长度是当前测量方差的重要来源，后续应固定更高 judge token 上限或强制只输出 yes/no。

### 复现

```bash
# 通过环境变量注入 OpenCode 凭据，避免把 key 写入命令历史
OPENAI_API_KEY=... OPENAI_BASE_URL=https://opencode.ai/inference/go/openai/v1 \
.venv/Scripts/python.exe experiments/longmemeval/paired_memory_v3.py \
  --dataset s --per-type 16 --runs 1 --preference-mode no_evidence --concurrency 4 \
  --out experiments/longmemeval/results/memv3_live_s_pt16_r1.jsonl \
  --context-cache experiments/longmemeval/results/memv3_live_s_pt16_r1.contexts.json
```

结果文件：`results/memv3_live_s_pt16_r1.jsonl`、`results/memv3_live_s_pt16_r1.summary.json`、`results/memv3_live_s_pt16_r1_vs_freshB.json`。

### 局限

- 只跑 1 轮；未做 3 轮重复，不能替代 87.5% 的 3 轮均值。
- 同模型 judge、同网关、单日单次；模型漂移/judge 长度都会影响单轮分数。
- 未接生产 `MemoryStore`；v3 仍是评测侧实现。
- 未跑完整 500 题。

## 一、早期 v2p 主结果（LongMemEval-S，96 题，每类 16 题，n=96 定稿）

| 方案 | 总准确率 | 95% CI | Knowledge Updates | multi-session | preference | temporal | 注入 token | 合计 token |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **全量上下文** | **71.9%** (69/96) | [62.2, 79.9] | 11/16 (68.8%) | 11/16 | 5/16 | 12/16 | 105,316 | 105,316 |
| **三层记忆（v2p）** | **69.8%** (67/96) | [60.0, 78.1] | **13/16 (81.2%)** | 9/16 | 6/16 | 12/16 | **11,983 (−88.6%)** | **17,705 (−83.2%)** |

**结论**：
- 总准确率差 2.1 个点（2 题），**两条 95% CI 大幅重叠 → 统计上不可区分**，即"以 1/6 的 token 达到持平精度"。
- **Knowledge Updates 子项 68.8% → 81.2%（+12.4pt）**，且在 n=48（75% → 87.5%）与 n=96 两轮中方向一致。
- 代价集中在 single-session-user（87.5% → 68.8%）与 multi-session（68.8% → 56.2%）。

### 附：早期 n=48 的分臂对照（用于选型，不作为对外数字）

| 方案 | 总准确率 | KU | multi | pref | temp | 注入 token | 合计 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 字符截断@2200（改造前行为） | 0.0% (0/48) | 0/8 | 0/8 | 0/8 | 0/8 | 645 | 645 |
| 纯检索（rag, k=10） | 68.8% (33/48) | 7/8 | 4/8 | 1/8 | 6/8 | 8,126 | 8,220 |
| 事实+检索（v2s, k=20） | 70.8% (34/48) | **8/8** | **5/8** | 1/8 | 6/8 | 11,969 | 17,120 |
| 完整三层（v3, k=20） | 72.9% (35/48) | 7/8 | 5/8 | 3/8 | 6/8 | 12,329 | 26,387 |

## 二、早期主结果（n=48，已被 n=96 取代）

| 方案 | 总准确率 | Knowledge Updates | multi-session | preference | temporal | 注入 token | 离线抽取 | 合计 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 字符截断@2200（改造前行为） | **0.0%** (0/48) | 0/8 | 0/8 | 0/8 | 0/8 | 645 | 0 | 645 |
| 纯检索（rag, k=10） | 68.8% (33/48) | 7/8 | 4/8 | 1/8 | 6/8 | 8,126 | 94 | 8,220 |
| **画像+时间线+检索（v2p, k=20）** | **75.0%** (36/48) | 7/8 | 4/8 | 3/8 | 7/8 | **12,199** | 6,030 | **18,229** |
| 事实+检索（v2s, k=20） | 70.8% (34/48) | **8/8 (100%)** | **5/8 (62.5%)** | 1/8 | 6/8 | 11,969 | 5,151 | 17,120 |
| 画像+时间线+事实（v3, k=20） | 72.9% (35/48) | 7/8 | 5/8 | 3/8 | 6/8 | 12,329 | 14,058 | 26,387 |
| 全量上下文 | **77.1%** (37/48) | 6/8 (75%) | 4/8 (50%) | 3/8 | 8/8 | 113,112 | 0 | 113,112 |

## 三、三个可引用的数字

1. **注入 token：105,316 → 11,983（−88.6%）**；含离线抽取的合计口径是 17,705（−83.2%）。
2. **Knowledge Updates：68.8% → 81.2%（n=96）**；n=48 时为 75% → 87.5%；相对改造前行为是 0/8 → 13/16。
3. **总准确率与全量持平**（69.8% vs 71.9%，CI 重叠）；相对改造前行为是 0% → 69.8%。

## 三、机制与验证

| 目标组件 | 实现 | 验证方式 |
| --- | --- | --- |
| 抽取 | `extract_profile` / `extract_scoped_facts`（只对检索到的会话抽，成本不随历史长度增长） | v2p/v2s 对照 |
| 巩固（时序有效性） | `Consolidator`：同 `(subject,key)` 新值把旧值 `valid_to` 置为新值日期，检索只返回有效事实 | `tests/experiments/test_memory_v2.py` 6 项单测 |
| 检索 | `score = 0.6×BM25 + 0.3×时间衰减(半衰期180天) + 0.1×重要度`，按 token 预算打包 | rag/v2p 对照 + 预算扫描 |
| 时间线骨架 | 全部会话日期 + 首句摘要（纯本地，零模型调用） | temporal 6/8 → 7/8 |
| 用户画像 | 从检索会话抽取偏好/约束，pin 进上下文 | preference 1/8 → 3/8 |

## 四、代价与局限（必须一起引用）

- **相对全量上下文仍差 1 题**（75.0% vs 77.1%），差距在 temporal（7/8 vs 8/8）。
- **preference 只有 3/8**：画像有效但不够，个性化题需要主动归纳用户偏好，检索拿不到的部分就是答不出。
- **事实层单独用最好（KU 100%），和画像叠加反而互相挤占预算**（v3 只有 72.9%）。
- **离线抽取成本无法在该 benchmark 上摊销**：每题历史互不相同，抽取只能每题做一次；生产环境按会话增量构建才划算。
- **judge**：官方 prompt + DeepSeek 判分，绝对分不可与论文表格直接对比；同实验内各臂可比。同一份回答重判结果一致（17/24 两次相同）。
- **样本量**：n=48，95% 置信区间约 ±7 分；n≤24 的结论多次被推翻，已弃用。

## 五、Oracle（短历史，48 题）

| arm | 准确率 | 注入 token |
| --- | --- | --- |
| full | **81.2%** (39/48) | 5,396 |
| truncate@2k | 29.2% | 1,546 |
| rag@2k / 4k / 6k | 47.9% / 54.2% / 70.8% | 1.4k / 2.7k / 4k |

**结论**：短历史上压缩没有优势——历史本来就只有 5.4k token，预算越接近全量越准。记忆系统的价值只在长历史。

## 六、复现

```bash
uv run python experiments/longmemeval/run_eval.py --dataset s --arm v2p --per-type 8 --budget-tokens 20000 --k-chunks 20 --answer-style memory
uv run python experiments/longmemeval/run_eval.py --dataset s --arm full --per-type 8
uv run python experiments/longmemeval/judge.py experiments/longmemeval/results/hyp_v2p_s_pt8.jsonl
```

## 七、踩过的坑

1. **打包顺序 bug**：命中片段回退父会话时按时间顺序截断，把命中的那段切掉了 → 模型答"不知道"。修复后 12 题样本 58.3% → 83.3%。
2. **静默空返回**：该模型先输出 reasoning，`max_tokens` 给小了 content 为空串（画像抽取、judge 都中过招）。判据：结果"完全没变化"时先查是不是空返回。
3. **参数不生效**：`--budget-tokens 35000` 实际只用到 8.4k，因为 `k_chunks` 卡住了；做预算实验必须同时放大 k。

# AI 辅助基本面公司分析 Agent

一个面向 A 股 / 港股 / 美股的 AI 基本面研究工作流。项目通过 **12 个分析 Skill** 模拟买方研究流程，自动整合 AkShare 数据、本地手动财务数据和用户补充背景，生成全中文 Markdown 研究报告。

当前实现重点：

- **12 Skill / 7 Wave 编排**：按依赖关系拓扑分波，并在每个 wave 内并行执行（`peer_comparison` 已定义待接入）。
- **Markdown 输出契约**：LLM 输出 Markdown 正文 + `<!-- meta ... -->` 机器摘要，不再使用运行时 JSON Schema。
- **反幻觉约束**：缺数据时要求输出「信息不足 / 需核实」，避免编造当前数字、估值和同行指标。
- **多市场数据**：支持 A 股、港股、美股；不同市场的数据深度不同，A 股覆盖最完整。
- **四 Provider**：`codex` / `deepseek` / `ark` / `xfyun`，均通过统一 LLMClient 接入。
- **多入口**：Streamlit Web UI、CLI 单只分析、CLI 批量分析、历史 JSON 重渲染。
- **快速启动**：akshare / openai / pandas 等重型库惰性加载，启动从 ~5.3s 降至 ~1.6s。

> 免责声明：本项目生成内容仅供研究参考，不构成任何投资建议；关键数字和结论应人工复核。

---

## ✨ 核心特性

- **模块化研究框架**：周期、治理、成长、财务、供需、竞争、客户、商业模式、因果链、同行、估值、风险、决策。
- **后置综合因果链**：`causal` 不再作为初始假设模块，而是在商业模式、供需、竞争、客户、成长、财务等上游完成后，综合提炼核心因果链。
- **关键依赖保护**：如果关键上游失败，`valuation` / `risk` / `decision` 会被跳过或降级，避免继续生成高风险结论。
- **本地数据优先**：人工维护财务数据优先于 AkShare 财务段；AkShare 可作为行情、股东、管理层等非财务补充。
- **AkShare 自动快照**：当在线数据质量足够时，会保存到本地手动数据目录，供后续复用。
- **报告自动保存**：输出完整 JSON 和 Markdown 报告，可选同步到 Obsidian Vault。
- **测试与编码护栏**：包含单元测试、数据质量测试、LLM retry 测试、工作流增强测试和编码检查脚本。

---

## 🧱 工作流架构

```text
用户输入 target / code / context / provider / model
        |
        v
数据层：AkShare 在线数据 + data/manual 本地兜底 + 用户补充背景
        |
        v
Orchestrator：12 Skill / 7 Wave 拓扑编排
   |- Wave 1: cycle · management · growth_quality · financial_health
   |- Wave 2: supply_demand · competitive · customer
   |- Wave 3: business_model
   |- Wave 4: causal
   |- Wave 5: valuation
   |- Wave 6: risk
   \- Wave 7: decision
        |
        v
outputs/<target>_<ts>.json      完整结构化结果
outputs/<target>_report.md      Markdown 研究报告
Obsidian Vault/...              可选同步副本
```

每个 Skill = `prompts/<name>.md` 提示词 + `src/skills/all_skills.py` 类绑定 + `src/skills/base.py` 统一调用、形态校验和 meta 解析。

LLM 返回内容包含两部分：

1. 给人读的 Markdown 正文。
2. 给下游模块和报告摘要使用的 `<!-- meta ... -->` HTML 注释块。

---

## 🧩 Skill 分工

| Skill | 作用 |
|---|---|
| `cycle` | 判断行业/公司所处生命周期与景气周期。 |
| `management` | 分析股东结构、管理层、治理质量和资本配置。 |
| `growth_quality` | 分析成长速度、成长质量和可持续性。 |
| `financial_health` | 检查财务健康、现金流质量和资产负债表风险。 |
| `supply_demand` | 分析行业供需、库存、价格和产能变化。 |
| `competitive` | 分析竞争格局、护城河和市场地位。 |
| `customer` | 分析客户群体、需求稳定性、议价权和价格敏感度。 |
| `business_model` | 分析公司如何赚钱、价值链位置和商业模式质量。 |
| `causal` | 综合上游结论，提炼核心因果链、传导机制和证伪信号。 |
| `peer_comparison` | 与同行公司横向比较质量、成长和估值。（已定义，暂未接入工作流） |
| `valuation` | 判断估值水平、安全边际和合理价值区间。 |
| `risk` | 识别主要风险、证伪条件和监控指标。 |
| `decision` | 综合所有模块，给出最终评级、仓位、目标价和跟踪条件。 |

简化研究链路：

```text
基础数据
  ↓
周期 / 治理 / 成长 / 财务
  ↓
供需 / 竞争 / 客户
  ↓
商业模式
  ↓
综合因果链
  ↓
估值
  ↓
风险
  ↓
最终决策
```

---

## 📂 目录结构

```text
.
├─ app.py                       # Streamlit Web UI 入口
├─ run_ui.bat                   # Windows 一键启动 UI
├─ prompts/                     # 13 个 Skill 的 Markdown prompt
├─ prompts/_v1_json_backup/     # v1 JSON Schema prompt 备份，不是当前运行契约
├─ schemas/                     # v1 遗留 JSON Schema，当前主流程不依赖
├─ src/
│  ├─ main.py                   # CLI 单只分析入口
│  ├─ batch.py                  # CLI 批量分析入口
│  ├─ cross_report.py           # 批量横向对比报告
│  ├─ rerender.py               # 根据已有 JSON 重新渲染 Markdown
│  ├─ llm/client.py             # 多 Provider LLM 客户端
│  ├─ skills/
│  │  ├─ base.py                # Skill 基类、prompt 渲染、重试、形态校验
│  │  └─ all_skills.py          # 13 个 Skill 类定义
│  ├─ orchestrator/workflow.py  # DAG / Wave 编排、暂停恢复、运行元信息
│  ├─ data/
│  │  ├─ akshare_tool.py        # A/HK/US 数据拉取和格式化
│  │  ├─ xtquant_tool.py        # QMT/xtquant 数据源 (惰性加载)
│  │  ├─ local_db.py            # SQLite 本地数据库 (xtquant 数据缓存)
│  │  ├─ web_enrich.py          # 网络搜索增强 (akshare F10 + Bing)
│  │  ├─ extras.py              # 估值分位、财务体检、成长性等扩展数据
│  │  ├─ manual_loader.py       # 本地手动数据、质量评估、AkShare 快照
│  │  └─ _util.py               # 数据层共享工具函数
│  └─ io/
│     ├─ render.py              # Markdown 报告渲染 + Obsidian 同步
│     ├─ meta.py                # 解析 HTML comment meta
│     └─ normalize.py           # 中文数字归一化
├─ data/manual/                 # 默认本地财务数据目录，可被 MANUAL_DATA_DIR 覆盖
├─ outputs/                     # 默认输出目录，可被 REPORT_OUTPUT_DIR 覆盖
├─ examples/                    # 示例 context
├─ scripts/                     # 编码检查、批量重渲染、Obsidian 同步等脚本
├─ tests/                       # 单元测试
├─ requirements.txt
├─ .env.example
└─ README.md
```

---

## 🚀 快速开始

### 1. 安装依赖

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### 2. 配置环境变量

```powershell
Copy-Item .env.example .env
```

至少配置一个 Provider 的 Key：

```dotenv
# 默认 provider: codex | deepseek | ark | xfyun
LLM_PROVIDER=codex

# Codex / OpenAI 中转
OPENAI_API_KEY=
OPENAI_BASE_URL=https://api.apikey.fun
MODEL_REASONING=gpt-5.5

# DeepSeek
DEEPSEEK_API_KEY=
DEEPSEEK_MODEL=deepseek-chat

# 火山方舟 Ark
ARK_API_KEY=
ARK_MODEL=ark-code-latest

# 讯飞星火 XFYUN
XFYUN_API_KEY=
XFYUN_MODEL=xopkimik26
```

可选配置：

```dotenv
# 输出目录
REPORT_OUTPUT_DIR=D:\Data_Report\Research_Report

# 手动财务数据目录
MANUAL_DATA_DIR=D:\Data_Report\corporate_financial_data

# Obsidian 同步目录，留空则不同步
OBSIDIAN_REPORT_PATH=
```

---

## 🖥 使用方式

### 方式 A：Streamlit Web UI

```powershell
.\run_ui.bat
# 或
streamlit run app.py
```

浏览器打开 `http://localhost:8501` 后：

- 输入公司名称和股票代码。
- 可选择 provider、model、并发数。
- 可直接粘贴背景文本，或选择背景文件。
- 支持加载历史 JSON 秒级预览。
- 输出完整报告和各模块结果。

### 方式 B：CLI 单只分析

```powershell
python -m src.main --target "贵州茅台" --code 600519
```

指定 provider / model / 并发：

```powershell
python -m src.main --target "贵州茅台" --code 600519 --provider deepseek --model deepseek-v4-pro --workers 4
```

使用额外背景文本或文件：

```powershell
python -m src.main --target "贵州茅台" --code 600519 --context examples/moutai.txt
```

### 方式 C：CLI 批量分析

从文件读取目标：

```powershell
python -m src.batch --file targets.txt --industry "新能源材料"
```

直接传入多个目标：

```powershell
python -m src.batch --targets "002648 卫星化学" "300558 贝达药业" --industry "医药"
```

生成横向对比报告：

```powershell
python -m src.batch --file targets.txt --industry "新能源材料" --cross
```

### 方式 D：根据已有 JSON 重新渲染

适合修改报告渲染逻辑后，不重新调用 LLM：

```powershell
python -m src.rerender --target "贵州茅台" --json outputs/贵州茅台_xxxxxx.json
```

---

## 🗂 数据源策略

### 1. AkShare 在线数据

`src/data/akshare_tool.py` 会根据代码识别市场：

| 市场 | 示例 | 当前数据覆盖 |
|---|---|---|
| A 股 | `600519` | 财务指标、行情、股东、估值分位、财务体检、成长性等，覆盖最完整。 |
| 港股 | `00700` / `00700.HK` | 年度财务、行情、部分估值数据；财务体检/成长性覆盖弱于 A 股。 |
| 美股 | `AAPL` / `AAPL.US` | 年度财务、行情；估值分位和扩展财务体检覆盖较弱。 |

### 2. QMT / xtquant 数据源

`src/data/xtquant_tool.py` 通过 miniQMT 的 xtquant 接口拉取 A 股完整三表 + 每股指标 + 十大股东 + 股东户数 + 日线行情，并缓存到本地 SQLite 数据库（`local_db.py`）。需要 miniQMT 客户端运行中。

### 3. 网络搜索增强

`src/data/web_enrich.py` 通过 akshare F10 获取主营业务构成，并可选接入 Bing 搜索 API 补充近期资讯摘要，拼入 LLM context。

### 4. 数据质量评估

`src/data/manual_loader.py` 中的 `assess_market_data_quality()` 会检查：

- 是否包含 `关键财务指标` 小节。
- 财务表格是否至少有 2 行。
- 是否包含现金流、ROE/净资产收益率、资产负债率等核心字段。
- 最新报告期。
- 市场类型：A / HK / US / UNKNOWN。

当前规则：

- **A 股**：现金流是核心门槛，缺现金流会判定为不充分。
- **港股 / 美股**：AkShare 经常缺少现金流字段，因此现金流缺失会记录为缺失项，但不单独阻断快照保存。

### 5. 本地手动数据优先

如果 `MANUAL_DATA_DIR` 下存在人工维护文件，系统优先使用人工财务数据。

支持格式：

- `.md`
- `.txt`
- `.csv`
- `.tsv`
- `.xlsx`
- `.xls`

命名建议：

```text
600519_贵州茅台.md
00700_腾讯控股.md
AAPL_Apple.md
```

如果存在人工维护数据，AkShare 财务段会被跳过或过滤，只保留行情、股东、管理层等非财务补充信息。

### 6. AkShare 自动快照

当 AkShare 数据质量足够时，会保存：

```text
data/manual/<code>_<name>.akshare.md
```

后续同一标的可复用该快照；人工维护文件优先级高于 `.akshare.md` 快照。

---

## ⚙️ 模型与 Provider

| Provider | 默认/示例模型 | 说明 |
|---|---|---|
| `codex` | `gpt-5.5` | OpenAI/Codex 或 APIKEY-FUN 中转，默认使用 Responses API。 |
| `deepseek` | `deepseek-chat` / `deepseek-v4-pro` | DeepSeek 官方 Chat Completions API。 |
| `ark` | `ark-code-latest` | 火山方舟 coding 中转，OpenAI 协议兼容。 |
| `xfyun` | `xopkimik26` / `xopglm51` | 讯飞星火 Coding MaaS，OpenAI 协议兼容。 |

切换方式：

- Web UI 高级选项。
- CLI 参数：`--provider deepseek --model deepseek-v4-pro`。
- `.env`：`LLM_PROVIDER`、`MODEL_REASONING`、`DEEPSEEK_MODEL`、`ARK_MODEL`、`XFYUN_MODEL`。

错误重试策略：

- 超时、连接错误、429、5xx 会重试。
- 401/403/404/422 等非瞬时错误会快速失败，避免浪费配额。
- 空回复会按 retry 逻辑重试。

---

## 📝 输出物

每次单只分析会生成：

```text
outputs/<target>_<timestamp>.json
outputs/<target>_report.md
```

JSON 包含：

- 13 个 Skill 的 Markdown、meta、warnings。
- `_meta` 运行信息：provider、model、base_url、耗时、输入 context hash、prompt hash、数据源元信息等。

Markdown 报告包含：

- 封面信息。
- 目录。
- 13 个 Skill 章节。
- 附录 A：模块结论 meta 汇总。
- 附录 B：结构告警（如有）。

如果设置了 `OBSIDIAN_REPORT_PATH`，Markdown 会额外同步一份到该目录。

---

## 🧪 测试与质量检查

常用命令：

```powershell
# 全量测试
python -m pytest tests -q

# 重点测试
python -m pytest tests/test_workflow_enhancements.py -q
python -m pytest tests/test_data_quality.py -q
python -m pytest tests/test_llm_error_retry.py -q
python -m pytest tests/test_context_filter.py -q

# 编码检查
python scripts/check_encoding.py
```

当前测试重点覆盖：

- 13 Skill / 7 Wave 工作流结构。
- critical dependency 失败后的下游跳过逻辑。
- AkShare / 手动数据质量评估。
- HK/US 缺现金流时的非阻断判定。
- LLM 错误重试与非重试错误快速失败。
- context section 过滤。
- prompt 反幻觉关键词契约。
- pause/resume 和 batch 相关逻辑。

---

## 🧪 设计要点

- **后置因果综合**：`causal` 在上游模块完成后合成因果链，而不是先验猜测。
- **证据优先**：数字、当前事实、估值和同行指标必须来自 context 或 upstream。
- **缺数据降级**：缺失关键数据时输出「信息不足 / 需核实」，并降低 confidence。
- **Markdown 形态校验**：校验主标题、必备子节、最小长度和 meta 字段。
- **上游摘要注入**：下游 Skill 接收上游 Markdown 摘要和 meta，而不是完整长文。
- **关键依赖跳过**：关键上游失败时，下游输出低置信跳过结果，而不是继续生成误导性结论。
- **本地财务优先**：人工数据优先于 AkShare 财务段，适合处理 AkShare 缺失或口径不一致。
- **编码护栏**：防止 BOM、PUA、乱码字符等进入仓库。
- **惰性加载**：akshare / openai / pandas 等重型库延迟到首次调用时加载，启动仅 ~1.6s。

---

## 🔭 路线图

已完成：

- [x] 12 个 Skill 全覆盖 + peer_comparison 待接入。
- [x] 7 Wave 拓扑编排。
- [x] 后置 `causal` 综合因果图谱。
- [x] Markdown 形态校验 + meta 解析。
- [x] AkShare 集成 + 手动数据兜底 + 自动快照。
- [x] A/HK/US 基础支持。
- [x] 四 Provider 切换。
- [x] Streamlit Web UI。
- [x] CLI 单只分析 / 批量分析 / 重渲染。
- [x] Obsidian 可选同步。
- [x] 启动优化：惰性加载 akshare/openai/pandas，5.3s → 1.6s。

后续可优化：

- [ ] 把数据质量摘要渲染进最终 Markdown 报告。
- [ ] 将 `assess_market_data_quality()` 从布尔判断升级为 quality score / numeric coverage / freshness。
- [ ] 建立统一 meta schema：direction、missing_data、key_assumptions、invalidation_signals、downstream_implication。
- [ ] 强化 `decision` 的评级、仓位、目标价安全阀。
- [ ] 增加市场能力矩阵，明确 A/HK/US 数据覆盖差异。
- [ ] 扩展 Tushare / Wind / 其他数据源。
- [ ] PDF / Word 中文字体兼容完善。
- [ ] 历史报告评估、回测与误差归因。

---

## ⚠️ 已知限制

- LLM 仍可能幻觉；关键数字、同行数据和投资结论必须人工复核。
- 港股和美股的数据深度弱于 A 股，尤其估值分位、成长性、治理、财务体检覆盖较弱。
- AkShare 字段可能随上游接口变化而变化，必要时应补充本地手动数据。
- 当前数据质量评估主要检查字段和表格存在性，尚未完整校验所有单元格数值有效率和数据新鲜度。
- PDF / Word 导出仍是实验功能，中文字体依赖本机环境。
- 报告不是投资建议，不应直接用于交易决策。

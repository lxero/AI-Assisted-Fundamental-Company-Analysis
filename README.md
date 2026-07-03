# AI 辅助基本面公司分析 Agent

一个 **13 个分析 Skill 并行编排**、**Markdown 形态校验 + 自动重试**、**全中文报告**的投资研究 Agent。
支持 A 股 / 港股 / 美股, 自动拉取 AkShare 数据, 本地数据兜底, Streamlit Web UI + CLI 双入口。

---

## ✨ 特性

- **13 个分析 Skill**: 因果 / 周期 / 管理层 / 供需 / 竞争 / 消费者 / 商业模式 / 成长质量 / 财务健康 / 同业对比 / 估值 / 风险 / 决策
- **并行编排**: 拓扑分波 + 线程池并发, 比串行节省约 40-50% 时间
- **形态校验 + 自动重试**: 每个 Skill 必备小节(如"杜邦"/"现金流"/"安全边际")由 `REQUIRED_SUBSECTIONS` 强校验, 不达标重跑
- **双数据源**: AkShare 实时财务行情(A/港/美) + `data/manual/` 本地兜底(含 AkShare 自动快照)
- **三 Provider 切换**: APIKEY-FUN(OpenAI/Codex 中转) / DeepSeek 官方 API / 火山方舟 Ark(豆包/GLM/Kimi/MiniMax 聚合)
- **全中文输出**: Markdown 报告 + 决策摘要卡片, Obsidian Vault 自动同步
- **Streamlit Web UI**: 表单 → 进度条 → 报告 Tab; 也可直接 CLI

---

## 🧱 架构

```
用户输入 (target + context + provider/model)
        |
        v
   AkShare 拉取 -> data/manual/ 兜底 -> 拼接成 context
        |
        v
  Orchestrator (workflow.py, 拓扑分波并行)
   |- Wave 1: causal · cycle · management            (并行 3)
   |- Wave 2: supply_demand · competitive · customer (并行 3)
   |- Wave 3: business_model
   |- Wave 4: growth_quality · financial_health      (并行 2)
   |- Wave 5: peer_comparison
   |- Wave 6: valuation
   |- Wave 7: risk
   \- Wave 8: decision
        |
        v
outputs/<target>_<ts>.json      (完整结构化结果)
outputs/<target>_report.md      (Markdown 报告)
Obsidian Vault/...              (自动同步, 可选)
```

每个 Skill = `prompts/<name>.md`(提示词) + `src/skills/all_skills.py`(类绑定) + `src/skills/base.py` 里 `REQUIRED_SUBSECTIONS` 定义的小节契约。
LLM 直接产出 Markdown 正文 + 末尾 `<!-- meta ... -->` 注释块, 经形态校验(必备小节 / 最少字数 / meta 字段)后入库, 不通过自动重试。

---

## 📂 目录结构

```
.
├─ app.py                       # Streamlit Web UI 入口
├─ run_ui.bat                   # Windows 一键启动 UI
├─ prompts/                     # 13 个 Skill 的 prompt 模板 (.md)
├─ schemas/                     # v1 遗留 JSON Schema (已弃用, 当前用 Markdown 形态校验)
├─ src/
│  ├─ main.py                   # CLI 入口
│  ├─ rerender.py               # 仅根据已有 JSON 重新渲染 Markdown
│  ├─ llm/client.py             # 双 Provider LLM 客户端 (Codex / DeepSeek)
│  ├─ skills/
│  │  ├─ base.py                # Skill 基类 (Markdown 形态校验 + 重试)
│  │  └─ all_skills.py          # 13 个 Skill 实现
│  ├─ orchestrator/workflow.py  # 拓扑分波并行编排
│  ├─ data/
│  │  ├─ akshare_tool.py        # AkShare A/港/美股数据
│  │  ├─ extras.py              # 行情/财务格式化
│  │  └─ manual_loader.py       # data/manual/ 本地兜底 + AkShare 自动快照
│  └─ io/
│     ├─ render.py              # Markdown 渲染 + Obsidian 同步
│     ├─ md_parser.py           # 解析 LLM Markdown 输出
│     ├─ meta.py / normalize.py # 元信息提取 / 中文数字归一化
│     ├─ export_docx.py         # Word 导出 (实验性)
│     └─ export_pdf.py          # PDF 导出 (实验性, 中文字体待完善)
├─ data/manual/                 # 本地财务数据兜底目录 (.gitignore)
├─ outputs/                     # 运行产物 (JSON + Markdown)
├─ examples/                    # 示例 context
├─ scripts/check_encoding.py    # 编码检查脚本 (pre-commit 钩子)
├─ tests/                       # 单元测试
├─ requirements.txt
├─ .env.example
└─ README.md
```

---

## 🚀 快速开始

### 1. 环境准备

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### 2. 配置 API Key

```powershell
Copy-Item .env.example .env
# 编辑 .env, 至少填一个 Provider 的 Key:
#   APIKEY-FUN / Codex 中转: OPENAI_API_KEY (留空会自动回退到 ~/.codex/auth.json)
#   DeepSeek 官方:           DEEPSEEK_API_KEY
#   Ark 火山方舟:            ARK_API_KEY
# 可选: OBSIDIAN_REPORT_PATH 设置后, 报告会自动同步到指定目录
```

### 3. 启动方式

**方式 A · Web UI(推荐)**

```powershell
.\run_ui.bat
# 或: streamlit run app.py
```

浏览器打开 `http://localhost:8501`:
- 输入 `分析对象`, 支持 `002129 TCL中环` / `贵州茅台` / `600519` 多种格式
- `高级选项` 可切换模型供应商(APIKEY-FUN / DeepSeek)、模型、并发数
- 可上传背景信息文件补充 AkShare 拿不到的"软信息"(主营、管理层、政策等)
- 实时进度条 → 决策摘要卡片 → 完整报告 Tab + 各模块 Tab
- 自动保存到 `outputs/`, 可选同步到 Obsidian Vault

**方式 B · CLI**

```powershell
python -m src.main --target "贵州茅台" --context examples/moutai.txt
# 也支持: --code 600519 --provider deepseek --model deepseek-v4-pro --workers 4
```

**方式 C · 仅重新渲染(不调 LLM, 修改渲染逻辑后特别有用)**

```powershell
python -m src.rerender --target "贵州茅台" --json outputs/贵州茅台_xxxxxx.json
```

---

## 🗂 数据源策略

1. **AkShare 在线拉取**: 自动识别 A/港/美股代码(`600519` / `00700` / `AAPL`), 拉取行情 + 关键财务指标
2. **完整度判定**: `is_market_data_sufficient()` 检查是否含"关键财务指标"小节与表格
3. **本地兜底**: AkShare 不全时, 扫描 `data/manual/` 目录按代码 / 名称匹配文件
   - 支持 `.md` `.txt` `.csv` `.tsv` `.xlsx` `.xls`
   - 跳过 `.example.*` 模板文件
   - 可通过 `MANUAL_DATA_DIR` 环境变量改目录
4. **AkShare 自动快照**: 拉取成功后写入 `data/manual/<code>_<name>.akshare.md`, 下次同股票优先用人工文件, 否则用快照
5. **Web UI 上传**: 单次分析可上传 `.txt` / `.md` 文件作为额外背景

---

## ⚙️ 模型与 Provider

| Provider           | 模型示例                                                                                                                        | 说明                                       |
| ------------------ | ------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------ |
| **APIKEY-FUN**     | gpt-5.5 / gpt-5.4 / gpt-5.4-mini / gpt-5.3-codex                                                                                | OpenAI/Codex 中转, 推理强、较慢            |
| **DeepSeek**(默认) | deepseek-v4-pro / deepseek-v4-flash                                                                                             | 官方 API, 快且便宜, 1M 上下文              |
| **Ark**(火山方舟)  | ark-code-latest / glm-latest / doubao-seed-2.0-pro / doubao-seed-2.0-code / minimax-m3 / kimi-k2.7-code / deepseek-v4-pro 等 15+ | coding 中转, OpenAI 协议兼容, 多家模型聚合 |

切换方式:
- Web UI → `高级选项` → `模型供应商` 下拉
- CLI → `--provider deepseek --model deepseek-v4-pro`
- 环境变量 → `.env` 里 `LLM_PROVIDER` / `DEEPSEEK_MODEL` / `MODEL_REASONING` / `ARK_MODEL`

---

## 📝 输出物

每次分析产出:
- `outputs/<target>_<ts>.json` — 13 个 Skill 的合并结构化数据 + meta(模型 / 耗时 / token)
- `outputs/<target>_report.md` — 全中文 Markdown 报告, 含:
  - 执行摘要(决策结论 / 信心等级 / 估值结论 / 风险数量)
  - 13 个 Skill 章节(标题层级统一, 中文数字归一化)
  - 附录 A: 模块结论摘要表
- 可选: `Obsidian Vault/公司研究报告/` 同步副本(设 `OBSIDIAN_REPORT_PATH`)

---

## 🧪 设计要点

- **因果链强制**: 每个 Skill 输出 driver → mechanism → outcome 三段式
- **反幻觉**: 信息不足时强制写"信息不足", `confidence` 同步降级
- **依赖注入**: 下游 Skill 通过 `upstream` 参数接收上游 JSON, Decision 综合全部并强制 `dissenting_view`
- **Markdown 形态校验**: 每次返回校验必备小节 / 最少字数 / meta 字段, 不通过自动重试(最多 2 次)
- **拓扑分波并行**: `ThreadPoolExecutor` 每 wave 最高 8 并发, 整体耗时约串行的 50-60%
- **编码护栏**: `scripts/check_encoding.py` pre-commit 钩子拦截 BOM / PUA / 全角假名 / 异常货币符号 等编码错乱痕迹
- **中文数字归一化**: 把 LLM 偶尔写的"二〇二六年"归一为"2026 年"
- **报告自动保存去重**: Streamlit rerun 不会重复同步到 Obsidian

---

## 🛠 常用命令

```powershell
# 跑测试
pytest tests/ -v

# 编码检查
python scripts/check_encoding.py

# 用旧 JSON 重新出报告
python -m src.rerender --target "贵州茅台" --json outputs/xxx.json
```

---

## 🔭 路线图

- [x] 13 个 Skill 全覆盖(含 财务健康 / 管理层 / 成长质量 / 同业对比)
- [x] 并行编排(拓扑分波 ThreadPool)
- [x] Markdown 形态校验 + 自动重试 (必备小节 / 最少字数 / meta 字段)
- [x] AkShare 集成 + 本地兜底 + 自动快照
- [x] Streamlit Web UI + 决策摘要卡片
- [x] Obsidian Vault 自动同步
- [x] 双 Provider 切换(APIKEY-FUN / DeepSeek)
- [ ] 真实数据源扩展(Tushare / Wind)
- [ ] PDF / Word 中文字体兼容(目前以 Markdown 为主)
- [ ] 评估 / 回测(对比历史报告与实际股价表现)

---

## 🏷 版本与回退

当前稳定基线: `v1.0`(git tag, commit `126ba83`)。需要回退到稳定版:

```powershell
git reset --hard v1.0
```

---

## ⚠️ 已知限制

- LLM 输出仍可能幻觉, 关键数字以 AkShare 原始数据为准, 报告建议人工复核
- PDF / Word 导出对中文字体支持依赖系统字体, 部分环境可能出现方框
- 港股 / 美股的财务数据深度不如 A 股(取决于 AkShare 数据源覆盖)

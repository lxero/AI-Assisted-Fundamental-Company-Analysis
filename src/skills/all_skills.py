"""Concrete skills: 13 modules. (markdown-only output)

每个 Skill 通过 `context_sections` 声明真正需要的 context 章节关键词 (按 h3 `### ` 标题模糊匹配).
None = 全量 context; [] = 不要 context; 字符串列表 = 只保留标题命中的章节.

context 中典型章节 (由 src/data/akshare_tool.py + extras.py 生成):
  - "基础信息" / "近期行情" / "主要股东" / "关键财务指标"
  - "估值历史分位" / "财务体检" / "成长性分析" / "管理层与治理"
  - "网络搜索补充信息" (由 web_enrich.py 生成, 含主营业务构成 + Bing 搜索摘要)
"""
from src.skills.base import Skill


# ---------- 前置/综合桥梁型 ----------

class CausalSkill(Skill):
    name = "causal"
    prompt_file = "causal.md"
    context_sections = ["基础信息", "近期行情", "关键财务指标", "财务体检", "成长性", "主要股东", "行业分析参考", "网络搜索补充信息"]
    upstream_lead_chars = 520


class CycleSkill(Skill):
    name = "cycle"
    prompt_file = "cycle.md"
    context_sections = ["基础信息", "近期行情", "行业分析参考", "网络搜索补充信息"]


class SupplyDemandSkill(Skill):
    name = "supply_demand"
    prompt_file = "supply_demand.md"
    context_sections = ["基础信息", "近期行情", "关键财务指标", "成长性", "行业分析参考", "网络搜索补充信息"]


class CustomerSkill(Skill):
    name = "customer"
    prompt_file = "customer.md"
    context_sections = ["基础信息", "近期行情", "关键财务指标", "行业分析参考", "网络搜索补充信息"]


class CompetitiveSkill(Skill):
    name = "competitive"
    prompt_file = "competitive.md"
    context_sections = ["基础信息", "近期行情", "主要股东", "关键财务指标", "行业分析参考", "网络搜索补充信息"]


class BusinessModelSkill(Skill):
    name = "business_model"
    prompt_file = "business_model.md"
    context_sections = ["基础信息", "主要股东", "关键财务指标", "财务体检", "成长性", "行业分析参考", "网络搜索补充信息"]


# ---------- 财务/估值型: 需要数据表 ----------

class GrowthQualitySkill(Skill):
    name = "growth_quality"
    prompt_file = "growth_quality.md"
    context_sections = ["基础信息", "关键财务指标", "成长性", "行业分析参考"]


class FinancialHealthSkill(Skill):
    name = "financial_health"
    prompt_file = "financial_health.md"
    context_sections = ["基础信息", "关键财务指标", "财务体检"]


class ManagementSkill(Skill):
    name = "management"
    prompt_file = "management.md"
    context_sections = ["基础信息", "主要股东", "管理层"]


class PeerComparisonSkill(Skill):
    name = "peer_comparison"
    prompt_file = "peer_comparison.md"
    context_sections = ["基础信息", "关键财务指标", "估值历史分位", "行业分析参考"]


class ValuationSkill(Skill):
    name = "valuation"
    prompt_file = "valuation.md"
    context_sections = [
        "基础信息", "近期行情", "当前价格", "关键财务指标",
        "估值历史分位", "财务体检", "成长性", "行业分析参考",
    ]


class RiskSkill(Skill):
    name = "risk"
    prompt_file = "risk.md"
    context_sections = [
        "基础信息", "关键财务指标", "财务体检", "管理层", "行业分析参考",
    ]


# ---------- 终局综合: 用全量 context (默认 None) ----------

class DecisionSkill(Skill):
    name = "decision"
    prompt_file = "decision.md"
    # context_sections = None  # 默认: 全量

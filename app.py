"""Streamlit Web UI for the P0 fundamental analysis agent.

Run:
    streamlit run app.py
"""
from __future__ import annotations
import json, time, threading, re
from pathlib import Path
import sys

# Ensure project root in path
ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import streamlit as st

from src.orchestrator.workflow import run_pipeline, SKILL_GRAPH, build_waves, OUTPUTS
from src.io.render import to_markdown, save_markdown, SECTIONS
from src.data.akshare_tool import (
    detect_market, normalize_code,
)
from src.data.xtquant_tool import fetch_context_with_db_cache
from src.data.manual_loader import (
    load_manual_context, has_human_manual_files, assess_market_data_quality, is_market_data_sufficient,
    save_akshare_snapshot, _default_root, find_manual_files,
    filter_akshare_non_financial,
    load_industry_reference, find_industry_reference_files,
)




def parse_target_input(raw: str) -> tuple[str, str]:
    """解析多市场输入。
支持示例:
  - "600519 贵州茅台"   -> ("600519", "贵州茅台")        A 股
  - "002129 TCL中环"    -> ("002129", "TCL中环")
  - "00700 腾讯控股"    -> ("00700", "腾讯控股")          港股
  - "AAPL 苹果"         -> ("AAPL", "苹果")                美股
  - "AAPL"              -> ("AAPL", "AAPL")
  - "贵州茅台"          -> ("", "贵州茅台")
返回 (code, target_name)
"""
    raw = (raw or "").strip()
    if not raw:
        return "", ""
    parts = [p for p in re.split(r"[\s,，、]+", raw) if p]
    code, name_parts = "", []
    for tok in parts:
        if code:
            name_parts.append(tok)
            continue
        # A 股 (6 位) / 港股 4-5 位
        if re.fullmatch(r"\d{4,6}", tok):
            code = tok
            continue
        # 美股: 1-5 位纯字母 (可含 .)
        if re.fullmatch(r"[A-Za-z][A-Za-z0-9.\-]{0,5}", tok) and len(tok) <= 6:
            code = tok.upper()
            continue
        name_parts.append(tok)
    name = "".join(name_parts) if name_parts else code
    return code, name


from functools import lru_cache


@lru_cache(maxsize=1)
def _load_a_share_name_table():
    """全量加载 A 股代码-名称对照表 (约 5500 条, 进程内缓存)。"""
    try:
        import akshare as ak
        df = ak.stock_info_a_code_name()
        return dict(zip(df["code"].astype(str), df["name"].astype(str)))
    except Exception:
        return {}


@lru_cache(maxsize=256)
def resolve_stock_name(code: str) -> str:
    """根据代码查股票简称。
A 股 (6 位数字): akshare 个股或全量对照表
港股/美股: 通过财务接口反查 SECURITY_NAME_ABBR
"""
    if not code:
        return ""
    try:
        market = detect_market(code)
        code = normalize_code(code, market)
        import akshare as ak

        if market == "A":
            try:
                df = ak.stock_individual_info_em(symbol=code)
                if df is not None and not df.empty:
                    for _, row in df.iterrows():
                        k = str(row.get("item", ""))
                        if "名称" in k or k.strip() in ("股票简称", "证券简称"):
                            v = str(row.get("value", "")).strip()
                            if v:
                                return v
            except Exception:
                pass
            table = _load_a_share_name_table()
            return table.get(code, "")

        if market == "HK":
            try:
                df = ak.stock_financial_hk_analysis_indicator_em(symbol=code, indicator="年度")
                if df is not None and not df.empty:
                    return str(df.iloc[0].get("SECURITY_NAME_ABBR", "")).strip()
            except Exception:
                pass

        if market == "US":
            try:
                df = ak.stock_financial_us_analysis_indicator_em(symbol=code, indicator="年报")
                if df is not None and not df.empty:
                    return str(df.iloc[0].get("SECURITY_NAME_ABBR", "")).strip()
            except Exception:
                pass
    except Exception:
        pass
    return ""



# ---------- 页面配置 ----------
st.set_page_config(
    page_title="AI 基本面分析工作流",
    page_icon="🤖",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ---------- 侧边栏样式（仅适度收紧标题/分隔线, 保留控件呼吸空间） ----------
st.markdown("""
<style>
/* 侧边栏整体内边距: 顶部尽量贴顶, 让 "分析配置" 上移 */
section[data-testid="stSidebar"] > div:first-child {
    padding-top: 0.25rem !important;
    padding-bottom: 1rem;
}
/* 覆盖 Streamlit 侧边栏内层容器顶部 padding (新版结构) */
section[data-testid="stSidebar"] div[data-testid="stSidebarUserContent"],
section[data-testid="stSidebar"] .block-container {
    padding-top: 0.25rem !important;
}
/* 侧边栏第一个可见块去掉上外边距 (含 header/markdown 等) */
section[data-testid="stSidebar"] [data-testid="stVerticalBlock"] > div:first-child,
section[data-testid="stSidebar"] [data-testid="stVerticalBlock"] > div:first-child > * {
    margin-top: 0 !important;
    padding-top: 0 !important;
}
/* 标题(h1/h2/h3) 上下间距适度压缩; 首个标题彻底贴顶 */
section[data-testid="stSidebar"] h1,
section[data-testid="stSidebar"] h2,
section[data-testid="stSidebar"] h3 {
    margin-top: 0.25rem !important;
    margin-bottom: 0.4rem !important;
    padding-top: 0 !important;
    line-height: 1.25 !important;
}
section[data-testid="stSidebar"] h1:first-child,
section[data-testid="stSidebar"] h2:first-child,
section[data-testid="stSidebar"] h3:first-child {
    margin-top: 0 !important;
}
/* 分隔线适度收紧 */
section[data-testid="stSidebar"] hr {
    margin-top: 0.6rem !important;
    margin-bottom: 0.6rem !important;
}
/* expander 标题上下间距收紧 */
section[data-testid="stSidebar"] [data-testid="stExpander"] {
    margin-top: 0.25rem !important;
    margin-bottom: 0.25rem !important;
}
/* caption 行距适度 */
section[data-testid="stSidebar"] .stCaption,
section[data-testid="stSidebar"] small {
    margin-top: 0.15rem !important;
    margin-bottom: 0.15rem !important;
    line-height: 1.3 !important;
}

/* ---------- 概览卡片 metric: 缩字号 + 允许换行（强力覆盖 Streamlit 默认） ---------- */
/* metric 顶层容器允许内容溢出换行 */
[data-testid="stMetric"],
div[data-testid="stMetric"] {
    overflow: visible !important;
    min-width: 0 !important;
}
/* value 容器（包含数字/文本的整段） */
[data-testid="stMetricValue"],
div[data-testid="stMetricValue"],
[data-testid="stMetricValue"] > *,
[data-testid="stMetricValue"] div {
    font-size: 0.95rem !important;
    line-height: 1.3 !important;
    font-weight: 600 !important;
    white-space: normal !important;
    word-break: break-word !important;
    overflow-wrap: anywhere !important;
    overflow: visible !important;
    text-overflow: clip !important;
    max-width: 100% !important;
    height: auto !important;
    min-height: 0 !important;
}
/* label */
[data-testid="stMetricLabel"],
[data-testid="stMetricLabel"] p,
[data-testid="stMetricLabel"] div {
    font-size: 0.82rem !important;
    line-height: 1.2 !important;
    white-space: normal !important;
}
/* 列容器内部不要裁剪 */
[data-testid="column"] {
    overflow: visible !important;
    min-width: 0 !important;
}

/* ---------- 背景信息文件 uploader: 压缩 dropzone 高度 ---------- */
section[data-testid="stSidebar"] [data-testid="stFileUploaderDropzone"],
[data-testid="stFileUploaderDropzone"] {
    min-height: 0 !important;
    padding: 0.35rem 0.75rem !important;
}
[data-testid="stFileUploaderDropzoneInstructions"] {
    padding: 0 !important;
    margin: 0 !important;
}
[data-testid="stFileUploaderDropzoneInstructions"] > div {
    gap: 0.25rem !important;
}
[data-testid="stFileUploaderDropzoneInstructions"] small,
[data-testid="stFileUploaderDropzoneInstructions"] span {
    font-size: 0.78rem !important;
    line-height: 1.15 !important;
}
[data-testid="stFileUploaderDropzone"] button {
    padding-top: 0.2rem !important;
    padding-bottom: 0.2rem !important;
    min-height: 0 !important;
}

</style>
""", unsafe_allow_html=True)



# 屏蔽 Streamlit 内置全局快捷键 (R/C/S/?)
# 这些键会在用户按 Ctrl+C 等时被意外触发, 干扰复制等正常操作
st.markdown("""
<script>
(function(){
  // 监听 capture 阶段, 在 Streamlit 的 handler 之前拦截
  const HOTKEYS = new Set(['r', 'R', 'c', 'C', 's', 'S', '?']);
  document.addEventListener('keydown', function(e){
    // 若焦点在可输入元素中, 不拦截
    const t = e.target;
    const tag = (t && t.tagName) ? t.tagName.toUpperCase() : '';
    const isEditable = tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' ||
                        (t && t.isContentEditable);
    if (isEditable) return;
    // 若带任意修饰键 (Ctrl/Meta/Alt), 一定不是 Streamlit 单键快捷键, 放行让浏览器/系统处理
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    if (HOTKEYS.has(e.key)) {
      e.stopPropagation();
    }
  }, true);
})();
</script>
""", unsafe_allow_html=True)

st.title("🤖 AI 辅助基本面公司分析")
st.caption("13 Skill 并行 Agent 工作流 · 7 Wave 依赖编排 · Markdown 形态校验 + meta 校验 · 全中文报告")
# ---------- 屏蔽 Streamlit 默认热键 (R/C/S/?) ----------
# 使用 st.html (Streamlit 1.49+) 替代已弃用的 components.v1.html。
# st.html 直接注入主页 DOM (非 iframe), 脚本里直接用 document/window 即可。
st.html(
    """
    <script>
    (function() {
        if (document.__hotkeysBlocked) return;
        document.__hotkeysBlocked = true;

        function isEditable(el) {
            if (!el) return false;
            var tag = (el.tagName || "").toLowerCase();
            if (tag === "input" || tag === "textarea" || tag === "select") return true;
            if (el.isContentEditable) return true;
            return false;
        }
        function block(e) {
            if (e.ctrlKey || e.metaKey || e.altKey) return;
            var k = (e.key || "").toLowerCase();
            if (["r", "c", "s", "?"].indexOf(k) === -1) return;
            var active = document.activeElement;
            if (isEditable(e.target) || isEditable(active)) return;
            e.stopImmediatePropagation();
            e.stopPropagation();
            e.preventDefault();
        }
        document.addEventListener("keydown",  block, true);
        document.addEventListener("keyup",    block, true);
        document.addEventListener("keypress", block, true);
        window.addEventListener("keydown",  block, true);
        window.addEventListener("keyup",    block, true);
        window.addEventListener("keypress", block, true);
        try { console.log("[hotkey-blocker] installed"); } catch(_) {}
    })();
    </script>
    """,
    unsafe_allow_javascript=True,
)





# ---------- 会话状态 ----------
if "running" not in st.session_state:
    st.session_state.running = False
if "results" not in st.session_state:
    st.session_state.results = None
if "events" not in st.session_state:
    st.session_state.events = []
if "target" not in st.session_state:
    st.session_state.target = ""
# 批量分析专用会话状态
if "batch_running" not in st.session_state:
    st.session_state.batch_running = False
if "batch_events" not in st.session_state:
    st.session_state.batch_events = []
if "batch_result" not in st.session_state:
    st.session_state.batch_result = None
if "batch_thread" not in st.session_state:
    st.session_state.batch_thread = None
# 单公司: 暂停/恢复
if "single_pause_flag" not in st.session_state:
    st.session_state.single_pause_flag = None  # threading.Event 实例
if "single_paused_results" not in st.session_state:
    st.session_state.single_paused_results = None  # 上次暂停时的 partial results
if "single_paused_meta" not in st.session_state:
    st.session_state.single_paused_meta = None  # 保存 target/context/provider/model, 便于 resume
# 批量: 暂停/恢复
if "batch_pause_flag" not in st.session_state:
    st.session_state.batch_pause_flag = None
if "batch_resume_state" not in st.session_state:
    st.session_state.batch_resume_state = None

# ---------- 侧边栏: 输入表单 ----------
with st.sidebar:
    # 模型选择已下移到"高级选项"上方; 此处先给兜底, 避免"加载已有结果"分支引用未定义
    model = None
    provider = None

    st.header("⚙️ 分析配置")

    mode = st.radio(
        "运行模式",
        ["🚀 跑新分析", "📊 批量分析", "📂 加载已有结果"],
        help="🚀 单公司深度分析 (5-10 分钟)；📊 一次分析多家 (串行, 失败跳过, 可选生成对比报告)；📂 加载已有 JSON 秒级重渲染。",
    )

    if mode == "🚀 跑新分析":
        raw_input = st.text_input(
            "分析对象 *",
            value="600519 贵州茅台",
            help="支持「代码 名称」「名称 代码」「仅代码」「仅名称」。\n例: 002129 TCL中环 / 贵州茅台 / 600519",
        )
        code, target = parse_target_input(raw_input)
        # 若用户只给了代码、没有给名称(或名称等于代码), 自动查询股票简称
        if code and (not target or target == code):
            with st.spinner(f"查询 {code} 名称..."):
                resolved = resolve_stock_name(code)
            if resolved:
                target = resolved
        # 把代码和名称合并到 target, 使报告文件名与 LLM 内的 "分析对象" 同时含两者
        # 例: code="002386" + target="天原股份" => target="002386 天原股份"
        if code and target and target != code and code not in target:
            target = f"{code} {target}"
        elif code and not target:
            target = code
        if code or target:
            preview = []
            if code:
                market = detect_market(code)
                market_label = {"A": "A 股", "HK": "港股", "US": "美股", "UNKNOWN": "未知"}.get(market, market)
                preview.append(f"代码: `{code}` ({market_label})")
            if target:
                preview.append(f"名称: `{target}`")
            st.caption(" · ".join(preview))

            # 数据新鲜度预览: 查询 financial_data.db 的 data_freshness 视图
            _force_refresh = False
            try:
                _code_strip = (code or "").strip()
                if _code_strip:
                    import sqlite3 as _sqlite3_fresh
                    from src.data.local_db import DEFAULT_DB_PATH as _fresh_db_path
                    _fresh_conn = _sqlite3_fresh.connect(_fresh_db_path)
                    _fresh_row = _fresh_conn.execute(
                        "SELECT latest_period, latest_ingest, current_field_count FROM data_freshness WHERE stock_code=?",
                        (_code_strip,)
                    ).fetchone()
                    _fresh_conn.close()
                    if _fresh_row:
                        _period, _ingest, _fields = _fresh_row
                        _p = str(_period)
                        _period_label = f"{_p[:4]}-{_p[4:6]}-{_p[6:8]}" if len(_p) == 8 else _p
                        from datetime import datetime as _dt_fresh
                        # 按财报披露窗口判断新鲜度（非绝对天数）
                        _yr = int(_p[:4])
                        _mo = int(_p[4:6])
                        _next_label = "未知"
                        _deadline = None
                        if _mo == 3:
                            _next_label = f"{_yr}-06-30 半年报"
                            _deadline = _dt_fresh(_yr, 8, 31)
                        elif _mo == 6:
                            _next_label = f"{_yr}-09-30 三季报"
                            _deadline = _dt_fresh(_yr, 10, 31)
                        elif _mo == 9:
                            _next_label = f"{_yr}-12-31 年报"
                            _deadline = _dt_fresh(_yr + 1, 4, 30)
                        elif _mo == 12:
                            _next_label = f"{_yr+1}-03-31 一季报"
                            _deadline = _dt_fresh(_yr + 1, 4, 30)
                        _now = _dt_fresh.now()
                        if _deadline:
                            _days = (_deadline - _now).days
                            if _days > 0:
                                _fresh_icon = "🟢"
                                _fresh_hint = f"下一期 {_next_label} 披露截止 {_deadline.strftime('%m-%d')}，还有 {_days} 天"
                            elif _days > -15:
                                _fresh_icon = "🟡"
                                _fresh_hint = f"{_next_label} 披露窗口期，建议刷新"
                            else:
                                _fresh_icon = "🔴"
                                _fresh_hint = f"{_next_label} 应已披露，数据过期"
                        else:
                            _fresh_icon = "⚪"
                            _fresh_hint = "无法判断报告期"
                        st.info(
                            f"{_fresh_icon} **数据新鲜度**\n\n"
                            f"- 最新报告期: `{_period_label}`\n"
                            f"- 状态: {_fresh_hint}\n"
                            f"- 最近拉取: {_ingest}\n"
                            f"- 当前字段数: {_fields:,}"
                        )
                    else:
                        st.warning(f"📊 数据库暂无 `{_code_strip}` 的数据，分析时将自动通过 xtquant 拉取入库")
                else:
                    st.info("🌐 未识别到股票代码，将仅依赖上传/文本背景")
            except Exception as _e:
                st.warning(f"数据新鲜度查询失败: {type(_e).__name__}: {_e}")

            # 强制刷新数据复选框
            if (code or "").strip():
                _force_refresh = st.checkbox(
                    "🔄 强制刷新数据（重新从 xtquant 拉取）",
                    value=False,
                    help="勾选后在分析前会先调用 xtquant 重新拉取该公司最新数据并入库，耗时约 30-60 秒。"
                )

        with st.expander("💡 背景信息能补充什么？", expanded=False):
            st.markdown("""
**适合补充**（akshare 拉不到的「软信息」）：
- **主营业务/产品线**: 如「光伏单晶硅片市占率约23%」
- **管理层/股东背景**: 持股、增减持、回购、激励
- **行业景气**: 上游价格、技术路线、产能周期
- **政策与监管**: 关税、行业政策、税制变化
- **近期重大事件**: 定增、并购、回购、客户/订单变化

**不要重复**（系统已自动拉取）：
- ❌ 财务数据（营收/利润/ROE/资产负债率）
- ❌ 股价、市值、行情走势
- ❌ 股东名单
""")
        ctx_file = st.file_uploader(
            "📎 背景信息文件（可选）",
            type=["txt", "md"],
            help="上传 .txt / .md。可上传行业研究报告或其他背景信息，内容会和数据库数据、文本框一起拼接喂给 LLM。",
        )
        ctx_text = st.text_area(
            "👈 在左侧填写表单后点击「开始分析」，或选择「加载已有结果」秒级预览历史报告。",
            value="",
            height=140,
            placeholder="例：\n- 2024年单晶硅片市占率约23%，仅次于隆基\n- N型TOPCon产能Q3投产\n- 6月硅料价格反弹至50元/kg",
            help="可与上传文件同时使用，两者会拼接在一起。",
        )

        # ---------- 三态一按钮: 开始 / 暂停 / 继续; 终止仅在已暂停时出现 ----------
        _is_running_s = bool(st.session_state.running)
        _is_paused_s = (not _is_running_s) and bool(st.session_state.single_paused_results)

        run_btn = False  # 兼容后续 "if run_btn:" 触发块
        if _is_running_s:
            # 运行中 -> 按钮变 "暂停分析"; 若暂停信号已发, 置灰并提示"暂停中..."
            _pause_pending = (st.session_state.single_pause_flag is not None) and st.session_state.single_pause_flag.is_set()
            _pause_label = "⏳ 暂停中..." if _pause_pending else "⏸ 暂停分析"
            if st.button(_pause_label, key="single_pause_btn",
                         disabled=_pause_pending or (st.session_state.single_pause_flag is None),
                         use_container_width=True):
                if st.session_state.single_pause_flag:
                    st.session_state.single_pause_flag.set()
                    st.info("已发送暂停信号, 等待当前 wave 内 skill 完成...")
        elif _is_paused_s:
            # 已暂停 -> 按钮变 "继续分析"
            if st.button("▶️ 继续分析", key="single_resume_btn",
                         type="primary", use_container_width=True):
                _meta = st.session_state.get("single_paused_meta") or {}
                if not _meta:
                    st.warning("缺少 resume meta, 请重新点「开始分析」")
                else:
                    st.session_state.running = True
                    st.session_state.events = []
                    st.session_state.results = None
                    st.session_state.target = _meta.get("target", "")
                    _rpflag = threading.Event()
                    st.session_state.single_pause_flag = _rpflag
                    _rargs = dict(_meta)
                    _rargs["initial_results"] = st.session_state.single_paused_results
                    st.session_state.single_paused_results = None
                    _rbox: dict = {}
                    _rth = threading.Thread(
                        target=_run_in_thread,
                        args=(_rargs, st.session_state.events, _rbox, _rpflag),
                        daemon=True,
                    )
                    _rth.start()
                    st.session_state.thread = _rth
                    st.session_state.result_box = _rbox
                    st.rerun()
            # 已暂停时才显示 "终止" (放弃恢复, 清理状态)
            if st.button("⏹ 终止", key="single_abort_btn", use_container_width=True):
                st.session_state.single_paused_results = None
                st.session_state.single_paused_meta = None
                st.session_state.single_pause_flag = None
                st.rerun()
        else:
            # 空闲 -> "开始分析"
            run_btn = st.button("🚀 开始分析",
                                type="primary",
                                use_container_width=True,
                                key="single_run_btn")

    elif mode == "📊 批量分析":
        # ---------- 批量分析模式 ----------
        st.markdown("**📋 输入多个标的（每行一个）**")
        batch_input = st.text_area(
            "分析对象列表 *",
            value="",
            height=180,
            placeholder="每行一个标的, 支持格式:\n002648 卫星化学\n300558 贝达药业\n600519,贵州茅台\n002386  # 只有代码也行\n# 以 # 开头的行会被忽略",
            help="串行执行, 失败自动跳过。",
        )
        industry_name = st.text_input(
            "行业名称（可选）",
            value="",
            placeholder="例：新能源材料 / 光伏 / 医药 / 白酒",
            help="用于对比报告文件名; 留空则由 LLM 从公司列表推断。",
        )
        # 快速预览: 解析出的标的
        from src.batch import parse_targets_from_strings as _pt
        _parsed_specs = _pt(batch_input.splitlines()) if batch_input.strip() else []
        if _parsed_specs:
            st.info(f"✅ 已解析 **{len(_parsed_specs)}** 只标的: " +
                    " · ".join(f"`{s.display}`" for s in _parsed_specs))

        # ---------- 批量: 三态一按钮; 终止仅在已暂停时出现 ----------
        _is_running_b = bool(st.session_state.batch_running)
        _is_paused_b = (not _is_running_b) and bool(st.session_state.batch_resume_state)

        batch_run_btn = False  # 兼容后续触发块
        if _is_running_b:
            _bp_pending = (st.session_state.batch_pause_flag is not None) and st.session_state.batch_pause_flag.is_set()
            _bp_label = "⏳ 暂停中..." if _bp_pending else "⏸ 暂停分析"
            if st.button(_bp_label, key="batch_pause_btn",
                         disabled=_bp_pending or (st.session_state.batch_pause_flag is None),
                         use_container_width=True):
                if st.session_state.batch_pause_flag:
                    st.session_state.batch_pause_flag.set()
                    st.info("已发送批量暂停信号, 等待当前公司当前 wave 完成...")
        elif _is_paused_b:
            if st.button("▶️ 继续分析", key="batch_resume_btn",
                         type="primary", use_container_width=True):
                if not _parsed_specs:
                    st.warning("请保持标的输入框内容不变后再点「继续分析」")
                else:
                    st.session_state.batch_running = True
                    st.session_state.batch_events = []
                    st.session_state.batch_result = None
                    _bpflag2 = threading.Event()
                    st.session_state.batch_pause_flag = _bpflag2
                    _rstate = st.session_state.batch_resume_state
                    st.session_state.batch_resume_state = None
                    _bbox2: dict = {}
                    _bth2 = threading.Thread(
                        target=_run_batch_in_thread,
                        args=(
                            _parsed_specs, industry_name.strip(),
                            ("codex" if provider == "APIKEY-FUN" else provider), model, workers,
                            st.session_state.batch_events, _bbox2,
                        ),
                        kwargs={"pause_flag": _bpflag2, "resume_state": _rstate},
                        daemon=True,
                    )
                    _bth2.start()
                    st.session_state.batch_thread = _bth2
                    st.session_state.batch_box = _bbox2
                    st.rerun()
            if st.button("⏹ 终止", key="batch_abort_btn", use_container_width=True):
                st.session_state.batch_resume_state = None
                st.session_state.batch_pause_flag = None
                st.rerun()
        else:
            batch_run_btn = st.button(
                "🚀 开始分析",
                type="primary",
                disabled=not _parsed_specs,
                use_container_width=True,
                key="batch_run_btn",
            )

        with st.expander("批量分析说明", expanded=False):
            st.markdown(
                "**执行逻辑**:\n"
                "- 逐个串行分析 (单公司内部仍 13 skill 并行)\n"
                "- 某家数据不足失败时**自动跳过**继续下一家\n"
                "- 每家跑完立即落盘 Markdown 到 outputs/ 和 Obsidian (如配置)\n"
                "- 全部结束后, 结果区会出现「生成横向对比报告」按钮, 需要时点击即可 (无需重跑分析)\n\n"
                "**预计耗时**: 单家 5-10 分钟 × 家数 (串行). 10 家约 1 小时。"
            )

        # 让下面的高级选项(模型/并发)对批量分析也生效
        run_btn = False  # 复用变量, 避免走 "跑新分析" 分支

    else:
        existing = sorted(OUTPUTS.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
        if not existing:
            st.info("outputs/ 下还没有 JSON 结果文件。")
            run_btn = False
        else:
            options = [f"{p.name} ({time.strftime('%m-%d %H:%M', time.localtime(p.stat().st_mtime))})"
                       for p in existing]
            idx = st.selectbox("选择已有结果", range(len(existing)),
                               format_func=lambda i: options[i])
            target = st.text_input("报告标题", value=existing[idx].stem.split("_")[0])
            load_btn = st.button("📂 加载并渲染", type="primary", use_container_width=True)
            if load_btn:
                data = json.loads(existing[idx].read_text(encoding="utf-8"))
                st.session_state.results = data
                st.session_state.target = target
                st.session_state.events = []
                st.success(f"已加载 {existing[idx].name}")
            run_btn = False

    with st.expander("高级选项", expanded=False):
        st.markdown("**模型选择**")
        provider = st.selectbox(
            "模型供应商",
            ["xfyun", "APIKEY-FUN", "deepseek", "ark"],
            index=0,
            help="xfyun=讯飞星火 Coding MaaS（xopkimik26=Kimi-K2.6 256k 默认 / xopglm51=GLM-5.1 200k 可选）；APIKEY-FUN=OpenAI/Codex 中转（深度推理慢，5-20 min）；deepseek=DeepSeek 官方 API（更快更便宜）；ark=火山方舟 coding 中转（多家模型聚合）",
        )
        if provider == "APIKEY-FUN":
            codex_models = ["gpt-5.6-sol", "gpt-5.6-terra", "gpt-5.6-luna", "gpt-5.5", "gpt-5.4", "gpt-5.4-mini", "gpt-5.3-codex", "gpt-5.2"]
            model = st.selectbox("模型", codex_models, index=0)
        elif provider == "deepseek":
            ds_models = ["deepseek-v4-pro", "deepseek-v4-flash"]
            model = st.selectbox(
                "模型",
                ds_models,
                index=0,
                help="deepseek-v4-pro=深度推理（强）；deepseek-v4-flash=快+便宜",
            )
        elif provider == "xfyun":
            xfyun_models = ["xopkimik26", "xopglm51"]
            model = st.selectbox(
                "模型",
                xfyun_models,
                index=0,
                help="讯飞星火 Coding MaaS: xopkimik26 = Kimi-K2.6 上下文 256k（默认）；xopglm51 = GLM-5.1 上下文 200k（可选）",
            )
        else:  # ark 火山方舟
            ark_models = [
                "ark-code-latest",
                "glm-latest",
                "doubao-seed-2.0-pro",
                "doubao-seed-2.0-code",
                "doubao-seed-2.0-lite",
                "doubao-seed-2.0-mini",
                "doubao-embedding-vision",
                "minimax-m2.7",
                "minimax-m3",
                "glm-5.1",
                "glm-5.2",
                "kimi-k2.6",
                "kimi-k2.7-code",
                "deepseek-v4-pro",
                "deepseek-v4-flash",
            ]
            model = st.selectbox(
                "模型",
                ark_models,
                index=0,
                help="火山方舟 coding 中转, OpenAI 协议兼容; ark-code-latest=默认编码模型",
            )
        st.caption(f"当前: `{provider}` · `{model}`")

        st.markdown("---")
        st.markdown("**并发设置**")
        workers = st.slider("每 wave 最大并发", 1, 8, 4)

# ---------- 进度收集（线程安全） ----------
def _run_in_thread(args, events_list, result_box, pause_flag=None):
    """Run pipeline in background and collect events into a list.
    支持 pause_flag (threading.Event) 和 initial_results (从 args 里取, 用于 resume)."""
    def cb(ev):
        ev["timestamp"] = time.time()
        events_list.append(ev)
    try:
        res = run_pipeline(
            target=args["target"],
            context=args["context"],
            model=args["model"],
            max_workers=args["workers"],
            progress_cb=cb,
            provider=args.get("provider"),
            pause_flag=pause_flag,
            initial_results=args.get("initial_results"),
            run_metadata=args.get("run_metadata"),
        )
        result_box["results"] = res
    except Exception as e:
        result_box["error"] = str(e)
        events_list.append({"event": "fatal", "error": str(e), "timestamp": time.time()})


# ---------- 触发新分析 ----------
if mode == "🚀 跑新分析" and run_btn:
    if not target.strip():
        st.error("请填写分析对象")
        st.stop()

    # 组装 context（DB 优先：financial_data.db > xtquant 拉取入库 > 上传/文本）
    context_parts: list[str] = []
    data_metadata = {
        "manual": {"used": False, "files": [], "root": ""},
        "akshare": {"used": False, "filtered_to_non_financial": False, "quality": {}, "snapshot": ""},
        "extra_context": {"used": False, "sources": []},
    }

    # 数据源提示: 写入 session_state, 让 rerun 后依然可见
    st.session_state.data_source_msgs = []
    def _ds_log(kind: str, text: str):
        """kind: 'success' | 'info' | 'warning' | 'error'"""
        st.session_state.data_source_msgs.append((kind, text))
        getattr(st, kind)(text)

    # 1) financial_data.db 第一优先: DB 有数据直接返回, 没有则 xtquant 拉取入库
    if code.strip():
        try:
            # 强制刷新: 先从 xtquant 重新拉取入库（追加式：值不变跳过）
            if _force_refresh:
                with st.spinner("正在从 xtquant 强制刷新数据（约 30-60 秒）..."):
                    from src.data.local_db import LocalDB as _LocalDB_refresh
                    _LocalDB_refresh().import_from_xtquant(code.strip())
            with st.spinner("正在从本地数据库加载..."):
                db_text = fetch_context_with_db_cache(code.strip())
                db_quality = assess_market_data_quality(db_text)
                db_ok = is_market_data_sufficient(db_text)
                data_metadata["akshare"].update({
                    "used": bool(db_text),
                    "raw_chars": len(db_text or ""),
                    "quality": db_quality,
                })
            if db_text:
                context_parts.append(db_text)
                try:
                    snap_path = save_akshare_snapshot(db_text, code.strip(), target.strip())
                    if db_ok:
                        if snap_path:
                            data_metadata["akshare"]["snapshot"] = str(snap_path)
                            _ds_log("success", f"🗄️ **数据来源: 本地数据库** - 完整, 已快照到 `{snap_path.name}`")
                        else:
                            _ds_log("success", "🗄️ **数据来源: 本地数据库** - 数据完整")
                    else:
                        if snap_path:
                            _ds_log("warning", f"🗄️ **数据来源: 本地数据库** - 数据不完整, 快照已保存到 `{snap_path.name}`")
                        else:
                            _ds_log("warning", f"🗄️ **数据来源: 本地数据库** - 未能拉到 {code} 的核心财务指标, 将依赖上传/文本数据")
                except Exception as _e:
                    import traceback
                    _ds_log("error", f"❌ 快照保存失败: {type(_e).__name__}: {_e}")
                    with st.expander("🔍 快照异常详情", expanded=False):
                        st.code(traceback.format_exc())
            else:
                _ds_log("warning", f"📊 数据库无 {code} 的数据, 将依赖上传/文本数据")
        except Exception as e:
            import traceback
            tb = traceback.format_exc()
            _ds_log("warning", f"数据库拉取失败: {type(e).__name__}: {e}")
            with st.expander("🔍 异常详情 (供排查)", expanded=False):
                st.code(tb)


    # 2) 用户上传文件: 始终附加（支持行业研究报告手动上传）
    if ctx_file is not None:
        uploaded_text = ctx_file.read().decode("utf-8", errors="ignore")
        _fname = getattr(ctx_file, "name", "")
        _is_industry = any(kw in _fname for kw in ("行业", "产业链", "industry", "INDUSTRY"))
        if _is_industry:
            # 行业分析报告: 包上 ### 行业分析参考 标签, 让各 skill 能通过 context_sections 命中
            context_parts.append(f"### 行业分析参考\n\n> 以下内容来自用户上传的行业分析报告（{_fname}），供各分析模块参考。\n> **若该报告的行业与分析对象所属行业不匹配，请忽略此段内容，不要强行关联。**\n\n{uploaded_text}")
            _ds_log("info", f"📋 **已加载行业分析参考报告** (`{_fname}`, {len(uploaded_text):,} 字符)")
        else:
            context_parts.append(uploaded_text)
            _ds_log("info", f"📎 已附加用户上传的背景信息文件 (`{_fname}`)")
        data_metadata["extra_context"]["used"] = True
        data_metadata["extra_context"]["sources"].append({
            "type": "uploaded_file",
            "name": _fname,
            "chars": len(uploaded_text),
            "industry_reference": _is_industry,
        })

    # 3) 文本框始终生效
    if ctx_text.strip():
        context_parts.append(ctx_text.strip())
        data_metadata["extra_context"]["used"] = True
        data_metadata["extra_context"]["sources"].append({
            "type": "inline_text",
            "chars": len(ctx_text.strip()),
        })

    context_text = "\n\n".join(context_parts)

    # 启动后台线程
    st.session_state.running = True
    st.session_state.events = []
    st.session_state.results = None
    st.session_state.target = target

    # 创建 pause_flag 供 UI 侧按钮触发; 若是 resume, 带上 initial_results
    _pflag = threading.Event()
    st.session_state.single_pause_flag = _pflag
    _initial_results = None
    if st.session_state.get("single_paused_results"):
        _initial_results = st.session_state.single_paused_results
        # 触发 resume 后立即清空, 避免重复恢复
        st.session_state.single_paused_results = None

    result_box: dict = {}
    _thread_args = {
        "target": target,
        "context": context_text,
        "model": model,
        "workers": workers,
        # UI 显示用 "APIKEY-FUN", 后端 LLMClient 只认 "codex", 这里做个映射
        "provider": "codex" if provider == "APIKEY-FUN" else provider,
        "initial_results": _initial_results,
        "run_metadata": data_metadata,
    }
    # 保存 meta 便于 resume 时复用
    st.session_state.single_paused_meta = _thread_args
    th = threading.Thread(
        target=_run_in_thread,
        args=(_thread_args, st.session_state.events, result_box, _pflag),
        daemon=True,
    )
    th.start()
    st.session_state.thread = th
    st.session_state.result_box = result_box
    st.rerun()


# ---------- 历史 JSON 快照扫描 (用于事后横向对比) ----------
def _list_history_snapshots() -> list[dict]:
    """扫描 outputs/*.json, 按代码分组, 返回 [{code, name, display, latest_ts, latest_path, all_paths}]."""
    import re as _re
    out_dir = Path("outputs")
    if not out_dir.exists():
        return []
    # 文件名格式: {code}{name}_{yyyymmdd}_{hhmmss}.json
    _pat = _re.compile(r"^(?P<code>\d{5,6})(?P<name>.+?)_(?P<ts>\d{8}_\d{6})\.json$")
    buckets: dict[str, dict] = {}
    for _p in sorted(out_dir.glob("*.json")):
        m = _pat.match(_p.name)
        if not m:
            continue
        _code = m.group("code")
        _name = m.group("name")
        _ts = m.group("ts")
        _entry = buckets.setdefault(_code, {"code": _code, "name": _name, "display": f"{_code} {_name}",
                                             "latest_ts": _ts, "latest_path": _p, "all_paths": []})
        _entry["all_paths"].append((_ts, _p))
        if _ts > _entry["latest_ts"]:
            _entry["latest_ts"] = _ts
            _entry["latest_path"] = _p
            _entry["name"] = _name
            _entry["display"] = f"{_code} {_name}"
    return sorted(buckets.values(), key=lambda x: x["latest_ts"], reverse=True)


def _load_history_as_batch_items(paths: list[Path]):
    """把选中的历史 JSON 加载为 BatchItemResult 列表, 供 build_cross_report 使用."""
    from src.batch import BatchItemResult, TargetSpec
    items = []
    for _p in paths:
        try:
            _data = json.loads(_p.read_text(encoding="utf-8"))
        except Exception:
            continue
        # 从文件名反推 code/name
        import re as _re2
        m = _re2.match(r"^(?P<code>\d{5,6})(?P<name>.+?)_\d{8}_\d{6}\.json$", _p.name)
        _code = m.group("code") if m else ""
        _name = m.group("name") if m else _p.stem
        _spec = TargetSpec(code=_code, name=_name, context="")
        items.append(BatchItemResult(
            spec=_spec, ok=True, md_path=None,
            results=_data, error="", elapsed_sec=0.0,
        ))
    return items


# ---------- 数据来源提示 (rerun 后仍可见) ----------
def _render_data_source_msgs():
    msgs = st.session_state.get("data_source_msgs") or []
    for kind, text in msgs:
        getattr(st, kind)(text)


# ---------- 实时进度显示 ----------
if st.session_state.running:
    th: threading.Thread = st.session_state.get("thread")
    rb: dict = st.session_state.get("result_box", {})

    _render_data_source_msgs()
    st.subheader("📊 实时进度")

    # 解析事件
    evs = st.session_state.events
    plan = next((e for e in evs if e["event"] == "plan"), None)
    waves_plan = plan["waves"] if plan else []
    total_waves = plan["total_waves"] if plan else 8

    done_skills = {e["name"] for e in evs if e["event"] == "skill_done"}
    failed_skills = {e["name"] for e in evs if e["event"] == "skill_failed"}
    skipped_skills = {e["name"] for e in evs if e["event"] == "skill_skipped"}
    finished = next((e for e in evs if e["event"] == "done"), None)

    total_skills = len(SKILL_GRAPH)
    finished_skills = len(done_skills) + len(failed_skills) + len(skipped_skills)
    progress = finished_skills / max(total_skills, 1)
    st.progress(progress, text=f"已完成/跳过 {finished_skills}/{total_skills} 个 Skill")

    if plan:
        cols = st.columns(len(waves_plan))
        for i, (w, col) in enumerate(zip(waves_plan, cols)):
            with col:
                st.markdown(f"**Wave {i+1}**")
                for name in w:
                    if name in failed_skills:
                        st.markdown(f"❌ {name}")
                    elif name in skipped_skills:
                        st.markdown(f"⚠️ {name} `已跳过`")
                    elif name in done_skills:
                        ev = next(e for e in evs if e["event"] == "skill_done" and e["name"] == name)
                        st.markdown(f"✅ {name} `{ev['elapsed']:.1f}s`")
                    else:
                        st.markdown(f"⏳ {name}")

    with st.expander("详细事件日志", expanded=False):
        for ev in evs[-40:]:
            st.text(json.dumps(ev, ensure_ascii=False))

    # 检测暂停事件, 展示提示
    _paused_ev = next((e for e in evs if e.get("event") == "paused_done"), None)

    # 完成判断
    if finished or (not th.is_alive()) or _paused_ev:
        st.session_state.running = False
        _results_from_thread = rb.get("results")
        # 若暂停完成: 保存 partial results 到 session_state, 供 sidebar「继续」按钮使用
        if _results_from_thread and _results_from_thread.get("_paused"):
            st.session_state.single_paused_results = _results_from_thread
            _n_done = len(_results_from_thread.get("_completed_skills") or [])
            st.warning(f"⏸ 已暂停 ({_n_done} 个 skill 完成) — 点侧边栏「▶️ 继续」按钮恢复, 或「⏹ 终止」放弃")
        elif _results_from_thread:
            st.session_state.results = _results_from_thread
            # 清理 resume 缓存
            st.session_state.single_paused_results = None
            st.session_state.single_paused_meta = None
            st.success(f"✅ 全流程完成,总耗时 {finished['total_elapsed']:.1f}s" if finished else "✅ 完成")
        elif rb.get("error"):
            st.error(f"❌ 运行失败: {rb['error']}")
        st.session_state.single_pause_flag = None
        time.sleep(0.5)
        st.rerun()
    else:
        time.sleep(2.0)
        st.rerun()



# ---------- 批量分析: 后台线程 ----------
def _run_batch_in_thread(specs, industry, provider, model, workers, events_list, result_box, pause_flag=None, resume_state=None):
    """在后台线程里跑 run_batch, 事件写入 events_list.
    对比报告改为跑完后按需生成, 这里不再传 cross_report.
    支持 pause_flag (wave 边界暂停) 和 resume_state (从中断处继续)."""
    def cb(ev):
        ev["timestamp"] = time.time()
        # 序列化 spec / item_result, 便于跨线程放入 session_state
        if "spec" in ev and hasattr(ev["spec"], "code"):
            ev["spec"] = {"code": ev["spec"].code, "name": ev["spec"].name, "display": ev["spec"].display}
        if "item_result" in ev:
            ir = ev["item_result"]
            ev["item_result"] = {
                "ok": ir.ok,
                "display": ir.spec.display,
                "md_path": str(ir.md_path) if ir.md_path else None,
                "elapsed_sec": ir.elapsed_sec,
                "error": ir.error,
            }
        events_list.append(ev)
    try:
        from src.batch import run_batch
        res = run_batch(
            specs, industry=industry, provider=provider, model=model,
            max_workers=workers, progress_cb=cb, verbose=False,
            cross_report=False,
            pause_flag=pause_flag,
            resume_state=resume_state,
        )
        # 保存原始 BatchItemResult 列表, 供事后 "生成对比报告" 使用
        result_box["raw_successes"] = res["successes"]
        result_box["raw_failures"] = res["failures"]
        # 若批量暂停, 保存 paused_state 便于 UI 恢复
        if res.get("paused"):
            _prior_succ = [{"code": it.spec.code, "name": it.spec.name, "display": it.spec.display,
                             "md_path": str(it.md_path) if it.md_path else None,
                             "elapsed_sec": it.elapsed_sec, "ok": True} for it in res["successes"]]
            _prior_fail = [{"code": it.spec.code, "name": it.spec.name, "display": it.spec.display,
                             "error": it.error, "elapsed_sec": it.elapsed_sec, "ok": False} for it in res["failures"]]
            _norm_specs = [{"code": s.code, "name": s.name, "display": s.display} for s in res.get("normalized_specs", [])]
            result_box["paused_state"] = {
                "start_index": res.get("paused_at_index") or 1,
                "current_partial_results": res.get("partial_results"),
                "prior_successes": _prior_succ,
                "prior_failures": _prior_fail,
                "normalized_specs": _norm_specs,
            }
        result_box["result"] = {
            "successes": [
                {"display": it.spec.display, "code": it.spec.code, "name": it.spec.name,
                 "md_path": str(it.md_path) if it.md_path else None,
                 "elapsed_sec": it.elapsed_sec}
                for it in res["successes"]
            ],
            "failures": [
                {"display": it.spec.display, "code": it.spec.code, "name": it.spec.name,
                 "error": it.error, "elapsed_sec": it.elapsed_sec}
                for it in res["failures"]
            ],
            "cross_md_path": str(res["cross_md_path"]) if res["cross_md_path"] else None,
            "elapsed_sec": res["elapsed_sec"],
            "industry": res["industry"],
            "timestamp": res["timestamp"],
        }
    except Exception as e:
        import traceback
        result_box["error"] = f"{type(e).__name__}: {e}"
        result_box["traceback"] = traceback.format_exc()
        events_list.append({"event": "fatal", "error": str(e), "timestamp": time.time()})


# ---------- 触发批量分析 ----------
if mode == "📊 批量分析" and "batch_run_btn" in dir() and batch_run_btn:
    if not _parsed_specs:
        st.error("请填写至少一个有效标的")
        st.stop()
    st.session_state.batch_running = True
    st.session_state.batch_events = []
    st.session_state.batch_result = None
    # 创建 pause_flag; 若有 batch_resume_state, 走恢复路径
    _bpflag = threading.Event()
    st.session_state.batch_pause_flag = _bpflag
    _resume_state = st.session_state.get("batch_resume_state")
    if _resume_state:
        st.session_state.batch_resume_state = None  # 立即清空
    _batch_box: dict = {}
    _batch_th = threading.Thread(
        target=_run_batch_in_thread,
        args=(
            _parsed_specs, industry_name.strip(),
            ("codex" if provider == "APIKEY-FUN" else provider), model, workers,
            st.session_state.batch_events, _batch_box,
        ),
        kwargs={"pause_flag": _bpflag, "resume_state": _resume_state},
        daemon=True,
    )
    _batch_th.start()
    st.session_state.batch_thread = _batch_th
    st.session_state.batch_box = _batch_box
    st.rerun()


# ---------- 批量分析: 实时进度 ----------
if st.session_state.batch_running:
    _bth: threading.Thread = st.session_state.get("batch_thread")
    _brb: dict = st.session_state.get("batch_box", {})
    evs = st.session_state.batch_events

    st.subheader("📊 批量分析实时进度")

    started = [e for e in evs if e.get("event") == "target_start"]
    done_events = [e for e in evs if e.get("event") == "target_done"]
    total_batch = (started[0].get("total") if started else len(done_events)) or 1
    finished_n = len(done_events)
    st.progress(finished_n / total_batch, text=f"已完成 {finished_n}/{total_batch} 家")

    for e in done_events:
        ir = e.get("item_result") or {}
        display = ir.get("display", "?")
        dt = ir.get("elapsed_sec", 0)
        if ir.get("ok"):
            _mdp = ir.get("md_path") or "-"
            st.markdown(f"- ✅ **{display}** · {dt/60:.1f} min · 报告: `{_mdp}`")
        else:
            _erm = ir.get("error") or "-"
            st.markdown(f"- ❌ **{display}** · 失败 ({_erm}) · {dt:.1f} s")

    if started and finished_n < len(started):
        cur = started[-1].get("spec") or {}
        cur_display = cur.get("display", "?")

        # 抽取当前公司的 skill 事件 (最后一个 target_start 之后, 尚未有 target_done)
        last_start_ts = started[-1].get("timestamp", 0)
        cur_evs = [e for e in evs if e.get("timestamp", 0) >= last_start_ts
                   and e.get("event") in ("plan", "wave_start", "wave_done", "skill_done", "skill_failed", "skill_skipped", "done")]
        cur_plan = next((e for e in cur_evs if e.get("event") == "plan"), None)
        cur_waves = cur_plan.get("waves", []) if cur_plan else []
        cur_done = {e["name"] for e in cur_evs if e.get("event") == "skill_done"}
        cur_failed = {e["name"] for e in cur_evs if e.get("event") == "skill_failed"}
        cur_skipped = {e["name"] for e in cur_evs if e.get("event") == "skill_skipped"}
        cur_total_skills = len(SKILL_GRAPH)
        cur_finished = len(cur_done) + len(cur_failed) + len(cur_skipped)
        cur_pct = cur_finished / max(cur_total_skills, 1)

        st.markdown(f"### ⏳ 正在分析: **{cur_display}**  ·  {cur_finished}/{cur_total_skills} skill")
        st.progress(cur_pct)

        # 按 wave 展示当前公司的 skill 状态
        if cur_waves:
            _cols = st.columns(len(cur_waves))
            for _i, (_w, _col) in enumerate(zip(cur_waves, _cols)):
                with _col:
                    st.markdown(f"**Wave {_i+1}**")
                    for _name in _w:
                        if _name in cur_failed:
                            st.markdown(f"❌ {_name}")
                        elif _name in cur_skipped:
                            st.markdown(f"⚠️ {_name} `已跳过`")
                        elif _name in cur_done:
                            _ev = next((e for e in cur_evs if e.get("event") == "skill_done" and e.get("name") == _name), None)
                            _dt_s = _ev.get("elapsed", 0) if _ev else 0
                            st.markdown(f"✅ {_name} `{_dt_s:.1f}s`")
                        else:
                            st.markdown(f"⏳ {_name}")
        else:
            st.caption("等待 wave 计划...")

    if (not _bth.is_alive()) or _brb.get("result") or _brb.get("error"):
        st.session_state.batch_running = False
        # 若批量被暂停: 保存 resume_state, 提示用户
        if _brb.get("paused_state"):
            st.session_state.batch_resume_state = _brb["paused_state"]
            _at = _brb["paused_state"].get("start_index", "?")
            _done_ok = len(_brb["paused_state"].get("prior_successes") or [])
            _done_fail = len(_brb["paused_state"].get("prior_failures") or [])
            st.warning(f"⏸ 批量已暂停 (第 {_at} 家; 已完成 {_done_ok} 成功 / {_done_fail} 失败) — 侧边栏点「▶️ 继续」")
        if _brb.get("result"):
            st.session_state.batch_result = _brb["result"]
            # 保存 raw BatchItemResult (含 skill results), 供按钮触发对比报告
            st.session_state.batch_raw_successes = _brb.get("raw_successes", [])
            st.session_state.batch_raw_failures = _brb.get("raw_failures", [])
            st.session_state.batch_industry = _brb["result"].get("industry", "")
            st.session_state.batch_provider = ("codex" if provider == "APIKEY-FUN" else provider)
            st.session_state.batch_model = model
        elif _brb.get("error"):
            st.session_state.batch_result = {"error": _brb["error"], "traceback": _brb.get("traceback", "")}
        st.session_state.batch_pause_flag = None
        time.sleep(0.5)
        st.rerun()
    else:
        time.sleep(3.0)
        st.rerun()


# ---------- 批量分析: 已完成结果展示 ----------
if (not st.session_state.batch_running) and st.session_state.batch_result and mode == "📊 批量分析":
    r = st.session_state.batch_result
    if r.get("error"):
        st.error(f"❌ 批量分析失败: {r['error']}")
        with st.expander("异常详情", expanded=False):
            st.code(r.get("traceback", "-"))
    else:
        n_ok = len(r.get("successes", []))
        n_fail = len(r.get("failures", []))
        elapsed_min = r.get("elapsed_sec", 0) / 60
        industry = r.get("industry") or "多标的"
        st.success(f"✅ 批量分析完成: 成功 **{n_ok}** / 失败 **{n_fail}** · 总耗时 {elapsed_min:.1f} min · 行业: {industry}")

        if r.get("successes"):
            st.subheader("📄 单公司报告")
            for it in r["successes"]:
                path = it.get("md_path")
                if path:
                    st.markdown(f"- ✅ **{it['display']}** — `{Path(path).name}` ({it.get('elapsed_sec', 0)/60:.1f} min)")
                else:
                    st.markdown(f"- ✅ {it['display']} (未落盘)")

        if r.get("failures"):
            st.subheader("⚠️ 失败清单")
            for it in r["failures"]:
                st.markdown(f"- ❌ **{it['display']}** — {it.get('error', '-')}  ({it.get('elapsed_sec', 0):.1f} s)")

        # 横向对比报告区: 已生成的显示预览; 未生成的显示按钮
        st.subheader("📊 横向对比报告")
        _cross_path = r.get("cross_md_path")
        _raw_succ = st.session_state.get("batch_raw_successes") or []

        if _cross_path:
            _cross_p = Path(_cross_path)
            st.markdown(f"- 📊 已生成: `{_cross_p.name}`")
            if _cross_p.exists():
                with st.expander("预览对比报告 (Markdown)", expanded=True):
                    st.markdown(_cross_p.read_text(encoding="utf-8"))
            # 允许重新生成
            if st.button("🔄 重新生成对比报告", key="regen_cross_btn", disabled=st.session_state.get("cross_generating", False)):
                st.session_state.cross_generating = True
                st.rerun()
        else:
            if len(_raw_succ) < 2:
                st.info(f"ℹ️ 成功公司数 {len(_raw_succ)} < 2, 无法生成横向对比 (至少需要 2 家)")
            else:
                st.caption(f"共 {len(_raw_succ)} 家可参与对比。点击下方按钮生成一份跨公司智能对比 (约 5-15k tokens)。")
                if st.button("📊 生成横向对比报告", type="primary",
                             key="gen_cross_btn",
                             disabled=st.session_state.get("cross_generating", False)):
                    st.session_state.cross_generating = True
                    st.rerun()

        # 生成中: 触发对比报告 (阻塞式, 因 LLM 通常 30-90s, 无需后台线程)
        if st.session_state.get("cross_generating"):
            with st.spinner("正在生成横向对比报告 (LLM 智能对比中, 约 30-120s)..."):
                try:
                    from src.cross_report import build_cross_report
                    from src.batch import BatchItemResult
                    _succ_list = st.session_state.get("batch_raw_successes") or []
                    _fail_list = st.session_state.get("batch_raw_failures") or []
                    _industry = st.session_state.get("batch_industry", "") or industry_name.strip() if "industry_name" in dir() else ""
                    _prov = st.session_state.get("batch_provider")
                    _mdl = st.session_state.get("batch_model")
                    _cross_new = build_cross_report(
                        successes=_succ_list, failures=_fail_list,
                        industry=_industry or "",
                        outputs_dir=OUTPUTS, provider=_prov, model=_mdl,
                    )
                    # 更新 session 里的结果
                    st.session_state.batch_result["cross_md_path"] = str(_cross_new)
                    st.session_state.cross_generating = False
                    st.success(f"✅ 对比报告已生成: `{_cross_new.name}`")
                    time.sleep(0.5)
                    st.rerun()
                except Exception as _e:
                    st.session_state.cross_generating = False
                    st.error(f"❌ 对比报告生成失败: {type(_e).__name__}: {_e}")
                    import traceback as _tb
                    with st.expander("异常详情", expanded=False):
                        st.code(_tb.format_exc())


# ---------- 用历史 JSON 快照生成横向对比 (无需重跑分析) ----------
if mode == "📊 批量分析" and not st.session_state.batch_running:
    st.divider()
    with st.expander("📂 用历史报告生成横向对比 (无需重跑分析)", expanded=False):
        _hist = _list_history_snapshots()
        if not _hist:
            st.info("outputs/ 目录下没有历史 JSON 快照, 至少要跑过一次分析才能使用此功能。")
        else:
            st.caption(f"共扫描到 **{len(_hist)}** 只已分析公司 (按最新时间倒序)。勾选 ≥2 家生成对比报告:")
            _hist_options = {f"{h['display']}  ({h['latest_ts'][:8]})": h for h in _hist}
            _picked = st.multiselect(
                "选择要对比的公司", list(_hist_options.keys()), key="hist_pick_ms",
                help="每家取最新一次快照; 若想指定特定时间的版本, 请手动在 outputs 里改名或用 CLI",
            )
            _hist_industry = st.text_input(
                "行业名称 (可选)", value="", key="hist_industry_input",
                placeholder="例：光伏 / 医药 / 白酒 (留空由 LLM 推断)",
            )
            _hist_disabled = len(_picked) < 2 or st.session_state.get("hist_cross_generating", False)
            _cols_h = st.columns([1, 3])
            with _cols_h[0]:
                if st.button("📊 生成对比报告", type="primary",
                             key="hist_gen_cross_btn", disabled=_hist_disabled,
                             use_container_width=True):
                    st.session_state.hist_cross_generating = True
                    st.session_state.hist_cross_picked = _picked
                    st.session_state.hist_cross_industry = _hist_industry.strip()
                    st.rerun()
            with _cols_h[1]:
                if len(_picked) < 2:
                    st.caption("⚠️ 至少勾选 2 家")
                else:
                    st.caption(f"✅ 已选 {len(_picked)} 家: " + " · ".join(f"`{k.split('  (')[0]}`" for k in _picked))

        # 生成中: 阻塞式跑 LLM 对比
        if st.session_state.get("hist_cross_generating"):
            with st.spinner("正在生成历史对比报告 (LLM 智能对比中, 约 30-120s)..."):
                try:
                    from src.cross_report import build_cross_report
                    _picked_keys = st.session_state.get("hist_cross_picked") or []
                    _hist_map = {f"{h['display']}  ({h['latest_ts'][:8]})": h for h in _list_history_snapshots()}
                    _paths = [_hist_map[k]["latest_path"] for k in _picked_keys if k in _hist_map]
                    _items = _load_history_as_batch_items(_paths)
                    if len(_items) < 2:
                        raise RuntimeError(f"加载后有效公司数 {len(_items)} < 2")
                    _hist_prov = ("codex" if provider == "APIKEY-FUN" else provider)
                    _cross_new = build_cross_report(
                        successes=_items, failures=[],
                        industry=st.session_state.get("hist_cross_industry", ""),
                        outputs_dir=Path("outputs"),
                        provider=_hist_prov, model=model,
                    )
                    st.session_state.hist_cross_generating = False
                    st.session_state.hist_cross_last_path = str(_cross_new)
                    st.success(f"✅ 对比报告已生成: `{_cross_new.name}`")
                    time.sleep(0.5)
                    st.rerun()
                except Exception as _e:
                    st.session_state.hist_cross_generating = False
                    st.error(f"❌ 生成失败: {type(_e).__name__}: {_e}")
                    import traceback as _tb
                    with st.expander("异常详情", expanded=False):
                        st.code(_tb.format_exc())

        # 展示最近一次历史对比结果
        _last_hist_cross = st.session_state.get("hist_cross_last_path")
        if _last_hist_cross:
            _lp = Path(_last_hist_cross)
            if _lp.exists():
                st.markdown(f"**最近生成**: `{_lp.name}`")
                with st.expander("预览对比报告 (Markdown)", expanded=False):
                    st.markdown(_lp.read_text(encoding="utf-8"))


# ---------- 结果展示 ----------
if st.session_state.results and not st.session_state.running:
    results = st.session_state.results
    target_name = st.session_state.target or "未命名"

    _render_data_source_msgs()

    st.divider()

    # 概览卡片: 决策、估值、风险（从各 skill 的 meta 中提取）
    def _meta(skill_name: str) -> dict:
        node = results.get(skill_name, {}) or {}
        m = node.get("meta", {}) if isinstance(node, dict) else {}
        return m if isinstance(m, dict) else {}

    def _md(skill_name: str) -> str:
        node = results.get(skill_name, {}) or {}
        if isinstance(node, dict):
            return node.get("markdown", "") or ""
        return ""

    dec_meta = _meta("decision")
    val_meta = _meta("valuation")
    risk_meta = _meta("risk")

    # 信心 (0-1) -> 5 星
    def _conf_to_stars(c) -> str:
        try:
            v = float(c)
            stars = max(0, min(5, round(v * 5)))
            return f"{stars} / 5"
        except Exception:
            return "- / 5"

    def _conviction(meta: dict) -> str:
        raw = meta.get("conviction")
        try:
            value = int(float(raw))
            return f"{max(1, min(5, value))} / 5"
        except Exception:
            return _conf_to_stars(meta.get("confidence"))

    def _decision_label(meta: dict) -> str:
        rating = str(meta.get("rating") or "").strip()
        verdict = str(meta.get("verdict") or "").strip()
        if rating and verdict and rating not in verdict:
            return f"{rating}: {verdict}"
        return rating or verdict or "-"

    # 风险数量：从 risk markdown 里数 "### " 子节（剔除"主要风险"/"证伪"/"情景"等结构性子节）
    def _count_risks() -> int:
        md = _md("risk")
        # 优先用 risk meta.key_numbers 里的"风险数量"等字段
        kn = risk_meta.get("key_numbers", {}) if isinstance(risk_meta.get("key_numbers"), dict) else {}
        for k, v in kn.items():
            if "风险" in str(k) and "数" in str(k):
                try: return int(v)
                except Exception: pass
        # 否则统计 markdown 里 "- " 开头的列表条目数（粗略）
        import re
        # 找"主要风险"段落下的 bullet
        m = re.search(r"###[^\n]*主要风险.*?(?=\n###|\Z)", md, re.S)
        seg = m.group(0) if m else md
        bullets = re.findall(r"^\s*[-*]\s+", seg, re.M)
        return len(bullets)

    def _card(label: str, value: str) -> str:
        safe = (str(value).replace("&", "&amp;")
                          .replace("<", "&lt;")
                          .replace(">", "&gt;"))
        return (
            "<div style=\"padding:0.55rem 0.8rem;"
            "background:rgba(150,150,150,0.06);"
            "border-radius:8px;"
            "border:1px solid rgba(150,150,150,0.15);"
            "height:100%;"
            "min-height:5rem;\">"
            f"<div style=\"font-size:0.85rem;color:#6b7280;margin-bottom:0.35rem;font-weight:500;\">{label}</div>"
            f"<div style=\"font-size:1.0rem;line-height:1.4;font-weight:600;"
            "white-space:normal;word-break:break-word;overflow-wrap:anywhere;"
            f"\">{safe}</div>"
            "</div>"
        )

    col1, col2, col3, col4 = st.columns(4)
    with col1:
        st.markdown(_card("决策结论", _decision_label(dec_meta)), unsafe_allow_html=True)
    with col2:
        st.markdown(_card("信心等级", _conviction(dec_meta)), unsafe_allow_html=True)
    with col3:
        st.markdown(_card("估值结论", val_meta.get("verdict") or "-"), unsafe_allow_html=True)
    with col4:
        st.markdown(_card("风险数量", _count_risks()), unsafe_allow_html=True)

    # 下载按钮
    md_text = to_markdown(results, target_name)
    json_text = json.dumps(results, ensure_ascii=False, indent=2)
    from src.io.render import _safe_filename as _sfn_app
    safe_name = _sfn_app(target_name)
    # 下载文件名末尾加日期 (与磁盘落地的 save_markdown 保持一致)
    from datetime import datetime as _dt_app
    _meta_app = results.get("_meta") if isinstance(results, dict) else None
    _date_app = _dt_app.now().strftime("%Y%m%d")
    if isinstance(_meta_app, dict):
        _ga_app = (_meta_app.get("generated_at") or "").strip()
        if _ga_app and len(_ga_app) >= 10:
            _d_app = _ga_app[:10].replace("-", "")
            if _d_app.isdigit() and len(_d_app) == 8:
                _date_app = _d_app
    safe_name_dated = f"{safe_name}_{_date_app}"

    # 下载按钮（Markdown + JSON）
    dl1, dl2, _ = st.columns([1, 1, 4])
    with dl1:
        st.download_button(
            "📥 Markdown",
            data=md_text.encode("utf-8"),
            file_name=f"{safe_name_dated}.md",
            mime="text/markdown",
            use_container_width=True,
        )
    with dl2:
        st.download_button(
            "📥 JSON",
            data=json_text.encode("utf-8"),
            file_name=f"{safe_name_dated}.json",
            mime="application/json",
            use_container_width=True,
        )

    # 同时保存到 outputs/（只在首次渲染时写盘, 避免 Streamlit rerun 重复同步到 Obsidian）
    import hashlib
    save_key = f"_saved::{target_name}::{len(results)}::{hashlib.md5(json_text.encode('utf-8')).hexdigest()[:12]}"
    if st.session_state.get(save_key) is None:
        md_path = save_markdown(results, target_name, OUTPUTS)
        st.session_state[save_key] = str(md_path)
    md_path = Path(st.session_state[save_key])
    st.caption(f"已自动保存: {md_path.name}")

    st.divider()

    # 标签页: 完整报告 / 各模块 Markdown
    tabs = st.tabs(["📄 完整报告"] + [t for _, t in SECTIONS])

    with tabs[0]:
        st.markdown(md_text)

    for i, (key, title) in enumerate(SECTIONS, 1):
        with tabs[i]:
            data = results.get(key, {}) or {}
            if isinstance(data, dict) and data.get("error"):
                st.error(f"该模块输出失败: {data.get('error')}")
            else:
                md_block = data.get("markdown", "") if isinstance(data, dict) else ""
                meta = data.get("meta", {}) if isinstance(data, dict) else {}
                warns = data.get("_warnings", []) if isinstance(data, dict) else []
                if md_block:
                    st.markdown(md_block)
                else:
                    st.info("该模块无输出。")
                if meta:
                    with st.expander("📌 meta（机器可读摘要）"):
                        st.json(meta)
                if warns:
                    with st.expander("⚠️ 结构告警"):
                        for w in warns:
                            st.write(f"- {w}")

elif not st.session_state.running and not st.session_state.results:
    st.info("👈 在左侧填写表单后点击「开始分析」，或选择「加载已有结果」秒级预览历史报告。")

    with st.expander("ℹ️ 关于这套工作流"):
        st.markdown("""
        **13 个分析 Skill 按依赖关系并行执行（7 个 Wave）：**

        | Wave | Skill | 说明 |
        |---|---|---|
        | 1 | cycle · management · growth_quality · financial_health | 周期 + 管理层治理 + 成长性 + 财务体检 (并行) |
        | 2 | supply_demand · competitive · customer | 供需 + 竞争 + 客户 (并行) |
        | 3 | business_model | 商业模式 |
        | 4 | causal · peer_comparison | 综合因果图谱 + 同行可比 (并行) |
        | 5 | valuation | 估值（PE/PB/PS 分位 + DCF 条件化 + 相对估值） |
        | 6 | risk | 风险与情景 |
        | 7 | decision | 综合投资决策 |

        **设计原则：**
        - 因果链强化 (driver → mechanism → outcome)
        - 反幻觉：缺数据时强制标「信息不足」
        - 上游 Markdown 摘要 + HTML comment meta 注入
        - Markdown 形态校验 + meta 校验 + 自动重试

        **数据源：** AkShare 自动拉取财报、行情、股东等 A/港/美股数据。
        """)

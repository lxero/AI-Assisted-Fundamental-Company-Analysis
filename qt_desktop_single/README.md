# Qt 单只分析桌面原型

这个目录是从现有 Streamlit 项目拆出来的 PySide6 真桌面版原型，只做“单只分析”。

## 目标

- 不依赖浏览器
- 复用现有 `src/` 后端
- 先跑通 `开始 / 暂停 / 继续 / 结果预览`

## 启动

在仓库根目录运行：

```powershell
python -m qt_desktop_single.main
```

## 依赖

建议额外安装：

```powershell
pip install PySide6
```

## 说明

- 这里不重写分析引擎，直接复用现有 `src/`。
- 目前只做单只分析，不包含批量分析。
- “终止”按钮在原型里是暂停后的状态清理，尚未实现强杀线程。


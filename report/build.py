"""一键编译 BikeMS Typst 课程设计报告为 PDF。

用法（在仓库根目录执行）：
    uv run --with typst python report/build.py
"""
from pathlib import Path
import typst

ROOT = Path(__file__).resolve().parent
SRC = ROOT / "main.typ"
OUT = ROOT / "BikeMS_课程设计报告.pdf"

typst.compile(str(SRC), output=str(OUT))
print(f"已编译生成：{OUT} ({OUT.stat().st_size:,} bytes)")

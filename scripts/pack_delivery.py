# -*- coding: utf-8 -*-
"""把「晓事 SEU」原型与课程交付物打成一个可直接提交/发给别人的 zip。

包内结构：
  00_交付说明.txt
  01_原型_可运行/       ← 网站源码 + 数据库快照，双击 start.bat 即可运行
  02_交付物/            ← 报告、答辩 PPT/HTML、界面截图、打印样例
  03_课程报告/          ← 最终提交的报告 docx、报告源稿 md、课程要求与作业

排除：旧渲染目录、浏览器缓存、Python 缓存、.git、调试截图、旧 zip。
用法：python -X utf8 scripts/pack_delivery.py
"""
import os
import time
import zipfile
from pathlib import Path

# 相对脚本定位，换机器或从 GitHub 克隆后也能直接运行。
ROOT = Path(__file__).resolve().parents[2]
PROTO = ROOT / "工作文件" / "晓事SEU"
STAMP = time.strftime("%Y%m%d")
PKG = "晓事SEU_原型包_%s" % STAMP
ZIP = ROOT / (PKG + ".zip")

# 原型目录里不进包的东西
PROTO_SKIP_DIRS = {"archive", ".playwright-cli", ".git", "shots", "rendered",
                   "__pycache__", "tests", ".stepcode", "rendered-images"}
PROTO_SKIP_ROOT_EXT = {".png", ".jpg", ".jpeg"}  # 根目录散落的调试截图
# 交付物里只保留最新一版逐页渲染
DELIVERY_SKIP_DIRS = {"晓事SEU_答辩_render_R82", "晓事SEU_答辩_render_R83",
                      "晓事SEU_答辩-render"}
SKIP_NAMES = {".DS_Store", "Thumbs.db", "desktop.ini"}
SKIP_SUFFIX = (".pyc", ".zip", ".tmp", ".log")


def skip(path: Path) -> bool:
    if path.name in SKIP_NAMES:
        return True
    if path.suffix.lower() in SKIP_SUFFIX:
        return True
    if "__pycache__" in path.parts:
        return True
    return False


def walk(root: Path, prefix: str, skip_dirs=set(), skip_root_ext=set()):
    """产出 (磁盘路径, 包内路径)，按目录序稳定输出。"""
    for dirpath, dirnames, filenames in os.walk(root):
        cur = Path(dirpath)
        rel_dir = cur.relative_to(root)
        dirnames[:] = sorted(d for d in dirnames
                             if d not in skip_dirs and d != "__pycache__")
        for fn in sorted(filenames):
            full = cur / fn
            if skip(full):
                continue
            if not rel_dir.parts and full.suffix.lower() in skip_root_ext:
                continue
            arc = prefix + "/" + (rel_dir / fn).as_posix() if rel_dir.parts else prefix + "/" + fn
            yield full, arc


def collect():
    items = []
    items += list(walk(PROTO, "01_原型_可运行", PROTO_SKIP_DIRS, PROTO_SKIP_ROOT_EXT))
    items += list(walk(ROOT / "交付物", "02_交付物", DELIVERY_SKIP_DIRS))
    # 课程报告与要求单独一层
    items += list(walk(ROOT / "课程报告递交", "03_课程报告"))
    extra = [
        (ROOT / "工作文件" / "晓事SEU_课程报告_AI+教育版.md", "03_课程报告/晓事SEU_课程报告_AI+教育版.md"),
        (ROOT / "人工智能通识导论课程大报告要求.pdf", "03_课程报告/人工智能通识导论课程大报告要求.pdf"),
        (ROOT / "课程平时作业.pdf", "03_课程报告/课程平时作业.pdf"),
        (ROOT / "交付物" / "课程平时作业_答案.docx", "03_课程报告/课程平时作业_答案.docx"),
    ]
    for src, arc in extra:
        if src.exists():
            items.append((src, arc))
    # 交付物里的作业答案已经归到 03，避免重复
    items = [(s, a) for s, a in items
             if a != "02_交付物/课程平时作业_答案.docx"]
    return items


def gb(n):
    return "%.1f MB" % (n / 1048576)


def main():
    items = collect()
    rows = []
    for src, arc in items:
        try:
            rows.append((arc, src, src.stat().st_size))
        except OSError:
            pass

    total = sum(r[2] for r in rows)
    by_group = {}
    for arc, _, size in rows:
        g = arc.split("/")[0]
        by_group.setdefault(g, [0, 0])
        by_group[g][0] += 1
        by_group[g][1] += size

    tips = [
        "晓事 SEU · 东南大学通知聚合与个人事务助手",
        "原型包生成时间：%s" % time.strftime("%Y-%m-%d %H:%M"),
        "打包文件数：%d 个 ｜ 解压后 %s" % (len(rows), gb(total)),
        "",
        "一、包内结构",
        "  00_交付说明.txt        本文件",
        "  01_原型_可运行/        网站源码 + 数据快照（可直接运行）",
        "  02_交付物/             创意报告、答辩 PPT/HTML、界面截图、打印样例",
        "  03_课程报告/           最终提交的报告 docx、报告源稿 md、课程要求",
        "",
        "二、怎么运行原型（Windows）",
        "  1. 解压后进入 01_原型_可运行/",
        "  2. 双击 start.bat（要求已装 Python 3.10+，只用标准库，无需 pip 安装）",
        "  3. 浏览器打开 http://127.0.0.1:8765",
        "  找不到本机抓取库时，start.bat 会自动使用自带的 data/demo_snapshot.sqlite 演示快照，",
        "  因此断网也能完整点开所有页面。",
        "",
        "三、包里做了什么（一句话）",
        "  把教务处、学工处、总务处等官网通知汇总成一屏，并自动抽出截止时间、办事材料，",
        "  生成可勾选的待办；问答只依据抓取到的原文回答并标注出处。",
        "",
        "四、说明与边界",
        "  · 数据为本次开发期间的抓取快照，用于演示与复现，不是实时线上数据；",
        "  · 抓取 PDF 正文需要 PyMuPDF（可选），缺失时自动跳过，不影响其他功能；",
        "  · AI 问答/助手需在「我的 → 模型接入」里填自己的 OpenAI 兼容 API；未配置时走本地检索式回答。",
        "",
        "五、体积构成（解压后）",
    ]
    for g, (n, size) in sorted(by_group.items(), key=lambda kv: -kv[1][1]):
        tips.append("  %-16s %4d 个文件  %8s" % (g, n, gb(size)))
    tips.append("")
    tips.append("六、包内清单（按体积从大到小，前 40 个）")
    for arc, _, size in sorted(rows, key=lambda r: -r[2])[:40]:
        tips.append("  %9.2f MB  %s" % (size / 1048576, arc))
    tips.append("")
    tips.append("全部文件清单以包内实际条目为准。")

    note = "\r\n".join(tips)

    with zipfile.ZipFile(ZIP, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        z.writestr(PKG + "/00_交付说明.txt", note.encode("utf-8"))
        for arc, src, _ in rows:
            z.write(src, PKG + "/" + arc)

    zsize = ZIP.stat().st_size
    print("ZIP : %s" % ZIP)
    print("文件 %d 个 ｜ 原始 %s ｜ 压缩后 %.1f MB ｜ 压缩率 %.0f%%"
          % (len(rows), gb(total), zsize / 1048576, 100 * zsize / total))
    print("\n== 体积构成（压缩前）==")
    for g, (n, size) in sorted(by_group.items(), key=lambda kv: -kv[1][1]):
        print("%-16s %4d 个文件  %9s  %5.1f%%" % (g, n, gb(size), 100 * size / total))

    # 自检：重新打开，确认关键入口都在
    with zipfile.ZipFile(ZIP) as z:
        names = z.namelist()
        must = [
            PKG + "/00_交付说明.txt",
            PKG + "/01_原型_可运行/start.bat",
            PKG + "/01_原型_可运行/README.md",
            PKG + "/01_原型_可运行/app/server.py",
            PKG + "/01_原型_可运行/web/index.html",
            PKG + "/01_原型_可运行/data/demo_snapshot.sqlite",
            PKG + "/02_交付物/晓事SEU_答辩.pptx",
            PKG + "/03_课程报告/晓事SEU_课程报告_AI+教育.docx",
        ]
        missing = [m for m in must if m not in names]
        bad = z.testzip()
    print("\n== 自检 ==")
    print("条目数 %d ｜ 关键入口 %s ｜ CRC %s"
          % (len(names), "齐全" if not missing else "缺：" + ", ".join(missing),
             "通过" if bad is None else "损坏：" + str(bad)))
    return 0 if not missing and bad is None else 1


if __name__ == "__main__":
    raise SystemExit(main())

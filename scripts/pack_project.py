# -*- coding: utf-8 -*-
"""把「晓事 SEU」作品目录打成可提交的 zip，并统计体积构成。

排除：旧渲染目录、浏览器缓存、Python 缓存、.git/.stepcode、根目录的旧 zip。
用法：python -X utf8 scripts/pack_project.py
"""
import os, sys, zipfile, time
from pathlib import Path

ROOT = Path(r"C:\Users\wenho\Desktop\课&学\人工智能通识导论")
ZIP = ROOT / ("晓事SEU_作品包_%s.zip" % time.strftime("%Y%m%d"))

EXCLUDE_DIRS = {
    "工作文件/晓事SEU/archive",
    "工作文件/晓事SEU/.playwright-cli",
    "工作文件/晓事SEU/.git",
    "工作文件/晓事SEU/shots",
    "工作文件/晓事SEU/rendered",
    "工作文件/晓事SEU/__pycache__",
    "交付物/晓事SEU_答辩_render_R82",
    "交付物/晓事SEU_答辩_render_R83",
    "交付物/晓事SEU_答辩-render",
    "rendered",
    ".stepcode",
}
EXCLUDE_NAMES = {".DS_Store", "Thumbs.db"}
EXCLUDE_SUFFIX = (".pyc", ".zip", ".tmp")

def excluded(rel: Path) -> bool:
    p = rel.as_posix()
    for d in EXCLUDE_DIRS:
        if p == d or p.startswith(d + "/"):
            return True
    if "__pycache__" in rel.parts:
        return True
    if rel.suffix.lower() in EXCLUDE_SUFFIX:
        return True
    if rel.name in EXCLUDE_NAMES:
        return True
    # 项目根目录里散落的调试截图（正式截图都在 交付物/）
    if len(rel.parts) == 1 and rel.suffix.lower() in (".png", ".jpg", ".jpeg"):
        return True
    return False

def group_of(rel: Path) -> str:
    parts = rel.parts
    if parts[0] == "交付物":
        if len(parts) > 1 and (rel.parent.name.endswith("render_R84") or "render" in parts[1]):
            return "交付物 / 答辩逐页渲染"
        return "交付物 / 报告·PPT·截图"
    if len(parts) > 2 and parts[:2] == ("工作文件", "晓事SEU"):
        sub = parts[2]
        return {"data": "源码 / 数据库快照", "web": "源码 / 前端", "app": "源码 / 后端",
                "scripts": "源码 / 脚本", "docs": "源码 / 文档源"}.get(sub, "源码 / 其他")
    if parts[0] == "工作文件":
        return "工作文件 / 其他"
    return "根目录 / 课程要求等"

def main():
    files, groups = [], {}
    for dirpath, dirnames, filenames in os.walk(ROOT):
        for fn in filenames:
            full = Path(dirpath) / fn
            rel = full.relative_to(ROOT)
            if excluded(rel):
                continue
            try:
                size = full.stat().st_size
            except OSError:
                continue
            files.append((rel, full, size))
            g = group_of(rel)
            groups.setdefault(g, [0, 0])
            groups[g][0] += 1
            groups[g][1] += size

    files.sort(key=lambda t: t[2], reverse=True)
    manifest = ["晓事 SEU 作品包清单", "生成时间：%s" % time.strftime("%Y-%m-%d %H:%M"),
                "文件数：%d" % len(files), ""]
    manifest += ["%10.2f KB  %s" % (s / 1024, r.as_posix()) for r, _, s in files]

    total = sum(s for _, _, s in files)
    with zipfile.ZipFile(ZIP, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        z.writestr("包内清单.txt", "\n".join(manifest))
        for rel, full, _ in files:
            z.write(full, rel.as_posix())
    zsize = ZIP.stat().st_size

    print("ZIP: %s" % ZIP)
    print("打包文件数 %d ｜ 原始合计 %.1f MB ｜ 压缩后 %.1f MB ｜ 压缩率 %.0f%%"
          % (len(files), total / 1048576, zsize / 1048576, 100 * zsize / total))
    print("\n== 体积构成（压缩前）==")
    for g, (n, s) in sorted(groups.items(), key=lambda kv: -kv[1][1]):
        print("%-22s %4d 个文件  %7.1f MB  %5.1f%%" % (g, n, s / 1048576, 100 * s / total))
    print("\n== 最大的 10 个文件 ==")
    for rel, _, s in files[:10]:
        print("%7.2f MB  %s" % (s / 1048576, rel.as_posix()))

if __name__ == "__main__":
    main()

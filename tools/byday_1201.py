"""按天统计"静置电压查表 vs App 显示"的偏差，并标出每个日志的 build 版本。

用来回答一个问题：这些不精准是**旧版本的历史包袱**，还是**现在还在发生**。
输出：analysis/r1201_byday.txt
"""
import csv
import glob
import os
import re
from datetime import datetime

LOG_DIR = r"D:\下载"
WIN_MS = 45_000
MIN_SAMPLES = 15
MAX_SPREAD = 1.0
MIN_REST_S = 60

TABLE = [(78.6, 100), (77.3, 94), (75.9, 87), (74.9, 78), (74.0, 70),
         (73.3, 63), (72.6, 50), (72.1, 41), (70.6, 28), (66.3, 15), (63.8, 0)]


def q(vals, p):
    s = sorted(vals)
    return s[min(len(s) - 1, max(0, int((len(s) - 1) * p)))]


def t_soc(v):
    if v >= TABLE[0][0]:
        return 100.0
    if v <= TABLE[-1][0]:
        return 0.0
    for i in range(len(TABLE) - 1):
        v1, s1 = TABLE[i]
        v2, s2 = TABLE[i + 1]
        if v2 <= v <= v1:
            return s2 + (v - v2) * (s1 - s2) / (v1 - v2)
    return 0.0


def files():
    out = []
    for p in sorted(glob.glob(os.path.join(LOG_DIR, "raw_*.csv"))):
        if "(1)" in p:
            base = p.replace("(1)", "")
            if os.path.exists(base) and os.path.getsize(base) >= os.path.getsize(p) * 0.99:
                continue
        out.append(p)
    return out


def version_and_points(path):
    ver = "?"
    recs = []
    with open(path, newline="", encoding="utf-8", errors="ignore") as fh:
        for row in csv.reader(fh):
            if len(row) < 3:
                continue
            txt = row[2] if len(row) > 2 else ""
            if ver == "?":
                m = re.search(r"build (v[\d.]+)", txt)
                if m:
                    ver = m.group(1)
            if not row[0].isdigit() or row[1] != "REC":
                continue
            try:
                d = dict(m.split("=", 1) for m in txt.split() if "=" in m)
                recs.append((int(row[0]), float(d["rv"]), float(d.get("spd", "nan") or "nan"),
                             float(d.get("soc", "nan") or "nan")))
            except Exception:
                continue
    pts, run = [], []

    def flush(run):
        if len(run) < 2 or (run[-1][0] - run[0][0]) / 1000.0 < MIN_REST_S:
            return
        t = run[0][0] + MIN_REST_S * 1000
        while t <= run[-1][0]:
            win = [r for r in run if t - WIN_MS <= r[0] <= t]
            if len(win) >= MIN_SAMPLES:
                vals = [r[1] for r in win]
                if q(vals, 0.9) - q(vals, 0.1) <= MAX_SPREAD:
                    pts.append((t, q(vals, 0.5), min(run, key=lambda r: abs(r[0] - t))[3]))
            t += 30_000

    for r in recs:
        if r[2] == 0.0:
            run.append(r)
        else:
            flush(run)
            run = []
    flush(run)
    return ver, pts


rows = []
for p in files():
    ver, pts = version_and_points(p)
    if not pts:
        continue
    day = os.path.basename(p)[4:12]
    for t, v, soc in pts:
        rows.append((day, ver, t, v, t_soc(v), soc))

by_day = {}
for day, ver, t, v, tv, soc in rows:
    by_day.setdefault((day, ver), []).append(abs(soc - tv))

lines = ["%-10s %-8s %6s %8s %8s %8s %8s" % ("日期", "版本", "点数", "偏差中位", "p90", "≤5点占比", "最大")]
tot_ok = tot = 0
for (day, ver), devs in sorted(by_day.items()):
    devs.sort()
    ok = sum(1 for d in devs if d <= 5)
    tot_ok += ok
    tot += len(devs)
    lines.append("%-10s %-8s %6d %8.0f %8.0f %7.0f%% %8.0f"
                 % (day, ver, len(devs), q(devs, 0.5), q(devs, 0.9), 100.0 * ok / len(devs), devs[-1]))
lines.append("")
lines.append("合计 %d 点，≤5 点占 %.0f%%" % (tot, 100.0 * tot_ok / max(1, tot)))

# 只看 11-28 之后（v1.0.68+ 口径）
recent = [abs(soc - tv) for day, ver, t, v, tv, soc in rows if day >= "20261128"]
if recent:
    recent.sort()
    lines.append("11-28 起（v1.0.68+ 口径）%d 点：偏差中位 %.0f 点，p90 %.0f 点，≤5 点占 %.0f%%"
                 % (len(recent), q(recent, 0.5), q(recent, 0.9),
                    100.0 * sum(1 for d in recent if d <= 5) / len(recent)))

out = "\n".join(lines)
open("analysis/r1201_byday.txt", "w", encoding="utf-8").write(out + "\n")
print(out)

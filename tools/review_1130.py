"""11-27 ~ 11-30 复盘：把所有 SYS 关键事件按时间轴打出来，并建立"静置电压 -> 显示电量"对照。

用法: python tools/review_1130.py
输出: analysis/r1130.txt
"""
import csv, re, glob, os
from datetime import datetime

FILES = [
    r"D:\下载\raw_20261127_073633.csv",
    r"D:\下载\raw_20261127_155017.csv",
    r"D:\下载\raw_20261127_214511.csv",
    r"D:\下载\raw_20261128_160902.csv",
    r"D:\下载\raw_20261128_195636.csv",
    r"D:\下载\raw_20261129_141912.csv",
    r"D:\下载\raw_20261129_185447.csv",
    r"D:\下载\raw_20261130_163311.csv",
    r"D:\下载\raw_20261130_163425.csv",
    r"D:\下载\raw_20261130_183513.csv",
    r"D:\下载\raw_20261130_200019(1).csv",
]

KEY = ("boot ->", "build v", "restored last", "full anchor", "boot full", "EMPTY LATCH",
       "trip set", "trip reset", "anchor", "nudge", "reject", "charge anchor", "recharge",
       "learned", "per-km", "est_range", "volt suspect", "stale rest", "calibrate skipped",
       "rest cal", "soc snap", "SOC ", "window fresh", "hard land", "link back", "gap since")

def kv(s):
    return {m.group(1): m.group(2) for m in re.finditer(r"(\w+)=(\S+)", s or "")}

def fnum(x):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return None if v != v else v

def ts(t):
    return datetime.fromtimestamp(int(t) / 1000).strftime("%m-%d %H:%M:%S")

sysl, recs = [], []
for path in FILES:
    if not os.path.exists(path):
        continue
    with open(path, newline="", encoding="utf-8", errors="ignore") as fh:
        for r in csv.reader(fh):
            if len(r) < 3 or not r[0].isdigit():
                continue
            t, kind = int(r[0]), r[1]
            if kind == "SYS":
                sysl.append((t, r[2]))
            elif kind == "REC":
                recs.append((t, kv(r[2])))
sysl.sort(key=lambda x: x[0])
recs.sort(key=lambda x: x[0])

out = []
def w(s=""):
    out.append(s)

w("=" * 78)
w("11-27 ~ 11-30 关键事件时间轴")
w("=" * 78)
for t, s in sysl:
    if any(k in s for k in KEY):
        w("[%s] %s" % (ts(t), s[:170]))

# ---- 静置段识别：连续 >=8 帧 spd=0 且 sag 很小，取段中位电压与显示 soc ----
w()
w("=" * 78)
w("静置样本：电压 vs 显示电量（段长>=60s，spd=0，sag<=0.3）")
w("=" * 78)
TABLE = [(78.6, 100), (77.3, 94), (75.9, 87), (74.9, 78), (74.0, 70), (73.3, 63),
         (72.6, 50), (72.1, 41), (70.6, 28), (66.3, 15), (63.8, 0)]

def lookup(v):
    if v >= TABLE[0][0]:
        return 100.0
    if v <= TABLE[-1][0]:
        return 0.0
    for (v1, s1), (v2, s2) in zip(TABLE, TABLE[1:]):
        if v2 <= v <= v1:
            return s2 + (v - v2) * (s1 - s2) / (v1 - v2)
    return None

cand = []
for t, p in recs:
    v = fnum(p.get("v"))
    spd = fnum(p.get("spd")) or 0.0
    sag = fnum(p.get("sag")) or 0.0
    soc = fnum(p.get("soc"))
    src = p.get("src", "")
    if v is None or soc is None:
        continue
    if spd < 0.5 and sag <= 0.35:
        cand.append((t, v, soc, src))

segs, cur = [], []
for item in cand:
    if cur and item[0] - cur[-1][0] > 20_000:
        segs.append(cur)
        cur = []
    cur.append(item)
if cur:
    segs.append(cur)

w("%-16s %6s %6s %6s %6s %5s %6s" % ("静置段", "秒", "电压", "显示", "查表", "差", "src"))
prev_end = None
for seg in segs:
    dur = (seg[-1][0] - seg[0][0]) / 1000.0
    if dur < 60:
        continue
    vs = sorted(x[1] for x in seg)
    ss = sorted(x[2] for x in seg)
    v = vs[len(vs) // 2]
    soc = ss[len(ss) // 2]
    tb = lookup(v)
    w("%-16s %6.0f %6.2f %6.0f %6.1f %5.1f %6s" % (
        ts(seg[0][0])[6:], dur, v, soc, tb, soc - tb, seg[len(seg) // 2][3]))

os.makedirs("analysis", exist_ok=True)
with open("analysis/r1130.txt", "w", encoding="utf-8") as fh:
    fh.write("\n".join(out))
print("\n".join(out[:400]))
print("\n... 全文 -> analysis/r1130.txt")

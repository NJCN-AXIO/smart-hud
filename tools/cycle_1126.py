"""11-30 傍晚那一箱电（19:37 满电 → 21:30）逐段对齐：静置电压 / 累计里程 / 表% / App%。

这是目前唯一一条"从 78.7V 一路骑到 62.3V"的连续记录 —— 拿它当放电曲线的标定尺。
输出： analysis/r1201_cycle1126.txt
"""
import csv
from datetime import datetime

PATH = r"D:\下载\raw_20261126_165923.csv"
WIN_MS = 45_000


def ts(ms):
    return datetime.fromtimestamp(ms / 1000).strftime("%H:%M:%S")


def q(vals, p):
    s = sorted(vals)
    return s[min(len(s) - 1, max(0, int((len(s) - 1) * p)))]


recs = []
with open(PATH, newline="", encoding="utf-8", errors="ignore") as fh:
    for row in csv.reader(fh):
        if len(row) < 3 or not row[0].isdigit() or row[1] != "REC":
            continue
        try:
            d = dict(m.split("=", 1) for m in row[2].split() if "=" in m)
            recs.append((int(row[0]), float(d["rv"]), float(d.get("spd", "nan") or "nan"),
                         float(d.get("odo", "nan") or "nan"), float(d.get("soc", "nan") or "nan")))
        except Exception:
            continue

TABLE = [(78.6, 100), (77.3, 94), (75.9, 87), (74.9, 78), (74.0, 70),
         (73.3, 63), (72.6, 50), (72.1, 41), (70.6, 28), (66.3, 15), (63.8, 0)]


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


# 切静止段
runs, cur = [], []
for r in recs:
    if r[2] == 0.0:
        cur.append(r)
    else:
        if cur:
            runs.append(cur)
        cur = []
if cur:
    runs.append(cur)

print("%-9s %-7s %6s %6s %7s %5s %5s %6s" % ("时刻", "静置", "V", "表%", "App%", "odo", "本次", "距上点"))
last_odo = None
prev_v = None
rows = 0
for run in runs:
    span = (run[-1][0] - run[0][0]) / 1000.0
    if span < 40:
        continue
    win = [r for r in run if run[-1][0] - r[0] <= WIN_MS]
    if len(win) < 15:
        continue
    vals = [r[1] for r in win]
    if q(vals, 0.9) - q(vals, 0.1) > 1.0:
        continue
    v = q(vals, 0.5)
    odo = win[-1][3]
    soc = win[-1][4]
    km = ""
    d = (odo - last_odo) if last_odo is not None else None
    last_odo = odo
    dv = ("%+.2f" % (v - prev_v)) if prev_v is not None else ""
    prev_v = v
    print("%-9s %5.0fs %6.2f %6.0f %5.0f %7.1f %5s %6s %s"
          % (ts(run[-1][0]), span, v, t_soc(v), soc, odo, km,
             ("%.2f" % d) if d is not None else "-", dv))
    rows += 1
print("\n共 %d 个静置点" % rows)

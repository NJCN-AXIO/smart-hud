"""验证"静置电压按里程预算限跌"这条规则（RestSlew）在历史数据上的效果。

规则：同一箱电里，静置电压最多每公里掉 0.45V（铅酸中后段实测 0.34V/km 的平均值再放宽），
再加 0.6V 噪声余量。新读数比这个下限还低 → 判为"刚停下还在回弹/带载余温"，按限值托住。

输出：analysis/r1201_slew.txt
"""
import csv
import glob
import hashlib
import os
from datetime import datetime

LOG_DIR = r"D:\下载"
WIN_MS = 45_000
MIN_SAMPLES = 15
MAX_SPREAD = 1.0
MIN_REST_S = 60
V_PER_KM = 0.45
SLACK = 0.6


def ts(ms):
    return datetime.fromtimestamp(ms / 1000).strftime("%m-%d %H:%M:%S")


def q(vals, p):
    s = sorted(vals)
    return s[min(len(s) - 1, max(0, int((len(s) - 1) * p)))]


def files():
    seen = {}
    for p in sorted(glob.glob(os.path.join(LOG_DIR, "raw_*.csv"))):
        if "(1)" in p:
            base = p.replace("(1)", "")
            if os.path.exists(base) and os.path.getsize(base) >= os.path.getsize(p) * 0.99:
                continue
        seen[p] = os.path.getsize(p)
    return sorted(seen)


def rest_points(path):
    recs = []
    with open(path, newline="", encoding="utf-8", errors="ignore") as fh:
        for row in csv.reader(fh):
            if len(row) < 3 or not row[0].isdigit() or row[1] != "REC":
                continue
            try:
                d = dict(m.split("=", 1) for m in row[2].split() if "=" in m)
                recs.append((int(row[0]), float(d["rv"]), float(d.get("spd", "nan") or "nan"),
                             float(d.get("odo", "nan") or "nan"), float(d.get("soc", "nan") or "nan")))
            except Exception:
                continue
    pts, run = [], []

    def flush(run):
        if len(run) < 2:
            return
        if (run[-1][0] - run[0][0]) / 1000.0 < MIN_REST_S:
            return
        t = run[0][0] + MIN_REST_S * 1000
        while t <= run[-1][0]:
            win = [r for r in run if t - WIN_MS <= r[0] <= t]
            if len(win) >= MIN_SAMPLES:
                vals = [r[1] for r in win]
                if q(vals, 0.9) - q(vals, 0.1) <= MAX_SPREAD:
                    cur = min(run, key=lambda r: abs(r[0] - t))
                    pts.append({"ts": t, "v": q(vals, 0.5), "odo": cur[3], "soc": cur[4]})
            t += 30_000

    for r in recs:
        if r[2] == 0.0:
            run.append(r)
        else:
            flush(run)
            run = []
    flush(run)
    return pts


lines = []
clamped = total = 0
worst = []
for p in files():
    pts = rest_points(p)
    if len(pts) < 2:
        continue
    lines.append("\n### %s" % os.path.basename(p))
    prev = None
    for pt in pts:
        raw = pt["v"]
        shown = raw
        note = ""
        if prev is not None:
            dkm = pt["odo"] - prev["odo"]
            if 0.3 < dkm < 300:
                floor = prev["v"] - V_PER_KM * dkm - SLACK
                if raw < floor - 0.05:
                    shown = floor
                    note = "  << 托住 %+.2fV（走了 %.1fkm，上限跌 %.2fV，实际跌 %.2fV）" % (
                        shown - raw, dkm, prev["v"] - floor, prev["v"] - raw)
                    clamped += 1
                    worst.append((prev["v"] - raw - (V_PER_KM * dkm + SLACK), dkm, prev, pt))
                total += 1
        if note:
            lines.append("  %s  原 %.2fV → 用 %.2fV%s" % (ts(pt["ts"])[6:], raw, shown, note))
        pt["v"] = shown
        prev = pt

lines.append("\n\n合计：参与判定 %d 次，被托住 %d 次（%.0f%%）" % (total, clamped, 100.0 * clamped / max(1, total)))
worst.sort(key=lambda x: -x[0])
for excess, dkm, a, b in worst[:8]:
    lines.append("  最狠: %s %.2fV → %s %.2fV  %.1fkm 超出预算 %.2fV"
                 % (ts(a["ts"])[6:], a["v"], ts(b["ts"])[6:], b["v"], dkm, excess))

out = "\n".join(lines)
os.makedirs("analysis", exist_ok=True)
open("analysis/r1201_slew.txt", "w", encoding="utf-8").write(out + "\n")
print(out[-3000:])

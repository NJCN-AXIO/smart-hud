"""v1.0.70 验证：把 11-27～11-30 的静置段按"45 秒窗 p90−p10"过一遍新闸门。

目的很单一：确认 RestVoltGate（离散度 ≤1V 且样本 ≥15）只挡掉被充电浮电污染的那几段，
不会误伤正常静置段（正常段离散度应在 0.1–0.5V）。

用法： python tools/review_1130_gate.py
输出： analysis/r1130_gate.txt
"""
import csv
import glob
import os
from datetime import datetime

LOGS = [
    r"D:\下载\raw_20261127_073558.csv",
    r"D:\下载\raw_20261127_120654.csv",
    r"D:\下载\raw_20261127_141608.csv",
    r"D:\下载\raw_20261127_155017.csv",
    r"D:\下载\raw_20261127_214419.csv",
    r"D:\下载\raw_20261127_214511.csv",
    r"D:\下载\raw_20261128_000210.csv",
    r"D:\下载\raw_20261128_160902.csv",
    r"D:\下载\raw_20261128_195636.csv",
    r"D:\下载\raw_20261129_141912.csv",
    r"D:\下载\raw_20261129_185447.csv",
    r"D:\下载\raw_20261130_163311.csv",
    r"D:\下载\raw_20261130_163425.csv",
    r"D:\下载\raw_20261130_183513.csv",
    r"D:\下载\raw_20261130_200019(1).csv",
]

WIN_MS = 45_000
MIN_SAMPLES = 15
MAX_SPREAD = 1.0


def ts(ms):
    return datetime.fromtimestamp(ms / 1000).strftime("%m-%d %H:%M:%S")


def quantile(vals, q):
    s = sorted(vals)
    if not s:
        return float("nan")
    i = int((len(s) - 1) * q)
    return s[max(0, min(len(s) - 1, i))]


def main():
    lines = []
    total_seg = 0
    rejected = 0
    for path in LOGS:
        if not os.path.exists(path):
            lines.append("缺文件: " + path)
            continue
        samples = []           # (ms, rv, spd)
        with open(path, newline="", encoding="utf-8", errors="ignore") as fh:
            for row in csv.reader(fh):
                try:
                    if len(row) < 3 or not row[0].isdigit() or row[1] != "REC":
                        continue
                    d = dict(m.split("=", 1) for m in row[2].split() if "=" in m)
                    samples.append((int(row[0]), float(d["rv"]), float(d.get("spd", "nan") or "nan")))
                except Exception:
                    continue
        # 切成"静止段"：spd==0 连续
        seg = []

        def flush(seg, path):
            nonlocal total_seg, rejected
            if len(seg) < MIN_SAMPLES:
                return
            total_seg += 1
            # 取整段最后 45 秒做闸门判定（与 App 的静置窗口径一致）
            end = seg[-1][0]
            win = [v for (t, v, _) in seg if end - t <= WIN_MS]
            if len(win) < MIN_SAMPLES:
                win = [v for (_, v, _) in seg[-MIN_SAMPLES:]]
            hi, lo, med = quantile(win, 0.9), quantile(win, 0.1), quantile(win, 0.5)
            spread = hi - lo
            ok = spread <= MAX_SPREAD
            if not ok:
                rejected += 1
            lines.append("%s  %s~%s  样本%3d  中位%6.2fV  p90 %6.2f  p10 %6.2f  离散%5.2fV  %s"
                         % (os.path.basename(path)[4:12], ts(seg[0][0])[6:], ts(end)[6:],
                            len(win), med, hi, lo, spread, "通过" if ok else "拦下(浮电/双源)"))

        for t, v, spd in samples:
            if spd == 0.0:
                seg.append((t, v, spd))
            else:
                flush(seg, path)
                seg = []
        flush(seg, path)

    lines.append("")
    lines.append("静置段合计 %d，拦下 %d（%.0f%%），通过 %d"
                 % (total_seg, rejected, 100.0 * rejected / max(1, total_seg),
                    total_seg - rejected))
    out = "\n".join(lines)
    os.makedirs("analysis", exist_ok=True)
    with open("analysis/r1130_gate.txt", "w", encoding="utf-8") as fh:
        fh.write(out + "\n")
    print(out)


if __name__ == "__main__":
    main()

"""v1.0.70 深度复盘：用 11-25～11-30 全部历史日志反推"静置电压 ↔ 电量"的真实关系。

只做四件事，全部可复查：

1. 静置样本：挑出"单峰 + 样本够 + 停了够久"的静置段，取 45 秒窗中位数当开路电压，
   同时记下 App 当时显示的电量、整车累计里程（odo）。
2. 放电曲线自洽性：同一箱电（两次满电锚点之间）里，静置电压每降 1V 走多少公里，
   换算成"表说掉 X 点 / 实际走 Y 公里"，看 per-km 是不是稳定。
3. 满电/欠压两端：每次满电锚点之后 10–60 分钟的静置电压（真 vFull 应该是多少），
   以及全程见过的最低静置电压（真 vEmpty 应该是多少）。
4. 带载压降：骑行帧的端电压 vs 同车最近的静置电压，按速度分桶，和 loadComp 模型对照。

用法： python tools/calib_1201.py
输出： analysis/r1201_calib.txt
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
MIN_REST_S = 60          # 静置至少 60 秒才算一个样本点（和 App 的停稳压过账本同口径）

# 现行表（App SocModel / README 一致）
TABLE = [(78.6, 100), (77.3, 94), (75.9, 87), (74.9, 78), (74.0, 70),
         (73.3, 63), (72.6, 50), (72.1, 41), (70.6, 28), (66.3, 15), (63.8, 0)]


def ts(ms):
    return datetime.fromtimestamp(ms / 1000).strftime("%m-%d %H:%M:%S")


def table_soc(v):
    """现行表线性插值（与 SocModel 同口径）"""
    if v >= TABLE[0][0]:
        return 100.0
    if v <= TABLE[-1][0]:
        return 0.0
    for i in range(len(TABLE) - 1):
        v1, s1 = TABLE[i]
        v2, s2 = TABLE[i + 1]
        if v2 <= v <= v1:
            return s2 + (v - v2) * (s1 - s2) / (v1 - v2)
    return float("nan")


def quantile(vals, q):
    s = sorted(vals)
    if not s:
        return float("nan")
    i = min(len(s) - 1, max(0, int((len(s) - 1) * q)))
    return s[i]


def files():
    """去重：同一 MD5 只留一份；1130_200019 特殊保留 (1) 版。"""
    seen = {}
    for p in sorted(glob.glob(os.path.join(LOG_DIR, "raw_*.csv"))):
        h = hashlib.md5(open(p, "rb").read()).hexdigest()
        keep = seen.get(h)
        if keep is None:
            seen[h] = p
        else:
            # 两份同名不同后缀：优先不带 (1) 的；若 (1) 更大（1130_200019）则换它
            if "(1)" in keep and "(1)" not in p:
                seen[h] = p
            elif os.path.getsize(p) > os.path.getsize(keep) * 1.3:
                seen[h] = p
    return sorted(seen.values())


def parse(path):
    """返回 (recs, events)。recs: [(ts, rv, spd, km, odo, soc)]"""
    recs, events = [], []
    with open(path, newline="", encoding="utf-8", errors="ignore") as fh:
        for row in csv.reader(fh):
            try:
                if len(row) < 3 or not row[0].isdigit():
                    continue
                t = int(row[0])
                if row[1] == "REC":
                    d = dict(m.split("=", 1) for m in row[2].split() if "=" in m)
                    recs.append((t, float(d["rv"]), float(d.get("spd", "nan") or "nan"),
                                 float(d.get("km", "nan") or "nan"),
                                 float(d.get("odo", "nan") or "nan"),
                                 float(d.get("soc", "nan") or "nan")))
                elif row[1] == "SYS":
                    events.append((t, row[2]))
            except Exception:
                continue
    return recs, events


def rest_points(recs):
    """切出静止段，逐 30 秒出一个样本点（45 秒窗、单峰、样本够、停够久）。"""
    out = []
    run = []

    def flush(run):
        if len(run) < 2:
            return
        span = (run[-1][0] - run[0][0]) / 1000.0
        if span < MIN_REST_S:
            return
        # 每 30 秒取一个评估点
        marks = []
        tcur = run[0][0] + MIN_REST_S * 1000
        while tcur <= run[-1][0]:
            marks.append(tcur)
            tcur += 30_000
        for end in marks:
            win = [r for r in run if end - WIN_MS <= r[0] <= end]
            vals = [r[1] for r in win]
            if len(vals) < MIN_SAMPLES:
                continue
            if quantile(vals, 0.9) - quantile(vals, 0.1) > MAX_SPREAD:
                continue
            med = quantile(vals, 0.5)
            cur = min(run, key=lambda r: abs(r[0] - end))
            out.append({"ts": end, "v": med, "km": cur[3], "odo": cur[4], "soc": cur[5]})

    for r in recs:
        if r[2] == 0.0:
            run.append(r)
        else:
            flush(run)
            run = []
    flush(run)
    return out


def main():
    L = []
    L.append("=" * 96)
    L.append("v1.0.70 深度复盘：历史日志反推静置电压 ↔ 电量")
    L.append("=" * 96)

    all_points = []      # 全局静置点
    anchors = []         # 满电锚点 (ts, v)
    per_km_ev = []       # 每公里耗电实测
    sag_pairs = []       # (spd, sag)
    min_v = (999, 0)
    for path in files():
        recs, events = parse(path)
        if not recs:
            L.append("空/跳过: %s" % os.path.basename(path))
            continue
        L.append("\n### %s  (%d 帧, %s ~ %s)"
                 % (os.path.basename(path), len(recs), ts(recs[0][0])[6:], ts(recs[-1][0])[6:]))
        pts = rest_points(recs)
        for p in pts:
            p["file"] = os.path.basename(path)
            all_points.append(p)
        L.append("  静置样本点 %d 个" % len(pts))

        # 满电锚点
        for t, txt in events:
            if "full anchor @" in txt:
                try:
                    v = float(txt.split("full anchor @")[1].split("V")[0])
                except Exception:
                    continue
                anchors.append({"ts": t, "v": v, "file": os.path.basename(path)})
                # 之后 10–60 分钟内最近的静置点
                later = [p for p in pts if 10 * 60_000 <= p["ts"] - t <= 60 * 60_000]
                if later:
                    L.append("  满电锚点 %s @%.2fV → 之后静置 %s %.2fV（表 %.0f%%）"
                             % (ts(t)[6:], v, ts(later[0]["ts"])[6:], later[0]["v"],
                                table_soc(later[0]["v"])))
        for p in pts:
            if p["v"] < min_v[0]:
                min_v = (p["v"], p["ts"])

        # 同一文件内、同一箱电的相邻静置点 → 每公里耗电
        for a, b in zip(pts, pts[1:]):
            dkm = b["odo"] - a["odo"]
            dsoc = table_soc(a["v"]) - table_soc(b["v"])
            if 0.5 <= dkm <= 40 and 0.5 <= dsoc <= 60:
                per_km_ev.append((dsoc / dkm, dkm, dsoc, a, b))

        # 带载压降：骑行帧 vs 该文件内最近静置点（时间上最近的）
        if pts:
            for r in recs:
                if r[2] and r[2] > 3:
                    near = min(pts, key=lambda p: abs(p["ts"] - r[0]))
                    if abs(near["ts"] - r[0]) <= 60 * 60_000:
                        sag_pairs.append((r[2], near["v"] - r[1]))

    # ---------------- 汇总 ----------------
    L.append("\n" + "=" * 96)
    L.append("一、静置电压 vs App 显示电量（单峰窗口，n=%d）" % len(all_points))
    L.append("=" * 96)
    L.append("%-18s %-26s %7s %7s %7s %7s"
             % ("时刻", "文件", "静置V", "表%", "App%", "差"))
    devs = []
    for p in sorted(all_points, key=lambda x: x["ts"]):
        tv = table_soc(p["v"])
        d = p["soc"] - tv
        devs.append(d)
        flag = "" if abs(d) <= 5 else ("  <<< 偏" + ("高" if d > 0 else "低"))
        L.append("%-18s %-26s %7.2f %7.0f %7.0f %+7.0f%s"
                 % (ts(p["ts"]), p["file"][4:19], p["v"], tv, p["soc"], d, flag))
    if devs:
        ad = sorted(abs(x) for x in devs)
        L.append("\n偏差 |App−表|：中位 %.0f 点，p90 %.0f 点，最大 %.0f 点；"
                 "≤5 点占 %.0f%%（%d/%d）"
                 % (quantile(ad, 0.5), quantile(ad, 0.9), ad[-1],
                    100.0 * sum(1 for x in ad if x <= 5) / len(ad),
                    sum(1 for x in ad if x <= 5), len(ad)))

    L.append("\n" + "=" * 96)
    L.append("二、每公里耗电（同一箱电内相邻静置点：表掉点 / 实际公里）")
    L.append("=" * 96)
    if per_km_ev:
        rates = sorted(x[0] for x in per_km_ev)
        L.append("样本 %d；中位 %.2f %%/km（折算满电 %.0f km），p25 %.2f，p75 %.2f"
                 % (len(rates), quantile(rates, 0.5), 100.0 / max(1e-6, quantile(rates, 0.5)),
                    quantile(rates, 0.25), quantile(rates, 0.75)))
        for rate, dkm, dsoc, a, b in sorted(per_km_ev, key=lambda x: -x[0])[:6]:
            L.append("  最费: %s→%s  %.2fV→%.2fV 表%+.0f点 / %.2fkm = %.2f %%/km"
                     % (ts(a["ts"])[6:], ts(b["ts"])[6:], a["v"], b["v"], -dsoc, dkm, rate))
        for rate, dkm, dsoc, a, b in sorted(per_km_ev, key=lambda x: x[0])[:4]:
            L.append("  最省: %s→%s  %.2fV→%.2fV 表%+.0f点 / %.2fkm = %.2f %%/km"
                     % (ts(a["ts"])[6:], ts(b["ts"])[6:], a["v"], b["v"], -dsoc, dkm, rate))

    L.append("\n" + "=" * 96)
    L.append("三、两端标定")
    L.append("=" * 96)
    L.append("满电锚点共 %d 次：" % len(anchors))
    for a in anchors:
        L.append("  %s  %s  @%.2fV" % (ts(a["ts"]), a["file"][4:19], a["v"]))
    L.append("全程最低静置电压：%.2fV @ %s（表 %.0f%%）" % (min_v[0], ts(min_v[1])[6:], table_soc(min_v[0])))

    L.append("\n" + "=" * 96)
    L.append("四、带载压降实测 vs 速度")
    L.append("=" * 96)
    if sag_pairs:
        buckets = {}
        for spd, sag in sag_pairs:
            b = int(spd // 10) * 10
            buckets.setdefault(b, []).append(sag)
        for b in sorted(buckets):
            v = sorted(buckets[b])
            L.append("  %2d–%2d km/h  n=%-5d 压降中位 %.2fV  p90 %.2fV"
                     % (b, b + 10, len(v), quantile(v, 0.5), quantile(v, 0.9)))

        # 每 1 km/h 该补多少伏（线性拟合）
        n = len(sag_pairs)
        sx = sum(s for s, _ in sag_pairs)
        sy = sum(y for _, y in sag_pairs)
        sxx = sum(s * s for s, _ in sag_pairs)
        sxy = sum(s * y for s, y in sag_pairs)
        den = n * sxx - sx * sx
        if den:
            k = (n * sxy - sx * sy) / den
            b0 = (sy - k * sx) / n
            L.append("\n  线性拟合：压降 ≈ %.3fV/kmh × 速度 %+.2fV（n=%d）" % (k, b0, n))

    out = "\n".join(L)
    os.makedirs("analysis", exist_ok=True)
    with open("analysis/r1201_calib.txt", "w", encoding="utf-8") as fh:
        fh.write(out + "\n")
    print(out)


if __name__ == "__main__":
    main()

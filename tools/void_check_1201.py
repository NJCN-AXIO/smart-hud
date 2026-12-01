# -*- coding: utf-8 -*-
"""v1.0.72 回放：账本作废判据。

判据（和 BleService.reconcileLedgerVoid 对齐）：
  控制器没带载（速度 ≤8、压降 <1.5、油门 <1.5）持续 ≥10 秒
  + 这段里原始帧电压 15 秒窗 p90−p10 ≤1.2V（没有第二个电压源）
  + 中位电压 ≥73.5V
  + 电压口径比账本高 ≥18 点，并持续 4 秒
"""
import csv, io, glob, os, datetime, re, statistics

TABLE = [(78.6, 100), (77.3, 94), (75.9, 87), (74.9, 78), (74.0, 70), (73.3, 63),
         (72.6, 50), (72.1, 41), (70.6, 28), (66.3, 15), (63.8, 0)]


def soc_of(v):
    if v != v:
        return None
    for i in range(len(TABLE) - 1):
        vh, sh = TABLE[i]
        vl, sl = TABLE[i + 1]
        if vh >= v >= vl:
            return sl + (v - vl) / (vh - vl) * (sh - sl)
    return None


def pct(xs, q):
    if not xs:
        return float('nan')
    xs = sorted(xs)
    i = min(len(xs) - 1, max(0, int(round(q * (len(xs) - 1)))))
    return xs[i]


GAP, SUSTAIN, MINV = 18.0, 4.0, 73.5
QUIET_VOID_S, SPREAD = 10.0, 1.2

rows = []
for f in sorted(glob.glob(r'D:\下载\raw_*.csv')):
    if '(1)' in os.path.basename(f):
        continue
    rows += list(csv.DictReader(io.open(f, encoding='utf-8')))
rows.sort(key=lambda r: int(r['epoch_ms']))
print('rows', len(rows))


def ts(ms):
    return datetime.datetime.fromtimestamp(int(ms) / 1000).strftime('%m-%d %H:%M:%S')


quiet_since = None
samples = []          # (ms, raw_v)
void_since = None
fires = []

for r in rows:
    if r['kind'] != 'REC':
        continue
    s = r['a']

    def g(k):
        m = re.search(k + r'=(-?[\d.]+|-)', s)
        return float('nan') if (not m or m.group(1) == '-') else float(m.group(1))

    rv, sag, spd, thr, soc = g('rv'), g('sag'), g('spd'), g('thr'), g('soc')
    ms = int(r['epoch_ms'])
    now = ms / 1000.0
    quiet = (spd == spd and spd <= 8) and (sag == sag and sag < 1.5) \
        and (thr != thr or thr < 1.5)
    if not quiet:
        quiet_since = None
        samples = []
        void_since = None
        continue
    if quiet_since is None:
        quiet_since = now
    if rv == rv:
        samples.append((now, rv))
    samples = [(t, v) for (t, v) in samples if now - t <= 15.0]
    if now - quiet_since < QUIET_VOID_S or len(samples) < 5:
        continue
    vals = [v for _, v in samples]
    if pct(vals, 0.9) - pct(vals, 0.1) > SPREAD:
        void_since = None
        continue
    ocv = statistics.median(vals)
    tbl = soc_of(ocv)
    if tbl is None or soc != soc or ocv < MINV:
        void_since = None
        continue
    if tbl - soc < GAP:
        void_since = None
        continue
    if void_since is None:
        void_since = now
    if now - void_since >= SUSTAIN:
        fires.append((ms, ocv, soc, tbl))
        void_since = now + 600

print('\n== 会触发「账本作废」的时刻 ==')
for ms, ocv, soc, tbl in fires:
    print(ts(ms), f'ocv(median)={ocv:.2f}V  屏幕={soc:.0f}%  查表={tbl:.0f}%  差 +{tbl-soc:.0f}')
print('count', len(fires))

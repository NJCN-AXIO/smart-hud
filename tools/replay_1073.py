# -*- coding: utf-8 -*-
"""v1.0.73 回放：完整模拟到"上屏值"。

目标值口径：
  静置且弛豫完成（10s + spread<=1.2 + 最近10s变化<0.4）→ 电压查表
  其他（骑行/刚停车回弹）→ 里程 predict；无锚点才电压兜底
显示层：
  socSmooth = SocSmooth(12s, 0.5) 百分比中位数
  socDisplay = 死区(riding 3 / rest 2) + 限速(下降2、上升 riding1/rest2) + 重连直跳
"""
import csv, io, glob, os, datetime, re

TABLE = [(78.6, 100), (77.3, 94), (75.9, 87), (74.9, 78), (74.0, 70), (73.3, 63),
         (72.6, 50), (72.1, 41), (70.6, 28), (66.3, 15), (63.8, 0)]
DEFAULT_PER_KM = 100.0 / 80.0
MAX_PER_KM = 5.0
QUIET_SAG_V = 1.5
QUIET_NEED_MS = 6000
QUIET_VOID_MS = 10000
QUIET_SPREAD_V = 1.2
RELAX_WINDOW_MS = 10000
RELAX_DELTA_V = 0.4


def soc_of(v):
    if v != v:
        return None
    for i in range(len(TABLE) - 1):
        vh, sh = TABLE[i]
        vl, sl = TABLE[i + 1]
        if vh >= v >= vl:
            return sl + (v - vl) / (vh - vl) * (sh - sl)
    return None


def ts(ms):
    return datetime.datetime.fromtimestamp(int(ms) / 1000).strftime('%m-%d %H:%M:%S')


def quant(xs, q):
    xs = sorted(xs)
    at = int((len(xs) - 1) * q)
    return xs[min(len(xs) - 1, max(0, at))]


class VoltFilter:
    def __init__(self, window_ms, capacity, q):
        self.w, self.cap, self.q = window_ms, capacity, q
        self.buf = []

    def reset(self):
        self.buf = []

    def add(self, now, v):
        if v != v or v <= 0:
            return
        self.buf.append((now, v))
        if len(self.buf) > self.cap:
            self.buf.pop(0)

    def _win(self, now):
        return [v for (t, v) in self.buf if now - t <= self.w]

    def value(self, now):
        xs = self._win(now)
        return quant(xs, self.q) if xs else float('nan')

    def spread(self, now):
        xs = self._win(now)
        return quant(xs, 0.9) - quant(xs, 0.1) if xs else float('nan')

    def samples_in(self, now):
        return len(self._win(now))

    def range_in(self, now, win):
        xs = [v for (t, v) in self.buf if now - t <= win]
        return (max(xs) - min(xs)) if len(xs) >= 3 else float('nan')


class SocSmooth:
    """百分比时间窗中位数（实际 12s）。"""

    def __init__(self, window_ms, q):
        self.w, self.q = window_ms, q
        self.buf = []

    def add(self, now, v):
        if v != v:
            return
        self.buf.append((now, min(100.0, max(0.0, v))))

    def value(self, now):
        xs = [v for (t, v) in self.buf if now - t <= self.w]
        if not xs:
            return float('nan')
        return quant(xs, self.q)


class SocDisplay:
    def __init__(self):
        self.shown = float('nan')
        self.last_ms = 0
        self.has = False
        self.pend = float('nan')
        self.pend_since = 0

    def value(self):
        return self.shown

    def on(self, now, target, allow_snap, riding):
        if target != target:
            return self.shown
        t = min(100.0, max(0.0, target))
        if not self.has or self.shown != self.shown:
            self.shown, self.last_ms, self.has = t, now, True
            return self.shown
        dt = min(5.0, max(0.0, (now - self.last_ms) / 1000.0))
        self.last_ms = now
        d = t - self.shown
        if allow_snap and abs(d) >= 20.0:
            if self.pend != self.pend or abs(t - self.pend) > 2.0:
                self.pend, self.pend_since = t, now
                return self.shown
            if now - self.pend_since >= 6000:
                self.shown = t
                self.pend, self.pend_since = float('nan'), 0
                return self.shown
            if now - self.pend_since >= 60000:
                self.shown = t
                self.pend, self.pend_since = float('nan'), 0
                return self.shown
            return self.shown
        self.pend, self.pend_since = float('nan'), 0
        band = 3.0 if riding else 2.0
        if abs(d) <= band:
            return self.shown
        if d > 0:
            rate = 1.0 if riding else 2.0
        else:
            rate = 2.0
        step = rate * (0.25 if dt <= 0 else dt)
        self.shown = min(t, self.shown + step) if d > 0 else max(t, self.shown - step)
        return self.shown


rows = []
for f in sorted(glob.glob(r'D:\下载\raw_*.csv')):
    if '(1)' in os.path.basename(f):
        continue
    rows += list(csv.DictReader(io.open(f, encoding='utf-8')))
rows.sort(key=lambda r: int(r['epoch_ms']))
print('rows', len(rows))

anchor_soc = anchor_km = per_km = float('nan')
quiet_since = None
quiet_filter = VoltFilter(15000, 80, 0.5)
smooth = SocSmooth(12000, 0.5)
display = SocDisplay()
last_rec_ms = None
snap_until = 0
out = []


def g(s, k):
    m = re.search(k + r'=(-?[\d.]+|-)', s)
    return float('nan') if (not m or m.group(1) == '-') else float(m.group(1))


def anchor_rest(soc_rest, km):
    global anchor_soc, anchor_km, per_km
    if soc_rest != soc_rest or km != km:
        return
    if anchor_soc == anchor_soc and anchor_km == anchor_km:
        d_km, d_soc = km - anchor_km, anchor_soc - soc_rest
        if d_km >= 2.0 and d_soc >= 1.0:
            sample = d_soc / d_km
            if sample > 0.05 and 20.0 <= 100.0 / sample <= 150.0:
                w = min(0.5, max(0.15, 0.05 * d_km))
                per_km = sample if per_km != per_km else (1 - w) * per_km + w * sample
                per_km = min(MAX_PER_KM, max(0.2, per_km))
    anchor_soc, anchor_km = soc_rest, km


def predict(km):
    if anchor_soc != anchor_soc or anchor_km != anchor_km or km != km:
        return float('nan')
    p = per_km if per_km == per_km and per_km > 0.05 else DEFAULT_PER_KM
    return min(100.0, max(0.0, anchor_soc - p * max(0.0, km - anchor_km)))


for r in rows:
    if r['kind'] != 'REC':
        continue
    s = r['a']
    rv, disp = g(s, 'rv'), g(s, 'v')
    sag, spd, thr, km = g(s, 'sag'), g(s, 'spd'), g(s, 'thr'), g(s, 'km')
    now = int(r['epoch_ms'])
    if last_rec_ms is not None and now - last_rec_ms > 60000:
        snap_until = now + 20000
    last_rec_ms = now
    ctrl_quiet = (spd == spd and spd <= 8) and (sag == sag and sag < QUIET_SAG_V) \
        and (thr != thr or thr < 1.5)
    if ctrl_quiet:
        if quiet_since is None:
            quiet_since = now
            quiet_filter.reset()
        quiet_filter.add(now, rv)
    else:
        quiet_since = None
        quiet_filter.reset()
    quiet_rest = quiet_since is not None and now - quiet_since >= QUIET_NEED_MS

    if quiet_rest:
        # 静置：15s 中位数电压查表（中位数天然平滑弛豫回弹的单帧低值），
        # 窗还没攒够就直接用当前 rv；简单锚定，不夹紧。
        rest_v = quiet_filter.value(now)
        if rest_v != rest_v:
            rest_v = rv
        target = soc_of(rest_v)
        if target is not None:
            anchor_rest(target, km)
    else:
        # 骑行：里程 predict；无锚点才电压兜底
        target = predict(km)
        if target != target:
            target = soc_of(disp + sag if disp == disp else float('nan'))

    riding = not quiet_rest
    if target is not None and target == target:
        smooth.add(now, target)
        sm = smooth.value(now)
        shown = display.on(now, sm, now <= snap_until, riding)
        out.append((now, rv, shown, 'rest' if quiet_rest else 'ride'))

print('\n== 12-01 12:34:50 之后上屏值 ==')
for ms, rv, shown, mode in out:
    t = ts(ms)
    if '12-01 12:3' in t or '12-01 12:4' in t:
        print(t, f'rv={rv:.2f} 上屏={shown:.0f}% {mode}')

print('\n== 按天：上屏值 min/max ==')
byday = {}
for ms, rv, shown, mode in out:
    byday.setdefault(ts(ms)[:5], []).append(shown)
for d in sorted(byday):
    xs = byday[d]
    print(d, f'min={min(xs):.0f} max={max(xs):.0f} 帧数={len(xs)}')

print('\n== 上屏值相邻帧最大跳变（点） ==')
prev = {}
maxjump = {}
big = []
for ms, rv, shown, mode in out:
    d = ts(ms)[:5]
    if d in prev:
        j = abs(shown - prev[d])
        maxjump[d] = max(maxjump.get(d, 0), j)
        if j > 8:
            big.append((ts(ms), prev[d], shown, mode))
    prev[d] = shown
for d in sorted(maxjump):
    print(d, f'最大相邻跳变={maxjump[d]:.1f} 点')
print('\n上屏跳变 >8 的次数:', len(big))
for t, a, b, m in big[:20]:
    print(t, f'{a:.0f}->{b:.0f} {m}')

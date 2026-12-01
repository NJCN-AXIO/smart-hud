# -*- coding: utf-8 -*-
import csv, io, datetime, collections

P = r'D:\下载\raw_20261201_122808.csv'
rows = list(csv.DictReader(io.open(P, encoding='utf-8')))
print('rows', len(rows))
t0 = int(rows[0]['epoch_ms'])

def ts(ms):
    return datetime.datetime.fromtimestamp(int(ms)/1000).strftime('%H:%M:%S')

# 帧率：每分钟 FRM 数
per = collections.Counter()
for r in rows:
    if r['kind'] == 'FRM':
        per[ts(r['epoch_ms'])[:5]] += 1
print('\n== FRM per minute ==')
for k in sorted(per):
    print(k, per[k])

# state 行时序
print('\n== SYS state / soc 行 ==')
for r in rows:
    if r['kind'] == 'SYS' and ('state ' in r['a'] or 'soc:' in r['a']):
        print(ts(r['epoch_ms']), r['a'][:150])

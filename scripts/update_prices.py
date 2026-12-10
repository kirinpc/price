#!/usr/bin/env python3
"""나라장터 종합쇼핑몰 품목정보 API로 data.json 단가를 확인·갱신하고 index.html에 반영.
사용: python3 -I update_prices.py [--probe ID] [--dry-run]
키: kirin-qr/updater/.servicekey (Decoding 키 한 줄)"""
import json, os, re, sys, time, urllib.parse, urllib.request
BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KEYF = os.path.join(BASE, 'updater', '.servicekey')
URL = 'https://apis.data.go.kr/1230000/at/ShoppingMallPrdctInfoService/getMASCntrctPrdctInfoList'
CORP = '주식회사 기린'
ATTR_URL = 'https://apis.data.go.kr/1230000/ao/ThngListInfoService02/getPrdctIndvAtrbInfoList02'

def _get(url, params):
    q = urllib.parse.urlencode(params)
    for i in range(5):
        try:
            with urllib.request.urlopen(url + '?' + q, timeout=120) as r:
                j = json.loads(r.read().decode('utf-8'))
            if 'response' not in j: raise RuntimeError(json.dumps(j, ensure_ascii=False)[:300])
            b = j['response']['body']; its = b.get('items') or []
            if isinstance(its, dict): its = its.get('item', [])
            if isinstance(its, dict): its = [its]
            return b, its
        except Exception:
            if i == 4: raise
            time.sleep(5 * (i + 1))

def list_registered(key, years=6):
    """업체명으로 현재 계약 중인 등록 품목 {식별번호: item}. API는 조회기간 최대 1년이라 1년씩 나눠 조회"""
    import datetime as dt
    today = dt.date.today(); out = {}
    for y in range(years):
        end = today - dt.timedelta(days=365 * y); beg = end - dt.timedelta(days=364)
        page = 1
        while True:
            b, its = _get(URL, {'ServiceKey': key, 'cntrctCorpNm': CORP, 'rgstDtBgnDt': beg.strftime('%Y%m%d') + '0000',
                                'rgstDtEndDt': end.strftime('%Y%m%d') + '2359', 'numOfRows': 500, 'pageNo': page, 'type': 'json'})
            for it in its:
                if (it.get('cntrctEndDate') or '9999') < today.isoformat(): continue
                pid = str(it['prdctIdntNo'])
                if pid not in out or str(it.get('rgstDt')) > str(out[pid].get('rgstDt')): out[pid] = it
            if page * 500 >= int(b.get('totalCount') or 0): break
            page += 1
    return out

def attrs(key, pid):
    _, its = _get(ATTR_URL, {'ServiceKey': key, 'prdctIdntNo': pid, 'pageNo': 1, 'numOfRows': 100, 'type': 'json'})
    n = lambda x: re.sub(r'\s+', ' ', str(x or '').replace('\xa0', ' ')).strip()
    return {it['attrNm']: (n(it.get('attrVal')), n(it.get('attrUnit'))) for it in its}

def _v(a, k):
    v, u = a.get(k, ('', ''))
    return (v + ' ' + u).strip() if v else ''

def build_row(key, pid, item):
    spec = item.get('prdctSpecNm', ''); parts = [x.strip() for x in spec.split(',')]
    model = parts[2].replace('(CN)', '') if len(parts) > 2 else pid
    price = int(float(str(item['cntrctPrceAmt']).replace(',', '')))
    a = attrs(key, pid)
    if spec.startswith('데스크톱컴퓨터'):
        cpu = re.sub(r'^(Intel|AMD)\s+', '', _v(a, '중앙처리장치(CPU)규격'))
        cpu = re.sub(r'^Core (i\d) (\d)', r'Core \1-\2', cpu)
        g = 'ultra' if 'Ultra' in cpu else 'amd' if 'Ryzen' in cpu else (re.search(r'-(\d\d)\d{3}', cpu) or [None, ''])[1]
        hdd = _v(a, '하드디스크(HDD)용량'); hdd = '-' if (not hdd or '미장착' in hdd) else hdd
        m = re.match(r'KR\d+-([ST])', model)
        return 'pcs', {'id': pid, 'm': model, 'mb': re.sub(r'^(Intel|AMD)\s+', '', _v(a, '메인보드')),
                'psu': _v(a, '스위칭모드파워서플라이형식'), 'cpu': cpu, 'ram': _v(a, '메모리(RAM)용량'),
                'ssd': _v(a, 'SSD용량') or '-', 'hdd': hdd, 'vga': _v(a, '그래픽') or '내장그래픽', 'p': price,
                't': 'slim' if (m and m.group(1) == 'S') else 'mid', 'g': g}
    if spec.startswith('액정모니터'):
        cm = a.get('화면크기', ('', ''))[0]
        try: size = f"{round(float(cm) / 2.54)}인치({cm}cm)"
        except ValueError: size = _v(a, '화면크기')
        return 'mons', {'id': pid, 'm': model, 'size': size, 'res': _v(a, '해상도').replace('×', 'x').replace(' pixel', ''),
                'port': _v(a, '입력단자'), 'p': price}
    return None, {'id': pid, 'm': model, 'spec': spec}

def sync_items(key, d):
    """나라장터 등록 목록과 비교해 신규 추가, 삭제 품목 제거. 결과 dict 반환"""
    reg = list_registered(key)
    have = {r['id'] for g in ('pcs', 'mons') for r in d[g]}
    res = {'added': [], 'removed': [], 'skipped': [], 'registered': len(reg)}
    if len(reg) < 0.6 * len(have):   # API 이상으로 보고 손대지 않음
        res['aborted'] = True; return res
    for grp in ('pcs', 'mons'):
        keep = []
        for r in d[grp]:
            if r['id'] in reg: keep.append(r)
            else: res['removed'].append({'id': r['id'], 'm': r['m'], 'p': r['p']})
        d[grp] = keep
    for pid in sorted(set(reg) - have):
        grp, row = build_row(key, pid, reg[pid])
        if grp: d[grp].append(row); res['added'].append({'id': pid, 'm': row['m'], 'p': row['p'], 'grp': grp})
        else: res['skipped'].append(row)
        time.sleep(0.2)
    return res

PRICE_KEYS = ['cntrctPrceAmt', 'prdctUprc', 'cntrctUprc', 'uprc', 'prce']

def fetch(key, pid):
    q = urllib.parse.urlencode({'ServiceKey': key, 'pageNo': 1, 'numOfRows': 100, 'type': 'json', 'prdctIdntNo': pid})
    for i in range(5):
        try:
            with urllib.request.urlopen(URL + '?' + q, timeout=30) as r:
                j = json.loads(r.read().decode('utf-8'))
            break
        except Exception as e:
            if i == 4: raise
            time.sleep(5 * (i + 1))
    if 'response' not in j:
        raise RuntimeError(json.dumps(j, ensure_ascii=False))
    h = j['response']['header']
    if h.get('resultCode') not in ('00', '0'):
        raise RuntimeError(f"{h.get('resultCode')} {h.get('resultMsg')}")
    items = j['response']['body'].get('items') or []
    if isinstance(items, dict): items = items.get('item', [])
    if isinstance(items, dict): items = [items]
    return [it for it in items if str(it.get('prdctIdntNo', pid)) == str(pid)]

def price_of(items):
    if not items: return None
    def ts(it): return max(str(it.get(k) or '') for k in ('chgDt', 'rgstDt', 'cntrctBgnDate', 'cntrctChgDt'))
    it = sorted(items, key=ts)[-1]
    for k in PRICE_KEYS:
        if it.get(k) not in (None, ''):
            return int(float(str(it[k]).replace(',', '')))
    raise RuntimeError('단가 필드를 못 찾음: ' + ', '.join(it.keys()))

def main():
    key = os.environ.get('SERVICE_KEY', '').strip() or open(KEYF).read().strip()
    if '--probe' in sys.argv:
        pid = sys.argv[sys.argv.index('--probe') + 1]
        print(json.dumps(fetch(key, pid), ensure_ascii=False, indent=1)); return
    dry = '--dry-run' in sys.argv
    global ONLY
    ONLY = set(sys.argv[sys.argv.index('--only') + 1].split(',')) if '--only' in sys.argv else None
    dp = os.path.join(BASE, 'data.json'); hp = os.path.join(BASE, 'index.html')
    d = json.load(open(dp, encoding='utf-8'))
    changes, missing, errors = [], [], []
    sync = {}
    if not ONLY and '--no-sync' not in sys.argv:
        try: sync = sync_items(key, d)
        except Exception as e: sync = {'error': str(e)}
    added_ids = {a['id'] for a in sync.get('added', [])}
    for grp in ('pcs', 'mons'):
        for row in d[grp]:
            if ONLY and row['id'] not in ONLY: continue
            if row['id'] in added_ids: continue
            try:
                p = price_of(fetch(key, row['id']))
            except Exception as e:
                errors.append(f"{row['id']} {e}"); continue
            if p is None: missing.append(row['id']); continue
            if p != row['p']:
                changes.append({'id': row['id'], 'm': row['m'], 'old': row['p'], 'new': p}); row['p'] = p
            time.sleep(0.2)
    print(json.dumps({'sync': sync, 'changes': changes, 'missing': missing, 'errors': errors[:10], 'n_errors': len(errors)}, ensure_ascii=False, indent=1))
    if errors and len(errors) > 10: sys.exit(2)  # API 장애로 보고 아무것도 안 고침
    if (changes or sync.get('added') or sync.get('removed')) and not dry:
        js = json.dumps(d, ensure_ascii=False, separators=(',', ':'))
        h = open(hp, encoding='utf-8').read()
        h2, n = re.subn(r'const D=\{.*?\};\n', lambda m: 'const D=' + js + ';\n', h, count=1, flags=re.S)
        if n != 1: raise SystemExit('index.html에서 데이터 위치를 못 찾음')
        open(dp, 'w', encoding='utf-8').write(json.dumps(d, ensure_ascii=False, separators=(',', ':')))
        open(hp, 'w', encoding='utf-8').write(h2)
        print('UPDATED')
        lines = []
        for c in changes: lines.append(f"가격 {c['m']} {c['old']:,} → {c['new']:,}원")
        for a in sync.get('added', []): lines.append(f"추가 {a['m']} ({a['id']}) {a['p']:,}원")
        for r in sync.get('removed', []): lines.append(f"삭제 {r['m']} ({r['id']})")
        sf = os.environ.get('SUMMARY_FILE')
        if sf: open(sf, 'w', encoding='utf-8').write('\n'.join(lines) + '\n')

if __name__ == '__main__': main()

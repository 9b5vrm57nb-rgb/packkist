"""Haalt alle Flesh and Blood-boostersets met hun kaarten en TCGplayer-marktprijzen op via tcgcsv.com en schrijft fab.json.

Alleen sets die als los booster pack verkocht worden, met al hun rarities: common, rare, super rare, majestic,
legendary, fabled en marvel. De foto's komen van Legend Story Studios zelf (officiële scans, geen 'sample'-stempel):
de koppeling TCGplayer-product -> kaartnummer staat in de open databank the-fab-cube/flesh-and-blood-cards.
Bestaat de officiële foto niet, dan wordt dezelfde kaart uit een andere druk gebruikt; anders valt de kaart weg.
Welke foto's bestaan, wordt bijgehouden in fab_img.json zodat alleen nieuwe kaarten gecontroleerd worden.
GitHub draait dit script elke dag (zie .github/workflows/onepiece.yml).
Gebruik: python3 fab.py [uitvoerbestand]
"""
import collections, concurrent.futures as cf, datetime, json, os, re, statistics, sys, time, urllib.request

CAT = 62   # Flesh & Blood TCG
BASE = f'https://tcgcsv.com/tcgplayer/{CAT}'
CUBE = 'https://raw.githubusercontent.com/the-fab-cube/flesh-and-blood-cards/main/json/english/card.json'
IMG = 'https://legendstory-production-s3-public.s3.amazonaws.com/media/cards/small/{}.webp'
CACHE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'fab_img.json')
MAXUSD = 30000
RAR = {'Common': 'C', 'Rare': 'R', 'Super Rare': 'SR', 'Majestic': 'MJ', 'Legendary': 'LG', 'Fabled': 'FB', 'Marvel': 'MV'}
SKIP = re.compile(r'Deck|Promo|Mastery|Pre-re|GEM Pack|History|Historic|Classic|Silver Age|Round the|1st Strike|Kit|Compendium of Rathe - ')
PRICE = ['Normal', 'Unlimited Edition Normal', '1st Edition Normal', 'Rainbow Foil', 'Unlimited Edition Rainbow Foil',
         '1st Edition Rainbow Foil', 'Cold Foil', '1st Edition Cold Foil']


def fetch(url):
    for poging in range(5):
        try:
            req = urllib.request.Request(url, headers={'User-Agent': 'packkist-data/1.0'})
            with urllib.request.urlopen(req, timeout=90) as r:
                return json.load(r)
        except Exception:
            if poging == 4:
                raise
            time.sleep(2 + poging * 3)


def get(path):
    return fetch(BASE + path).get('results', [])


def has_img(stem):
    for poging in range(3):
        try:
            req = urllib.request.Request(IMG.format(stem), method='HEAD', headers={'User-Agent': 'packkist-data/1.0'})
            with urllib.request.urlopen(req, timeout=20) as r:
                return 1 if r.status == 200 else 0
        except urllib.error.HTTPError as e:
            if e.code in (403, 404):
                return 0
        except Exception:
            time.sleep(1 + poging)
    return None   # onbekend: volgende keer opnieuw


def main(out):
    today = datetime.date.today().isoformat()
    cache = json.load(open(CACHE)) if os.path.exists(CACHE) else {}
    # officiële kaartnummers per TCGplayer-product, en per kaartnaam (voor een foto uit een andere druk)
    stem_of, stems_by_name = {}, collections.defaultdict(list)
    for c in fetch(CUBE):
        for p in c.get('printings', []):
            u = p.get('image_url') or ''
            stem = re.sub(r'\.(png|webp|jpe?g)$', '', u.rsplit('/', 1)[-1]).split('.width')[0] if u else ''
            if not stem:
                continue
            if p.get('tcgplayer_product_id'):
                stem_of.setdefault(str(p['tcgplayer_product_id']), stem)
            stems_by_name[c['name'].lower()].append(stem)
    groups = sorted((g for g in get('/groups') if not SKIP.search(g['name']) and g['publishedOn'][:10] <= today), key=lambda g: g['publishedOn'])
    data = {}
    with cf.ThreadPoolExecutor(6) as ex:
        for g, prods, prices in ex.map(lambda g: (g, get(f"/{g['groupId']}/products"), get(f"/{g['groupId']}/prices")), groups):
            data[g['groupId']] = (g, prods, prices)
    rows_all = [p for g, prods, _ in data.values() for p in prods if any(e['name'] == 'Rarity' for e in p.get('extendedData', []))]
    want = {stem_of[str(p['productId'])] for p in rows_all if str(p['productId']) in stem_of}
    want |= {s for p in rows_all for s in stems_by_name.get(re.sub(r'\s*\([^)]*\)$', '', p['name']).lower(), [])}
    todo = [s for s in want if s not in cache]
    with cf.ThreadPoolExecutor(16) as ex:
        for s, ok in zip(todo, ex.map(has_img, todo)):
            if ok is not None:
                cache[s] = ok

    def img_for(p):
        s = stem_of.get(str(p['productId']))
        if s and cache.get(s) == 1:
            return s
        return next((x for x in stems_by_name.get(re.sub(r'\s*\([^)]*\)$', '', p['name']).lower(), []) if cache.get(x) == 1), None)

    sets, cards = [], []
    for g, prods, prices in (data[g['groupId']] for g in groups):
        packs = [p for p in prods if re.search(r'Booster Pack', p['name']) and not re.search(r'Box|Case|Display', p['name'])]
        rows = [p for p in prods if any(e['name'] == 'Rarity' for e in p.get('extendedData', []))]
        if not packs or len(rows) < 20:
            continue
        pr = {}
        for q in prices:
            v = q.get('marketPrice') or q.get('midPrice')
            if v:
                pr.setdefault(q['productId'], {})[q['subTypeName']] = v
        packs.sort(key=lambda p: 0 if 'Unlimited' in p['name'] else 1)   # de gewone (unlimited) druk als richtprijs
        pack = next((next((pr[p['productId']][k] for k in PRICE if k in pr[p['productId']]), None) for p in packs if pr.get(p['productId'])), None)
        nums = collections.Counter(re.match(r'[A-Z]+', ({e['name']: e['value'] for e in p['extendedData']}.get('Number') or 'X')).group(0) for p in rows)
        sid = g['abbreviation'] or (nums.most_common(1)[0][0] if nums else str(g['groupId']))
        if any(x['id'] == sid for x in sets):
            sid = f"{sid}-{g['groupId']}"
        got = []
        for p in rows:
            ed = {e['name']: e['value'] for e in p.get('extendedData', [])}
            r = RAR.get(ed.get('Rarity'))
            if not r:
                continue
            pp = pr.get(p['productId'], {})
            usd = next((pp[k] for k in PRICE if k in pp), 0)
            img = img_for(p)
            if not img or usd > MAXUSD:
                continue
            got.append([p['productId'], p['name'], round(usd, 2), r, (ed.get('Number') or '').split(' ')[0], sid, img])
        if not got:
            continue
        med = {}
        for r in {x[3] for x in got}:
            v = [x[2] for x in got if x[3] == r and x[2]]
            med[r] = statistics.median(v) if v else 0
        got = [x[:2] + [x[2] or med.get(x[3], 0)] + x[3:] for x in got]
        got = [x for x in got if x[2] > 0]
        if len(got) < 20 or not pack:
            continue
        sets.append({'id': sid, 'name': g['name'], 'date': g['publishedOn'][:10], 'pack': pack, 'n': len(got)})
        cards.extend(got)
    with open(CACHE, 'w') as f:
        json.dump(cache, f, separators=(',', ':'))
    with open(out, 'w', encoding='utf-8') as f:
        json.dump({'t': today, 'src': 'tcgcsv.com (TCGplayer-marktprijzen, USD); foto\'s: Legend Story Studios', 'sets': sets, 'cards': cards},
                  f, ensure_ascii=False, separators=(',', ':'))
    print(f'{len(sets)} sets, {len(cards)} kaarten -> {out}', file=sys.stderr)


if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else 'fab.json')

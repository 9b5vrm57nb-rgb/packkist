"""Haalt alle Yu-Gi-Oh!-boostersets met hun kaarten en TCGplayer-marktprijzen op via tcgcsv.com en schrijft yugioh.json.

Alleen sets die als los booster pack verkocht worden, met al hun rarities: van common tot Starlight, Ghost,
Quarter Century Secret en de genummerde Grand Master Rares (elk maar 100 exemplaren).
Elke kaart heeft een echte scan van TCGplayer (geen 'sample'-afbeelding). Ontbreekt de scan van een druk, dan wordt
dezelfde kaart uit een andere set gebruikt; is er nergens een scan, dan valt de kaart weg. Welke afbeeldingen bestaan,
wordt bijgehouden in yugioh_img.json zodat alleen nieuwe kaarten gecontroleerd worden.
GitHub draait dit script elke dag (zie .github/workflows/onepiece.yml).
Gebruik: python3 yugioh.py [uitvoerbestand]
"""
import concurrent.futures as cf, datetime, json, os, re, statistics, sys, time, urllib.request

CAT = 2   # YuGiOh
BASE = f'https://tcgcsv.com/tcgplayer/{CAT}'
IMG = 'https://tcgplayer-cdn.tcgplayer.com/product/{}_200w.jpg'
CACHE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'yugioh_img.json')
MAXUSD = 30000
RAR = {'Common': 'C', 'Short Print': 'C', 'Super Short Print': 'C', 'Starfoil Rare': 'SF', 'Mosaic Rare': 'SF', 'Shatterfoil Rare': 'SF',
       'Rare': 'R', 'Super Rare': 'SR', 'Ultra Rare': 'UR', 'Secret Rare': 'SE', 'Ultimate Rare': 'UL', 'Gold Rare': 'GR',
       'Premium Gold Rare': 'PG', 'Gold Secret Rare': 'GS', 'Ghost/Gold Rare': 'GH', 'Ghost Rare': 'GH', "Collector's Rare": 'CR',
       "Prismatic Collector's Rare": 'PC', 'Platinum Rare': 'UR', 'Platinum Secret Rare': 'PS', 'Prismatic Ultimate Rare': 'PU',
       'Prismatic Secret Rare': 'PR', 'Quarter Century Secret Rare': 'QC', 'Starlight Rare': 'SL', 'Grand Master Rare': 'GM',
       '10000 Secret Rare': 'X', 'Parallel Rare': 'SF', 'Emblazoned Ultra Rare': 'UR', 'Emblazoned Secret Rare': 'SE',
       'Ultra Pharaoh’s Rare': 'UR', 'Secret Pharaoh’s Rare': 'SE'}
TAG = re.compile(r'\s*\((?:[^()]*Rare|UTR|GMR|QCSR|PSR|SLR|CR|PUR|PCR|UR|SE|SR|Secret|Starfoil|Shatterfoil)\)')


def get(path):
    for poging in range(5):
        try:
            req = urllib.request.Request(BASE + path, headers={'User-Agent': 'packkist-data/1.0'})
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.load(r).get('results', [])
        except Exception:
            if poging == 4:
                raise
            time.sleep(2 + poging * 3)


def has_img(pid):
    for poging in range(3):
        try:
            req = urllib.request.Request(IMG.format(pid), method='HEAD', headers={'User-Agent': 'packkist-data/1.0'})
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
    groups = sorted(get('/groups'), key=lambda g: g['publishedOn'])
    data = {}

    def fetch(g):
        return g, get(f"/{g['groupId']}/products"), get(f"/{g['groupId']}/prices")

    with cf.ThreadPoolExecutor(6) as ex:
        for g, prods, prices in ex.map(fetch, groups):
            data[g['groupId']] = (g, prods, prices)

    # afbeeldingen: alleen nieuwe kaarten controleren
    allcards = [p for g, prods, _ in data.values() for p in prods if any(e['name'] == 'Rarity' for e in p.get('extendedData', []))]
    todo = [p['productId'] for p in allcards if str(p['productId']) not in cache]
    with cf.ThreadPoolExecutor(16) as ex:
        for pid, ok in zip(todo, ex.map(has_img, todo)):
            if ok is not None:
                cache[str(pid)] = ok
    good = lambda pid: cache.get(str(pid)) == 1
    by_name = {}
    for p in allcards:
        if good(p['productId']):
            by_name.setdefault(TAG.sub('', p['name']).strip().lower(), p['productId'])

    sets, cards, nser = [], [], 0
    for g, prods, prices in (data[g['groupId']] for g in groups):
        if g['publishedOn'][:10] > today:
            continue
        packs = [p for p in prods if re.search(r'Booster Pack\b', p['name']) and not re.search(r'Box|Case|Display|Bundle|Sleeved', p['name'])]
        rows = [p for p in prods if any(e['name'] == 'Rarity' for e in p.get('extendedData', []))]
        if not packs or len(rows) < 20:
            continue
        pr = {}
        for q in prices:
            v = q.get('marketPrice') or q.get('midPrice')
            if v:
                pr.setdefault(q['productId'], {})[q['subTypeName']] = v
        pack = next((pr.get(p['productId'], {}).get('Normal') or next(iter(pr.get(p['productId'], {}).values()), None) for p in packs if pr.get(p['productId'])), None)
        sid = g['abbreviation'] or str(g['groupId'])
        if any(x['id'] == sid for x in sets):   # herdrukken met dezelfde code (25th Anniversary, 2020 Date Reprint) krijgen een eigen id
            sid = f"{sid}-{g['groupId']}"
        got = []
        for p in rows:
            ed = {e['name']: e['value'] for e in p.get('extendedData', [])}
            r = RAR.get(ed.get('Rarity'))
            if not r:
                continue
            pp = pr.get(p['productId'], {})
            usd = pp.get('Unlimited') or pp.get('1st Edition') or pp.get('Normal') or pp.get('Limited') or 0
            img = p['productId'] if good(p['productId']) else by_name.get(TAG.sub('', p['name']).strip().lower())
            if not img or usd > MAXUSD or '(Oversized)' in p['name']:
                continue
            got.append([p['productId'], TAG.sub('', p['name']).strip(), round(usd, 2), r, (ed.get('Number') or '').split('-')[-1], sid,
                        img if img != p['productId'] else 0])
        if not got:
            continue
        # kaarten zonder prijs (vaak de genummerde Grand Master Rares): mediaan van dezelfde rarity, anders weg
        med = {}
        for r in {x[3] for x in got}:
            v = [x[2] for x in got if x[3] == r and x[2]] or [x[2] for s in cards for x in [s] if x[3] == r and x[2]]
            med[r] = statistics.median(v) if v else 0
        got = [x[:2] + [x[2] or med.get(x[3], 0)] + x[3:] for x in got]
        got = [x for x in got if x[2] > 0]
        if len(got) < 20:
            continue
        nser += sum(1 for x in got if x[3] == 'GM')
        sets.append({'id': sid, 'name': g['name'], 'date': g['publishedOn'][:10], 'pack': pack, 'n': len(got)})
        cards.extend(got)
    with open(CACHE, 'w') as f:
        json.dump(cache, f, separators=(',', ':'))
    out_d = {'t': today, 'src': 'tcgcsv.com (TCGplayer-marktprijzen, USD)', 'sets': sets, 'cards': cards}
    with open(out, 'w', encoding='utf-8') as f:
        json.dump(out_d, f, ensure_ascii=False, separators=(',', ':'))
    print(f'{len(sets)} sets, {len(cards)} kaarten, {nser} genummerd -> {out}', file=sys.stderr)


if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else 'yugioh.json')

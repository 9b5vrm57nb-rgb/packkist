"""Haalt alle Magic-boostersets met hun kaarten en Cardmarket-prijzen op via Scryfall en schrijft magic.json.

Zo hoeft de app niet bij elke start tientallen sets bij Scryfall op te vragen: één bestand naast index.html.
Meegenomen: alle papieren uitbreidingen, core sets, Masters- en draft-innovatiesets, met hun bonussets
(Mystical Archive, Retro Artifacts, Multiverse Legends, Eternal-sets, ...) en alle genummerde (serialized) kaarten,
ook die uit de bijhorende Commander-sets.
GitHub draait dit script elke dag (zie .github/workflows/onepiece.yml).
Gebruik: python3 magic.py [uitvoerbestand]
"""
import datetime, json, os, re, sys, time, urllib.parse, urllib.request

API = 'https://api.scryfall.com'
HDR = {'User-Agent': 'packkist-data/1.0', 'Accept': 'application/json'}
BOOSTER = {'expansion', 'core', 'masters', 'draft_innovation'}
KIDS = {'masterpiece', 'eternal', 'commander', 'expansion', 'draft_innovation'}
EXTRA_KIDS = {'spm': ['mar']}   # Marvel Universe zit in de Spider-Man-boosters maar heeft geen ouderset bij Scryfall
SKIP = '\x00'   # geen sets overslaan (Marvel zit er weer in)
MAXEUR = 25000                  # de echte 1/1's (The One Ring) zitten apart in het spel
RAR = {'common': 'c', 'uncommon': 'u', 'rare': 'r', 'mythic': 'm', 'special': 's', 'bonus': 's'}


def get(url):
    for poging in range(6):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=HDR), timeout=60) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return {'data': [], 'has_more': False}
            if poging == 5:
                raise
        except Exception:
            if poging == 5:
                raise
        time.sleep(1 + poging * 3)


def cards(codes):
    q = '(' + ' or '.join('e:' + c for c in codes) + ') game:paper'
    url = f"{API}/cards/search?q={urllib.parse.quote(q)}&unique=prints&order=set"
    while url:
        j = get(url)
        yield from j.get('data', [])
        url = j.get('next_page') if j.get('has_more') else None
        time.sleep(.12)


def row(c, kid):
    pr = c.get('prices') or {}
    usd = lambda v: float(v) * .92 if v else 0
    p = float(pr.get('eur') or 0) or usd(pr.get('usd'))
    pf = float(pr.get('eur_foil') or 0) or usd(pr.get('usd_foil')) or usd(pr.get('usd_etched'))
    fin = c.get('finishes') or []
    if 'nonfoil' not in fin and pf:
        p = pf
    if not p and not pf:
        return None
    p = round(max(.02, p or pf), 2)
    pf = round(max(.02, pf or p * 1.6), 2)
    if max(p, pf) > MAXEUR:
        return None
    fe, tl, pt = c.get('frame_effects') or [], c.get('type_line') or '', c.get('promo_types') or []
    fl = ''
    if c.get('booster'): fl += 'b'
    if kid or 'showcase' in fe or 'extendedart' in fe or c.get('border_color') == 'borderless' or (c.get('full_art') and 'Basic Land' not in tl): fl += 'v'
    if 'Basic Land' in tl: fl += 'l'
    if 'Legendary' in tl: fl += 'L'
    if 'Dragon' in tl: fl += 'D'
    if 'Planeswalker' in tl: fl += 'P'
    if 'foil' not in fin and 'etched' not in fin: fl += 'n'
    if 'nonfoil' not in fin: fl += 'F'
    if 'serialized' in pt: fl += 'S'
    return [c['id'], c['name'].split(' // ')[0], p, pf, RAR.get(c.get('rarity'), 'c'), fl, c.get('collector_number', '')]


def main(out):
    today = datetime.date.today().isoformat()
    allsets = get(API + '/sets')['data']
    by = {s['code']: s for s in allsets}
    kids = {}
    for s in allsets:
        p = s.get('parent_set_code')
        if p and s['set_type'] in KIDS and not s.get('digital'):
            kids.setdefault(p, []).append(s['code'])
    for p, ks in EXTRA_KIDS.items():
        kids.setdefault(p, []).extend(ks)
    main_sets = [s for s in allsets if s['set_type'] in BOOSTER and not s.get('digital') and s.get('released_at', '9') <= today and SKIP not in s['name']
                 and not (s.get('parent_set_code') and by.get(s['parent_set_code'], {}).get('set_type') in BOOSTER)]
    main_sets.sort(key=lambda s: s['released_at'])
    sets, rows, nser = [], [], 0
    for k, s in enumerate(main_sets):
        code, ks = s['code'], kids.get(s['code'], [])
        got = []
        for c in cards([code] + ks):
            if c.get('digital') or c.get('oversized') or c.get('layout') in ('token', 'art_series', 'emblem', 'double_faced_token'):
                continue
            kid = c['set'] != code
            ser = 'serialized' in (c.get('promo_types') or [])
            if c.get('promo') and not ser:
                continue
            forced = c['set'] in {k for v in EXTRA_KIDS.values() for k in v}   # bonusset die echt in de packs zit, ook al zegt Scryfall het niet
            if kid and not (c.get('booster') or ser or forced):   # uit Commander-decks e.d. alleen wat echt in boosters zit
                continue
            if kid and by.get(c['set'], {}).get('set_type') == 'commander' and not ser:
                continue
            r = row(c, kid)
            if r:
                got.append(r)
                nser += 'S' in r[5]
        if not got:
            continue
        if not any('b' in r[5] for r in got):   # nieuwe sets: Scryfall heeft nog niet aangeduid wat in boosters zit
            for r in got:
                if 'v' not in r[5] or not ks:
                    r[5] = 'b' + r[5]
        coll = s['released_at'] >= '2019-10-04' and s['set_type'] != 'core' or code in ('m20', 'm21')
        coll = coll and (sum(1 for r in got if 'v' in r[5] and 'l' not in r[5]) >= 25 or code == 'm20')   # zonder varianten geen echte collector booster
        sets.append({'id': code, 'name': s['name'], 'date': s['released_at'], 'type': s['set_type'], 'coll': int(coll), 'n': len(got)})
        rows.append(got)
        print(f"{k + 1}/{len(main_sets)} {code} {len(got)}", file=sys.stderr)
    # Marvel en Lord of the Rings zijn aparte spellen in Packkist: die sets krijgen een eigen bestand naast magic.json
    here = os.path.dirname(os.path.abspath(out)); apart = {'marvel.json': r'Marvel', 'lotr.json': r'Lord of the Rings|Hobbit|Middle-earth'}
    groups = {f: [k for k, x in enumerate(sets) if re.search(rx, x['name'])] for f, rx in apart.items()}
    rest = [k for k in range(len(sets)) if not any(k in g for g in groups.values())]
    for path, keep in [(out, rest)] + [(os.path.join(here, f), g) for f, g in groups.items()]:
        data = {'t': int(time.time()), 'src': 'Scryfall (Cardmarket-trendprijs)', 'sets': [sets[k] for k in keep], 'cards': [rows[k] for k in keep]}
        with open(path, 'w') as f:
            json.dump(data, f, separators=(',', ':'), ensure_ascii=False)
    print(f'{len(sets)} sets, {sum(len(r) for r in rows)} kaarten, {nser} genummerd', file=sys.stderr)


if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else 'magic.json')

#!/usr/bin/env python3
"""Generuje Znacky.xml – predvoľby JOSM pre značky (brand) bežné na Slovensku.

Zdroj dát:
  1. OSM (Overpass) – ktoré značky sa na Slovensku reálne vyskytujú a ako často:
       [out:csv(::type,::id,shop,amenity,brand,"brand:wikidata",name,operator;true;"\t")][timeout:300];
       area["ISO3166-1"="SK"][admin_level=2]->.a; nwr(area.a)[brand]; out tags;
     (stĺpce ::type,::id,shop,amenity,office,brand,"brand:wikidata",name,operator,"operator:wikidata";
      dotaz (nwr[brand]; nwr["brand:wikidata"];))
     -> sk_brands.tsv  (napr. curl --data-urlencode data@q.ql https://overpass.freemap.sk/api/interpreter)
     Pre MANUAL značky bez brand tagu aj pomenované POI:
       [out:csv(::type,::id,name,shop,amenity,office,tourism,leisure,craft,healthcare,brand,"brand:wikidata",operator,
                "operator:wikidata";true;"\t")];
       (nwr(area.a)[name][shop]; nwr(area.a)[name][amenity]; nwr(area.a)[name][office]; ...); out tags;
     -> sk_names.tsv  (::type a ::id sú povinné – objekt býva v oboch exportoch, zlučuje sa podľa nich)
  2. name-suggestion-index – kanonické tagy značky:
       https://cdn.jsdelivr.net/npm/name-suggestion-index@latest/dist/json/nsi.json
       (pozor: staré dist/nsi.json je zamrznuté na verzii 6.0 z 2025)
  3. Wikidata – brand:wikipedia (sitelink skwiki, inak cswiki/enwiki).

Použitie: gen_znacky.py sk_brands.tsv nsi.json sk_names.tsv > Znacky.xml
"""
import collections, csv, json, sys, unicodedata, urllib.error, urllib.parse, urllib.request, zipfile
from datetime import date
from xml.sax.saxutils import quoteattr

MIN_COUNT = 12          # min. počet výskytov v SK
MIN_COUNT_MONEY = 5     # pre banky, bankomaty a poštu
SKIP = {'amenity/parcel_locker', 'amenity/bicycle_rental', 'amenity/charging_station',
        'amenity/parking', 'amenity/vending_machine', 'shop/car'}
EXTRA = [('amenity/post_office', 'Q1191849', 'operator:wikidata')]  # bez brand v NSI
# Značky, ktoré automatika nezachytí (málo brand:wikidata v OSM, chýbajú v NSI, alebo nemajú brand tag).
# Tagy sa odvodia z NSI (podľa Q z OSM), inak z najčastejších hodnôt v OSM (podľa name).
MANUAL = ['Koruna', 'Sintra', 'DELIA', 'Sama', 'Kraj', 'malina', 'BALA', 'Nitrazdroj', 'Vijofel', 'Duke', 'Dobrota',
          'Domäsko', 'Jadranská zmrzlina', 'Caffé Trieste', 'Fajn shop café', 'Stop Cafe', 'Delikateso', 'Klas', 'Tchibo',
          'Mäsiarstvo u Býka', 'Tempo',
          'VOMS', 'TAM Autohof', 'OMV Top Wash', 'Penový raj', 'Fajn car wash', 'Orlen express',
          'Tipos', 'GECO', 'M+M Tabak', 'Fokus očná optika', 'Novooptik', 'IMOOPTIK', 'Kinekus', 'Mountfield',
          'Auto Kelly', 'Mikona', 'Flamengo', 'Daffer', 'Euronics', 'Möbelix', 'Decodom', 'PreSpánok', 'Erotic City',
          'Humana', 'House', 'C&A', 'Ozeta', 'Adam', 'Slovenka', 'Decathlon', 'DATES MOBILE', 'Smartshop',
          'Dobrá záložňa', 'Klier', 'Víno Levice', 'Tevos', 'Cinemax', 'ZSSK', 'Metro', 'AAA Auto', 'Admiral',
          'Penta Bank', 'Kvakomat Bitcoin ATM', 'Bitcoinmat.sk',
          'Allianz', 'Uniqa', 'Kooperativa', 'Generali', 'Všeobecná zdravotná poisťovňa', 'Sociálna poisťovňa',
          'Dôvera', 'Wüstenrot', 'Komunálna poisťovňa', 'Union', 'ČSOB poisťovňa']
OVERRIDES = {'Kvakomat Bitcoin ATM': {'brand': 'Kvakomat', 'currency:XBT': 'yes'},
             'Bitcoinmat.sk': {'currency:XBT': 'yes'}}
ALIASES = {'Fokus očná optika': ['Fokus'], 'Koruna': ['Potraviny Koruna'], 'Kvakomat Bitcoin ATM': ['Kvakomat']}

# kategória -> (skupina, sk názov typu, en názov typu, ikona)
CATS = {
 'shop/supermarket': ('Potraviny', 'supermarket', 'Supermarket', 'shop/supermarket'),
 'shop/convenience': ('Potraviny', 'potraviny', 'Convenience store', 'shop/convenience'),
 'shop/bakery': ('Potraviny', 'pekáreň', 'Bakery', 'shop/groceries/bakery'),
 'shop/alcohol': ('Potraviny', 'alkohol', 'Liquor store', 'shop/alcohol'),
 'shop/deli': ('Potraviny', 'lahôdky', 'Deli', 'shop/groceries/deli'),
 'shop/butcher': ('Potraviny', 'mäsiarstvo', 'Butcher', 'shop/groceries/butcher'),
 'shop/coffee': ('Potraviny', 'káva', 'Coffee', 'shop/groceries/coffee'),
 'shop/wine': ('Potraviny', 'víno', 'Wine', 'shop/wine'),
 'shop/gift': ('Potraviny', 'darčeky', 'Gift', 'shop/present'),
 'amenity/bank': ('Banky a bankomaty', 'banka', 'Bank', 'money/bank'),
 'amenity/atm': ('Banky a bankomaty', 'bankomat', 'ATM', 'money/atm'),
 'amenity/money_transfer': ('Banky a bankomaty', 'prevod peňazí', 'Money transfer', 'money/money_transfer'),
 'amenity/post_office': ('Banky a bankomaty', 'pošta', 'Post office', 'service/post_office'),
 'amenity/pharmacy': ('Lekárne', 'lekáreň', 'Pharmacy', 'health/pharmacy'),
 'amenity/fuel': ('Čerpacie stanice', 'čerpacia stanica', 'Fuel', 'vehicle/fuel'),
 'amenity/car_wash': ('Čerpacie stanice', 'autoumyváreň', 'Car wash', 'vehicle/car_wash'),
 'shop/chemist': ('Drogérie a kozmetika', 'drogéria', 'Chemist', 'shop/chemist'),
 'shop/perfumery': ('Drogérie a kozmetika', 'parfuméria', 'Perfumery', 'shop/perfumery'),
 'shop/cosmetics': ('Drogérie a kozmetika', 'kozmetika', 'Cosmetics', 'shop/cosmetics'),
 'shop/clothes': ('Oblečenie a obuv', 'oblečenie', 'Clothes', 'shop/clothes'),
 'shop/shoes': ('Oblečenie a obuv', 'obuv', 'Shoes', 'shop/shoes'),
 'shop/bag': ('Oblečenie a obuv', 'tašky', 'Bags', 'shop/bag'),
 'shop/electronics': ('Elektro a telefóny', 'elektro', 'Electronics', 'shop/electronics'),
 'shop/electrical': ('Elektro a telefóny', 'elektroinštalačný materiál', 'Electrical', 'craft/electrician'),
 'shop/mobile_phone': ('Elektro a telefóny', 'mobily', 'Mobile phones', 'shop/mobile_phone'),
 'shop/telecommunication': ('Elektro a telefóny', 'telekomunikácie', 'Telecommunication', 'office/telecommunication'),
 'amenity/fast_food': ('Rýchle občerstvenie a kaviarne', 'rýchle občerstvenie', 'Fast food', 'food/fast_food'),
 'amenity/cafe': ('Rýchle občerstvenie a kaviarne', 'kaviareň', 'Cafe', 'food/cafe'),
 'amenity/ice_cream': ('Rýchle občerstvenie a kaviarne', 'zmrzlina', 'Ice cream', 'food/ice_cream'),
 'office/insurance': ('Poisťovne', 'poisťovňa', 'Insurance', 'money/bank'),
 'shop/car_parts': ('Auto', 'autodiely', 'Car parts', 'vehicle/car_parts'),
 'shop/car_repair': ('Auto', 'autoservis', 'Car repair', 'vehicle/car_repair'),
 'shop/car': ('Auto', 'autobazár/predajca', 'Car dealer', 'shop/vehicle'),
}
OTHER = {  # Ostatné obchody
 'shop/toys': ('hračky', 'Toys', 'shop/toys'), 'shop/pet': ('chovateľské potreby', 'Pet', 'shop/pet'),
 'shop/books': ('knihy', 'Books', 'shop/book'), 'shop/stationery': ('papiernictvo', 'Stationery', 'shop/stationery'),
 'shop/sports': ('šport', 'Sports', 'sport/sports_centre'), 'shop/furniture': ('nábytok', 'Furniture', 'shop/furniture'),
 'shop/houseware': ('domáce potreby', 'Houseware', 'shop/houseware'),
 'shop/doityourself': ('hobbymarket', 'DIY', 'shop/diy_store'),
 'shop/variety_store': ('zmiešaný tovar', 'Variety store', 'shop/variety_store'),
 'shop/florist': ('kvetinárstvo', 'Florist', 'shop/florist'), 'shop/newsagent': ('trafika', 'Newsagent', 'shop/news'),
 'shop/tobacco': ('tabak', 'Tobacco', 'shop/tobacco'), 'shop/kiosk': ('stánok', 'Kiosk', 'shop/kiosk'),
 'shop/pawnbroker': ('záložňa', 'Pawnbroker', 'shop/pawnbroker'), 'shop/copyshop': ('kopírovanie', 'Copyshop', 'shop/copyshop'),
 'shop/travel_agency': ('cestovná kancelária', 'Travel agency', 'shop/travel_agency'),
 'shop/optician': ('optika', 'Optician', 'shop/optician'), 'shop/bookmaker': ('stávková kancelária', 'Bookmaker', 'leisure/gambling'),
 'shop/nutrition_supplements': ('výživové doplnky', 'Nutrition supplements', 'food/diet'),
 'shop/garden_centre': ('záhradné centrum', 'Garden centre', 'shop/garden_centre'),
 'shop/groundskeeping': ('záhradná technika', 'Groundskeeping', 'shop/garden_centre'),
 'shop/bed': ('postele a matrace', 'Bed', 'shop/bed'), 'shop/erotic': ('erotika', 'Erotic', 'shop/erotic'),
 'shop/hairdresser': ('kaderníctvo', 'Hairdresser', 'shop/hairdresser'),
 'shop/lottery': ('lotéria', 'Lottery', 'shop/lottery'), 'shop/ticket': ('predaj lístkov', 'Tickets', 'shop/ticket'),
 'shop/wholesale': ('veľkoobchod', 'Wholesale', 'shop/wholesale'),
 'amenity/cinema': ('kino', 'Cinema', 'leisure/cinema'),
 'amenity/casino': ('kasíno', 'Casino', 'leisure/gambling'),
 'leisure/adult_gaming_centre': ('herňa', 'Gaming centre', 'leisure/gambling'),
}
for k, (sk, en, ic) in OTHER.items():
    CATS[k] = ('Ostatné obchody', sk, en, ic)
GROUP_ICON = {'Potraviny': 'shop/supermarket', 'Banky a bankomaty': 'money/bank', 'Lekárne': 'health/pharmacy',
              'Čerpacie stanice': 'vehicle/fuel', 'Drogérie a kozmetika': 'shop/chemist', 'Oblečenie a obuv': 'shop/clothes',
              'Elektro a telefóny': 'shop/electronics', 'Rýchle občerstvenie a kaviarne': 'food/fast_food',
              'Poisťovne': 'money/bank', 'Auto': 'vehicle/car_parts', 'Ostatné obchody': 'shop/variety_store'}
GROUP_EN = {'Potraviny': 'Food', 'Banky a bankomaty': 'Banks and ATMs', 'Lekárne': 'Pharmacies',
            'Čerpacie stanice': 'Fuel stations', 'Drogérie a kozmetika': 'Chemists and cosmetics',
            'Oblečenie a obuv': 'Clothes and shoes', 'Elektro a telefóny': 'Electronics and phones',
            'Rýchle občerstvenie a kaviarne': 'Fast food and cafes', 'Poisťovne': 'Insurance', 'Auto': 'Cars',
            'Ostatné obchody': 'Other shops'}
# Dohodnutý zápis „na objednávku“ (komentár v opening_hours, dvojjazyčne) – v SK dátach najčastejší variant.
APPT = '"na objednávku/on appointment"'
OPENING_HOURS = [(f'Mo-Fr {APPT}', 'Po–Pi na objednávku'), (f'Mo-Sa {APPT}', 'Po–So na objednávku'),
                 (f'Mo-Su {APPT}', 'Po–Ne na objednávku'), (APPT, 'na objednávku (dni neurčené)'),
                 (f'Mo-Fr {APPT}; Sa-Su,PH off', 'Po–Pi na objednávku, víkend a sviatky zatvorené')]
MONEY = {'amenity/bank', 'amenity/atm', 'amenity/post_office'}
TAG_ORDER = ['brand', 'brand:wikidata', 'brand:wikipedia', 'name', 'short_name', 'official_name', 'alt_name',
             'operator', 'operator:wikidata', 'operator:type', 'network', 'network:wikidata']

def sortkey(s):
    return ''.join(c for c in unicodedata.normalize('NFD', s.casefold()) if not unicodedata.combining(c))

def jar_icons():
    for p in ('/usr/share/java/josm/josm.jar', '/usr/share/josm/josm.jar'):
        try:
            return {n[len('images/'):] for n in zipfile.ZipFile(p).namelist() if n.startswith('images/presets/')}
        except OSError:
            pass
    return None

def icon(name, icons):
    for ext in ('.svg', '.png'):
        if icons is None or f'presets/{name}{ext}' in icons:
            return f'presets/{name}{ext}'
    return 'presets/shop/variety_store.svg'

def in_sk(it):
    ls = it['locationSet']
    inc, exc = ls.get('include', []), ls.get('exclude', [])
    if any(str(x).lower() == 'sk' or str(x).lower().startswith('sk-') for x in exc):
        return False
    return any(str(x).lower() in ('sk', '001', '150', 'eu') or str(x).lower().startswith('sk-') for x in inc)

WIKI_PREF = ['skwiki', 'cswiki', 'enwiki', 'dewiki', 'huwiki', 'plwiki']


def wikipedia(qids, cache_path):
    """brand:wikipedia zo sitelinkov Wikidata (sk, cs, en, de, hu, pl, inak ľubovoľná);
    výsledky sa cachujú (Wikidata rýchlo vracia 429)."""
    import os, time
    res = json.load(open(cache_path)) if os.path.exists(cache_path) else {}
    todo = sorted(q for q in qids if q not in res or res[q] == '')
    for i in range(0, len(todo), 50):
        q = urllib.parse.urlencode({'action': 'wbgetentities', 'ids': '|'.join(todo[i:i+50]), 'props': 'sitelinks',
                                    'format': 'json', 'maxlag': 5})
        req = urllib.request.Request('https://www.wikidata.org/w/api.php?' + q, headers={'User-Agent': 'josm-preset-generator/1.0'})
        for attempt in range(6):
            try:
                data = json.load(urllib.request.urlopen(req, timeout=60))
                break
            except urllib.error.HTTPError as e:
                if e.code != 429 or attempt == 5:
                    raise
                time.sleep(int(e.headers.get('Retry-After') or 0) or 10 * (attempt + 1))
        for qid, e in data.get('entities', {}).items():
            sl = e.get('sitelinks', {})
            wikis = [k for k in sl if k.endswith('wiki') and k not in ('commonswiki', 'specieswiki', 'metawiki', 'wikidatawiki')]
            pref = [w for w in WIKI_PREF if w in sl] + sorted(wikis)
            res[qid] = f"{pref[0][:-4].replace('_', '-')}:{sl[pref[0]]['title']}" if pref else ''
        json.dump(res, open(cache_path, 'w'), ensure_ascii=False, indent=0, sort_keys=True)
        time.sleep(1)
    return {q: v for q, v in res.items() if v}

def catof(x):
    for k in ('shop', 'amenity', 'office', 'leisure'):
        if x.get(k):
            return f'{k}/{x[k]}'

def most(counter):
    return counter.most_common(1)[0][0] if counter else ''

def main(tsv, nsi_path, names_tsv):
    nsi_all = json.load(open(nsi_path))
    nsi, nsi_ver = nsi_all['nsi'], nsi_all.get('_meta', {}).get('version', '?')
    print(f'NSI {nsi_ver}', file=sys.stderr)
    rows = list(csv.DictReader(open(tsv), delimiter='\t'))
    cnt = collections.Counter()
    for x in rows:
        cat = catof(x)
        if x['brand:wikidata'] and cat in CATS and cat not in SKIP:
            for qq in x['brand:wikidata'].split(';'):
                cnt[(cat, qq, sortkey(x['brand']))] += 1
    by_cat, by_q = collections.defaultdict(list), collections.defaultdict(list)
    for path, v in nsi.items():
        kind, _, cat = path.partition('/')
        if kind not in ('brands', 'operators'):
            continue
        for it in v['items']:
            wk = 'brand:wikidata' if kind == 'brands' else 'operator:wikidata'
            if it['tags'].get(wk) and in_sk(it):
                it['_cat'] = cat
                by_cat[(cat, it['tags'][wk])].append(it)
                if kind == 'brands' and cat in CATS:
                    by_q[it['tags'][wk]].append(it)

    def find(cat, q, brand):
        """NSI položka: presná kategória+Q (+zhoda brand), inak rovnaké Q a brand v inej kategórii."""
        its = by_cat.get((cat, q), [])
        same = [i for i in its if sortkey(i['tags'].get('brand', i['tags'].get('operator', ''))) == brand]
        if same or (its and not any(sortkey(i['tags'].get('brand', '')) == brand for i in by_q.get(q, []))):
            return (same or its)[0]
        alt = [i for i in by_q.get(q, []) if sortkey(i['tags'].get('brand', '')) == brand]
        return alt[0] if alt else None

    sel = collections.OrderedDict()   # id -> [cat, count, item]
    def add(cat, n, it):
        if it['id'] in sel:
            sel[it['id']][1] += n
        else:
            sel[it['id']] = [cat, n, it]

    keys = list(cnt.items()) + [((c, q, sortkey('Slovenská pošta')), 999) for c, q, _ in EXTRA]
    for (cat, q, brand), n in keys:
        it = find(cat, q, brand)
        if it:
            add(it['_cat'], n, it)
    for k in [k for k, (cat, n, _) in sel.items() if n < (MIN_COUNT_MONEY if cat in MONEY else MIN_COUNT)]:
        del sel[k]

    # MANUAL: podľa name (aj z OSM bez brand tagu)
    agg = collections.defaultdict(lambda: collections.defaultdict(collections.Counter))
    want = {sortkey(a): m for m in MANUAL for a in [m] + ALIASES.get(m, [])}
    names_rows = list(csv.DictReader(open(names_tsv), delimiter='\t'))
    if names_rows and not ('::type' in names_rows[0] and '::id' in names_rows[0]):
        sys.exit(f'{names_tsv}: chýbajú stĺpce ::type a ::id (pozri dotaz v hlavičke skriptu)')
    seen_obj = set()   # pomenovaný obchod s brand je v oboch exportoch → započítať raz
    for src in (rows, names_rows):
        for x in src:
            oid = (x['::type'], x['::id'])
            if oid in seen_obj:
                continue
            seen_obj.add(oid)
            m = want.get(sortkey(x.get('name') or '')) or want.get(sortkey(x.get('brand') or ''))
            cat = catof(x)
            if not m or not cat or (cat not in CATS):
                continue
            if x.get('brand') and sortkey(x['brand']) not in {sortkey(a) for a in [m] + ALIASES.get(m, [])} \
                    and sortkey(x.get('name') or '') != sortkey(x['brand']) and want.get(sortkey(x['brand'])) != m:
                continue
            a = agg[m]
            a['cat'][cat] += 1
            for k in ('name', 'brand', 'operator'):
                if x.get(k):
                    a[k][x[k]] += 1
            # Wikidata ID evidovať v páre s menom, aby sa nespojilo meno jednej firmy s ID inej
            if x.get('brand:wikidata'):
                a['brand_q'][(sortkey(x.get('brand') or m), x['brand:wikidata'])] += 1
            if x.get('operator') and x.get('operator:wikidata'):
                a['operator_q'][(x['operator'], x['operator:wikidata'])] += 1
    have = {sortkey(it['tags'].get('brand', '')) for _, _, it in sel.values()}
    for m in MANUAL:
        a = agg.get(m)
        if not a:
            print(f'MANUAL {m}: v OSM nenájdené', file=sys.stderr)
            continue
        cat = most(a['cat'])
        brand = most(a['brand']) or m
        q = most(collections.Counter({w: c for (b, w), c in a['brand_q'].items() if b == sortkey(brand)}))
        it = find(cat, q, sortkey(brand)) if q else None
        if it and sortkey(it['tags'].get('brand', '')) != sortkey(brand):
            it = None   # napr. Penta Bank má Q Privatbanky, NSI ešte nemá nový názov
        if it:
            if it['id'] not in sel:
                add(it['_cat'], sum(a['cat'].values()), it)
            continue
        if sortkey(brand) in have:
            continue
        key, val = cat.split('/')
        tags = {key: val, 'brand': brand, 'name': most(a['name']) or brand}
        if q:
            tags['brand:wikidata'] = q
        if a['operator'] and a['operator'].most_common(1)[0][1] * 2 >= sum(a['cat'].values()):
            op = most(a['operator'])
            tags['operator'] = op
            oq = most(collections.Counter({w: c for (o, w), c in a['operator_q'].items() if o == op}))
            if oq:
                tags['operator:wikidata'] = oq
        tags.update(OVERRIDES.get(m, {}))
        add(cat, sum(a['cat'].values()), {'id': 'osm:' + sortkey(brand), 'displayName': m, 'tags': tags})

    uniq = [tuple(v) for v in sel.values()]
    import os
    wp = wikipedia({it['tags']['brand:wikidata'] for _, _, it in uniq if 'brand:wikidata' in it['tags']},
                   os.path.join(os.path.dirname(os.path.abspath(tsv)), 'wikipedia_cache.json'))
    icons = jar_icons()
    groups = collections.defaultdict(list)
    for cat, n, it in uniq:
        groups[CATS[cat][0]].append((cat, n, it))
    out = []
    w = out.append
    w('<?xml version="1.0" encoding="UTF-8"?>')
    w('<presets xmlns="http://josm.openstreetmap.de/tagging-preset-1.0" author="Freemap Slovakia" '
      f'version="0.1_{date.today().isoformat()}" baselanguage="sk"')
    w('\tshortdescription="Brands in Slovakia" description="Common brands in Slovakia (shops, banks, ATMs, fuel…); '
      'tags from name-suggestion-index"')
    w('\tsk.shortdescription="Značky na Slovensku" sk.description="Bežné značky na Slovensku (obchody, banky, bankomaty, '
      'čerpacie stanice…); tagy podľa name-suggestion-index">')
    w(f'<!-- Vygenerované skriptom tools/gen_znacky.py (NSI {nsi_ver}), ručne needitovať. -->')
    w('\t<chunk id="opening_hours">')
    w('\t\t<combo key="opening_hours" text="Opening Hours" sk.text="Otváracie hodiny" editable="true" '
      'values_sort="false" values_searchable="true">')
    for v, d in OPENING_HOURS:
        w(f'\t\t\t<list_entry value={quoteattr(v)} sk.display_value={quoteattr(d)}/>')
    w('\t\t</combo>')
    w('\t</chunk>')
    w('\t<group name="Značky" en.name="Brands" icon="presets/shop/supermarket.svg">')
    for g in GROUP_ICON:
        if g not in groups:
            continue
        w(f'\t\t<group name={quoteattr(g)} en.name={quoteattr(GROUP_EN[g])} icon={quoteattr(icon(GROUP_ICON[g], icons))}>')
        items = groups[g]
        names = collections.Counter(it['displayName'] for _, _, it in items)
        for cat, n, it in sorted(items, key=lambda x: (sortkey(x[2]['displayName']), x[0])):
            _, sktype, entype, ic = CATS[cat]
            key, val = cat.split('/')
            t = dict(it['tags'])
            if t.get('brand:wikidata') in wp:
                t['brand:wikipedia'] = wp[t['brand:wikidata']]
            if t.get('second_hand') == 'only':
                sktype = f'{sktype} – second hand'
                ic = 'shop/second_hand'
            disp = it['displayName']
            nm = f'{disp} ({sktype})' if names[disp] > 1 or len(set(CATS[c][1] for c, _, _ in items)) > 1 else disp
            typ = 'node' if cat == 'amenity/atm' else 'node,closedway,multipolygon'
            w(f'\t\t\t<item name={quoteattr(nm)} icon={quoteattr(icon(ic, icons))} type="{typ}" preset_name_label="true">')
            src = 'OSM (nie je v NSI)' if it['id'].startswith('osm:') else f'NSI {it["id"]}'
            w(f'\t\t\t\t<!-- výskyt v SK: {n if n < 999 else "?"}; {src} -->')
            w(f'\t\t\t\t<key key="{key}" value={quoteattr(val)}/>')
            idk = next((k for k in ('brand:wikidata', 'operator:wikidata', 'brand') if k in t), None)
            rest = [k for k in t if k != key]
            rest.sort(key=lambda k: (TAG_ORDER.index(k) if k in TAG_ORDER else 99, k))
            for k in rest:
                m = '' if k == idk else ' match="keyvalue"' if k == 'brand' else ' match="none"'
                w(f'\t\t\t\t<key key={quoteattr(k)} value={quoteattr(t[k])}{m}/>')
            if cat != 'amenity/atm':
                w('\t\t\t\t<text key="branch" text="Branch" sk.text="Pobočka"/>')
                w('\t\t\t\t<reference ref="opening_hours"/>')
            if cat == 'amenity/bank':
                w('\t\t\t\t<check key="atm" text="ATM" sk.text="Bankomat"/>')
            if cat == 'amenity/atm':
                w('\t\t\t\t<check key="cash_in" text="Cash deposit" sk.text="Vklad hotovosti"/>')
            w('\t\t\t</item>')
        w('\t\t</group>')
    w('\t</group>')
    w('</presets>')
    print('\n'.join(out))
    print(f'{sum(len(v) for v in groups.values())} položiek', file=sys.stderr)

if __name__ == '__main__':
    main(*sys.argv[1:4])

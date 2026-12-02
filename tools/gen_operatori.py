#!/usr/bin/env python3
"""Overí hodnoty tagu operator zo slovenských dát OSM voči Registru právnických osôb (RPO, ŠÚ SR)
a vygeneruje:
  Prevadzkovatelia.xml               – predvoľba so zoznamom overených obchodných mien; JOSM z predvolieb
                                       berie hodnoty pre automatické dopĺňanie, takže pri písaní operator
                                       ponúkne mená, ktoré v registri naozaj sú
  prevadzkovatelia.validator.mapcss  – pravidlá validátora: premenovaná / zaniknutá firma, odlišný zápis
  report (stderr)                    – súhrn vrátane hodnôt, ktoré sa v RPO nenašli

Overujú sa len hodnoty, ktoré vyzerajú ako obchodné meno právnickej osoby (s.r.o., a.s., družstvo, …).
Mená fyzických osôb (živnostníkov) sa do výstupu nedávajú.

Vstup – všetky hodnoty operator v SK (jeden riadok = jeden objekt):
    [out:csv(operator;false;"\\t")][timeout:400];
    area["ISO3166-1"="SK"][admin_level=2]->.a; nwr(area.a)[operator]; out tags;
  napr. curl --data-urlencode data@q.ql https://overpass.freemap.sk/api/interpreter > sk_operators.tsv

Použitie: gen_operatori.py sk_operators.tsv [rpo_cache.json]
Zdroj údajov: Register právnických osôb, Štatistický úrad SR, licencia CC BY 4.0.
"""
import collections, json, os, re, sys, time, unicodedata, urllib.error, urllib.parse, urllib.request
from datetime import date
from xml.sax.saxutils import quoteattr

API = 'https://api.statistics.sk/rpo/v1/search?'
UA = {'User-Agent': 'josm-preset-generator/1.0'}
MIN_COUNT_AC = 1   # min. počet objektov v OSM, aby sa meno dostalo do dopĺňania

FORMS = [r's\.? ?r\.? ?o\.?', r'spol\.? s ?r\.? ?o\.?', r'a\.? ?s\.?', r'k\.? ?s\.?', r'v\.? ?o\.? ?s\.?',
         r's\.? ?p\.?', r'statny podnik', r'n\.? ?o\.?', r'o\.? ?z\.?', r'n\.? ?f\.?', r'j\.? ?s\.? ?a\.?',
         r'(spotrebne |vyrobne |bytove |polnohospodarske )?druzstvo', r'sd', r'p\.? ?d\.?', r'akciova spolocnost',
         r'spolocnost s rucenim obmedzenym', r'neziskova organizacia', r'obcianske zdruzenie', r'nadacia',
         r'prispevkova organizacia', r'rozpoctova organizacia', r'urbarske spolocenstvo', r'pozemkove spolocenstvo',
         r'spolocenstvo vlastnikov( bytov)?']
FORM_RE = re.compile(r'(^|[\s,.(-])(' + '|'.join(FORMS) + r')(?=$|[\s,;)])')


def strip_acc(s):
    return ''.join(c for c in unicodedata.normalize('NFD', s) if not unicodedata.combining(c))


def norm(s):
    """Porovnávací kľúč: bez diakritiky, veľkosti písmen, medzier a interpunkcie."""
    return re.sub(r'[\W_]+', '', strip_acc(s).casefold())


def looks_legal(v):
    return bool(FORM_RE.search(strip_acc(v).casefold()))


def core(v):
    """Názov bez právnej formy (kdekoľvek v reťazci) – na vyhľadávanie v RPO."""
    v = unicodedata.normalize('NFC', v)
    s = strip_acc(v).casefold()          # rovnaká dĺžka ako v (NFC → bez diakritiky)
    out, pos = [], 0
    for m in FORM_RE.finditer(s):
        out.append(v[pos:m.start(2)])
        pos = m.end(2)
    out.append(v[pos:])
    return re.sub(r'\s+', ' ', re.sub(r'^[\s,.-]+|[\s,.-]+$', '', ''.join(out))).strip(' ,.-')


class RPO:
    def __init__(self, path):
        self.path = path
        self.cache = json.load(open(path)) if os.path.exists(path) else {}
        self.dirty = 0
        self.failed = []

    def search(self, name):
        if name in self.cache:
            return self.cache[name]
        q = urllib.parse.urlencode({'fullName': name})
        d = None
        for attempt in range(3):
            try:
                d = json.load(urllib.request.urlopen(urllib.request.Request(API + q, headers=UA), timeout=30))
                break
            except urllib.error.HTTPError as e:
                if e.code == 400:
                    d = {}
                    break
                if e.code not in (429, 500, 502, 503, 504):
                    raise
                time.sleep(int(e.headers.get('Retry-After') or 0) or 5 * (attempt + 1))
            except (urllib.error.URLError, TimeoutError, OSError):
                time.sleep(5 * (attempt + 1))
        if d is None:   # RPO neodpovedá (napr. príliš všeobecný dotaz) – preskočiť, necachovať
            print(f'RPO timeout: {name!r}', file=sys.stderr)
            self.failed.append(name)
            return []
        res = []
        for x in d.get('results', []):
            res.append({'ico': next((i['value'] for i in x.get('identifiers', []) if not i.get('validTo')),
                                    next((i['value'] for i in x.get('identifiers', [])), '')),
                        'names': [(f['value'], f.get('validTo')) for f in x.get('fullNames', [])],
                        'terminated': x.get('termination'),
                        'register': (x.get('sourceRegister') or {}).get('value', {}).get('value')
                        if isinstance((x.get('sourceRegister') or {}).get('value'), dict)
                        else str(x.get('sourceRegister', ''))})
        self.cache[name] = res
        self.dirty += 1
        if self.dirty % 50 == 0:
            self.save()
        time.sleep(0.3)
        return res

    def save(self):
        json.dump(self.cache, open(self.path, 'w'), ensure_ascii=False)


ABBR_RE = re.compile(r'\s*(?:/\s*skr[aá]ten[aá] verzia[^/]*/?|,?\s*skratka(?: obchodn[ée]ho mena)?:?|,?\s*alebo skr[aá]tene|'
                     r',?\s*skr[aá]ten[ýy] n[aá]zov:?|,?\s*skr[aá]tene:?|,?\s*(?:alebo )?v skratke:?)\s*(.*)$', re.I)
STATUS_RE = re.compile(r'v (likvidacii|konkurze|restrukturalizacii)')


def clean(name):
    """Obchodné meno bez dodatku so skratkou (RPO ho vedie v rámci názvu)."""
    return ABBR_RE.sub('', name).strip(' ,')


def aliases(name):
    """Mená na porovnanie: celé meno, meno bez dodatku a samotná skratka."""
    out = {name, clean(name)}
    m = ABBR_RE.search(name)
    if m and m.group(1):
        out.add(m.group(1).strip(' "„“/'))
    return out


def current(ent):
    cur = [n for n, to in ent['names'] if not to]
    return clean(cur[-1] if cur else (ent['names'][-1][0] if ent['names'] else ''))


def similar(a, b):
    import difflib
    a, b = norm(core(a)), norm(core(STATUS_RE.sub('', strip_acc(b).casefold())))
    return bool(a and b) and (a in b or b in a or difflib.SequenceMatcher(None, a, b).ratio() >= 0.6)


def classify(v, rpo):
    """→ (stav, entita). stav: ok | format | renamed | renamed_other | liquidation | ambiguous | terminated | notfound"""
    k = norm(v)
    cands = rpo.search(v)
    if not any(norm(a) == k for e in cands for n, _ in e['names'] for a in aliases(n)):
        c = core(v)
        if len(norm(c)) >= 3 and c != v:
            cands = cands + rpo.search(c)
    hits = [e for e in cands if any(norm(a) == k for n, _ in e['names'] for a in aliases(n))]
    if not hits:
        # voľnejšia zhoda podľa názvu bez právnej formy – len ak je jednoznačná; použije sa iba na dopĺňanie
        kc = norm(core(v))
        loose = {e['ico']: e for e in cands if not e['terminated'] and kc and norm(core(current(e))) == kc}
        if len(loose) == 1:
            return 'format', next(iter(loose.values()))
        return 'notfound', None
    alive = [e for e in hits if not e['terminated']]
    for e in alive:
        cur = [n for n, to in e['names'] if not to]
        if any(norm(a) == k for n in cur for a in aliases(n)):
            if STATUS_RE.search(strip_acc(current(e)).casefold()):
                return 'liquidation', e
            return ('ok' if current(e) == v else 'format'), e
    if alive:
        # viac živých firiem s rovnakým historickým názvom → nevieme, ktorá je tá pravá; žiadna oprava
        if len({x['ico'] for x in alive}) > 1:
            return 'ambiguous', None
        e = alive[0]
        if STATUS_RE.search(strip_acc(current(e)).casefold()):
            return 'liquidation', e
        return ('renamed' if similar(v, current(e)) else 'renamed_other'), e
    return 'terminated', max(hits, key=lambda e: e['terminated'] or '')


def mapcss_str(s):
    return '"' + s.replace('\\', '\\\\').replace('"', '\\"') + '"'


def main(tsv, cache_path=None):
    vals = collections.Counter(l.rstrip('\n') for l in open(tsv, encoding='utf-8') if l.strip())
    rpo = RPO(cache_path or os.path.join(os.path.dirname(os.path.abspath(tsv)), 'rpo_cache.json'))
    single = collections.Counter()
    for v, n in vals.items():
        for part in re.split(r'\s*;\s*', v):
            if part and looks_legal(part):
                single[part.strip()] += n
    res = {}
    try:
        for i, (v, n) in enumerate(single.most_common()):
            res[v] = classify(v, rpo)
            if i % 100 == 0:
                print(f'{i}/{len(single)}', file=sys.stderr)
    finally:
        rpo.save()

    st = collections.Counter(s for s, _ in res.values())
    print('Stav:', dict(st), file=sys.stderr)
    if rpo.failed:
        print(f'Neoverené pre timeout RPO ({len(rpo.failed)}):', rpo.failed, file=sys.stderr)

    # --- dopĺňanie: overené aktuálne obchodné mená
    ac = {}
    for v, (s, e) in res.items():
        if s in ('ok', 'format', 'renamed') and single[v] >= MIN_COUNT_AC and 'ivnosten' not in (e['register'] or ''):
            name = current(e)
            ac[name] = ac.get(name, 0) + single[v]
    today = date.today().isoformat()
    x = ['<?xml version="1.0" encoding="UTF-8"?>',
         '<presets xmlns="http://josm.openstreetmap.de/tagging-preset-1.0" author="Freemap Slovakia" '
         f'version="0.1_{today}" baselanguage="sk"',
         '\tshortdescription="Operators (Slovak business register)" '
         'description="Operator names verified in the Slovak Register of Legal Entities; used for autocompletion. '
         'Source: Register právnických osôb, Štatistický úrad SR, CC BY 4.0"',
         '\tsk.shortdescription="Prevádzkovatelia (register)" '
         'sk.description="Obchodné mená prevádzkovateľov overené v Registri právnických osôb; slúžia na dopĺňanie '
         'tagu operator. Zdroj: Register právnických osôb, Štatistický úrad SR, CC BY 4.0">',
         '<!-- Vygenerované skriptom tools/gen_operatori.py, ručne needitovať. -->',
         '\t<group name="Značky" en.name="Brands" icon="presets/shop/supermarket.svg">',
         '\t\t<item name="Prevádzkovateľ (obchodné meno z registra)" en.name="Operator (business register)" '
         'icon="presets/misc/no_icon.svg" type="node,way,closedway,relation,multipolygon">',
         '\t\t\t<label text="Operator names verified in the Slovak business register (RPO)" '
         'sk.text="Obchodné mená overené v Registri právnických osôb (ŠÚ SR, CC BY 4.0)"/>',
         '\t\t\t<combo key="operator" text="Operator" sk.text="Prevádzkovateľ" editable="true" '
         'values_searchable="true" values_sort="false">']
    for name in sorted(ac, key=lambda s: norm(s)):
        x.append(f'\t\t\t\t<list_entry value={quoteattr(name)}/>')
    x += ['\t\t\t</combo>', '\t\t</item>', '\t</group>', '</presets>']
    open('Prevadzkovatelia.xml', 'w').write('\n'.join(x) + '\n')

    # --- validátor
    m = ['meta {', '\ttitle: "Freemap – prevádzkovatelia podľa registra";',
         f'\tversion: "0.1_{today}";',
         '\tdescription: "Kontrola tagu operator voči Registru právnických osôb (ŠÚ SR, CC BY 4.0)";',
         '\tauthor: "Freemap Slovakia";', '}', '',
         '/* Vygenerované skriptom tools/gen_operatori.py, ručne needitovať. */', '']
    for v in sorted(res, key=norm):
        s, e = res[v]
        if s in ('ok', 'format', 'notfound', 'ambiguous') or ';' in v:
            continue
        cur = current(e) if e else ''
        sel = f'*[operator={mapcss_str(v)}]'
        if s == 'renamed':
            msg = f'operator: firma (IČO {e["ico"]}) sa v registri teraz volá „{cur}“'
            m += [sel + ' {', f'\tthrowWarning: {mapcss_str(msg)};', f'\tfixAdd: {mapcss_str("operator=" + cur)};',
                  '\tgroup: "Freemap: prevádzkovateľ";', '}']
        elif s == 'terminated':
            msg = (f'operator: firma „{v}“ (IČO {e["ico"]}) podľa registra zanikla {e["terminated"]} – '
                   'overiť, kto prevádzku prevádzkuje teraz')
            m += [sel + ' {', f'\tthrowWarning: {mapcss_str(msg)};', '\tgroup: "Freemap: prevádzkovateľ";', '}']
        elif s == 'renamed_other':
            msg = (f'operator: firma (IČO {e["ico"]}) sa v registri premenovala na „{cur}“ – '
                   'prevádzkovateľ sa asi zmenil, overiť na mieste')
            m += [sel + ' {', f'\tthrowWarning: {mapcss_str(msg)};', '\tgroup: "Freemap: prevádzkovateľ";', '}']
        elif s == 'liquidation':
            msg = f'operator: firma (IČO {e["ico"]}) je podľa registra „{cur}“ – overiť, či prevádzka ešte funguje'
            m += [sel + ' {', f'\tthrowWarning: {mapcss_str(msg)};', '\tgroup: "Freemap: prevádzkovateľ";', '}']
    open('prevadzkovatelia.validator.mapcss', 'w').write('\n'.join(m) + '\n')

    for s in ('renamed', 'renamed_other', 'liquidation', 'ambiguous', 'terminated', 'notfound'):
        items = sorted(((single[v], v, e) for v, (ss, e) in res.items() if ss == s), reverse=True)
        print(f'\n== {s} ({len(items)})', file=sys.stderr)
        for n, v, e in items[:40]:
            extra = f' → {current(e)} (IČO {e["ico"]}{", zánik " + e["terminated"] if e["terminated"] else ""})' if e else ''
            print(f'{n:5} {v}{extra}', file=sys.stderr)
    print(f'\ndopĺňanie: {len(ac)} mien', file=sys.stderr)


if __name__ == '__main__':
    main(*sys.argv[1:3])

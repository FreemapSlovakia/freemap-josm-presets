#!/usr/bin/env python3
"""Vygeneruje freemap.validator.mapcss: kontroly značiek (zo Znacky.xml) a slovenské kontroly tagov.

Použitie: gen_znacky_validator.py [Znacky.xml] > freemap.validator.mapcss

Značky (všetko len na Slovensku a len ak objekt nemá inú značku, aby sa neprepísal cudzí obchod):
  A0. brand:wikidata patrí reťazcu, ale chýba brand → doplniť brand,
  A. name je presne názov reťazca, ale chýba brand / brand:wikidata → doplniť,
  B. name sa líši len veľkosťou písmen / interpunkciou → len upozornenie (bez opravy),
  C. name = značka + všeobecné slovo („Potraviny Koruna“, „Lekáreň Dr. Max“) → name = značka,
  V. ručne zadané chybné varianty (VARIANTS, napr. „First Day“ → „1. day“).
Všeobecné: dohodnutý tvar „na objednávku/on appointment“ v opening_hours, 24/7,
  telefón v tvare +421, web s http(s)://.
"""
import collections
import re
import sys
import xml.etree.ElementTree as ET
from datetime import date

NS = '{http://josm.openstreetmap.de/tagging-preset-1.0}'
SK = '[inside("SK")]'
GROUP = '\tgroup: tr("Freemap");'

# brand → regex chybných aj správnych variantov name (bez ^, $); where: podmienka na typ objektu
VARIANTS = {
    '1. day': {'re': r'1\s*\.?\s*(first\s*)?day|first\s*day', 'where': '[shop][shop!=vacant]'},
    'dm': {'re': r'dm|dm[\s-]*drog[eé]rie(\s*markt)?|drog[eé]ri[ae]\s*dm'},
}

# všeobecné slová, ktoré sa pridávajú k názvu reťazca (pravidlo C); supermarket/hypermarket zámerne nie (formát predajne)
GENERIC = r'potraviny|ve[čc]ierka|lek[áa]re[ňn]|drog[ée]ri[ae]|poi[sš][tť]ov[ňn]a|predaj[ňn]a'

# varianty komentára „na objednávku“ v opening_hours → dohodnutý tvar (osm_sk)
APPT = '"na objednávku/on appointment"'
APPT_VARIANTS = ['on appointment', 'On appointment', 'on_appointment', 'by appointment', 'By appointment',
                 'by appointment only', 'Only by an appointment', 'na objednávku', 'Na objednávku',
                 'na objednavku', 'Na objednavku', 'Len na objednávku', 'len na objednávku',
                 'na objedávku/on appointment']


def s(v):
    return '"' + v.replace('\\', '\\\\').replace('"', '\\"') + '"'


def rx_lit(body):
    """MapCSS regex literál, Unicode-insensitive"""
    return '/(?iu)^\\s*(' + body.replace('/', '\\/') + ')\\s*$/'


def brand_rx(b, loose=False):
    """medzery voliteľné („Dr.Max“ ~ „Dr. Max“); loose: aj interpunkcia voliteľná a medzera ~ pomlčka („Milk Agro“ ~ „Milk-Agro“)"""
    out = ''
    for ch in b:
        if ch == ' ':
            out += r'[\s-]*' if loose else r'\s*'
        elif ch.isalnum():
            out += ch
        elif ch in '\\^]':
            out += '\\' + ch + ('?' if loose else '')
        else:
            out += '[' + ch + ']' + (r'?\s*' if loose else '')   # JOSM MapCSS regex neprijme napr. \- \& \:
    return out


def presets(path):
    """[(cesta v menu, tagy)] pre položky so značkou"""
    out = []

    def walk(el, trail):
        for ch in el:
            if ch.tag == NS + 'group':
                walk(ch, trail + [ch.get('name')])
            elif ch.tag == NS + 'item':
                tags = {k.get('key'): k.get('value') for k in ch.iter(NS + 'key')}
                if 'brand' in tags:
                    out.append((' › '.join(trail + [ch.get('name')]), tags))
    walk(ET.parse(path).getroot(), [])
    return out


def primary(tags):
    k = next(k for k in tags if k not in ('brand', 'brand:wikidata', 'brand:wikipedia', 'name'))
    return k, tags[k]


def no_other_brand(brand_re, q):
    """varianty selektora: brand chýba / je variant a brand:wikidata chýba / je správne"""
    bs = ['[!brand]', f'[brand=~{brand_re}]']
    qs = ['[!"brand:wikidata"]'] + ([f'["brand:wikidata"={s(q)}]'] if q else [])
    return [b + w for b in bs for w in qs]


def fixes(tags, with_name=False):
    keys = (['name'] if with_name else []) + ['brand', 'brand:wikidata']
    return [f'\tfixAdd: {s(f"{k}={tags[k]}")};' for k in keys if k in tags]


def brand_rules(items):
    out = ['/* ===== Značky (vygenerované zo Znacky.xml) ===== */', '']
    # (typ, name) použité vo viacerých predvoľbách s rôznou značkou → nejednoznačné, preskočiť
    seen = collections.defaultdict(set)
    for _, t in items:
        seen[(primary(t), t.get('name', t['brand']))].add(t['brand'])
    done, done_q = set(), set()
    for path, t in items:
        b, q = t['brand'], t.get('brand:wikidata')
        name = t.get('name', b)
        k, v = primary(t)
        if (k, v, b) in done or len(seen[((k, v), name)]) > 1:
            continue
        done.add((k, v, b))
        where = f'[{k}={s(v)}]'
        brx = rx_lit(brand_rx(b))
        rules = []
        # A0: brand:wikidata potvrdzuje značku, chýba brand (raz na značku, bez ohľadu na typ a name)
        if q and q not in done_q:
            done_q.add(q)
            rules += [f'*["brand:wikidata"={s(q)}][!brand]{SK} {{',
                      f'\tthrowWarning: tr({s(f"brand:wikidata={q} ({b}), ale chýba brand (predvoľba {path})")});',
                      GROUP, f'\tfixAdd: {s("brand=" + b)};', '}', '']
        # A: správny name, chýba značka
        sel = [f'*{where}[name={s(name)}][!brand][!"brand:wikidata"]{SK}']
        if q:
            sel.append(f'*{where}[name={s(name)}][brand={s(b)}][!"brand:wikidata"]{SK}')
        rules += [',\n'.join(sel) + ' {',
                  f'\tthrowWarning: tr({s(f"„{name}“: chýba značka reťazca {b} (predvoľba {path})")});',
                  GROUP, *fixes(t), '}', '']
        # C: značka + všeobecné slovo
        nrx = rx_lit(f'({GENERIC})\\s*[-–,]?\\s*{brand_rx(name)}|{brand_rx(name)}\\s*[-–,]?\\s*({GENERIC})')
        sel = [f'*{where}[name=~{nrx}]{c}{SK}' for c in no_other_brand(brx, q)]
        rules += [',\n'.join(sel) + ' {',
                  f'\tthrowWarning: tr({s(f"name={{0}}: pre reťazec {b} stačí „{name}“ (predvoľba {path})")}, tag("name"));',
                  GROUP, *fixes(t, with_name=True), '}', '']
        # B: líši sa len veľkosťou písmen / interpunkciou – len upozornenie, bez opravy
        #    (správny tvar nie je vždy ten z predvoľby, napr. „SUPER ZOO“ vs. „Super zoo“)
        if b not in VARIANTS:
            sel = [f'*{where}[name=~{rx_lit(brand_rx(name, loose=True))}][name!={s(name)}]{c}{SK}'
                   for c in no_other_brand(rx_lit(brand_rx(b, loose=True)), q)]
            rules += [',\n'.join(sel) + ' {',
                      f'\tthrowWarning: tr({s(f"name={{0}} sa od predvoľby „{name}“ líši len písmenami alebo interpunkciou – overiť tvar (predvoľba {path})")}, tag("name"));',
                      GROUP, '}', '']
        out += [f'/* {b} [{k}={v}] {q or ""} */'] + rules
    return out


def variant_rules(items):
    out = ['/* ===== Ručne zadané chybné varianty názvov ===== */', '']
    by_brand = {}
    for path, t in items:
        by_brand.setdefault(t['brand'], (path, t))
    for b, spec in VARIANTS.items():
        if b not in by_brand:
            sys.exit(f'{b}: nie je v Znacky.xml')
        path, t = by_brand[b]
        name = t.get('name', b)
        k, v = primary(t)
        where = spec.get('where', f'[{k}={s(v)}]')
        rx = rx_lit(spec['re'])
        sel = [f'*{where}[name=~{rx}][name!={s(name)}]{c}{SK}' for c in no_other_brand(rx, t.get('brand:wikidata'))]
        out += [f'/* {b} */', ',\n'.join(sel) + ' {',
                f'\tthrowWarning: tr({s(f"name={{0}}: reťazec {b} sa volá „{name}“ (predvoľba {path})")}, tag("name"));',
                GROUP, *fixes(t, with_name=True), '}', '']
    return out


def generic_rules():
    out = ['/* ===== Všeobecné kontroly (Slovensko) ===== */', '']
    # opening_hours: dohodnutý komentár „na objednávku/on appointment“
    for var in APPT_VARIANTS:
        q = '"' + var + '"'
        out += [f'*[opening_hours*={s(q)}]{SK} {{',
                f'\tthrowWarning: tr({s(f"opening_hours: dohodnutý tvar je {APPT} (nie {q})")});', GROUP,
                f'\tfixAdd: concat("opening_hours=", replace(tag("opening_hours"), {s(q)}, {s(APPT)}));', '}', '']
    # nonstop
    out += [f'*[opening_hours=~/^(Mo-Su )?0?0:00-(24:00|23:59)$/]{SK} {{',
            '\tthrowWarning: tr("opening_hours: nonstop sa zapisuje 24/7");', GROUP,
            '\tfixAdd: "opening_hours=24/7";', '}', '']
    # telefón
    for key in ('phone', 'contact:phone', 'mobile', 'contact:mobile', 'fax', 'contact:fax'):
        k = s(key)
        out += [f'*[{k}=~/^0[1-9][0-9 \\/-]{{7,}}$/]{SK} {{',
                f'\tthrowWarning: tr("{{0}}: číslo v medzinárodnom tvare +421 …", {k});', GROUP,
                f'\tfixAdd: concat({s(key + "=+421 ")}, replace(replace(substring(tag({k}), 1), "/", " "), "-", " "));',
                '}', '',
                f'*[{k}=~/^00421[0-9 \\/-]{{9,}}$/]{SK} {{',
                f'\tthrowWarning: tr("{{0}}: namiesto 00421 sa píše +421", {k});', GROUP,
                f'\tfixAdd: concat({s(key + "=+")}, substring(tag({k}), 2));', '}', '',
                f'*[{k}=~/^421[0-9 \\/-]{{9,}}$/]{SK} {{',
                f'\tthrowWarning: tr("{{0}}: chýba + pred 421", {k});', GROUP,
                f'\tfixAdd: concat({s(key + "=+")}, tag({k}));', '}', '']
    # web bez protokolu
    for key in ('website', 'contact:website'):
        k = s(key)
        out += [f'*[{k}=~/^(www\\.)?[a-z0-9-]+(\\.[a-z0-9-]+)*\\.[a-z]{{2,}}(\\/.*)?$/]{SK} {{',
                f'\tthrowWarning: tr("{{0}}: chýba https://", {k});', GROUP,
                f'\tfixAdd: concat({s(key + "=https://")}, tag({k}));', '}', '']
    return out


def main(path='Znacky.xml'):
    items = presets(path)
    out = ['meta {', '\ttitle: "Freemap Slovakia";',
           '\tdescription: "Kontroly pre mapovanie Slovenska: značky reťazcov, otváracie hodiny, telefón, web";',
           f'\tversion: "2.0_{date.today().isoformat()}";', '\tauthor: "FreemapSlovakia";',
           '\tlink: "https://github.com/FreemapSlovakia/freemap-josm-presets";', '\tmin-josm-version: "18000";', '}', '',
           '/* Vygenerované skriptom tools/gen_znacky_validator.py, ručne needitovať. */', '']
    out += brand_rules(items) + variant_rules(items) + generic_rules()
    print('\n'.join(out))


if __name__ == '__main__':
    main(*sys.argv[1:2])

# Freemap Slovakia – predvoľby a validátor pre JOSM

Predvoľby značenia (tagging presets) a pravidlá validátora pre editor [JOSM](https://josm.openstreetmap.de/),
zamerané na mapovanie Slovenska v OpenStreetMap. Udržiava ich komunita okolo
[Freemap Slovakia](https://www.freemap.sk/).

## Aké problémy rieši

- **Ručné dohľadávanie tagov obchodných reťazcov.** Pri prevádzke ako Billa, VÚB, Dr. Max či COOP Jednota
  treba poznať `brand`, `brand:wikidata`, `brand:wikipedia` a správny typ obchodu. Predvoľby v `Znacky.xml`
  ich doplnia jedným kliknutím pre vyše 200 značiek bežných na Slovensku.
- **Nejednotné zápisy toho istého.** V dátach sa ten istý reťazec píše rôzne („Potraviny Koruna“, „Lekáreň Dr.Max“,
  „First Day“), otváracie hodiny „na objednávku“ v desiatkach podôb, telefóny bez predvoľby +421.
  Validátor také miesta nájde a väčšinou ponúkne opravu.
- **Neaktuálni alebo vymyslení prevádzkovatelia.** Hodnota `operator` sa často píše odhadom alebo ostane
  po firme, ktorá sa premenovala, zanikla či je v likvidácii. Dopĺňanie ponúka mená overené v Registri
  právnických osôb a validátor upozorní na zmeny v registri.
- **Slovenské špecifiká, ktoré v štandardných predvoľbách JOSM chýbajú.** Rýchlostné zóny podľa zákona
  o cestnej premávke (`maxspeed:type=SK:*`), triedy lesných ciest, zdroje dát používané na Slovensku
  (Ortofotomozaika SR, DMR 5.0, KaPor), balíkomaty slovenských prepravcov, parkovanie PAAS v Bratislave.

## Obsah

| Súbor | Čo obsahuje |
|---|---|
| `Presets_Freemap-preset.xml` | Základné predvoľby: balíkomaty, požičovne bicyklov, maximálna rýchlosť (zóny podľa § 59 a § 59a zák. 8/2009), lesné cesty (`tracktype`), zdroj dát (`source`), turistické a cyklotrasy |
| `PAAS.xml` | Parkovanie v systéme PAAS (Bratislava) |
| `Znacky.xml` | Obchodné reťazce, banky, lekárne, čerpacie stanice, poisťovne… s kompletnými tagmi značky; voľba otváracích hodín „na objednávku“ |
| `Prevadzkovatelia.xml` | Ponuka hodnôt pre `operator`: obchodné mená overené v registri |
| `freemap.validator.mapcss` | Validátor: názvy a značky reťazcov, otváracie hodiny, telefón, web |
| `prevadzkovatelia.validator.mapcss` | Validátor: `operator` voči registru (premenovaná, zaniknutá firma, likvidácia) |
| `tools/` | Generátory súborov vyššie |

Validátor kontroluje len objekty na Slovensku a neprepisuje objekty, ktoré už majú inú značku.
Kde správny tvar nie je istý (napr. „SUPER ZOO“ vs. „Super zoo“), len upozorní a opravu neponúkne.

## Použitie v JOSM

**Predvoľby:** Nastavenia › Mapové nastavenia › Predvoľby značiek › „+“ a zadať URL súboru, napr.
`https://raw.githubusercontent.com/FreemapSlovakia/freemap-josm-presets/main/Znacky.xml`.

**Validátor:** Nastavenia › Validátor dát › Pravidlá kontroly značiek › „+“ a zadať URL súboru
`freemap.validator.mapcss` alebo `prevadzkovatelia.validator.mapcss`.

Po zmene treba JOSM reštartovať. Na lokálne testovanie stačí namiesto URL zadať cestu k súboru v klone repozitára.

## Generovanie

`Znacky.xml`, `Prevadzkovatelia.xml` a oba validátory sú generované, ručne ich neupravujte. Zmeny patria
do skriptov v `tools/` (zoznamy značiek, variantov názvov a pod.), presný postup a dotazy sú v ich hlavičkách.

- `tools/gen_znacky.py` – z výskytu značiek v OSM na Slovensku, [name-suggestion-index](https://nsi.guide/)
  a Wikidata vytvorí `Znacky.xml`.
- `tools/gen_znacky_validator.py` – zo `Znacky.xml` vytvorí `freemap.validator.mapcss`.
- `tools/gen_operatori.py` – hodnoty `operator` z OSM overí v Registri právnických osôb a vytvorí
  `Prevadzkovatelia.xml` a `prevadzkovatelia.validator.mapcss`.

Vstupné dáta z OSM sa dajú získať cez Overpass (dotazy v hlavičkách skriptov) alebo z exportu
[Geofabrik](https://download.geofabrik.de/europe/slovakia.html).

## Zdroje dát

- OpenStreetMap, © prispievatelia OpenStreetMap, ODbL
- [name-suggestion-index](https://github.com/osmlab/name-suggestion-index), BSD-3-Clause
- Wikidata, CC0
- Register právnických osôb (API `api.statistics.sk/rpo`), Štatistický úrad SR, CC BY 4.0

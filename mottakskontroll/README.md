# mottakskontroll

The mottakskontroll report engine: measures a round of delivered IFC models against a project
config and renders one PDF per model, a project PDF, the workbook and the avvik workbooks.
Python, separate from the browser app in `src/`. Moved from the HI90 project repo
(Ed-Skiplum/ifc-check#3); the report itself is unchanged.

The engine holds no project path. What varies per project is its config: the project config,
the round config, and any code table the project brings.

## Layout

```
mottakskontroll/
  kjor.py                   the entrypoint: measure and render one round
  bep_egenskapskontroll.py  step 1: counted set, GUIDs, Type 1:1      -> <cache>/bep/<dato>/
  struktur.py               step 2: storeys, site, georeferencing     -> <cache>/struktur/<dato>/
  blokkdata.py              step 3: the blocks per object (run by the builder) -> <cache>/blokker/<dato>/
  bygg_mottakskontroll.py   step 4: beregnet.json, PDFs, workbook     -> <ut>/
  bygg_landskap.py          step 4, opt-in: the dashboard PDFs (`rapport`)     -> <ut>/
  modellbilde.py            the dashboard's model pictures: meshes cached per file sha, offscreen render
  bygg_avvik.py             step 5: avvik workbooks per faggruppe     -> <ut>/
  bygg_typer.py             step 6: the type report, with `typerapport` -> <ut>/
  konfig.py                 merges standard/standard.yaml with the project config
  stier.py                  arguments and path rules
  step.py                   streaming STEP reader for struktur.py
  standard/                 the standard layer: standard.yaml, standard_en.yaml (English words), standard_psett.yaml, code tables
  rapport/                  report treatment: tokens.css, mottakskontroll.css, landskap.css, brand mark
  mal/prosjekt.yaml         project config template
  requirements.txt
```

## Counted set

The objects every requirement is measured over, the same for all projects (standard.yaml
`standard`): an `IfcElement` with 3D geometry, of none of the `ikke_telt` classes (openings,
virtual and geographic elements, building element parts). A part of an assembly is not counted
either (`ikke_telt_del_av`): an element decomposed through `IfcRelAggregates` from another
`IfcElement` (a stair flight, stringer or railing of an `IfcStair`, a plate or member of an
`IfcCurtainWall`, anything in an `IfcElementAssembly`). Its owner is the object checked, and is
counted also when its 3D geometry sits in its parts only. A part aggregated into the spatial
structure (storey, space) is unaffected. `data.json` records the parts left out per model under
`ikke_telt_grunn.del_av_element`.

## Run it on another box

Needs Python (tested on 3.12) and Chrome, Chromium or Edge (PDF print; `$CHROME` overrides the lookup).

```bash
git clone https://github.com/Ed-Skiplum/ifc-check.git && cd ifc-check
python -m venv .venv && . .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r mottakskontroll/requirements.txt
python mottakskontroll/kjor.py --ifc EXPORT_DIR --prosjekt krav.yaml --runde runde.json --ut OUT_DIR
```

| argument | |
|---|---|
| `--ifc DIR` | the round's IFC files. Omitted: each model's `kilde`, else the round's `kilde`, relative to the project config's directory |
| `--prosjekt` | project config (below) |
| `--runde` | round config (below) |
| `--ut DIR` | outputs; `<ut>/data/beregnet.json` is the computed round every output renders from |
| `--cache DIR` | measurements; default `<ut>/cache`. Keyed by date and file sha, so one cache can serve many rounds |
| `--ny` | measure again, ignoring the cache |
| `--kun-rendering` | no measuring: render from the cache as it lies (the experiment loop). Still reads the IFC files for sha256 and schema |
| `--kun-standard` | the standard layer only, no project context |

Each step also runs alone with the same arguments (`bygg_mottakskontroll.py --kun-rendering ...`).

## Project config

One YAML per project, the `krav.yaml` shape. Template: `mal/prosjekt.yaml`. `konfig.py` refuses
a config that still carries a `<FROM PROJECT` placeholder, the same sentinel as
`src/ids/config-template.ts`.

Must declare (the engine reads these unconditionally):

| key | |
|---|---|
| `prosjekt.kode`, `prosjekt.navn` | output file prefix, file-name rule, report header |
| `fagkoder` | discipline codes: file-name grammar, copy-object values |
| `modeller` | every model label a round can carry, with `fagkode` and `kopi_eier` |
| `krav` | the requirement register the blocks and the matrix refer to by id |
| `kpi`, `bruk` | workbook numbers and use cases; may be empty lists |
| `forventet` | `filnavn`, `koordineringsobjekt`, `plassering`, `georeferering`, `mmi.koder`, `kopi_objekt.sanne_verdier` |

May declare:

| key | effect |
|---|---|
| `blokker[]` by standard id | `sted` / `sted_telleobjekt` / `sted_mengdeobjekt` REPLACE the standard location; any other key overrides. Unknown id: error |
| `forventet.etasjer`, `forventet.typenavn` | storey table and type-name rule; absent: not checked |
| `forventet.mmi.fase` | MMI code -> phase; Fase is then read at the MMI location |
| `blokker[].utelatt` | `true` on a requirement in the project layer takes it out of the report entirely: not measured, no matrix row, block or deviation sheet. The type gallery keeps its field, shown unfed as «–» (HI90 drops Produkt; products/EPDs per type will come from another source) |
| `blokker[].unntatt` | `{fag: [fagkode], modell: [label]}`: the requirement does not apply to those models. It is measured, but the block reads «gjelder ikke» there, and its code list or material gallery is left out of that model's report (KNM: IsExternal only for the owners the BEP names) |
| `blokker[].gjelder_fra_mmi` | a whole number: the requirement applies per object from that MMI. An object whose MMI is below it is outside the requirement's denominator, as an out-of-scope class is, and gives no deviation row; with no object due, the block reads «gjelder ikke». MMI is read at the `mmi` block's `sted`, which must then be configured. An object with no MMI, or a value that is not a whole number, counts as due, since it cannot be shown to be below. On `systemkode`, `funksjonskode`, `produkt`, `materiale`, `kopiobjekt` and the opt-in blocks. Values are still read for the type gallery and the mengdetype analysis |
| `prosjektpsett` | the project property set `bep_egenskapskontroll.py` counts: `navn`, `egenskaper[]` `{navn, regel}` with `regel` one of `tre_sifre` (the form only), `ns3451` (three digits and a code in the NS 3451 table: 360 fails, 361 passes), `ns3457` (a code in the NS 3457-8 table), `fagkode` (a value from `fagkoder`), `lik_typenavn` (equals `IfcTypeObject.Name`, and the Type 1:1 pairing), `utfylt`; optional `krav` (the krav id measuring the set, named in other krav's `krever`) and `navnedel` (sets whose name contains it are listed as found instead). Absent: nothing of it is measured, and a krav reading it is «ikke konfigurert» |
| `egenskapskontroll` | the same check in the other shape (konfig.egenskapskontroll; one of the two, not both): `pset`, optional `psetnavn_inneholder` (default `pset`) and `krav` (default the krav id `pset` when there is one), `egenskaper[]` `{navn, maaler, samle, kopi}` plus at most one rule: `monster` (regex), `godtatte` (values), `kodetabell` (its codes) or `lik_typenavn: true` |
| `blokker[]` of an opt-in standard block (`valgfri` in standard.yaml) | the block is measured and reported only when listed; its title and text are the `tittel` and `maaler` of the krav it ties, else `[WRITE]` |
| `seksjoner`, `blokker[].seksjon` | the project's own report sections, `[{id, tittel}]` in report order, REPLACING the standard's (`ifc_helse`, `standardkrav`). `tittel` may be left out for a standard id, which keeps the standard's title. Every block in the report names one in `seksjon` (a standard block keeps its own unless the project sets it), else the run stops. Blocks run section by section, in the order the project lists them in `blokker`, then in the standard's order. Without `seksjoner`, sections and order are the standard's |
| `ikke_telt_typer` | `{typenavn: grunn}`: occurrences of an IfcTypeObject with that name are out of the check's scope, as a `standard.ikke_telt` class is: not counted, not in Typeobjekt or the type report, listed in `ikke_telt_grunn` as `type:<name>`. Exact name, every model (KNM: Parking-Adaptive-HC) |
| `uten_rapport`, `faggrupper` | fagkoder or model labels with no report; avvik workbook groups (unlisted model = own group) |
| `skjema` | accepted/recommended schemas, replaces the standard's |
| `merknader`, `merknader_modell` | the report's only sentences |
| `spraak` | report language: `nb` (default, the standard layer as written) or `en`. With `en` every engine-owned word (labels, verdict words, the standard's section and block titles and requirement texts, KPI titles, the counted-objects note) comes from `standard/standard_en.yaml`, dates print as ISO 8601, decimals with a point, and the HTML carries `lang="en"`. Text the project writes (block `tittel` and `krav_tekst`, `krav` titles and `maaler`, its section titles, merknader) prints as written, so an English report needs those in English too. A key in `standard.yaml` `etiketter` or `verdiktord` with no English entry stops an English run |
| `typerapport` | turns on the type report (below) |
| `rapport` | `{format: landskap}`: turns on the landscape dashboard PDFs (below). `etasje_plate_mm` (default 0, the same stated level only): storeys of any model within this distance share one plate in the storey stack and per-storey sheets. Plates sit in the order of their stated levels, objects on the storey they are hosted in; a plate whose geometry is elsewhere is labelled «geometry at …» |
| `etiketter`, `verdiktord`, `kpi_terskler`, `terskel_gyldig` | merged key by key over the standard (over the English table when `spraak: en`) |
| `standard`, `kpi_band`, `kpi_alle` | replace the standard's whole |

Table paths (`kodetabell`, `kodeliste.fil`, `mengdetype[].tabell`): absolute as given; a bare
name that exists in `standard/` is the standard's table; any other relative path resolves against
the project config's directory. A bare name present in both places is an error.

## Landscape dashboard

`rapport: {format: landskap}` in the project config adds the Inntun «Dashbord · Oversikt» board
as print, A3 landscape, BESIDE the portrait reports (they do not change). Each PDF holds the board,
NS 3451 and its per-storey sheets, NS 3457-8 and its per-storey sheets, and Etasjer.
Rendered by `bygg_landskap.py` from what the round measured (`beregnet.json`, the block files);
look in `rapport/landskap.css`, words in `standard.yaml` / `standard_en.yaml` (`dashbord_*`
labels, `verdiktord`).

| file | |
|---|---|
| `<kode>_Mottakskontroll_Dashbord.pdf` | the board over every model |
| `<kode>_Mottakskontroll_Dashbord_<modell>.pdf` | the board over one model |

The board, as the site's six-column canvas: Nøkkeltall (Typer, Uten type, Proxy, Krav oppfylt,
Mottak); the model, Utvalg, Versjoner, Klassifisering (NS 3451 and NS 3457-8 side by side), Krav,
MMI og fase; Forekomster, Etasjer, Flest forekomster. Utvalg and Forekomster read the per-object
log, which `blokkdata.py` writes only when the project has `typerapport`; without it they read
«Ingen data». Fields the register does not measure (Fase without a `fase` block) are left out.
Etasjer compares the storey register where `forventet.etasjer` has one; without it the tile lists
the models' own storeys (each object's containing IfcBuildingStorey, from the per-object log),
top first, with level and count. On the board over several models the NS 3451 and NS 3457-8 sheets (and their per-storey sheets) come one set per discipline, in the round's order («NS 3451 · ARK», the pill naming the discipline), each with that discipline's objects and codes only and one colour per code for the whole PDF; a single model's PDF names its model the same way. The per-storey sheets after each NS sheet are small multiples: one picture per storey (the same
storeys as the stack), only that storey's objects, coloured as on the NS sheet, one view (42° down,
from the south-east) and one frame for every panel of the PDF, both systems; four columns, at most eleven panels and the legend
on a sheet, more storeys go on the next sheet. Storeys of the models with no counted object are left
out and counted. The Etasjer sheet draws them as an exploded stack (30° down): the
objects grouped by storey into plates, storeys within 1 m of each other (any model) one plate with
all their names, ordered by where their geometry is, not by the level the storey states: plates
that share plan area by their top surfaces there (highest point per 2 m cell, median difference),
others by their top (95th percentile of the objects' tops); each plate lifted until its band in the
picture clears the one below, the whole stack scaled to fit. A plate whose geometry (5th percentile
bottom to 95th percentile top) does not come within 3 m of its level says «geometri ved <top>». Parts of an assembly are drawn as their owner. Objects in no storey are a plate
of their own at the bottom. On the board over every model the plates are coloured by model.

In the stack every object is drawn at its height above its own storey's stated level, on its storey's plate; where that is more than `rapport.etasje_brudd_m` (default 8 m) the empty height is cut, the object drawn on a band just above (below) its plate with a zig-zag and its real height («+125,89–142,30 m»). It never moves to another plate.

Every picture of a PDF uses one camera: azimuth −45°, 42° down, and one frame (the stack keeps its own height). Each main picture (model tile, NS sheets, stack) carries a small window in its emptiest corner: everything drawn, outliers included, at the same angle, with a rectangle round the area the main picture shows. The frame is the building's core: the objects' centres between 5 and 95 %, widened towards
the outermost 0.5 % by at most half the core's width, padded a little; what lies further out runs
off the edge. The build fails when anything on a sheet overflows its box.

The NS 3451 and NS 3457-8 sheets: the counted objects by the code they carry at the check's own
location (the `systemkode` / `funksjonskode` block's reading), the name from the block's
`kodetabell`, objects and types per code, codes outside the table and objects with no code as
their own rows; beside it the model coloured by the same rows (no code: neutral grey; outside the
table: orange). For NS 3457-8 an object with no code takes the one its type name carries by
`forventet.typenavn.monster` (the rule's first group, else the leading letters), when that code is
in the table; such rows are marked derived and drawn in a lighter tint. The model tile shows the
same picture, neutral, or one colour per model on the board over every model.

Pictures: `modellbilde.py` tessellates each file with ifcfast (`iter_meshes(unit="m")`, world
coordinates) into `<cache>/maske/<label>_<sha16>.npz` during a measuring run, one file at a time,
and stops when under 3 GB is free; `--kun-rendering` reads the cache, and a model with no mesh file
gets «Ingen bilde». Rendered offscreen with numpy (a fixed view from the south-east, 30° up), the
PNGs cached beside the meshes by colours and size.

## Type report

One row per type, the same measurement grouped another way: `bygg_typer.py` reads the per-object
log `blokkdata.py` writes to the cache (`per_objekt`, only when the project config has
`typerapport`) and judges each type with the model report's own code (`Modellberegning.krav`), so
thresholds, `unntatt`, `gjelder_fra_mmi`, `utelatt` and validity are the model report's. The build
stops unless, per model and requirement, the per-type counts (oppfylt, avvik, mangler, gjelder
ikke, inside and outside the accepted values) sum to `beregnet.json`. A type is model + IfcTypeObject
(class + name); untyped objects are one row per model and IFC class.

Sheets: Sammendrag (per model, types fulfilled per requirement), Typer (per type: values and verdict
per requirement, the requirements grouped under the report's sections), Forekomster (per object:
one column per requirement, the value filled by its status (green fulfilled, red deviation, grey missing or not applicable, the cell text says which); the parts of an assembly listed with their owner), Materialer,
Materiallag (the type's material association, else the objects' most common), Kilder. English with
`spraak: en`.

| `typerapport` key | |
|---|---|
| `filnavn` | workbook name, default `<kode>_Mottakskontroll_Typer.xlsx` |
| `seksjoner` | the report section ids whose requirements get columns, in this order; default every section. Model level requirements (GUID, storey definition) and Typeobjekt never get one |
| `utelatt_modeller` | `{label: reason}`: models with no rows, named in Kilder |
| `mengder` | `[{id, tittel, navn, enhet}]`: per object the first name in `navn` a quantity set (`Qto*`, `*Quantities`) carries, in SI units (`enhet` `m3`, `m2` or `m`), summed per type |
| `klar` | `{tittel, blokker}`: a column saying whether the type is ready, true when no object of it is avvik or mangler and no value is outside the accepted values in any requirement listed in `blokker` |

Turning `typerapport` on changes the measurement cache key, so the round is measured again once.

## Round config

One JSON per round, in the project repo.

| key | |
|---|---|
| `dato` | round date; keys the cache |
| `eksport` | export name, printed |
| `kilde` | folder of the export, relative to the project config's directory; its name is printed |
| `modeller[]` | `label`, `fil`, `sha16` (first 16 of sha256; a mismatch stops the build), `firma`, `versjon`, `lastet_opp`, `merknad`, optional `kilde` |

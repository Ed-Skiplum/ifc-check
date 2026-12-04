# 2026-10-27 — Mottakskontroll scope: physical objects only

## What was done
- Aligned the mottakskontroll's scope with Mottakskontroll-typer (issue #15, HI90 `feat/typeklarhet`):
  an object is in the check when it is an `IfcElement` of none of `standard.ikke_telt`
  (IfcFeatureElement, IfcVirtualElement, IfcGeographicElement, IfcBuildingElementPart).
  IfcSpace, ports, grids and annotations are outside IfcElement and drop out too.
- One rule for both the counted set (`bep_egenskapskontroll.telte`) and Typeobjekt and the pset
  gallery (`blokkdata`), via `konfig.FYSISK` / `IKKE_TELT` / `i_omfang`. SJEKK_VERSJON 5, BLOKK_VERSJON 7.
- `ikke_telt_grunn` now gives a count per left-out class, then `ikke_fysisk`, `uten_3d`, `romlig_struktur`.
- Supersedes `2e40867` (on main, IfcGeographicElement only, never live). Expect a conflict when
  main and `feat/hi90-v1-port` meet: keep this version.
- HI90 (`8b69805` on main): HI90_RIE_Utsparinger out of the round template, `modeller`, `faggrupper` and `unntatt`.

## Effect (scratch run, 2026-10-25 round)
| Model | Typeobjekt before | after | counted set |
|---|---|---|---|
| ARK | 1243/3681 | 1243/1245 | 3387 -> 1051 |
| ARK_MMI700 | 6000/9592 | 6000/6028 | 6830 -> 5996 |
| ARK_MMI900 | 686/1117 | 686/691 | 901 -> 685 |
| RIE | 1493/3564 (2071 IfcDistributionPort) | 1492/1492 | 1493 -> 1492 |

The remaining Typeobjekt misses are real: untyped IfcStair.

## Live
- ifc-check `feat/hi90-v1-port` = `bb8d295` (PR #14), pushed; HI90 main = `8b69805`, pushed.
  The next hourly run re-delivers every HI90 report.
- The old `RIE/HI90_Mottakskontroll_RIE_Utsparinger.pdf` in Dalux is left in place (edkjo's decision).

## Files
- mottakskontroll/standard/standard.yaml, konfig.py, bep_egenskapskontroll.py, blokkdata.py, bygg_mottakskontroll.py
- hi90: underprosjekter/HI90_Mottakskontroll/02_Arbeid/krav.yaml, runder/2026-09-26.json

## Later the same day: no validity score without a clear «this is valid» (`38ee3aa`, live)
- edkjo: no validity score unless there is a clear definition of a valid value. Materiale has nothing to validate a name against.
- `ikke_materiale` removed from standard.yaml. Materiale is presence only. The gallery and Materialer sheet show no ✓/✗.
- `har_verdiliste`: MMI gets a validity row only with `forventet.mmi.koder`, and Kopiobjekt only with `fagkoder`. Before, both always got one, which would have hit KNM.
- Kept: Systemkode (NS 3451), Funksjonskode (NS 3457-8), Kopiobjekt, MMI, and Fase via the MMI phase mapping. Fase is not its own block.
- HI90 scratch: ARK Materiale went from ikke oppfylt to oppfylt.
- Open: the BEP property check still checks HI90_MMI with `tre_sifre` (form only), although HI90 declares MMI codes.

## Later: KNM engine port merged with the live branch (`bf9a373`, live on `main`)
- ifc-check#16: the KNM session ported the HI90 engine to `main` (`cde708a`) and added `body_geometri` (`6dd9755`). The live checkout was on `feat/hi90-v1-port`.
- Merged the two:
  - Scope rule (IfcElement minus `ikke_telt` as class → reason) plus the port's Surface-without-Body counting.
  - Main's normalised `egenskapskontroll` model, with `ns3451`/`ns3457` mapped in. Without that, HI90's live krav would KeyError.
  - The validity rule.
  - SJEKK 7, BLOKK 12.
- Gates:
  - HI90 100/100 block cells identical to live `38ee3aa`.
  - KNM 6 models clean, `body_geometri` 100 %.
- Live checkout is now on `main`. `feat/hi90-v1-port` = `main` = `bf9a373`.
- KNM config `10016-kistefos` `5781770`: both RIVeg files have labels (`KNM_RIVeg`, `KNM_RIVeg_ny_bro`).
- KNM registration is blocked on two things. Kistefos is not on any Dalux API key, so upload has to go through Sync. And `07. Design/7.04 Rapporter/Mottakskontroll` doesn't exist and must be created in Dalux.
- Leftover: the folder `dev/ifc-check-merge` could not be deleted (file lock). Git no longer tracks it.

## 2026-10-30: z = 0 storey is yellow, does not count (`01399da`, live)
- edkjo: many models carry «Hav»/«Havnivå» at z = 0 as a reference level. It's yellow, or red, unless the project requires it.
- New row code `null_nivaa` («z = 0, teller ikke»): a model storey at z = 0 that matches no configured floor. It shows yellow in the etasjematrise and the avvik workbook, and it is left out of the verdict and the discipline tolerance's «no extra levels» rule.
- The exemption applies only while no configured floor lies below 0. Otherwise the z = 0 storey is an ordinary extra level (red). A floor configured at 0 matches it normally.
- HI90: ARK (Hav) and RIE now pass Etasjedefinisjon. KNM: RIVeg now passes; ARK/RIB/RIV still fail on other levels.

## 2026-10-30: KNM on the automated mottakskontroll (go-live)
- ifc-check live = `main` `bc8ed76`. It adds the type report (`bygg_typer`, krav `typerapport`), the assembly-part rule `ikke_telt_del_av` (owner counted, parts not), `spraak: en`, `seksjoner` and `gjelder_fra_mmi`.
- Scratch check against live `01399da`, HI90 2026-10-25 round:
  - No verdict changes.
  - The scope, validity and z = 0 rules all survive.
  - HI90_ARK's counted set goes 1051 → 1245. The 194 added are wall and stair owners whose geometry sits in their parts.
- KNM scratch run (new config `037bcb1`, English, type report): clean, 16 files + `KNM_Mottakskontroll_Typer.xlsx`.
- Automation `f1b5631`, action `mottakskontroll`:
  - `_ifc_root` finds the IFC root when `ifc_recursive` is on.
  - `ut_prosjekt` puts project files in a subfolder.
  - Ungrouped models get their own Avvik workbook in their fagkode folder.
  - The type report is delivered with the project files.
- Automation config (uncommitted; the file also holds other sessions' WIP), Kistefos:
  - `dalux_folder` = «Kistefos New Museum». This is the new sync root; its files are identical to «New Museum Kistefos».
  - `dalux_upload: true`.
  - `action_config.mottakskontroll` → `07. Design/7.01 Models/7.01.3 Reports/4. Model Validation Reports/{ARK,LARK,RIB,RIE,RIV,RIVeg}` + `_Overview`.
- Dry run into scratch: 15 files in the right folders. RIVA and `KNM_RIVEG_ny bro.ifc` are left out until they arrive in Dalux.
- First live run: the hourly at 18:00 on 2026-10-30. P1 (DaluxFast) never uploads Kistefos, since there is no copy routing.

## 2026-10-31: KNM first live delivery verified
- The 2026-10-30 18:00 hourly built KNM and uploaded via Sync at 18:14: 15/15 files, all new, empty error tab (checked the COMPLETE screenshot). That run's lines are missing from `Run-HourlySync_20261030.log`, but the upload log is `logs/dalux-uploads/Kistefos_New_Museum_20261030_181406.log`.
- The 06:00 hourly on 2026-10-31 reported "no new deliveries", which is correct.
- Minor: the DIALOG_LOADED screenshot captured the VS Code window, not the Sync dialog.
- Posted the result on ifc-check#16.

## 2026-11-02: the per-discipline type report replaces Avvik (KNM)
- ifc-check `00d8243`: `bygg_typer.py` writes the workbook through `skriv(sti, labels, ...)`. With `typerapport.per_faggruppe` (true, or a name containing {kode}/{fag}), it also writes one workbook per discipline group, grouped the same way as bygg_avvik (`faggruppe()`).
  - Tested on a copy of the live KNM run. The project workbook is identical to the live one apart from the config hash.
  - Per-group types (75+15+10+45+2+10 = 157) and objects (8914) sum to the project totals.
- Automation `2a28557`: `gruppefil()` delivers `Typer_<group>` instead of `Avvik_<group>` when `per_faggruppe` is set. HI90 is unaffected because it has no `typerapport`.
- 10016-kistefos `cddbd96`: KNM `typerapport.per_faggruppe: true`.
- Old `Avvik_*.xlsx` files stay in the Dalux folders. The action never deletes, and a Sync upload doesn't delete files on the server.
- Checked ifc-check and KNM for changes: only a KNM worklog commit (7f2509c). #15 lists «one file per discipline» as open for HI90, and this commit provides it.

## 2026-11-02: Parking-Adaptive-HC out of the KNM_ARK scope
- edkjo: exclude Parking-Adaptive-HC (a Revit adaptive family for HC parking spaces: 27 IfcBuildingElementProxy objects on U1.1, NS3451 «0»). Code 0 itself remains a failure, so Parking-Adaptive (253) and Modellnullpunkt stay in scope.
- ifc-check `5aea33b`: project key `ikke_telt_typer: {typenavn: grunn}`. `konfig.sett_omfang` is called from `last()` and from `bep.kjør`. `utelatt_type` feeds `i_omfang`, `telte()` subtracts the type's occurrences, and the excluded count goes into `ikke_telt_grunn` as `type:<name>`. Both cache keys include the key.
- Verified on the live round: ARK n 1110 → 1083, every requirement minus the same 27, no verdict changes, other models identical, type-report parity OK.
- 10016-kistefos `273d63e`: KNM config.

## 2026-11-02: type name digits; review handed to edkjo (#17)
- 10016-kistefos `70eb245`: type name `^[A-Z]{2,3}-\d{2,3}$`. ARK uses ADB-001 (ADB = NS 3457-8 «Ikke konstruktive dekker»), and its type name result goes from 2 to 481 of 1083 fulfilled.
- Findings: MMI 100 gates hide existing values (491/565 ARK walls and slabs). The Objects sheet doesn't name where it looked, and "missing" is grey. 9 doors inside curtain walls are dropped by the assembly rule. `Qto_*BaseQuantities` misses `Qto_CurtainWallQuantities` / `Qto_BuildingElementProxyQuantities`.
- Edvard: coordinate with edkjo through issues, so these went to ifc-check#17 as proposals. Engine untouched for them until edkjo answers.

## 2026-11-02 15:00–17:30: storeys, bridge sketch, 3162e66

- Storeys: the BEP §6.5 level list is stale and under review outside our control (Edvard). edkjo removed `nivaaer` in 10016-kistefos `8a0fb41`, adding the `merknader.etasjedefinisjon` note. I dropped my duplicate `c5ca5b6` unpushed. Note: `utelatt: true` on `etasjedefinisjon` crashes `komponenter()` (StopIteration); removing `nivaaer` instead gives «ikke konfigurert».
- 16:00 hourly FAILED: edkjo's `cc05eba` added `KNM_Nedre_Bru_Skisse` to `runde_mal.json` but not to `krav.yaml` `modeller`. Fixed in `33d9ae7` (`fagkode: RIVeg`, assumed; edkjo to confirm).
- 17:00 hourly: 17/17 uploaded (screenshot checked), engine `5283479`, config `33d9ae7`, parity 7×14 OK.
- edkjo engine `3162e66` (notes by block id on the storey component): tested on scratch (exit 0, parity OK, note rendered), then fast-forwarded the live checkout. The next hourly re-delivers.
- Open: fagkode for the bridge; the bridge is IFC4X3, which is not in `skjema.godtatte`; #17 items 2–4; the old Avvik_*.xlsx in six Dalux folders need manual deletion.
- Files: 10016-kistefos `underprosjekter/KNM_Mottakskontroll/02_arbeid/krav.yaml`.

## 2026-11-03: HI90 on the type report too

- Edvard had asked for the type report to replace Avvik, but only KNM had been switched. HI90 krav.yaml had no `typerapport` at all.
- Added `typerapport` (filnavn, per_faggruppe, Norwegian quantity titles) to hi90 `266dd76`, pushed. Scratch test on the 2026-11-03 round: exit 0, parity 10×7 OK, 911 types / 40 750 objects, the group workbooks sum to the project one.
- The krav hash is in the rebuild key, so the next hourly re-delivers. The old Avvik_*.xlsx in HI90 2.6 Rapporter/Mottakskontroll/{ARK,RIB,RIE,RIV} need manual deletion.

## 2026-11-04: NS 3457-8 table, report labels, empty = missing

- QLB «ikke i tabellen» in HI90: the standard layer and the `ns3457` rule read `mengdetype_ns3457.yaml`, whose code list is not the standard. Both now read `kodetabell_ns3457-8.yaml` (`6e0cbf2`). HI90 RIV «ikke i tabellen» went from 5 to 1, then to 0.
- Edvard: SFZ is real. Confirmed in his PDF (`Downloads/ns-3457-8_2021_no_003 (1).pdf`, a scan). Added it (`d5cd562`). Four agents read every row of PDF pages 9–59: 911 = 911 codes, and SFZ was the only one dropped. Fixed the SBB name (`3d08867`). The generator now has `TILLEGG` and `RETTELSER`.
- Mistake: I edited the live tree during the 12:30 hourly, and the run FEIL'd on parity (caught, nothing delivered). From then on: worktree first, fast-forward between runs.
- Labels (`4ec8d4b`): «Har verdi» / «Gyldig verdi», a header per section, and a line under each validity number saying what it was checked against. Empty MMI/Kopiobjekt now counts as missing (BLOKK_VERSJON 15, Edvard's decision). The 7 HI90_RIV objects are MagiCAD reducers with an empty pset.
- Tested HI90 (10×7) and KNM (7×14) parity OK. Live 14:24, posted on ifc-check#17.
- Open: type report «… status» column names; 80 untyped proxies (Regio RCX RTA, Overtidsbryter) in RIV_MMI800 with no psets (correctly missing).
- Files: konfig.py, blokkdata.py, bygg_mottakskontroll.py, rapport/mottakskontroll.css, standard/{standard,standard_en}.yaml, standard/kodetabell_ns3457-8.yaml, standard/gen_kodetabell_ns3457_8.py.

## 2026-11-06 (20:25–20:50) — «God modellpraksis», reserved NS 3451 codes

- Section label «Hygiene» renamed to «God modellpraksis» / «Good modelling practice» (standard.yaml, standard_en.yaml).
- New `standard/kodetabell_ns3451_reservert.yaml` (125 codes, from the table header; `gen_kodetabell_ns3451.py` now writes it). `last_reserverte` + `ugyldig_grunn` in bygg_mottakskontroll.py: a reserved code in a code list reads «reservert i standarden» (still red); the workbook says «reservert». HI90 RIE 441 (264 objects) is the only case.
- Tested render-only: HI90 parity 10×7 OK, KNM 7×14 OK. Commit `7eb8122`, pushed, live checkout fast-forwarded at 20:48 (quiet window). Re-delivery at the 06:00 hourly.
- Disclaimer text («Om rapporten») drafted with Edvard, not built in yet: general text into standard.yaml, «Unntak» per project from krav.yaml. RIV systemkode exception: check stays red, text explains BIMK post-processing.

---
project: ifc-check
agent: subagent, «a part of a typed element is not a missing type» (browser app)
date: 2026-12-01
branch: feat/nested-typed
---

# 2026-12-01: parts of a typed element count as typed

## Ask
edkjo: «everything gets tracked. It just gets sorted and weighted. The goal of right now is just to
make sure we dont cause grief and confusion by reporting less than 100% score for typed instances by
reporting on nested objects if the parent is typed.»

## Done
- `src/engine/nested-type.ts` (new): `typedThroughParent(graph)`, the one helper. Walks `aggregates`,
  else `parent_guid`, any depth, loop-safe; the chain ends at a missing row or a non-element.
- `src/engine/fundamentals.ts` `checkTyped`, `src/ids/evaluate.ts` extended `element-typed`: an untyped
  object with a typed element above it is no finding; `applicable` is unchanged.
- `src/engine/report.ts`: both `element-typed` rows. `kilder`: IfcRelDefinesByType = own types,
  IfcRelAggregates = through a parent (only when > 0); they sum to `oppfylt`, which `rowHits` adds up.
- `src/ui/types/facts.ts` + `src/ui/profile.ts`: `typedByParent` on the profile row.
- `src/mottakskontroll/beregn.ts`: the PDF's Typeobjekt and Utypede instanser read it.
- `src/ui/alt/req-view.ts` `valueFocus`: the Mangler value opens the check's findings; the type focus
  would have opened every object without a type of its own, more than the number on the value.
- Detail line (nb, en, CLI): unchanged unless parts are counted, then «, n via overordnet objekt» /
  ", n through their parent". The old line would have been false there.
- `AGENTS.md`: two lines (fundamentals table, report contract).
- `kpis.ts` unchanged: it counts the check's findings, so it follows.
- Cached models: both restore paths recompute checks and facts from the graph, no cache bump needed.

## Numbers
- `node scripts/ids-cli.ts selftest`: before 573 assertions, 1 failing; after 591, the same 1 failing
  (`mottakskontroll: every string the browser report prints is in standard.yaml`: `seksjon_hygiene`
  and Typeobjekt's `krav_tekst` in `src/mottakskontroll/standard.ts` trail standard.yaml; on
  origin/main already). It also exits 1 for the open [WRITE] in mmi-presets.ts.
- Mutations: 18, each fails 1 to 6 of the 18 new assertions; the one without the loop guard hangs.
- tsc app 0, tsc node 0; `oppsett-selftest` output identical before and after; `relay/selftest` and
  `bento-pack-test` pass. No browser run, nothing verified live.

## Decisions
- Element = the parent's CLASS (`isWalkSelected`, the physicalElement groups). `parent_kind` cannot
  decide: wasm 0.5.3 writes `product` for a space (measured on a synthetic IFC).
- The fordeling leaves a satisfied part out: it has no type of its own to list, and the parent's name
  would show more objects than that type's card holds. It is the IfcRelAggregates source instead.
- PDF: a part is oppfylt when the ancestor is typed, also when that type has no name; the parent's own
  row carries the avvik once.

## Failed attempts
- A select on the `product` group made the test rule not_evaluable (storey rows carry no type).

## Open
- IfcRelNests: wasm 0.5.3 puts it in neither `aggregates` nor `parent_guid` (synthetic IFC), so a part
  nested that way stays a finding. The comments in `facts.ts` and `profile.ts` say otherwise. ifcfast.
- Not changed, on purpose: the type gallery, type ledger, QTO table and object panel («Uten type» is
  the object's own fact there), `type-name` / target `type` lookups, plain IDS, the Python engine.
- The PDF's denominator is still every product row, openings and spaces included.

## Pick up
Branch `feat/nested-typed`, not merged, pushed or deployed. Tests: `nestedTypeSelftest` in
`scripts/ids-cli.ts`. The worktree's `node_modules` junction was removed; recreate it to run tsc.

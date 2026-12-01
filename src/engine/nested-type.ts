/** Which objects without a type of their own are typed through the object they
 *  are part of. The one place every "typed instances" score reads this from:
 *  the `element-typed` check and its report row, the extended `element-typed`
 *  rule, and (as `typedByParent` on the profile row) the browser's PDF report.
 *
 *  An ancestor counts when it is an ELEMENT. The class decides, not
 *  `parent_kind`: the parser says `product` for a space as well. A storey, a
 *  space, or a parent with no product row ends the chain, and so does a loop.
 *  Nothing is dropped here: the object stays listed and in the denominator.
 *
 *  Only what the parser carries is walked. ifcfast gives IfcRelAggregates;
 *  IfcRelNests reaches neither `aggregates` nor `parent_guid` (wasm 0.5.3). */

import { isWalkSelected } from "./walk-selection.ts";

interface NestedRow {
  guid: string;
  entity: string;
  parent_guid: string | null;
  typed: boolean;
}

interface NestedGraph {
  products: readonly NestedRow[];
  aggregates?: readonly { child_guid: string; parent_guid: string }[];
}

/** The GlobalIds of the untyped products with a typed element above them. */
export function typedThroughParent(graph: NestedGraph): Set<string> {
  const byGuid = new Map(graph.products.map((p) => [p.guid, p]));
  const aggregate = new Map((graph.aggregates ?? []).map((a) => [a.child_guid, a.parent_guid]));
  const parentOf = (row: NestedRow) => byGuid.get(aggregate.get(row.guid) ?? row.parent_guid ?? "");
  const out = new Set<string>();
  for (const product of graph.products) {
    if (product.typed) continue;
    const seen = new Set([product.guid]);
    let parent = parentOf(product);
    while (parent && isWalkSelected(parent.entity) && !seen.has(parent.guid)) {
      if (parent.typed) {
        out.add(product.guid);
        break;
      }
      seen.add(parent.guid);
      parent = parentOf(parent);
    }
  }
  return out;
}

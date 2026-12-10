import type { CSSProperties } from "react";
import type { Coverage as Counts, Status } from "./api";

export const STATUS: Record<Status, string> = {
  gap: "Gap", open: "Open", partial: "Partial", covered: "Covered", out_of_scope: "Out of scope",
};
const ORDER: Status[] = ["covered", "open", "partial", "gap", "out_of_scope"];

/** One mark per requirement. */
export function Coverage({ counts, style }: { counts: Counts; style?: CSSProperties }) {
  const marks = ORDER.flatMap((s) => Array<Status>(counts[s] ?? 0).fill(s));
  const label = ORDER.filter((s) => counts[s]).map((s) => `${counts[s]} ${STATUS[s].toLowerCase()}`).join(", ");
  return (
    <span className="coverage" role="img" aria-label={label} style={style}>
      {marks.map((s, i) => <i key={i} className={s} style={{ "--i": i } as CSSProperties} />)}
    </span>
  );
}

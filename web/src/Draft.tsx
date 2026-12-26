import type { Element, ElementContent, Root } from "hast";
import { memo, useEffect, useRef } from "react";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";

const ID = /\b(?:R-\d+|(?:REF|CV|MET|CERT)-[A-Z0-9]+|FIRM)\b/;
// With its brackets, so a line never breaks between them.
const CITED = /([[(]?\b(?:R-\d+|(?:REF|CV|MET|CERT)-[A-Z0-9]+|FIRM)\b[\])]?)/;

const textOf = (node: ElementContent): string =>
  node.type === "text" ? node.value : node.type === "element" ? node.children.map(textOf).join("") : "";

/** How much a block says besides ids; a line of the compliance matrix ("R-05: covered") says nothing. */
const says = (block: HTMLElement) => block.textContent!.replace(/\[[^\]]*\]/g, "").replace(/^\s*R-\d+: \w+/, "").trim().length;

const button = (text: string, id = text.match(ID)![0]): Element => ({
  type: "element",
  tagName: "button",
  properties: { type: "button", className: ["id"], "data-id": id, "aria-label": `${id.startsWith("R-") ? "Requirement" : "Evidence"} ${id}` },
  children: [{ type: "text", value: text }],
});

/** Turns the ids already in the text into buttons, and notes on each block which requirements it mentions. */
function linkIds() {
  const walk = (node: Root | Element) => {
    node.children = (node.children as ElementContent[]).flatMap((child): ElementContent[] => {
      if (child.type === "text") {
        return child.value.split(CITED).map((part, i) => (i % 2 ? button(part) : { type: "text", value: part }));
      }
      if (child.type === "element" && child.tagName !== "a" && child.tagName !== "code") {
        if (child.tagName === "p" || child.tagName === "li") {
          child.properties["data-requirements"] = (textOf(child).match(/\bR-\d+\b/g) ?? []).join(" ");
        }
        walk(child);
      }
      return [child];
    });
  };
  return walk;
}

const Text = memo(({ text }: { text: string }) => (
  <Markdown remarkPlugins={[remarkGfm]} rehypePlugins={[linkIds]}>{text}</Markdown>
));

export function Draft({ text, selected, onSelect }: { text: string; selected: string | null; onSelect: (id: string) => void }) {
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!selected) return;
    const blocks = [...ref.current!.querySelectorAll<HTMLElement>(`[data-requirements~="${selected}"]`)];
    // Drafts also list ids in summaries and matrices: the block that says the most answers the requirement.
    let answer = blocks.sort((a, b) => says(b) - says(a))[0];
    if (!answer) return;
    // Only ids: they tag what stands above them, usually a table.
    while (!says(answer) && answer.tagName === "P" && answer.previousElementSibling) answer = answer.previousElementSibling as HTMLElement;
    answer.classList.add("answer");
    const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
    answer.scrollIntoView({ behavior: calm ? "auto" : "smooth", block: "center" });
    return () => answer.classList.remove("answer");
  }, [selected, text]);

  return (
    <div ref={ref} className="prose" onClick={(e) => {
      const id = (e.target as HTMLElement).closest<HTMLElement>("[data-id]")?.dataset.id;
      if (id) onSelect(id);
    }}>
      <Text text={text} />
    </div>
  );
}

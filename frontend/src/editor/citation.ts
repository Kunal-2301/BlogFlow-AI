import { Node, mergeAttributes } from "@tiptap/core";

/** Inline, atomic citation chip: <span data-cite="S3">[S3]</span>. Not editable character-by-character, so markers can't be corrupted. */
export const Citation = Node.create({
  name: "citation", group: "inline", inline: true, atom: true, selectable: true,
  addAttributes() { return { key: { default: "S1", parseHTML: (el) => el.getAttribute("data-cite"), renderHTML: (a) => ({ "data-cite": a.key }) } }; },
  parseHTML() { return [{ tag: "span[data-cite]" }]; },
  renderHTML({ node, HTMLAttributes }) { return ["span", mergeAttributes(HTMLAttributes, { class: "cite", title: `Source ${node.attrs.key}` }), `[${node.attrs.key}]`]; },
});

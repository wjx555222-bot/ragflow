type MarkdownNode = { type: string; value?: string; url?: string; title?: string; children?: MarkdownNode[] };

export function remarkCitationLinks({ sourceCount, prefix }: { sourceCount: number; prefix: string }) {
  return (tree: MarkdownNode) => {
    if (!Number.isInteger(sourceCount) || sourceCount < 1 || !/^[a-zA-Z0-9_-]+$/.test(prefix)) return;
    const text = (value: string): MarkdownNode => ({ type: 'text', value });
    function replace(value: string): MarkdownNode[] {
      const output: MarkdownNode[] = [];
      let offset = 0;
      for (const match of value.matchAll(/\[([0-9]{1,6}(?:\s*[,，]\s*[0-9]{1,6})*)\]/g)) {
        output.push(text(value.slice(offset, match.index)), text('['));
        let inside = 0;
        for (const number of match[1].matchAll(/[0-9]{1,6}/g)) {
          output.push(text(match[1].slice(inside, number.index)));
          const index = Number(number[0]);
          output.push(index >= 1 && index <= sourceCount
            ? { type: 'link', url: `#${prefix}-${index}`, title: `查看原文片段 ${index}`, children: [text(number[0])] }
            : text(number[0]));
          inside = number.index! + number[0].length;
        }
        output.push(text(']'));
        offset = match.index! + match[0].length;
      }
      output.push(text(value.slice(offset)));
      return output;
    }
    function visit(node: MarkdownNode) {
      if (['code', 'inlineCode', 'link', 'linkReference'].includes(node.type) || !node.children) return;
      node.children = node.children.flatMap(child => {
        if (child.type === 'text') return replace(child.value ?? '');
        visit(child);
        return [child];
      });
    }
    visit(tree);
  };
}

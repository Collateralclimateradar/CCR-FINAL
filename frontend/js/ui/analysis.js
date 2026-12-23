// CCR — Safe display of generated text.
//
// The text uses light Markdown. Every part is inserted as text, never as HTML.

import { h } from '../core/dom.js';

const inline = (line) =>
  line.split(/(\*\*[^*]+\*\*)/).map((part) =>
    (/^\*\*[^*]+\*\*$/.test(part) ? h('strong', {}, part.slice(2, -2)) : part));

export function renderAnalysis(source) {
  const root = h('div', { class: 'analysis', dir: 'auto' });
  let list = null;

  for (const raw of String(source || '').split('\n')) {
    const line = raw.trim();
    const bullet = /^(?:[-*•]|\d+[.)])\s+(.*)$/.exec(line);
    const heading = /^#{1,6}\s+(.*)$/.exec(line);

    if (bullet) {
      if (!list) {
        list = h('ul', {});
        root.append(list);
      }
      list.append(h('li', {}, inline(bullet[1])));
      continue;
    }
    list = null;
    if (heading) root.append(h('h3', {}, inline(heading[1])));
    else if (line) root.append(h('p', {}, inline(line)));
  }
  return root;
}

// CCR — Icons. One stroke width, drawn in the current text color.

import { svg } from '../core/dom.js';

const PATHS = {
  menu: 'M4 7h16M4 12h16M4 17h16',
  close: 'M6 6l12 12M18 6L6 18',
  back: 'M15 5l-7 7 7 7',
};

export const icon = (name) =>
  svg('svg', { class: `icon icon--${name}`, viewBox: '0 0 24 24', 'aria-hidden': 'true' },
    svg('path', {
      d: PATHS[name], fill: 'none', stroke: 'currentColor', 'stroke-width': 2,
      'stroke-linecap': 'round', 'stroke-linejoin': 'round',
    }));

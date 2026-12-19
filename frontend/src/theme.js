// Theme plumbing. The choice is 'auto' | 'light' | 'lamplight', kept
// per-device in localStorage — appearance is a property of the screen being
// read on, not the account, so it never touches the server. index.html
// applies the stored choice inline before first paint (no flash of the wrong
// room); this module re-applies it when the reader changes it in settings,
// and follows the device across its own evening while the choice is 'auto'.

const KEY = 'curio-theme';
const PAPER = { light: '#F4F2EB', lamplight: '#1C1914' };

export function getThemeChoice() {
  try {
    const t = localStorage.getItem(KEY);
    return t === 'light' || t === 'lamplight' ? t : 'auto';
  } catch {
    return 'auto';
  }
}

function resolve(choice) {
  if (choice === 'light' || choice === 'lamplight') return choice;
  try {
    return matchMedia('(prefers-color-scheme: dark)').matches ? 'lamplight' : 'light';
  } catch {
    return 'light';
  }
}

export function applyTheme(choice = getThemeChoice()) {
  const t = resolve(choice);
  document.documentElement.dataset.theme = t;
  // The browser chrome (phone status bar, PWA title bar) follows the paper.
  const meta = document.querySelector('meta[name="theme-color"]');
  if (meta) meta.setAttribute('content', PAPER[t]);
}

export function setThemeChoice(choice) {
  try {
    localStorage.setItem(KEY, choice);
  } catch {
    /* private windows: the theme still applies, it just won't be remembered */
  }
  applyTheme(choice);
}

// Text size rides the same per-device rail as the theme. The choice names a
// scale factor that every font-size in curio.css multiplies by (they're all
// written calc(<px> * var(--fs, 1))) — type grows, layout holds still.
// index.html applies the stored choice inline before first paint.
const SIZE_KEY = 'curio-fontsize';

export const FONT_SIZES = [
  ['regular', 'Regular', 1],
  ['large', 'Large', 1.15],
  ['largest', 'Largest', 1.3],
];

// Large is the house default: readers who never touched the setting get it;
// Regular stays available as an explicit pick (stored like any other).
export function getFontSizeChoice() {
  try {
    const s = localStorage.getItem(SIZE_KEY);
    return FONT_SIZES.some(([id]) => id === s) ? s : 'large';
  } catch {
    return 'large';
  }
}

export function applyFontSize(choice = getFontSizeChoice()) {
  const row = FONT_SIZES.find(([id]) => id === choice);
  const scale = row ? row[2] : 1;
  // At 1 the property comes off entirely, so the stylesheet's own fallback
  // rules — nothing lingers in an inline style to fight future CSS.
  if (scale === 1) document.documentElement.style.removeProperty('--fs');
  else document.documentElement.style.setProperty('--fs', String(scale));
}

export function setFontSizeChoice(choice) {
  try {
    localStorage.setItem(SIZE_KEY, choice);
  } catch {
    /* private windows: the size still applies, it just won't be remembered */
  }
  applyFontSize(choice);
}

// While on 'auto', dusk on the device is dusk in Curio. Returns an unsubscribe.
export function watchSystemTheme() {
  let mq;
  try {
    mq = matchMedia('(prefers-color-scheme: dark)');
  } catch {
    return () => {};
  }
  const onChange = () => {
    if (getThemeChoice() === 'auto') applyTheme('auto');
  };
  // Older WebKit (the Pi-era iPads this serves) only has addListener.
  if (mq.addEventListener) mq.addEventListener('change', onChange);
  else if (mq.addListener) mq.addListener(onChange);
  return () => {
    if (mq.removeEventListener) mq.removeEventListener('change', onChange);
    else if (mq.removeListener) mq.removeListener(onChange);
  };
}

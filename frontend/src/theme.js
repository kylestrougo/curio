// Theme plumbing. The choice is 'auto' | 'light' | 'lamplight', kept
// per-device in localStorage — appearance is a property of the screen being
// read on, not the account, so it never touches the server. index.html
// applies the stored choice inline before first paint (no flash of the wrong
// room); this module re-applies it when the reader changes it in settings,
// and follows the device across its own evening while the choice is 'auto'.

const KEY = 'curio-theme';
const PAPER = { light: '#F4F2EB', lamplight: '#201B12' };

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

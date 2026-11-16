// Voice plumbing for read-aloud. The Web Speech API's default voice is
// usually the oldest, most robotic one on the device; nearly every device
// carries better ones (iOS "Enhanced" Siri voices, Edge "… Natural" neural
// voices, Chrome/Android's Google voices) but only uses them when asked by
// name. So: a heuristic picks the best English voice available here, and a
// per-device choice in localStorage (like the theme) overrides it. Nothing
// about any of this touches the server.

const KEY = 'curio-voice'; // a voiceURI, or 'auto'

const supported =
  typeof window !== 'undefined' &&
  'speechSynthesis' in window &&
  'SpeechSynthesisUtterance' in window;

// Voices load asynchronously (Chrome fires voiceschanged; some engines just
// need one getVoices() poke). Calls cb(voices) immediately when they're
// already there, else once when they arrive. Returns an unsubscribe.
export function onVoicesReady(cb) {
  if (!supported) return () => {};
  const now = window.speechSynthesis.getVoices();
  if (now.length) {
    cb(now);
    return () => {};
  }
  const onChange = () => cb(window.speechSynthesis.getVoices());
  if (window.speechSynthesis.addEventListener) {
    window.speechSynthesis.addEventListener('voiceschanged', onChange);
    return () => window.speechSynthesis.removeEventListener('voiceschanged', onChange);
  }
  window.speechSynthesis.onvoiceschanged = onChange;
  return () => {
    if (window.speechSynthesis.onvoiceschanged === onChange) {
      window.speechSynthesis.onvoiceschanged = null;
    }
  };
}

// Why these fragments: "natural" marks Edge's neural voices, "enhanced" and
// "premium" the downloaded Apple ones, "google" the Chrome/Android set, and
// the names are Apple's better built-ins. Fragments rather than an exact
// allowlist because device voice catalogs churn; an unknown catalog simply
// scores flat and we fall back toward the default — today's behavior.
function rankVoice(v) {
  const n = (v.name || '').toLowerCase();
  let score = 0;
  if (n.includes('natural')) score += 40;
  if (n.includes('enhanced') || n.includes('premium')) score += 30;
  if (n.includes('google')) score += 20;
  if (/samantha|ava|daniel|karen|moira|serena|allison/.test(n)) score += 15;
  if (v.localService) score += 5;
  if (v.default) score += 1;
  return score;
}

// The device's English voices, best-ranked first.
export function englishVoices() {
  if (!supported) return [];
  return window.speechSynthesis
    .getVoices()
    .filter((v) => /^en[-_]?/i.test(v.lang || ''))
    .sort((a, b) => rankVoice(b) - rankVoice(a));
}

export function getVoiceChoice() {
  try {
    return localStorage.getItem(KEY) || 'auto';
  } catch {
    return 'auto';
  }
}

export function setVoiceChoice(uri) {
  try {
    localStorage.setItem(KEY, uri);
  } catch {
    /* private windows: the pick still works this session, just isn't kept */
  }
}

// The voice to actually speak with: the stored choice if that voice still
// exists on this device, else the best-ranked English voice, else null —
// and null means "leave the utterance's voice unset", the engine default.
export function resolveVoice() {
  const voices = englishVoices();
  if (!voices.length) return null;
  const choice = getVoiceChoice();
  if (choice !== 'auto') {
    const kept = voices.find((v) => v.voiceURI === choice);
    if (kept) return kept;
  }
  return voices[0];
}

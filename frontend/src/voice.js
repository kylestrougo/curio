// Voice plumbing for read-aloud. The house voice is Tessa (Apple's en-ZA
// voice) — the same voice for everyone, everywhere she exists. On devices
// without her, a heuristic picks the best English voice available instead:
// the Web Speech API's default is usually the oldest, most robotic one, and
// nearly every device carries better ones (iOS "Enhanced" Siri voices, Edge
// "… Natural" neural voices, Chrome/Android's Google voices) but only uses
// them when asked by name. Nothing about any of this touches the server.

const supported =
  typeof window !== 'undefined' &&
  'speechSynthesis' in window &&
  'SpeechSynthesisUtterance' in window;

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
function englishVoices() {
  if (!supported) return [];
  return window.speechSynthesis
    .getVoices()
    .filter((v) => /^en[-_]?/i.test(v.lang || ''))
    .sort((a, b) => rankVoice(b) - rankVoice(a));
}

// The voice to actually speak with: Tessa (en-ZA) wherever she exists —
// preferring her enhanced/premium build when the device has several — else
// the best-ranked English voice, else null, which means "leave the
// utterance's voice unset", the engine default.
export function resolveVoice() {
  if (!supported) return null;
  const tessas = window.speechSynthesis
    .getVoices()
    .filter((v) => /tessa/i.test(v.name || '') && /^en[-_]?za/i.test(v.lang || ''));
  if (tessas.length) return tessas.sort((a, b) => rankVoice(b) - rankVoice(a))[0];
  const voices = englishVoices();
  return voices.length ? voices[0] : null;
}

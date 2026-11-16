import { useEffect, useRef, useState } from 'react';
import { resolveVoice } from '../voice.js';

// Read the page aloud with the browser's own voices — on-device, free, no
// network, no quota. One utterance per paragraph: some engines go quiet
// partway through very long utterances, and paragraph-sized pieces also make
// Stop feel immediate. Hidden entirely where speechSynthesis doesn't exist.
const supported =
  typeof window !== 'undefined' &&
  'speechSynthesis' in window &&
  'SpeechSynthesisUtterance' in window;

function SpeakerIcon() {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <path d="M11 5 6 9H3v6h3l5 4V5z" />
      <path d="M15.5 8.5a5 5 0 0 1 0 7" />
      <path d="M18.5 5.5a9 9 0 0 1 0 13" />
    </svg>
  );
}

export default function ReadAloud({ title, texts }) {
  const [speaking, setSpeaking] = useState(false);
  // Cancelling fires late onend/onerror events from the dead utterances; the
  // generation counter keeps a stale callback from silencing a fresh read.
  const genRef = useRef(0);

  function stop() {
    genRef.current++;
    try {
      window.speechSynthesis.cancel();
    } catch {
      /* some engines throw on cancel-with-nothing-queued; nothing to do */
    }
    setSpeaking(false);
  }

  // A new page — or leaving this one — silences the old read mid-sentence.
  useEffect(() => {
    return () => {
      if (supported) stop();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [title]);

  function start() {
    const pieces = [title, ...(texts || [])]
      .map((t) =>
        String(t || '')
          .replace(/\[\[|\]\]/g, '') // term markers are for eyes, not voices
          .trim()
      )
      .filter(Boolean);
    if (!pieces.length) return;
    stop(); // clear anything queued, bump the generation
    const gen = genRef.current;
    // Resolved once per read, not per paragraph — one page, one voice.
    const voice = resolveVoice();
    setSpeaking(true);
    pieces.forEach((piece, i) => {
      const u = new SpeechSynthesisUtterance(piece);
      if (voice) {
        u.voice = voice;
        u.lang = voice.lang;
      }
      u.rate = 0.95; // a touch slower reads prose better than the default clip
      if (i === pieces.length - 1) {
        u.onend = () => {
          if (genRef.current === gen) setSpeaking(false);
        };
      }
      u.onerror = () => {
        if (genRef.current === gen) setSpeaking(false);
      };
      window.speechSynthesis.speak(u);
    });
  }

  if (!supported) return null;
  return (
    <button
      className={'listen' + (speaking ? ' on' : '')}
      onClick={() => (speaking ? stop() : start())}
      aria-label={speaking ? 'Stop reading aloud' : 'Read this page aloud'}
      title={speaking ? 'Stop' : 'Read aloud'}
    >
      <SpeakerIcon />
    </button>
  );
}

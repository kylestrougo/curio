// One door card, every size. A card holds an optional topic word and the
// title — nothing else: no kind labels, no counts (a firm redesign rule).
// Each card wears one of four topic tints, picked by a stable hash of its
// topic (or its own label), so a topic always comes back in the same colour
// and neighbouring cards differ. `variant` picks the size: small (default),
// tall, compact, shelf-s, shelf-l, hero, next-hero — plus the `wide`
// modifier for a grid card spanning both columns.
export const KIND_WORD = { fact: 'Fact', question: 'Question', topic: 'Path' };

const TINTS = ['t-gold', 't-blue', 't-sage', 't-clay'];

export function tintOf(key) {
  const s = String(key || '');
  let h = 0;
  for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) >>> 0;
  return TINTS[h % TINTS.length];
}

export default function Door({
  label,
  type = 'topic', // kept in the call signature: the type still rides the API, it just isn't shown
  topic,
  variant = 'small',
  eyebrow,
  cta,
  tint,
  onClick,
  wild = false,
  style,
  tour,
}) {
  void type;
  const cls = ['door', variant, wild ? 'wild' : tint || tintOf(topic || label)].join(' ');
  return (
    <button className={cls} onClick={onClick} style={style} data-tour={tour}>
      <span className="dr-head">
        {eyebrow && <span className="ey-door">{eyebrow}</span>}
        {topic && <span className="topic">{topic}</span>}
        <span className="lbl">{label}</span>
      </span>
      {cta && <span className="open-btn">{cta}</span>}
    </button>
  );
}

export const KIND_WORD = { fact: 'Fact', question: 'Question', topic: 'Path' };

export default function Door({ label, type = 'topic', kindLabel, onClick, wild = false, style, tour }) {
  return (
    <button className={'door ' + (wild ? 'wild' : type)} onClick={onClick} style={style} data-tour={tour}>
      <span className="kind">{kindLabel || KIND_WORD[type] || 'Path'}</span>
      <span className="lbl">{label}</span>
    </button>
  );
}

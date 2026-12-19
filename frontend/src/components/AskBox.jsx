export default function AskBox({
  value,
  onChange,
  onSubmit,
  placeholder,
  action = 'Go',
  disabled = false,
  round = false, // the ask bar's send button: a round gold circle with an up arrow
  style,
  tour,
}) {
  return (
    <div className="ask" style={style} data-tour={tour}>
      <input
        value={value}
        onChange={(e) => onChange(e.target.value)}
        onKeyDown={(e) => e.key === 'Enter' && onSubmit()}
        placeholder={placeholder}
        aria-label={placeholder}
      />
      <button onClick={onSubmit} disabled={disabled || !value.trim()} aria-label={action} title={action}>
        {round ? (
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <path d="M12 19V5M5 12l7-7 7 7" />
          </svg>
        ) : (
          action
        )}
      </button>
    </div>
  );
}

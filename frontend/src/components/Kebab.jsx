import { useEffect, useRef, useState } from 'react';

/* One dropdown for the whole app: the header's account menu and the page's
   ⋯ overflow both render through here, so open/close behavior (outside
   click, Escape, close-on-choose) can never drift apart. */
export default function Kebab({
  buttonClass,
  buttonContent,
  buttonTitle,
  header, // optional identity line pinned above the items (not a button)
  items, // [{ key, label, icon?, onClick, disabled? } | { key, sep:true }]
  align = 'right',
}) {
  const [open, setOpen] = useState(false);
  const rootRef = useRef(null);

  useEffect(() => {
    if (!open) return;
    const onDown = (e) => {
      if (rootRef.current && !rootRef.current.contains(e.target)) setOpen(false);
    };
    const onKey = (e) => {
      if (e.key === 'Escape') setOpen(false);
    };
    document.addEventListener('pointerdown', onDown);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('pointerdown', onDown);
      document.removeEventListener('keydown', onKey);
    };
  }, [open]);

  return (
    <div className="menu-root" ref={rootRef}>
      <button
        type="button"
        className={buttonClass}
        title={buttonTitle}
        aria-haspopup="menu"
        aria-expanded={open}
        onClick={() => setOpen((o) => !o)}
      >
        {buttonContent}
      </button>
      {open && (
        <div className={'menu-pop' + (align === 'left' ? ' left' : '')} role="menu">
          {header && <div className="menu-id">{header}</div>}
          {items.filter(Boolean).map((it) =>
            it.sep ? (
              <div className="menu-sep" key={it.key} />
            ) : (
              <button
                type="button"
                key={it.key}
                className="menu-item"
                role="menuitem"
                disabled={it.disabled}
                onClick={() => {
                  setOpen(false);
                  it.onClick();
                }}
              >
                {it.icon}
                {it.label}
              </button>
            )
          )}
        </div>
      )}
    </div>
  );
}

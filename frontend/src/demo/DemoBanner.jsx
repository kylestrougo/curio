import { exitDemo } from './demoMode.js';

// The in-app demo's seatbelt: a quiet strip saying none of this is real,
// with the way back out. The public demo build doesn't need it — there is
// no real account behind it to go back to.
export default function DemoBanner() {
  return (
    <div className="demo-banner">
      <span>Demo — sample content, your account untouched.</span>
      <button className="linkbtn" onClick={exitDemo}>
        Exit demo
      </button>
    </div>
  );
}

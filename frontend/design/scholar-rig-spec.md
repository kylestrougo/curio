# The Scholar — approved design + rigging spec (2026-12-18)

USER-APPROVED design: frontend/design/scholar-reference.html (8 mood cells;
SVG defs #b body, #h head, #bk book two-mitt, #bk1 book one-mitt).
Approval came with: vector puppet (hand-built SVG, NOT generated raster,
NOT the photo cameo), cross-eyed default, no mouth, buried in green book,
chunky outward sneakers, wild tufts, pencil behind ear.
Palette: ink #26211A, cream #F5EEDD, book brass #A9781F (in-app: var(--brass)), pages #F7F2E4,
pencil #E8A33D. In-app: consider tokens (--ink-ish) later; approved look
uses these literals.

Rig = rewrite frontend/src/components/Scholar.jsx to render inline SVG
(no more /mascot/*.png, no mask, no frame probe):
- One <svg> with the shared body/head/book; per-mood overlays = the exact
  pupil/brow/lid/extra paths from the reference cells (curious, awed,
  amused, eerie, puzzled, triumphant, drowsy, blink).
- Moods animate live: pupils are <circle> elements whose cx/cy transition
  (CSS transition on transform) — eyes genuinely look around; blink swaps
  pupils for lid paths 160ms on the jittered 4-7s timer (any mood now,
  it's the same eyes).
- Events keep current contract: right->triumphant+bounce, wrong->puzzled+
  settle, streak->triumphant+bounce, sleep->drowsy(+Zs, head nod-off).
- Keep: props {mood, move, realm, event, size, still}; MOVES/MOOD_PLAY
  maps; data-mood/data-move/data-event attrs (e2e depends on them);
  mascotOn()/setMascotOn; reduced-motion; perform-once (stillLocked).
- MOTION RULE (user, 2026-12-19): only page turns, hand, head, and eye
  movements. The svg root never animates — no rotate/scale/slide of the
  body, no entrances. CSS move classes (sch-peer/shiver/bounce/nod on the
  root) select a recurring HEAD gesture via `.sch-X .sch-head`; settle and
  sch-still mean the plain head sway.
- DELETE: frames probe (probeFrames/framesState), frameUrl, mask markup;
  frontend/public/mascot/*.png after swap; .scholar img-specific CSS
  (border-radius ring, lamplight filter) -> replace with svg sizing.
  Scholar renders at any size prop; keep aria-hidden alt-less.
- Placements/tests unchanged (Page title-row plate-slot + fallback seat,
  StagedLoading, streaming skeleton, Quiz reveal/intro/end, Settings
  preview; visual-e2e asserts data-mood=eerie data-move=bounce).
- Verify: build, check:tour 33, tour e2e 16, visual e2e, screenshots incl
  lamplight; commit + triple push (branch claude/new-project-setup-jumgwv,
  main, v2); frontend-only -> Pi pickup is plain git pull.
Also: style-options child session work is OBSOLETE (raster chibi path
dropped); remove frontend/public/mascot-candidates/ if present on branch.

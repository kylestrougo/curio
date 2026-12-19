// ─────────────────────────────────────────────────────────────
// The tour's screenplay: 15 scenes over the scripted demo wander
// (ELIZA → the Turing test → double back → the AI winters).
//
// Each step: an eyebrow label, callout text (**bold** marks the key point),
// a target (CSS selector, with an optional text match and 'last' pick), and
// an optional `before(ctx)` that drives the app — clicking real elements
// where possible so the demo exercises the same handlers a reader would.
//
// ctx: { w() → latest useWander api, click, setInput, waitFor, waitUntil,
// pause }. A step whose target never appears is skipped, not fatal — the
// tour must degrade, never hang.
// ─────────────────────────────────────────────────────────────

const ELIZA_DOOR = 'The chatbot that fooled its users';

export const TOUR_STEPS = [
  {
    id: 'hand',
    eyebrow: 'The hand',
    text:
      'Every visit deals a **fresh hand of doors, written live by a language model**. ' +
      'No feed, no ranking — just starting points.',
    target: { sel: '[data-tour="doors"]' },
    async before(ctx) {
      ctx.w().goToCrumb(-1);
      // Let the scripted hand swap in before the spotlight lands on it.
      // (The ELIZA door leads the hand, so it sits in the hero card above
      // this mosaic — any door here means the deal has landed.)
      await ctx.waitFor('[data-tour="doors"] .door', { timeout: 9000 }).catch(() => {});
    },
  },
  {
    id: 'topical',
    eyebrow: 'The topical doors',
    text:
      "Two doors in every hand **grow from interests you've saved** — this one came from " +
      "'how machines learn.'",
    target: { sel: '[data-tour="door-topical"]' },
  },
  {
    id: 'ask',
    eyebrow: 'The ask box',
    text: 'Or ignore the hand and **start anywhere**.',
    target: { sel: '[data-tour="askbox"]' },
  },
  {
    id: 'open',
    eyebrow: 'Opening a door',
    text:
      'On the real thing, this moment is **live**: a **Raspberry Pi on a bookshelf** asks a ' +
      'language model for a page that has **never existed before**.',
    target: { sel: '.page .title-row' },
    async before(ctx) {
      ctx.w().openPage(ELIZA_DOOR, 'fact', true);
      await ctx.waitFor('.page p.blurb', { text: 'pattern matching', timeout: 20000 });
    },
  },
  {
    id: 'blurb',
    eyebrow: 'The blurb',
    text:
      '**Two tight sentences**, never a wall of text. The underlined terms are **doors too** — ' +
      'tap one and the trail branches.',
    target: { sel: '.page p.blurb' },
  },
  {
    id: 'deeper',
    eyebrow: 'Going deeper',
    text: 'Pages start shallow on purpose. **Depth is one tap away.**',
    target: { sel: '.page .blurb.deeper' },
    async before(ctx) {
      await ctx.click('.more-inline');
      await ctx.waitUntil(
        () =>
          document.querySelector('.page .blurb.deeper') &&
          !document.querySelector('.page .blurb.deeper.streaming'),
        20000
      );
    },
  },
  {
    id: 'lens',
    eyebrow: 'The lenses',
    text:
      'Or **turn the page**: why it matters, whose story this is, the bigger picture. Through ' +
      "**'The person'**, ELIZA becomes Joseph Weizenbaum.",
    target: { sel: '.page .blurb.deeper', pick: 'last' },
    async before(ctx) {
      await ctx.click('.lens[data-lens="person"]');
      await ctx.waitUntil(
        () =>
          document.querySelectorAll('.page .blurb.deeper').length >= 2 &&
          !document.querySelector('.page .blurb.deeper.streaming'),
        20000
      );
    },
  },
  {
    id: 'qa',
    eyebrow: 'Ask the page',
    text: 'The page **takes questions** — answers stay pinned where you asked them.',
    target: { sel: '.qa-list' },
    async before(ctx) {
      await ctx.setInput('.askbar .ask input', 'Did ELIZA actually understand anything?');
      await ctx.click('.askbar .ask button');
      await ctx.waitUntil(
        () =>
          document.querySelector('.qa-list .qa .a') &&
          !document.querySelector('.qa-list .qa .a.streaming'),
        20000
      );
    },
  },
  {
    id: 'wiki',
    eyebrow: 'The grounding check',
    text:
      'Generated prose is **checked against reality**: a matching Wikipedia article surfaces ' +
      'right here. **No match, no card.**',
    target: { sel: '.wiki-card' },
    async before(ctx) {
      await ctx.waitFor('.wiki-toggle', { timeout: 10000 });
      if (!document.querySelector('.wiki-fold.open')) await ctx.click('.wiki-toggle');
      await ctx.waitFor('.wiki-fold.open .wiki-drop', { timeout: 4000 }).catch(() => {});
    },
  },
  {
    id: 'next',
    eyebrow: 'Where to next',
    text:
      'Doors onward are **grown from the page you are standing on** — a wander is the shape of ' +
      'your own attention.',
    target: { sel: '.page .doors' },
  },
  {
    id: 'page2',
    eyebrow: 'Page two',
    text:
      "Two taps in, each page **grown from the one before**. But suppose this thread isn't " +
      'the one…',
    target: { sel: '.page p.blurb' },
    async before(ctx) {
      // Walk through the Turing door and let page two actually land on
      // screen — skipping past it read as the tour jumping a page.
      await ctx.click('.page .doors .door', 'imitation game');
      await ctx.waitFor('.page p.blurb', { text: 'teletype', timeout: 20000 });
    },
  },
  {
    id: 'fork',
    eyebrow: 'Doubling back',
    text: '**Double back** anytime from the Trail map. Nothing is lost — the **trail forks**.',
    target: { sel: '.page p.blurb' },
    async before(ctx) {
      // Double back to ELIZA (the first stop) and open a different door —
      // the map scene inherits a real fork.
      ctx.w().goToCrumb(0);
      await ctx.waitFor('.page p.blurb', { text: 'pattern matching', timeout: 8000 });
      await ctx.pause(700);
      await ctx.click('.page .doors .door', 'winter that froze');
      await ctx.waitFor('.page p.blurb', { text: 'nuclear winter', timeout: 20000 });
    },
  },
  {
    id: 'map',
    eyebrow: 'The trail map',
    text:
      "The whole wander, **drawn as a map — yours, not an algorithm's**. Tap any stop to pick " +
      'up from there.',
    target: { sel: '.map-view svg' },
    async before(ctx) {
      ctx.w().setView('map');
      await ctx.waitFor('.map-view svg', { timeout: 8000 });
    },
  },
  {
    id: 'atlas',
    eyebrow: 'The atlas',
    text:
      '**Every page you have ever read**, a dot on a world of eight territories. The fog is ' +
      '**invitation**.',
    target: { sel: '.atlas svg' },
    async before(ctx) {
      ctx.w().setView('atlas');
      await ctx.waitFor('.atlas svg', { timeout: 10000 });
    },
  },
  {
    id: 'settings',
    eyebrow: 'Settings & the daily email',
    text:
      'Saved interests steer the topical doors — and, if you want, a **daily email of doors**. ' +
      '**No tracking of any kind.**',
    target: { sel: '[data-tour="interests"]' },
    async before(ctx) {
      ctx.w().setView('settings');
      await ctx.waitFor('[data-tour="interests"]', { timeout: 8000 });
    },
  },
  {
    id: 'finale',
    eyebrow: 'That’s Curio',
    text:
      '**No feed, no algorithm — a $35 computer and your own curiosity.** ' +
      'The doors are yours now.',
    target: null, // centered card, custom buttons
    async before(ctx) {
      ctx.w().goToCrumb(-1);
      await ctx.pause(300);
    },
  },
];

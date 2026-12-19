// ─────────────────────────────────────────────────────────────
// The demo's canned world: an AI-themed hand of doors, a scripted wander
// (ELIZA → the Turing test → back → the AI winters), and enough side pages
// that free exploration doesn't fall off a cliff two taps in. Every factual
// claim here is real and checkable — the demo may be canned, but it is not
// made up.
// ─────────────────────────────────────────────────────────────

// Mirror of labelKey in useWander.js / label_key in backend prompts.py.
export function labelKey(label) {
  return String(label)
    .replace(/’/g, "'")
    .toLowerCase()
    .split(/\s+/)
    .filter(Boolean)
    .join(' ')
    .replace(/[?.! ]+$/, '');
}

export const DEMO_USER = { id: 'demo', email: 'demo@curio', role: 'reader' };

export const DEMO_TOPICS = ['artificial intelligence', 'the history of computing', 'how machines learn'];

// ── Doors ────────────────────────────────────────────────────
// /api/seeds answers from this list, in order, minus the exclude list — so
// the first hand is always the scripted one: the ELIZA door leads, and the
// home grid folds the two topical doors in at slots 2 and 4.

export const GENERAL_DOORS = [
  { label: 'The chatbot that fooled its users', type: 'fact' },
  { label: 'Can a computer be creative?', type: 'question' },
  { label: 'The machine that beat Kasparov', type: 'fact' },
  { label: 'Why we see minds where there are none', type: 'topic' },
  { label: 'Could a chatbot be your therapist?', type: 'question' },
  { label: 'The winter that froze AI research', type: 'fact' },
  { label: 'The imitation game Turing proposed', type: 'fact' },
  { label: 'The room that speaks Chinese', type: 'question' },
  { label: 'The summer AI was given its name', type: 'fact' },
  { label: 'Why neural networks are black boxes', type: 'topic' },
  { label: 'How a computer learned to bluff at poker', type: 'fact' },
  { label: 'Why CAPTCHAs are a Turing test', type: 'topic' },
];

export const TOPICAL_DOORS = [
  { label: 'How a neural net learns from its mistakes', type: 'topic' },
  { label: 'The women who programmed ENIAC', type: 'fact' },
  { label: 'What backpropagation actually does', type: 'topic' },
  { label: 'The first bug was an actual moth', type: 'fact' },
  { label: 'When computers were people with pencils', type: 'fact' },
  { label: 'Why machines learn from examples, not rules', type: 'topic' },
  { label: 'The punch cards that ran a century', type: 'fact' },
  { label: 'What does it mean to train a model?', type: 'question' },
];

// Territory deals on the atlas ("open doors here").
export const REALM_DOORS = {
  technology: [
    { label: 'Why neural networks are black boxes', type: 'topic' },
    { label: 'What backpropagation actually does', type: 'topic' },
    { label: 'Why CAPTCHAs are a Turing test', type: 'topic' },
    { label: 'What does it mean to train a model?', type: 'question' },
  ],
  history: [
    { label: 'The summer AI was given its name', type: 'fact' },
    { label: 'The women who programmed ENIAC', type: 'fact' },
    { label: 'The first bug was an actual moth', type: 'fact' },
    { label: 'When computers were people with pencils', type: 'fact' },
  ],
  mind: [
    { label: 'Why we see minds where there are none', type: 'topic' },
    { label: 'The room that speaks Chinese', type: 'question' },
    { label: 'Could a chatbot be your therapist?', type: 'question' },
    { label: 'Can a computer be creative?', type: 'question' },
  ],
};

// ── Pages ────────────────────────────────────────────────────
// Keyed by labelKey(label). Shape mirrors what /api/page returns, plus the
// demo-only fields: `more` is the queue "Tell me more" consumes, `lenses`
// answers the three lens buttons, `qa` maps scripted questions to answers,
// `wiki` is the grounding footnote.

export const PAGES = {};

function page(p) {
  PAGES[labelKey(p.title)] = p;
  for (const alias of p.aliases || []) PAGES[labelKey(alias)] = p;
}

page({
  title: 'The chatbot that fooled its users',
  realm: 'technology',
  blurb:
    'In 1966, an MIT program called ELIZA held typed conversations using simple pattern matching, ' +
    'bouncing each sentence back as a gentle question. Its creator was alarmed when users — his own ' +
    'secretary included — began confiding in it.',
  terms: ['pattern matching', 'MIT'],
  buttons: [
    { label: 'The imitation game Turing proposed', type: 'fact' },
    { label: 'Why we see minds where there are none', type: 'topic' },
    { label: 'Could a chatbot be your therapist?', type: 'question' },
    { label: 'The winter that froze AI research', type: 'fact' },
    { label: 'The room that speaks Chinese', type: 'question' },
  ],
  more: [
    "ELIZA's best-known script, DOCTOR, imitated a Rogerian psychotherapist — a style that answers " +
      'statements with questions, which is exactly what simple pattern rules can do. The illusion worked ' +
      'so well that people asked to be left alone with the program, a reaction now called the [[ELIZA effect]].',
  ],
  lenses: {
    person:
      'Joseph Weizenbaum built ELIZA to show how shallow machine conversation was — then spent the rest ' +
      "of his career warning against the thing he'd made. His 1976 book Computer Power and Human Reason " +
      'argued that some decisions should never be handed to machines, however capable.',
    argument:
      'Two hundred lines of pattern matching were enough to earn real confidences — that is the stake ' +
      'ELIZA exposed, and it has only grown: millions now tell therapy apps and AI companions things ' +
      'they tell no one else. Every rule about what chatbots may do — in medicine, in grief, with ' +
      "children — answers what Weizenbaum's secretary did in 1966.",
    zoom:
      'ELIZA sits at the head of a long line: every chatbot since — scripted or neural — has traded on ' +
      'the same human reflex to meet language with trust. The modern systems are incomparably more ' +
      "capable, but the question ELIZA raised hasn't moved: the conversation feels mutual, and isn't.",
  },
  qa: [
    {
      q: 'Did ELIZA actually understand anything?',
      a:
        'No — it matched keywords and reassembled your own words from templates. When nothing matched, it ' +
        "fell back on stock phrases like 'Tell me more about that.' The understanding was supplied " +
        'entirely by the human reading it.',
    },
  ],
  wiki: {
    found: true,
    title: 'ELIZA',
    extract:
      'ELIZA is an early natural language processing computer program developed from 1964 to 1966 at MIT ' +
      'by Joseph Weizenbaum. Created to explore communication between humans and machines, ELIZA ' +
      'simulated conversation by using pattern matching and substitution methodology.',
    url: 'https://en.wikipedia.org/wiki/ELIZA',
    thumb: null,
  },
});

page({
  title: 'The imitation game Turing proposed',
  realm: 'technology',
  blurb:
    "Alan Turing sidestepped 'Can machines think?' by proposing a game: if a judge chatting by teletype " +
    "can't tell the machine from the human, the question answers itself. Seventy-five years later, " +
    'chatbots pass casual versions daily — and the argument over what that proves has never ended.',
  terms: ['Alan Turing', 'teletype'],
  buttons: [
    { label: 'The room that speaks Chinese', type: 'question' },
    { label: 'Why CAPTCHAs are a Turing test', type: 'topic' },
    { label: 'The machine that beat Kasparov', type: 'fact' },
    { label: 'What Turing did at Bletchley Park', type: 'fact' },
    { label: 'Can a computer be creative?', type: 'question' },
  ],
  more: [
    "Turing published the game in his 1950 paper 'Computing Machinery and Intelligence', predicting " +
      'that by the year 2000 machines would fool an average questioner about 30 percent of the time. He ' +
      'also catalogued nine objections to thinking machines and answered each — several of which are ' +
      'still being argued today.',
  ],
  lenses: {
    person:
      'Turing wrote the paper at Manchester, after a war spent breaking the Enigma ciphers at Bletchley ' +
      'Park — work that stayed secret long past his death in 1954. The man who asked whether machines ' +
      'could think was prosecuted in 1952 for being gay; Britain pardoned him only in 2013.',
    argument:
      'The stakes stopped being philosophical the moment passing became routine: a machine that cannot ' +
      'be told from a person can also astroturf a debate, run a romance scam, or flood a comment ' +
      'section. Whether the text you read online was written by anyone at all is now a live question — ' +
      'and the imitation game is why we knew to ask it.',
    zoom:
      'The test outgrew the paper: it became a cultural shorthand for the line between person and ' +
      'machine, from science fiction to CAPTCHA boxes — which are literally reversed Turing tests, ' +
      'humans proving themselves to software.',
  },
  wiki: {
    found: true,
    title: 'Turing test',
    extract:
      'The Turing test, originally called the imitation game by Alan Turing in 1950, is a test of a ' +
      "machine's ability to exhibit intelligent behaviour equivalent to that of a human.",
    url: 'https://en.wikipedia.org/wiki/Turing_test',
    thumb: null,
  },
});

page({
  title: 'The winter that froze AI research',
  realm: 'history',
  blurb:
    'Twice — in the mid-1970s and again around 1990 — AI funding collapsed when grand promises met ' +
    "modest results. Researchers call these freezes AI winters, a chill borrowed from 'nuclear winter' " +
    'by scientists who had lived through the first and saw the second coming.',
  terms: ['AI winters'],
  buttons: [
    { label: 'The report that killed British AI', type: 'fact' },
    { label: 'What expert systems promised', type: 'topic' },
    { label: 'The summer AI was given its name', type: 'fact' },
    { label: 'How deep learning thawed the ice', type: 'topic' },
    { label: 'Why neural networks are black boxes', type: 'topic' },
  ],
  more: [
    "The first frost followed the 1973 Lighthill Report, which told the British government that AI's " +
      'grandest claims had failed to deliver; American funders drew the same conclusion. The second came ' +
      'when the 1980s boom in expert systems — hand-built rulebooks sold as corporate intelligence — ' +
      'collapsed under its own maintenance costs.',
  ],
  lenses: {
    person:
      'At the 1984 meeting of the American Association for Artificial Intelligence, Roger Schank and ' +
      'Marvin Minsky — veterans of the first collapse — warned that the boom around them would break ' +
      "within years. The debate they started gave 'AI winter' its name, and they were right.",
    argument:
      'Twice, the gap between promise and delivery erased a decade of funding and careers — which is ' +
      'why the winters matter to anyone whose job, savings, or research now rides on AI. The ' +
      "trillion-dollar question about today's boom — is this time different? — can only be answered by " +
      'knowing what, exactly, went wrong the last two times.',
    zoom:
      "Boom, promise, disillusion, freeze: AI's funding history is a textbook hype cycle, and people " +
      "who lived through a winter hear its vocabulary — 'this time is different' — in every boom since, " +
      'including the current one.',
  },
  wiki: {
    found: true,
    title: 'AI winter',
    extract:
      'In the history of artificial intelligence, an AI winter is a period of reduced funding and ' +
      'interest in artificial intelligence research. The field has experienced several hype cycles, ' +
      'followed by disappointment and criticism, followed by funding cuts.',
    url: 'https://en.wikipedia.org/wiki/AI_winter',
    thumb: null,
  },
});

page({
  title: 'Can a computer be creative?',
  realm: 'mind',
  blurb:
    "In 2016, AlphaGo's move 37 against Lee Sedol broke centuries of Go doctrine — professional " +
    'commentators first called it a mistake, then a masterpiece. Whether that counts as creativity or ' +
    'very fast search is a live argument, and it turns on what we think our own creativity is.',
  terms: ['AlphaGo', 'Lee Sedol'],
  buttons: [
    { label: 'The machine that beat Kasparov', type: 'fact' },
    { label: 'How a neural net learns from its mistakes', type: 'topic' },
    { label: 'Can a machine write music?', type: 'question' },
    { label: 'What makes an idea original?', type: 'question' },
    { label: 'The room that speaks Chinese', type: 'question' },
  ],
  more: [
    'Ada Lovelace saw this argument coming in 1843: the Analytical Engine, she wrote, has no ' +
      'pretensions to originate anything — it does whatever we know how to order it to perform. Turing ' +
      'answered her a century later: perhaps originality is just surprise, and machines surprise their ' +
      'makers constantly.',
  ],
});

page({
  title: 'The machine that beat Kasparov',
  realm: 'history',
  blurb:
    "In May 1997, IBM's Deep Blue beat world chess champion Garry Kasparov over six games — the first " +
    'defeat of a reigning champion by a machine under tournament conditions. Kasparov left convinced ' +
    'one inexplicable move hid a human hand; it was later traced to a bug.',
  terms: ['Deep Blue', 'Garry Kasparov'],
  buttons: [
    { label: 'How many moves ahead can a computer see?', type: 'question' },
    { label: 'The chess automaton that hid a human', type: 'fact' },
    { label: 'Can a computer be creative?', type: 'question' },
    { label: 'The imitation game Turing proposed', type: 'fact' },
    { label: 'Why Go was harder than chess', type: 'topic' },
  ],
  more: [
    'Deep Blue examined up to 200 million positions a second — brute force sharpened by hand-tuned ' +
      'chess knowledge, nothing like how Kasparov, or AlphaGo two decades later, chose a move. IBM ' +
      'retired the machine immediately after the match, declining a rematch, which Kasparov resented ' +
      'for years.',
  ],
});

page({
  title: 'How a neural net learns from its mistakes',
  realm: 'technology',
  blurb:
    'A neural network learns the way a marksman zeroes a rifle: fire, measure the miss, nudge every ' +
    'sight a hair in the direction that would have shrunk it, repeat a million times. The nudging rule ' +
    '— backpropagation — is calculus, not insight, yet stacked deep enough it reads handwriting and ' +
    'drives cars.',
  terms: ['backpropagation'],
  buttons: [
    { label: 'What backpropagation actually does', type: 'topic' },
    { label: 'Why neural networks are black boxes', type: 'topic' },
    { label: 'What does it mean to train a model?', type: 'question' },
    { label: 'Why machines learn from examples, not rules', type: 'topic' },
    { label: 'Can a computer be creative?', type: 'question' },
  ],
  more: [
    'Backpropagation was popularized in a 1986 paper by Rumelhart, Hinton and Williams, though the idea ' +
      'had been found and forgotten more than once before. For twenty years it trained networks too small ' +
      'to matter; the surprise of the 2010s was that the same arithmetic, fed enough data and silicon, ' +
      'starts to see and speak.',
  ],
});

page({
  title: 'The women who programmed ENIAC',
  realm: 'history',
  blurb:
    'ENIAC, unveiled in 1946 as the first general-purpose electronic computer, was programmed by six ' +
    'women — Kathleen Antonelli, Jean Bartik, Betty Holberton, Marlyn Meltzer, Frances Spence and Ruth ' +
    'Teitelbaum — who wired each calculation by hand. The machine made headlines; its programmers went ' +
    'unnamed for decades.',
  terms: ['ENIAC'],
  buttons: [
    { label: 'When computers were people with pencils', type: 'fact' },
    { label: 'The first bug was an actual moth', type: 'fact' },
    { label: 'Ada Lovelace, the first programmer', type: 'fact' },
    { label: 'The punch cards that ran a century', type: 'fact' },
    { label: 'The summer AI was given its name', type: 'fact' },
  ],
  more: [
    'Programming did not yet exist as a job, so the six invented it as they went — flowcharts, ' +
      'subroutines, debugging by crawling inside the machine to find a failed vacuum tube among 17,468. ' +
      'Recognition came late: the six were inducted into the Women in Technology International Hall of ' +
      'Fame in 1997.',
  ],
});

page({
  title: 'Why we see minds where there are none',
  realm: 'mind',
  blurb:
    'Humans attribute intention to anything that moves with apparent purpose — a 1944 experiment by ' +
    'Heider and Simmel needed only animated triangles to make viewers narrate bullying, chasing and ' +
    'fear. Chatbots inherit that reflex for free: language looks purposeful, so we meet it as a mind.',
  terms: ['Heider and Simmel'],
  buttons: [
    { label: 'The chatbot that fooled its users', type: 'fact' },
    { label: 'Could a chatbot be your therapist?', type: 'question' },
    { label: 'The room that speaks Chinese', type: 'question' },
    { label: 'Can a computer be creative?', type: 'question' },
    { label: 'Why CAPTCHAs are a Turing test', type: 'topic' },
  ],
  more: [
    'The reflex is older than psychology: we saw faces in the moon and gods in thunder long before ' +
      'triangles on film. It may be an evolutionary better-safe-than-sorry — mistaking a rock for a bear ' +
      'is cheap, and mistaking a bear for a rock is not.',
  ],
});

page({
  title: 'The room that speaks Chinese',
  realm: 'mind',
  blurb:
    "John Searle's 1980 thought experiment puts a man who knows no Chinese in a room with a rulebook " +
    'for shuffling Chinese symbols; his written answers fool outsiders, yet he understands nothing. ' +
    "Searle's point: running the right program may produce understanding's outputs without understanding.",
  terms: ['John Searle'],
  buttons: [
    { label: 'The imitation game Turing proposed', type: 'fact' },
    { label: 'The chatbot that fooled its users', type: 'fact' },
    { label: 'Why we see minds where there are none', type: 'topic' },
    { label: 'Can a computer be creative?', type: 'question' },
    { label: 'What does it mean to train a model?', type: 'question' },
  ],
  more: [
    'The strongest reply says the man indeed understands nothing — but the room as a whole, man plus ' +
      'rulebook, does, the way no single neuron speaks English. Forty years on, the argument has not ' +
      'been settled so much as inherited by every new generation of language machines.',
  ],
});

page({
  title: 'The summer AI was given its name',
  realm: 'history',
  blurb:
    'In the summer of 1956, researchers met at Dartmouth College for a workshop proposing that every ' +
    'aspect of learning can in principle be so precisely described that a machine can be made to ' +
    'simulate it. John McCarthy coined a name for the project: artificial intelligence.',
  terms: ['Dartmouth College', 'John McCarthy'],
  buttons: [
    { label: 'The winter that froze AI research', type: 'fact' },
    { label: 'The imitation game Turing proposed', type: 'fact' },
    { label: 'The women who programmed ENIAC', type: 'fact' },
    { label: 'The machine that beat Kasparov', type: 'fact' },
    { label: 'How a neural net learns from its mistakes', type: 'topic' },
  ],
  more: [
    'The proposal asked for two months and ten men, and expected real progress on language, abstraction ' +
      'and creativity. The attendees — McCarthy, Minsky, Shannon, Simon and Newell among them — went on ' +
      "to found the field's first labs; the two months became seventy years and counting.",
  ],
});

page({
  title: 'What backpropagation actually does',
  realm: 'technology',
  blurb:
    'Backpropagation answers one question for every knob in a network: if this knob turned slightly, ' +
    'would the error shrink? The chain rule of calculus answers for millions of knobs at once, working ' +
    'backwards from the miss — hence the name.',
  terms: ['chain rule'],
  buttons: [
    { label: 'How a neural net learns from its mistakes', type: 'topic' },
    { label: 'Why neural networks are black boxes', type: 'topic' },
    { label: 'What does it mean to train a model?', type: 'question' },
    { label: 'Why machines learn from examples, not rules', type: 'topic' },
    { label: 'Can a computer be creative?', type: 'question' },
  ],
  more: [
    'What it is not is biological: brains show nothing like a backwards error signal with symmetric ' +
      "weights, which is why some researchers hunt for 'biologically plausible' learning rules. The " +
      'networks don’t mind — gradient descent works whether or not nature uses it.',
  ],
});

page({
  title: 'Why neural networks are black boxes',
  realm: 'technology',
  blurb:
    "A trained network's knowledge is smeared across millions of numbers that mean nothing individually " +
    "— no line of code says 'stripes mean tiger'. We can test what it does, but reading off why is a " +
    'research field of its own, called interpretability.',
  terms: ['interpretability'],
  buttons: [
    { label: 'What backpropagation actually does', type: 'topic' },
    { label: 'How a neural net learns from its mistakes', type: 'topic' },
    { label: 'What does it mean to train a model?', type: 'question' },
    { label: 'Why we see minds where there are none', type: 'topic' },
    { label: 'The winter that froze AI research', type: 'fact' },
  ],
  more: [
    'Interpretability researchers have found real structure inside: units that fire for curves, for ' +
      'sentiment, even for specific people, wired into circuits. But the maps are partial, and systems ' +
      'are deployed in medicine and law with behavior nobody can fully explain — which is either a ' +
      'scandal or the human condition, depending who you ask.',
  ],
});

// The wildcard's landing spot: deliberately not an AI page.
export const SURPRISE_PAGE = {
  title: 'The clock built to tick for 10,000 years',
  realm: 'society',
  blurb:
    'Inside a mountain in west Texas, engineers are building a clock designed to run for ten millennia: ' +
    'it ticks once a year, chimes a melody that never repeats, and is wound in part by the visitors who ' +
    'hike to it. The Long Now Foundation built it to make thinking in centuries feel normal.',
  terms: ['Long Now Foundation'],
  buttons: [
    { label: 'Messages designed to outlive their senders', type: 'topic' },
    { label: 'The seed vault at the end of the world', type: 'fact' },
    { label: 'The golden records leaving the solar system', type: 'fact' },
    { label: 'Why we bury time capsules', type: 'topic' },
    { label: 'How long is now?', type: 'question' },
  ],
  more: [
    'The clock is Danny Hillis’s design and has been under construction since 2018, funded largely by ' +
      'Jeff Bezos. Its face shows the year in five digits — 02026 — a one-character argument that the ' +
      'future deserves leading zeros.',
  ],
};
page(SURPRISE_PAGE);

// ── Off-script fallbacks ─────────────────────────────────────

export function offScriptPage(label) {
  return {
    title: label,
    realm: null,
    blurb:
      "You've wandered past the edge of the script — in this demo, only the marked trail is written. " +
      'On the real Curio this page would be generated on the spot: a language model takes the door you ' +
      'tapped, writes two tight sentences, and deals five doors onward.',
    terms: [],
    buttons: [
      { label: 'The chatbot that fooled its users', type: 'fact' },
      { label: 'The imitation game Turing proposed', type: 'fact' },
      { label: 'Can a computer be creative?', type: 'question' },
      { label: 'The machine that beat Kasparov', type: 'fact' },
      { label: 'The women who programmed ENIAC', type: 'fact' },
    ],
    more: [],
  };
}

export const GENERIC_MORE =
  "The demo's depth ends here — on the real Curio, this tap streams another paragraph grown from this " +
  'exact page, as many times as you keep asking.';

export const GENERIC_LENS = {
  argument:
    'On the real Curio this lens turns the page toward the stakes — what hangs on this, and why it ' +
    'should matter to you. The demo only scripts the marked trail — the real thing writes this ' +
    'paragraph fresh, for any page.',
  person:
    'On the real Curio this lens finds whose story this is and tells it. The demo only scripts the ' +
    'marked trail — the real thing writes this paragraph fresh, for any page.',
  zoom:
    'On the real Curio this lens steps back to the bigger picture. The demo only scripts the marked ' +
    'trail — the real thing writes this paragraph fresh, for any page.',
};

export const GENERIC_ANSWER =
  "The demo can't actually think — this box is wired to a script. On the real Curio, a language model " +
  'answers your exact question right here, grounded in the page you are reading.';

// ── Atlas ────────────────────────────────────────────────────
// A partly-explored world: three lit territories, five under fog. The pages
// here read as this account's history, scripted wander included.

let dotId = 100;
function dot(realm, key, parentId = null) {
  const p = PAGES[labelKey(key)];
  dotId += 1;
  return {
    id: dotId,
    kind: 'topic',
    title: p.title,
    blurb: p.blurb,
    buttons: p.buttons,
    terms: p.terms,
    visits: 1,
    createdAt: '2026-12-01T19:00:00Z',
    region: null,
    parentId,
  };
}

export function demoAtlas() {
  dotId = 100;
  const eliza = dot('technology', 'The chatbot that fooled its users');
  const turing = dot('technology', 'The imitation game Turing proposed', eliza.id);
  const neural = dot('technology', 'How a neural net learns from its mistakes');
  const backprop = dot('technology', 'What backpropagation actually does', neural.id);
  const boxes = dot('technology', 'Why neural networks are black boxes', neural.id);
  const winter = dot('history', 'The winter that froze AI research');
  const eniac = dot('history', 'The women who programmed ENIAC');
  const kasparov = dot('history', 'The machine that beat Kasparov');
  const dartmouth = dot('history', 'The summer AI was given its name', winter.id);
  const minds = dot('mind', 'Why we see minds where there are none');
  const searle = dot('mind', 'The room that speaks Chinese', minds.id);
  const creative = dot('mind', 'Can a computer be creative?');
  const filled = {
    technology: [eliza, turing, neural, backprop, boxes],
    history: [winter, eniac, kasparov, dartmouth],
    mind: [minds, searle, creative],
  };
  const names = {
    universe: 'Universe',
    nature: 'Nature',
    technology: 'Technology',
    mind: 'Mind',
    history: 'History',
    society: 'Society',
    arts: 'Arts',
    lifestyle: 'Lifestyle',
  };
  return {
    realms: Object.entries(names).map(([realm, name]) => ({
      realm,
      name,
      count: (filled[realm] || []).length,
      regions: [],
      pages: filled[realm] || [],
    })),
    bridges: [
      { a: 'technology', b: 'history', crossings: 2 },
      { a: 'technology', b: 'mind', crossings: 1 },
    ],
    untagged: 0,
  };
}

export const DEMO_PREFS = {
  enabled: true,
  topics: DEMO_TOPICS,
  wildcard: true,
  sendHour: 19,
  frequency: 'daily',
  timezone: 'America/New_York',
};

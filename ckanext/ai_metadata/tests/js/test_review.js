'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const {
  applySuggestion, formDraft, requestHeaders, fluentBaseName,
  pendingSuggestionsText, suggestionDisplayText,
  shouldWarnAboutLandingPage, t, setStrings, STRINGS,
  landingPageExtractKey, snapshotsEqual, firstErrorMessage, currentFieldText, withEditedValue,
  isBlankSuggestion, hasPendingEdit, newKeywordsOnly, orderSets, scrollDeltaToReveal, autosize, diffWords, diffSummary,
  unusedSuggestionButtons, unusedChoices, revealSuggestion, guardUnusedSuggestions, showToast, linkParts, fluentTranslatedBox, setMetadataLanguage, mdWrap, mdPrefixLines, mdCycleHeading, mdLink, diffChanges, revertChange, orderLikeTheForm, codeMirrorBox, visibleRemoved, autoCheckNeeded,
  setFields, fieldLabel, matchLanguage
} = require('../../assets/js/review.js');

function formWith(field) {
  return {
    querySelector(selector) {
      return selector === '[name="' + field.name + '"]' ? field : null;
    }
  };
}

// Kept in sync with flashField() in review.js.
const FLASH_CLASS = 'ai-metadata-review__field-flash';

// Minimal stand-in for a form control. Since 2026-09-09 applySuggestion no
// longer moves focus -- it flashes the field instead -- so the stub needs a
// classList, an offsetWidth (read to force a reflow) and addEventListener.
function basicField(name) {
  const classes = new Set();
  return {
    name,
    value: '',
    events: [],
    listeners: [],
    offsetWidth: 0,
    classList: {
      add(value) { classes.add(value); },
      remove(value) { classes.delete(value); },
      contains(value) { return classes.has(value); }
    },
    addEventListener(type) { this.listeners.push(type); },
    dispatchEvent(event) { this.events.push(event.type); }
  };
}

test('applies a title and emits form events', () => {
  const field = basicField('title');
  assert.equal(applySuggestion(formWith(field), {
    field: 'title', suggested_value: 'Kommunala badplatser'
  }), true);
  assert.equal(field.value, 'Kommunala badplatser');
  assert.deepEqual(field.events, ['input', 'change']);
  assert.equal(field.classList.contains(FLASH_CLASS), true);
  assert.deepEqual(field.listeners, ['animationend']);
});

test('applies keyword arrays as a comma-separated fallback value', () => {
  const field = basicField('tag_string');
  assert.equal(applySuggestion(formWith(field), {
    field: 'tag_string', suggested_value: ['badplats', 'friluftsliv']
  }), true);
  assert.equal(field.value, 'badplats, friluftsliv');
  assert.deepEqual(field.events, ['input', 'change']);
  assert.equal(field.classList.contains(FLASH_CLASS), true);
});

test('adds suggested keywords to the existing ones, without duplicates', () => {
  const field = basicField('tag_string');
  field.value = 'badplats, Strand';
  assert.equal(applySuggestion(formWith(field), {
    field: 'tag_string', suggested_value: ['strand', 'friluftsliv', 'bad']
  }), true);
  assert.equal(field.value, 'badplats, Strand, friluftsliv, bad');
  assert.deepEqual(field.events, ['input', 'change']);
});

test('adds keywords given as a comma-separated string', () => {
  const field = basicField('tag_string');
  field.value = 'badplats';
  applySuggestion(formWith(field), { field: 'tag_string', suggested_value: 'friluftsliv, bad' });
  assert.equal(field.value, 'badplats, friluftsliv, bad');
});

test('selects only suggested controlled themes', () => {
  const field = basicField('theme');
  field.options = [
    { value: 'theme:ENVI', selected: false },
    { value: 'theme:SOCI', selected: true }
  ];
  assert.equal(applySuggestion(formWith(field), {
    field: 'theme', suggested_value: ['theme:ENVI']
  }), true);
  assert.deepEqual(field.options.map(option => option.selected), [true, false]);
  assert.deepEqual(field.events, ['input', 'change']);
  assert.equal(field.classList.contains(FLASH_CLASS), true);
});

test('does not report success when the field is absent', () => {
  assert.equal(applySuggestion({ querySelector() { return null; } }, {
    field: 'notes', suggested_value: 'Text'
  }), false);
});

test('serializes form controls without requiring the FormData API', () => {
  const form = { elements: [
    { name: '_csrf_token', value: 'ignored', type: 'hidden' },
    { name: 'title', value: 'Badplatser', type: 'text' },
    { name: 'theme', type: 'select-multiple', multiple: true, options: [
      { value: 'theme:ENVI', selected: true },
      { value: 'theme:SOCI', selected: false }
    ] },
    { name: 'private', value: 'true', type: 'checkbox', checked: true },
    { name: 'unused', value: 'x', type: 'checkbox', checked: false }
  ] };
  assert.deepEqual(formDraft(form), {
    title: 'Badplatser', theme: 'theme:ENVI', private: 'true'
  });
});

test('adds the form CSRF token to action API requests', () => {
  const form = {
    querySelector(selector) {
      return selector === 'input[name="_csrf_token"]' ? { value: 'test-token' } : null;
    }
  };
  assert.deepEqual(requestHeaders(form), {
    'Content-Type': 'application/json',
    'X-CSRFToken': 'test-token'
  });
});

test('warns only when the landing page was actually attempted and failed', () => {
  // The provider tried to read the page and could not.
  assert.equal(shouldWarnAboutLandingPage({ landing_page_used: false }), true);

  // It read the page.
  assert.equal(shouldWarnAboutLandingPage({ landing_page_used: true }), false);

  // Not applicable: no page supplied, or the provider has no managed fetch.
  // These must stay silent -- a falsy check would warn on every review.
  assert.equal(shouldWarnAboutLandingPage({ landing_page_used: null }), false);
  assert.equal(shouldWarnAboutLandingPage({}), false);
  assert.equal(shouldWarnAboutLandingPage({ landing_page_used: undefined }), false);

  // Defensive: never throw on a malformed payload.
  assert.equal(shouldWarnAboutLandingPage(null), null);
});

test('the landing page notice tells the editor what to do next', () => {
  assert.match(t('landing_page_notice'), /could not be read/);
  assert.match(t('landing_page_notice'), /form/);
  assert.match(t('landing_page_notice'), /again/);
});

test('a review taken while the page is still being read counts as stale', () => {
  // The landing page read takes 40-90s, so the editor can easily trigger a
  // review before it lands. When it does, the review must be redone -- that
  // is enforced by the extract key being part of the snapshot.
  const draft = { title: 'Smultron', notes: '', tag_string: '', theme: [], language: 'sv', url: 'https://example.org/p' };

  const reading = { url: 'https://example.org/p', status: 'reading', extract: null };
  const before = Object.assign({}, draft, { __extract: landingPageExtractKey(reading) });

  const ready = { url: 'https://example.org/p', status: 'ready', extract: { summary: 'x' } };
  const after = Object.assign({}, draft, { __extract: landingPageExtractKey(ready) });

  // Identical draft, different basis -> not equal -> the review re-runs.
  assert.equal(snapshotsEqual(before, after), false);

  // A failed read must ALSO invalidate it, or the editor would be left with
  // a provisional review and no second attempt.
  const failed = { url: 'https://example.org/p', status: 'failed', extract: null };
  const afterFailure = Object.assign({}, draft, { __extract: landingPageExtractKey(failed) });
  assert.equal(snapshotsEqual(before, afterFailure), false);

  // Once settled, an unchanged draft must NOT re-run -- that is the whole
  // point of keeping the number of AI calls down.
  assert.equal(snapshotsEqual(after, Object.assign({}, after)), true);
});

test('the extract key distinguishes read, unread and given-up', () => {
  assert.equal(landingPageExtractKey({ url: 'https://a/', status: 'idle', extract: null }), '');
  assert.equal(landingPageExtractKey({ url: 'https://a/', status: 'reading', extract: null }), '');
  assert.equal(landingPageExtractKey({ url: 'https://a/', status: 'failed', extract: null }), 'none');
  assert.equal(landingPageExtractKey({ url: 'https://a/', status: 'ready', extract: { summary: 'x' } }), 'https://a/');
  assert.equal(landingPageExtractKey(null), '');
});

// ckanext-fluent (2026-09-27): one input per language.
function fluentForm(fields) {
  return {
    elements: fields,
    querySelector(selector) {
      const exact = /^\[name="(.+)"\]$/.exec(selector);
      if (exact) return fields.find((f) => f.name === exact[1]) || null;
      const prefix = /^\[name\^="(.+)"\]$/.exec(selector);
      if (prefix) return fields.find((f) => f.name.startsWith(prefix[1])) || null;
      return null;
    }
  };
}

test('fluent base names', () => {
  assert.equal(fluentBaseName('title_translated-sv'), 'title');
  assert.equal(fluentBaseName('notes_translated-en'), 'notes');
  assert.equal(fluentBaseName('title'), null);
});

test('a fluent form draft is read under the plain field name, main language first', () => {
  const sv = Object.assign(basicField('title_translated-sv'), { value: 'Badplatser' });
  const en = Object.assign(basicField('title_translated-en'), { value: 'Bathing sites' });
  const draft = formDraft(fluentForm([sv, en]));
  assert.equal(draft.title, 'Badplatser');
  assert.equal(draft['title_translated-en'], 'Bathing sites');
});

test('a suggestion goes into the main-language fluent input', () => {
  const sv = basicField('title_translated-sv');
  const en = Object.assign(basicField('title_translated-en'), { value: 'Unchanged' });
  assert.equal(applySuggestion(fluentForm([sv, en]), {
    field: 'title', suggested_value: 'Kommunala badplatser'
  }), true);
  assert.equal(sv.value, 'Kommunala badplatser');
  assert.equal(en.value, 'Unchanged');
});

test('the notice says how many suggestions are left to review', () => {
  assert.equal(pendingSuggestionsText(3), '3 AI suggestions to review');
});

test('the page language replaces the English texts, key by key', () => {
  const saved = Object.assign({}, STRINGS);
  try {
    setStrings({ pending_suggestions: '{count} AI-förslag att granska', unknown: '' });
    assert.equal(pendingSuggestionsText(2), '2 AI-förslag att granska');
    assert.equal(t('use_suggestion'), 'Use suggestion');   // not translated: English
  } finally {
    Object.keys(STRINGS).forEach((key) => { STRINGS[key] = saved[key]; });
  }
});

test('a theme suggestion shows the name from the form, not the URI', () => {
  const gove = 'http://publications.europa.eu/resource/authority/data-theme/GOVE';
  const form = formWith({ name: 'theme', options: [
    { value: gove, text: ' Regeringen och den offentliga sektorn ' }] });
  assert.equal(suggestionDisplayText(form, { field: 'theme', suggested_value: [gove] }),
    'Regeringen och den offentliga sektorn');
  assert.equal(suggestionDisplayText(form, { field: 'theme', suggested_value: ['okänd'] }), 'okänd');
  assert.equal(suggestionDisplayText(form, { field: 'tag_string', suggested_value: ['a', 'b'] }), 'a, b');
});

test('firstErrorMessage finds the message whatever field it is filed under', () => {
  assert.equal(firstErrorMessage({ ai: ['AI is off'], __type: 'Validation Error' }), 'AI is off');
  assert.equal(
    firstErrorMessage({ 'ckanext.ai_metadata.schema_file': ['Config option not set.'], __type: 'Validation Error' }),
    'Config option not set.');
  assert.equal(firstErrorMessage({ landing_page_extract: ['Invalid page summary.'] }), 'Invalid page summary.');
  assert.equal(firstErrorMessage({ __type: 'Validation Error' }), '');
  assert.equal(firstErrorMessage(undefined), '');
  // An authorization error from the server (anonymous caller): its message, without CKAN's prefix.
  assert.equal(firstErrorMessage({ __type: 'Authorization Error', message: 'Access denied: Sign in to use the AI.' }),
    'Sign in to use the AI.');
});

test('currentFieldText reads a text box or the selected options of a list', () => {
  const text = { name: 'title', value: 'Polisens händelser Malmö' };
  const list = { name: 'theme', options: [
    { value: 'a', text: ' Miljö ', selected: true }, { value: 'b', text: 'Ekonomi', selected: false },
    { value: '', text: 'Choose', selected: true }] };
  const form = { querySelector: (selector) => ({ '[name="title"]': text, '[name="theme"]': list })[selector] || null };
  assert.equal(currentFieldText(form, 'title'), 'Polisens händelser Malmö');
  assert.equal(currentFieldText(form, 'theme'), 'Miljö');
  assert.equal(currentFieldText(form, 'missing'), '');
});

test('withEditedValue keeps a list a list and a text a text', () => {
  const keywords = withEditedValue({ field: 'tag_string', suggested_value: ['a', 'b'], reason: 'r' }, ' karta, geodata ,, ');
  assert.deepEqual(keywords.suggested_value, ['karta', 'geodata']);
  assert.equal(keywords.reason, 'r');
  assert.equal(withEditedValue({ field: 'title', suggested_value: 'x' }, 'Händelser och stationer').suggested_value,
               'Händelser och stationer');
});

test('an emptied suggestion is blank, so it is not applied over the field', () => {
  assert.equal(isBlankSuggestion({ suggested_value: '  ' }), true);
  assert.equal(isBlankSuggestion({ suggested_value: [] }), true);
  assert.equal(isBlankSuggestion({ suggested_value: 'Titel' }), false);
  assert.equal(isBlankSuggestion({ suggested_value: ['a'] }), false);
});

test('hasPendingEdit sees text the editor changed in a suggestion box, not an untouched one', () => {
  const box = (value, original) => ({ value, getAttribute: () => original, closest: () => null });
  const container = (boxes) => ({ querySelectorAll: () => boxes });
  assert.equal(hasPendingEdit(container([box('Same', 'Same')])), false);
  assert.equal(hasPendingEdit(container([box('Same', 'Same'), box('Edited', 'Original')])), true);
  assert.equal(hasPendingEdit(container([])), false);
});

test('newKeywordsOnly leaves out keywords the dataset already has, and nothing when none is new', () => {
  const s = (value) => ({ field: 'tag_string', suggested_value: value, reason: 'r' });
  assert.deepEqual(newKeywordsOnly('geodata, Nyckelkodsområde', s(['nyckelkodsområde', 'kartlager', 'Kartlager'])).suggested_value,
                   ['kartlager']);
  assert.equal(newKeywordsOnly('a, b', s('A, b')), null);
  assert.equal(newKeywordsOnly('a', s('b, c')).suggested_value, 'b, c');
  const title = { field: 'title', suggested_value: 'y' };
  assert.equal(newKeywordsOnly('x', title), title);   // a different title is kept
});

test('orderSets puts the chosen box first and keeps the rest in order', () => {
  assert.deepEqual(orderSets([3, 2, 1], 1), [1, 3, 2]);
  assert.deepEqual(orderSets([3, 2, 1], 3), [3, 2, 1]);
  assert.deepEqual(orderSets([5], 5), [5]);
});

test('scrollDeltaToReveal keeps the buttons in view and does not scroll when everything already is', () => {
  // Buttons at 120px, the box heading at 300px, window 800px high: nothing to do.
  assert.equal(scrollDeltaToReveal(120, 300, 800), 0);
  // The box is far below the window: bring the buttons up near the top, not the box into the middle.
  assert.equal(scrollDeltaToReveal(900, 1100, 800), 884);
  // The editor scrolled past the buttons: scroll back up to them.
  assert.equal(scrollDeltaToReveal(-400, -250, 800), -416);
  // Buttons in view but the box is below the window's lower part.
  assert.equal(scrollDeltaToReveal(500, 780, 800), 484);
});

test('autosize makes a text box as tall as its text', () => {
  const box = { style: {}, scrollHeight: 240 };
  autosize(box);
  assert.equal(box.style.height, '240px');
  assert.equal(box.style.overflowY, 'hidden');
  const empty = { style: {}, scrollHeight: 0 };
  autosize(empty);   // not laid out yet: left at its natural height
  assert.equal(empty.style.height, 'auto');
  autosize(null);    // nothing to do, no error
});

test('diffWords shows what was added at the end of an otherwise unchanged text', () => {
  const ops = diffWords('Data om luften i Malmö.', 'Data om luften i Malmö. Mäts varje timme.');
  assert.deepEqual(ops.map((o) => o.type), ['eq', 'add']);
  assert.equal(ops[0].text, 'Data om luften i Malmö.');
  assert.equal(ops[1].text, ' Mäts varje timme.');
  assert.deepEqual(diffSummary(ops), { added: 3, removed: 0 });
});

test('diffWords shows a replaced word as removed and added, and keeps the rest', () => {
  const ops = diffWords('Polisens händelser i Malmö', 'Händelser i Malmö');
  const joined = (type) => ops.filter((o) => o.type === type).map((o) => o.text).join('|');
  assert.equal(joined('del'), 'Polisens händelser');
  assert.equal(joined('add'), 'Händelser');
  assert.deepEqual(diffSummary(ops), { added: 1, removed: 2 });
});

test('diffWords of equal texts is one unchanged run, and of an empty original is all added', () => {
  assert.deepEqual(diffWords('Samma text', 'Samma text'), [{ type: 'eq', text: 'Samma text' }]);
  assert.deepEqual(diffWords('', 'Ny text'), [{ type: 'add', text: 'Ny text' }]);
  assert.deepEqual(diffWords('Gammal', ''), [{ type: 'del', text: 'Gammal' }]);
  assert.deepEqual(diffSummary(diffWords('', 'a b c')), { added: 3, removed: 0 });
});

test('diffWords reproduces both texts when the unchanged and changed parts are put back together', () => {
  const oldText = 'Mätningar av partiklar PM10 i luften.\nDe görs varje timme av två stationer.';
  const newText = 'Mätningar av partiklar PM10 i luften.\nDe görs varje dygn av tre stationer i staden.';
  const ops = diffWords(oldText, newText);
  assert.equal(ops.filter((o) => o.type !== 'add').map((o) => o.text).join(''), oldText);
  assert.equal(ops.filter((o) => o.type !== 'del').map((o) => o.text).join(''), newText);
});

test('diffWords is not fooled by punctuation stuck to a word', () => {
  const ops = diffWords('Pumpar i staden', 'Pumpar i staden. Fler detaljer finns här.');
  assert.deepEqual(ops.map((o) => o.type), ['eq', 'add']);
  assert.equal(ops[0].text, 'Pumpar i staden');
  assert.deepEqual(diffSummary(ops), { added: 4, removed: 0 });
});

test('hasPendingEdit counts an edit in a box that is hidden by the Changes tab, but not in a used suggestion', () => {
  const box = (value, original, used) => ({ value, getAttribute: () => original, hidden: true, closest: () => (used ? {} : null) });
  const container = (boxes) => ({ querySelectorAll: () => boxes });
  assert.equal(hasPendingEdit(container([box('Edited', 'Original', false)])), true);
  assert.equal(hasPendingEdit(container([box('Edited', 'Original', true)])), false);
});

// --- the Markdown toolbar's text editing, on a stand-in for a text box (no browser: the fallback path) ---
function fakeBox(value, from, to) {
  return {
    value, selectionStart: from, selectionEnd: to === undefined ? from : to, events: 0,
    focus() {},
    setSelectionRange(a, b) { this.selectionStart = a; this.selectionEnd = b; },
    setRangeText(text, a, b) { this.value = this.value.slice(0, a) + text + this.value.slice(b); },
    dispatchEvent() { this.events += 1; },
  };
}
const selected = (box) => box.value.slice(box.selectionStart, box.selectionEnd);

test('bold wraps the selection, keeps it selected, and takes the marks off again', () => {
  const box = fakeBox('Hello world', 6, 11);
  mdWrap(box, '**');
  assert.equal(box.value, 'Hello **world**');
  assert.equal(selected(box), 'world');
  mdWrap(box, '**');
  assert.equal(box.value, 'Hello world');
  assert.equal(selected(box), 'world');
  assert.ok(box.events >= 2);   // the page is told the text changed
});

test('bold with nothing selected writes a placeholder and selects it', () => {
  const box = fakeBox('', 0);
  mdWrap(box, '**');
  assert.equal(box.value, '**text**');
  assert.equal(selected(box), 'text');
});

test('italic inside bold adds a mark instead of taking the bold off', () => {
  const box = fakeBox('**x**', 2, 3);
  mdWrap(box, '*');
  assert.equal(box.value, '***x***');
});

test('a bulleted list is added to every touched line and removed when they all have it', () => {
  const box = fakeBox('first\nsecond\n\nthird', 0, 12);
  const bullets = (row) => '- ' + row;
  mdPrefixLines(box, /^\s*[-*+]\s+/, bullets);
  assert.equal(box.value, '- first\n- second\n\nthird');
  box.setSelectionRange(0, box.value.indexOf('\n\nthird'));
  mdPrefixLines(box, /^\s*[-*+]\s+/, bullets);
  assert.equal(box.value, 'first\nsecond\n\nthird');
});

test('a numbered list counts the lines, skipping blank ones', () => {
  const box = fakeBox('a\n\nb\nc', 0, 6);
  mdPrefixLines(box, /^\s*\d+[.)]\s+/, (row, n) => n + '. ' + row);
  assert.equal(box.value, '1. a\n\n2. b\n3. c');
});

test('the heading button goes second level, third level, then none', () => {
  const box = fakeBox('Rubrik\nText', 2);
  mdCycleHeading(box);
  assert.equal(box.value, '## Rubrik\nText');
  mdCycleHeading(box);
  assert.equal(box.value, '### Rubrik\nText');
  mdCycleHeading(box);
  assert.equal(box.value, 'Rubrik\nText');
});

test('the link button makes the selection the link text and selects the address to type over', () => {
  const box = fakeBox('Se sidan nu', 3, 8);
  mdLink(box);
  assert.equal(box.value, 'Se [sidan](https://) nu');
  assert.equal(selected(box), 'https://');
  const empty = fakeBox('', 0);
  mdLink(empty);
  assert.equal(empty.value, '[text](https://)');
});

// --- the changes list: where each change sits, taking one back, and the order of the suggestions ---
const SIX = 'Ett två tre fyra fem sex sju åtta nio tio elva tolv';

test('diffChanges merges changes that lie close together and keeps them apart when they do not', () => {
  const original = 'Alfa beta gamma delta epsilon zeta eta theta iota kappa lambda my';
  const suggested = 'Alfa BETA gamma delta epsilon zeta eta theta iota kappa lambda MY';
  const apart = diffChanges(original, suggested);
  assert.equal(apart.length, 2);
  assert.deepEqual(apart.map((c) => [c.removed, c.added]), [['beta', 'BETA'], ['my', 'MY']]);
  assert.equal(diffChanges('a b c d', 'A b c D').length, 1);   // two unchanged words between: one change
});

test('diffChanges gives each change its place in the current text and a little context', () => {
  const [change] = diffChanges('Detta är en text om luft.', 'Detta är en längre text om luft.');
  assert.equal(change.removed, '');
  assert.equal(change.added, 'längre ');
  assert.equal('Detta är en längre text om luft.'.slice(change.start, change.start + change.added.length), 'längre ');
  assert.ok(change.before.includes('en') && change.after.includes('text'));
});

test('taking one change back leaves the others in place, and the text can be rebuilt change by change', () => {
  const original = 'Alfa beta gamma delta epsilon zeta eta theta iota kappa lambda my';
  const suggested = 'Alfa BETA gamma delta epsilon zeta eta theta iota kappa lambda MY';
  const box = fakeBox(suggested, 0);
  revertChange(box, diffChanges(original, suggested)[0]);
  assert.equal(box.value, 'Alfa beta gamma delta epsilon zeta eta theta iota kappa lambda MY');
  revertChange(box, diffChanges(original, box.value)[0]);   // the list is made again from the box, as in the page
  assert.equal(box.value, original);
});

test('taking back an addition removes it, and taking back a deletion puts the text back', () => {
  const added = fakeBox('Se Ny Text här', 0);
  revertChange(added, diffChanges('Se här', added.value)[0]);
  assert.equal(added.value, 'Se här');
  const removed = fakeBox('Se här', 0);
  revertChange(removed, diffChanges('Se gamla texten här', removed.value)[0]);
  assert.equal(removed.value, 'Se gamla texten här');
});

test('the suggestions come in the order of the fields in the form, whatever order they arrived in', () => {
  const at = (n) => ({ n, compareDocumentPosition(other) { return other.n > n ? 4 : 2; } });
  const controls = { title: at(1), notes: at(2), tag_string: at(3) };
  const form = { querySelector: (selector) => controls[(/name="([^"]+)"/.exec(selector) || [])[1]] || null };
  const sorted = orderLikeTheForm(form, [{ field: 'tag_string' }, { field: 'notes' }, { field: 'title' }]);
  assert.deepEqual(sorted.map((s) => s.field), ['title', 'notes', 'tag_string']);
});

test('suggestions for fields the form does not have keep a fixed order, after those it has', () => {
  const form = { querySelector: () => null };
  const sorted = orderLikeTheForm(form, [{ field: 'theme' }, { field: 'tag_string' }, { field: 'title' }, { field: 'notes' }]);
  assert.deepEqual(sorted.map((s) => s.field), ['title', 'notes', 'tag_string', 'theme']);
});

// --- CodeMirror behind the same members as a text box: the editing functions work on either ---
function fakeCodeMirror(text, from, to) {
  const cm = {
    text, from, to: to === undefined ? from : to, handlers: {},
    getValue() { return this.text; }, setValue(value) { this.text = value; },
    getCursor(which) { return { ch: which === 'from' ? this.from : this.to }; },
    indexFromPos(pos) { return pos.ch; }, posFromIndex(index) { return { ch: index }; },
    setSelection(a, b) { this.from = a.ch; this.to = b.ch; },
    replaceRange(value, a, b) { this.text = this.text.slice(0, a.ch) + value + this.text.slice(b.ch); },
    focus() {}, on(type, handler) { this.handlers[type] = handler; },
  };
  return cm;
}

test('the CodeMirror stand-in lets the editing functions work through CodeMirror, with no browser insert', () => {
  const cm = fakeCodeMirror('Hello world', 6, 11);
  const box = codeMirrorBox(cm);
  assert.equal(box.value, 'Hello world');
  assert.equal(box.selectionStart, 6);
  assert.equal(box.selectionEnd, 11);
  mdWrap(box, '**');
  assert.equal(cm.text, 'Hello **world**');
  assert.deepEqual([cm.from, cm.to], [8, 13]);   // the word stays selected
  mdWrap(box, '**');
  assert.equal(cm.text, 'Hello world');
});

test('taking a change back works the same through the CodeMirror stand-in', () => {
  const original = 'Alfa beta gamma delta epsilon zeta eta theta iota kappa lambda my';
  const suggested = 'Alfa BETA gamma delta epsilon zeta eta theta iota kappa lambda MY';
  const cm = fakeCodeMirror(suggested, 0);
  const box = codeMirrorBox(cm);
  revertChange(box, diffChanges(original, box.value)[1]);
  assert.equal(cm.text, 'Alfa BETA gamma delta epsilon zeta eta theta iota kappa lambda my');
});

test('the stand-in passes key presses and changes on to CodeMirror, and shortcuts reach the editing function', () => {
  const cm = fakeCodeMirror('abc', 0, 3);
  const box = codeMirrorBox(cm);
  mdWrap(box, '*');
  assert.equal(cm.text, '*abc*');
  let seen = 0;
  box.addEventListener('input', () => { seen += 1; });
  cm.handlers.change();
  assert.equal(seen, 1);
  let key = null;
  box.addEventListener('keydown', (event) => { key = event.key; });
  cm.handlers.keydown(cm, { key: 'b' });
  assert.equal(key, 'b');
});

test('line endings are not changes: a stored \\r\\n text against the editor\'s \\n text has none', () => {
  const stored = 'Första raden.  \r\n\r\n## Rubrik  \r\nSlut';
  const inEditor = 'Första raden.  \n\n## Rubrik  \nSlut';
  assert.deepEqual(diffChanges(stored, inEditor), []);
});

test('a change in white space only is not listed, but a real change next to one is', () => {
  assert.deepEqual(diffChanges('en text  \nmed rad', 'en text\n\nmed rad'), []);
  const changes = diffChanges('en text  \nmed rad', 'en längre text\n\nmed rad');
  assert.equal(changes.length, 1);
  assert.equal(changes[0].added, 'längre ');
});

test('removed text with a line break is shown with a symbol, not as an empty line', () => {
  assert.equal(visibleRemoved('rad ett\nrad två'), 'rad ett \u21B5 rad två');
  assert.equal(visibleRemoved('a  \r\n\r\nb'), 'a \u21B5 b');
  assert.equal(visibleRemoved(' '), '\u2423');          // a lone removed space gets a symbol, not an invisible mark
  assert.equal(visibleRemoved('\n'), '\u21B5');
  assert.equal(visibleRemoved('ingen radbrytning'), 'ingen radbrytning');
});

test('trailing spaces added or taken away at the end of a line are not changes, but a space between words is', () => {
  // The case from the editor: markdown's two trailing spaces were removed by the suggestion.
  const original = 'Anläggningar för idrott.  \n\n## Resurs  \n__Attribut__  \n';
  const suggestion = 'Anläggningar för idrott.\n\n## Resurs\n__Attribut__\n';
  assert.deepEqual(diffChanges(original, suggestion), []);
  assert.deepEqual(diffChanges(suggestion, original), []);
  // Two words joined is a change an editor can see.
  const joined = diffChanges('ett två tre', 'ett tvåtre');
  assert.equal(joined.length, 1);
});

test('an automatic review is only needed when something differs from what the page opened with or the last review saw', () => {
  const opened = { title: 'Utegym', notes: 'Kort text.', tag_string: '', theme: '', language: '', url: 'https://x.se', __extract: '' };
  const edited = Object.assign({}, opened, { title: 'Utegym och spår' });
  assert.equal(autoCheckNeeded(opened, null, opened), false);          // left a field, changed nothing
  assert.equal(autoCheckNeeded(edited, null, opened), true);           // changed the title
  assert.equal(autoCheckNeeded(edited, edited, opened), false);        // already reviewed with this text
  assert.equal(autoCheckNeeded(opened, edited, opened), true);         // changed back after a review: differs from what it saw
  const empty = { title: '', notes: '', tag_string: '', theme: '', language: '', url: '', __extract: '' };
  assert.equal(autoCheckNeeded(empty, null, null), false);             // nothing to review
  const withPage = Object.assign({}, opened, { __extract: 'https://x.se' });
  assert.equal(autoCheckNeeded(withPage, null, opened), true);         // the landing page was read: one review follows
});

// --- AI requests as jobs --------------------------------------------------------------------------------
{
  const { postJob, progressText } = require('../../assets/js/review.js');
  const jobsTest = require('node:test');

  function fakeFetch(answers, seen) {
    return async (url, options) => {
      const action = url.split('/').pop();
      seen.push({ action, body: JSON.parse(options.body) });
      const next = answers[action].shift();
      if (next instanceof Error) throw next;
      return { json: async () => next };
    };
  }

  jobsTest('a request answered at once is returned in the shape of an API answer', async () => {
    const seen = [];
    global.fetch = fakeFetch({ ai_metadata_job_start: [
      { success: true, result: { state: 'done', result: { suggestions: [] }, cached: true, prepared_at: '2026-10-11T10:00:00Z' } }] }, seen);
    const outcome = await postJob('review', { id: 'x', cache_only: true }, null);
    assert.deepEqual(outcome, { success: true, result: { suggestions: [] }, cached: true, prepared_at: '2026-10-11T10:00:00Z' });
    assert.equal(seen[0].body.kind, 'review');
    assert.equal(seen[0].body.cache_only, true);
  });

  jobsTest('nothing prepared is success with none', async () => {
    global.fetch = fakeFetch({ ai_metadata_job_start: [{ success: true, result: { state: 'none' } }] }, []);
    assert.deepEqual(await postJob('review', {}, null), { success: true, none: true });
  });

  jobsTest('a queued job is followed until it is done, and the position is reported', async () => {
    const seen = [], progress = [];
    global.fetch = fakeFetch({
      ai_metadata_job_start: [{ success: true, result: { state: 'queued', job_id: 'j1', position: 2 } }],
      ai_metadata_job_status: [
        { success: true, result: { state: 'queued', position: 1 } },
        { success: true, result: { state: 'running' } },
        { success: true, result: { state: 'done', result: { summary: 'ok' } } }]
    }, seen);
    const realTimeout = global.setTimeout;
    global.setTimeout = (fn) => realTimeout(fn, 0);
    try {
      const outcome = await postJob('review', {}, null, (job) => progress.push(job.state + ':' + (job.position || '')));
      assert.equal(outcome.success, true);
      assert.deepEqual(outcome.result, { summary: 'ok' });
    } finally { global.setTimeout = realTimeout; }
    assert.deepEqual(progress, ['queued:2', 'queued:1', 'running:']);
    assert.equal(seen[1].body.job_id, 'j1');
  });

  jobsTest('a failed job and a refused start both come back as errors with the message', async () => {
    global.fetch = fakeFetch({ ai_metadata_job_start: [
      { success: true, result: { state: 'failed', error: 'The AI is tired.' } },
      { success: false, error: { ai: ['Daily limit.'] } }] }, []);
    assert.deepEqual(await postJob('review', {}, null), { success: false, error: { ai: ['The AI is tired.'] } });
    assert.equal(firstErrorMessage((await postJob('review', {}, null)).error), 'Daily limit.');
  });

  jobsTest('a lost connection is tried again, then reported', async () => {
    global.fetch = fakeFetch({
      ai_metadata_job_start: [{ success: true, result: { state: 'queued', job_id: 'j1' } }],
      ai_metadata_job_status: [new Error('x'), new Error('x'), new Error('x')]
    }, []);
    const realTimeout = global.setTimeout;
    global.setTimeout = (fn) => realTimeout(fn, 0);
    try {
      const outcome = await postJob('review', {}, null);
      assert.equal(outcome.success, false);
      assert.equal(firstErrorMessage(outcome.error), STRINGS.job_lost);
    } finally { global.setTimeout = realTimeout; }
  });

  jobsTest('progress text shows the place in line, and the running text once it runs', () => {
    const text = progressText('Reviewing…');
    assert.equal(text({ state: 'queued', position: 3 }), 'Waiting in line: 3 before you…');
    assert.equal(text({ state: 'queued' }), 'Waiting for its turn with the AI…');
    assert.equal(text({ state: 'running' }), 'Reviewing…');
  });

  jobsTest('progress text says that the AI service asked us to wait', () => {
    const text = progressText('Reviewing…');
    assert.equal(text({ state: 'running', retry_in: 15 }), 'The AI service asked us to wait. Trying again in 15 s…');
    assert.equal(text({ state: 'queued', position: 2, retry_in: 40 }), 'The AI service asked us to wait. Trying again in 40 s…');
  });
}

{
  const { postJob: pj } = require('../../assets/js/review.js');
  require('node:test')('a job that is gone says so', async () => {
    global.fetch = async (url) => ({ json: async () => url.endsWith('job_start') ?
      { success: true, result: { state: 'queued', job_id: 'j' } } :
      { success: false, error: { __type: 'Not Found Error', message: 'Gone.' } } });
    const realTimeout = global.setTimeout;
    global.setTimeout = (fn) => realTimeout(fn, 0);
    try {
      const outcome = await pj('review', {}, null);
      assert.equal(firstErrorMessage(outcome.error), 'Gone.');
    } finally { global.setTimeout = realTimeout; }
  });
}

{
  const { ageText } = require('../../assets/js/review.js');
  require('node:test')('the age of the downloaded copy is given in the largest fitting unit', () => {
    const now = new Date('2026-10-12T12:00:00Z');
    assert.match(ageText('2026-10-12T11:59:40Z', now), /0 minutes|this minute|now/);
    assert.match(ageText('2026-10-12T09:00:00Z', now), /3 hours ago/);
    assert.match(ageText('2026-10-10T12:00:00Z', now), /2 days ago/);
    assert.equal(ageText('nonsense', now), '');
  });
}

test('a title or description identical to the current one is not suggested', () => {
  const same = { field: 'notes', suggested_value: 'A  text.\n' };
  assert.equal(newKeywordsOnly('A text.', same), null);
  assert.notEqual(newKeywordsOnly('A text.', { field: 'notes', suggested_value: 'A longer text.' }), null);
  assert.equal(newKeywordsOnly('Roads', { field: 'title', suggested_value: 'Roads' }), null);
});

{
  const { rulesSummary } = require('../../assets/js/review.js');
  require('node:test')('the completeness line counts what to fix and tips', () => {
    assert.equal(rulesSummary([]), 'Completeness: nothing to remark on.');
    assert.equal(rulesSummary([{ severity: 'warning' }, { severity: 'error' }, { severity: 'info' }]),
                 'Completeness: 2 to fix or review, 1 tips');
    assert.equal(rulesSummary([{ severity: 'info' }]), 'Completeness: 1 tips');
  });
}

test('says what differs between an address and the better one offered', () => {
  const { addressChanges } = require('../../assets/js/review.js');
  assert.deepEqual(addressChanges('http://www.w3.org/TR/vocab-dcat-2', 'https://www.w3.org/TR/vocab-dcat-2/'), ['https', 'slash_added']);
  assert.deepEqual(addressChanges('https://a.se/x/', 'https://a.se/x'), ['slash_removed']);
  assert.deepEqual(addressChanges('https://a.se/x', 'https://www.a.se/x'), ['www_added']);
  assert.deepEqual(addressChanges('http://www.a.se/x', 'https://a.se/x'), ['https', 'www_removed']);
  assert.deepEqual(addressChanges('http://a.se/x', 'https://b.se/y'), ['other']);
  assert.deepEqual(addressChanges('http://a.se/x?q=1', 'https://a.se/x?q=2'), ['other']);
});

test('unusedSuggestionButtons: only the buttons that are still enabled (a used suggestion has a disabled one)', () => {
  const buttons = [{ disabled: false }, { disabled: true }, { disabled: false }];
  const root = { querySelectorAll: (selector) => { assert.equal(selector, '.ai-metadata-review__apply'); return buttons; } };
  assert.deepEqual(unusedSuggestionButtons(root), [buttons[0], buttons[2]]);
  assert.deepEqual(unusedSuggestionButtons({ querySelectorAll: () => [] }), []);
});

test('showToast: one notice, shown at once, hidden after the time (a second call reuses it)', () => {
  const made = [];
  const doc = {
    body: { appendChild: (el) => made.push(el) },
    querySelector: () => made[0] || null,
    createElement: () => ({ attrs: {}, setAttribute(k, v) { this.attrs[k] = v; }, addEventListener() {}, hidden: true })
  };
  const realSet = global.setTimeout, realClear = global.clearTimeout;
  let fire = null;
  global.setTimeout = (fn) => { fire = fn; return 1; };
  global.clearTimeout = () => {};
  try {
    const toast = showToast('hello', doc, 6);
    assert.equal(toast.textContent, 'hello');
    assert.equal(toast.hidden, false);
    assert.equal(toast.attrs.role, 'status');
    assert.equal(showToast('again', doc), toast);
    assert.equal(made.length, 1);
    assert.equal(toast.textContent, 'again');
    fire();
    assert.equal(toast.hidden, true);
  } finally { global.setTimeout = realSet; global.clearTimeout = realClear; }
});

test('linkParts: web addresses become links, trailing punctuation stays outside, plain text and HTML stay text', () => {
  assert.deepEqual(linkParts('See https://github.com/x/y. Then go on'), [
    { text: 'See ', href: '' }, { text: 'https://github.com/x/y', href: 'https://github.com/x/y' }, { text: '. Then go on', href: '' }]);
  assert.deepEqual(linkParts('no address <b>here</b>'), [{ text: 'no address <b>here</b>', href: '' }]);
  assert.deepEqual(linkParts(''), []);
  assert.deepEqual(linkParts('(https://a.se/b)'), [{ text: '(', href: '' }, { text: 'https://a.se/b', href: 'https://a.se/b' }, { text: ')', href: '' }]);
  // The findings write the address in quotes ('{address}'): the quote is not part of the link (review 2026-12-13).
  assert.deepEqual(linkParts("The address 'https://a.se/b' answers 404."), [{ text: 'The address \'', href: '' },
    { text: 'https://a.se/b', href: 'https://a.se/b' }, { text: '\' answers 404.', href: '' }]);
});

// A schema may give a role to a field of its own (description_field, keywords_field...): the server sends the
// suggestions under the schema's names, and the panel writes them by the field's kind, not by CKAN's names.
test('a field of its own for keywords and description is written by its kind', () => {
  setFields([
    { name: 'rubrik', key: 'title', kind: 'text' },
    { name: 'beskrivning', key: 'notes', kind: 'long_text' },
    { name: 'nyckelord', key: 'tag_string', kind: 'keywords', label: 'Nyckelord' },
    { name: 'tema', key: 'theme', kind: 'choice', label: 'Tema' }
  ]);
  try {
    const keywords = basicField('nyckelord');
    keywords.value = 'bad';
    assert.equal(applySuggestion(formWith(keywords), { field: 'nyckelord', suggested_value: ['strand', 'bad'] }), true);
    assert.equal(keywords.value, 'bad, strand');
    assert.equal(newKeywordsOnly('bad', { field: 'nyckelord', suggested_value: ['bad'] }), null);
    assert.equal(newKeywordsOnly('Samma text', { field: 'beskrivning', suggested_value: 'Samma  text' }), null);
    const option = (value) => ({ value, selected: false, text: value });
    const theme = Object.assign(basicField('tema'), { options: [option('ENVI'), option('SOCI')] });
    assert.equal(applySuggestion(formWith(theme), { field: 'tema', suggested_value: ['SOCI'] }), true);
    assert.deepEqual(theme.options.map((o) => o.selected), [false, true]);
    assert.equal(fieldLabel('beskrivning'), STRINGS.field_notes);
    assert.deepEqual(orderLikeTheForm(null, [{ field: 'tema' }, { field: 'rubrik' }]).map((s) => s.field), ['rubrik', 'tema']);
  } finally {
    setFields([]);
  }
});

test('without a list of fields, the names and labels are CKAN core ones', () => {
  setFields([]);
  assert.equal(fieldLabel('notes'), STRINGS.field_notes);
  const keywords = basicField('tag_string');
  applySuggestion(formWith(keywords), { field: 'tag_string', suggested_value: ['a'] });
  assert.equal(keywords.value, 'a');
});

// Further fields (2026-11-22): a list of choices as checkboxes, and the choice's label from data-fields.
test('a choice among checkboxes is ticked, and its label shown', () => {
  const { choiceLabel } = require('../../assets/js/review.js');
  setFields([
    { name: 'title', key: 'title', kind: 'text' },
    { name: 'languages', key: 'languages', kind: 'multiple_choice', label: 'Språk',
      choices: [{ value: 'sv', label: 'Svenska' }, { value: 'en', label: 'Engelska' }] },
    { name: 'frequency', key: 'frequency', kind: 'choice', label: 'Uppdateringsfrekvens',
      choices: [{ value: 'http://x/DAILY', label: 'Dagligen' }] }
  ]);
  try {
    const box = (value, checked) => Object.assign(basicField('languages'), { type: 'checkbox', value, checked });
    const boxes = [box('sv', true), box('en', false)];
    const form = {
      querySelector(selector) { return selector === '[name="languages"]' ? boxes[0] : null; },
      querySelectorAll(selector) { return selector === '[name="languages"]' ? boxes : []; }
    };
    assert.equal(currentFieldText(form, 'languages'), 'Svenska');
    assert.equal(applySuggestion(form, { field: 'languages', suggested_value: ['en'] }), true);
    assert.deepEqual(boxes.map((b) => b.checked), [false, true]);
    assert.equal(suggestionDisplayText(form, { field: 'languages', suggested_value: ['sv', 'en'] }), 'Svenska, Engelska');
    assert.equal(choiceLabel(null, 'frequency', 'http://x/DAILY'), 'Dagligen');
    assert.equal(fieldLabel('frequency'), 'Uppdateringsfrekvens');
    const option = (value) => ({ value, selected: false, text: value });
    const select = Object.assign(basicField('frequency'), { options: [option(''), option('http://x/DAILY')] });
    assert.equal(applySuggestion(formWith(select), { field: 'frequency', suggested_value: 'http://x/DAILY' }), true);
    assert.deepEqual(select.options.map((o) => o.selected), [false, true]);
  } finally {
    setFields([]);
  }
});

// Further fields, phase 4 (2026-11-23): a field in several languages, a list of texts, and a period.
test('a field in several languages is read and written in its first language box', () => {
  const { languageBoxOf } = require('../../assets/js/review.js');
  setFields([{ name: 'usage', key: 'usage', kind: 'text', fluent: true },
             { name: 'temporal_coverage', key: 'temporal_coverage', kind: 'period' }]);
  try {
    assert.equal(languageBoxOf('usage-sv'), 'usage');
    assert.equal(languageBoxOf('usage-notes'), null);
    assert.equal(languageBoxOf('temporal_coverage-0-end'), 'temporal_coverage');
    const sv = Object.assign(basicField('usage-sv'), { value: 'Fri' });
    const en = Object.assign(basicField('usage-en'), { value: 'Free' });
    const form = {
      querySelector: () => null,
      querySelectorAll: (selector) => (selector === '[name^="usage-"]' ? [sv, en] : []),
      elements: [sv, en]
    };
    assert.equal(currentFieldText(form, 'usage'), 'Fri');
    assert.equal(applySuggestion(form, { field: 'usage', suggested_value: 'Fri att använda' }), true);
    assert.equal(sv.value, 'Fri att använda');
    assert.equal(en.value, 'Free');
    assert.equal(formDraft(form).usage, 'Fri att använda');   // seen under its own name, so a change counts
  } finally {
    setFields([]);
  }
});

test('a period is written into its start and end boxes, and shown as one', () => {
  setFields([{ name: 'temporal_coverage', key: 'temporal_coverage', kind: 'period' }]);
  try {
    const start = basicField('temporal_coverage-0-start');
    const end = Object.assign(basicField('temporal_coverage-0-end'), { value: '2018-12-31' });
    const boxes = { 'temporal_coverage-0-start': start, 'temporal_coverage-0-end': end };
    const form = {
      querySelector: (selector) => boxes[(/name="([^"]+)"/.exec(selector) || [])[1]] || null,
      querySelectorAll: () => [], elements: [start, end]
    };
    assert.equal(currentFieldText(form, 'temporal_coverage'), '… – 2018-12-31');
    assert.equal(suggestionDisplayText(form, { field: 'temporal_coverage', suggested_value: ['2019-01-01', ''] }),
      '2019-01-01 – …');
    assert.equal(applySuggestion(form, { field: 'temporal_coverage', suggested_value: ['2019-01-01', '2019-12-31'] }), true);
    assert.deepEqual([start.value, end.value], ['2019-01-01', '2019-12-31']);
    assert.deepEqual(formDraft(form).temporal_coverage, ['2019-01-01', '2019-12-31']);
  } finally {
    setFields([]);
  }
});

test('a list of texts fills its boxes, adds one per new item and takes away the ones left over', () => {
  setFields([{ name: 'conforms_to', key: 'conforms_to', kind: 'multiple_text' }]);
  try {
    // ckanext-scheming's list: <ol><li><input name="conforms_to"></li>...</ol>
    const list = { children: [], appendChild(li) { li.parentNode = this; this.children.push(li); },
                   removeChild(li) { this.children.splice(this.children.indexOf(li), 1); li.parentNode = null; } };
    const row = (value) => {
      const li = make(value);
      list.appendChild(li);
      return li;
    };
    const make = (value) => {   // an <li> with its <input>; cloneNode copies it without adding it anywhere
      const li = { parentNode: null, cloneNode: () => make(li.input.value) };
      li.input = Object.assign(basicField('conforms_to'), { value, closest: () => li });
      li.querySelector = () => li.input;
      return li;
    };
    row('INSPIRE');
    row('Gammal');
    row('Äldre');
    const inputs = () => list.children.map((li) => li.input);
    const form = {
      querySelector: (selector) => (selector === '[name="conforms_to"]' ? inputs()[0] : null),
      querySelectorAll: (selector) => (/name="conforms_to"/.test(selector) ? inputs() : [])
    };
    assert.equal(currentFieldText(form, 'conforms_to'), 'INSPIRE\nGammal\nÄldre');
    assert.equal(applySuggestion(form, { field: 'conforms_to', suggested_value: ['INSPIRE', 'ISO 19115, del 1'] }), true);
    assert.deepEqual(inputs().map((i) => i.value), ['INSPIRE', 'ISO 19115, del 1']);
    assert.equal(applySuggestion(form, { field: 'conforms_to', suggested_value: ['A', 'B', 'C', 'D'] }), true);
    assert.deepEqual(inputs().map((i) => i.value), ['A', 'B', 'C', 'D']);
    // The editor's text: one item per line, so an item may hold a comma.
    assert.deepEqual(withEditedValue({ field: 'conforms_to', suggested_value: ['x'] }, 'ISO 19115, del 1\n\nINSPIRE')
      .suggested_value, ['ISO 19115, del 1', 'INSPIRE']);
  } finally {
    setFields([]);
  }
});

test('an empty period is no value, and the metadata language box is used, not the first', () => {
  setFields([{ name: 'temporal_coverage', key: 'temporal_coverage', kind: 'period' },
             { name: 'usage', key: 'usage', kind: 'text', fluent: true, language: 'pt_BR' }]);
  try {
    const start = basicField('temporal_coverage-0-start');
    const end = basicField('temporal_coverage-0-end');
    const en = Object.assign(basicField('usage-en'), { value: 'Free' });
    const pt = Object.assign(basicField('usage-pt'), { value: 'Livre' });
    const form = {
      querySelector: () => null,
      querySelectorAll: (selector) => (selector === '[name^="usage-"]' ? [en, pt] : []),
      elements: [start, end, en, pt]
    };
    const draft = formDraft(form);
    assert.equal(draft.temporal_coverage, undefined);   // two empty date boxes: the rules see no value
    assert.equal(draft.usage, 'Livre');
    assert.equal(currentFieldText(form, 'usage'), 'Livre');
    assert.equal(applySuggestion(form, { field: 'usage', suggested_value: 'Uso livre' }), true);
    assert.deepEqual([en.value, pt.value], ['Free', 'Uso livre']);
  } finally {
    setFields([]);
  }
});

test('a list fieldset named like the list is not read, and a period with no boxes gets them from Add', () => {
  setFields([{ name: 'conforms_to', key: 'conforms_to', kind: 'multiple_text' },
             { name: 'temporal_coverage', key: 'temporal_coverage', kind: 'period' }]);
  try {
    const fieldset = { name: 'conforms_to', tagName: 'FIELDSET', type: 'fieldset' };
    const iso = Object.assign(basicField('conforms_to'), { value: 'ISO', type: 'text' });
    assert.deepEqual(formDraft({ elements: [fieldset, iso] }).conforms_to, 'ISO');

    // ckanext-scheming draws no date boxes for a saved dataset with no period, only "Add".
    const boxes = {};
    const add = { name: 'repeating-add', click() {
      boxes['temporal_coverage-0-start'] = basicField('temporal_coverage-0-start');
      boxes['temporal_coverage-0-end'] = basicField('temporal_coverage-0-end');
    } };
    const group = { querySelector: (selector) => (selector === '[name="repeating-add"]' ? add : null) };
    const label = { closest: () => group };
    const form = {
      querySelector: (selector) => (selector === 'label[for="field-temporal_coverage"]' ? label :
        boxes[(/name="([^"]+)"/.exec(selector) || [])[1]] || null),
      querySelectorAll: () => []
    };
    assert.equal(currentFieldText(form, 'temporal_coverage'), '');
    assert.equal(applySuggestion(form, { field: 'temporal_coverage', suggested_value: ['2019-01-01', ''] }), true);
    assert.equal(boxes['temporal_coverage-0-start'].value, '2019-01-01');
  } finally {
    setFields([]);
  }
});

test('a period is read from its first group, whatever its number (scheming does not renumber)', () => {
  setFields([{ name: 'temporal_coverage', key: 'temporal_coverage', kind: 'period' }]);
  try {
    const start = Object.assign(basicField('temporal_coverage-1-start'), { value: '2019-01-01' });
    const end = Object.assign(basicField('temporal_coverage-1-end'), { value: '2019-12-31' });
    const boxes = { 'temporal_coverage-1-start': start, 'temporal_coverage-1-end': end };
    const form = {
      querySelector: (selector) => boxes[(/name="([^"]+)"/.exec(selector) || [])[1]] || null,
      querySelectorAll: (selector) => (selector === '[name^="temporal_coverage-"]' ? [start, end] : []),
      elements: [start, end]
    };
    assert.equal(currentFieldText(form, 'temporal_coverage'), '2019-01-01 – 2019-12-31');
    assert.deepEqual(formDraft(form).temporal_coverage, ['2019-01-01', '2019-12-31']);
    assert.equal(applySuggestion(form, { field: 'temporal_coverage', suggested_value: ['2020-01-01', ''] }), true);
    assert.deepEqual([start.value, end.value], ['2020-01-01', '']);
  } finally {
    setFields([]);
  }
});

test('matchLanguage follows the server rule (language_codes.py)', () => {
  assert.strictEqual(matchLanguage('sv_SE', ['en', 'sv']), 'sv');
  assert.strictEqual(matchLanguage('sv', ['en', 'sv_SE']), 'sv_SE');
  assert.strictEqual(matchLanguage('pt-BR', ['pt_BR']), 'pt_BR');
  assert.strictEqual(matchLanguage('pt_PT', ['pt_BR']), null);
  assert.strictEqual(matchLanguage('pt', ['pt_BR', 'pt_PT']), null);
  assert.strictEqual(matchLanguage('', ['en']), null);
});

{
  const { t: translate } = require('../../assets/js/review.js');
  require('node:test')('the text under a suggestion is marked as the AI\'s reason', () => {
    assert.equal(translate('suggestion_reason', { reason: 'Expands the abbreviation.' }), 'Why: Expands the abbreviation.');
  });
}

{
  const { pageCandidates, t: translate } = require('../../assets/js/review.js');
  const values = { url: ['  '], landing_page: ['https://example.org/own'], documentation: ['https://example.org/docs', 'https://example.org/own', 'not an address'] };
  const fields = [{ field: 'landing_page', kind: 'landing' }, { field: 'url', kind: 'landing' },
    { field: 'access_url', kind: 'distribution' }, { field: 'documentation', kind: 'documentation' }];
  require('node:test')('the pages to read follow the named fields in order, each address once', () => {
    const found = pageCandidates(fields, (name) => values[name] || [], ['https://example.org/api']);
    assert.deepEqual(found.map((p) => [p.url, p.kind, p.field]), [
      ['https://example.org/own', 'landing', 'landing_page'],
      ['https://example.org/api', 'distribution', 'access_url'],
      ['https://example.org/docs', 'documentation', 'documentation']]);
    assert.deepEqual(pageCandidates([], () => ['https://example.org/a'], []), []);
    const many = Array.from({ length: 15 }, (_, i) => 'https://example.org/' + i);
    assert.equal(pageCandidates([{ field: 'documentation', kind: 'documentation' }], () => many, []).length, 10);
  });
  require('node:test')('the panel says which sort of page was downloaded', () => {
    assert.equal(translate('documentation_age', { age: 'this minute' }), 'Documentation downloaded this minute.');
    assert.equal(translate('distribution_age', { age: 'this minute' }), 'The page of a distribution downloaded this minute.');
  });
}

{
  const { pageKey, t: translate } = require('../../assets/js/review.js');
  require('node:test')('a failed read names the page that failed, not always the landing page', () => {
    assert.equal(translate(pageKey('flow_landing_failed', ['documentation'])),
      'The documentation could not be downloaded. The AI uses only the texts in the form.');
    assert.equal(pageKey('flow_landing_failed', ['landing']), 'flow_landing_failed');
    assert.equal(pageKey('flow_landing_failed', []), 'flow_landing_failed');
    assert.equal(pageKey('flow_landing_failed', ['documentation', 'documentation']), 'flow_documentation_failed');
    assert.equal(pageKey('flow_landing_failed', ['landing', 'documentation']), 'flow_pages_failed');
    assert.equal(pageKey('landing_notice_failed', ['distribution']), 'distribution_notice_failed');
    assert.equal(pageKey('reading_landing_page', ['documentation']), 'reading_documentation_page');
    assert.equal(pageKey('busy_landing_page', ['landing', 'distribution']), 'busy_pages_page');
    // No text of its own for a distribution's https step (its address is not in the form): the landing page's is kept.
    assert.equal(pageKey('flow_landing_needs_https', ['distribution']), 'flow_landing_needs_https');
    assert.equal(pageKey('flow_landing_needs_https', ['documentation']), 'flow_documentation_needs_https');
  });
}

{
  const { landingPageExtractKey: extractKey } = require('../../assets/js/review.js');
  require('node:test')('a review stays current when an address is added after the page that was read', () => {
    const read = { url: 'https://example.org/a', status: 'ready', extract: { summary: 's' }, page: { url: 'https://example.org/a' } };
    const more = Object.assign({}, read, { url: 'https://example.org/a https://example.org/docs' });
    assert.equal(extractKey(read), extractKey(more));
  });
}

{
  const { readPageStillFirst } = require('../../assets/js/review.js');

  test('an address added after the page that was read does not start a new reading', () => {
    const asked = ['https://example.org/gone', 'https://example.org/docs'];
    // The first could not be read, the second was: a third added after them changes nothing.
    assert.equal(readPageStillFirst([...asked, 'https://example.org/more'], asked, 'https://example.org/docs'), true);
    assert.equal(readPageStillFirst(asked, asked, 'https://example.org/gone'), true);
    // An address before the page that was read, or a changed one tried before it, is a new reading.
    assert.equal(readPageStillFirst(['https://example.org/new', ...asked], asked, 'https://example.org/docs'), false);
    assert.equal(readPageStillFirst(['https://example.org/other', 'https://example.org/docs'], asked, 'https://example.org/docs'), false);
    assert.equal(readPageStillFirst(['https://example.org/docs'], [], 'https://example.org/docs'), false);
  });
}

test('fluent: the metadata language box is read and written, not the first one (review 2026-12-13)', () => {
  const names = ['title_translated-en', 'title_translated-sv'];
  setMetadataLanguage('sv');
  assert.equal(fluentTranslatedBox('title', names), 'title_translated-sv');
  setMetadataLanguage('sv_SE');
  assert.equal(fluentTranslatedBox('title', names), 'title_translated-sv');
  setMetadataLanguage('fi');
  assert.equal(fluentTranslatedBox('title', names), 'title_translated-en');   // no box for it: the first, as before
  setMetadataLanguage('');
  assert.equal(fluentTranslatedBox('title', names), 'title_translated-en');
});

test('with English first in the form, the draft and an applied suggestion use the metadata language\'s box', () => {
  // Review 2026-12-13: the helper alone was tested; formDraft and fieldControl must both use it.
  const en = Object.assign(basicField('title_translated-en'), { value: 'Bathing sites' });
  const sv = Object.assign(basicField('title_translated-sv'), { value: 'Badplatser' });
  const form = fluentForm([en, sv]);
  form.querySelectorAll = (selector) => {
    const prefix = /^\[name\^="(.+)"\]$/.exec(selector);
    return prefix ? [en, sv].filter((f) => f.name.startsWith(prefix[1])) : [];
  };
  setMetadataLanguage('sv');
  try {
    assert.equal(formDraft(form).title, 'Badplatser');
    assert.equal(applySuggestion(form, { field: 'title', suggested_value: 'Kommunala badplatser' }), true);
    assert.equal(sv.value, 'Kommunala badplatser');
    assert.equal(en.value, 'Bathing sites');
  } finally {
    setMetadataLanguage('');
  }
});

test('revealSuggestion: opens every folded box around the suggestion, then focuses the suggestion, not its button', () => {
  const outer = { open: false, parentElement: { closest: () => null } };
  const inner = { open: false, parentElement: { closest: () => outer } };
  const done = [];
  const card = {
    scrollIntoView: () => done.push(['scroll', inner.open, outer.open]),
    focus: () => done.push(['focus', inner.open, outer.open])
  };
  const button = { closest: (selector) => (selector === 'details' ? inner : card), focus: () => done.push('button') };
  revealSuggestion(button);
  assert.deepEqual(done, [['scroll', true, true], ['focus', true, true]]);
  assert.equal(card.tabIndex, -1);
});

test('guardUnusedSuggestions: the dialog focuses "back", and nothing is saved or used until the editor chooses', () => {
  const saved = { document: global.document, dialog: global.HTMLDialogElement };
  let dialog = null, focused = null, used = 0, sent = 0, stopped = 0, submit = null;
  const element = (tag) => ({
    tag, children: [], className: '', textContent: '', parentNode: null,
    appendChild(child) { this.children.push(child); child.parentNode = this; },
    setAttribute() {}, close() {}, remove() { this.parentNode = null; },
    addEventListener(type, fn) { if (type === 'click') this.click = fn; },
    focus() { focused = this; }, showModal() { dialog = this; },
    querySelector(selector) {
      for (const child of this.children) {
        if ((' ' + child.className + ' ').includes(' ' + selector.slice(1) + ' ')) return child;
        const found = child.querySelector(selector);
        if (found) return found;
      }
      return null;
    }
  });
  const card = { querySelector: () => null, scrollIntoView() {}, focus() { focused = this; } };
  const pending = { disabled: false, closest: (selector) => (selector === 'details' ? null : card), click() { used += 1; } };
  global.HTMLDialogElement = function () {};
  global.document = { createElement: element, body: element('body'), querySelectorAll: () => [pending] };
  const send = () => submit({ preventDefault() { stopped += 1; }, stopImmediatePropagation() {}, submitter: null });
  try {
    guardUnusedSuggestions({ addEventListener(type, fn) { submit = fn; }, requestSubmit() { sent += 1; send(); } });
    send();
    const buttons = dialog.children[dialog.children.length - 1].children;
    assert.equal(buttons.length, 3);
    assert.equal(focused, buttons[0]);
    buttons[0].click();   // back
    assert.equal(focused, card);
    assert.deepEqual([used, sent, stopped], [0, 0, 1]);
    send();
    dialog.children[dialog.children.length - 1].children[1].click();   // save without them
    assert.deepEqual([used, sent, stopped], [0, 1, 2]);   // the second submit goes through
  } finally {
    global.document = saved.document;
    global.HTMLDialogElement = saved.dialog;
  }
});

test('review.css: a long address cannot widen a column of the comparison', () => {
  const css = require('node:fs').readFileSync(require('node:path').join(__dirname, '../../assets/css/review.css'), 'utf8');
  const columns = css.match(/__compare \{[^}]*grid-template-columns:[^;]*;/g);
  assert.equal(columns.length, 2);
  columns.forEach((rule) => assert.doesNotMatch(rule.replace(/minmax\(0, 1fr\)/g, ''), /1fr/));
});

test('unusedChoices: going back to read the suggestions comes first and stands out; using them all unread does not', () => {
  const choices = unusedChoices();
  assert.deepEqual(choices.map((c) => c.action), ['back', 'save', 'use_and_save']);
  assert.match(choices[0].className, /btn-primary/);
  assert.match(choices[0].className, /ai-metadata-review__unused-back/);   // the dialog focuses it
  assert.doesNotMatch(choices[2].className, /btn-primary/);
});

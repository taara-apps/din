// SPDX-FileCopyrightText: 2026 Nave Kuhar
// SPDX-License-Identifier: GPL-3.0-or-later
//
// Din's quick add, for the website's demo: the same rules as
// src/din/model/quickadd.py, turning "Lunch with Sam tomorrow 1pm at Café Luna"
// into an event. English phrasing only.

const DinQuickAdd = (() => {
const WEEKDAYS = {monday: 0, mon: 0, tuesday: 1, tue: 1, tues: 1, wednesday: 2, wed: 2,
  thursday: 3, thu: 3, thur: 3, thurs: 3, friday: 4, fri: 4, saturday: 5, sat: 5, sunday: 6, sun: 6};
const MONTHS = {};
[["january", "jan"], ["february", "feb"], ["march", "mar"], ["april", "apr"], ["may"], ["june", "jun"],
 ["july", "jul"], ["august", "aug"], ["september", "sep", "sept"], ["october", "oct"],
 ["november", "nov"], ["december", "dec"]].forEach((names, i) => names.forEach(n => { MONTHS[n] = i + 1; }));
const PARTS_OF_DAY = {morning: [9, 0], afternoon: [14, 0], evening: [18, 0], tonight: [19, 0], night: [20, 0],
  noon: [12, 0], lunchtime: [12, 0], midnight: [0, 0]};
const NUMBERS = {a: 1, an: 1, one: 1, two: 2, three: 3, four: 4, five: 5, six: 6, seven: 7, eight: 8, nine: 9,
  ten: 10, eleven: 11, twelve: 12};
const MAX_TEXT = 500, DAY = 1440, MAX_LENGTH = 366 * DAY, MAX_YEARS = 1000;

const byLength = names => names.sort((a, b) => b.length - a.length).join("|");
const R = String.raw;
const WD = byLength(Object.keys(WEEKDAYS));
const WD_PLURAL = "(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday)s";
const MO = byLength(Object.keys(MONTHS));
const NUM = R`\d{1,3}|` + byLength(Object.keys(NUMBERS));
const HOUR = R`\d{1,2}|` + byLength(Object.keys(NUMBERS).filter(n => n.length > 2));
const ORD = "(?:st|nd|rd|th)?";
const AM_PM = R`(?:[ap]\.\s?m\b\.?|(?:am|pm|a|p)\b)`; // also "p.m."
const T = R`(?:\d{1,2}(?:[:.]\d{2})?\s*${AM_PM}|\d{1,2}:\d{2}|noon|midnight)`;
const T_LOOSE = R`(?:\d{1,2}(?:[:.]\d{2})?\s*${AM_PM}?|noon|midnight)`;
const TO = R`\s*(?:-|–|to\b|through\b|thru\b|until\b|till\b)\s*`;
const NEXT_IN_LIST = R`(?:\s*[,&/]\s*(?:and\s+)?|\s+and\s+|\s+)`;
const AND = R`(?:\s*[,&/]\s*(?:and\s+)?|\s+and\s+)`;
const NOT_A_TIME = R`(?!\s*(?:am\b|pm\b|a\b|p\b|[:/]|\.\d))`;
// "sat" and "sun" are words too ("sun cream"): days only where a day would be.
const DAY_WORD = R`(?:(?!(?:sat|sun)\b)(?:${WD})\b|(?:sat|sun)\b(?=\s*(?:$|[,.\d@&/–-]|`
  + R`(?:at|and|to|from|for|until|noon|morning|afternoon|evening|night|next)\b)))`;
const A_WEEKDAY = `(${DAY_WORD})`;
// The day it's on, when "read fridays" is only a title. "swim tuesdays from tomorrow" says when it starts.
const ONE_DAY = R`(?<!from )(?<!starting )(?<!until )(?<!till )(?<!through )(?<!to )(?<!and )(?<!& )(?<!, )`
  + R`(?<!&)(?<!,)(?<!/)(?<!/ )(?<!ing on )(?<!next )(?<!this )\b(?:today\b|tomorrow\b|tmrw\b|tmr\b|tonight\b|`
  + R`(?:this|next)\s+(?:${WD})\b|${DAY_WORD})`;
const BEFORE = "(?:before(?:hand)?|early|earlier|prior|ahead|in advance)";
const IN_THE_MORNING = R`\b(?:in the\s+(?:morning|afternoon|evening)|at night)\b`;
// After "a 10 min reminder", unless that's what it's about ("buy 5 minute reminder app").
const AFTER_REMINDER = R`(?=\s*(?:$|[,.@\d]|(?:at|on|from|for|until|every|today|tomorrow|tmrw|tmr|tonight|`
  + R`this|next|noon|${WD}|${MO})\b))`;
const HOW_LONG = R`(\d{1,3}(?:\.\d+)?|(?:half an|an?|one|two|three|four|five|ten|the)(?=[\s-]))`
  + R`[\s-]*(m|mins?|minutes?|h|hrs?|hours?|days?|weeks?)`;
const MAX_REMINDER = 4 * 7 * DAY; // as in Din's event form
// A date after a weekday: "friday 6 october".
const DATED = R`[,.]?\s+(?:the\s+)?(?:\d{1,2}${ORD}\s+(?:of\s+)?(?:${MO})\b|(?:${MO})\.?\s+\d|`
  + R`\d{4}-\d|\d{1,2}/\d)`;
const DAY_OF = R`(?:(?:${WD})\b[,.]?\s+)?`; // the weekday of a date, maybe
const AFTER_DAY = R`(?=\s*(?:$|[,.@\d]|(?:at|from|for|until|noon|morning|afternoon|evening)\b))`;

// Days are plain dates; "weekday" counts from Monday = 0, as in Python.
const addDays = (d, n) => new Date(d.getFullYear(), d.getMonth(), d.getDate() + n);
const daysBetween = (a, b) => Math.round((b - a) / (DAY * 60000));
const weekday = d => (d.getDay() + 6) % 7;
const atTime = (d, [h, m]) => new Date(d.getFullYear(), d.getMonth(), d.getDate(), h, m);
const minutes = n => n * 60000;
const number = s => NUMBERS[s] || +s;
const orNull = s => +(s || 0) || null;

// What people type, almost as the rules below read it: "dentist wendsday 330pm" becomes
// "dentist wednesday 3:30pm". The same as src/din/model/forgiving.py.
const DAY_NAMES = Object.keys(WEEKDAYS).filter(name => name.endsWith("day"));
const MONTH_NAMES = ["january", "february", "september", "october", "november", "december", "august"];
const LIKELY = [...DAY_NAMES, ...DAY_NAMES.map(name => name + "s"), "tomorrow", "tonight"];
// Words and names of their own, however close they are to one of those.
const WORDS = new Set(`
  augusta auguste augustin augusto augusts deceiver decembers decenter freda frida fridah monay monda mondal
  mondale nonmember novembers octobers saturnal septembers sturdy sunda sundae sundaes sundar sundara sundas
  sundial sundries sundry sunray sunrays`.trim().split(/\s+/));
// Too short, or too different, to be known by their letters.
const byTypo = meant => Object.fromEntries(
  Object.entries(meant).flatMap(([word, typos]) => typos.split(" ").map(typo => [typo, word])));
const SHORT = byTypo({
  today: "2day 2dy tdy",
  tomorrow: "2moro 2morrow 2mrw tmrrw tmrow tmoro tmw tomoro tomorro tomoz",
  tonight: "2nite 2night tonite tnite",
  wednesday: "weds wednes",
  every: "evry evrey eveyr evrry",
  until: "til untill untl",
  next: "nxt",
});
const SHORT_MONTHS = byTypo({
  april: "aprl apirl arpil aprli appril aprill",
  march: "marhc mrach macrh",
  june: "juen jnue",
  july: "jully juyl jluy",
});
const TODAY = R`(?:today|tomorrow|tomorow|tommorow|tommorrow|tmrw|tmr|tonight|${WD})`;
const SURE_ORD = "(?:st|nd|rd|th)";
const CLOCK = R`(\d{1,2})(?:[:.]([0-5]\d))?(?:\s*(am|pm)\b)?`;
// Where a time may end: "tomorrow 3 with Sam", but not "tomorrow 3 apples".
const END = R`(?=\s*(?:$|[,@]|(?:at|on|with|in|for|from|until|every|${TODAY})\b))`;
// "monday 1 on 1", "tomorrow 2 for 1 tickets", but not "tomorrow 3 for 1 hour".
const NOT_A_PAIR = R`(?!\s+(?:on\s+\d{1,2}|(?:for|in)\s+(?:1|\3))\b`
  + R`(?![.:/]\d|\s*-?(?:m|mins?|minutes?|h|hrs?|hours?|days?|weeks?|months?|people|guests|${MO})\b))`;
const NOT_BESIDE = R`(?!\s*(?:before|early|earlier|late|later|after|ahead|past)\b)`;
const MORNING = /\b(?:morning|breakfast)\b/;
const EVENING = /\b(?:evening|night|tonight|dinner|supper|drinks|party|movie|concert)\b/;
const BEFORE_THE = new RegExp(R`\b(?:the|every|${MO})\b[.,]?\s*$`);
const IN_A_LIST = new RegExp(R`\b(?:every|other|second|to|(?:${WD})s?)[\s,&/–-]*(?:and\s+)?$`);

// How many letters are missing, wrong, too many or swapped with the next.
function steps(typed, meant) {
  let older, before = [], row = Array.from({length: meant.length + 1}, (_, i) => i);
  for (let i = 1; i <= typed.length; i++) {
    [older, before, row] = [before, row, [i]];
    for (let j = 1; j <= meant.length; j++) {
      const [a, b] = [typed[i - 1], meant[j - 1]];
      let n = Math.min(before[j] + 1, row[j - 1] + 1, before[j - 1] + (a !== b ? 1 : 0));
      if (i > 1 && j > 1 && a === meant[j - 2] && typed[i - 2] === b) n = Math.min(n, older[j - 2] + 1);
      row.push(n);
    }
  }
  return row[meant.length];
}

// The word that was probably meant, or null if it's fine, or none is near.
function nearest(word, likely) {
  if (word.length < 5 || WORDS.has(word) || likely.includes(word)) return null;
  let best = null, fewest = 3;
  for (const other of likely) {
    // Two mistakes only in a long word, and the first letter is nearly always right.
    const most = other.length >= 8 ? 2 : 1;
    if (other[0] !== word[0] || Math.abs(other.length - word.length) > most) continue;
    const n = steps(word, other);
    if (n <= most && n < fewest) [best, fewest] = [other, n];
  }
  return best;
}

const hasOwn = (o, key) => Object.prototype.hasOwnProperty.call(o, key);
const meantWord = m => (hasOwn(SHORT, m[2]) ? SHORT[m[2]] : nearest(m[2], LIKELY));
const meantMonth = m => (hasOwn(SHORT_MONTHS, m[2]) ? SHORT_MONTHS[m[2]] : nearest(m[2], MONTH_NAMES));
const in24 = (hour, half) => (half ? hour % 12 + (half === "pm" ? 12 : 0) : hour);
// Before "5th 3pm", but not "july 5th 3pm" or "every 5th".
const theDay = (m, text) => (BEFORE_THE.test(text.slice(0, m.index + m[1].length)) ? null : `the ${m[3]}`);
// Before "mon/wed/fri", unless it's the rest of a list, or "every" is there.
const everyDays = (m, text) => (IN_A_LIST.test(text.slice(0, m.index + m[1].length)) ? null : "every ");
const dashedDate = m => `${m[3]}/${m[4]}/${m[5]}`;

// "3-4", "3pm to 4": both said in full. What isn't said is guessed as for "at 3".
function bothHours(m, text) {
  const [first, minute, half, last, lastMinute, lastHalf] = m.slice(3, 9);
  let a = +first;
  const b = +last;
  if (a > 23 || b > 23 || (half && !(a >= 1 && a <= 12)) || (lastHalf && !(b >= 1 && b <= 12))) return null;
  if (half) {
    a = in24(a, half);
  } else if (lastHalf) { // "1-2pm" is 1 PM, but "9-5pm" is 9 AM
    const hinted = a >= 1 && a <= 12 ? in24(a, lastHalf) : a;
    if (hinted * 60 + +(minute || 0) <= in24(b, lastHalf) * 60 + +(lastMinute || 0)) a = hinted;
  } else if (a >= 1 && a <= 12 && !first.startsWith("0")) {
    let pm = a < 8 || a === 12;
    if (MORNING.test(text)) pm = a === 12;
    else if (EVENING.test(text)) pm = a !== 12;
    a = a % 12 + (pm ? 12 : 0);
  }
  const start = a * 60 + +(minute || 0);
  let end = in24(b, lastHalf) * 60 + +(lastMinute || 0);
  if (!lastHalf && b <= 12 && end <= start && start < end + 720) end += 720;
  const clock = n => `${String(Math.floor(n / 60)).padStart(2, "0")}:${String(n % 60).padStart(2, "0")}`;
  return end < 1440 ? `${clock(start)}-${clock(end)}` : null;
}

// In order: a pattern, and what its group 2 becomes: a text, where {3} is group 3, or a function
// (match, whole text) that may say null. Group 1 is only what has to stand before.
const RULES = [
  [R`(^|[^\w'’-])(\d?[a-z]+(?:-day)?)(?![\w'’])`, meantWord],
  [R`(\b\d{1,2}${SURE_ORD}?\s*(?:of\s+)?)([a-z]{4,})\b`, meantMonth],
  [R`(\b)([a-z]{4,})(?=\.?\s*\d{1,2}(?:st|nd|rd|th)?\b)`, meantMonth],
  // Dates.
  [R`(\b)((${MO})(\d{1,2}${SURE_ORD}?))\b(?![:.]\d)`, "{3} {4}"],
  [R`(\b)((\d{1,2}${SURE_ORD}?)(${MO}))\b`, "{3} {4}"],
  [R`(^|[^\d/-])((\d{1,2})-(\d{1,2})-(\d{4}))(?![\d-])`, dashedDate],
  [R`(^|[^\d/.-])((\d{4})[/.](\d{1,2})[/.](\d{1,2}))(?![\d/-])`, "{3}-{4}-{5}"],
  [R`(\b(?:on|by)\s+)((\d{1,2}${SURE_ORD}))\b(?!\s+(?:of\s+)?(?:${MO})\b)${END}`, "the {3}"],
  [R`(^|\s)((\d{1,2}${SURE_ORD}))(?=,?\s+(?:at\s+)?\d{1,2}(?:[:.]\d\d)?\s*[ap]m\b)`, theDay],
  [R`(\b)((?:this\s+|the\s+)?coming)(?=\s+(?:${WD})\b)`, "this"],
  [R`(\b)(after\s+(\d{1,2}|two|three|four|five|six)\s+(days|weeks|months))${END}`, "in {3} {4}"],
  [R`(\b)((\d{1,2}|two|three|four|five|six)\s+(days|weeks|months)\s+later)\b`, "in {3} {4}"],
  [R`(\bin\s+)(a\s+couple\s+(?:of\s+)?)(?=(?:days|weeks|months|hours)\b)`, "2 "],
  // Repeats.
  [R`(\b)(each)(?=\s+(?:other\s+)?(?:day|week|month|year|weekday|weekend|${WD})\b)`, "every"],
  [R`(\b)(every\s+single)(?=\s+(?:day|week|month|year|${WD})\b)`, "every"],
  [R`(\b)(every\s*day)(?=\s*(?:$|[,@\d]|(?:at|from|until|in|for|starting)\b))`, "every day"],
  [R`(\b)(every\s+(morning|afternoon|evening))\b`, "every day in the {3}"],
  [R`(\b)(every\s+night)\b`, "every day at night"],
  [R`(\b)(once\s+(?:a|every|per)\s+(day|week|month|year))\b`, "every {3}"],
  [R`(\b)(every\s+(\d{1,2}${SURE_ORD})(?:\s+of\s+(?:the|each|every)\s+month)?)${END}`, "monthly on the {3}"],
  [R`(\b)((?:on\s+)?(?:the\s+)?(\d{1,2}${SURE_ORD})\s+of\s+(?:each|every)\s+month)\b`, "monthly on the {3}"],
  [R`(^|\s)()(?=(?:${WD})(?:\s*/\s*(?:${WD}))+\b)`, everyDays],
  [R`(^|\s)()(?=(?:${WD})(?:(?:\s*[,&]\s*|\s+)(?:and\s+)?(?:${WD})){2,}\b)`, everyDays],
  // Lengths.
  [R`(\b)(?<!in )(?<!an )(?<!1 )(?<!one )((?:for\s+)?(?:(?:an?|1|one)\s+)?hour\s+and\s+a\s+half)\b${NOT_BESIDE}`,
    "for an hour and a half"],
  [R`(\b)(?<!in )(?<!for )(?<!every )(?<!an )(half\s+(?:an\s+)?hour)\b${NOT_BESIDE}`, "for half an hour"],
  [R`(\b)(?<!in )(for\s+half\s+hour)\b`, "for half an hour"],
  [R`(\b)(?<!in )((?:for\s+)?([1-9])\s+and\s+a\s+half\s+hours)\b${NOT_BESIDE}`, "for {3}.5 hours"],
  [R`(\bat\s+)((\d|1\d|2[0-3])h)\b(?!\s?\d)`, "{3}:00"],
  // Up to 8: "lunch 12h" is no length.
  [R`(\b)(?<!in )(?<!for )(?<!at )(?<![.:\d])(([0-8](?:\.\d+)?)\s?h)\b(?!\s?\d)${NOT_BESIDE}`, "for {3} hours"],
  // Times.
  [R`(\b)(mid-?day)${END}`, "noon"],
  [R`(\b)((\d{1,2});([0-5]\d))(?!\d)`, "{3}:{4}"],
  [R`(\b)((1[0-2]|0?[1-9])([0-5]\d)\s?([ap]m))\b`, "{3}:{4}{5}"],
  [R`(\bat\s+)((\d{1,2})[ ,]([0-5]\d)\s?([ap]m))\b`, "{3}:{4}{5}"],
  [R`(\b)(?<!for )(?<!in )(?<![.:\d])((1[3-9]|2[0-3])\s?h\s?([0-5]\d))\b`, "{3}:{4}"],
  [R`(\b)(?<!for )(?<!in )(?<![.:\d])((1[3-9]|2[0-3])\s?h)\b(?!\s?\d)`, "{3}:00"],
  [R`(\b)(([01]\d|2[0-3])([0-5]\d)\s?(?:hrs|hours|h))\b`, "{3}:{4}"],
  // (2000 to 2099 are years.)
  [R`(\b${TODAY}\s+)(([01]\d|2[1-3])([0-5]\d))${END}`, "{3}:{4}"],
  [R`(^|(?<!\broom)(?<!\bflight)(?<!\bbus)(?<!\btrain)(?<!\binvoice)(?<!\border)(?<!\bbill)(?<!\bticket)`
    + R`(?<!\bapartment)(?<!\brent)\s)((0[6-9]|1\d|2[1-3])(15|30|45))(?=\s+${TODAY}\b)`,
    "{3}:{4}"],
  [R`(\b${TODAY}\s+)((\d{1,2})\s?-?ish)\b`, "at {3}"],
  [R`(\b)(?<!at )((\d{1,2}(?::[0-5]\d)?\s?(?:[ap]m)?)\s?-?ish)\b${END}`, "at {3}"],
  [R`(\bat\s+)((\d{1,2}(?::[0-5]\d)?\s?(?:[ap]m)?)\s?-?ish)\b`, "{3}"],
  [R`(\b)((?:between|btwn|btw|b/w)\s+${CLOCK}\s*(?:and|&|to|-|–)\s*${CLOCK})${END}`, bothHours],
  [R`(\b(?:${TODAY}|from|at)\s+)(${CLOCK}\s*(?:-|–|to\b|until\b|till\b)\s*${CLOCK})${END}`, bothHours],
  [R`(\b)((\d{1,2})(?:[:.]([0-5]\d))?\s*([ap]m)\s*(?:-|–|to\b|until\b|till\b)\s*${CLOCK})${END}`, bothHours],
  [R`(\b${TODAY},?\s+)((1[0-2]|[1-9]))${END}${NOT_A_PAIR}`, "at {3}"],
  [R`(^|\s)(@\s*(1[0-2]|[1-9]))${END}`, "at {3}"],
].map(([pattern, becomes]) => [new RegExp(pattern, "g"), becomes]);

// The text as it was probably meant, the same in small letters, and for each character
// which ones of the typed text it stands for.
function forgive(text, lower) {
  const spans = Array.from(text.split(""), (_, i) => [i, i + 1]);
  for (const [re, becomes] of RULES) {
    let m, at = 0;
    while (at <= lower.length && (re.lastIndex = at, m = re.exec(lower)) !== null) {
      let start = m.index + m[1].length, end = start + m[2].length;
      let made = typeof becomes === "string" ? becomes.replace(/\{(\d)\}/g, (_, n) => m[n]) : becomes(m, lower);
      at = Math.max(m.index + m[0].length, at + 1);
      if (made === null || made === lower.slice(start, end)) continue;
      let here = [spans[start][0], spans[start][0]]; // something added stands for nothing
      if (end > start) {
        here = [spans[start][0], spans[end - 1][1]];
        // Where an earlier change is changed again, they are one.
        while (start > 0 && spans[start - 1][1] > here[0]) {
          start--;
          made = lower[start] + made;
          here = [Math.min(here[0], spans[start][0]), here[1]];
        }
        while (end < spans.length && spans[end][0] < here[1]) {
          made += lower[end];
          here = [here[0], Math.max(here[1], spans[end][1])];
          end++;
        }
      }
      text = text.slice(0, start) + made + text.slice(end);
      lower = lower.slice(0, start) + made + lower.slice(end);
      spans.splice(start, end - start, ...Array(made.length).fill(here));
      at = Math.max(at + made.length - (end - start), start + made.length);
    }
  }
  return [text, lower, spans];
}

// The input, with recognized phrases blanked out as they're used.
class Text {
  constructor(text) {
    this.typed = text;
    // Letters with accents are letters too, which \b and \w don't know here.
    const lower = text.split("").map(c => (c.toLowerCase().length === 1 ? c.toLowerCase() : c)).join("")
      .replace(/[^\x00-\x7f]/g, c => (/[\p{L}\p{N}]/u.test(c) ? "_" : c));
    // From here on it's the text as it was meant; spans say which typed characters each stands for.
    [this.original, this.lower, this.spans] = forgive(text, lower);
    this.free = Array(this.lower.length).fill(true);
  }
  isFree(start, end) {
    return this.free.slice(start, end).every(Boolean);
  }
  find(pattern) {
    const re = new RegExp(pattern, "g");
    let m;
    while ((m = re.exec(this.lower)) !== null) {
      if (this.isFree(m.index, m.index + m[0].length)) return m;
      if (m[0].length === 0) re.lastIndex++;
    }
    return null;
  }
  take(m) {
    this.takeRange(m.index, m.index + m[0].length);
  }
  takeRange(start, end) {
    for (let i = start; i < end; i++) this.free[i] = false;
  }
  // What's free there, as it was typed.
  said(start, end) {
    let out = "", i = start, n;
    for (; i < end; i = n) {
      const [from, to] = this.spans[i];
      for (n = i; n < this.spans.length && this.spans[n][0] === from && this.spans[n][1] === to;) n++;
      if (this.isFree(i, n)) out += this.typed.slice(from, to);
      else for (let k = i; k < n; k++) out += this.free[k] ? this.original[k] : " "; // partly understood
    }
    return out;
  }
}

function parseTime(s, hint) {
  s = s.trim().toLowerCase();
  if (s in PARTS_OF_DAY) return [PARTS_OF_DAY[s], null];
  const m = /^(\d{1,2})(?:[:.](\d{2}))?\s*([ap]\.\s?m\.?|am|pm|a|p)?$/.exec(s);
  if (!m) return null;
  let hour = +m[1];
  const minute = +(m[2] || 0);
  const meridiem = (m[3] || hint || "").slice(0, 1);
  if (hour > 23 || minute > 59) return null;
  if (meridiem === "p" && hour < 12) hour += 12;
  else if (meridiem === "a" && hour === 12) hour = 0;
  return [[hour, minute], meridiem || null];
}

const cmpTime = (a, b) => a[0] * 60 + a[1] - (b[0] * 60 + b[1]);
const nextWeekday = (today, wd) => addDays(today, ((wd - weekday(today)) % 7 + 7) % 7);
const weekdayNextWeek = (today, wd) => addDays(today, 7 - weekday(today) + wd);

// Without a year, the next such day: "jan 5" in December means next January.
function withYear(month, dom, year, today) {
  for (let y = year || today.getFullYear(); y < (year || today.getFullYear()) + (year ? 1 : 9); y++) {
    const d = new Date(y, month - 1, dom);
    if (y < 100 || dom < 1 || d.getMonth() !== month - 1) continue; // no such day
    if (year || d >= today) return d;
  }
  return null;
}

// The same day n months later, or that month's last day if it's shorter.
function addMonths(d, n) {
  const last = new Date(d.getFullYear(), d.getMonth() + n + 1, 0);
  return new Date(last.getFullYear(), last.getMonth(), Math.min(d.getDate(), last.getDate()));
}

function later(d, n, unit) {
  if (unit.startsWith("month")) return addMonths(d, n);
  if (unit.startsWith("year")) return addMonths(d, 12 * n);
  return addDays(d, n * (unit.startsWith("week") ? 7 : 1));
}

function numeric(m, today) {
  const a = +m[1], b = +m[2];
  const [month, dom] = monthFirst() ? [a, b] : [b, a];
  let year = m[3] ? +m[3] : null;
  if (year !== null && year < 100) year += 2000;
  return withYear(month, dom, year, today);
}

function nextDom(day, today) {
  for (let n = 0; n < 12; n++) {
    const first = new Date(today.getFullYear(), today.getMonth() + n, 1);
    const d = withYear(first.getMonth() + 1, day, first.getFullYear(), today);
    if (d && d >= today) return d;
  }
  return null;
}

// Does this locale write dates month first (9/30) or day first (30/9)?
function monthFirst() {
  const parts = new Intl.DateTimeFormat().formatToParts(new Date(2000, 11, 31));
  return parts.findIndex(p => p.type === "month") < parts.findIndex(p => p.type === "day");
}

// Dates written with their number: a pattern, and the day it means given (match, today).
const WRITTEN_DATES = [
  [R`(\d{4})-(\d{1,2})-(\d{1,2})\b`, (m, d) => (+m[1] ? withYear(+m[2], +m[3], +m[1], d) : null)],
  [R`(${MO})\.?\s+(\d{1,2})${ORD}(?:,?\s+(\d{4}))?\b`, (m, d) => withYear(MONTHS[m[1]], +m[2], orNull(m[3]), d)],
  [R`(?:the\s+)?(\d{1,2})${ORD}\s+(?:of\s+)?(${MO})\b(?:,?\s+(\d{4})\b)?`,
    (m, d) => withYear(MONTHS[m[2]], +m[1], orNull(m[3]), d)],
];
// The same next to a weekday. "friday 1/2 day off" and "friday 1.5 km" are no dates, so
// numbers alone need a year, or an end where a date would end.
const DATES_BY_A_WEEKDAY = [
  ...WRITTEN_DATES,
  [R`(\d{1,2})[/.](\d{1,2})[/.](\d{4}|\d{2})\b`, numeric],
  [R`(\d{1,2})/(\d{1,2})()\b${AFTER_DAY}`, numeric],
  [R`(?:the\s+)?(\d{1,2})(?:st|nd|rd|th)\b${AFTER_DAY}`, (m, d) => nextDom(+m[1], d)],
];
// Every date, in the same form.
const DATES = [
  [R`(${NUM})\s+(days?|weeks?)\s+(?:from|after)\s+(${WD}|tomorrow)\b`,
    (m, d) => later(m[3] in WEEKDAYS ? nextWeekday(d, WEEKDAYS[m[3]]) : addDays(d, 1), number(m[1]), m[2])],
  [R`(?:the\s+)?day after tomorrow\b`, (m, d) => addDays(d, 2)],
  [R`today\b`, (m, d) => d],
  [R`(?:tomorrow|tomorow|tommorow|tommorrow|tmrw|tmr)\b`, (m, d) => addDays(d, 1)],
  [R`(${WD})\s+(?:of\s+)?next week\b`, (m, d) => weekdayNextWeek(d, WEEKDAYS[m[1]])],
  [R`next week\s+(?:on\s+)?(${WD})\b`, (m, d) => weekdayNextWeek(d, WEEKDAYS[m[1]])],
  [R`next\s+(${WD})\b`, (m, d) => weekdayNextWeek(d, WEEKDAYS[m[1]])],
  [R`this\s+(${WD})\b`, (m, d) => nextWeekday(d, WEEKDAYS[m[1]])],
  ...WRITTEN_DATES, // before a weekday alone: "friday prayers 5 january"
  [A_WEEKDAY, null], // see takeAWeekday
  [R`(\d{1,2})[/.](\d{1,2})(?:[/.](\d{4}|\d{2}))?\b`, numeric],
  [R`in\s+(${NUM})\s+((?:day|week|month|year)s?)\b`, (m, d) => later(d, number(m[1]), m[2])],
  [R`(${NUM})\s+((?:day|week|month|year)s?)\s+from\s+(?:now|today)\b`, (m, d) => later(d, number(m[1]), m[2])],
  [R`next week\b`, (m, d) => weekdayNextWeek(d, 0)],
  [R`next month\b`, (m, d) => new Date(d.getFullYear(), d.getMonth() + 1, 1)],
  [R`(?:at\s+)?(?:the\s+)?end of (?:the\s+|this\s+)?month\b`,
    (m, d) => new Date(d.getFullYear(), d.getMonth() + 1, 0)],
  [R`the\s+(\d{1,2})(?:st|nd|rd|th)\b${AFTER_DAY}`, (m, d) => nextDom(+m[1], d)],
];

// "friday 5 january" or "5 january, friday": one day, said twice. The date says more, so
// it's the one that counts.
function takeWeekdayAndDate(t, prefix, today) {
  const matchAt = (pattern, at) => {
    const re = new RegExp(pattern, "y");
    re.lastIndex = at;
    return re.exec(t.lower);
  };
  for (const [pattern, dayOf] of DATES_BY_A_WEEKDAY) {
    let w = t.find(R`${prefix}(?:(?:this|next)\s+)?(${WD})\b[,.]?\s+(?=${pattern})`), m, start, end;
    if (w) {
      m = matchAt(pattern, w.index + w[0].length);
      [start, end] = [w.index, m.index + m[0].length];
    } else if ((m = t.find(prefix + pattern))) {
      w = matchAt(R`,?\s+\(?(${DAY_WORD})\)?`, m.index + m[0].length);
      if (!w) continue;
      [start, end] = [m.index, w.index + w[0].length];
    } else continue;
    const day = t.isFree(start, end) ? dayOf(m, today) : null;
    if (day && Math.abs(day.getFullYear() - today.getFullYear()) <= MAX_YEARS) {
      t.takeRange(start, end);
      return day;
    }
  }
  return null;
}

// Of several, the one where a day would be said: "sunday roast saturday 6pm" is on saturday.
function takeAWeekday(t, prefix, today) {
  const found = [...t.lower.matchAll(new RegExp(prefix + A_WEEKDAY, "g"))]
    .filter(m => t.isFree(m.index, m.index + m[0].length));
  if (!found.length) return null;
  const atTheEnd = m => {
    const end = m.index + m[0].length;
    const after = t.lower.slice(end).split("").map((c, i) => (t.free[end + i] ? c : " ")).join("");
    return !/[^ ,.\-–]/.test(after) || !t.free[Math.min(end + 1, t.free.length - 1)] || ",.@".includes(after[0]);
  };
  const m = found.find(one => /^(?:starting|on|by) /.test(one[0]) || atTheEnd(one)) || found[0];
  t.take(m);
  return nextWeekday(today, WEEKDAYS[m[1]]);
}

function takeDate(t, prefix, today) {
  const both = takeWeekdayAndDate(t, prefix, today);
  if (both) return both;
  for (const [pattern, dayOf] of DATES) {
    if (pattern === A_WEEKDAY) {
      const said = takeAWeekday(t, prefix, today);
      if (said) return said;
      continue;
    }
    const m = t.find(prefix + pattern);
    const day = m && dayOf(m, today);
    if (day && Math.abs(day.getFullYear() - today.getFullYear()) <= MAX_YEARS) { t.take(m); return day; }
  }
  return null;
}

// "remind me 10 min before", "with a 1 hour reminder": minutes, and if it's said in days.
function takeReminder(t) {
  const m = t.find(R`\b(?:and\s+|with\s+an?\s+)?(?:remind(?:\s+me)?|reminder|alert|alarm|notify\s+me)\s+`
      + R`(?:at\s+|for\s+)?${HOW_LONG}\s+${BEFORE}\b`)
    || t.find(R`\b(?:with\s+an?\s+)?reminder\s+${HOW_LONG}(?=\s*(?:$|,))`)
    || t.find(R`\bwith\s+(?:an?\s+)?${HOW_LONG}\s+reminder\b`)
    || t.find(R`\b(?:an?\s+)?${HOW_LONG}\s+reminder\b${AFTER_REMINDER}`);
  if (!m) return null;
  const n = m[1] === "half an" ? 0.5 : m[1] === "the" ? 1 : number(m[1]);
  const unit = {m: 1, h: 60, d: DAY, w: 7 * DAY}[m[2][0]];
  const before = Math.floor(n * unit + 0.5);
  if (before > MAX_REMINDER) return null;
  t.take(m);
  return [before, unit >= DAY];
}

function takeRepeat(t, ev) {
  let m;
  if ((m = t.find(R`\bevery\s+(${WD})${TO}(${WD})\b(?!${DATED})`))) {
    const first = WEEKDAYS[m[1]], last = WEEKDAYS[m[2]];
    ev.freq = "weekly";
    for (let i = 0; i <= (last - first + 7) % 7; i++) ev.byday.push((first + i) % 7);
    ev.byday.sort();
  } else if ((m = t.find(R`\bevery\s+(${NUM})\s+weeks?\s+(?:on\s+)?((?:${WD})s?\b(?:${NEXT_IN_LIST}(?:${WD})s?\b)*)`))) {
    ev.freq = "weekly";
    ev.byday = [...new Set(m[2].match(new RegExp(WD, "g")).map(d => WEEKDAYS[d]))].sort();
    ev.interval = Math.max(1, number(m[1]));
  } else if ((m = t.find(R`\bevery\s+(other\s+|second\s+)?((?:${WD})s?\b(?:${NEXT_IN_LIST}(?:${WD})s?\b)*)`))
      || (m = t.find(R`\b(?:on\s+)?()(${WD_PLURAL}\b(?:${NEXT_IN_LIST}${WD_PLURAL}\b|${AND}(?:${WD})\b)*)`))) {
    if (!/^(?:every|on )/.test(m[0]) && t.find(ONE_DAY)) return;
    ev.freq = "weekly";
    ev.byday = [...new Set(m[2].match(new RegExp(WD, "g")).map(d => WEEKDAYS[d]))].sort();
    ev.interval = m[1] ? 2 : 1;
  } else if ((m = t.find(R`\bevery\s+(?:(other|second|${NUM})\s+)?(day|weekday|weekend|week|fortnight|month|year)s?\b`
      + R`|\b(daily|weekly|biweekly|fortnightly|monthly|yearly|annually|weekdays|weekends)\b`))) {
    const unit = m[2] || m[3], every = m[1];
    ev.freq = {day: "daily", daily: "daily", month: "monthly", monthly: "monthly", year: "yearly",
      yearly: "yearly", annually: "yearly"}[unit] || "weekly";
    if (unit.startsWith("weekday")) ev.byday = [0, 1, 2, 3, 4];
    else if (unit.startsWith("weekend")) ev.byday = [5, 6];
    if (every) ev.interval = every === "other" || every === "second" ? 2 : Math.max(1, number(every));
    if (["fortnight", "fortnightly", "biweekly"].includes(unit)) ev.interval *= 2;
  }
  if (m) t.take(m);
}

// Sets until or count; returns a length ("for 10 days") to count from the start.
function takeRepeatEnd(t, ev, today) {
  let m;
  if ((m = t.find(R`\b(?:for\s+)?(${NUM})\s+times\b`))) {
    ev.count = Math.max(1, number(m[1]));
    t.take(m);
  } else if ((m = t.find(R`\bfor\s+(${NUM})\s+((?:day|week|month|year)s?)\b`))) {
    t.take(m);
    return [number(m[1]), m[2]];
  } else if ((m = t.find(R`\b(until|till|through|thru)\s+(?:the\s+)?(end of\s+)?(${MO})\b(?!\.?\s+\d)`))) {
    let first = withYear(MONTHS[m[3]], 1, null, today);
    if (m[1] === "through" || m[1] === "thru" || m[2]) first = addMonths(first, 1); // the whole month too
    ev.until = addDays(first, -1);
    t.take(m);
  } else {
    ev.until = takeDate(t, R`\b(?:until|till|through|thru|ending)\s+(?:on\s+)?`, today);
  }
  return null;
}

// Several days: the first and the last.
function takeDays(t, today) {
  let m, first = null, last = null;
  if ((m = t.find(R`\b(?:from\s+)?${DAY_OF}(${MO})\.?\s+(\d{1,2})${ORD}${TO}${DAY_OF}(?:(${MO})\.?\s+)?(\d{1,2})${ORD}\b${NOT_A_TIME}`))) {
    first = withYear(MONTHS[m[1]], +m[2], null, today);
    last = first && withYear(MONTHS[m[3] || m[1]], +m[4], null, first);
  } else if ((m = t.find(R`\b(?:from\s+)?${DAY_OF}(?:the\s+)?(\d{1,2})${ORD}(?:\s+(${MO}))?${TO}${DAY_OF}(?:the\s+)?(\d{1,2})${ORD}\s+(?:of\s+)?(${MO})\b`))) {
    first = withYear(MONTHS[m[2] || m[4]], +m[1], null, today);
    last = first && withYear(MONTHS[m[4]], +m[3], null, first);
  } else if ((m = t.find(R`\b(?:from\s+)?(${WD})${TO}(${WD})\b`))) {
    first = nextWeekday(today, WEEKDAYS[m[1]]);
    last = nextWeekday(first, WEEKDAYS[m[2]]);
  } else if ((m = t.find(R`\b(?:on\s+)?(this|next|the)\s+weekend\b`))) {
    last = addDays(nextWeekday(today, 6), m[1] === "next" ? 7 : 0);
    first = new Date(Math.max(+today, +addDays(last, -1)));
  }
  if (first && last && daysBetween(first, last) <= 366) { t.take(m); return [first, last]; }
  return null;
}

function takeLength(t) {
  let m, length = 0;
  if ((m = t.find(R`\bfor\s+(half an hour|an hour and a half)\b`))) {
    length = m[1] === "half an hour" ? 30 : 90;
  } else if ((m = t.find(R`\b(?:for\s+)?(\d{1,2})\s*h(?:ours?|rs?)?\s*(\d{1,2})\s*(?:m|mins?|minutes?)?\b`))) {
    length = +m[1] * 60 + +m[2];
  } else if ((m = t.find(R`\bfor\s+(\d{1,4}\.\d+|\d{1,4}|${NUM})\s*(h|hrs?|hours?|m|mins?|minutes?)\b`))
      || (m = t.find(R`\b(\d{1,3})[\s-]*(hrs?|hours?|mins?|minutes?)\b(?!\s+(?:before|early|earlier|late|later|after)\b)`))) {
    length = number(m[1]) * (m[2].startsWith("h") ? 60 : 1);
  } else if ((m = t.find(R`\bfor\s+(${NUM})\s+((?:day|week)s?)\b`))) {
    length = number(m[1]) * DAY * (m[2].startsWith("week") ? 7 : 1);
  }
  if (!m || !(length > 0 && length <= MAX_LENGTH)) return null;
  t.take(m);
  return length;
}

// An hour that doesn't say morning or evening: [hour, minute].
function takeHour(t) {
  let m, hour, minute = 0;
  if ((m = t.find(R`\b(?:at\s+)?(half past|quarter past|quarter after|quarter to)\s+(${HOUR})\b`))) {
    hour = number(m[2]);
    minute = {"half past": 30, "quarter to": 45}[m[1]] || 15;
    if (m[1] === "quarter to") hour = hour - 1 || 12;
  } else if ((m = t.find(R`\b(?:(?:at|around|about)\s+)*(${HOUR})\s*o['’]?clock\b`))
      || (m = t.find(R`\bat\s+(?:around\s+|about\s+)?(${HOUR})\b(?!\s*[/.:]\s*\d)`))
      || (m = t.find(R`\b(?:around|about)\s+(${HOUR})\b(?=\s*(?:$|[,@]|(?:at|on|with|in|for|today|tomorrow|${WD})\b))`))) {
    hour = number(m[1]);
  }
  if (!m || hour < 1 || hour > 12) return null;
  t.take(m);
  return [hour, minute];
}

// The start and end times, and the day if the time says it ("tonight").
function takeTime(t, today) {
  let m = t.find(R`\b(?:from\s+)?(${T_LOOSE})\s*(?:-|–|to|until|till)\s*(${T})`);
  if (m) {
    const first = parseTime(m[1]), second = parseTime(m[2]);
    if (first && second) {
      let start = first[0];
      if (first[1] === null && second[1]) { // "1-2pm" is 1 PM, but "9-5pm" is 9 AM
        const hinted = parseTime(m[1], second[1])[0];
        if (cmpTime(hinted, second[0]) <= 0) start = hinted;
      }
      t.take(m);
      return [start, second[0], null];
    }
  }
  // A part of the day, said as one ("friday night", "in the evening").
  const part = t.find(R`\b(?:${WD}|today|tomorrow|tmrw|tmr)\s+(morning|afternoon|evening|night)\b`)
    || t.find(R`\b((?:in the\s+|this\s+)(?:morning|afternoon|evening)|at night|tonight|at lunchtime)\b`);
  const named = part ? part[1].split(/\s+/).pop() : null;

  let start = null, guess = false, parsed;
  if ((m = t.find(R`\b(?:at\s+)?(?:around\s+|about\s+)?(${T})`)) && (parsed = parseTime(m[1]))) {
    start = parsed[0];
    guess = parsed[1] === null && start[0] >= 1 && start[0] <= 12 && !(m[1] in PARTS_OF_DAY);
    t.take(m);
    if (guess && ["afternoon", "evening", "tonight", "night"].includes(named) && start[0] < 12) {
      start = [start[0] + 12, start[1]];
    }
  } else if ((m = t.find(R`\bat\s+([01]\d|2[0-3])([0-5]\d)\b`))) { // "at 1730"
    start = [+m[1], +m[2]];
    guess = true;
    t.take(m);
  } else {
    const loose = takeHour(t);
    if (loose) {
      const [hour, minute] = loose;
      guess = true;
      let pm = hour < 8; // "at 3" means 3 PM
      if (named) pm = !["morning", "lunchtime"].includes(named) && !(named === "night" && hour < 6);
      else if (/\b(?:morning|breakfast)\b/.test(t.lower)) pm = false;
      else if (/\b(?:evening|dinner|supper|drinks|party|movie|concert)\b/.test(t.lower)) pm = true;
      if (hour === 12) pm = named !== "night"; // noon, unless at night
      start = [hour % 12 + (pm ? 12 : 0), minute];
    }
  }
  if (part && (start === null || guess)) {
    const end = part.index + part[0].length;
    t.takeRange(end - part[1].length, end);
    start = start || PARTS_OF_DAY[named];
  }
  if (start === null && (m = t.find(R`\b(morning|afternoon|evening)\b`))) {
    start = PARTS_OF_DAY[m[1]];
    t.take(m);
  }
  return [start, null, named === "tonight" ? today : null];
}

// "@ Room 4", or "at" followed by a capitalized name, up to a comma or a recognized part.
function takePlace(t) {
  const places = /@\s*|\bat\s+(?=\S)/g;
  let m;
  while ((m = places.exec(t.lower)) !== null) {
    const start = m.index + m[0].length;
    if (!t.isFree(m.index, start) || start >= t.original.length) continue;
    const first = t.original[start];
    if (!m[0].startsWith("@") && !(first !== first.toLowerCase() && first === first.toUpperCase())) continue;
    let end = start;
    while (end < t.original.length && t.free[end] && t.original[end] !== ",") end++;
    const place = t.said(start, end).trim();
    t.takeRange(m.index, end);
    return place;
  }
  return "";
}

function parse(text, now = new Date(), defaultMinutes = 60) {
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  const t = new Text(text.slice(0, MAX_TEXT));
  const ev = {title: "", start: now, end: now, allDay: false, location: "", freq: "none", interval: 1,
    byday: [], until: null, count: null, reminder: null};
  let m, day = null, lastDay = null, startTime = null, endTime = null, repeatFor = null, allDay = false;

  if ((m = t.find(R`^\s*(?:please\s+)?(?:remind me to|schedule an?|`
      + R`(?:add|create)\s+an?\s+(?:event|reminder)(?:\s+(?:for|to))?)\s+(?=\S)`))) t.take(m);
  const reminder = takeReminder(t);
  // What could be read two ways is looked for first in its longer form: "until june"
  // before times, days ("oct 3-7") before hours ("3-7pm").
  takeRepeat(t, ev);
  if (ev.freq !== "none") repeatFor = takeRepeatEnd(t, ev, today);
  else [day, lastDay] = takeDays(t, today) || [null, null];
  if ((m = t.find(R`\ball[- ]day\b`))) { allDay = true; t.take(m); }
  if ((m = t.find(R`\bin\s+(half an hour|(?:${NUM})\s*(?:minutes?|mins?|hours?|hrs?))\b`))) {
    const amount = new RegExp(`^(?:${NUM})`).exec(m[1]);
    const wait = amount ? number(amount[0]) * (m[1].slice(amount[0].length).includes("h") ? 60 : 1) : 30;
    const at = new Date(+now + minutes(wait));
    day = new Date(at.getFullYear(), at.getMonth(), at.getDate());
    startTime = [at.getHours(), at.getMinutes()];
    t.take(m);
  }
  const duration = takeLength(t);
  if (startTime === null) {
    let said;
    [startTime, endTime, said] = takeTime(t, today);
    day = day || said;
  }
  // "every morning 7am": the time says it.
  if (startTime && ev.freq === "daily" && (m = t.find(IN_THE_MORNING))) t.take(m);
  if (day === null || (startTime && lastDay === null)) day = takeDate(t, R`\b(?:starting\s+)?(?:on\s+|by\s+)?`, today) || day;
  if ((m = t.find(R`\bsometime\b`))) t.take(m);
  ev.location = takePlace(t);

  let title = t.said(0, t.lower.length).replace(/\s+/g, " ").replace(/^[ ,.\-–]+|[ ,.\-–]+$/g, "");
  title = title.replace(/(?<![\p{L}\p{N}_])(on|at|from|for|the)$/iu, "").replace(/^[ ,.\-–]+|[ ,.\-–]+$/g, "");
  ev.title = title;

  // Put it together
  const nothingGiven = startTime === null && !allDay && lastDay === null && (day === null || +day === +today);
  day = day || today;
  if (nothingGiven) { // the next full hour
    ev.start = new Date(now.getFullYear(), now.getMonth(), now.getDate(), now.getHours() + 1);
    ev.end = new Date(+ev.start + minutes(duration || defaultMinutes));
  } else if (startTime === null || allDay) {
    ev.allDay = true;
    ev.start = day;
    ev.end = lastDay ? addDays(lastDay, 1) : addDays(day, Math.max(1, Math.round((duration || DAY) / DAY)));
  } else {
    ev.start = atTime(day, startTime);
    if (endTime !== null) {
      ev.end = atTime(day, endTime);
      if (ev.end <= ev.start) ev.end.setDate(ev.end.getDate() + 1); // "10pm-1am"
    } else {
      ev.end = new Date(+ev.start + minutes(duration || defaultMinutes));
    }
    if (lastDay) ev.end.setDate(ev.end.getDate() + daysBetween(day, lastDay));
  }
  // Said in days for a whole day, it's that day at 9:00, not at midnight.
  if (reminder) ev.reminder = reminder[0] - (ev.allDay && reminder[1] ? 9 * 60 : 0);
  if (ev.freq === "weekly" && !ev.byday.length) ev.byday = [weekday(ev.start)];
  if (ev.byday.length && ev.freq === "weekly") {
    // "every tuesday": start on the first matching day
    const from = new Date(ev.start.getFullYear(), ev.start.getMonth(), ev.start.getDate());
    const shift = daysBetween(from, new Date(Math.min(...ev.byday.map(d => +nextWeekday(from, d)))));
    ev.start = new Date(ev.start);
    ev.end = new Date(ev.end);
    ev.start.setDate(ev.start.getDate() + shift);
    ev.end.setDate(ev.end.getDate() + shift);
  }
  const startDay = new Date(ev.start.getFullYear(), ev.start.getMonth(), ev.start.getDate());
  if (repeatFor) ev.until = addDays(later(startDay, ...repeatFor), -1);
  if (ev.until && ev.until < startDay) ev.until = null;
  return ev;
}

return {parse};
})();

if (typeof module === "object") module.exports = DinQuickAdd;  // for tests in Node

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
const NOT_A_TIME = R`(?!\s*(?:am\b|pm\b|a\b|p\b|[:/]|\.\d))`;
// "sat" and "sun" are words too ("sun cream"): days only where a day would be.
const DAY_WORD = R`(?:(?!(?:sat|sun)\b)(?:${WD})\b|(?:sat|sun)\b(?=\s*(?:$|[,.\d@&/–-]|`
  + R`(?:at|and|to|from|for|until|noon|morning|afternoon|evening|night|next)\b)))`;
const AFTER_DAY = R`(?=\s*(?:$|[,.@\d]|(?:at|from|for|until|noon|morning|afternoon|evening)\b))`;

// Days are plain dates; "weekday" counts from Monday = 0, as in Python.
const addDays = (d, n) => new Date(d.getFullYear(), d.getMonth(), d.getDate() + n);
const daysBetween = (a, b) => Math.round((b - a) / (DAY * 60000));
const weekday = d => (d.getDay() + 6) % 7;
const atTime = (d, [h, m]) => new Date(d.getFullYear(), d.getMonth(), d.getDate(), h, m);
const minutes = n => n * 60000;
const number = s => NUMBERS[s] || +s;
const orNull = s => +(s || 0) || null;

// The input, with recognized phrases blanked out as they're used.
class Text {
  constructor(text) {
    this.original = text;
    this.lower = text.split("").map(c => (c.toLowerCase().length === 1 ? c.toLowerCase() : c)).join("");
    this.free = Array(text.length).fill(true);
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
  rest() {
    return this.original.split("").map((c, i) => (this.free[i] ? c : " ")).join("");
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

// Dates: a pattern, and the day it means given (match, today).
const DATES = [
  [R`(?:the\s+)?day after tomorrow\b`, (m, d) => addDays(d, 2)],
  [R`today\b`, (m, d) => d],
  [R`(?:tomorrow|tomorow|tommorow|tommorrow|tmrw|tmr)\b`, (m, d) => addDays(d, 1)],
  [R`(${WD})\s+(?:of\s+)?next week\b`, (m, d) => weekdayNextWeek(d, WEEKDAYS[m[1]])],
  [R`next week\s+(?:on\s+)?(${WD})\b`, (m, d) => weekdayNextWeek(d, WEEKDAYS[m[1]])],
  [R`next\s+(${WD})\b`, (m, d) => weekdayNextWeek(d, WEEKDAYS[m[1]])],
  [R`this\s+(${WD})\b`, (m, d) => nextWeekday(d, WEEKDAYS[m[1]])],
  [R`(${DAY_WORD})`, (m, d) => nextWeekday(d, WEEKDAYS[m[1]])],
  [R`(\d{4})-(\d{1,2})-(\d{1,2})\b`, (m, d) => (+m[1] ? withYear(+m[2], +m[3], +m[1], d) : null)],
  [R`(${MO})\.?\s+(\d{1,2})${ORD}(?:,?\s+(\d{4}))?\b`, (m, d) => withYear(MONTHS[m[1]], +m[2], orNull(m[3]), d)],
  [R`(?:the\s+)?(\d{1,2})${ORD}\s+(?:of\s+)?(${MO})\b(?:,?\s+(\d{4})\b)?`,
    (m, d) => withYear(MONTHS[m[2]], +m[1], orNull(m[3]), d)],
  [R`(\d{1,2})[/.](\d{1,2})(?:[/.](\d{4}|\d{2}))?\b`, numeric],
  [R`in\s+(${NUM})\s+((?:day|week|month|year)s?)\b`, (m, d) => later(d, number(m[1]), m[2])],
  [R`(${NUM})\s+((?:day|week|month|year)s?)\s+from\s+(?:now|today)\b`, (m, d) => later(d, number(m[1]), m[2])],
  [R`next week\b`, (m, d) => weekdayNextWeek(d, 0)],
  [R`next month\b`, (m, d) => new Date(d.getFullYear(), d.getMonth() + 1, 1)],
  [R`the\s+(\d{1,2})(?:st|nd|rd|th)\b${AFTER_DAY}`, (m, d) => nextDom(+m[1], d)],
];

function takeDate(t, prefix, today) {
  for (const [pattern, dayOf] of DATES) {
    const m = t.find(prefix + pattern);
    const day = m && dayOf(m, today);
    if (day && Math.abs(day.getFullYear() - today.getFullYear()) <= MAX_YEARS) { t.take(m); return day; }
  }
  return null;
}

function takeRepeat(t, ev) {
  let m;
  if ((m = t.find(R`\bevery\s+(${WD})${TO}(${WD})\b`))) {
    const first = WEEKDAYS[m[1]], last = WEEKDAYS[m[2]];
    ev.freq = "weekly";
    for (let i = 0; i <= (last - first + 7) % 7; i++) ev.byday.push((first + i) % 7);
    ev.byday.sort();
  } else if ((m = t.find(R`\bevery\s+(other\s+|second\s+)?((?:${WD})s?\b(?:${NEXT_IN_LIST}(?:${WD})s?\b)*)`))
      || (m = t.find(R`\b(?:on\s+)?()(${WD_PLURAL}\b(?:${NEXT_IN_LIST}${WD_PLURAL}\b)*)`))) {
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
  if ((m = t.find(R`\b(?:from\s+)?(${MO})\.?\s+(\d{1,2})${ORD}${TO}(?:(${MO})\.?\s+)?(\d{1,2})${ORD}\b${NOT_A_TIME}`))) {
    first = withYear(MONTHS[m[1]], +m[2], null, today);
    last = first && withYear(MONTHS[m[3] || m[1]], +m[4], null, first);
  } else if ((m = t.find(R`\b(?:from\s+)?(?:the\s+)?(\d{1,2})${ORD}(?:\s+(${MO}))?${TO}(\d{1,2})${ORD}\s+(?:of\s+)?(${MO})\b`))) {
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
      || (m = t.find(R`\b(\d{1,3})[\s-]*(hrs?|hours?|mins?|minutes?)\b`))) {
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
    t.takeRange(m.index, end);
    return t.original.slice(start, end).trim();
  }
  return "";
}

function parse(text, now = new Date(), defaultMinutes = 60) {
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  const t = new Text(text.slice(0, MAX_TEXT));
  const ev = {title: "", start: now, end: now, allDay: false, location: "", freq: "none", interval: 1,
    byday: [], until: null, count: null};
  let m, day = null, lastDay = null, startTime = null, endTime = null, repeatFor = null, allDay = false;

  if ((m = t.find(R`^\s*(?:please\s+)?(?:remind me to|schedule an?|`
      + R`(?:add|create)\s+an?\s+(?:event|reminder)(?:\s+(?:for|to))?)\s+(?=\S)`))) t.take(m);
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
  if (day === null || (startTime && lastDay === null)) day = takeDate(t, R`\b(?:on\s+|by\s+)?`, today) || day;
  if ((m = t.find(R`\bsometime\b`))) t.take(m);
  ev.location = takePlace(t);

  let title = t.rest().replace(/\s+/g, " ").replace(/^[ ,.\-–]+|[ ,.\-–]+$/g, "");
  title = title.replace(/\b(on|at|from|for|the)$/i, "").replace(/^[ ,.\-–]+|[ ,.\-–]+$/g, "");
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

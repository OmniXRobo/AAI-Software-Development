/* Layout of C# files. There is no C# formatter that runs in a browser, so this one changes white space only: it puts
   statements and braces on their own lines and indents by the braces. The end compares every other part of the text. */
const OPEN = { "(": 1, "[": 1, "{": 1 }, CLOSE = { ")": 1, "]": 1, "}": 1 };

function stringEnd(s, i) {  // i: at the first character of a literal ($, @ or a quote); the index after it
  let at = i, dollars = 0, verbatim = false;
  while (s[at] === "$" || s[at] === "@") { if (s[at] === "$") dollars++; else verbatim = true; at++; }
  if (s[at] !== '"') return -1;
  const raw = /^"{3,}/.exec(s.slice(at, at + 40));
  if (raw) { const end = s.indexOf(raw[0], at + raw[0].length); if (end < 0) return s.length; let e = end + raw[0].length; while (s[e] === '"') e++; return e; }
  at++;
  while (at < s.length) {
    const c = s[at];
    if (c === '"') { if (verbatim && s[at + 1] === '"') { at += 2; continue; } return at + 1; }
    if (c === "\\" && !verbatim) { at += 2; continue; }
    if (dollars && c === "{") {
      if (s[at + 1] === "{") { at += 2; continue; }
      let depth = 1; at++;
      while (at < s.length && depth) {
        const inner = '$@"'.includes(s[at]) ? stringEnd(s, at) : -1;
        if (inner > 0) { at = inner; continue; }
        if (s[at] === "{") depth++; else if (s[at] === "}") depth--;
        at++;
      }
      continue;
    }
    if (c === "\n" && !verbatim) return at;  // not finished: the compiler will say so
    at++;
  }
  return at;
}

function tokens(s) {
  const out = [];
  let i = 0, fresh = true;
  while (i < s.length) {
    const c = s[i], from = i;
    let kind;
    if (c === "\n") { kind = "line"; i++; } else if (/\s/.test(c)) { kind = "space"; while (i < s.length && s[i] !== "\n" && /\s/.test(s[i])) i++; }
    else if (c === "#" && fresh) { kind = "rule"; while (i < s.length && s[i] !== "\n") i++; }
    else if (s.startsWith("//", i)) { kind = "note"; while (i < s.length && s[i] !== "\n") i++; }
    else if (s.startsWith("/*", i)) { kind = "block"; const e = s.indexOf("*/", i + 2); i = e < 0 ? s.length : e + 2; }
    else if (c === "'") { kind = "text"; i++; while (i < s.length && s[i] !== "'" && s[i] !== "\n") i += s[i] === "\\" ? 2 : 1; i++; }
    else if ('$@"'.includes(c) && stringEnd(s, i) > 0) { kind = "text"; i = stringEnd(s, i); }
    else if (/[\w@$\u0080-\uffff]/.test(c)) { kind = "word"; i++; while (i < s.length && /[\w\u0080-\uffff]/.test(s[i])) i++; }
    else { kind = "mark"; i++; }
    out.push({ kind, text: s.slice(from, i) });
    fresh = kind === "line" || (fresh && kind === "space");
  }
  return out;
}

export function csharp(source) {
  const text = source.replace(/\r\n?/g, "\n"), all = tokens(text), UNIT = "    ";
  // A pair of braces stays on its line when it holds no statement: { get; set; }, new() { A = 1 }, { }.
  const inline = new Set(), ends = new Set(), stack = [];
  all.forEach((x, i) => {
    if (x.kind !== "mark") return;
    if (x.text === "{") stack.push(i);
    if (x.text === "}" && stack.length) {
      const from = stack.pop(), body = all.slice(from + 1, i).map((y) => y.text).join("");
      const accessors = /^\s*(?:(?:(?:private|protected|internal)\s+)*(?:get|set|init|add|remove)\s*;\s*)+$/.test(body);
      // Braces that hold no statement (values, patterns) stay as they were written.
      if (!body.includes("\n") && (accessors || !all.slice(from + 1, i).some((y) => y.kind === "mark" && y.text === ";"))) { for (let k = from; k <= i; k++) inline.add(k); if (accessors) ends.add(i); }
    }
  });
  const rows = [];  // the lines: { depth, text, shift } - shift keeps how far a continued line stood from its first line
  let noted = "", depth = 0, held = 0, row = "", blank = 0, open = false, first = null, was = 0, broke = true;
  const cases = [];  // per open block: whether a case label is open in it
  const parens = [];
  const push = (rule) => {
    const line = row.replace(/\s+$/, "");
    row = "";
    if (!line) return;
    if (blank && rows.length && !/\{$/.test(rows.at(-1).text) && !/^\}/.test(line)) rows.push({ depth: 0, text: "" });
    blank = 0;
    if (rule) { rows.push({ depth: 0, text: line }); return; }
    const label = /^(?:case\b.*:|default\s*:)/.test(line) && cases.length;
    let level = depth + cases.filter(Boolean).length;
    if (label) { if (cases.at(-1)) level--; cases[cases.length - 1] = true; }
    if (/^\}/.test(line) && !parens.length && !open) { rows.push({ depth: level, text: line }); return; }
    if (open) rows.push({ depth: first.depth, text: line, more: Math.max(1, Math.round((was - first.was) / 4)) });
    else { first = { depth: level, was }; rows.push({ depth: level, text: line }); }
    const code = noted && line.endsWith(noted) ? line.slice(0, line.lastIndexOf(noted)).trimEnd() : line;
    noted = "";
    if (/^(?:\/\/|\/\*)/.test(line) && !open) return;
    open = held > 0 || !(/[;{},]$/.test(code) || label || /^\[.*\]$/.test(code) || /^\w+\s*:$/.test(code));
  };
  const next = (i) => { while (all[i] && all[i].kind === "space") i++; return all[i]; };
  for (let i = 0; i < all.length; i++) {
    const x = all[i];
    if (x.kind === "line") { if (row.trim()) push(); else if (broke) blank++; broke = true; was = 0; continue; }
    if (x.kind === "space") { if (row) row += " ".repeat(Math.min(x.text.length, broke ? 0 : x.text.length)) || " "; else if (broke) was = x.text.replace(/\t/g, UNIT).length; broke = broke && !row; continue; }
    broke = false;
    if (x.kind === "rule") { push(); row = x.text; push(true); continue; }
    if (x.kind === "mark" && !inline.has(i)) {
      if (x.text === "{" ) {
        if (row.trim()) push();
        open = false; row = "{";
        parens.push(held); held = 0;
        push(); open = false; depth++; cases.push(false);
        const n = next(i + 1); if (n && n.kind === "note") { const j = all.indexOf(n, i); rows.at(-1).text += " " + n.text; i = j; }
        continue;
      }
      if (x.text === "}") {
        if (row.trim()) push();
        open = false; depth = Math.max(0, depth - 1); cases.pop(); held = parens.length ? parens.pop() : 0;
        row = "}";
        const n = next(i + 1);
        if (n && !(n.kind === "mark" && ";,).(?".includes(n.text)) && n.kind !== "note" && n.kind !== "line") { const keep = held; held = 0; endBlock(); held = keep; }
        else if (!n || n.kind === "line") { endBlock(); }
        continue;
      }
      if (OPEN[x.text]) held++; else if (CLOSE[x.text]) held = Math.max(0, held - 1);
      row += x.text;
      if (x.text === ":" && !held && /^(?:case\b[^?]*|default\s*):$/.test(row.trim())) { const n = next(i + 1); if (n && n.kind !== "note" && n.kind !== "line") push(); }
      if (x.text === ";" && !held) { const n = next(i + 1); if (!n || (n.kind !== "note" && n.kind !== "line")) push(); }
      continue;
    }
    row += x.text;
    if (x.kind === "note") noted = x.text;
    if (ends.has(i)) { const n = next(i + 1); if (n && n.kind === "word") { open = false; push(); open = false; } }
  }
  if (row.trim()) push();
  function endBlock() {
    const line = row; row = "";
    if (blank) blank = 0;
    rows.push({ depth: depth + cases.filter(Boolean).length, text: line }); open = held > 0; if (open) first = first || { depth, was: 0 };
  }
  const out = rows.map((r) => (r.text ? UNIT.repeat(r.depth + (r.more || 0)) + r.text : "")).join("\n") + "\n";
  const parts = (code) => tokens(code).filter((x) => x.kind !== "space" && x.kind !== "line").map((x) => x.text.trimEnd()).join("\u0001");
  if (parts(out) !== parts(text)) throw new Error("The layout of this file could not be changed safely.");
  return out;
}

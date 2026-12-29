/* The code editor of the Development Workspace: CodeMirror (vendor/editor.js) with AAI's colours, the lines where the
   debugger stops, and the formatter (vendor/format.js), which runs in a worker. Everything is local; nothing is loaded from
   the internet. */
(() => {
  "use strict";
  const { h, t } = window.AAI, P = window.AAIEditorParts;
  Object.assign(window.I18N.en, { ed_mark: "Stop here when debugging", ed_format_failed: "The code could not be formatted. It has a mistake", ed_line: "line" });
  Object.assign(window.I18N.ar, { ed_mark: "التوقف هنا عند تتبع الأخطاء", ed_format_failed: "تعذر تنسيق الكود لوجود خطأ فيه", ed_line: "السطر" });

  // ---------------- formatting ----------------
  const FORMATS = new Set(["html", "css", "javascript", "typescript", "json", "xml", "java", "php", "csharp"]);
  let worker = null, asked = 0;
  const waiting = new Map();
  function stopWorker(why) { if (worker) worker.terminate(); worker = null; for (const [, w] of waiting) w.no(new Error(why)); waiting.clear(); }
  function formatCode(kind, text) {
    if (!worker) {
      worker = new Worker("/static/vendor/format.js");
      worker.onmessage = ({ data }) => {
        const w = waiting.get(data.id); if (!w) return;
        waiting.delete(data.id); clearTimeout(w.timer);
        if (data.error === undefined) w.yes(data.text); else w.no(Object.assign(new Error(`${t("ed_format_failed")}${data.line ? ` (${t("ed_line")} ${data.line})` : ""}: ${data.error}`), { line: data.line }));
      };
      worker.onerror = (e) => stopWorker(e.message || "format.js");
    }
    return new Promise((yes, no) => {
      const id = ++asked, timer = setTimeout(() => stopWorker(t("ed_format_failed")), 60000);
      waiting.set(id, { yes, no, timer }); worker.postMessage({ id, kind, text });
    });
  }
  /* Templates mix two languages; the formatter would break them. */
  const canFormat = (path, lang) => FORMATS.has(lang) && !/\.(cshtml|blade\.php|razor|jsp|min\.js|min\.css)$/i.test(path);
  /* Several statements or tags squeezed into long lines: nobody can read or edit that. */
  const squeezed = (text, lang) => ["html", "css", "javascript", "json"].includes(lang) && text.length < 400000 && text.split("\n").some((line) => line.length > 160 && ((lang === "html" ? line.match(/<\w|\{/g) : line.match(/[{;,]/g)) || []).length > 3);

  // ---------------- editor ----------------
  const theme = P.EditorView.theme({
    "&": { height: "100%", color: "var(--text)", backgroundColor: "var(--surface)", fontSize: "13px" },
    "&.cm-focused": { outline: "none" },
    ".cm-scroller": { fontFamily: "Consolas, 'Cascadia Mono', 'Courier New', monospace", lineHeight: "1.5", overflow: "auto" },
    ".cm-content": { caretColor: "var(--text)" }, ".cm-cursor": { borderLeftColor: "var(--text)" },
    ".cm-gutters": { backgroundColor: "var(--surface-2)", color: "var(--muted)", borderRight: "1px solid var(--border)" },
    ".cm-lineNumbers .cm-gutterElement": { cursor: "pointer", padding: "0 .5rem 0 .6rem", minWidth: "2.4rem" },
    ".cm-lineNumbers .mark": { backgroundColor: "var(--bad)", color: "#fff", borderRadius: "3px" },
    ".cm-activeLine, .cm-activeLineGutter": { backgroundColor: "color-mix(in srgb, var(--primary) 9%, transparent)" },
    ".now": { backgroundColor: "color-mix(in srgb, var(--warn) 30%, transparent) !important" },
    "&.cm-focused > .cm-scroller > .cm-selectionLayer .cm-selectionBackground, .cm-selectionBackground, .cm-content ::selection": { backgroundColor: "color-mix(in srgb, var(--primary) 32%, transparent) !important" },
    ".cm-selectionMatch": { backgroundColor: "color-mix(in srgb, var(--info) 25%, transparent)" },
    ".cm-matchingBracket": { backgroundColor: "color-mix(in srgb, var(--ok) 30%, transparent) !important" },
    ".cm-panels, .cm-tooltip": { backgroundColor: "var(--surface-2)", color: "var(--text)", borderColor: "var(--border)" },
    ".cm-textfield": { backgroundColor: "var(--surface)", color: "var(--text)", border: "1px solid var(--border)", fontSize: "13px" },
    ".cm-button": { backgroundImage: "none", backgroundColor: "var(--surface)", color: "var(--text)", border: "1px solid var(--border)", fontSize: "13px" },
    ".cm-tooltip-autocomplete ul li[aria-selected]": { backgroundColor: "var(--primary)", color: "var(--on-primary, #fff)" },
    ".cm-foldPlaceholder": { backgroundColor: "var(--surface-2)", borderColor: "var(--border)", color: "var(--muted)" },
    ".tok-comment": { color: "var(--code-comment)", fontStyle: "italic" }, ".tok-string, .tok-string2, .tok-attributeValue": { color: "var(--code-string)" },
    ".tok-number, .tok-bool, .tok-atom": { color: "var(--code-number)" }, ".tok-keyword, .tok-operatorKeyword, .tok-modifier": { color: "var(--code-keyword)", fontWeight: "600" },
    ".tok-typeName, .tok-className, .tok-namespace, .tok-tagName": { color: "var(--code-type)" }, ".tok-propertyName, .tok-attributeName": { color: "var(--code-name)" }, ".tok-meta": { color: "var(--muted)" }, ".tok-heading": { fontWeight: "700" },
  });
  class Mark extends P.GutterMarker { constructor(cls) { super(); this.elementClass = cls; } eq(o) { return o.elementClass === this.elementClass; } }
  const MARK = new Mark("mark"), NOW = new Mark("now");
  const setLines = P.StateEffect.define();
  /* marks(): a Set with the lines where the debugger stops (it moves with the text); onMark(line) switches one. */
  function codeEditor({ text, lang, readOnly, marks, onMark }) {
    const host = h("div", { class: "ed", testid: "ws-lines-box" }), root = host.attachShadow({ mode: "open" });
    let now = 0;
    const changed = [];
    const gutterLines = (state) => {
      const b = new P.RangeSetBuilder(), all = new Set(marks()); if (now) all.add(now);
      for (const n of [...all].filter((x) => x >= 1 && x <= state.doc.lines).sort((x, y) => x - y)) { const at = state.doc.line(n).from; if (marks().has(n)) b.add(at, at, MARK); if (n === now) b.add(at, at, NOW); }
      return b.finish();
    };
    const lineField = P.StateField.define({ create: gutterLines, update: (v, tr) => (tr.docChanged || tr.effects.some((e) => e.is(setLines)) ? gutterLines(tr.state) : v), provide: (f) => P.gutterLineClass.from(f) });
    const nowField = P.StateField.define({ create: () => P.Decoration.none, update: (v, tr) => (tr.docChanged || tr.effects.some((e) => e.is(setLines)) ? (now && now <= tr.state.doc.lines ? P.Decoration.set([P.Decoration.line({ class: "now" }).range(tr.state.doc.line(now).from)]) : P.Decoration.none) : v), provide: (f) => P.EditorView.decorations.from(f) });
    // Before the gutter is drawn again: a line that moved takes its mark along.
    const follow = P.EditorState.transactionExtender.of((tr) => {
      if (tr.docChanged && marks().size) {
        const old = tr.startState.doc, fresh = tr.newDoc, moved = [...marks()].filter((n) => n <= old.lines).map((n) => { const l = old.line(n); return tr.changes.touchesRange(l.from, l.to) === "cover" && l.length ? 0 : fresh.lineAt(tr.changes.mapPos(l.to, -1)).number; }).filter(Boolean);
        marks().clear(); moved.forEach((n) => marks().add(n));
      }
      return null;
    });
    const make = P.languages[lang];
    const keys = [{ key: "F9", run: (v) => { if (onMark) onMark(v.state.doc.lineAt(v.state.selection.main.head).number); return Boolean(onMark); } }, { key: "Mod-g", run: P.gotoLine, preventDefault: true }, { key: "Mod-h", run: P.openSearchPanel, preventDefault: true }];
    const view = new P.EditorView({ parent: root, root, state: P.EditorState.create({ doc: text, extensions: [
      follow, lineField, nowField,
      P.lineNumbers({ domEventHandlers: { mousedown: (v, block) => { if (onMark) onMark(v.state.doc.lineAt(block.from).number); return Boolean(onMark); } } }),
      P.highlightActiveLineGutter(), P.highlightSpecialChars(), P.history(), P.foldGutter(), P.drawSelection(), P.dropCursor(), P.EditorState.allowMultipleSelections.of(true), P.rectangularSelection(),
      P.indentOnInput(), P.indentUnit.of(["html", "css", "javascript", "typescript", "json", "xml", "yaml"].includes(lang) ? "  " : "    "), P.bracketMatching(), P.closeBrackets(), P.autocompletion(), P.EditorState.languageData.of(() => [{ autocomplete: P.completeAnyWord }]),
      P.highlightActiveLine(), P.highlightSelectionMatches(), P.syntaxHighlighting(P.classHighlighter), P.lintGutter(), theme, make ? make() : [],
      P.keymap.of([...keys, ...P.closeBracketsKeymap, ...P.searchKeymap.filter((k) => k.key !== "Mod-Alt-g"), ...P.historyKeymap, ...P.foldKeymap, ...P.completionKeymap, P.indentWithTab, ...P.defaultKeymap]),
      P.EditorState.readOnly.of(Boolean(readOnly)), P.EditorView.contentAttributes.of({ "data-testid": "ws-editor", "aria-label": t("code"), spellcheck: "false", dir: "ltr", ...(readOnly ? { "aria-readonly": "true" } : {}) }),
      P.EditorView.updateListener.of((u) => { if (u.docChanged) changed.forEach((fn) => fn()); }),
    ] }) });
    const doc = () => view.state.doc;
    return {
      el: host, view, readOnly: Boolean(readOnly),
      get text() { return doc().toString(); },
      /* Puts other text in place of the present one, as one step that Ctrl+Z takes back. */
      replace(fresh) {
        const old = this.text; if (old === fresh) return;
        let a = 0, b = 0;
        while (a < old.length && a < fresh.length && old[a] === fresh[a]) a++;
        while (b < old.length - a && b < fresh.length - a && old[old.length - 1 - b] === fresh[fresh.length - 1 - b]) b++;
        view.dispatch({ changes: { from: a, to: old.length - b, insert: fresh.slice(a, fresh.length - b) } });
      },
      onChange: (fn) => changed.push(fn), onKey: (fn) => host.addEventListener("keydown", fn),
      lines() { view.dispatch({ effects: setLines.of(null) }); }, stand(line) { now = line; this.lines(); },
      caret: () => doc().lineAt(view.state.selection.main.head).number,
      selection() { const { from, to } = view.state.selection.main; return from === to ? null : { text: doc().sliceString(from, to), from: doc().lineAt(from).number, to: doc().lineAt(to).number }; },
      goto(line) { const l = doc().line(Math.min(Math.max(1, line), doc().lines)); view.dispatch({ selection: { anchor: l.from }, effects: P.EditorView.scrollIntoView(l.from, { y: "center" }) }); view.focus(); },
      problems(rows) { view.dispatch(P.setDiagnostics(view.state, rows.filter((r) => r.line >= 1 && r.line <= doc().lines).map((r) => { const l = doc().line(r.line), lead = /^\s*/.exec(l.text)[0].length; return { from: l.from + Math.min(lead, l.length), to: l.to, severity: r.severity, message: r.message }; }))); },
      find() { P.openSearchPanel(view); }, focus: () => view.focus(),
      get top() { return view.scrollDOM.scrollTop; }, set top(y) { view.requestMeasure({ read: () => 0, write: () => { view.scrollDOM.scrollTop = y; } }); },
    };
  }
  Object.assign(window.AAI, { codeEditor, formatCode, canFormat, squeezed });
})();

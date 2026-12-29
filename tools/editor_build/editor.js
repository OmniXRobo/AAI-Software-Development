import { EditorState, Compartment, StateEffect, StateField, RangeSet, RangeSetBuilder } from "@codemirror/state";
import { EditorView, keymap, lineNumbers, gutter, gutterLineClass, GutterMarker, Decoration, drawSelection, dropCursor, rectangularSelection, highlightActiveLine, highlightActiveLineGutter, highlightSpecialChars } from "@codemirror/view";
import { defaultKeymap, history, historyKeymap, indentWithTab, toggleComment, undo, redo } from "@codemirror/commands";
import { searchKeymap, highlightSelectionMatches, openSearchPanel, gotoLine } from "@codemirror/search";
import { bracketMatching, foldGutter, foldKeymap, indentOnInput, indentUnit, syntaxHighlighting, StreamLanguage, HighlightStyle } from "@codemirror/language";
import { autocompletion, completionKeymap, closeBrackets, closeBracketsKeymap, completeAnyWord } from "@codemirror/autocomplete";
import { setDiagnostics, lintGutter } from "@codemirror/lint";
import { classHighlighter } from "@lezer/highlight";
import { java } from "@codemirror/lang-java";
import { php } from "@codemirror/lang-php";
import { html } from "@codemirror/lang-html";
import { css } from "@codemirror/lang-css";
import { javascript } from "@codemirror/lang-javascript";
import { json } from "@codemirror/lang-json";
import { xml } from "@codemirror/lang-xml";
import { python } from "@codemirror/lang-python";
import { sql } from "@codemirror/lang-sql";
import { markdown } from "@codemirror/lang-markdown";
import { csharp } from "@codemirror/legacy-modes/mode/clike";
import { shell } from "@codemirror/legacy-modes/mode/shell";
import { powerShell } from "@codemirror/legacy-modes/mode/powershell";
import { yaml } from "@codemirror/legacy-modes/mode/yaml";
import { properties } from "@codemirror/legacy-modes/mode/properties";
import { groovy } from "@codemirror/legacy-modes/mode/groovy";
import { vb } from "@codemirror/legacy-modes/mode/vb";
window.AAIEditorParts = {
  EditorState, Compartment, StateEffect, StateField, RangeSet, RangeSetBuilder, EditorView, keymap, lineNumbers, gutter, gutterLineClass, GutterMarker, Decoration, drawSelection, dropCursor, rectangularSelection,
  highlightActiveLine, highlightActiveLineGutter, highlightSpecialChars, defaultKeymap, history, historyKeymap, indentWithTab, toggleComment, undo, redo, searchKeymap, highlightSelectionMatches, openSearchPanel, gotoLine,
  bracketMatching, foldGutter, foldKeymap, indentOnInput, indentUnit, syntaxHighlighting, HighlightStyle, autocompletion, completionKeymap, closeBrackets, closeBracketsKeymap, completeAnyWord, setDiagnostics, lintGutter, classHighlighter,
  languages: { java, php, html, css, javascript: () => javascript({ jsx: true }), typescript: () => javascript({ jsx: true, typescript: true }), json, xml, python, sql, markdown,
    csharp: () => StreamLanguage.define(csharp), shell: () => StreamLanguage.define(shell), powershell: () => StreamLanguage.define(powerShell), yaml: () => StreamLanguage.define(yaml),
    ini: () => StreamLanguage.define(properties), groovy: () => StreamLanguage.define(groovy), vb: () => StreamLanguage.define(vb) },
};

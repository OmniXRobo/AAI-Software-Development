# The look of the applications that AAI makes

`aai/ui_kit` decides what a generated application looks like. It has nothing to do with the interface of AAI itself.

## Parts

| File | Task |
|---|---|
| `domains.json` | 14 kinds of business: direction, principles, what belongs on the dashboard, typical screens, three looks, navigation, density, corners |
| `design.py` | One design system for one application: colours of the light, the dark and the premium theme, with their contrast calculated, and the document about it |
| `aai-ui.css`, `aai-ui.js`, `fonts/` | The components in one style sheet, their behaviour, the letters (Latin and Arabic) and the icons. No internet, no build step |
| `examples/` | Ten complete screens in HTML, made by `python tools/ui_examples.py`. All names and figures in them are invented |
| `__init__.py` | Looks up one pattern of the examples, gives the advice for a kind of business, writes the kit into an application |

## How an application gets its look

1. **Direction.** In the design stage the model answers one small question: which kind of business, which of its looks, and so on, as a JSON object. AAI checks it.
   Whatever is missing or invented is decided by the words of the stories, so a small model or a wrong answer cannot spoil the result.
2. **Colours of the organisation** (settings, `design`) come before the look of the kind of business, and a change that people ask for in the design approval comes before both.
   Every colour that text or a control needs is adjusted until it reaches the contrast of WCAG 2.2 AA (4.5 for text, 3 for controls), also with a very light brand colour.
3. **Mock-ups** of the screens use the same kit. At the top of each page a person can choose light, dark or premium. `docs/aai/DESIGN_SYSTEM.md` explains the decisions.
4. **Blueprint.** The approved look is kept in the part `design` of the blueprint, where people can change it.
5. **Application.** The generators write `frontend/src/theme.css` (the only place with colours), `kit.css`, `look.ts`, the fonts and `docs/DESIGN_SYSTEM.md`.

```json
"design": {"domain": "transport", "look": 1, "theme": "premium", "navigation": "top", "density": "compact", "corners": "round", "primary_color": "#0a5c36"}
```

## What a generated application has

* Sign-in page, menu at the side or across the top (a drawer on a telephone) with groups that can be folded, icons, breadcrumbs, a search for pages and records, messages, a menu of the person.
* English and Arabic from `text.ts`, with the direction of the page. Language and theme change without losing what was typed, and both are remembered.
* First page: figures, charts, what waits for this person, quick actions. When the blueprint names too few figures, AAI adds counts of the main tables and a chart by state.
  The server counts only what the person may see; there are no invented numbers.
* Tables with search, filter, saved views, sorting, pages, import and export. On a telephone each row becomes a card. Records with a workflow are also there as a board.
* Records with their way through the states, only the actions this person may take now, and the history.

## Designing a form by hand

Page **Application Designer**, tab **Screens** (`designer_form.js`). It designs the applications that AAI makes, not AAI itself.

| View | What it does |
|---|---|
| Form | Library of components to drag or click, sections, width by the grip or Shift+arrow, several fields with Ctrl, duplicate, copy and paste (also into another table), group, undo. Properties: texts, control, hint, value at the start, read only, shown only when, what a list offers and in which order. Below: the structure with the column, the source and the mistakes of every field |
| List | Columns by drag and drop, order |
| Try it | The real user interface with sample data (`aai/generators/preview`): computer, tablet, telephone, English, Arabic, three themes, as one role |
| Improve with AI | Checks (`form_review.py`) and, when wanted, the local model (`form_advice.py`) propose changes, with the application before and after side by side |

A field keeps its name `table.field` for its whole life; it is also its column. Forms can be one page, tabs or steps (`screen_layout.py`).

**What a proposal may do.** Changes of the appearance are chosen beforehand; changes of what may be chosen or stored never are, and need another yes. Renaming or
removing a field, rules, rights and workflows are not possible as a proposal. Each accepted change is checked again on the server, and nothing is saved by itself.
The local model can propose only names, explanations and examples; other answers are dropped. When a delivery puts the blueprint together, only
tables that nobody arranged get the appearance changes, and this is written down as the assumption `AS-FORMS`.

**The preview** is closed: a sandboxed frame without any connection. It does not run business rules, chains of approvals and files. After a change in
`aai/generators/react/src` or `aai/generators/preview` run `python tools/ui_preview.py <node_modules>`; `tests/test_ui_preview.py` fails when it was forgotten.

**Not there:** rich text, map, signature, several choices in one field, calendar view, tree, file manager, free placement by pixels.

## For agents that write a user interface themselves

`ui_pattern` gives the HTML of one part (for example `data-table`, `form`, `workflow`, `chart-card`) and, without a name, the list and the advice for the kind of business.
`ui_kit_install` writes the kit with the approved colours into a folder. The model reads only the part it needs, so this also works with a small context window.

## How it is checked

| Check | Where |
|---|---|
| Contrast of every look, and of difficult brand colours, in three themes | `tests/test_ui_kit.py` |
| The examples use only the kit and are up to date | `tests/test_ui_kit.py` |
| Every page of a running application in English and Arabic, each light, dark and premium: accessibility (axe, WCAG 2.2 AA) and no page wider than the window; a telephone; typed text stays | `frontend/e2e/app.spec.ts` in each application |
| The designer, the preview and the proposals | `tests/test_ui_designer.py`, `tests/test_ui_preview.py`, `tests/test_form_review.py` |

## A new kind of business

Add it to `domains.json` with three looks. `tests/test_ui_kit.py` then checks its colours. A new pattern goes into `tools/ui_examples.py`, between `pattern(...)`.

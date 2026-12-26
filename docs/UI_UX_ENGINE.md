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

## For agents that write a user interface themselves

`ui_pattern` gives the HTML of one part (for example `data-table`, `form`, `workflow`, `chart-card`) and, without a name, the list and the advice for the kind of business.
`ui_kit_install` writes the kit with the approved colours into a folder. The model reads only the part it needs, so this also works with a small context window.

## How it is checked

| Check | Where |
|---|---|
| Contrast of every look, and of difficult brand colours, in three themes | `tests/test_ui_kit.py` |
| The examples use only the kit and are up to date | `tests/test_ui_kit.py` |
| Every page of a running application in English and Arabic, each light, dark and premium: accessibility (axe, WCAG 2.2 AA) and no page wider than the window; a telephone; typed text stays | `frontend/e2e/app.spec.ts` in each application |

## A new kind of business

Add it to `domains.json` with three looks. `tests/test_ui_kit.py` then checks its colours. A new pattern goes into `tools/ui_examples.py`, between `pattern(...)`.

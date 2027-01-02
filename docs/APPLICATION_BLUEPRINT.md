# Enterprise Application Blueprint

The blueprint is one JSON document that describes a whole application. It is the only source for generated code, tests and documents.
Schema: `aai/engineering/blueprint_schema.json`. Checks, comparison and impact: `aai/engineering/blueprint.py`. No language model is involved in
checking or generating.

## Where it comes from

1. In a delivery, the step "Use the approved rules, data model and workflows" composes a draft from the approved parts (`aai/pipeline/blueprints.py`).
2. On the page **Application Designer** a person starts from the project's parts or from one of three examples (HRMS, procurement, visa CRM).
3. Agents can propose data models, workflows and rules. These are drafts until they are approved.
4. For a large application AAI writes the whole blueprint itself, without the internet. See the next section.

## The design of a large application, in pieces

A local model cannot write thirty tables in one answer. When the request, the requirements or the stories name at least four epics and the application comes from the ASP.NET Core
generator, one task writes the design (`aai/harness/blueprint_batches.py`):

| Step | One question for |
|---|---|
| Tables | each epic: in which table is the data of every function kept |
| Same thing twice | the whole list |
| Roles | the whole request; a role that the request names cannot be missing |
| States, then the steps of one state at a time, with roles, reasons, codes and "another person" | each workflow |
| Fields | each table |
| Access | six tables |
| Checks | each main table |

Every answer is put into order and checked. A wrong answer goes back with the reason, up to three times. Every good answer is saved, so a stopped task goes on where it was. A table that the
model cannot design in two attempts is left out and stands in the blueprint as an assumption with high impact.

When the requirements already describe the tables, AAI takes the design from them and asks the model nothing (`aai/pipeline/written_design.py`). It looks for tables in the document with a column for the
table, the column and the type ("data matrix"), for changes of status (current status, action, next status, role), for a list of roles and for a list of permissions. What the documents leave open and what
was left out stands in the blueprint as an assumption.

Then fixed rules add what an experienced designer adds (`aai/pipeline/expert_design.py`): titles, numbers and forms, the order of times, no double bookings, valid papers and usable
resources, limits of data for each user, separation of duties, messages, alerts, dashboards, reports, PDF, copies, the assistant and the manual. Most of them are added only when the request
asks for them. Each addition is checked alone; one that does not fit is left out and named. All additions stand in the blueprint as assumptions of AAI. A person approves the blueprint as before.

## What it holds

| Part | Content |
|---|---|
| `project`, `terminology` | Name in English and Arabic, summary, words of the business |
| `requirements`, `acceptance_criteria`, `test_scenarios` | Each with `origin` (`user` or `ai`) and `status` (`proposed`, `approved`, `rejected`) |
| `assumptions`, `risks`, `security_requirements` | The same two marks |
| `roles`, `personas` | Roles with inheritance |
| `data_model`, `entities`, `fields` | Tables, relationships, limits, labels, dependent lists, who may read and write a field, organization level, attachments |
| `entities.<table>.bookings` | What a record uses for a time, such as the vehicle of a trip: `resource`, `from`, `to`; `period_of` when the time is in the record above; `free_states` use nothing, `draft_states` are checked but block nobody; `gap_minutes` between two uses. An overlapping use is refused with 409 `booked`, and lists offer only what is free. "Show others" beside a list gives the reason for the rest. With `over` (`label`, `text`, `people`, `roles`) a use may lie over others after a question, such as the leave of a driver who is planned: the records below show the label, and their people get the text. ASP.NET Core only |
| `data_limits` | Tables to whose records an administrator can limit each person, such as branches or vehicle groups. `required: true`: whoever has no choice sees nothing; otherwise no choice means all. ASP.NET Core only |
| `entities.<table>.limits` | Where a record names its limits: `{"city": ["from_city", "to_city"], "group": ["trip.group"]}`. One matching place is enough; an empty one does not match. `id` is the record itself; `trip.group` reads the record above through a required reference. Lists, choices, reports, exports, steps and messages follow the limits, and nothing can be written outside them (403 `outside`) |
| `settings` | Whole numbers that an administrator changes on the page Settings: `label`, `default`, `minimum`, `maximum`; `second_person: true` needs the source of the value and counts only after another administrator has confirmed it. The application itself uses the names `sign_in_attempts`, `sign_in_lock_minutes`, `code_attempts` and `code_lock_minutes`. ASP.NET Core only, like all parts down to `exports` |
| `entities.<table>.number_by` | `link` and `format`: the number of a record comes from a text in the record above, such as `HPT-{year}-{number}`, and is counted for each of them. `{year}` is needed, because the counter begins again with it; `{number:4}` has four digits. A new format is for new records |
| `entities.<table>.steps.<transition>` | What a step needs: `code` (employee number and authentication code, with limited attempts), `fields` and `required` (asked in the dialog of the step, also when they are read-only elsewhere), `opens` (not earlier than some minutes before a time); and what it writes: `stamp` (time, person, and `note` for the comment), `clear`, `below` (a step that the lines below make at the same time) |
| `entities.<table>.title_ar` | The fields that name a record for people who read Arabic, such as the Arabic name |
| `assistant` | A page on which people prepare a record from a sentence, ask why something is not possible, and ask about live data, in English and Arabic. `prepare` names the `entity`, the `fields` to ask for in this order (two of them the start and the end; `after`: words before a name, such as from; `count_field`: choices known by a number, such as 40 seats; `offer`: suggest the first possible one) and its `lines`; `ready`: the step whose checks must hold already. Fixed rules read the sentence; every value is looked up, everything is tried without saving, and only a confirmed summary is saved. The assistant has the rights of the person and never decides. With `ASSISTANT_MODEL_URL` and `ASSISTANT_MODEL` a language model with the interface `/v1/chat/completions` helps with words the rules do not know. `see` names who sees the list of its actions On request it fills in the new form in the page of the person, one field after the other, with a Stop button; it never saves, and only the names of the fields are noted. |
| `manual` | The manual in the application: parts with a `title`, numbered `steps` in both languages, the `roles` they are for, and other `words` that people use for the same thing. A page shows it and answers questions with the part that fits, or says that the manual has no answer. The assistant uses the same parts. Only ASP.NET Core. |
| `rights` | Administrators change what each role may do (tables, steps, dashboards, reports), and close a role. The blueprint gives the first rights; a change counts from the next request and stays in the log. `conflicts` names `rights` that one role should not have together, such as `trip:create` and `trip:step:approve`, with a `message`: they need a reason. Conditions of a step, such as another person, and the limits of data stay as designed. Only ASP.NET Core. |
| `defects` | Errors of the application become defects with a number: `see` and `work` name roles besides the administrators. The same error counts in its open defect; whoever works on defects gets one message in the application. Entered values, passwords, codes and long numbers are taken out. Solved names a version, and another person confirms |
| `entities.<table>.copies` | People can copy a record to another start: `from` is the time they choose, all other times move with it; `lines` are the tables whose lines come along. A line that a rule refuses stays out and the page says why |
| `entities.<table>.attachment_roles` | Who may see and add the files of a record, when that is fewer people than those who read the record |
| `fields.<table>.<field>.choices.offer_only` | The conditions of the choices only shorten the offered list. A value outside is refused by the checks, which say why |
| `entities.<table>.creates` | Which records a role may create, such as only departures: conditions for each role |
| `settings_access` | Roles that see (`read`), `change` and `confirm` settings besides administrators |
| `entities.<table>.checks` | A fitting record must exist in another table: `match` its fields with paths such as `trip.vehicle.category`, `where`, `latest` (only the newest one counts), `valid_from` and `valid_to` around `from` and `to`, `message` with names such as `{driver}`. Checked at every change, at the named `steps`, and at the named `above_steps` of the record above. `at_least`, `at_most` count the records found (without them one is enough; `at_most: 0` means none), `others` leaves out the record itself, `when` says for which records the check counts, `changed` runs it only when one of these fields changes, `only_steps` not before a step, and `unless_none` lets everything pass as long as the other table says nothing about these fields. All checks that fail are named together |
| `entities.<table>.hours` | How long a `resource`, such as a driver, may be used: the sum of all its times `from` and `to` (of the record above with `period_of`) in any period of so many `minutes`, or in any row of so many `days`, is never more than the `setting` (in minutes). `real_from`, `real_to`: what really happened counts as soon as it is known. `less`: minutes of breaks. `free_states` do not count, `steps` check it again. The message can hold `{worked}` and `{limit}` |
| `entities.<table>.person_days` | A record takes whole days of the person who makes it, such as leave: `from` and `to` (dates), `free_states` that take no days, `apart` (no day twice), `kind` (a field with choices) and `limits` with a `value` of the kind and the `setting` that holds the days of a year. Each calendar year counts for itself. A report with the measure `person_days` shows used, allowed and left days; on the first page (`dashboard`) each person sees only the own ones |
| `entities.<table>.replaced_in` | `states` of the record above in which these `roles` may still change this line although that record is closed for changes, for example another driver after the approval |
| `entities.<table>.moves` | A new line, or a step of it (`on`), makes a step of the record above: `link`, `action`, `when` (this line), `every` (all lines, or all `among` them), `unless_states`, `set` (values to copy, `set_filled` only those that are filled). Nobody can choose such a step directly. Without `action` only the values are copied; `on: update` copies a corrected time |
| `entities.<table>.own_changes` | Roles that change, delete and move on only the records that they created; they still read the others |
| `fields.<table>.<field>.take` | The value of the record that a reference leads to, such as `version.seats`: when nothing is entered, or with `always` as the only source. `compute` with `op: minutes` gives the minutes between two times |
| `entities.<table>.available` | For what others book, such as vehicles and drivers: a page with a week of its uses, and for any period every reason against it. The uses come from `bookings`; the list holds further conditions with a `message` that must be true at the first and at the last minute (`now` means these minutes). An empty list shows only the uses |
| `fields.<table>.<field>.numbered` | A whole number that counts the lines of a record, such as the stops of a trip: `"numbered": "trip"`. When it is left empty, it is the next one; when a line is deleted, the others close the gap |
| `alerts` | Something that has not happened in time: `entity`, `where`, `roles`, `people`, `text`. Looked at every minute; one message for each record, and the alert closes when its conditions no longer hold |
| `dashboards`, `report_filters` | Further pages with figures and charts; a report names its page with `on`. The filters stand above dashboards and reports (tables, and the days from and to for reports with a `period`); a report that cannot follow a filter says so. `by: day` or `month` groups a time. Every number opens the records behind it |
| `notifications` | `roles`, or `people`: `{"creator": true}`, or a field with a user name, also of the lines (`via: crew.trip`). Texts can hold values: `{number}`, `{comment}`, `{vehicle.code}` |
| `compose` | One page that makes a record with all its lines (ASP.NET Core): `parts` with `fields`, `facts` of chosen records and `lines`; checks run while people type, and a review stands beside the form |
| `desks` | Work lists for one kind of work, such as a control tower: `entity`, `where`, `columns`, `actions`, `facts`, `above` (values of the records above), `show` (lines below), `record` (a line that is entered there), `compare` and `map` |
| `map` | Stations, legs and stops on a map: `station` with `latitude` and `longitude`, `legs`, `stops`, `active` (states). Works as a drawing without a map service. A position is the last recorded station and is called that, not "live" |
| `compare` | Two to four sources of the same times side by side, such as plan, tower and recording. `late` is the number of minutes that counts as a delay. No column is ever filled from another one |
| `library` | `true`: the manual (F1) and videos (F2) from the folder `help` beside the program. Its `library.json` names the files; `other` is a second format of a video for browsers without the first |
| `acceptance_criteria` with `answer` | How the application answers a criterion of a story. When a person approved it, AAI asks no agent to work on this criterion |
| `exports` | `["pdf"]`: lists and reports also as PDF, with Arabic letters. Excel files are always there |
| `reports` with `chart: list` | A list of records with its own `columns`, `where` and `sort`; everybody can filter further and export what is on the screen |
| More in `reports` | `every`: conditions for records that are listed with 0 when they have nothing to count, such as active drivers without a trip. `period: trip.departs` filters by a time of the record above. `measure: days` with `chart: table`: how many days each record was in each state, worked out from the log (a day counts for the state that lasted longest; without dates this month until today; at most a year). Reports with `now` in their conditions can be asked for another moment |
| Conditions | In `filters`, `choices` and `where` a field can lead to another record (`driver.account`), and `via: crew.trip` looks at the lines below, with `all` at several values of the same line, and with `none` for no such line. `of: qualification` goes on in the record of this reference. `now` compares with the present time, moved by `add` or a `setting` (minutes for a time, days for a date; `before`: the past). In `checks` and `choices`, `path` compares with a value of the record itself, such as `trip.arrives`. `plus` moves that date or time by `add`, a `setting` and a number of the record (`path`), in `minutes`, `days` or `months`, with `before` to the past. A number can also be compared with a `setting` |
| `workflows` | States, transitions, approvals, delegation, time limits, reversal ([DATA_MODEL_AND_WORKFLOWS.md](DATA_MODEL_AND_WORKFLOWS.md)) |
| `business_rules` | Checked logic, no program code; `sources` can name a setting: `settings.longest_minutes` ([BUSINESS_RULES_ENGINE.md](BUSINESS_RULES_ENGINE.md)) |
| `modules`, `screens`, `reports`, `notifications`, `integrations` | Menu, forms, dashboard, reports, messages |
| `localization`, `deployment_requirements`, `documentation_requirements`, `stack` | Languages, currency, time zone, chosen technology |

An assumption that AAI made is stored with `origin: ai` and `status: proposed`. It never becomes a confirmed requirement by itself: a person
approves or rejects it, and the generated `docs/REQUIREMENTS.md` keeps the difference visible.

## Life of a version

* An approved version is never changed. A change makes a new draft; the approved version stays in effect until the draft is approved.
* Saving with an older state in the browser is refused (409) and names the person who saved in the meantime.
* **Compare** shows added, changed and removed parts between two versions. **Impact** names the screens, rules, reports and files that a change touches.
* **Restore** makes a new draft from an older version, so nothing in the history is lost.
* Renaming or removing a table, field or role follows the name everywhere (`blueprint_edit.py`). Removing the last role that may read something never
  opens it to everybody: the name stays and the check reports it.

## API

`GET /api/projects/{id}/blueprint` · `POST …/compose`, `…/example`, `…/edit`, `…/draft`, `…/review`, `…/accept`, `…/generate`, `…/verify` · `GET …/{version}/compare`, `…/technology`, `…/preview`
· `POST …/{version}/restore`.

Tests: `test_blueprint.py`, `test_blueprint_api.py`, `test_blueprint_edit.py`, `test_ui_designer.py`, `test_ui_preview.py`, `test_form_review.py`.

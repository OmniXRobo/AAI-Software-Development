# Acceptance criteria

A criterion is met only with the named evidence. "Simulated" results (scripted model, test doubles) are always listed separately.

| # | Quality gate | Evidence |
|---|---|---|
| 1 | AAI starts on Windows and Linux | Installer check of both systems |
| 2 | Existing functions work | The 651 baseline tests still pass, or a changed test is explained |
| 3 | No open critical error or security finding | Finding list, scans, hostile requests |
| 4 | Agent duties documented and enforced | Contracts; a test for each rule |
| 5 | Requirements traceable | Report from requirement to test result without gaps, for the pilot |
| 6 | Business rules implemented and tested | Generated tests of each approved rule, executed |
| 7 | Data model documented and real | Schema created and reversed on real SQLite and PostgreSQL. Other databases: only when executed on a real server |
| 8 | Workflow transitions checked | Every permitted and every forbidden transition tested through the API and on the screen |
| 9 | Sign-in and rights | Every role against every operation |
| 10 | Approvals cannot be passed | Tests for own release, changed document, agent, direct API call |
| 11 | Interface consistent | Every page, two languages, two themes, accessibility rules |
| 12 | Generated code | Builds, tests, scan and review of the pilot |
| 13 | Deployment and undo | Performed for AAI and for the pilot application |
| 14 | Manuals | Each step tried in the program |
| 15 | Pilot | Below |

## Pilot

**Proposed: Bus Trip Approval and Dispatch.** It has the needed complexity, it is the owner's field, and the failed run of
December gives a fair comparison.

* **Roles:** requester, department approver, operations controller, driver supervisor, administrator, auditor.
* **Entities:** trip, passenger list, bus, driver, driver licence, route, city, approval, trip event, document.
* **Rules (at least 12):** capacity, driver hours and licence validity, no double booking of bus or driver, notice period, cost
  limit that needs a second approval, cancellation period.
* **Workflow:** draft, submitted, approved by the department, approved by operations, scheduled, running, completed, and rejected,
  cancelled and reopened.
* **Reports:** trips of a day, use of the buses, rejected requests. **Integration:** one REST service and one CSV exchange.

It passes when, on the owner's PC with a local model:

1. All 19 steps of the master prompt were done by AAI, with a record of every correction by a person.
2. 100 % of the approved rules and transitions have an executed and passed test, positive and negative.
3. At least 95 % of the acceptance criteria have an executed and passed test, and the rest is listed.
4. No critical or high security finding, and no page with a server error.
5. The application was deployed to a test server, approved by a second person, released, and rolled back once.
6. A person who did not take part can use it with the manual.

The number of corrections by people, the time and the model are part of the result. If the model cannot do it, the report says so.

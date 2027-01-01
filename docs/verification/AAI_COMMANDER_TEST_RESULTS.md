# AAI Commander: test results (2.8.0, 1 January 2027)

## Runs

| Run | Result |
|---|---|
| Whole test suite (Linux, Python 3.13, 1,357 tests) | First run: 1,290 passed, 57 skipped (tools that this machine does not have), 10 failed. Seven of the ten were real and are corrected; those tests pass now. Three come from this machine: PHP without the `bcmath` extension (2), and another line number in a JSON message of Python 3.13 (1) |
| Packages: new installation of 2.8.0; upgrade from 1.0.26 and 2.6.12, rollback, upgrade again; sign-in, data, manuals and videos after each step | all checks passed (Linux) |
| Commander tests with PostgreSQL 16 | 46 passed |
| Browser tests of Commander, Help Centre and services page | 8 passed |
| New pages, help and dashboard in English and Arabic, light and dark, 1440 and 390 pixels wide: script errors, sideways scrolling, untranslated labels, WCAG 2 A and AA | 40 page views, 0 problems |
| Real speech and a real language model, English and Arabic | see below |

The whole suite also runs on Windows and Linux for the pull request.

## A run with nothing scripted

Spoken by Piper voices into the microphone of Chromium, recognised by Whisper small, planned by Qwen2.5 3B on a computer without a graphics card. Pictures: [commander/](commander/).

| | English (26 s of speech) | Arabic (22 s) |
|---|---|---|
| Text in the field after the end of speech | 13 and 17 s in two runs; in the first the phone number 04 123 4567 became 04123567, in the second it was right | about 13 s, two words with a wrong letter; the spoken price arrived as words |
| Instructions beside the conversation | all sentences in their sections, prices kept | all sentences in their sections |
| Start Project | project created, requirements agent at work | the same |
| "Do not deploy yet. First run all security tests." while the agent worked | answered in 1.9 s, deployments held | answered in 0.9 s, deployments held |

What this run showed and what was changed: an answer that a slow model gives too late is not waited for (45 to 90 seconds, then fixed rules); Start uses the version that the person sees; Arabic sentences joined by speech recognition are separated again; four kinds of mistakes of a small model are corrected by rules.

Not done with a real model: a whole delivery to production. A 3B model without a graphics card cannot write an application. The whole delivery is tested with scripted agent answers, and everything around them is real: orchestrator, 28 stages, commands, approvals, deployment.

## The 29 scenarios

Tests are in `tests/test_commander.py` (C), `test_commander_delivery.py` (D), `test_commander_services.py` (S) and `test_ui_commander.py` (B, in a browser).

| # | Scenario | Proof |
|---|---|---|
| 1 | Create a project by voice | B `speak_check_send_start_and_watch_the_agents`, D, real run |
| 2 | Create a project by text | B `edit_the_instructions_before_the_start` |
| 3 | Long spoken instruction | C `a_very_long_instruction_is_never_shortened` |
| 4 | Correct the transcription | B `speak_check_send_start_and_watch_the_agents` |
| 5 | English | all, real run |
| 6 | Arabic | C `arabic_is_answered_in_arabic`, C `arabic_sentences_that_speech_recognition_joined_are_sorted`, B `arabic`, real run |
| 7 | Structured master prompt | C `a_spoken_request_becomes_complete_instructions...`, C `the_model_writes_the_sections_and_lost_facts_come_back` |
| 8 | Business analysis agent | D, B `speak_check_send_start...` |
| 9 | UI/UX agent | C `work_goes_to_the_specialists_that_it_needs_in_order` |
| 10 | Developers | C `work_goes_to_the_specialists...`, D |
| 11 | Testers | C `the_whole_project_is_tested_by_four_specialists` |
| 12 | Deployment agent | C `production_needs_another_person...`, D |
| 13 | Continue with the context | C `later_words_change_the_draft_and_the_change_is_recorded` |
| 14 | Switch projects | C `switch_projects_and_ask_for_the_real_state`, B `work_is_confirmed_declined_and_switched...` |
| 15 | Interrupt | C `an_interruption_stops_safely...`, C `do_not_deploy_yet...`, real run |
| 16 | Change an approved design | C `an_interruption_stops_safely_changes_the_requirement...`, C `a_change_after_the_first_version_is_a_change_request` |
| 17 | Pause and resume | C `pause_and_resume_everything` |
| 18 | Retry failed work | C `failed_work_is_sent_back_twice_and_then_a_person_is_asked` |
| 19 | Unavailable agent | C `an_unavailable_agent_is_named_and_replaced` |
| 20 | Unavailable voice provider | B `without_speech_everything_works_by_typing`, S `online_speech_is_off_until...` |
| 21 | Real progress | B `speak_check_send_start...`, C `switch_projects_and_ask_for_the_real_state` |
| 22 | Real task and test results | B `a_test_result_is_shown_with_its_proof...`, C `a_test_without_proof_does_not_count` |
| 23 | F1 opens the PDF manual | B `f1_opens_the_manual_and_f2_the_videos` |
| 24 | F2 opens the videos | the same |
| 25 | Find and open stored manuals | S `manuals_and_videos_are_found_opened_and_kept_apart` |
| 26 | User permissions | C `rights_and_projects_are_checked_when_it_happens`, S `a_conversation_belongs_to_one_person...`, S `a_viewer_may_ask_and_not_change` |
| 27 | Confidential data | C `secrets_never_reach_the_conversation`, S `online_errors_never_repeat_the_key`, S `the_administrator_sets_the_services...` |
| 28 | Production needs approval | C `production_needs_another_person...`, C `full_auto_starts_without_asking_and_people_still_approve_production`, D |
| 29 | A failed task is never called finished | C `defects_are_corrected_and_tested_again...`, C `nothing_is_deployed_when_the_tests_fail`, B `...a_failure_is_not_success` |

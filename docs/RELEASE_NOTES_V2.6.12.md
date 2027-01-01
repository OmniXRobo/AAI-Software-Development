# AAI Software Factory 2.6.12 (code patch-066)

Safety checks for everything that uses people and vehicles at a planned time, such as trips. It contains everything of [2.6.11](RELEASE_NOTES_V2.6.11.md).

## What is new

AAI now adds these checks to an application when its documents describe the tables for them.

* **Drivers.** The kind of licence that the vehicle needs, and only after a second person has compared it with its document. Enough experience. The qualification and the passed courses that the route asks for. No unfit result of a medical check.
* **Hours and rest.** The driving time in any 24 hours, the working time of a day and of 21 days, and the rest between two duties. When a duty ended late, the rest counts from the real end. What really happened can always be written down.
* **Vehicles.** No dangerous defect and none that nobody has judged. A small defect is repaired by its day. No missing or expired equipment. A limit of use is confirmed by a person. A vehicle whose repair takes longer stays out until it is released.
* **During the trip.** The start and going on after an interruption need a good inspection of the vehicle that is there. At the sign-in the right vehicle is confirmed and every declaration is ticked. A dispatcher can replace a driver or a vehicle after the approval and during an interruption, with all checks. An interruption or the end of a trip is never refused.
* **Routes.** No trip on a route that is closed in its time, for example because of the weather. A long trip has a planned break.
* **Alerts.** An open serious incident reaches the people who can take it over at once, and after 5 minutes the next ones.
* **Limits by depot.** Administrators can limit each person to chosen depots. Who has no limit sees everything, as before.

Each check stands in the blueprint as an assumption of AAI. What you reject there is not added again.

**Applications that AAI has made already** get the checks too. In Fully automated mode a delivery goes back to the design once, and the application is written, tested and put on the test server again with its records. A delivery waits while the Demo Data Agent fills its application. In the other modes the next draft of the blueprint has the checks, and a person approves it.

For those who write blueprints: `hours`, `replaced_in`, and in conditions `plus` and `setting` ([APPLICATION_BLUEPRINT.md](APPLICATION_BLUEPRINT.md)).

## Limits

* These checks exist only in applications with the ASP.NET Core back end, and only where the documents describe the tables: a check of the experience needs the number of months at the type of vehicle and the first day of driving at the driver.
* When the documents name no number, AAI takes one: 9 hours of driving in 24 hours, 10 working hours in a day, 144 in 21 days, 11 hours of rest, a break of 60 minutes after 5 hours. An administrator changes them on the page **Settings**. They are no legal advice: compare them with the law that applies to you.
* Shorter working hours in Ramadan, and the driving time of two drivers who share one trip, are not worked out.
* A limit of a vehicle, such as "not at night", is not compared with the trip by itself. The application asks a person to compare it and to tick that it fits.
* Equipment is checked by its state and its last day. Whether every required item is there cannot be seen when the equipment does not name the item.
* A long break does not move the later times of a trip.
* Licences, permits and vehicle papers from before wait for the check by a second person. Until then no trip with them can be submitted or started.

## Upgrade

`APPLY_PATCH.cmd`, from 1.0.26 or later. The database of AAI does not change. `ROLLBACK_PATCH.cmd` works. Press Ctrl+F5 once afterwards. Step 7 can take a few minutes.

The whole list of limits: [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md).

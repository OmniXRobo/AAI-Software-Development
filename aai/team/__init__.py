"""An optional AI development team for a project.

A project works with a single AI agent (the pipeline, as before) or with a team: configured members who each do assigned
work on their own Git branch, a rules-based project manager (PM-01) who plans, assigns, checks and merges, independent
review and testing, and records from which every number on the dashboards is calculated.

* ``roles``    the roles, and the agent that does the work of each one
* ``repo``     branches and separate working folders (Git worktrees), commits, merges and conflicts
* ``plan``     requirements and stories to tasks, dependencies and owners
* ``engine``   the project manager: start, assign, check, review, merge, test, defects, completion
* ``tools``    what a member can do beside its agent's own tools: messages, the team board, a review verdict
* ``views``    dashboards and reports, calculated from the records
"""

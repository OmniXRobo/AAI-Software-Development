"""One whole project as one file, to go on with it on another computer where AAI is installed.

* ``tables``   which records belong to a project, what stays behind and why, and which numbers in them point to other records
* ``pack``     writes the file: records, project folder, earlier versions of files, Git history, reports, maps
* ``unpack``   checks such a file and makes the project from it
* ``service``  both as work in the background, for the page "Export and import"

This is not "Share with Claude" (aai/integrations/share.py). That one is for reading and hides whatever could be secret. This one is complete,
so that the work can go on. Accounts, passwords of connections and access keys are not in it.
"""

from __future__ import annotations

FORMAT = 1
KIND = "aai-project"
MANIFEST = "aai-project.json"


class TransferError(ValueError):
    pass

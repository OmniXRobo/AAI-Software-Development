# E-mail and approval e-mails

Status: implemented and tested against a local SMTP test server without encryption (2026-12-03). Not yet tested
with STARTTLS, SSL or a real company mail server.

## Setting it up

1. **Integration Manager → New connection**, kind `smtp`:

   | Field | Meaning |
   |---|---|
   | host, port, security | The mail server. `starttls` (port 587) or `ssl` (465). `none` (25) only for a relay that needs no sign-in: AAI refuses to send a password without encryption |
   | username + Password | Service account; the password is kept in Windows Credential Manager, never in the configuration |
   | from_address | Sender, e.g. `aai@company.local` |
   | allowed_domains | Domains mail may go to. Default: the domain of `from_address`. Anything else is refused |
   | public_base_url | The address people use to open AAI, used for links in e-mails |
   | send_notifications | Copy in-app notifications (blockers, stand-up reports, reminders) to e-mail |
   | max_per_hour | Upper limit of messages per hour (default 60) |

2. Press **Test**: AAI connects, encrypts and signs in, but sends nothing. Then use **Send test e-mail**.
3. On the **Users** page, click each user and set their e-mail address.

## What is sent

| When | To whom |
|---|---|
| An approval is requested (requirements, design, test sign-off, production deployment, change requests …) | Active users whose role may approve that stage, who are assigned to the project and have an e-mail address. Never the requester |
| **E-mail reminder to approvers** on an approval, or the Email and Approval Agent | The same approvers who have not decided yet |
| A notification (blocker, stand-up report, meeting reminder) | The user or every user of the role, if they can see the project |
| **Send test e-mail** | The address entered |

The link in an approval e-mail opens the approval page. It carries no token: the reader signs in and decides with
their own account and permissions, so a forwarded e-mail never lets anyone else approve.

Every message is recorded in the e-mail log on the Integration Manager page and in the audit log. Secrets found in
a message body are replaced before sending. Mail is sent in the background so a slow mail server never delays the
page or an agent.

## Email and Approval Agent

Available once an `smtp` connection exists. Its tools:

- `approvals_pending`: the project's pending approvals and which approvers have an e-mail address;
- `email_approval_reminder`: reminds the approvers of one approval of its own project;
- `email_send`: internal mail only, at most 10 per task.

It cannot approve or reject anything.

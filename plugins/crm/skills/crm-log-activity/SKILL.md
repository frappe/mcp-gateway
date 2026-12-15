---
name: crm-log-activity
description: Record a call, meeting or email the user had with a lead or customer in Frappe CRM, and set up the follow-up. Use when the user says they spoke to, met or heard from someone and wants it noted, or asks for a follow-up task or reminder on a lead or deal.
---

# Log an activity

## Steps

1. Find the record. `list_records` on `CRM Deal` (by organization) or `CRM Lead` (by name or email). If several match, ask which one. If none match, offer to create a lead, then follow the find-before-you-write steps in the `frappe-crm` skill.
2. Write a note with `create_record` on `FCRM Note`: a short `title`, the user's words in `content`, and `reference_doctype` and `reference_docname` set to the record. Keep the user's wording; do not invent details they did not give.
3. If there is a next step, create a task with `create_record` on `CRM Task`: `title`, `due_date`, `status: "Todo"`, the same reference fields, and `assigned_to` set to the user unless they name someone else.
4. If the conversation changes the deal's stage, value or closing date, propose the change and call `update_record` only after the user agrees.

## Dates

Turn "tomorrow" or "next Tuesday" into a date in the site's time zone, and say the date back to the user. Default a task without a time to 10:00.

## Report back

Say what was created, with its ID and the record it is on. If a call failed, say which part did not happen, so the user is never left thinking a note or task exists when it does not.

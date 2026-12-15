---
name: crm-pipeline-review
description: Summarize the user's sales pipeline in Frappe CRM. Use when the user asks how their pipeline or deals are doing, which deals close soon, which deals are stuck, or for a weekly sales review. Read only; it never changes records.
---

# Pipeline review

Build the summary from tool results only. Never estimate numbers the tools did not return.

## Steps

1. Read the deal statuses: `list_records` on `CRM Deal Status` with `fields: ["name", "type", "position"]`. Open statuses are those whose type is not Won or Lost. Order stages by `position`.
2. For each open status, `count_records` on `CRM Deal` with that status.
3. List the open deals the review needs with `list_records` on `CRM Deal`, `fields: ["name", "organization", "status", "deal_value", "currency", "expected_closure_date", "deal_owner", "modified"]`, sorted by `expected_closure_date asc`. Page with `start` if there are more than 100.
4. If the user asks about one deal, add `get_activities` for its recent history.

## What to report

- Deals per stage, in stage order.
- Total value per currency. Never add up different currencies.
- Closing soon: open deals with `expected_closure_date` in the next 14 days, or the window the user asked for.
- Overdue: open deals whose `expected_closure_date` has passed.
- Stale: open deals not modified in 30 days.
- Deals with no `expected_closure_date` or no `deal_value`, as gaps to fill.

Keep it short: a few lines per section, deals named by organization with their ID. Offer to drill into a deal or log a follow-up, but do not change anything unless the user asks.

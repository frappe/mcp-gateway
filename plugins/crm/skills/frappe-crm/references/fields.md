# Key fields

Always confirm with `get_record_fields`: sites add their own fields and may make more of them required.

## CRM Lead

| Field | Notes |
| --- | --- |
| `first_name` | Required |
| `last_name`, `email`, `mobile_no` | |
| `organization` | The company name, as text |
| `status` | A `CRM Lead Status` name. Required |
| `lead_owner` | A user's email |
| `source`, `industry`, `territory` | Link to the matching CRM record type |

## CRM Deal

| Field | Notes |
| --- | --- |
| `organization` | Link to `CRM Organization` |
| `status` | A `CRM Deal Status` name. Required |
| `deal_value`, `currency` | The value is in the deal's currency |
| `probability` | Percent |
| `expected_closure_date` | Date |
| `next_step` | Short text |
| `deal_owner` | A user's email |
| `lead` | The lead it was converted from |
| `lost_reason`, `lost_notes` | Set when the deal is lost |

## CRM Task

| Field | Notes |
| --- | --- |
| `title` | Required |
| `status` | Backlog, Todo, In Progress, Done or Canceled |
| `priority` | Low, Medium or High |
| `due_date` | Date and time |
| `assigned_to` | A user's email |
| `description` | |
| `reference_doctype`, `reference_docname` | The lead or deal it belongs to |

## FCRM Note

| Field | Notes |
| --- | --- |
| `title` | Required |
| `content` | |
| `reference_doctype`, `reference_docname` | The lead or deal it belongs to |

## CRM Organization and Contact

- `CRM Organization`: `organization_name` (its name), `website`, `industry`, `annual_revenue`.
- `Contact`: `first_name`, `last_name`, `company_name`. Emails and phone numbers are child rows, so search contacts by name or company.

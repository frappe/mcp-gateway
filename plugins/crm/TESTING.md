## Testing guidance

Reviewers sign in with the Frappe Cloud account we give them. It owns one Frappe CRM site with the sample data below already in place, so the test prompts in `extensions.com.openai.review.test_cases` work straight away.

To connect, add the plugin in ChatGPT, then:

1. Click **Continue with Frappe Cloud** on the consent page.
2. Sign in to Frappe Cloud with the reviewer account.
3. Pick the review site and click **Connect**.
4. Allow the sign in on the site if it asks.

### Preparing the review site

Run `fixtures/seed.py` once on the review site, from the site's console (Pilot: Dev tools > System console, or `bench --site <site> console`). It is safe to run again.

It creates the records the positive test cases name:

| Record | Details |
| --- | --- |
| Organization | Acme Corp |
| Contact | Priya Shah, priya@acme.test, at Acme Corp |
| Deal | Acme Corp, status Qualification, deal value 25,000, contact Priya Shah |
| Note on the deal | "Intro call done, they want pricing for 50 seats." |
| Leads | Ravi Kumar (Initech) and Maria Garcia (Umbrella), both status New |

Before each review, check that no lead with the email `jane@globex.test` exists. The create-lead and convert cases add it, so delete that lead and its deal after a run.

### Building the package

```bash
cd plugins/crm && zip -qrX ../frappe-crm-chatgpt.zip plugin.json mcp.json assets skills
```

Only `plugin.json`, `mcp.json`, `assets/` and `skills/` go into the ZIP. This file and `fixtures/` stay out.

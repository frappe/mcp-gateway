# Seeds the review site with the records the test cases in plugin.json name.
# Paste into the site's console (Pilot: Dev tools > System console, or `bench --site <site> console`).
# Safe to run twice: existing records are left as they are.
import frappe

if not frappe.db.exists("CRM Organization", "Acme Corp"):
	frappe.get_doc(
		{"doctype": "CRM Organization", "organization_name": "Acme Corp", "website": "https://acme.test"}
	).insert()

if not frappe.db.exists("Contact", {"email_id": "priya@acme.test"}):
	contact = frappe.get_doc(
		{"doctype": "Contact", "first_name": "Priya", "last_name": "Shah", "company_name": "Acme Corp"}
	)
	contact.append("email_ids", {"email_id": "priya@acme.test", "is_primary": 1})
	contact.insert()

if not frappe.db.exists("CRM Deal", {"organization": "Acme Corp"}):
	priya = frappe.db.get_value("Contact", {"email_id": "priya@acme.test"})
	deal = frappe.get_doc(
		{
			"doctype": "CRM Deal",
			"organization": "Acme Corp",
			"status": "Qualification",
			"deal_value": 25000,
			"contacts": [{"contact": priya, "is_primary": 1}],
		}
	).insert()
	frappe.get_doc(
		{
			"doctype": "FCRM Note",
			"title": "Intro call",
			"content": "Intro call done, they want pricing for 50 seats.",
			"reference_doctype": "CRM Deal",
			"reference_docname": deal.name,
		}
	).insert()

for first, last, email, company in (
	("Ravi", "Kumar", "ravi@initech.test", "Initech"),
	("Maria", "Garcia", "maria@umbrella.test", "Umbrella"),
):
	if not frappe.db.exists("CRM Lead", {"email": email}):
		frappe.get_doc(
			{
				"doctype": "CRM Lead",
				"first_name": first,
				"last_name": last,
				"email": email,
				"organization": company,
				"status": "New",
			}
		).insert()

frappe.db.commit()
print("Seeded: Acme Corp deal with a note, Priya Shah, and 2 New leads.")

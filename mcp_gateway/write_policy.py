"""Keep the public tool schema portable and apply record-specific checks at dispatch."""

import re

CRM = {
	"CRM Call Log": "type status duration from to start_time end_time",
	"CRM Lead": "first_name last_name email mobile_no phone organization status source industry territory lead_owner website job_title",
	"CRM Deal": "organization status deal_value currency probability expected_closure_date next_step deal_owner lost_reason lost_notes",
	"CRM Organization": "organization_name website industry annual_revenue territory",
	"Contact": "first_name middle_name last_name company_name designation",
	"FCRM Note": "title content reference_doctype reference_docname",
	"CRM Task": "title description due_date priority status assigned_to reference_doctype reference_docname",
}
HELPDESK = {
	"HD Ticket": "subject description priority ticket_type status customer raised_by",
	"HD Customer": "customer_name domain",
	"Contact": "first_name middle_name last_name company_name designation",
	"HD Saved Reply": "title response",
}
LMS = {
	"Course Chapter": "title course",
	"Course Lesson": "title chapter course body",
	"LMS Enrollment": "course member",
	"LMS Batch Enrollment": "batch member",
	"LMS Course": "title short_introduction description instructors",
	"LMS Batch": "title description start_date end_date start_time end_time batch_details timezone instructors",
}
ERP = {
	"Lead": "first_name last_name company_name email_id mobile_no",
	"Opportunity": "opportunity_from party_name opportunity_amount",
	"Quotation": "quotation_to party_name transaction_date valid_till items",
	"Delivery Note": "customer company posting_date items",
	"Purchase Receipt": "supplier company posting_date items",
	"Material Request": "material_request_type company transaction_date schedule_date items",
	"Payment Entry": "payment_type party_type party paid_amount received_amount posting_date",
	"Project": "project_name expected_start_date expected_end_date",
	"Task": "subject project description status priority",
	"Issue": "subject description raised_by priority",
	"Sales Order": "customer company transaction_date delivery_date currency items",
	"Sales Invoice": "customer company posting_date due_date currency items",
	"Purchase Order": "supplier company transaction_date schedule_date currency items",
	"Purchase Invoice": "supplier company posting_date due_date bill_no bill_date currency items",
}
BUILDER = {
	"Builder Page": "page_title draft_blocks",
	"Builder Component": "component_name block",
	"Builder Token": "token_name value",
}

VALUE = {"type": ["string", "number", "boolean", "null"]}
ITEMS = {
	"type": "array",
	"minItems": 1,
	"maxItems": 100,
	"items": {
		"type": "object",
		"additionalProperties": False,
		"required": ["item_code", "qty"],
		"properties": {
			key: VALUE
			for key in ("item_code", "qty", "rate", "warehouse", "delivery_date", "schedule_date", "uom")
		},
	},
}


INSTRUCTORS = {
	"type": "array",
	"minItems": 1,
	"maxItems": 20,
	"items": {
		"type": "object",
		"additionalProperties": False,
		"required": ["instructor"],
		"properties": {"instructor": {"type": "string", "minLength": 1}},
	},
}


def fields_for(fields: str, create: bool) -> dict:
	properties = {key: VALUE for key in fields.split()}
	schema = {"type": "object", "minProperties": 1, "additionalProperties": False, "properties": properties}
	if "reference_doctype" in properties:
		properties["reference_doctype"] = {"enum": ["CRM Lead", "CRM Deal"]}
		properties["reference_docname"] = {"type": "string", "minLength": 1}
		schema["dependentRequired"] = {
			"reference_doctype": ["reference_docname"],
			"reference_docname": ["reference_doctype"],
		}
	# Replacing a whole child table on update can implicitly delete existing rows.
	for field, rows in (("items", ITEMS), ("instructors", INSTRUCTORS)):
		if field in properties:
			if create:
				properties[field] = rows
			else:
				del properties[field]
	return schema


RESERVED = {
	"name",
	"doctype",
	"docstatus",
	"flags",
	"owner",
	"creation",
	"modified",
	"modified_by",
	"parent",
	"parentfield",
	"parenttype",
	"idx",
	"workflow_state",
	"amended_from",
	"published",
	"items",
	"instructors",
	"converted",
	"ignore_permissions",
	"reference_doctype",
	"reference_docname",
}
SCALAR_TYPES = {
	"Data",
	"Small Text",
	"Text",
	"Int",
	"Float",
	"Currency",
	"Percent",
	"Check",
	"Date",
	"Datetime",
	"Time",
	"Duration",
	"Select",
	"Phone",
}


def can_extend(doctype, fields):
	"""Keep executable, publication and document-control fields outside generic writes."""
	if doctype in BUILDER:
		return False
	return all(re.fullmatch(r"[a-z][a-z0-9_]*", key) and key not in RESERVED for key in fields)


def add_site_fields(schema, metadata, create):
	"""Use the connected user's site schema only for ordinary, unrestricted scalar fields."""
	permissions = metadata.get("permissions")
	action = "create" if create else "write"
	if not isinstance(permissions, dict) or permissions.get(action) is not True:
		return
	fields = metadata.get("fields")
	if not isinstance(fields, list):
		return
	for field in fields:
		if not isinstance(field, dict) or field.get("read_only") is not False or field.get("permlevel") != 0:
			continue
		if field.get("read_only_depends_on") or field.get("fieldtype") not in SCALAR_TYPES:
			continue
		if isinstance(field.get("fieldname"), str):
			schema["properties"].setdefault(field["fieldname"], VALUE)

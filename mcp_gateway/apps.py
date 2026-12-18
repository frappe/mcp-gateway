from dataclasses import dataclass

from mcp_gateway.tools import (
	BUILDER_INSTRUCTIONS,
	BUILDER_TOOLS,
	CRM_INSTRUCTIONS,
	CRM_TOOLS,
	ERPNEXT_INSTRUCTIONS,
	ERPNEXT_TOOLS,
	HELPDESK_INSTRUCTIONS,
	HELPDESK_TOOLS,
	LMS_INSTRUCTIONS,
	LMS_TOOLS,
	Tool,
)


@dataclass(frozen=True)
class App:
	"""A Frappe app served at `/<slug>/mcp`, with its own scope and tools. `access` tells the person what
	`{client}` can do. `site_client_id` is the public OAuth client the app creates on every site, whose only redirect is this gateway."""

	slug: str
	name: str
	scope: str
	tools: tuple[Tool, ...] = ()
	instructions: str = ""
	logo_svg: str = ""
	access: str = ""
	central_product: str = ""
	site_client_id: str = "mcp-gateway"

	def tool(self, name: str) -> Tool | None:
		return next((tool for tool in self.tools if tool.name == name), None)


CRM_LOGO = (
	"<svg viewBox='0 0 300 300' xmlns='http://www.w3.org/2000/svg'><path d='M214.286 0H85.714C38.376 0 0 38.376 0 85.714v128.572"
	"C0 261.624 38.376 300 85.714 300h128.572C261.624 300 300 261.624 300 214.286V85.714C300 38.376 261.624 0 214.286 0Z'"
	" fill='#EF0BF5'/><path d='M64.214 90.301v21.561h150.125v28.352l-54.152 52.932v15.847l-20.482-.108v-15.739l-54.044-52.932"
	"H64.214v9.055l54.045 52.933v28.028l63.375.539v-28.567l54.152-52.933V90.301H64.214Z' fill='white'/></svg>"
)
CRM = App(
	slug="crm",
	name="Frappe CRM",
	scope="crm",
	tools=CRM_TOOLS,
	instructions=CRM_INSTRUCTIONS,
	logo_svg=CRM_LOGO,
	access=(
		"{client} can read CRM records and call logs, create and update leads, deals, organizations, contacts, notes, tasks and call logs, convert leads, and post comments as you. It can't delete records or see anything your role doesn't allow."
	),
	central_product="crm",
)
HELPDESK_LOGO = (
	"<svg viewBox='0 0 118 118' xmlns='http://www.w3.org/2000/svg'><path d='M93.9278 0H23.1013C10.3428 0 0 10.3428 "
	"0 23.1013V93.9278C0 106.686 10.3428 117.029 23.1013 117.029H93.9278C106.686 117.029 117.029 106.686 117.029 93"
	".9278V23.1013C117.029 10.3428 106.686 0 93.9278 0Z' fill='#7D42FB'/><path d='M95.9759 50.8753V27.8265L21 27.82"
	"65V38.3271H85.5278V48.3027C81.3275 49.5103 78.2824 53.3955 78.2824 57.9632C78.2824 62.531 81.3275 66.3637 85.5"
	"278 67.5713V77.5468H31.5006V50.1403H21V88.0474H96.0284V64.9986L89.7805 60.5359V55.3906L96.0284 50.9278L95.9759"
	" 50.8753Z' fill='#EDF7FF'/></svg>"
)
HELPDESK = App(
	slug="helpdesk",
	name="Frappe Helpdesk",
	scope="helpdesk",
	tools=HELPDESK_TOOLS,
	instructions=HELPDESK_INSTRUCTIONS,
	logo_svg=HELPDESK_LOGO,
	access=(
		"{client} can read Helpdesk records, edit contacts, customers and saved replies, create, update and assign tickets, email customers and add notes as you. It can't delete records or see anything your role doesn't allow."
	),
	central_product="helpdesk",
)

LMS_LOGO = (
	"<svg viewBox='0 0 80 79' xmlns='http://www.w3.org/2000/svg'><path d='M57.1285 0.580383H22.8514C10.2309 0.58038"
	"3 0 10.5649 0 22.8815V56.3332C0 68.6497 10.2309 78.6343 22.8514 78.6343H57.1285C69.749 78.6343 79.9799 68.6497"
	" 79.9799 56.3332V22.8815C79.9799 10.5649 69.749 0.580383 57.1285 0.580383Z' fill='#0E7159'/><path d='M62.8434 "
	"23.6906L60.7869 23.1052C53.6744 21.0702 45.9048 22.4641 39.992 26.8128C35.8502 23.7742 30.7943 22.1854 25.7099"
	" 22.2133H17.1406V27.8163H25.7099C29.6232 27.8163 33.508 29.015 36.6787 31.3845L39.992 33.8377L43.3056 31.3845C"
	"47.2475 28.4575 52.3032 27.2588 57.1306 28.0393V50.647C51.1035 49.9223 44.9051 51.4834 39.992 55.0795C35.8502 "
	"52.0688 30.8515 50.4798 25.7671 50.4798C24.7959 50.4798 23.8247 50.5355 22.8535 50.647V35.0642H17.1406V57.0588"
	"H62.8434V23.7185V23.6906Z' fill='white'/></svg>"
)
LMS = App(
	slug="lms",
	name="Frappe Learning",
	scope="lms",
	tools=LMS_TOOLS,
	instructions=LMS_INSTRUCTIONS,
	logo_svg=LMS_LOGO,
	access=(
		"{client} can read learning records, manage courses, chapters, lessons, batches and enrollments as you. It can't delete records or see anything your role doesn't allow."
	),
	central_product="lms",
)
ERPNEXT_LOGO = (
	"<svg viewBox='0.62207 0 100 100' xmlns='http://www.w3.org/2000/svg'><path d='M72.0506 0H29.1935C13.4139 0 0.62"
	"207 12.7919 0.62207 28.5714V71.4286C0.62207 87.2081 13.4139 100 29.1935 100H72.0506C87.8302 100 100.622 87.208"
	"1 100.622 71.4286V28.5714C100.622 12.7919 87.8302 0 72.0506 0Z' fill='#0089FF'/><path fill-rule='evenodd' clip"
	"-rule='evenodd' d='M68.0067 32.945H66.3293H44.5235H33.6205V23.999H68.0067V32.945ZM44.5233 53.9122V66.2129H68.2"
	"861V75.1589H33.6204V44.9662H44.5233H66.3291V53.9122H44.5233Z' fill='white'/></svg>"
)
ERPNEXT = App(
	slug="erpnext",
	name="ERPNext",
	scope="erpnext",
	tools=ERPNEXT_TOOLS,
	instructions=ERPNEXT_INSTRUCTIONS,
	logo_svg=ERPNEXT_LOGO,
	access=(
		"{client} can read ERP records and stock, and create and edit sales, purchasing, payment and delivery drafts, leads, opportunities, projects, tasks and issues as you. It can't delete, submit or cancel documents, or see anything your role doesn't allow."
	),
	central_product="erpnext",
)
# Traced from builder_logo.png: Builder ships no SVG mark.
BUILDER_LOGO = (
	"<svg viewBox='0 0 176 176' xmlns='http://www.w3.org/2000/svg'><rect width='176' height='176' rx='40'"
	" fill='#0350AA'/><path fill='white' fill-rule='evenodd' d='M38.2 47L86.8 47L138 99.2L133.8 111L105.2"
	" 111.2L86.8 129L76 124.8L75.8 59.2L38.2 59ZM88 67.2L87.8 109L101 98.5L118.8 98.2ZM38.2 76L56.8 76L57"
	" 87.8L38.2 88Z'/></svg>"
)
BUILDER = App(
	slug="builder",
	name="Frappe Builder",
	scope="builder",
	tools=BUILDER_TOOLS,
	instructions=BUILDER_INSTRUCTIONS,
	logo_svg=BUILDER_LOGO,
	access=(
		"{client} can read website records, create pages, edit titles, drafts, live components and styles, take and restore snapshots, and publish pages as you. "
		"It can't delete records or see anything your role doesn't allow."
	),
	central_product="builder",
)
APPS = {app.slug: app for app in (CRM, HELPDESK, LMS, ERPNEXT, BUILDER)}

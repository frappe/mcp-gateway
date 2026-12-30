import secrets
from dataclasses import dataclass
from html import escape
from urllib.parse import quote

from starlette.responses import HTMLResponse

from mcp_gateway.apps import App

# frappe-ui tokens (tailwind/tokens.js cssVariables), light then dark.
TOKENS = """
:root{--surface-base:oklch(1 0 0);--surface-gray-2:oklch(0.964 0 0);--surface-gray-3:oklch(0.946 0 0);--surface-gray-9:oklch(0.341 0 0);--surface-gray-10:oklch(0.205 0 0);--outline-gray-3:oklch(0.83 0 0);--outline-gray-4:oklch(0.683 0 0);--ink-base:oklch(1 0 0);--ink-gray-4:oklch(0.683 0 0);--ink-gray-5:oklch(0.586 0 0);--ink-gray-6:oklch(0.439 0 0);--ink-gray-8:oklch(0.205 0 0);--ink-gray-9:oklch(0.168 0 0);--ink-red-4:oklch(0.556 0.198 26.552);color-scheme:light}
@media (prefers-color-scheme:dark){:root{--surface-base:oklch(0.205 0 0);--surface-gray-2:oklch(0.281 0 0);--surface-gray-3:oklch(0.341 0 0);--surface-gray-9:oklch(0.885 0 0);--surface-gray-10:oklch(0.979 0 0);--outline-gray-3:oklch(0.379 0 0);--outline-gray-4:oklch(0.457 0 0);--ink-base:oklch(0.205 0 0);--ink-gray-4:oklch(0.58 0 0);--ink-gray-5:oklch(0.58 0 0);--ink-gray-6:oklch(0.683 0 0);--ink-gray-8:oklch(0.885 0 0);--ink-gray-9:oklch(0.979 0 0);--ink-red-4:oklch(0.639 0.196 24.565);color-scheme:dark}}
"""
STYLE = """
*{box-sizing:border-box}
body{margin:0;background:var(--surface-base);color:var(--ink-gray-8);font:14px/1.5 Inter,InterVariable,system-ui,-apple-system,sans-serif;-webkit-font-smoothing:antialiased}
.page{position:relative;min-height:100vh;overflow:hidden;display:flex;justify-content:center;padding:14vh 16px 40px;--x:50%;--y:0px}
.backdrop{position:absolute;inset:0;width:100%;height:100%;color:var(--outline-gray-3);pointer-events:none}
.inner{position:relative;width:100%;max-width:360px}
.marks{position:relative;display:flex;align-items:center;width:fit-content}
.marks::after{content:'';position:absolute;left:33px;top:50%;width:12px;height:12px;margin:-6px 0 0 -6px;border-radius:50%;border:1.5px solid var(--outline-gray-4);opacity:0;pointer-events:none}
.mark{width:36px;height:36px;border-radius:28%;overflow:hidden;display:grid;place-items:center}
.mark svg{display:block;width:100%;height:100%}
.client{background:var(--surface-gray-2);color:var(--ink-gray-8);font-weight:600}
.client svg{width:55%;height:55%}
.app{margin-inline-start:-6px;box-shadow:0 0 0 3px var(--surface-base)}
h1{font-size:20px;line-height:1.3;font-weight:600;letter-spacing:-0.01em;text-wrap:balance;color:var(--ink-gray-9);margin:24px 0 6px}
.lead{color:var(--ink-gray-6);text-wrap:pretty;margin:0}
.link:focus-visible,.solid:focus-visible,.subtle:focus-visible,.site summary:focus-visible{outline:2px solid var(--outline-gray-4);outline-offset:1px}
.solid{--c:var(--ink-base);width:100%;height:36px;margin-top:24px;border:0;border-radius:8px;background:var(--surface-gray-10);color:var(--ink-base);font:inherit;font-weight:500;cursor:pointer;display:flex;align-items:center;justify-content:center;gap:8px;transition:background-color .15s,scale .1s}
.solid:active{scale:.96}
.solid:disabled{cursor:default}
.site{margin-top:16px}
.site summary{width:fit-content;margin:0 auto;color:var(--ink-gray-6);list-style:none;cursor:pointer;border-radius:4px;transition:color .15s}
.site summary::-webkit-details-marker{display:none}
.site[open] summary{display:none}
.site label{display:block;margin-bottom:6px;font-size:13px;color:var(--ink-gray-6)}
.row{display:flex;gap:8px}
.row input{flex:1;min-width:0;height:36px;padding:0 10px;border:1px solid var(--outline-gray-3);border-radius:8px;background:var(--surface-base);color:var(--ink-gray-8);font:inherit;transition:border-color .15s}
.row input::placeholder{color:var(--ink-gray-4)}
.row input:focus{outline:0;border-color:var(--outline-gray-4);box-shadow:0 0 0 2px var(--surface-gray-3)}
.subtle{--c:var(--ink-gray-8);height:36px;padding:0 14px;border:0;border-radius:8px;background:var(--surface-gray-2);color:var(--ink-gray-8);font:inherit;font-weight:500;cursor:pointer;display:flex;align-items:center;gap:8px;transition:background-color .15s,scale .1s}
.subtle:active{scale:.96}
.subtle:disabled{cursor:default}
.error{margin:6px 0 0;font-size:13px;color:var(--ink-red-4)}
.access{color:var(--ink-gray-6);text-wrap:pretty;margin:32px 0 0}
.fine{font-size:12px;color:var(--ink-gray-5);margin:32px 0 0}
.fine b{font-weight:500;color:var(--ink-gray-6)}
.fine form{display:inline}
.link{margin-inline-start:4px;padding:0;border:0;background:none;font:inherit;color:var(--ink-gray-6);text-decoration:underline;text-underline-offset:2px;cursor:pointer}
.fine a{color:var(--ink-gray-6);margin-inline-start:8px}
.spin{display:none;width:14px;height:14px;border-radius:50%;border:2px solid currentColor;border-right-color:transparent;animation:spin .7s linear infinite}
.busy .spin{display:block}
.lit-dots{color:var(--ink-gray-5);opacity:0;transition:opacity .4s;-webkit-mask-image:radial-gradient(150px circle at var(--x) var(--y),#000,transparent 75%);mask-image:radial-gradient(150px circle at var(--x) var(--y),#000,transparent 75%)}
.page.lit .lit-dots{opacity:1}
.progress{position:fixed;inset:0 0 auto;height:2px;overflow:hidden;opacity:0;transition:opacity .2s;pointer-events:none}
.progress::before{content:'';position:absolute;inset:0;width:40%;border-radius:2px;background:var(--ink-gray-8)}
.connecting .progress{opacity:1}
.busy .label{background:linear-gradient(90deg,var(--c) 35%,color-mix(in oklch,var(--c) 35%,transparent) 50%,var(--c) 65%) 0 0/200% 100%;-webkit-background-clip:text;background-clip:text;color:transparent}
@media (hover:hover){.solid:hover{background:var(--surface-gray-9)}.subtle:hover{background:var(--surface-gray-3)}.site summary:hover{color:var(--ink-gray-9)}.link:hover,.fine a:hover{color:var(--ink-gray-9)}}
@media (prefers-reduced-motion:no-preference){
.client{animation:from-left .7s cubic-bezier(.2,1.3,.4,1) both}
.app{animation:from-right .7s cubic-bezier(.2,1.3,.4,1) .05s both}
.marks::after{animation:ring .9s ease-out .55s}
.connecting .marks::after{animation:ring 1.4s ease-out infinite}
.rise{animation:rise .5s cubic-bezier(.2,.8,.2,1) .2s both}
.connecting .progress::before{animation:slide 1.1s cubic-bezier(.4,0,.2,1) infinite}
.busy .label{animation:shimmer 1.2s linear infinite}
.site[open] form{animation:rise .2s ease-out both}}
@keyframes from-left{from{opacity:0;translate:-14px 0}}
@keyframes from-right{from{opacity:0;translate:14px 0}}
@keyframes ring{from{opacity:.8;scale:1}to{opacity:0;scale:4}}
@keyframes rise{from{opacity:0;translate:0 6px}}
@keyframes slide{from{translate:-100% 0}to{translate:250% 0}}
@keyframes shimmer{to{background-position:-200% 0}}
@keyframes spin{to{rotate:360deg}}
"""
SCRIPT = """
const page=document.querySelector('.page');
const site=document.querySelector('.site');
if(site)site.addEventListener('toggle',()=>{if(site.open)site.querySelector('#site').focus();});
document.querySelectorAll('form').forEach(form=>form.addEventListener('submit',e=>{const b=e.submitter;if(b&&b.value!=='cancel'){b.classList.add('busy');page.classList.add('connecting');const l=b.querySelector('.label');if(l)l.textContent='Connecting';}setTimeout(()=>document.querySelectorAll('button').forEach(x=>x.disabled=true),0);}));
if(matchMedia('(hover:hover) and (prefers-reduced-motion:no-preference)').matches){let f=0;addEventListener('pointermove',e=>{if(f)return;f=requestAnimationFrame(()=>{f=0;page.style.setProperty('--x',e.pageX+'px');page.style.setProperty('--y',e.pageY+'px');page.classList.add('lit');});});document.documentElement.addEventListener('pointerleave',()=>page.classList.remove('lit'));}
"""
# The faint dot field behind the page, fading out from the top.
BACKDROP = (
	"<svg class='backdrop' aria-hidden='true'><defs>"
	"<pattern id='dots' width='18' height='18' patternUnits='userSpaceOnUse'><circle cx='1' cy='1' r='1' fill='currentColor'/></pattern>"
	"<radialGradient id='fade' cx='50%' cy='0%' r='70%'><stop offset='0%' stop-color='white'/>"
	"<stop offset='100%' stop-color='white' stop-opacity='0'/></radialGradient>"
	"<mask id='fademask'><rect width='100%' height='100%' fill='url(#fade)'/></mask></defs>"
	"<rect width='100%' height='100%' fill='url(#dots)' mask='url(#fademask)'/></svg>"
	"<svg class='backdrop lit-dots' aria-hidden='true'><rect width='100%' height='100%' fill='url(#dots)'/></svg>"
)
CLAUDE_LOGO = (
	"<svg viewBox='0 0 24 24' xmlns='http://www.w3.org/2000/svg'><path d='M4.709 15.955l4.72-2.647.08-.23"
	"-.08-.128H9.2l-.79-.048-2.698-.073-2.339-.097-2.266-.122-.571-.121L0 11.784l.055-.352.48-.321.686.06"
	" 1.52.103 2.278.158 1.652.097 2.449.255h.389l.055-.157-.134-.098-.103-.097-2.358-1.596-2.552-1.688-1"
	".336-.972-.724-.491-.364-.462-.158-1.008.656-.722.881.06.225.061.893.686 1.908 1.476 2.491 1.833.365"
	".304.145-.103.019-.073-.164-.274-1.355-2.446-1.446-2.49-.644-1.032-.17-.619a2.97 2.97 0 01-.104-.729"
	"L6.283.134 6.696 0l.996.134.42.364.62 1.414 1.002 2.229 1.555 3.03.456.898.243.832.091.255h.158V9.01"
	"l.128-1.706.237-2.095.23-2.695.08-.76.376-.91.747-.492.584.28.48.685-.067.444-.286 1.851-.559 2.903-"
	".364 1.942h.212l.243-.242.985-1.306 1.652-2.064.73-.82.85-.904.547-.431h1.033l.76 1.129-.34 1.166-1."
	"064 1.347-.881 1.142-1.264 1.7-.79 1.36.073.11.188-.02 2.856-.606 1.543-.28 1.841-.315.833.388.091.3"
	"95-.328.807-1.969.486-2.309.462-3.439.813-.042.03.049.061 1.549.146.662.036h1.622l3.02.225.79.522.47"
	"4.638-.079.485-1.215.62-1.64-.389-3.829-.91-1.312-.329h-.182v.11l1.093 1.068 2.006 1.81 2.509 2.33.1"
	"27.578-.322.455-.34-.049-2.205-1.657-.851-.747-1.926-1.62h-.128v.17l.444.649 2.345 3.521.122 1.08-.1"
	"7.353-.608.213-.668-.122-1.374-1.925-1.415-2.167-1.143-1.943-.14.08-.674 7.254-.316.37-.729.28-.607-"
	".461-.322-.747.322-1.476.389-1.924.315-1.53.286-1.9.17-.632-.012-.042-.14.018-1.434 1.967-2.18 2.945"
	"-1.726 1.845-.414.164-.717-.37.067-.662.401-.589 2.388-3.036 1.44-1.882.93-1.086-.006-.158h-.055L4.1"
	"32 18.56l-1.13.146-.487-.456.061-.746.231-.243 1.908-1.312-.006.006z' fill='#D97757'/></svg>"
)
CHATGPT_LOGO = (
	"<svg viewBox='0 0 24 24' xmlns='http://www.w3.org/2000/svg'><path fill='currentColor' fill-rule='eve"
	"nodd' d='M9.205 8.658v-2.26c0-.19.072-.333.238-.428l4.543-2.616c.619-.357 1.356-.523 2.117-.523 2.85"
	"4 0 4.662 2.212 4.662 4.566 0 .167 0 .357-.024.547l-4.71-2.759a.797.797 0 00-.856 0l-5.97 3.473zm10."
	"609 8.8V12.06c0-.333-.143-.57-.429-.737l-5.97-3.473 1.95-1.118a.433.433 0 01.476 0l4.543 2.617c1.309"
	".76 2.189 2.378 2.189 3.948 0 1.808-1.07 3.473-2.76 4.163zM7.802 12.703l-1.95-1.142c-.167-.095-.239-"
	".238-.239-.428V5.899c0-2.545 1.95-4.472 4.591-4.472 1 0 1.927.333 2.712.928L8.23 5.067c-.285.166-.42"
	"8.404-.428.737v6.898zM12 15.128l-2.795-1.57v-3.33L12 8.658l2.795 1.57v3.33L12 15.128zm1.796 7.23c-1 "
	"0-1.927-.332-2.712-.927l4.686-2.712c.285-.166.428-.404.428-.737v-6.898l1.974 1.142c.167.095.238.238."
	"238.428v5.233c0 2.545-1.974 4.472-4.614 4.472zm-5.637-5.303l-4.544-2.617c-1.308-.761-2.188-2.378-2.1"
	"88-3.948A4.482 4.482 0 014.21 6.327v5.423c0 .333.143.571.428.738l5.947 3.449-1.95 1.118a.432.432 0 0"
	"1-.476 0zm-.262 3.9c-2.688 0-4.662-2.021-4.662-4.519 0-.19.024-.38.047-.57l4.686 2.71c.286.167.571.1"
	"67.856 0l5.97-3.448v2.26c0 .19-.07.333-.237.428l-4.543 2.616c-.619.357-1.356.523-2.117.523zm5.899 2."
	"83a5.947 5.947 0 005.827-4.756C22.287 18.339 24 15.84 24 13.296c0-1.665-.713-3.282-1.998-4.448.119-."
	"5.19-.999.19-1.498 0-3.401-2.759-5.947-5.946-5.947-.642 0-1.26.095-1.88.31A5.962 5.962 0 0010.205 0a"
	"5.947 5.947 0 00-5.827 4.757C1.713 5.447 0 7.945 0 10.49c0 1.666.713 3.283 1.998 4.448-.119.5-.19 1-"
	".19 1.499 0 3.401 2.759 5.946 5.946 5.946.642 0 1.26-.095 1.88-.309a5.96 5.96 0 004.162 1.713z'/></s"
	"vg>"
)
# Marks for AI apps, chosen by the verified redirect host, never by the name a client registers.
CLIENT_LOGOS = {"claude.ai": CLAUDE_LOGO, "claude.com": CLAUDE_LOGO, "chatgpt.com": CHATGPT_LOGO}


@dataclass(frozen=True)
class Consent:
	"""What the consent page shows."""

	app: App
	client_name: str
	redirect_host: str
	token: str
	loopback: bool
	terms_url: str | None = None
	privacy_url: str | None = None
	site: str = ""
	error: str = ""


def page(title: str, body: str, status: int = 200, app: App | None = None) -> HTMLResponse:
	nonce = secrets.token_urlsafe(16)
	csp = f"default-src 'none'; img-src data:; style-src 'unsafe-inline'; script-src 'nonce-{nonce}'; frame-ancestors 'none'; base-uri 'none'"
	icon = f"<link rel='icon' type='image/svg+xml' href='{icon_url(app)}'>" if app and app.logo_svg else ""
	headers = {"Content-Security-Policy": csp, "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer"}
	html = (
		"<!doctype html><html lang='en'><head><meta charset='utf-8'>"
		"<meta name='viewport' content='width=device-width,initial-scale=1'>"
		f"<title>{escape(title)}</title>{icon}<style>{TOKENS}{STYLE}</style></head>"
		f"<body><div class='page'>{BACKDROP}<div class='progress'></div><main class='inner'>{body}</main></div>"
		f"<script nonce='{nonce}'>{SCRIPT}</script></body></html>"
	)
	return HTMLResponse(html, status_code=status, headers=headers | {"Cache-Control": "no-store"})


def icon_url(app: App) -> str:
	return "data:image/svg+xml," + quote(app.logo_svg, safe="")


def error_page(message: str, status: int = 400, app: App | None = None) -> HTMLResponse:
	mark = (
		f"<div class='marks' aria-hidden='true'><span class='mark'>{app.logo_svg}</span></div>" if app else ""
	)
	body = f"""{mark}<h1>Can't connect</h1><p class='lead'>{escape(message)}</p>
<div class='fine'>Close this tab and connect again from your AI app.</div>"""
	return page("Can't connect", body, status, app)


def consent_page(consent: Consent) -> HTMLResponse:
	"""Asks the person to allow the AI app, then sends them to Frappe Cloud to pick their site, or to the site they type."""
	app, client = escape(consent.app.name), escape(consent.client_name)
	lead = f"Sign in to Frappe Cloud and pick your {app} site."
	body = f"""{marks(consent)}<div class='rise'>
<h1>{client} wants access to {app}</h1>
<p class='lead'>{lead}</p>
{sign_in(consent)}
{site_form(consent)}
<p class='access'>{escape(consent.app.access.format(client=consent.client_name))}</p>
{footer(consent)}</div>"""
	return page(f"Connect {consent.client_name}", body, 400 if consent.error else 200, consent.app)


def marks(consent: Consent) -> str:
	logo = CLIENT_LOGOS.get(consent.redirect_host) or escape(consent.client_name[:1].upper() or "A")
	return f"""<div class='marks' aria-hidden='true'><span class='mark client'>{logo}</span>
<span class='mark app'>{consent.app.logo_svg}</span></div>"""


def token_field(consent: Consent) -> str:
	return f"<input type='hidden' name='consent' value='{escape(consent.token)}'>"


def sign_in(consent: Consent) -> str:
	return f"""<form method='post' action='/authorize'>{token_field(consent)}
<button class='solid' name='action' value='frappe_cloud'><span class='spin'></span><span class='label'>Continue with Frappe Cloud</span></button></form>"""


def site_form(consent: Consent) -> str:
	error = (
		f"<p class='error' id='site-error' role='alert'>{escape(consent.error)}</p>" if consent.error else ""
	)
	invalid = " aria-invalid='true' aria-describedby='site-error' autofocus" if consent.error else ""
	return f"""<details class='site'{" open" if consent.error else ""}><summary>Enter your site address</summary>
<form method='post' action='/authorize'>{token_field(consent)}
<label for='site'>Site address</label>
<div class='row'><input id='site' name='site' value='{escape(consent.site)}' placeholder='yourcompany.frappe.cloud' required maxlength='500' inputmode='url' autocomplete='off' autocapitalize='none' spellcheck='false'{invalid}>
<button class='subtle' name='action' value='site'><span class='spin'></span><span class='label'>Connect</span></button></div>{error}</form></details>"""


def footer(consent: Consent) -> str:
	links = "".join(
		f"<a href='{escape(url)}' target='_blank' rel='noopener'>{label}</a>"
		for label, url in (("Terms", consent.terms_url), ("Privacy", consent.privacy_url))
		if url
	)
	warning = (
		" A program on this computer will receive access. Its name is unverified." if consent.loopback else ""
	)
	return f"""<div class='fine'>Access goes to <b>{escape(consent.redirect_host)}</b>.{warning}
<form method='post' action='/authorize'>{token_field(consent)}<button class='link' name='action' value='cancel'>Cancel</button></form>{links}</div>"""

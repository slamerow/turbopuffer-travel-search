# FRICTION.md: Composio itinerary agent

Running log, written as things happen (Dec 14, 2026). Composio Python SDK 0.36.0, model
`anthropic/claude-haiku-5.5` via OpenRouter. (The project's original FRICTION.md covers turbopuffer.)

## Docs and SDK

- **Two ways to run tools, and the docs push the one I didn't want.** The docs call
  "sessions" (`composio.create(user_id)`) the recommended path. Direct execution
  (`composio.tools.get()` / `composio.tools.execute()`) is described as "legacy, still supported".
  Sessions give the AI Composio's *meta-tools* (search tools, manage connections, run tools),
  which is the opposite of "give the agent only the two tools it needs". I used direct execution
  so the AI sees exactly two Google Docs tools and the app decides when anything runs. A sales
  conversation should be ready for "why not sessions?"
- **Docs pages summarise; the SDK source is the truth.** Several reference pages had no method
  signatures (e.g. `tools.execute`, `connected_accounts.link`). I installed the SDK and read the
  code to confirm arguments. The source has good docstrings, but a non-engineer wouldn't go there.
- **A key method is being retired.** `connected_accounts.initiate()` (in many examples online)
  is deprecated for Composio-managed Google sign-in; the replacement is
  `connected_accounts.link()`. Old blog posts and AI assistants will suggest the retired one.
- **Version pinning is required to run a tool directly.** `tools.execute` refuses to run
  "latest" unless you pass a version or set `dangerously_skip_version_check`. Good for
  enterprises (no surprise changes), one more thing to learn. I pass the exact version the AI
  was shown (`20261214_00`).
- **Good surprise: no automatic retries on writes.** The SDK deliberately turns off retries for
  tool execution, with a code comment saying a retry after a timeout could duplicate the side
  effect. That's the same duplicate-document risk this demo guards against.
- **Good surprise: Composio's own "auto-run" helper would have bypassed approval.**
  `provider.handle_tool_calls()` runs every tool the AI asks for, immediately. Convenient, but
  for human-in-the-loop you have to skip it and call `tools.execute` yourself after approval.
  Worth knowing that the easy path has no approval step.

## Setup

- **Composio API key copy-paste.** The first paste lost the leading `a` of `ak_…`, and Composio
  answered "401 Invalid API key". Clear error, quick fix (about 5 minutes).
- **Composio suggests installing a "Composio skill"** (an add-on for AI coding assistants) during
  onboarding. Not needed for this build, but it's a decision point for a non-engineer.

- **My bug, from guessing a field name (about 10 minutes).** I assumed auth configs have an
  `is_disabled` flag like connected accounts do; they have `status: ENABLED/DISABLED` instead.
  The app crashed on first launch. Same concept, two different shapes in the same SDK, and the
  reason "read the SDK, don't assume" matters.
- **Deprecation warning while setting the allow-list.** `auth_configs.update(..., tool_access_config=...)`
  printed a deprecation warning but still worked. The docs didn't say what replaces it.

- **Google sign-in for User A took seconds** once the demo account was verified and logged in.
  Composio's managed Google app showed no "unverified app" warning. Google added `openid` to
  the three requested scopes (it comes with sharing the email address).

- **User B's Google sign-in was also quick** (seconds). Same consent screen, no warnings.
- **Adding User B needed no code change**, only a second user ID. Each doc landed in the right
  account, checked by asking Google Drive (read-only) for each account's docs created today.

## Disconnect test (User B)

- **Deleting a connection in Composio is a hard delete.** Afterwards, looking up B's old
  connection ID returned "404 Connected account not found". User A's connection was untouched,
  and a new approved test doc for User A worked straight after.
- **Google still listed Composio on User B's account afterwards** (myaccount.google.com/connections).
  Deleting in Composio removes Composio's record, but the person's grant to Composio on Google's
  side stays until they (or the app) revoke it. The SDK has a `revoke()` method, but it's marked
  deprecated, and the toolkit says Google revocation is supported, so which call to use is unclear.
  For enterprise offboarding, "disconnect" and "revoke" should be one documented step.
- **The Google screen says "Composio", not my app's name.** With Composio's managed app, end
  users grant access to Composio. A real product would want its own branded Google app (which
  brings back Google Cloud setup and verification), so who users think they're trusting matters.

## Permissions (what an enterprise security team would ask about)

- **Composio's managed Google app asks for full Google Drive by default.** The default scopes are
  `drive` (every file in the user's Drive), `documents` (every Google Doc) and `userinfo.email`.
  The two tools this agent uses list `documents` OR `drive` OR `drive.file` as enough.
  `drive.file` (only files this app created) is the narrowest, but Composio's managed app doesn't
  offer it: you'd need to register your own Google OAuth app, which brings Google Cloud setup
  and Google's "unverified app" warning.
- **Tools vs. permissions are separate layers.** The AI can only *request* the two tools it's
  shown. But the Google token Composio holds can do whatever its scopes allow. So "the agent only
  has 2 tools" is not the same as "the access is limited to 2 actions".
- **Composio can enforce a tool allow-list on its side.** Auth configs have
  `tool_access_config.tools_available_for_execution`. I set it to the two tools, so Composio
  itself refuses anything else for these connections: a second lock behind the app's own check.
- **Decision (Eli): keep Composio's default scopes, including full Drive.** Reason: the demo uses
  throwaway Google accounts. The gap stays documented: this app holds access to every file in
  each connected Drive while only ever creating and writing one doc. A real product should
  narrow it (Docs + email via Composio's managed app, or `drive.file` via its own Google app).
- **The Composio API key can see connection records that include Google token fields.** Listing
  connected accounts with the project API key returns a record whose field names include
  `access_token`, `refresh_token` and `id_token` (I only printed the names, not the values, so I
  haven't checked whether Composio masks them). Either way, the Composio project API key is
  effectively a master key for every customer's connections and must be guarded like one.
  Question for Composio: are token values masked by default, and can that be enforced?

## Round 2: Google Calendar and the merged app

- **Two defaults in Composio's create-event tool surprised me.** `create_meeting_room` defaults
  to true (every event gets a Google Meet link) and `exclude_organizer` defaults to false (the
  organizer is added as a guest, so Google shows "Going?" on your own event). Both are now fixed
  by the app, not left to the AI. The tool's own description also says `send_updates` defaults
  to "all", which emails every attendee. Worth reading every default before letting an agent
  loose on a write tool.
- **Timed events need a real time zone.** Without one, or with a UTC offset, the tool quietly
  falls back to UTC. The app now checks the time zone name before approval.
- **The AI named the doc before writing it.** The title said "8 days" and the content had 11,
  because the title is set when the doc is created (step 1) and can't change. The app now
  compares the two before you see the write request and sends mismatches back to the AI.
- **Reading the doc back worked through Composio's proxy** (Drive export as Markdown) with the
  existing Docs connection, no extra tool for the AI. Google's Markdown differs from what we
  wrote (bold headings, `*` bullets, backslash escapes), so the app normalizes it.
- **Calendar permission gap.** Tools need `calendar.events` at most; Composio's managed app only
  offers full `calendar` + `calendar.events`, not `calendar.app.created`.
- **SDK:** `auth_configs.update(..., tool_access_config=...)` prints a deprecation warning but
  still applies the allow-list.
- **AI reranking isn't repeatable.** Asking the AI judge for a top 20 instead of a top 10
  reshuffled the top. The app now asks once and "Show more" reveals more of the same list.
- **Laptop lid closed = Streamlit "Connection error".** The app keeps running; reload the tab.

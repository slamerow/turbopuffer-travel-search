# Itinerary agent: turbopuffer + OpenRouter + Composio

A learning demo for a Composio sales interview. You search your travel notes, tick some
activities, and an AI agent writes a Google Docs itinerary. The AI only *asks* for actions.
Composio carries them out in the active user's own Google account, and only after a human
approves each one. Two simulated users (A and B) each connect their own Google account.

Start it: double-click `Itinerary Agent.command` (it runs on http://localhost:8502).
Code: `itinerary/app.py` (screen), `itinerary/agent.py` (AI loop and approvals),
`itinerary/composio_layer.py` (everything that talks to Composio).

## What happens when you click "Build itinerary"

1. **The app collects your picks.** It takes only the ticked activities and only their title,
   city, country, category and the (already masked) note, plus your instructions. Nothing else
   from your 276 activities is sent.
2. **The app asks Composio for the tool definitions.** Composio returns the descriptions of
   exactly two Google Docs actions ("create a doc" and "write Markdown into a doc"), in the
   standard format AI models understand.
3. **The app sends the picks, rules and tool definitions to the AI model via OpenRouter.**
   OpenRouter is a switchboard: one key, many AI models. The rules forbid inventing hours,
   prices, distances or details that aren't in your notes.
4. **The model answers with a request, not an action:** "please run CREATE_DOCUMENT with
   title X". The app parks it and shows it to you.
5. **You approve.** Only then does the app ask Composio to run it, for the active user, using
   that user's Google connection. Composio looks up the user's stored Google access, calls
   Google, and returns the result, including the new document's ID.
6. **The app gives that result back to the model.** The model's next request is "write this
   Markdown into document <that ID>". The activity panel shows whether the ID matches. You
   approve again, and Composio writes the content.
7. **The model says it's done.** The app also asks Google (read-only) who owns the new doc, as
   an independent check that it landed in the right account.

## Who does what

| | Handles |
|---|---|
| **Composio** | Google sign-in screens and the OAuth app (the "Composio" app Google shows); storing and refreshing each user's Google tokens; filing connections under each user ID; tool definitions for Google Docs; actually calling Google's APIs; a server-side allow-list so only the two tools can run |
| **OpenRouter** | Access to the AI model (Claude Haiku 5.5) with one key; passing tool definitions to the model and returning its tool requests |
| **The AI model** | Planning days, writing notes from your data, choosing which tool to request and with which inputs, carrying the document ID from step 1 to step 2 |
| **My code (what you still build)** | The screen; the user dropdown and the user IDs; choosing which user's connection runs each action (never the AI); the approval step; duplicate protection; deciding which tools the AI sees; trimming data before it goes to the AI; the activity log; error messages; the ownership check |

## How the Google permission works

- Composio's managed Google app asks each user, on Google's own screen, for: **see, edit,
  create and delete all Google Drive files** (`drive`), **all Google Docs** (`documents`), and
  **the email address** (`userinfo.email`, plus `openid`, which Google adds).
- The user agrees once. Google gives Composio a token; the app never sees it. Composio
  stores it under that user's connection ID and refreshes it when it expires.
- **Tools vs. permissions are different things.** The AI sees 2 tools. The token can do
  anything the permissions allow, which includes every file in the Drive. That's the gap:
  far more access than "create one doc" needs. Eli chose to keep the default because these are
  throwaway accounts. Narrower options: Docs + email via Composio's managed app (drops Drive),
  or `drive.file` (only files this app created) via your own registered Google app.
- Second lock: the Composio auth config only allows the two Google Docs tools to run, so
  Composio itself refuses anything else, even if the app had a bug.

## How A and B stay separate

- Each simulated user has a fixed app user ID: `itinerary-demo-user-a`, `itinerary-demo-user-b`.
  Composio files each Google connection under that ID.
- When a run starts, the app looks up *the active user's* connection and freezes its ID into
  the run. Every action in that run uses that connection. The AI's tool definitions have no
  field for user or account, and any extra fields the AI invents are dropped.
- Switching users clears pending requests, approvals, selections and cached status.
- Approve refuses to run if the active user changed since the run began.

**What this is not:** the dropdown is not a login. Anyone using this laptop can pick either
user, and both share one Composio API key. It demonstrates *routing actions to the right
connection*, not authentication or tenant isolation.

## What Composio abstracts away for many users, and what stays yours

Composio handles: registering and running the Google OAuth app, the sign-in redirect, token
storage, encryption and refresh, one record per user connection, status (active, expired,
revoked), and the API calls themselves. Adding user B was no new code, only a second ID.

Still yours: real user login, mapping your users to Composio user IDs, deciding which tools
each customer may use, approval UX, audit logs on your side, rate limits and cost control,
data minimisation before the AI, protecting the Composio API key (it can act for every
connected user), and offboarding (disconnect plus Google-side revocation).

## Removing Composio's access when you're done

For **each** account (demo account and burner):
1. Sign in to that account in a private window and go to
   https://myaccount.google.com/connections (Google Account → Security → "Your connections to
   third-party apps & services").
2. Click **Composio** → **Delete all connections you have with Composio** → **Confirm**.
3. In the Composio dashboard, **Connected Accounts**, delete any remaining connection.

The disconnect test showed why both steps matter: deleting a connection in Composio did not
remove Composio from the Google account's list.

## Branch

All of this lives on the git branch `composio-itinerary`. The original search app (`app.py`,
`Travel Search.command`) is unchanged.

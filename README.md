# Instagram Comment to DM Automation

A small self-hosted tool that watches your Instagram posts. When someone comments a
keyword you chose, it replies to the comment in public and sends that person a private
DM with your link or text.

Built on the official Instagram Graph API only. No Selenium, no `instagrapi`, no
unofficial endpoints.

```
comment "send me the link"  ->  public reply under the comment
                            ->  DM to the commenter
                            ->  comment id stored so it never fires twice
```

## Contents

- [What it does](#what-it-does)
- [Stack](#stack)
- [Run it locally](#run-it-locally)
- [Environment variables](#environment-variables)
- [Project structure](#project-structure)
- [Facebook app setup, step by step](#facebook-app-setup-step-by-step)
- [Access tokens and how to refresh them](#access-tokens-and-how-to-refresh-them)
- [Webhook setup](#webhook-setup)
- [How to get a Post ID](#how-to-get-a-post-id)
- [The DM permission limitation](#the-dm-permission-limitation)
- [Deploy](#deploy)
- [HTTP API](#http-api)
- [Database](#database)
- [Testing offline, with a mocked Instagram](#testing-offline-with-a-mocked-instagram)
- [Security notes](#security-notes)
- [Troubleshooting](#troubleshooting)

## What it does

1. Facebook calls `POST /webhook/instagram` when somebody comments on your account.
2. The signature in `X-Hub-Signature-256` is checked against `FACEBOOK_APP_SECRET`.
   A bad or missing signature gets a 403 and nothing else happens.
3. The comment's media id is matched against the active campaigns. The comment text is
   matched against the campaign's keywords, case-insensitively and as a substring, so
   `link` also matches `Can I get the LiNk please?`.
4. On a match the comment id is written to `processed_comments` first. If that id is
   already there, the delivery is a duplicate and is dropped. That is what stops
   Facebook's retries from sending the DM twice.
5. Then it posts the public reply on the comment and sends the DM.
6. Failures are logged and the webhook still answers 200, so Facebook does not retry a
   request the app cannot fix.

The dashboard at `/dashboard` has two pages: **Settings** for the credentials and
**Campaigns** for the keyword rules. Screenshots of both are in `screenshots/`.

## Stack

| Part | Choice |
| --- | --- |
| Backend | Python, FastAPI, Uvicorn |
| Database | SQLite through SQLAlchemy 2 (`DATABASE_URL` can point at Postgres later) |
| Frontend | Jinja2 templates plus vanilla JS and CSS, no build step |
| HTTP client | httpx, with retry and backoff on rate limits |
| Deploy | Dockerfile, `railway.toml`, `/health` for health checks |

Requires Python 3.10 or newer. The Docker image uses 3.12.

## Run it locally

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env
# edit .env: app secret, verify token, and (optionally) the token + account id

uvicorn main:app --reload
```

Open <http://127.0.0.1:8000/dashboard>, paste the credentials on the Settings page and
create a campaign. `GET /health` answers `{"status":"ok"}`.

Without credentials the dashboard still runs, campaigns still save, and the post preview
returns a clear error instead of a thumbnail.

## Environment variables

| Variable | Required | What it is |
| --- | --- | --- |
| `FACEBOOK_APP_SECRET` | yes | App secret from the App Dashboard. Used to verify every webhook call. |
| `WEBHOOK_VERIFY_TOKEN` | yes | A random string you invent. It must match the verify token you type into the Facebook webhook form. |
| `INSTAGRAM_ACCESS_TOKEN` | yes* | Long-lived user access token. *Can also be saved from the Settings page, which takes precedence. |
| `INSTAGRAM_BUSINESS_ACCOUNT_ID` | yes* | The Instagram professional account id. Used as the DM sender. *Also settable in Settings. |
| `DATABASE_URL` | no | Defaults to `sqlite:///./app.db`. Use `sqlite:////app/data/app.db` on a host with a volume. |
| `INSTAGRAM_GRAPH_API_VERSION` | no | Defaults to `v21.0`. |
| `INSTAGRAM_GRAPH_API_BASE` | no | Full override of the Graph base URL. Only used by the offline test harness; leave empty in production. |
| `LOG_LEVEL` | no | `INFO` by default. |
| `APP_AUTH_PASSWORD` | no | Turns on the HTTP Basic gate for the whole app. Leave it unset and the app is open to anyone with the URL, which is only acceptable on your own machine. |
| `APP_AUTH_USERNAME` | no | Username for that gate. Defaults to `admin`. |

Generate a verify token with:

```bash
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

## Project structure

```
main.py              FastAPI app, /health, static mount, table creation
instagram.py         Graph API client: reply_to_comment, send_dm, get_post_details
models.py            Config, Campaign, ProcessedComment
database.py          engine, session, get_db dependency
routes/webhook.py    GET/POST /webhook/instagram, signature check, matching, dedup
routes/dashboard.py  the three dashboard pages
routes/api.py        REST API for settings and campaigns
static/              css/styles.css, js/app.js, settings.js, campaigns.js, campaign-form.js
templates/           base.html, settings.html, campaigns.html, campaign_form.html
scripts/             mock_graph_api.py and e2e_test.py (development only)
Dockerfile           python:3.12-slim, non-root user, healthcheck
railway.toml         Dockerfile build, healthcheck /health
.env.example         every variable with a comment
```

## Facebook app setup, step by step

You need: an Instagram **professional** account (Business or Creator), a Facebook
**page** connected to it, and a Meta developer account.

Meta renames products and permission screens from time to time. The names below were
current when this was written; if a label moved, look for the same thing under the new
name.

### 1. Convert the Instagram account to Business or Creator

Instagram app: **Settings and privacy > Account type and tools > Switch to professional
account**, then pick Business (or Creator). During the flow, connect it to the Facebook
page you want to use. Personal accounts cannot use the Graph API.

### 2. Create a Facebook developer app

1. Go to <https://developers.facebook.com/apps> and log in with the Facebook account that
   manages the page.
2. **Create app**.
3. Choose the use case that mentions managing your own business assets (for example
   "Manage everything on your Page" or "Other" then **Business** as the app type).
4. Give it a name, pick the business portfolio if asked, and create it.
5. In **App settings > Basic** you will find the **App ID** and **App secret**. Copy the
   app secret into `FACEBOOK_APP_SECRET`. Treat it like a password.

### 3. Add the Instagram API product

In the App Dashboard, open **Products** and add the **Instagram** product
("Instagram API with Facebook Login" if you are offered both variants, because this app
uses a Facebook page and a page token to reach Instagram).

If the product asks you to connect an account, connect the Facebook page that owns the
Instagram professional account.

### 4. Add the permissions

Still under the Instagram product, open **API setup with Facebook login** (or
**Permissions and features**) and add:

| Permission | Why |
| --- | --- |
| `instagram_basic` | read the post (thumbnail, caption, permalink) |
| `instagram_manage_comments` | read comment webhooks, post a public reply |
| `instagram_manage_messages` | send the DM |
| `pages_show_list` | list the pages you manage |
| `pages_read_engagement` | read the page's connected Instagram account |

`instagram_basic` and `instagram_manage_comments` work in **Standard Access** for accounts
that hold a role on the app. `instagram_manage_messages` needs Advanced Access, see
[the DM permission limitation](#the-dm-permission-limitation).

### 5. Generate a long-lived user access token

Quick way, for testing:

1. Open the **Graph API Explorer**: <https://developers.facebook.com/tools/explorer>.
2. Pick your app in the top right.
3. **Permissions**: add the five permissions above.
4. **Generate Access Token**, log in, and approve. This token is short lived, about one
   hour.
5. Exchange it for a long-lived token (60 days) with the call in
   [Access tokens and how to refresh them](#access-tokens-and-how-to-refresh-them).
6. Paste the long-lived token into the dashboard's Settings page, or into
   `INSTAGRAM_ACCESS_TOKEN` in `.env`.

Then read the Instagram account id:

```
GET /me/accounts?fields=name,instagram_business_account
```

The `instagram_business_account.id` value (a number starting with `1784...`) is your
`INSTAGRAM_BUSINESS_ACCOUNT_ID`. The page's own `id` is the page id the Settings page
asks for.

### 6. Configure the webhook

See [Webhook setup](#webhook-setup). In short: a public HTTPS URL ending in
`/webhook/instagram`, the same verify token as `WEBHOOK_VERIFY_TOKEN`, and the
**comments** field subscribed on the **Instagram** object.

### 7. Get the Post ID of the video you want to watch

See [How to get a Post ID](#how-to-get-a-post-id). Paste it into a campaign and the
dashboard will show the post's thumbnail and caption so you can confirm it is the right
one.

## Access tokens and how to refresh them

Facebook user access tokens come in two flavours:

| Kind | Lifetime | How you get it |
| --- | --- | --- |
| Short-lived user token | about 1 hour | Graph API Explorer login |
| Long-lived user token | about 60 days | exchange the short-lived one |

Exchange a short-lived token for a long-lived one (server side, never in a browser):

```bash
curl -s "https://graph.facebook.com/v21.0/oauth/access_token" \
  -d "grant_type=fb_exchange_token" \
  -d "client_id=YOUR_APP_ID" \
  -d "client_secret=YOUR_APP_SECRET" \
  -d "fb_exchange_token=YOUR_SHORT_LIVED_TOKEN"
```

The response contains `access_token` and `expires_in` (seconds, roughly 5,184,000).

**Refreshing.** A long-lived token can be extended by exchanging it again with the same
call, using it as `fb_exchange_token`. Run that before the 60 days are up and you get a
fresh 60-day token. Practically:

```bash
# every ~50 days, or whenever /debug_token says it is close to expiry
curl -s "https://graph.facebook.com/v21.0/oauth/access_token" \
  -d "grant_type=fb_exchange_token" \
  -d "client_id=YOUR_APP_ID" \
  -d "client_secret=YOUR_APP_SECRET" \
  -d "fb_exchange_token=YOUR_CURRENT_LONG_LIVED_TOKEN"
```

Check what is left:

```bash
curl -s "https://graph.facebook.com/v21.0/debug_token?input_token=YOUR_TOKEN&access_token=YOUR_TOKEN"
```

`expires_at: 0` means the token never expires (that happens for some app-scoped and
system user tokens). Otherwise `expires_at` is a Unix timestamp.

This app does not refresh tokens by itself: doing that unattended needs your app secret
stored on the server and a scheduler, and a silently rotating credential is worse than a
clear failure. When the token expires, Graph calls start failing with error code `190`,
the failure is logged, the webhook still returns 200, and you paste a new token into
Settings. A cron job or a Railway scheduled job running the curl above and updating the
token is a reasonable next step if you want it automatic.

The token is stored in the app database (`config` table) and never sent back to the
browser. The Settings page only ever shows a masked preview such as `EAAG0a...X2yZ`.

## Webhook setup

Facebook has to reach your app over the public internet with a valid HTTPS certificate,
so a laptop on `localhost` needs a tunnel for local development:

```bash
# either
ngrok http 8000
# or
cloudflared tunnel --url http://localhost:8000
```

Then, in the App Dashboard under **Instagram > Webhooks** (or **Webhooks** in the left
menu):

1. **Callback URL**: `https://your-domain.example/webhook/instagram`
2. **Verify token**: the exact string in `WEBHOOK_VERIFY_TOKEN`. Facebook calls
   `GET /webhook/instagram?hub.mode=subscribe&hub.verify_token=...&hub.challenge=...`
   and the app must echo `hub.challenge` back. A wrong token gets a 403.
3. Click **Verify and save**.
4. **Subscribe to fields**: tick **comments** on the **Instagram** object. If the
   comments field does not appear, the app is missing `instagram_manage_comments` or the
   Instagram account is not connected to the page.

After that, comment a keyword on the tracked post from a different account and watch the
app log. You should see the match, the reply call and the DM call.

Every POST is verified:

```
X-Hub-Signature-256: sha256=<hmac_sha256(app_secret, raw_request_body)>
```

The app recomputes that with `hmac.compare_digest` over the raw body. If
`FACEBOOK_APP_SECRET` is missing, every POST is rejected on purpose.

If you rotate the app secret, update `.env` in the same deploy, otherwise every webhook
call starts returning 403.

## How to get a Post ID

A "Post ID" here is the numeric media id of one Instagram post or reel, for example
`17912345678901234`. It is not the shortcode in the URL.

With the Graph API Explorer, using a token that has `instagram_basic`:

```
GET /{instagram-business-account-id}/media?fields=id,caption,media_type,permalink,timestamp&limit=25
```

or, for the account behind the token:

```
GET /me/media?fields=id,caption,media_type,permalink
```

Pick the item whose `permalink` matches the video you want (reels show up as
`media_type: VIDEO`), and copy its `id`. Paste that number into the campaign's Post ID
field and the dashboard fetches `GET /{post-id}?fields=thumbnail_url,caption,permalink`
to show you the post before you save.

If the preview says `Unsupported get request` or `Object does not exist` (error code
`100`), the id is wrong, the post was deleted, or the token belongs to a different
account.

## The DM permission limitation

This is the part that trips people up, so read it before you promise anyone a DM.

The Instagram Messaging API will not let a business open a conversation out of nowhere.
To send a DM to someone who commented:

1. **They must have messaged the business first**, or the message must fit an allowed
   message tag and window. A brand new comment does not open a messaging window by
   itself. In practice: ask people to send you a DM (your public reply can say so), or
   use the messaging window opened by an earlier conversation.
2. **The 24-hour window.** Outside 24 hours from the user's last message you need a
   message tag (`HUMAN_AGENT` gives 7 days for human replies) and Meta must have approved
   the use case.
3. **`instagram_manage_messages` needs Advanced Access.** Standard Access only works for
   people with a role on the app (admin, developer, tester), which is enough to test with
   your own second account.

To apply for Advanced Access:

1. Complete **Business verification** for the app's business portfolio.
2. Host a **privacy policy** URL and, if you collect data, a data deletion callback.
3. In **App Review > Permissions and features**, request **Advanced Access** for
   `instagram_manage_messages` and `instagram_manage_comments`.
4. Choose the messaging use case that matches you (for example "Manage messaging for my
   business"), and describe what you send: a reply to a keyword comment, with a link.
5. Upload a **screencast** showing the whole flow: comment, public reply, DM arriving,
   the Settings page, and the webhook subscription.
6. Submit and answer the reviewer's questions. Approval is a manual decision by Meta.

Until that is approved, expect the DM call to fail with error `10` ("permission") or
`100`/`551` ("user not available"). The app logs the exact Graph error, the public reply
still goes out, and the comment is not retried. Nothing is lost, and the log tells you
which limitation you hit.

Public comment replies do not have this restriction, which is why the reply and the DM are
sent independently.

## Deploy

### Docker

```bash
docker build -t ig-comment-dm .
docker run -p 8000:8000 \
  -e FACEBOOK_APP_SECRET=... \
  -e WEBHOOK_VERIFY_TOKEN=... \
  -e INSTAGRAM_ACCESS_TOKEN=... \
  -e INSTAGRAM_BUSINESS_ACCOUNT_ID=... \
  -e DATABASE_URL=sqlite:////app/data/app.db \
  -v "$PWD/data:/app/data" \
  ig-comment-dm
```

The image runs as a non-root user, exposes 8000, honours `$PORT`, and has a
`HEALTHCHECK` that calls `/health`.

### Railway

`railway.toml` builds the Dockerfile and health-checks `/health`.

1. Push the repo, create a Railway project from it.
2. Add the variables from `.env.example` in the **Variables** tab.
3. Add a **volume** mounted at `/app/data` and set
   `DATABASE_URL=sqlite:////app/data/app.db` (four slashes: absolute path).
   Without a volume the container filesystem is wiped on every deploy, and you lose the
   token saved in Settings and the processed comment ids.
4. **Settings > Networking > Generate domain**, then use
   `https://<that-domain>/webhook/instagram` as the webhook callback URL.

For more than one instance, move to Postgres: change `DATABASE_URL` to a Postgres URL and
install `psycopg[binary]`. The models are plain SQLAlchemy, no SQLite-specific types.

## HTTP API

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/health` | `{"status":"ok"}` for health checks |
| GET | `/webhook/instagram` | Facebook verification challenge |
| POST | `/webhook/instagram` | Comment events, signature required |
| GET | `/dashboard` | Settings page |
| GET | `/dashboard/campaigns` | Campaign list |
| GET | `/dashboard/campaigns/new` | Add campaign form |
| GET | `/dashboard/campaigns/{id}/edit` | Edit campaign form |
| GET | `/api/config` | Saved credentials, token masked |
| POST | `/api/config` | Save credentials (blank token keeps the saved one) |
| GET | `/api/campaigns` | List campaigns |
| POST | `/api/campaigns` | Create a campaign |
| GET | `/api/campaigns/{id}` | One campaign |
| PUT | `/api/campaigns/{id}` | Update a campaign |
| DELETE | `/api/campaigns/{id}` | Delete a campaign |
| POST | `/api/campaigns/{id}/toggle` | Flip active/paused |
| GET | `/api/posts/{post_id}/preview` | Thumbnail, caption, permalink from Instagram |

A campaign body looks like:

```json
{
  "post_id": "17912345678901234",
  "keywords": "link, price, السعر",
  "comment_reply": "Sent it to your DMs.",
  "dm_message": "Hey! Here is the guide you asked for: example.com/guide",
  "is_active": true
}
```

`keywords` is a comma separated string. Spaces around the commas are trimmed when it is
saved.

## Database

| Table | Columns |
| --- | --- |
| `config` | `id` (always 1), `access_token`, `page_id`, `instagram_business_account_id`, `updated_at` |
| `campaigns` | `id`, `post_id`, `keywords`, `comment_reply`, `dm_message`, `is_active`, `created_at`, `updated_at` |
| `processed_comments` | `id`, `comment_id` (unique), `campaign_id`, `processed_at` |

The unique index on `processed_comments.comment_id` is the dedup guarantee. The insert
happens before the reply and the DM, so two deliveries of the same event can never both
send.

## Testing offline, with a mocked Instagram

There are no real credentials in this repo, and none should be invented. `scripts/`
contains a small stand-in for the Graph API plus a test that drives the real app against
it.

```bash
.venv/bin/python scripts/e2e_test.py
```

It starts the mock on port 8099 and the app on port 8000 with a throwaway
`e2e_test.db`, then runs 29 checks, in order:

1. `GET /health` returns `{"status":"ok"}`
2. webhook challenge echoed for the right verify token
3. challenge refused with 403 for a wrong verify token
4. webhook POST refused with 403 on a bad `X-Hub-Signature-256`
5. webhook POST refused with 403 when the header is missing
6. campaign created, keyword list tidied
7. a paused campaign can be created
8. `get_post_details` preview returns the caption and thumbnail
9. a non-numeric Post ID is rejected with 400
10. a comment with no keyword does nothing at all
11. a matching comment produces one public reply and one DM
12. the reply carries the campaign's reply text
13. the DM goes to the commenter, from the right account, with the DM text
14. the access token is attached to the Graph call
15. a duplicate delivery of the same comment id is ignored
16. a different comment id on the same post fires again
17. a paused campaign does not fire
18. a comment written by the account itself is skipped
19. a rate-limited reply is retried with backoff (429, then error code 4, then success)
20. a signed but malformed body is acknowledged and ignored
21. credentials save without echoing the token
22. `GET /api/config` never returns the raw token
23. `/dashboard` (settings) renders
24. `/dashboard/campaigns` renders
25. `/dashboard/campaigns/new` renders
26. `/dashboard/campaigns/{id}/edit` renders with the saved values
27. the campaign list shows both posts, the keyword chips and the paused badge
28. processed comment ids are in the database
29. both campaigns are in the database

To point the app at the mock yourself:

```bash
INSTAGRAM_GRAPH_API_BASE=http://127.0.0.1:8099 uvicorn main:app
```

What has **not** been tested: calls to the real `graph.facebook.com`. That needs a real
app, a real page and an approved permission set. The request shapes follow the documented
Graph API (`POST /{comment-id}/replies`, `POST /{ig-user-id}/messages`,
`GET /{media-id}?fields=...`), but treat the first run against production as a test.

## Security notes

- **The app is behind one shared password.** Set `APP_AUTH_PASSWORD` (and optionally
  `APP_AUTH_USERNAME`, default `admin`) and every path, including `/dashboard`, `/api/*`
  and `/webhook/instagram`, answers `401` until the browser or client sends that HTTP
  Basic credential. Only `/health` stays open so a platform healthcheck keeps working.
  With the variable unset the app is wide open, so always set it on a public host.
- **The gate and Meta's webhook do not mix.** Meta's webhook configuration has no field
  for a username and password, and it will not put them in the callback URL, so a gated
  `/webhook/instagram` returns `401` to every real delivery and the verification step in
  the App Dashboard fails. Pick one: either leave `APP_AUTH_PASSWORD` unset and accept
  that the dashboard is public, or keep the gate and stop using Meta's callback on this
  deployment. The webhook is already protected on its own by the HMAC signature below.
- Every webhook POST is verified with HMAC-SHA256 over the raw body. No secret, no
  service.
- The verify token, the app secret and the access token live in `.env` or the database,
  never in the frontend. `GET /api/config` returns a masked preview only.
- httpx logging is turned down on purpose: its INFO lines include the request URL, which
  would put the token in the log file. The app's own client masks the token in every line
  it writes.
- The access token is stored in plain text in SQLite. That is fine for a single-tenant
  box you control; restrict the file's permissions, or pass the token through the
  environment instead of saving it in Settings.
- Serve the app behind HTTPS. Facebook will not accept a plain HTTP webhook URL, and the
  token travels in query strings.
- Nothing in this app posts to Instagram on a schedule. It only reacts to comments.

## Troubleshooting

| Symptom | Cause | Fix |
| --- | --- | --- |
| "Verify token" fails in the Facebook dialog | `WEBHOOK_VERIFY_TOKEN` does not match the string you typed | Make them identical, restart the app, retry |
| Every webhook POST returns 403 | `FACEBOOK_APP_SECRET` wrong or missing, or a proxy is rewriting the body | Fix the secret, check the proxy is not touching the payload |
| 403 with a correct secret | The app secret was rotated and `.env` was not updated | Update the secret and redeploy |
| Comments never arrive | The **comments** field is not subscribed on the **Instagram** object | Subscribe it, then comment again |
| `(#190) Error validating access token` | Token expired or was reset by a password change | Generate a new long-lived token, paste it in Settings |
| `(#10) Application does not have permission` | `instagram_manage_messages` still on Standard Access | Apply for Advanced Access, or test with a role-holding account |
| `(#100)` on the DM | Recipient has no open messaging window with the business | Ask them to message you first, or use an approved message tag |
| `(#4)` or `(#613) Application request limit reached` | Rate limited | The client retries with backoff; slow the comment volume if it persists |
| Preview says the post does not exist | Wrong Post ID, deleted post, or a token for another account | Re-read the id from `/me/media` |
| Campaign fires twice | Should not happen: the comment id is unique. If it does, check the database is not being reset on deploy (Railway without a volume) | Add a volume, or move to Postgres |
| Data disappears after a deploy | SQLite on an ephemeral filesystem | Mount a volume at `/app/data` and set `DATABASE_URL=sqlite:////app/data/app.db` |

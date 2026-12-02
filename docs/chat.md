# The chat box (Ask the data)

How the optional chat box works and how to turn it on. Back to the [README](../README.md).


An optional **Ask the data** button sits at the bottom right of every page. It opens a chat where a
visitor asks questions in plain language, such as "which three years had the most flood claims?" or
"what trends are there in San Benito?". An Azure OpenAI model answers by running read-only queries
against this project's own database, as many as it needs, and writes a plain-text answer.

- **Read-only.** The model has two tools: describe the database, and run one `SELECT`. Each query
  gets its own read-only connection that can do nothing but read, is stopped after 5 seconds, and
  returns at most 200 rows with long text and binary data cut short. It cannot change anything.
- **Honest about gaps.** Every number in an answer must come from a query it ran, and it names the
  tables, counties and years it used. When the data cannot answer a question (for example, how good a
  town's water system is) it says so and offers the related data that exists. It declines emergency
  questions ("is my house safe?") and points to NWS Brownsville and the county.
- **No web search, no charts.** Text only, from this project's data.
- **Limits.** Anyone can send 5 messages a day (counted per browser and, at 25 a day, per network
  address). Signing in with a UTRGV Microsoft account (`@utrgv.edu`) removes the limit, with a safety
  ceiling of 200 a day. Counts reset at midnight Valley time and live in their own small file,
  `data/generated/chat-usage.sqlite3`, as salted hashes: no messages and no email addresses are stored.
  A message the assistant could not answer (Azure down) is not counted. Each message runs at most 8 queries.
- **Conversations are not stored.** The transcript lives in the open page; reloading clears it.
- **It costs money.** Every answer uses the owner's Azure OpenAI quota, which is why the limits exist.

The chat box is **off** until its settings are present; without them the button is not shown and
`/api/v1/chat` answers 503, so the rest of the site is unaffected.

## Setting it up

Set these environment variables on the server (or in a local `.env` file, which is gitignored;
never put a key in a tracked file):

| Variable | What it is | Secret? |
| --- | --- | --- |
| `RGV_AZURE_OPENAI_ENDPOINT` | The Azure OpenAI resource's address, like `https://<name>.openai.azure.com` | no |
| `RGV_AZURE_OPENAI_DEPLOYMENT` | The name of the deployed chat model (for example a gpt-4o-mini deployment) | no |
| `RGV_AZURE_OPENAI_API_VERSION` | Optional; defaults to `2024-10-21` | no |
| `RGV_AZURE_OPENAI_API_KEY` | The resource's key | **yes** |
| `RGV_SESSION_SECRET` | Any random text of at least 32 characters; signs the chat cookies | **yes** |
| `RGV_PUBLIC_URL` | The site's public `https://` address (needed only for sign-in) | no |
| `RGV_MS_CLIENT_ID` | The Microsoft app registration's Application (client) ID | no |
| `RGV_MS_CLIENT_SECRET` | The registration's client secret value | **yes** |
| `RGV_MS_TENANT_ID` | UTRGV's tenant id (below) | no |

Chat turns on when the endpoint, deployment, key and session secret are set. Sign-in turns on when the rest are set too.
Secrets stay on the server: they are never sent to the browser, never logged and never shown in an error.

**If a question gets "The assistant is unavailable right now."** the page never says why (so nothing sensitive can leak),
but the terminal running the app does: look for a line starting `azure chat answered`, which gives Azure's status and
error code. The usual ones:

| In the log | Usually means |
| --- | --- |
| `404 DeploymentNotFound` | `RGV_AZURE_OPENAI_DEPLOYMENT` is not the deployment's *name* in your resource |
| `404 Resource not found` | the endpoint is wrong; it should be only `https://<name>.openai.azure.com` |
| `401 ...` | the key is wrong, or belongs to a different resource |
| `400 ... API version ...` | set `RGV_AZURE_OPENAI_API_VERSION`; reasoning models (the o-series, such as o4-mini) need a newer one, for example `2025-04-01-preview` |
| `429 ...` | Azure's own rate limit or quota for the deployment |
| `azure chat request failed: ConnectError` | the server cannot reach Azure (network or a wrong address) |

Reasoning models are supported: the client switches to `max_completion_tokens` and drops `temperature` on its own if
Azure refuses them.

**Microsoft sign-in, step by step** (done once in your own Azure account; nothing is changed in UTRGV's):

1. In the Azure portal open **Microsoft Entra ID**, then **App registrations**, then **New registration**.
2. Name it, and under **Supported account types** choose **Accounts in any organizational directory (Multitenant)**.
3. Under **Redirect URI** choose **Web** and enter `https://<your site>/auth/callback`. For trying it locally, add
   `http://127.0.0.1:8000/auth/callback` as a second redirect URI.
4. Open the new registration. Copy the **Application (client) ID** into `RGV_MS_CLIENT_ID`.
5. Open **Certificates & secrets**, then **New client secret**. Copy the secret's **Value** once, straight into the
   server's `RGV_MS_CLIENT_SECRET`.
6. UTRGV's tenant id is public: open `https://login.microsoftonline.com/utrgv.edu/v2.0/.well-known/openid-configuration`
   in a browser and copy the id that appears in the `issuer` address into `RGV_MS_TENANT_ID`.

The site asks only for the `openid`, `profile` and `email` permissions, and accepts a sign-in only when the account
belongs to UTRGV's tenant and ends in `@utrgv.edu`. **One thing to expect:** a university may require an
administrator to approve new apps; the first real sign-in shows whether UTRGV does. If it does, ask UTRGV IT to
approve the app, or use a different sign-in method (an emailed one-time code is not built).

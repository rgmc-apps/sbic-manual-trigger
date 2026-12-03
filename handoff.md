# Handoff

## Goal

Overarching project: reduce SBIC (Suncoast Brands International Corp.) PO→BC Sales Order
reliance on the manual trigger page by closing automation gaps. Two concrete asks drove
this session:

1. **Report BC Item Reference gaps.** For the 29 SKU codes sitting unresolved in the
   Buffer tab's "Items (SKU)" group (none matched by the existing `referenceType=Customer`
   Item Reference lookup), verify against BC's live Item Reference List (page 5735) which
   ones have zero entries at all vs. which exist only as `Bar Code` type, then produce a
   spreadsheet the user can hand off for BC data setup — **with the ordering customer's
   name included** on the "no reference at all" sheet (explicit follow-up ask).

2. **Close the manual-override loop on Reprocess Buffer.** User's exact request: *"add a
   function on the reprocess buffer that if the item is manually linked on an item on bc,
   add the customerskucode as a new entry (if not exists) on item reference, with
   reference type customer."* I.e.: whenever a human has manually linked a SKU override
   (Overrides tab) to a BC item, clicking "Reprocess Buffer" should also write that link
   permanently into BC's own Item Reference table (Customer type) if it isn't already
   there — so future POs for that SKU self-resolve without needing the override again.

## Current State

**Three repos touched, in three different states of done — nothing has been exercised
against live BC yet.**

### `sbic-manual-trigger-page` — committed AND pushed (verified: `HEAD` == `origin/master` == `ca09ffb`)
The user committed this themselves outside the conversation (commit `ca09ffb "added item
references changes"`, author `erar404`) — **recurring pattern, see Context & Gotchas**.
Diff matches exactly what this session wrote:
- `core/overrides_data.py` — new `_sync_sku_overrides_to_item_references(company)`.
- `routes/reprocess.py` — wired into `api_reprocess`.
(`handoff.md` was also included in that commit — this rewrite supersedes it.)

### `rgmc-bc-api` — committed LOCALLY only, **NOT pushed**
`git rev-parse HEAD origin/master` shows local `HEAD` = `b1b5a1d "added Item reference
list endpoints"`, but `origin/master` is still at `2e2c600` — **one commit ahead, unpushed**.
Diff matches this session's work:
- `src/models/bc_models/rgmc_item_reference_v2_models.py` (new) — `RgmcItemReferenceV2Create`/`Response`.
- `src/models/bc_models/__init__.py` — registers the new models.
- `src/routers/bc_routes/rgmc_item_reference_v2_routes.py` — new `POST ""` route using the
  existing generic `rgmc_v2_create_record("itemReferences", payload, company)` helper.
**No deploy mechanism found in this repo** — no `cloudbuild.yaml`, `deploy.sh`, or deploy
GitHub Action (`.github/workflows/` only has an unrelated `dev-item-comment.yml`). There
*is* a `Dockerfile` and `compose.yaml`. How this service actually gets redeployed to Cloud
Run is unknown to this session — ask the user or find its Cloud Build trigger before
assuming a `git push` alone makes the new endpoint live.

### `C:\RGMC\AL\RGMC_ERAR_AL` — **uncommitted, mixed staged/unstaged, not deployed**
`git status` shows a messy split:
- **Staged**: `app.json` (version bumped `1.0.9.7` → `1.0.9.9`), `source/Permissions/RGMCAPIExt.PermissionSet.al`, **and two files this session never touched** — `source/RGMCItemLedgerEntries/RGMCItemLedgerEntryAPIv2.Page.al` and `RGMCItemLedgerEntryExt.TableExt.al`. Those two are the user's own concurrent/unrelated work — do not touch or attribute them to this feature.
- **Unstaged, on top of the staged version**: `app.json`, `RGMCAPIExt.PermissionSet.al`, and `source/RGMCItems/RGMCItemReferencesAPIv2.Page.al`.
- This session's actual edits (confirmed via diff):
  - `RGMCItemReferencesAPIv2.Page.al` — `InsertAllowed` flipped `false`→`true`. **The user
    then added `DelayedInsert = true;` on top, outside this session** (confirmed via a
    live file-changed notice mid-session) — correct, standard AL practice for an API page
    with `InsertAllowed=true`; left as-is, not reverted.
  - `RGMCAPIExt.PermissionSet.al` — `tabledata "Item Reference"` bumped from `R` to `RI`.
- **Not committed. Not deployed.** Deployment here is manual (BC Production extension
  upload), per this user's established workflow in earlier sessions — nothing to push.

### Never tested live
No SKU override has been run through the full new chain yet: no live call to the new
`POST /bc/custom/v2/item-references`, no confirmation BC actually accepts an insert now
that `InsertAllowed=true`/permission is `RI`, no confirmation `_sync_sku_overrides_to_item_references`
produces a real `created` entry against production BC. **All three deploy steps
(AL upload, rgmc-bc-api push+redeploy, sbic-manual-trigger-page's own redeploy if it has
one) are prerequisites to testing this at all.**

### Spreadsheet deliverables — done, delivered
`SBIC_Item_Reference_Gaps.xlsx` generated and copied to `C:\Users\erarellano\Desktop\`:
- Sheet "No Item Reference" — 25 SKU codes with zero Item Reference entries of any type,
  now including a **Customer Name** column (fetched live from each SKU's buffered PO
  headers via a one-off script, see below), sorted by PO-count impact.
- Sheet "Barcode Type Only" — 4 SKU codes that exist in BC but only as `Bar Code` type
  (not `Customer` type), including one barcode (`8720608629107`) mapped to two different
  items (flagged as a likely BC data issue, not touched/fixed).
These were built from one-off scripts in the session scratchpad (not part of any repo):
- `...\scratchpad\build_item_ref_report.py` — builds the xlsx (openpyxl).
- `...\scratchpad\fetch_sku_customers.py` — queries live `GET /bc/custom/v2/so-buffer?company=SBIC`
  to map each SKU to its ordering customer name(s).
Both are throwaway; no need to preserve or re-run unless the underlying 29-SKU list changes.

## Files Actively Being Edited

- `C:\claude\sbic-manual-trigger-page\core\overrides_data.py` — DONE, committed+pushed
  (`ca09ffb`). New `_sync_sku_overrides_to_item_references(company)`: fetches all "sku"
  overrides, fetches existing Customer-type Item References via `_fetch_item_ref_map`,
  POSTs a new Item Reference for any override resolved to an `itemNo` whose SKU code isn't
  already covered. Returns `{"created": [...], "skipped_existing": n, "failed": [...]}`.
- `C:\claude\sbic-manual-trigger-page\routes\reprocess.py` — DONE, committed+pushed
  (`ca09ffb`). `api_reprocess` now calls the sync function (best-effort, wrapped in
  try/except so a sync failure never blocks the actual reprocess-buffer trigger) and
  merges the result into the JSON response under `item_references_synced`.
- `C:\claude\rgmc-bc-api\src\models\bc_models\rgmc_item_reference_v2_models.py` — DONE,
  committed locally (`b1b5a1d`), **not pushed**. New file: `RgmcItemReferenceV2Create`
  (`itemNo`, `referenceNo`, `referenceType="Customer"` default, `unitOfMeasure`,
  `description`) and `RgmcItemReferenceV2Response`.
- `C:\claude\rgmc-bc-api\src\models\bc_models\__init__.py` — DONE, committed locally
  (`b1b5a1d`), **not pushed**. Imports/re-exports the two new model classes.
- `C:\claude\rgmc-bc-api\src\routers\bc_routes\rgmc_item_reference_v2_routes.py` — DONE,
  committed locally (`b1b5a1d`), **not pushed**. New `POST ""` route (201 on success),
  uses existing generic `rgmc_v2_create_record("itemReferences", payload, company)`.
- `C:\RGMC\AL\RGMC_ERAR_AL\source\RGMCItems\RGMCItemReferencesAPIv2.Page.al` — **UNCOMMITTED**.
  `InsertAllowed = false` → `true` (this session) + `DelayedInsert = true;` added
  (user, outside this session, confirmed correct/left as-is).
- `C:\RGMC\AL\RGMC_ERAR_AL\source\Permissions\RGMCAPIExt.PermissionSet.al` — **UNCOMMITTED**.
  `tabledata "Item Reference" = R` → `RI`.
- `C:\RGMC\AL\RGMC_ERAR_AL\app.json` — **STAGED, not by this session** (version bump
  `1.0.9.7`→`1.0.9.9`, presumably the user's own versioning step for this or another change).
- `C:\Users\erarellano\Desktop\SBIC_Item_Reference_Gaps.xlsx` — DONE, delivered artifact,
  not a repo file.

## Failed Attempts

- **`python`/`gcloud` via the Bash tool and via the PowerShell tool's bare `python`
  command** — both fail with `Python was not found; run without arguments to install from
  the Microsoft Store...` (the Windows App Execution Alias shim, not real Python). **Fix**:
  use `py -3` instead (resolves to the real
  `C:\Users\erarellano\AppData\Local\Programs\Python\Python312\python.exe`). This is a
  standing environment quirk, not just this session's — use `py -3` for any ad-hoc Python
  in this environment going forward.
- Nothing else failed outright this session — the BC UI verification (filtering the Item
  Reference List by all 29 SKU codes joined with `|` in one OData OR filter) worked on the
  first real attempt and was the efficient path (avoided 29 separate round-trips).

## Next Step

**Before anything else, decide the deploy order and execute it — nothing in this feature
is live yet:**
1. Push `rgmc-bc-api`: `cd /c/claude/rgmc-bc-api && git push origin master` (currently one
   commit ahead, unpushed). Then redeploy it to Cloud Run — **first figure out how**: this
   session found no `cloudbuild.yaml`/`deploy.sh`/deploy workflow in the repo. Check for an
   existing Cloud Build trigger (`gcloud builds triggers list` filtered to this service, via
   PowerShell — the Bash tool's `gcloud` fails here, see Failed Attempts) or ask the user
   directly how this service is normally redeployed.
2. Deploy the AL extension: commit the two genuinely-this-session AL files
   (`RGMCItemReferencesAPIv2.Page.al`, `RGMCAPIExt.PermissionSet.al`) — **do not blindly
   `git add -A`**, the staged `RGMCItemLedgerEntries` files are unrelated concurrent user
   work and `app.json`'s version bump may already be intentional/staged by the user; ask
   before committing anything beyond the two Item Reference files if unsure. Then the user
   does their usual manual extension upload to BC Production.
3. `sbic-manual-trigger-page` is already committed+pushed — confirm whether it has its own
   redeploy step (check for a Cloud Build trigger the way `rgmc-worker-pool` has one) or
   whether it's just run via its Flask app directly.
4. **Once all three are live**: pick ONE already-manually-linked SKU override (Overrides
   tab, type=sku) that does NOT yet have a Customer-type Item Reference, trigger Reprocess
   Buffer for SBIC, and confirm (a) the response's `item_references_synced.created` list
   includes it, and (b) it now shows up in BC's Item Reference List (page 5735) with
   `referenceType=Customer`. This is the first live test of the whole feature — nothing
   has exercised the new BC insert yet.

Secondary (not blocking, from the Item Reference gap report): hand the delivered
`SBIC_Item_Reference_Gaps.xlsx` to whoever owns BC master data setup; once those 25+4 SKUs
get real Customer-type references in BC, the existing buffer-align tooling
(`routes/buffer.py`'s `/api/buffer/align-ai-lookup`) will pick them up automatically on
next run — no code change needed for that part.

## Context & Gotchas

- **The user frequently commits and pushes (or just commits locally) changes themselves,
  outside the conversation, without mentioning it in chat.** Confirmed again this session
  for both `sbic-manual-trigger-page` (`ca09ffb`) and `rgmc-bc-api` (`b1b5a1d`). **Always
  re-run `git status`/`git log`/`git fetch` + compare `HEAD` to `origin/master` in every
  touched repo at the start of a new turn** — never trust "I left this uncommitted last
  turn" as still true. This is now a well-established pattern across sessions, not a one-off.
- **BC's Item Reference table (Pag50349/table "Item Reference") is scoped per-customer in
  general** — in the live BC data, the same `Reference No.` (SKU code) can legitimately
  repeat across multiple rows with *different* `Reference Type No.` values (the specific
  Customer No. that row applies to), e.g. SKU `"5429"` appearing 4+ times for different
  customers. **This codebase's existing `_fetch_item_ref_map` (and
  `rgmc-worker-pool`'s mirrored `_build_ref_map`) deliberately ignores this — it's a flat
  `referenceNo → {itemNo}` map with no customer scoping**, an established simplification
  predating this session, not something introduced here. The new create function matches
  this same simplification (does not set `Reference Type No.`/customer number on insert) —
  this is consistent with existing behavior, not a shortcut unique to this feature, but
  worth knowing if this ever needs per-customer-scoped references later.
- **The AL API page's `InsertAllowed=false` was the actual root blocker**, not a missing
  permission — the generic `rgmc_v2_create_record` backend helper already existed and
  already worked for other tables; `itemReferences` was the only v2 entity explicitly
  locked to read-only at the page level. Always check the AL page's `InsertAllowed`/
  `ModifyAllowed`/`DeleteAllowed` flags first before assuming a missing "create" endpoint
  is purely a backend-code gap.
- **GateGuard fact-forcing hooks fired on nearly every first Edit/Write/Bash this
  session** (17 denials total) — budget for presenting caller/schema/verbatim-instruction
  facts (via Grep/Glob, which "count"; a prior `Read` does not satisfy the gate on its own)
  before each first touch of a new file.
- **Terminal/file encoding**: no UTF-8 issues hit this session, but prior sessions noted
  terminal output is `cp1252` — write non-ASCII data to a file rather than printing it
  directly if this comes up again.
- **Today's date (per system context) is 2026-12-02.**
- Carried-over, still-open items from earlier in this broader engagement (not touched this
  session, still pending user decision):
  - 7 PO refs tied to mysteriously-deleted BC orders, held back from automatic reprocessing
    pending user confirmation whether those deletions were intentional: `PO408026112308421`,
    `PO408026112309204`, `PO408026112308484`, `PO408026112309028`, `PO408026112308881`,
    `PO407026112405886`, `PO407026112405910`.
  - Two genuine ship-to gaps with no BC ship-to or AI Lookup entry yet: `PO407026112604910`,
    `ASMGMCPO000069526`.

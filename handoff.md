# Handoff

## Goal

Overarching project (unchanged across sessions): reduce SBIC (Suncoast Brands
International Corp.) PO→BC Sales Order reliance on the manual trigger page by closing
automation gaps.

This session covered several independent, now-completed sub-tasks in service of that:

1. Resume/verify the previous session's Document-AI price-swap fix (PO 1290906 /
   `SBSO26A002042`) was fully landed and the order re-released in BC.
2. Audit Dec 7 (then Dec 7–9) BC-handoff activity for unsuccessful BC inserts, using
   BigQuery (`int_document_ai`) as the source of truth for what should have reached BC.
3. For any PO found stuck (extracted + in MSSQL, never buffered/created in BC), insert
   it into the buffer and trigger Reprocess Buffer to actually create it in BC.
4. Trim the "POUL SO Reprocess-Buffer" Teams notification (`rgmc-it-bot`) so it reports
   only the actually-inserted POs in detail, and just a count for the (potentially huge,
   mostly-backlog) buffered-items list.
5. Diagnose and fix a real wrong-item bug: the same customer barcode can map to a
   DIFFERENT BC item depending on which customer ordered it, but the SO-import
   resolution logic used one flat, customer-blind map — fix the code, clean up the
   now-redundant manual overrides, and correct the one live BC order this had already
   broken (PO `LPO-01591951`, customer Lawson Philippines / `LA002`).

## Current State

**Everything attempted this session is done and verified live — no open/broken state.**

1. **Price-swap fix (carried over from prior session)** — confirmed still correct.
   `rgmc-worker-pool` HEAD `25e0d03` (now superseded by `a03a2eb`, see below) had the
   fix; BC order `SBSO26A002042` is `status: "Released"`, all 5 lines' `unitPrice`/
   `lineAmount` correct and `quantityShipped`/`quantityInvoiced` show real shipment
   activity (lines 10000–40000 fully shipped/invoiced, 50000 at 0/0 — normal, not an
   error).

2. **Dec 7–9 BigQuery → BC handoff audit** — 283 PO headers landed in BigQuery
   Dec 7–9 (`created_at`-filtered, not `po_date`). 110 are Manila Taste Curators (no
   BC company exists for MTC at all — confirmed live via `GET /bc/companies`, no `MTC`
   row — so these are permanently stuck at `bc_status: "pending"` by design, not a
   failure). Of the remaining 173 SBIC-resolved POs, 169 were already in BC. 4 were
   not: `PO407026120204423`, `PO407026120204803`, `PO407026120205250`,
   `PO407026120206221` (all customer SUPERVALUE, INC., po_date 2026-12-02) — these had
   been extracted into BigQuery/MSSQL fine but never buffered (no handoff-history
   record at all for them).

3. **Those 4 POs — reprocessed and now live in BC**, confirmed via
   `GET /bc/custom/v2/sales-orders?...externalDocumentNo eq '<ref>'`:
   - `PO407026120204423` → `SBSO26A002416` (1 cs, ₱1,893.24)
   - `PO407026120204803` → `SBSO26A002414` (2 cs, ₱3,786.48)
   - `PO407026120205250` → `SBSO26A002417` (2 lines, 1 cs each)
   - `PO407026120206221` → `SBSO26A002415` (1 cs, ₱1,893.24)
   Quantities are correct (NOT doubled) — see Context & Gotchas for the duplicate-
   extraction-batch issue this required working around.

4. **`rgmc-it-bot` notification change** — `src/cards/poUploadCard.ts`'s
   `buildPoUploadBatchCard` now branches on `payload.label`: for
   `"POUL SO Reprocess-Buffer"` the ✅ CREATED section is unchanged (still lists the
   actual orders created this run) but the 🗂️ BUFFERED section is now just
   `"${errors.length} PO(s) still buffered, pending reconciliation."` instead of a
   per-PO list. `"POUL SO Import"` (normal inbound batches) is untouched. TypeScript
   compiled clean (`npx tsc --noEmit`). **Already committed and pushed by the user**
   (`d0afe6a "modified reprocess buffer details"`, confirmed `HEAD == origin/master`).

5. **Item-reference customer-scoping bug — fixed, cleaned up, and the live order
   corrected.** See full detail below and in Context & Gotchas. **Already committed
   and pushed by the user** (`rgmc-worker-pool` `a03a2eb "DI-0268 fixed reference for
   items. added basis for customer first"`, confirmed `HEAD == origin/master`).
   - Overrides `sku_4806506520839`, `sku_4806506520846`, `sku_4806506520808` deleted
     (confirmed gone via `GET /bc/custom/v2/so-buffer/overrides?type=sku` — count
     729 → 726).
   - Live BC order `SBSO26A002422` (PO `LPO-01591951`, customer Lawson Philippines /
     `LA002`) corrected and verified — all 3 lines now match the original PO exactly:
     `VB01LW01` 9600@21=201600, `VB01VA02` 2880@41=118080 (was wrongly `VB01VT01`),
     `VB01VG02` 2880@41=118080.

## Files Actively Being Edited

Nothing is mid-edit. Two repos' code changes, both already committed+pushed by the
user (their usual pattern — see Context & Gotchas):

- `C:\claude\rgmc-worker-pool\src\workers\so_import_worker.py` — committed as
  `a03a2eb`, confirmed `HEAD == origin/master`. Changes (74 insertions / 31 deletions):
  - `_build_ref_map(item_refs)` (~line 2043) — now returns a tuple
    `(flat_map, customer_ref_map)` instead of one flat dict. `flat_map`: upper-cased
    `referenceNo → itemNo`, but only when every Customer-type Item Reference row
    agrees on ONE itemNo for that referenceNo (genuinely ambiguous barcodes are
    dropped, not guessed). `customer_ref_map`: `(referenceTypeNo, referenceNo) →
    itemNo` for every row, i.e. scoped to the specific BC customer number the
    reference row belongs to.
  - `_resolve_valid_lines` (~line 257) — new params `customer_no` and
    `customer_ref_map`; the item-number lookup now checks `customer_ref_map[(customer_no,
    sku)]` FIRST, then falls back to the flat `ref_map[sku]`, then the reconcile-page
    override — same precedence order as before, just customer-scoped at the top tier.
  - `_create_order` (~line 501) — new `customer_ref_map` kwarg, threaded into its
    internal `_resolve_valid_lines` call along with the already-resolved `customer_no`.
  - `_sync_order_from_cloudsql` (~line 1339) — new `customer_ref_map` param; derives
    `customer_no` from the existing BC order's own `sellToCustomerNo` (via
    `v2_find_sales_order_by_external_doc_no`), threaded into its `_resolve_valid_lines`
    call.
  - `_process_one_order` (~line 2103) — new `customer_ref_map` param, passed through
    to its `_create_order` call.
  - All 3 `_build_ref_map(item_refs)` call sites (~1589, ~1894, ~2337) updated to
    unpack the tuple. Both `_create_order(...)` call sites (~1924, ~2133) and both
    `_sync_order_from_cloudsql(...)` call sites (~1596, ~1611) and the
    `_process_one_order` `ThreadPoolExecutor.map` lambda (~2508) updated to pass
    `customer_ref_map` through.
  - A stale/incorrect comment near `_build_line_payload`'s UOM-override line (~226)
    was also corrected — it claimed "a saved SKU override always wins over ref_map
    matching," which was never true of the actual code (ref_map/Item Reference always
    won first; the override is only a fallback).
  - Syntax-checked via `py -3 -c "import ast; ast.parse(...)"` — OK. **Not otherwise
    tested** (no unit/integration test run against this change this session — see
    Next Step).

- `C:\claude\rgmc-it-bot\src\cards\poUploadCard.ts` — committed as `d0afe6a`,
  confirmed `HEAD == origin/master`. `buildPoUploadBatchCard`'s `hasErrors` branch now
  checks `label === 'POUL SO Reprocess-Buffer'` to pick a one-line count vs. the
  original per-PO list (see Current State #4). Type-checked via `npx tsc --noEmit` —
  clean. **Not otherwise tested** (no live Teams message sent/inspected this session).

- `C:\claude\sbic-manual-trigger-page\handoff.md` — this file, being rewritten now.

No code changes were needed in `rgmc-bc-api` or `sbic-manual-trigger-page` itself this
session — every action besides the two files above was a live API call (BigQuery
query, BC reads/PATCHes, Firestore override reads/deletes, buffer inserts, reprocess
trigger) via direct `curl`/Node scripts, not a code change.

## Failed Attempts

- **First PATCH attempt on `SBSO26A002422` line 20000's item number** —
  **What was tried**: `PATCH .../lines/{id} {"number":"VB01VA02"}` alone.
  **Why it "failed"** (not an error, but an unwanted side effect): BC's own line
  recalculation on an item-number change reset `quantity` to `1` and pulled a fresh
  `unitPrice` (912) from the new item's price list, wiping the real PO quantity
  (2880) and price (41) that were on the line before the item swap. **Resolved**: a
  second immediate `PATCH {"quantity":2880,"unitPrice":41}` restored the correct
  values — verified in the final live read. **Lesson for next time**: any future
  "fix the wrong item on an existing BC line" action must patch quantity+unitPrice in
  the same breath as the item-number change, never item-number alone.
- **Direct `curl PATCH` to fix the live wrong order, before explicit user
  confirmation** — **What was tried**: patching `SBSO26A002422` immediately after
  diagnosing the bug. **Why it failed**: Claude Code's own auto-mode permission
  classifier denied it ("Destructive or Unwanted Actions") — live BC order writes
  need explicit per-action confirmation even under Auto Mode. **Resolved**: stopped,
  explained the finding, asked the user; they replied "fix the wrong live order" and
  the retry succeeded immediately.
- **`node -e "require('./handoff_dec7.json')"` with the Windows scratchpad path
  passed as a string literal containing backslashes** — **Why it failed**: the
  scratchpad path (`ERAREL~1`/AppData/Local/Temp/...) has backslash segments that
  broke naive JS string escaping when passed inline to `node -e`. **Resolved**: `cd`
  into the scratchpad directory first, then `require('./file.json')` with a relative
  path — used for every later Node analysis script this session.
- **`curl ... /bigquery_routes/document-ai/search?...&limit=2000`** —
  **Why it failed**: rgmc-gcp-api rejects `limit` over 1000 (`422`, "Input should be
  less than or equal to 1000"). **Resolved**: used `limit=1000` (283 records fit
  comfortably under that).

## Next Step

There is no in-progress task — this session's work is complete and verified. If
resuming cold, the most useful next action is **not** more of this session's specific
POs, but validating the systemic code fix more broadly:

1. **Scan for other wrong-item orders created BEFORE the `a03a2eb` fix landed
   (2026-12-09).** The same cross-customer barcode-collision bug could have silently
   mis-resolved items on other live BC orders, not just `SBSO26A002422`. A reasonable
   approach: for each distinct `referenceNo` in BC's Item Reference table
   (`GET /bc/custom/v2/item-references?reference_type=Customer&company=SBIC`) that
   maps to >1 distinct `itemNo` across different `referenceTypeNo` (customer)
   values — i.e. the same ambiguity class this session's bug came from — list every
   BC Sales Order line using one of those item numbers, grouped by the order's
   `sellToCustomerNo`, and check whether the ambiguous barcode's customer-correct
   item actually matches what's on the line. This is a read-only audit; nothing
   should be written without flagging findings to the user first (per this session's
   pattern — the one live-order PATCH required explicit confirmation).
2. Separately, still outstanding from the price-swap session two sessions back: the
   96 Dec-7 Manila Taste Curators POs (and the Dec 1–9 total of ~338) remain
   permanently un-postable to BC until MTC either gets its own BC company or a
   routing decision is made — not something to fix in code, just a standing fact to
   keep in mind if the user asks about "stuck" POs again.

## Context & Gotchas

- **The user commits and pushes themselves, constantly, outside the conversation,
  without mentioning it** — confirmed twice more this session
  (`rgmc-worker-pool`'s `a03a2eb` and `rgmc-it-bot`'s `d0afe6a`, both already on
  `origin/master` with no action from me). **Always re-run `git status`/`git log`/
  `git fetch` + compare `HEAD` to `origin/<branch>` at the start of a new turn** in
  every touched repo — this is now a well-established pattern across many sessions.
- **The actual root cause of the wrong-item bug**: BC's Item Reference table
  (page 50349, `referenceType="Customer"`) lets the SAME barcode (`referenceNo`)
  legitimately map to DIFFERENT items for different customers — confirmed live,
  barcode `4806506520839` is `VB01VA02` "VBOOST APPLE" for customers `LI002`/`LA002`
  but `VB01VT01` "VBOOST ICED APPLE TEA" for customer `ME009`. The pre-fix
  `_build_ref_map` ignored `referenceTypeNo` (the customer the row is scoped to)
  entirely and built one flat `{barcode: itemNo}` dict, so whichever customer's row
  BC happened to return last in the list silently won for every other customer too.
  This is a **general class of bug, not specific to Lawson** — any other customer
  sharing an ambiguous barcode with a different "true" item could be similarly
  affected on any PO processed before `a03a2eb` landed (see Next Step #1).
- **Item Reference now wins over a reconcile-page SKU override by design** — this
  was already true before this session (the stale comment I fixed said the
  opposite), but it's the reason the existing, correct override for SKU
  `4806506520839` → `VB01VA02` never got a chance to kick in: Item Reference matched
  first (on the wrong customer's row) and the override was only ever consulted as a
  fallback when NEITHER ref map had anything.
- **Reprocess Buffer is company-wide, not scoped to specific POs** — triggering it
  for 4 specific POs this session also reprocessed the entire existing SBIC buffer
  backlog as a side effect (`orders_created: 10, orders_failed: 98` in that one run).
  This is expected/unavoidable with the current API (`POST
  /customerpoul/reprocess-buffer?companies=SBIC`), not a bug introduced this session.
- **BigQuery's `int_document_ai` `created_at` field is when Document AI extracted the
  PO, not `po_date`** (when the PO was actually dated/placed) — "POs from Dec 7–9"
  means `created_at` in that range; `po_date` can legitimately be earlier (e.g. the 4
  SUPERVALUE POs had `po_date: 2026-12-02` but were extracted/`created_at` on
  2026-12-07).
- **The same PO can get extracted into BigQuery MORE THAN ONCE** (confirmed live: all
  4 SUPERVALUE POs this session had identical detail rows from TWO separate
  extraction batches, Dec 3 and Dec 7) — blindly combining both batches' detail rows
  when buffering would double every line's quantity in BC. When manually
  buffering/inserting from a BigQuery search result, always filter detail rows to
  ONE batch (matching `file_name` against the chosen header's own `file_name`) before
  building buffer lines.
- **BC's Item Reference list endpoint** (`GET /bc/custom/v2/item-references`) returns
  `referenceTypeNo` — this is the BC customer number the Customer-type reference row
  is scoped to, NOT a free-text field; it was the key piece of data that exposed this
  whole bug once cross-referenced against which customer actually placed each PO.
- **Changing an existing BC sales line's item number (`number` field) via PATCH
  triggers BC's own price/quantity recalculation from the new item's defaults** —
  always follow an item-number PATCH with a second PATCH restoring the intended
  `quantity`/`unitPrice` if they need to stay the same as before the item swap (see
  Failed Attempts).
- **Live BC/Firestore write actions (PATCH an order, DELETE an override, trigger
  Reprocess Buffer) sometimes get denied by Claude Code's auto-mode permission
  classifier** even when the user has broadly authorized this kind of work earlier in
  the conversation — each sufficiently "destructive-looking" action can require its
  own explicit confirmation. If denied, stop, explain exactly what was attempted and
  why, and let the user decide rather than finding a workaround.
- Today's date (per system context) is **2026-12-09**.
- GateGuard fact-forcing hooks fired on the first `Write`/`Edit` of each new
  scratchpad script and each new source file touched this session (same recurring
  pattern as every prior session) — budget for presenting the required facts (what
  calls it, why, verbatim user instruction) before each first touch of a new path.
- Carried-over, still-open items from the handoff two sessions back, **not touched
  this session** (separate thread — PO-level "Mark Inactive" feature for ~97
  MTC-mislabeled buffered orders):
  - The 97 known-MTC buffered PO refs are still not marked inactive.
  - `PO407026112404774`'s missing SKU `10168576` — still no BC Item Reference; needs
    manual linking via the Missing Items tab.
  - 7 PO refs tied to mysteriously-deleted BC orders, held back pending user
    confirmation: `PO408026112308421`, `PO408026112309204`, `PO408026112308484`,
    `PO408026112309028`, `PO408026112308881`, `PO407026112405886`,
    `PO407026112405910`.
  - Two genuine ship-to gaps with no BC ship-to or AI Lookup entry yet:
    `PO407026112604910`, `ASMGMCPO000069526`.

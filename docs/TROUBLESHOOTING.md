# Troubleshooting log: Enterprise Agentic RAG (AegisRAG)

Major problems hit while building and testing, with cause, fix and how to avoid them.
Newest entries go at the bottom of "Log". Status: **Fixed**, **Open**.

## Daily start-up checklist

1. Docker containers running: Qdrant (with a volume, see #4) and Redis.
   `docker ps` should show ports 6333 and 6379.
2. Open a terminal **in `AegisRAG\backend`** and activate the Python 3.12 venv:
   `..\venv312\Scripts\activate` (prompt starts with `(venv312)`).
3. Terminal 1, API: `uvicorn app.main:app --reload`. Wait for `Application startup complete`.
4. Terminal 2, worker: `arq app.ingestion.worker.WorkerSettings`. Wait for `ingestion worker ready`.
5. Terminal 3, tests/commands (PowerShell): log in again whenever the token has expired (60 min).
6. After editing `.env`, restart the API and the worker. Auto-reload only watches `.py` files.

## Phase 5 quick start (frontend)

```powershell
# one-time: apply the new chat-history tables
cd backend; alembic upgrade head
# frontend (Node 20+)
cd ..\frontend; copy .env.example .env.local; npm install; npm run dev     # http://localhost:3000
```
The API (`uvicorn`) and worker (`arq`) must be running. If you hit a TypeScript or build error, paste the
first lines of the message; the frontend was written without a compiler available, so type errors are possible.

## PowerShell cheat-sheet

```powershell
# login (assignments print nothing; check with $r.user)
$r = Invoke-RestMethod -Method Post -Uri http://localhost:8000/auth/demo-login -ContentType "application/json" -Body '{"email":"hr@example.com"}'
$h = @{ Authorization = "Bearer $($r.access_token)" }

# ask a question
$b = '{"message":"How many days of annual leave do employees get?"}'
Invoke-RestMethod -Method Post -Uri http://localhost:8000/chat -Headers $h -ContentType "application/json" -Body $b | ConvertTo-Json -Depth 6

# list documents (assign first, then loop: piping the list straight into Select/Format can merge all documents into one row)
$docs = Invoke-RestMethod http://localhost:8000/documents -Headers $h
foreach ($d in $docs) { "{0,-34} {1,-10} chunks={2}  pii=[{3}]  error={4}" -f $d.filename, $d.status, $d.chunk_count, ($d.pii_entity_types -join ', '), $d.error }

```

Inspect what is stored (uses the same Qdrant/Postgres as the app, from `backend/.env`):

```powershell
python -m scripts.inspect_docs
python -m scripts.inspect_docs --find "some text"
```

Do NOT use `http://localhost:6333` commands to inspect data unless `QDRANT_URL` in `.env` really is localhost (see #21).

Use `curl.exe` (not `curl`) for file uploads. Demo logins: `admin@`, `hr@`, `eng@`, `employee@example.com`.

---

## Log

### 1. `curl : The URI prefix is not recognized`: Fixed
- **Symptom:** `curl localhost:8000/health/ready` fails in PowerShell.
- **Cause:** in PowerShell, `curl` is an alias for `Invoke-WebRequest`, which needs `http://`.
- **Fix:** `Invoke-RestMethod http://localhost:8000/health/ready`, or call real curl as `curl.exe`.
- **Prevention:** use the PowerShell versions of commands (`$r`, `$h`, `Invoke-RestMethod`), never bash-style `TOKEN=$(...)`.

### 2. `ValidationError: jwt_secret / database_url Field required`: Fixed (twice)
- **Symptom:** uvicorn crashes on startup; the log says it is watching `...\AegisRAG`.
- **Cause:** the app was started from the project root, so `backend\.env` was not found.
- **Fix:** start from `AegisRAG\backend`. Permanent fix in `app/core/config.py`: `ENV_FILE = Path(__file__).resolve().parents[2] / ".env"` and `env_file=ENV_FILE`.
- **Prevention:** always `cd backend` first. Use an absolute path for `UPLOAD_DIR` in `.env` (forward slashes), because relative paths depend on the working directory and the API and worker must agree.

### 3. `pip install llm-guard` fails ("Getting requirements to build wheel", `WinError 2`): Fixed
- **Cause:** on Python 3.13 a dependency had no prebuilt wheel and pip tried to compile it without a build tool.
- **Fix:** create a Python 3.12 venv (`py -3.12 -m venv venv312`), install CPU-only torch first, then `pip install -e ".[dev]"`, the spaCy model, and `llm-guard`.
- **Prevention:** use `venv312` for everything (API, worker, pytest). `venvAR` (3.13) is obsolete.

### 4. Postgres says documents are `ready` but Qdrant has 0 points / collection missing: Fixed
- **Symptom:** all documents `ready` with chunk counts, but the Qdrant dashboard was empty; later `Collection enterprise_docs doesn't exist`.
- **Cause:** the Qdrant container had been created without a volume and was reset, so its data vanished while the registry (Postgres) still claimed `ready`. The collection is only created when the API or worker starts, so a fresh container stayed empty until restart.
- **Fix:** `docker run -d --name qdrant -p 6333:6333 -v qdrant_storage:/qdrant/storage qdrant/qdrant`; restart the API and worker (they create the collection); delete the stale document rows; upload again. Verified with the count command (8 points for the 4 sample files).
- **Safeguards added (Phase 4):** the worker recreates a missing collection before writing; `POST /documents/{id}/reindex` rebuilds a document from the stored original; at API startup, `ready` documents with missing points are flagged `failed`.
- **Prevention:** always run Qdrant with a volume.

### 5. Deleting all documents with a pipeline: `uuid_parsing ... invalid length: found 147`: Fixed
- **Cause:** in Windows PowerShell the whole list was passed on as one item, so the four IDs were joined into one string.
- **Fix:** assign to a variable and loop:
  ```powershell
  $docs = Invoke-RestMethod http://localhost:8000/documents -Headers $h
  foreach ($d in $docs) { Invoke-RestMethod -Method Delete -Uri "http://localhost:8000/documents/$($d.id)" -Headers $h }
  ```

### 6. `Invalid or expired token`: Fixed (recurring, expected)
- **Cause:** access tokens last 60 minutes.
- **Fix:** run the two login lines again (`$r`, `$h`).

### 7. Chat answers "temporarily unavailable" with empty citations, Groq returns 404: Fixed
- **Symptom:** `outcome: error`; `router` and `grade` steps took 0 ms; uvicorn log showed `POST api.groq.com ... 404 Not Found`.
- **Cause:** the default models `llama-3.1-8b-instant` and `llama-3.3-70b-versatile` were no longer available on Groq.
- **Fix:** list available models (`GET https://api.groq.com/openai/v1/models`), then set `GROQ_FAST_MODEL=openai/gpt-oss-20b` and `GROQ_SYNTH_MODEL=openai/gpt-oss-120b` in `.env`; restart the API.
- **Follow-ups:** these are reasoning models that spend tokens "thinking", so the client adds token headroom and `GROQ_REASONING_EFFORT=low` (leave it empty for non-reasoning models). JSON mode falls back automatically if a model rejects it. Provider error messages now appear in the log.
- **Prevention:** when LLM calls fail with 404, re-list the models; names get retired.

### 8. Garbled characters in answers (`gradeâ¯L3`): Fixed
- **Cause:** the model emits narrow no-break spaces (U+202F); PowerShell displays UTF-8 badly.
- **Fix:** the output guard converts U+202F, U+00A0 and U+2009 to plain spaces.

### 9. `<PERSON>` replacing grade names and table headers in snippets: Fixed
- **Cause:** the small spaCy model flagged ordinary words (`L1`, `L4`, `Role`) as people; masking replaced them, which could corrupt answers about tables.
- **Fix:** split the settings: `PII_ENTITIES` (includes `PERSON`) is only **tagged** at ingestion; `PII_MASK_ENTITIES` (email, phone, card, SSN, IBAN) is what gets **masked** in queries, LLM context, answers and snippets. Names are therefore not masked.
- **Optional:** `en_core_web_lg` for better name tagging (see the "spaCy large model" steps in chat history); reindex documents afterwards to refresh tags.

### 10. Router called an HR question "out of scope": Fixed
- **Symptom:** asking for contact details of the person in a disciplinary case returned "I can only help with ... documents".
- **Cause:** the router model treated a sensitive-sounding question as unrelated. Access control, not the router, decides who may see what.
- **Fix:** the router prompt now defaults to `rag_search`, reserves `out_of_scope` for clearly unrelated topics, and says "when unsure, choose rag_search".

### 11. `outcome: error` right after updating files: Fixed
- **Cause:** only some files were copied. `presidio_service.py` (new) needed `pii_mask_entity_list` from `config.py` (old), so Presidio crashed. The input guard **fails closed**, so the request was refused.
- **Fix:** copy all changed files together, then restart. Verify with `Select-String`, for example `Select-String -Path app\core\config.py -Pattern "pii_mask"`.
- **Prevention:** replace the whole project from the zip when several files change.

### 12. `pytest` ran in the wrong environment (1 test skipped): Fixed
- **Symptom:** `Python 3.13.5`, `venvAR`, `1 skipped`.
- **Cause:** `langgraph` is not installed in the old venv, so `test_agent_rbac.py` was skipped.
- **Fix:** run `pytest` in `venv312` from `backend`. Result: `59 passed`.

### 13. Warning: `Api key is used with an insecure connection`: Fixed / harmless
- **Cause:** `QDRANT_API_KEY` set while `QDRANT_URL` is plain `http://localhost`.
- **Fix:** leave the key empty for local Docker; use the `https://` URL for Qdrant Cloud.

### 14. `docker exec ... redis-cli` printed nothing: Not an error
- **Explanation:** `redis-cli` prints a blank line for a missing key and nothing for a `KEYS` search with no matches. `kb:epoch` only exists after the first upload, delete, role change or reindex.
- **Reliable check:** `python -c "import redis; r=redis.Redis.from_url('redis://localhost:6379/0', decode_responses=True); print(sorted(r.keys('*')))"`.

### 15. Semantic cache never returned `cache_hit`: Fixed (verified)
- **Symptom:** repeating a question never gave `outcome: cache_hit`.
- **Verified:** after the config fix (#11) the same question twice gave `answered` (4374 ms) then `cache_hit` (558 ms). The `sc:0:<hash>` key in Redis proves entries are stored.
- **Likely cause (not proven):** the earlier tests ran while requests were failing (#11), so nothing was cached.
- **Notes:** follow-up questions in the same session skip the cache by design. Uploading, deleting, re-roling or reindexing a document changes `kb:epoch` and orphans all older cached answers on purpose, so the first question after any of those is always a miss.

### 16. `POST /documents/{id}/reindex` and re-uploads return `Internal Server Error`: Fixed
- **Symptom:** PowerShell shows `Internal Server Error` (and once `The underlying connection was closed`) for every document. The action itself usually still happens: the document goes `pending` and a job is queued before the response fails.
- **Cause (confirm in the uvicorn log: `MissingGreenlet` / `greenlet_spawn has not been called`):** `Document.updated_at` has a server-side `onupdate`. After an UPDATE SQLAlchemy leaves it expired, and building the JSON response read it outside the async context.
- **Fix:** `eager_defaults=True` on the `Document` model (values come back with the UPDATE via RETURNING) and `await db.refresh(doc)` before returning, in the reindex route and in the upload paths that modify an existing row (roles-only, new version, retry).
- **Prevention:** when an endpoint returns an ORM object it just updated, refresh it first.
- **If it recurs:** a one-off `connection was closed` can also happen when uvicorn auto-reloads mid-request after you save a file.

### 17. After reindexing, one document showed `failed`, then cleared: Fixed (cause unconfirmed)
- **Symptom:** `office_locations.csv` was `failed` right after the reindex loop; a later check showed no failed documents.
- **Cause (confirmed by #19):** the reindex endpoint was returning errors (#16), so the loop was run several times and two jobs ran for the same document at once. Each deleted the other's points.
- **Fixed by #19** (lock + `409` guard).
- **Tip:** if a document is `failed`, its `error` field and the `ingestion failed for <id>` traceback in the arq terminal name the cause.

### 18. PowerShell commands print blank fields or merge all documents into one row: Fixed
- **Symptom:** `filename :` and `status :` empty, and a single `pii :` line combining the tags of all documents.
- **Cause:** Windows PowerShell passes the JSON array to the pipeline as one object (same quirk as #5), so `Select-Object` and `Where-Object` work on the whole array.
- **Fix:** store the result in `$docs` and use `foreach` (see the cheat-sheet).

### 19. Document `failed` with "Vector data missing (0 of 1 chunks found); re-index required": Fixed
- **Symptom:** `office_locations.csv` showed `failed` with that error after the reindex loop, although the registry had said `ready`.
- **What happened:** the reindex loop ran several times (see #16), so two ingestion jobs for the same document overlapped. Each job finishes by deleting the *other* runs' points, so they deleted each other's data and left 0 points while both marked the document `ready`. The startup consistency check (added in Phase 4) noticed the missing vectors the next time the API reloaded and flagged the document. That check is what made the silent data loss visible.
- **Fix:** (1) the worker takes a per-document Redis lock (`lock:ingest:<doc_id>`); a second job for the same document waits and retries (arq `Retry`, every 10 s, up to about 5 minutes) and then re-reads the registry, so it always processes the latest version; (2) `POST /documents/{id}/reindex` returns `409` while the document is `pending`/`processing` (stale after 45 minutes). `max_tries` on the worker is now 30, used only for lock waits.
- **Recovery:** reindex the affected document once and wait for `ready`.
- **Prevention:** call reindex once per document and wait for it to finish; never repeat a loop that returned errors.

### 20. `US_SSN` not detected in the sample HR PDF: Fixed (sample data)
- **Symptom:** the HR policy's PII tags had no `US_SSN`, so the SSN would not be masked.
- **Cause (likely):** my sample file used `078-05-1120`, a famous example number that Presidio's SSN recognizer deliberately rejects as invalid. Real-format SSNs are detected.
- **Fix:** `sample-docs/hr_compensation_policy.pdf` now uses a made-up valid-format number (`512-34-6789`). Re-upload it, then ask the SSN question as HR; the answer and snippet should show `<US_SSN>`.
- **Verified (detection):** after re-upload the HR policy's tags include `US_SSN`, so the recognizer does detect a valid-format SSN. Still to verify end to end: the HR chat answer and snippet must show `<US_SSN>` and not the digits.

### 21. Diagnostics showed old data after a successful re-upload: Fixed (wrong Qdrant inspected)
- **Symptom:** after uploading a new HR PDF (`action: new_version`, registry sha = file sha = stored file sha, status `ready`), `localhost:6333` still returned the old chunks (old SSN, different `content_sha`).
- **Cause:** `QDRANT_URL` in `.env` points at **Qdrant Cloud** (the uvicorn log showed `...cloud.qdrant.io`), so the app and worker write to the cloud cluster. My `Invoke-RestMethod http://localhost:6333/...` checks were reading the old **local Docker** Qdrant, which still held stale data from before the switch.
- **Fix:** inspect with the app's own settings: `python -m scripts.inspect_docs` (shows which Qdrant host it uses, points per document, which ingestion run and sha they belong to, and whether they match the registry); `--find "text"` searches the stored chunks.
- **Prevention:** before running any raw Qdrant command, check which URL the app uses: `Select-String -Path .env -Pattern "^QDRANT_URL"`. The local container can be stopped if you stay on the cloud.
- **Side effect:** several earlier point counts (`count=8` etc.) were taken against the local container, not the one the app uses.
- **Verified:** `inspect_docs` on the cloud Qdrant shows all four documents `ready`, points equal to registry chunks, one run each, all matching the registry sha, and the correct roles on the points (HR policy: admin+hr only). The recovered `office_locations.csv` has its point again (see #19).

### 22. `inspect_docs.py`: `AssertionError: Unknown arguments: ['with_vector']`: Fixed
- **Cause:** a typo in my script. The Python client's `scroll()` takes `with_vectors` (plural); `with_vector` is the name used by the REST/JSON API.
- **Fix:** use `with_vectors=False` in `scripts/inspect_docs.py`. (The first line of the output also confirmed `QDRANT_URL` points at Qdrant Cloud, see #21.)

### 23. SSN question answered "I couldn't find this in the documents available to you": Fixed
- **Symptom:** as HR, "What is the SSN of the employee in case 2026-014?" returned `declined` after a retry; the grader judged the retrieved passages insufficient both times.
- **Cause (supported by the result):** the grader (`gpt-oss-20b`) was being shown the raw SSN. After the fix below the same question went through to the generator.
- **Privacy flaw found on the way:** the grader was sent the **raw** chunk text (emails, phones, SSNs) to Groq; only the generator got masked text. Fixed: chunks are masked once right after reranking and the grader, generator and citation snippets all use that masked text. New test: `test_pii_is_masked_before_the_grader_and_the_generator_see_it`.
- **Logging added:** `retrieve roles=... top=[(file, page, score)...]` and `grade relevant=[...] sufficient=...` (no document text).

### 24. Answer and snippet showed an old SSN unmasked (orphan points in Qdrant): Fixed
- **Symptom:** the HR SSN answer cited **two** chunks of `hr_compensation_policy.pdf` page 2: one with the new SSN (masked as `<US_SSN>`) and one with the OLD number `078-05-1120` in clear text, in both the answer and the snippet.
- **Cause:** the cloud Qdrant collection still held points whose `doc_id` is not in the registry (left over from earlier tests/resets: deletes or re-ingests that hit a different Qdrant). Retrieval does not consult the registry, so those points were still searchable. `inspect_docs` only looked at registered documents, so it could not see them. The old SSN also slipped past masking (see #25).
- **Fix:** `python -m scripts.purge_orphans` lists orphan `doc_id`s with their point counts (dry run); `--delete` removes them and clears the answer cache. `inspect_docs` now lists orphans too, and the API logs a warning at startup when any exist.
- **Prevention:** deleting a document removes its points by `doc_id`, but only from the Qdrant the app is configured for. After switching Qdrant instances, run `purge_orphans` (and re-ingest).

### 25. SSN-shaped number not masked (`078-05-1120`): Fixed
- **Cause:** Presidio's built-in SSN recognizer deliberately rejects numbers it considers invalid (famous example numbers, typos), so they were neither tagged nor masked. A real document can contain mistyped SSNs.
- **Fix:** an extra pattern recognizer (`\b\d{3}-\d{2}-\d{4}\b`, score 0.6, entity `US_SSN`) so any SSN-shaped number is masked. Tests in `tests/test_presidio.py`.
- **Limit:** masking is pattern- and model-based and best effort. Formats it does not recognise (for example an SSN written without dashes) can still pass through.

### 26. Characters like `â` / `ã` in PowerShell output: Cosmetic
- **Cause:** the console decodes UTF-8 with the wrong code page; the API output is fine (curly quotes and similar characters).
- **Fix:** run `[Console]::OutputEncoding = [System.Text.Encoding]::UTF8` once per PowerShell window.

### 27. `test_email_and_phone_are_masked_and_plain_text_is_not` fails: bare phone number not masked: Fixed
- **Symptom:** `pytest`: 64 passed, 1 failed. In `Contact jane.doe@... or +1 415 555 0142 about 24 days of leave.` the email was masked but the phone number was left in clear text.
- **Cause:** Presidio gives a phone number a base score of 0.4 and only raises it (~0.75) when a cue word such as "phone" is nearby. The chat answer for the HR case worked because the document says "phone ...". With our global threshold of 0.5, phone numbers without such a cue (table cells, bullet lists) were not detected or masked. This was a real gap, not just a test problem.
- **Fix:** per-entity minimum scores in `presidio_service.py` (`ENTITY_MIN_SCORE = {"PHONE_NUMBER": 0.4}`); every other entity still uses `PII_SCORE_THRESHOLD`.
- **Trade-off:** slightly more false positives on phone-like numbers; for masking that is the safe direction.
- **Verify:** `pytest tests/test_presidio.py` should pass all three tests.

### 28. `npm audit`: next critical (many advisories) and postcss high: Fixed by moving to Next 16
- **Symptom:** `npm install` warned that `next@14.2.15` is vulnerable. After upgrading within 14.x, `npm audit` still reported `next <=16.3.0-preview.10` critical (dozens of advisories: server-rendering DoS, cache poisoning, request smuggling in rewrites, image-optimizer RCE/DoS, middleware issues) and `postcss <=8.5.22` high. npm's only fix was `next@16.5.0`.
- **Cause:** I pinned an old Next.js, and the 14.x line receives no fixes for these. Upgrading within 14.x was not enough.
- **Fix (done deliberately, with the code changes it needs):** Next `^16.5.0`, React `^19.2`, `@types/react` 19, `postcss ^8.5`; `middleware.ts` renamed to `proxy.ts` (Next 16 naming); the proxy route handler awaits `params` (a Promise since Next 15); the removed `eslint` config key is gone; `images.unoptimized: true` (the app never uses `next/image`, so the optimizer endpoints are switched off).
- **Do:** delete `node_modules` and `package-lock.json`, run `npm install`, then `npm audit`, `npm run typecheck` and `npm run dev`. Keep the new lock file.
- **Do not:** run `npm audit fix --force` blindly.
- **Also fixed in the same change:** `crypto.randomUUID()` only exists on HTTPS or localhost, so sending a chat message over plain `http://<server-ip>` would have thrown; a fallback id generator is used.
- **Design note:** authentication never depends on the Next.js proxy/middleware (it is only a redirect convenience; the API validates the token on every call).

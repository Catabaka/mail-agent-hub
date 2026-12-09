
# MailAgent Hub backend optimization

Branch **optimize**. Reference commit **e956e95**. The patch is in the working tree.

## Benchmark

| Operation | Baseline (ms) | Round 1 repeat (ms) | Round 2 (ms) | Baseline / Round 2 |
| --- | ---: | ---: | ---: | ---: |
| SQLite open and mailbox count | 3.2933 | 3.0834 | 3.2751 | 1.01× |
| SQLite list, first page | 4.8665 | 3.5248 | 3.4669 | 1.40× |
| SQLite search, common subject term | 106.7675 | 16.9693 | 17.3007 | 6.17× |
| SQLite search, rare body term, including connection | 238.8803 | 1.9593 | 1.8967 | 125.95× |
| SQLite search, rare body term, open connection | 222.0573 | 0.1085 | 0.1098 | 2,022.38× |
| SQLite category stats, sparse classification | 65.2333 | 3.7049 | 3.5550 | 18.35× |
| SQLite category stats, 70% classified | 82.6939 | 16.3809 | 16.4751 | 5.02× |
| Approval create, approve and execute | 4.4642 | 4.3081 | 4.3225 | 1.03× |
| MIME parse, 20 fixtures | 4.4191 | 4.3589 | 4.1184 | 1.07× |
| HTML-to-text, bundled HTML bodies | 0.4029 | 0.3575 | 0.3568 | 1.13× |
| Offline classification, 120 mail and 20 rules | 572.5018 | 49.3410 | 48.7487 | 11.74× |
| Fresh demo import and classification | 214.4113 | 46.8059 | 47.3195 | 4.53× |
| Demo reset and classification | 211.0755 | 51.0693 | 51.5733 | 4.09× |
| FastAPI GET /api/emails | 15.0202 | 5.8581 | 6.1935 | 2.43× |
| MCP startup, three stdio servers | 1,255.4488 | 1,236.3793 | 1,225.5430 | 1.02× |
| MCP search, existing stdio session | 16.2533 | 6.6723 | 6.9114 | 2.35× |
| Bulk seed, 40,000 messages | 851.5939 | 3,914.4663 | 3,882.3006 | 0.22× |

Round 2 retained the main Round 1 gains. In the pinned comparison, the API list and hot MCP calls had 5.7% and 3.6% higher medians than the Round 1 repeat. The direct SQLite list was 1.6% faster and the connection-plus-count median was 6.2% higher. These comparisons use the sample medians from one run per tree.

A second pinned pair ran roughly three times slower across many workloads, including the HTML and MIME controls. In that pair, the API list improved from 20.3879 ms to 19.3564 ms and hot MCP search moved from 22.4570 ms to 22.5389 ms. Rare search moved from 6.5735 ms to 7.5496 ms including the connection and from 0.5007 ms to 0.6249 ms on an open connection. The original gains remain visible in the table, and the repeated measurements leave smaller Round 1 to Round 2 differences uncertain.

On Windows with Python 3.10.11 and SQLite 3.40.1, the seeded database still occupied 93,134,848 bytes, up 5.38% from 88,383,488 bytes at the baseline. Round 2 bulk seeding took 4.56× as long as the baseline. The seed includes synthetic generation and database inserts.

The benchmark uses a fresh temporary data root, 40,000 synthetic messages with mailbox-sized bodies, the 20 bundled EML fixtures, a 120-mail offline classification batch with 20 rules, the FastAPI app in process, and three real stdio MCP subprocesses. The dense stats case classifies 70% of the synthetic mailbox. The rare search finds one code in a message body. The open-connection case keeps a single connection during the measurement and measures SQL and result construction directly. The other search case includes workspace resolution and SQLite connection initialization.

To reproduce from the repository root, run the same [benchmark script](../tests/bench_backend.py) with `.\.venv\Scripts\python.exe -m tests.bench_backend` in both trees. Each normal row reports the median of five time-per-operation samples after a warm-up. The seed row is a single bulk-write measurement. MCP startup measures initialization through tool discovery with a fresh manager per sample. MCP search keeps those sessions open. ASGI requests use a persistent test client and exclude server startup and network transport.

The baseline column comes from the pinned Round 1 run against archived commit e956e95. For Round 2, the benchmark ran again on the delivered tree, and the exact Round 1 source was remeasured using the same virtual environment, four logical processors and temporary data location as Round 2. The original unpinned measurements showed wide machine variance.

A Round 1 cProfile and SQLite statement trace on the 120-mail batch recorded 0.666 s before and 0.075 s after. Database connections dropped from **121 to 2**, SELECTs from **841 to 361**, commits from **120 to 1**, and Python function calls from **159,096 to 90,452**. The original connection context accounted for 0.533 s cumulative. SQLite's query plan confirmed the old count probed the AI index for each email while the plain count used the covering date index. The stats query now groups classified mail and counts the mailbox separately in the same statement. MCP hot calls reuse the session and skip a dedicated ping, with active probes retained for approval preflight.

## Code size

| Area | Python files, baseline / Round 1 / Round 2 | Physical lines, baseline / Round 1 / Round 2 | Nonblank, non-comment lines, baseline / Round 1 / Round 2 |
| --- | ---: | ---: | ---: |
| backend | 3 / 3 / 3 | 1,197 / 1,203 / 1,002 | 847 / 853 / 812 |
| backend/agent | 13 / 13 / 13 | 3,247 / 3,345 / 3,002 | 2,685 / 2,770 / 2,604 |
| backend/db | 11 / 11 / 11 | 1,160 / 1,131 / 953 | 932 / 915 / 819 |
| backend/mail | 14 / 14 / 14 | 1,587 / 1,573 / 1,391 | 1,292 / 1,282 / 1,203 |
| mcp_servers | 5 / 6 / 7 | 714 / 786 / 732 | 599 / 657 / 641 |
| Total | 46 / 47 / 48 | 7,905 / 8,038 / 7,080 | 6,355 / 6,477 / 6,079 |

Round 2 removed 958 physical lines (11.92%) and 398 nonblank, non-comment lines (6.14%) from Round 1. Against e956e95, it removed 825 physical lines (10.44%) and 276 nonblank, non-comment lines (4.34%). The approximate 6,360-line review baseline corresponds to 6,355 lines when blank and comment-only lines are excluded. The 40%–50% deletion target and the requested ceiling of about 3,800 physical lines remain unmet.

Round 2 shares SQL filters and extraction mappings across backend and standalone MCP code. Routes and approval handling reuse managed database calls. Model probes and chat share client options, and synchronous and async chat calls share retry policy. Streaming text and credential handling share partial-token detection. The contract module shares identical field constraints and defines each error's HTTP status alongside its enum value.

## Round 2 review fixes

- The filename sanitizer uses explicit Unicode escapes for zero-width and bidirectional controls. An exhaustive comparison over Unicode code points confirmed the same match set.
- Classifier links reject `unsubscribe`, `optout`, `opt-out`, `退订`, and `取消订阅` in both URL and label. URL tracking checks still apply. Five parameterized cases exercise both locations, a tracking URL and a valid link.

## Historical regression properties

The five reachable commits include one large backend feature commit. Most historical fixes appear as initial regression guards or tests in that commit. The table identifies those guards and the new generalized checks.

| Origin | Regression family | Test |
| --- | --- | --- |
| e956e95, `llm.py`, model-listing endpoint tests | Alternate model-list envelopes, malformed entries, duplicates and ordering | `test_model_listing_shapes_share_deduplication_and_case_insensitive_order` |
| e956e95, `llm.py`, provider and model-check tests | Tool-call detection, fragmented names, provider credential echoes and reply excerpts | `test_probe_redacts_success_and_rejects_unrelated_function_names`, `test_stream_redaction_matches_redacting_the_complete_provider_output` |
| 5fd2782, `main.py`, desktop tests | Local Host and Origin protection and real process lifecycle | `test_local_only_guard_rejects_malformed_authority_and_duplicate_origins` and existing `test_desktop.py` integration cases |
| 3e93341, `filenames.py`, `_common.py`, SPEC §3.6 | Path separators, controls, Windows device names, truncation and sanitizer idempotence | `test_filename_components_stay_valid_after_truncation` |
| 3e93341, `paths.py`, demo and MCP workspace tests, SPEC §3.3 and §10 | Demo/live switching and correct attachment and tool routing | `test_repeated_workspace_switches_keep_database_and_mcp_results_isolated`, `test_mcp_rechecks_expected_workspace_inside_the_tool`, `test_explicit_connection_workspace_controls_attachment_storage` |
| 3e93341, `approvals.py`, schema triggers, SPEC §9 | Legal transitions, terminal-state guards, call identity and exactly one local winner | `test_approval_sequences_follow_the_same_state_model`, `test_approval_transition_matrix_and_immutable_identity`, existing concurrent approval tests |
| 3e93341, `dpapi.py`, `llm.py`, account and settings tests, SPEC §3.4 | DPAPI round trip, secret-free public config and visible errors | `test_dpapi_roundtrip_and_public_models_never_serialize_key`, `test_probe_redacts_success_and_rejects_unrelated_function_names`, `test_mcp_result_redaction_precedes_truncation` |
| 3e93341, `parser.py`, parser tests | RFC 2047, declared and malformed MIME charsets, repeatable synthetic Message-IDs | `test_encoded_headers_and_mime_bodies_round_trip`, `test_bad_charsets_and_bytes_never_escape_the_mime_decoder` |
| 3e93341, `html_text.py`, `classifier.py`, HTML and extraction tests | Invisible content, unsafe schemes, incomplete or fabricated links | `test_html_hidden_content_and_unsafe_links_are_dropped`, `test_classifier_accepts_complete_observed_links_only`, `test_heuristic_ignores_incomplete_links_without_failing_classification` |
| 3e93341, `heuristics.py`, local filtering tests | OTP suppression with receipts preserved, deterministic extraction and low-priority urgency | `test_otp_is_noise_but_payment_receipts_with_numeric_codes_are_not`, `test_local_classification_is_deterministic_and_contract_valid` |
| 3e93341, `rule_engine.py`, SPEC §6 | Case-folded regex and multivalue negation, typed single-pass placeholders, first override per field | `test_multivalue_rule_negation_and_regex`, `test_nested_placeholders_expand_once_keep_types_and_reject_missing`, `test_rules_first_override_per_field_and_preserve_order_for_all_actions` |
| 3e93341, `orchestrator.py`, `llm.py`, SPEC §7 | SSE frame boundaries, order, split thinking tags and structured-response wrappers | `test_sse_text_cannot_create_extra_frames_and_merge_preserves_order`, `test_thinking_tag_splits_are_independent_of_sse_fragment_boundaries`, `test_structured_output_parses_wrapped_json_without_rewriting_literal_tags` |
| 3e93341, `emails.py`, `imap_sync.py`, SQLite constraints | Per-account deduplication, attachment cascade and literal LIKE wildcard behavior | `test_message_id_deduplication_is_per_account_and_fk_cascades_stay_local`, `test_indexed_search_agrees_with_escaped_like_and_reacts_to_mutations` |
| 3e93341, `drafts.py`, `calendar_ics.py`, SPEC §8.3 and §13 | One-line reply headers, UTC normalization, escaped UTF-8 folding | `test_reply_subject_is_a_single_line_and_idempotent`, `test_db_timestamps_are_utc_and_preserve_the_instant_to_seconds`, `test_ics_text_escape_round_trips_and_folds_utf8_without_splitting` |

Transport failures, TLS authentication, remote MCP header expansion, desktop process shutdown, PDF extraction, complete fixture reset and actual SMTP delivery still use the existing integration fixtures.

## Invariants and counterexamples

| Invariant | Argument or counterexample and fix | Executable check |
| --- | --- | --- |
| Only four approval status edges are reachable | The insert trigger requires `pending`. The repository and update trigger agree on `pending → approved/rejected` and `approved → executed/failed`. Induction on the update sequence therefore covers the five states. An update guarded by `WHERE status = source` can match once while the SQLite writer lock serializes competing decisions. The call fields are immutable under the separate trigger. Recovery marks interrupted approved rows failed. | `test_approval_transition_matrix_and_immutable_identity`, `test_approval_sequences_follow_the_same_state_model`, existing concurrency and restart tests |
| Requests and tools use one workspace per operation | A workspace switch after a host-side check formerly let the stdio tool open the new workspace. Backend requests pin the selected workspace. The bundled stdio tools also reread the file and compare the host’s expected workspace before selecting a root. Operations then use that selected root. A direct standalone tool call selects the current root on entry. | `test_repeated_workspace_switches_keep_database_and_mcp_results_isolated`, `test_mcp_rechecks_expected_workspace_inside_the_tool` |
| Concurrent workspace switches publish complete JSON | Two setters previously shared `workspace.json.tmp`. Unique same-directory temporary files give each writer its own inode. A single replace publishes each full document, with a bounded retry for Windows sharing errors. | `test_competing_workspace_writes_report_no_errors_and_leave_one_valid_document` |
| Attachments belong to the connection’s workspace | With live selected, calling ingestion with a demo connection could write the attachment under live while creating its row under demo. The destination now comes from the connected database’s directory. Cleanup applies to the per-message directory created by that ingestion attempt. | `test_explicit_connection_workspace_controls_attachment_storage` |
| File paths are contained and safe for Windows | `safe_filename("", max_length=1)` returned four characters and truncation could expose a device stem. The sanitizer bounds the fallback and suffix and checks the final stem. A junction from `live/calendar` to an external directory previously passed the calendar’s directory-relative check. Workspace and database links are refused, and calendar, archive and drafts paths are checked relative to the workspace. Account removal also avoids following attachment aliases into another account directory. | `test_filename_components_stay_valid_after_truncation`, `test_calendar_refuses_linked_output_directory`, `test_account_deletion_leaves_other_accounts_attachments_behind_a_junction`, existing junction-reset and archive tests |
| Relational integrity and per-account deduplication hold on managed connections | Each SQLite connection enables foreign keys. Independent account/message pairs are unique, so repeated inserts for one account leave one parent and one attachment set. Cascades delete only descendants of the removed parent. MCP opens the URI in SQLite read-only mode. | `test_message_id_deduplication_is_per_account_and_fk_cascades_stay_local`, `test_repeated_workspace_switches_keep_database_and_mcp_results_isolated` |
| Classification persistence is isolated per email, and manual edits win ordinary reclassification | A read followed by a deferred write could overwrite a manual edit made between the two. A write transaction now encompasses the fresh source check and the update. Per-email savepoints roll back failed persistence while preserving the successful rows. An existing AI result stays `done` if a later extraction fails. | `test_classification_rolls_back_only_the_email_whose_save_fails`, existing manual override and classifier tests |
| Fast search preserves SQLite LIKE and works on legacy mail | Every exact match for an indexed query contains its first and last three characters in the matching field. Those trigrams make a conservative candidate set, and the original escaped LIKE verifies it. Short or nonprintable queries use LIKE directly. SQLite triggers update the index with insert, searchable-field update and delete, and the atomic migration rebuilds it for existing mail. Page totals and rows share a read snapshot. | `test_indexed_search_agrees_with_escaped_like_and_reacts_to_mutations`, `test_migration_indexes_existing_rows_and_keeps_account_stats_consistent` |
| Stats cover each mailbox row exactly once | The one-statement union reads the overall totals and the grouped inner join in one snapshot. The primary key of `email_ai` assigns each classified email to one group. Subtracting the classified total gives unclassified mail. The account filter is applied to both parts. | `test_migration_indexes_existing_rows_and_keeps_account_stats_consistent`, existing category stats tests |
| Credential literals stay out of public configuration and provider-derived diagnostic fields | The settings model exposes key presence. A provider echoing the configured key as a successful reply or model ID previously returned it to the UI. Redaction now precedes truncation, handles text and structured MCP results for known expanded secrets, and buffers partial LLM key matches over stream boundaries. | `test_dpapi_roundtrip_and_public_models_never_serialize_key`, `test_probe_redacts_success_and_rejects_unrelated_function_names`, `test_mcp_result_redaction_precedes_truncation`, `test_stream_redaction_matches_redacting_the_complete_provider_output` |
| MIME and extracted links tolerate malformed input | `decode_bytes(b"\\x80", "undefined")` raised in the replacement fallback. A classifier could also accept a truncated URL prefix, and the heuristic could fail on `https://.`. The fallback now yields text, and extractors verify complete observed or valid candidates. | `test_bad_charsets_and_bytes_never_escape_the_mime_decoder`, `test_classifier_accepts_complete_observed_links_only`, `test_heuristic_ignores_incomplete_links_without_failing_classification` |
| Rule evaluation and template substitution are deterministic for fixed inputs | Rules use a stable DB order. Each field uses its first override, actions append in iteration order, and substitution walks each argument once. An unresolved placeholder discards its action. Rule approvals have a unique deduplication key and remain pending. | `test_rules_first_override_per_field_and_preserve_order_for_all_actions`, `test_nested_placeholders_expand_once_keep_types_and_reject_missing`, existing rule approval tests |
| Transport framing and timestamps preserve structure | JSON encoding escapes carriage returns and newlines before SSE framing. Adjacent events of the same type only merge their deltas. The timestamp conversion requires a UTC offset and normalizes to whole seconds. ICS folding counts UTF-8 bytes per character. | `test_sse_text_cannot_create_extra_frames_and_merge_preserves_order`, `test_thinking_tag_splits_are_independent_of_sse_fragment_boundaries`, `test_db_timestamps_are_utc_and_preserve_the_instant_to_seconds`, `test_ics_text_escape_round_trips_and_folds_utf8_without_splitting` |
| MCP and SMTP side effects respect local approval and delivery rules | The DB guard proves one local executor per approval. The two built-in SMTP tools remain approval-gated, and rule evaluation only creates approvals. A failed existing connection is reconnected on a later call, avoiding automatic replay of a call with uncertain outcome. | Existing `test_chat_streams_reads_directly_and_gates_writes`, `test_agent_send_reply_leaves_only_after_approval`, `test_tool_errors_timeouts_and_crashes_are_contained` |

## Verification and limits

`.\.venv\Scripts\python.exe -m pytest -v` passed **214 tests in 293.62 seconds**, including all 174 original tests and 40 property, invariant and regression cases. The two warnings are dependency deprecations from FastAPI telemetry and Starlette's TestClient.

The frontend contract tests and the Round 2 schema comparison cover all 80 public Pydantic models, 19 enums and the three contract maps. The comparison confirmed identical JSON schemas, ordered fields, required flags, field constraints and defaults. Git confirmed the contract files, frontend, desktop and all 174 original tests match the reference.

- The trigram index trades additional storage and writes for search latency. External SQLite maintenance that rewrites email rowids calls for an index rebuild. SQLite builds without the tokenizer use the original escaped LIKE path. Opening an existing unversioned database creates the indexes and may take longer on the first connection.
- The approval proof covers application transitions and the shipped SQLite triggers. Exactly-once delivery to an external SMTP or MCP provider would require provider-side idempotency or reconciliation after a disconnect or crash. An interrupted approval remains failed without replay.
- Windows DPAPI, path checks and transport isolation were checked in the local threat model. Concurrent filesystem replacement by a different local process after validation, arbitrary secret encodings returned by providers, and stderr from independently configured executable MCP servers remain outside the tested guarantees.
- The repository’s reachable history is the source for the regression catalog. Its deterministic and integration coverage and the new generative tests cover the bounded properties and environments listed here.
- Mail without a Message-ID still uses a stable header fingerprint to avoid repeated full-body downloads. Two such messages with identical Date, From, To and Subject can share a synthetic ID. Disambiguation would need further server evidence or a body fetch.

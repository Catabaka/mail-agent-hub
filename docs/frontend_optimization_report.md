# MailAgent Hub frontend optimization

Branch **optimize**. Reference commit **0966493**. The patch is in the working tree and has not been committed.

Scope: `frontend/src`, `frontend/dist` (rebuilt), `frontend/bench.mjs`, two new test files and the dev dependencies `fast-check` and `happy-dom`. Nothing under `backend/`, `mcp_servers/`, `contracts/`, `desktop/` or `tests/` was changed.

Verification:

| Check | Result |
| --- | --- |
| `npm test` | 7 files, 73 tests passed: the 45 existing tests unchanged, 19 property tests, 9 invariant tests |
| `npm run build` (`tsc --noEmit && vite build`) | passed |
| `pytest tests/test_frontend_contract.py` | 24 passed |

## Benchmark

`node bench.mjs` measures the current tree. `node bench.mjs --ref 0966493` extracts the baseline `frontend/src` with `git archive` and runs the same cases on it. Pure functions are called directly. The React cases mount real components in happy-dom and replay a mocked SSE stream through `fetch`. Each figure is the median of the samples, in milliseconds.

| Case | Baseline | Optimized | Speedup |
| --- | ---: | ---: | ---: |
| markdown.parse, 12 KB | 0.1148 | 0.1263 | 0.91× |
| markdown.stream, 12 KB in 1.5k deltas | 64.29 | 21.37 | 3.0× |
| markdown.render, 12 KB static | 0.5592 | 0.5223 | 1.07× |
| markdown.pathological lines | 470.07 | 0.0761 | ~6,200× |
| sse.push, 281 KB in 256 B chunks | 2.53 | 2.62 | 0.97× |
| sse.push, 281 KB single chunk | 2.23 | 2.29 | 0.97× |
| sse.push, 1 MB frame in 1 KB chunks | 282.42 | 1.20 | 235× |
| blocks.build + group, 11,695 events | 0.1013 | 0.1918 | 0.53× |
| blocks.stream, 652 events | 2.6165 | 0.3778 | 6.9× |
| layout fit, max and resize ×2000 | 0.5941 | 0.5734 | 1.04× |
| format list time and countdown ×5000 | 3.4195 | 1.9206 | 1.8× |
| react.chat stream: 323 chunks, 8 turns, 773 events | 930.02 | 62.94 | 14.8× |
| react.emaillist select, 500 rows | 14.73 | 0.2408 | 61× |
| react.emaillist clock tick, 500 rows | 14.40 | 0.1646 | 87× |
| Interval timers registered by the 500-row list | 501 | 1 | — |

Five cases improved by 60× or more: pathological markdown input, large SSE frames, list selection, the list clock tick, and the timer count. Chat streaming improved by about 15×. The parse, render, SSE throughput and layout cases were already linear and stayed within ±10%. Differences that small are inside run-to-run noise.

Not reached:

- **100× on chat streaming.** The 63 ms that remain are spent rendering the one turn that is streaming, plus markdown re-parsing from the last top-level blank line. Getting further would mean splitting the live paragraph into its own component or batching chunks per animation frame. Batching changes the "one render per SSE chunk" behaviour the UI has now, so it was not done.
- **`blocks.build` is 2× slower** (0.10 → 0.19 ms for 11.7k events). Block objects are now replaced instead of mutated, because `React.memo` and `appendBlock` rely on stable references for blocks that did not change. Full rebuilds only happen when a saved session is opened. The streaming path, `blocks.stream`, is 6.9× faster.

### Bundle

| Asset | Baseline | Optimized |
| --- | ---: | ---: |
| Initial JS | 366.93 kB (gzip 113.49) | 337.70 kB (gzip 106.55) |
| Lazy dialog chunks (4) | — | 29.55 kB (gzip 13.01) |
| CSS | 36.47 kB (gzip 7.46) | 36.95 kB (gzip 7.52) |

The initial download is 7.9% smaller, or 6.1% after gzip. The four configuration dialogs are now loaded with `React.lazy` when first opened. Total JS is unchanged (+0.1%).

## Lines of code

Counted by `node bench.mjs --loc` over `.ts`, `.tsx` and `.css` files. SLOC is non-blank lines that don't start with `//`. Both rows below are production code only; test files are excluded.

| Area | Files before → after | Physical before → after | SLOC before → after | SLOC change |
| --- | ---: | ---: | ---: | ---: |
| (root) `App.tsx`, `main.tsx`, `index.css` | 3 → 3 | 306 → 359 | 283 → 334 | +18% (absorbed `Resizer`) |
| api | 3 → 3 | 1,002 → 848 | 848 → 700 | −17% |
| components | 12 → 8 | 2,491 → 1,826 | 2,335 → 1,679 | −28% |
| dialogs | 4 → 4 | 1,146 → 735 | 1,085 → 679 | −37% |
| lib | 7 → 4 | 766 → 694 | 687 → 608 | −11% |
| store | 4 → 4 | 785 → 723 | 714 → 648 | −9% |
| **Total** | **33 → 26** | **6,496 → 5,185 (−20.2%)** | **5,952 → 4,648 (−21.9%)** | |

The 35–50% target was **not met**. Production code shrank by 21.9% in SLOC. Two parts can't be cut further without breaking the contract test or dropping a feature:

- `api/types.ts` (500 SLOC) needs at least 55 interfaces with one `  field?:` line each.
- `index.css` (150 SLOC) holds the theme tokens.

Without those two files, the rest of the code shrank by 23.7%. Going further would mean compressing JSX and class strings, which would be code golf.

Main removals:

- `RightPanel`, `AiCard`, `tags` and `Resizer` were merged into the components that use them.
- `cx`, `external` and `useNow` were folded into `lib/format.ts` and a shared clock.
- The dialogs use three shared hooks instead of hand-written busy, error and ticket state: `useAction` for latest-wins async actions with busy and error, `useLoad` for latest-wins loading, and `useDismiss`.
- `Modal` takes an `action` prop for its footer.
- The API client is a single typed table of the 47 endpoints.

## Bug → property catalog

Tests are in `src/lib/frontend.properties.test.ts`. Where an old implementation exists, the regex version from 0966493 is copied into the test file as a reference model.

| # | Past bug or guard | Property (test name) |
| --- | --- | --- |
| P1 | SSE parser re-ran a regex over a growing buffer, so it was quadratic | Any chunking gives the same events as the whole stream, with LF or CRLF and with ping frames. The frame count matches the old regex parser. ("任意切分都与整块解析得到相同事件…") |
| P2 | UTF-8 characters split across reads | `readEvents` is lossless for any byte-level cut, including cuts inside multi-byte characters such as 中 or 😀 ("字节流在 UTF-8 多字节字符中间被切开时无损") |
| P3 | 1 MB frame in 1 KB chunks took 282 ms | The same input finishes in under 150 ms ("1MB 单帧切成 1KB 小块仍是线性时间") |
| P4 | Every event copied the turn's event array and rebuilt all blocks | Folding with `appendBlock` equals `buildBlocks`, and `appendBlock` never mutates its input ("增量 appendBlock 折叠 ≡ buildBlocks…") |
| P5 | Text deltas merged into blocks | The concatenation of text blocks equals the concatenation of text deltas ("文字无损") |
| P6 | Step grouping hid approval cards | Flattening the groups returns the original blocks; approval tool blocks never appear inside a steps group; two steps groups are never adjacent ("分组：展开后等于原块序列…") |
| P7 | `INLINE_RE` was quadratic on runs of `[` | `inlineTokens` gives the same kind, start and end as the old regex on random strings over a small alphabet (1,000 runs) |
| P8 | Heading regex was cubic on lines of spaces | `headingOf` matches the old `HEADING` regex, including U+2028 (2,000 runs) |
| P9 | Table-delimiter regex was quadratic | `isDelimiterRow` matches the old `TABLE_DELIMITER` test (2,000 runs) |
| P10 | Every chunk re-parsed the whole message | `parseMarkdownState(prefix, prev)` equals a full `parseMarkdown(prefix)` for every prefix under random appended cuts |
| P11 | Markdown never renders raw HTML and only links to http, https or mailto | In SSR output every `href` passes `isSafeExternalUrl`, and `<script>`, `<img>` and `<iframe>` in the input never become elements |
| P12 | Pathological markdown inputs | A heading with 2,000 spaces, a delimiter row with 20,000 spaces and 20,000 `[` together take under 100 ms |
| P13 | `plainReason` sliced UTF-16 code units and could leave a lone surrogate | The output has no lone surrogates and at most `limit` code points |
| P14 | Corrupt or old layout preferences | `sanitizePrefs` is idempotent and keeps every width inside its limits, for any input |
| P15 | A narrow window squeezed out the detail pane | When the viewport is at least the sum of the active minimums plus `DETAIL_MIN`, the detail pane is at least `DETAIL_MIN` wide; `resizeColumn` stays within `[min, maxWidthFor]` |
| P16 | `formatListTime` recomputed day bounds for each row | The cached version equals the old implementation for any `now` and ±400 days |
| P17 | Countdown NaN and urgency order | The countdown tone does not drop when the deadline moves later; text never contains "NaN"; an invalid date gives empty text |
| P18 | Account form port validation | A port is accepted exactly when it is blank or an integer from 1 to 65535; `imap_port` carries the parsed value |
| P19 | `configIssues` crashed on unexpected `details.errors` | It never throws for any `details` value, including null items in the list |

## Invariants catalog

Tests are in `src/lib/frontend.invariants.test.ts`, which runs in happy-dom with a `fetch` stand-in. Each test decides when every response arrives. The file was also run unchanged against the 0966493 source tree: **7 of 9 fail there**, and each failure is the counterexample listed below.

| # | Invariant | Argument | Counterexample on 0966493 | Fix | Test |
| --- | --- | --- | --- | --- | --- |
| I1 | `streaming ⇔ controller ≠ null`. After `newSession` or `reset`, the old stream writes no state. | `send` keeps its own `controller`. `live()` compares it with `get().controller`. Every write after that point (`onEvent`, `finally`) checks `live()`, and `clear()` replaces the controller before the old stream can resume. | Start stream A, call new session, start stream B, then A sends a session event and ends. A's `finally` set `streaming: false` while B was still running, and A's session event overwrote `sessionId`. | `live()` guard in `store/chat.ts` | I1 |
| I2 | A turn stopped by the user has status `aborted` | After `streamChat` resolves, the status is chosen from `signal.aborted`. `stop()` only aborts the signal. | `stop()` mid-stream left the turn as `done`; the old test failed with `status: "done"` | `store/chat.ts` | I2 |
| I3 | A network failure adds exactly one error block, whatever the event count | The error path appends `{kind: "error"}` without reading earlier events | 150,000 events, then a reset connection, gave `RangeError: Maximum call stack size exceeded` from `Math.max(...events.map(seq))`. The old run also took 63 s, because every event copied the events array. | Error block appended directly; blocks updated incrementally | I3 |
| I4 | `stats` belongs to the latest requested account | A stats ticket is taken before the request; the response is applied only while it is still the latest | Switch to `acc_a`, then `acc_b`; b's response arrives first and a's last. The old store showed a's counts. | `statsTicket` in `store/data.ts` | I4 |
| I5 | A local approval decision is never undone by an older poll | `upsertApproval` takes the approvals ticket, so polls already in flight are discarded | A poll started, then the approval was executed, then the poll returned `pending`. The old store showed `pending`. | `approvalsTicket` in `store/data.ts` (also used by `resetDemo`) | I5 |
| I6 | `detail ≠ null ⇒ detail.id = selectedId` | Every path that changes `selectedId` goes through `selectEmail`, which takes the detail ticket. `switchWorkspace` calls `selectEmail(null)`. | Select `eml_1`, exit demo, then `getEmail` returns. The old store set `detail` while `selectedId` was null, so the composer offered to attach an email that was no longer selected. | `switchWorkspace` in `store/data.ts` | I6, plus I6′ (property: random select orders and response orders) |
| I7 | `localStorage` holds only layout numbers and booleans | `save()` writes `{widths, collapsed}` and nothing else. `sanitizePrefs` builds a new object from known keys, so extra fields are dropped. | none: holds on both versions | — | I7 |
| I8 | The email list registers one interval timer, whatever the row count | `DdlTag` subscribes to the shared clock through `useSyncExternalStore`, and the clock starts at most one timer | 200 rows registered 201 timers; the old run failed with `expected 201 ≤ 1` | `subscribeClock` / `useClock` in `components/ui.tsx` | I8 |
| I9 | Streaming markdown parsed incrementally equals a full parse | Every blank line ends all open blocks except fenced code. The parser records sync points only at top-level blank lines and only reuses sync points before the last complete line. That line still has a following line, so later appends cannot change how it parses. | none: the incremental parser is new | — | P10 (properties file) |

Further counterexamples found during the rewrite:

- **Heading regex cubic.** `# 标题` + 2,000 spaces + `x` took 824 ms in the old code. Fixed by the hand-written scanner `headingOf`. Tests: P8, P12.
- **Table-delimiter regex quadratic.** `|-` + 20,000 spaces + `x` was quadratic. Fixed by the split-based `isDelimiterRow`. Tests: P9, P12.
- **Runs of `[` quadratic.** `"[".repeat(20000)` took 122 ms through `INLINE_RE`. Fixed by a linear tokenizer that caches the last bracket scan. Tests: P7, P12.
- **Lone surrogate in `plainReason`.** It sliced at UTF-16 code units, so a cut could fall between the two halves of an emoji pair. It now slices by code points. Test: P13.
- **`configIssues` TypeError.** It threw on a `null` item in `details.errors`. That error was thrown inside the save `catch`, so the issue list was never shown. Test: P19.
- **Stale model list in the LLM dialog.** The old dialog dropped an in-flight "获取模型" request only when a list or an error was already showing. Editing the Base URL during the request let the old provider's list appear afterwards. Any Base URL edit now cancels the request (`useAction.reset`).

## Files

- `frontend/bench.mjs`: benchmark and LOC counter; `--ref <git ref>` measures any earlier version.
- `frontend/src/lib/frontend.properties.test.ts`: 19 fast-check properties.
- `frontend/src/lib/frontend.invariants.test.ts`: 9 invariant tests (happy-dom).
- Removed files: `components/RightPanel.tsx`, `components/AiCard.tsx`, `components/tags.tsx`, `components/Resizer.tsx`, `lib/cx.ts`, `lib/external.ts`, `lib/useNow.ts`. Their code now lives in `AgentPanel.tsx`, `EmailDetail.tsx`, `ui.tsx`, `App.tsx` and `format.ts`.
- `package.json`: dev dependencies `fast-check@4.11.0` and `happy-dom@21.0.4`.

Behaviour changes beyond the fixes above:

- A `tool_result` now attaches to the latest tool block with the same `call_id`, standalone approval blocks included. Results differ only on malformed streams.
- `streamChat(request, onEvent, signal)` takes a callback instead of a handlers object.
- The `Api` type export was removed.
- Dialog modules use default exports, which `React.lazy` needs.

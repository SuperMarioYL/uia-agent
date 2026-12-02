# Changelog

All notable changes to **uia-agent** are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/);
versioning follows [SemVer](https://semver.org/spec/v2.0.0.html).

## [0.11.0] — 2026-12-03

Fix-led release from a read of the shipped v0.10.0 source: four places where one
unreadable UIA control, one failed OCR extraction, or one misspelled environment
variable turned a recoverable per-step condition into a run-aborting exception.
Every fix completes a contract the code already documents; the UIA-first happy
path and the dependency-free core are unchanged.

### Fixed

- **fix-walk-stale-property-crash.** `_walk` guarded the per-node reads it
  remembered to wrap (`IsControlElement`, `IsEnabled`, `GetChildren`, the bbox
  *conversion*, the pattern/value *calls*) but not the property lookups
  themselves: `ControlTypeName` / `Name` / `AutomationId` (`uia_tree.py:178-181`),
  `getattr(control, "BoundingRectangle", None)` (`uia_tree.py:136`), the
  pattern-getter lookup (`uia_tree.py:108`) and `getattr(pattern, "Value", None)`
  (`uia_tree.py:129`). uiautomation raises `ElementNotAvailable` when a control
  vanishes mid-walk — the normal repaint race — so one stale leaf raised out of
  `snapshot_from` and every readable sibling was lost with it, even though the
  neighbouring reads in the same function degrade (bbox → zero box, `IsEnabled`
  → `True`, value → `None`, patterns → `[]`). Those reads now degrade the same
  way (role → `"Unknown"`, name/automation_id → `None`), so a named control whose
  label cannot be read is kept as an unnamed leaf with its patterns intact
  instead of aborting the snapshot.
- **fix-find-matching-stale-crash.** `_find_matching` (`actions.py:80-86`) read
  `ControlTypeName` / `Name` / `BoundingRectangle` off every live control with no
  guard. Re-resolution runs *after* the snapshot, precisely when a control can
  have disappeared (a dialog closed, a menu collapsed); the resulting
  `ElementNotAvailable` propagated out of `dispatch`, and `agent.run` catches only
  `ActionError`, so a stale sibling aborted the whole multi-step run at the CLI's
  generic `[error]` exit instead of becoming the per-step error the LLM can
  correct — the same contract the v0.9.0 coordinate-Click guard closed one call
  later. A read failure now skips that subtree and the DFS continues with the
  next sibling.
- **fix-vision-region-extraction-crash.** `fallback_regions` guards the
  screenshot (v0.7.0), `TesseractEngine.regions` guards `image_to_data` (v0.4.0)
  and `_vision_fallback_event` guards the click (v0.8.0) — but
  `engine.regions(image)` itself (`vision.py:231`) and the OCR-dict
  post-processing (`vision.py:138-141`, `int(data["left"][i])` &c.) were
  unguarded, so a raising engine, or a pytesseract payload whose column set
  differs from what the engine expects, aborted the run instead of degrading to
  the LLM step. The screenshotter's return value is now also unpacked under the
  screenshot guard. Both paths log and return `[]`, completing the vision
  contract for every step.
- **fix-provider-override-fail-open.** `default_client` (`llm.py:139-155`)
  normalized `UIA_AGENT_PROVIDER` and branched on `anthropic` / `openai`, then
  fell through to the key-presence default for anything else — so a typo
  (`UIA_AGENT_PROVIDER=opena`) silently selected Anthropic even with only
  `OPENAI_API_KEY` set, and the user never learned their explicit override was
  dropped. A non-empty unknown override now raises a clear `RuntimeError` naming
  the value and the accepted choices; valid overrides and the unset case are
  unchanged.

[0.11.0]: https://github.com/SuperMarioYL/uia-agent/releases/tag/v0.11.0

## [0.10.0] — 2026-10-26

Fix-led release from the post-ship artifact + metadata review: the demo GIF the
README leads with is no longer a traceback, the package metadata declares the
license the repository actually ships, and the changelog's own version links are
in lockstep again.

### Fixed

- **fix-demo-workflow-cli-deps.** `demo.yml` installed the CLI with
  `pip install --no-deps . typer pydantic`; pip's `--no-deps` is a global flag, so
  it applied to every requirement on the line and stripped `pydantic-core`
  (pydantic's compiled backend) plus typer's `annotated-doc`/`click`. `uia-agent
  --help` then died at import, and because `vhs` does not fail on a command's exit
  code the workflow still went green and committed that traceback into
  `assets/demo.gif` — the headline image embedded in both READMEs. `--no-deps` is
  now scoped to the project alone (its `uiautomation`/`pywinauto` pins are
  Windows-only and must not resolve on the Linux runner); the CLI's cross-platform
  runtime deps install with their own dependencies.
- **fix-pyproject-license-classifier.** `pyproject.toml` carried the Trove
  classifier `License :: OSI Approved :: MIT License` while the shipped `LICENSE`
  is Apache-2.0 and the `license` field already pointed at that file — so the
  package metadata told PyPI/GitHub (and any compliance scan) MIT. The classifier
  is now `License :: OSI Approved :: Apache Software License`.
- **fix-changelog-version-link-integrity.** The v0.9.0 heading had no `[0.9.0]:`
  reference definition — the only release heading without one, so GitHub rendered
  it as literal text — and the 0.1.0/0.2.0/0.3.0 references still pointed at the
  pre-rename owner `supermario-leo` (HTTP 404). The missing reference is added and
  the three dead ones now point at the live `SuperMarioYL` owner.

### Quality

- **quality-version-lockstep-changelog.** `tests/test_version_lockstep.py` — which
  claims "no future version bump can land half-done" — never read `CHANGELOG.md`,
  which is exactly how the link drift above landed. It now also pins the newest
  heading to `__version__`, asserts every version heading has a link reference, and
  asserts every reference points at the live owner.

[0.10.0]: https://github.com/SuperMarioYL/uia-agent/releases/tag/v0.10.0

## [0.9.0] — 2026-09-18

Fix-led release from the post-ship source + CI review: main's CI is green
again, and the coordinate-Click fallback becomes the last guarded native call
in the dispatch path.

### Fixed

- **fix-ci-uv-cache-lockfile.** `ci.yml` installs uv via `astral-sh/setup-uv@v3`
  with `enable-cache: true`; setup-uv's cache keys off `[**/uv.lock]` and
  hard-fails when no lockfile exists — every push to main since 2026-09-08 had
  a red check on both matrix legs. The cache now keys on `pyproject.toml`
  (`cache-dependency-glob`); committing a real `uv.lock` was rejected because
  the Windows-only `uiautomation`/`pywinauto` pins and the per-OS dependency
  subsets make a cross-platform lock fragile.
- **fix-click-fallback-guard.** `_do_click`'s coordinate-Click fallback
  (`actions.py`) caught only `TypeError` (the older-signature retry), so a COM
  failure — control vanished between resolve and click — propagated raw;
  `agent.run` catches only `ActionError`, so one dead pattern-less control
  aborted the whole multi-step run at the CLI's generic `[error]` exit. The
  fallback now raises `ActionError` on any non-`TypeError` failure (including
  inside the positional retry), making it a per-step error the LLM corrects
  next turn — the same contract the Invoke / Select / Expand / SendKeys /
  vision-click guards already hold.

### Quality

- **quality-version-lockstep-test.** `tests/test_version_lockstep.py` pins
  `__version__`, `pyproject.toml` and `web/site.json` (both `meta.content_version`
  and the top-level `content_version`) to the same version, so no future bump
  can land half-done.

[0.9.0]: https://github.com/SuperMarioYL/uia-agent/releases/tag/v0.9.0

## [0.8.0] — 2026-09-02

Two `type:fix` milestones hardening the shipped v0.7.0 source — both grounded
at file:line and verified by revert-able regression tests. The UIA-first happy
path and the dependency-free core are unchanged; every fix is a targeted guard
closing a contract gap the v0.7.0 (and v0.4.0) fixes left open.

### Fixed

- **fix-vision-click-crash.** `_vision_fallback_event` (`agent.py:109`)
  called `click_point(x, y)` unguarded. The v0.7.0 fix hardened the vision
  screenshot step (`vision.py:221`) and the OCR step (`vision.py:117-125`) so
  any failure degrades to the LLM step — the v0.4.0 contract that a
  vision-step failure must degrade — but the click that consumes the OCR region
  was the last unguarded step: `click_point` (`actions.py:220-231`) calls
  `auto.Click` with no try/except, and the failure propagated uncaught through
  `run`'s vision branch to the CLI's generic `[error]` exit, aborting the
  whole multi-step run on the first failed vision click. The call is now
  wrapped (logged, never silent) so a click failure returns `None` and the run
  falls through to the LLM step, completing the degrade contract to the click
  action itself — symmetric with the screenshot/OCR guards.
- **fix-key-sendkeys-unguarded.** `_do_key` (`actions.py:269`) called
  `auto.SendKeys(text, waitTime=0.0)` unguarded — the only dispatch helper
  whose native call was not wrapped after the v0.7.0 fix. Unlike `_do_type`
  (whose SendKeys input is escaped by `escape_sendkeys` to well-formed
  grammar), `_do_key` passes the LLM's raw text straight to SendKeys, so a
  malformed key sequence (an unbalanced brace or unknown key name) or any
  uiautomation runtime error raised a raw exception that propagated past
  `run`'s `ActionError`-only catch and aborted the whole run — asymmetric
  with `_do_click`/`_do_select`/`_do_expand`. The call is now wrapped in
  `try/except` raising a recoverable `ActionError(f"SendKeys failed for key
  {text!r}: {exc}") from exc`, so a failed shortcut becomes a per-step error
  the LLM can correct next turn. `_do_type` is intentionally left as-is: its
  failure is not evidenced.

[0.8.0]: https://github.com/SuperMarioYL/uia-agent/releases/tag/v0.8.0

## [0.7.0] — 2026-08-23

Four `type:fix` milestones hardening the shipped v0.6.0 source — all grounded
at file:line and verified by revert-able regression tests. The UIA-first happy
path and the dependency-free core are unchanged; every fix is a targeted guard
or offset correction on an existing dispatch / vision / adapter path.

### Fixed

- **fix-select-expand-unguarded-pattern.** `_do_select` (`actions.py:238`)
  called `pattern.Select()` unguarded and `_do_expand` (`actions.py:249`)
  called `pattern.Expand()` unguarded. A genuine pattern failure (control
  disabled / vanished between snapshot and dispatch) raised a raw exception
  that propagated past `agent.run`'s `ActionError`-only catch
  (`agent.py:188`) and aborted the whole multi-step run (CLI exit 1 / framework
  opaque error) — asymmetric with `_do_click`'s Invoke / SelectionItem
  handling (`actions.py:135-153`). Both calls are now wrapped in `try/except`
  raising a recoverable `ActionError(f"... failed on {control!r}: {exc}") from
  exc`, so a failed select / expand becomes a per-step `ActionResult(ok=False)`
  the LLM can correct next turn instead of aborting the run.
- **fix-vision-screenshot-crash.** `fallback_regions` (`vision.py:185`)
  called `shoot(app)` unguarded. `_default_screenshotter` raises
  `VisionUnavailable` when the `uiautomation` build exposes no screenshot
  helper or there is no live Windows session, and that exception propagated
  uncaught through `_vision_fallback_event` and `run`, aborting the whole run
  — contradicting the v0.4.0 contract that a vision-step failure must degrade
  to the LLM step. The call is now wrapped (logged, never silent) so a
  screenshot failure returns `[]` and the run falls through to the LLM step,
  symmetric with the `TesseractEngine.regions` guard.
- **fix-vision-ocr-coordinate-offset.** `_default_screenshotter` captured only
  the window's `BoundingRectangle`, so `pytesseract` returned window-relative
  coordinates, but `click_point` passed the center straight to `auto.Click`
  (`actions.py:230`) which expects screen-absolute coordinates. No window
  screen offset was added anywhere, so for any window not at screen origin
  `(0,0)` the vision fallback silently clicked an offset point reported as
  `ok=True`. The window's `(rect.left, rect.top)` screen offset is now threaded
  from `_default_screenshotter` (returns an `(image, offset)` pair) through
  `fallback_regions`, which adds it to each OCR region's bbox so click
  coordinates are screen-absolute.
- **fix-adapter-partial-trace-non-budget.** `_run_impl`
  (`adapters/__init__.py:103`, the body of the LangChain `UiaRunTool` and the
  MCP `uia_run` tool) only caught `AgentBudgetExceeded`. Any other
  run-aborting exception (`SnapshotError` when the window vanishes mid-run,
  the LLM refusal `RuntimeError`) propagated and discarded the whole buffered
  `lines` trace — asymmetric with the CLI, which streams each step live before
  its generic `[error]` exit. The `except` is broadened to catch any
  run-aborting error, append a trailing `[error]` line, and return the joined
  partial trace, completing the v0.5.0 trace-preservation contract to all
  run-aborting paths.

[0.7.0]: https://github.com/SuperMarioYL/uia-agent/releases/tag/v0.7.0

## [0.3.0] — 2026-07-17

Exposes the uia-agent action space over MCP (the committed `v0.3 — MCP server`
roadmap item) and hardens two genuine bugs found in the v0.2.0-shipped source.
The UIA-first happy path and the dependency-free core are unchanged — the MCP
surface is an opt-in extra, and the two fixes touch only the vision fallback
and an error message.

### Added

- **m7 — MCP server.** `uia_agent.adapters.mcp_server` exposes the `uia_dump` +
  `uia_run` tools over MCP stdio, so any MCP client (Claude Desktop, etc.) can
  drive a Windows app the same way the CLI does. Installable via
  `pip install uia-agent[mcp]`; started with `uia-agent mcp`. The module mirrors
  the v0.2.0 LangChain adapter pattern — the `mcp` SDK is imported lazily, the
  core stays dependency-free, and without the extra `build_server()` raises a
  clear typed `MCPUnavailable` error. The tool specs reuse the same
  framework-neutral `UiaToolSpec` as the LangChain / AutoGen / CrewAI bindings,
  so the run/dump schema is identical across every framework surface.

### Fixed

- **Vision OCR spin.** The `--vision` fallback no longer re-clicks the same
  OCR coordinate every step until the step budget is exhausted. When a click
  exposes nothing new in the UIA tree, the next dead step used to re-snapshot,
  re-OCR, and `max(regions, key=confidence)` returned the same region again —
  burning the whole budget on one point with no LLM consultation. The loop now
  records each clicked coordinate, drops already-clicked regions (±5px) from
  the candidate set before picking, and falls through to the normal LLM step
  when nothing fresh remains. The UIA-first path and the first-step OCR click
  are unchanged.
- **LLM provider install hint.** The `anthropic` / `openai` `ImportError`
  message no longer points at `pip install uia-agent[dev]` (whose `[dev]` extra
  only carries pytest/ruff/mypy and does not contain either SDK). It now names
  `pip install uia-agent` — the command that actually reinstalls these core
  dependencies — plus the bare-package fallback.

[0.3.0]: https://github.com/SuperMarioYL/uia-agent/releases/tag/v0.3.0

## [0.2.0] — 2026-06-22

Roadmap-execution release: three feature milestones land and two source bugs
are fixed. The UIA-first happy path and the dependency-free core are unchanged —
every new capability is an opt-in extra.

### Added

- **m4 — framework adapter layer.** `uia_agent.adapters` exposes the `dump` +
  `run` entry points as framework tools. A LangChain wrapper ships first
  (`from uia_agent.adapters.langchain_tool import UiaRunTool, UiaDumpTool`),
  installable via `pip install uia-agent[langchain]`; the AutoGen/CrewAI binding
  shares the same framework-neutral `UiaToolSpec` shape. Imports are lazy, so
  the core install never pulls LangChain.
- **m5 — OCR + bbox vision fallback.** `uia_agent.vision` adds a gated fallback
  (`uia-agent run --vision`, or `run(..., vision=True)`): when the pruned UIA
  tree yields zero actionable nodes for a step, the agent screenshots the
  window, runs OCR, and clicks the highest-confidence text region by coordinate
  instead of giving up. Needs `pip install uia-agent[vision]`; a UIA-rich step
  never enters the vision path.
- **m6 — living BENCHMARK.md scorecard.** A real hit-rate table keyed by
  `(app × LLM × version)`, backed by the dependency-free `uia_agent.benchmark`
  harness (`score_run` / `render_scorecard` / `average_hit_rate`). v0.2.0 panel
  averages 83% across the five reference apps.

### Fixed

- **OpenAI strict json_schema 400.** `ACTION_JSON_SCHEMA` now lists every
  property in `required` (`kind`, `target_id`, `text`, `reason`); OpenAI's
  strict structured-output mode rejected the previous two-field `required` with
  a 400 `invalid_schema`, which broke the entire OpenAI provider path.
- **SendKeys special-character mangling.** The `type` SendKeys fallback now
  escapes the `{ } ( ) + ^ % ~` metacharacters and translates newlines to
  `{Enter}` (`actions.escape_sendkeys`), so multi-line / punctuated payloads —
  including the headline haiku demo — round-trip byte-for-byte instead of being
  silently corrupted. The Value-pattern path is unaffected.

[0.2.0]: https://github.com/SuperMarioYL/uia-agent/releases/tag/v0.2.0

## [0.1.0] — 2026-05-27

Initial public release. Three milestones land together.

### m1 — dump UIA tree
- `uia-agent dump --app <name>` prints a pruned UIA snapshot as JSON.
- Pruning rules wired: invisible / off-screen / unnamed-leaf nodes dropped,
  depth ≤ 12, total nodes ≤ 400.
- Stable node id is `sha1(role, name, automation_id, depth_path)[:12]` so two
  snapshots of the same window agree on ids even after content changes.
- Cross-platform unit tests use a fake control tree; live Windows tests run
  under the `windows_only` pytest marker.

### m2 — execute actions
- `uia-agent run --app <name> "<instruction>"` runs the observe → think → act
  loop with a default 25-step budget.
- Action vocabulary: `click`, `type`, `select`, `expand`, `key`, `wait`, `done`.
- Each action dispatches through a real UIA pattern (Invoke / Value /
  SelectionItem / ExpandCollapse) when one exists, with a SendKeys fallback
  for `type` and a global-shortcut path for `key`.
- LLM step uses provider-native structured output:
  Anthropic tool-use *or* OpenAI JSON-schema. No regex parsing of free text.

### m3 — demo + benchmark scaffolding
- Bundled examples: `examples/notepad_demo.py`, `examples/calculator_demo.py`.
- `docs/demo.tape` script for the README screencap (vhs).
- `BENCHMARK.md` shape will land alongside the first benchmark run; see
  [README §Roadmap](./README.md#roadmap).

[0.1.0]: https://github.com/SuperMarioYL/uia-agent/releases/tag/v0.1.0

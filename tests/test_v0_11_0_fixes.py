"""Regression tests for the v0.11.0 source-audit fixes.

Four independent fixes, each with tests that fail on the v0.10.0 code and pass
once the corresponding fix is applied.

Fix 1 (fix-walk-stale-property-crash): ``_walk`` guarded the per-node reads it
remembered to wrap (``IsControlElement``, ``IsEnabled``, ``GetChildren``, the
bbox *conversion*, the pattern/value *calls*) but not the property lookups
themselves: ``ControlTypeName`` / ``Name`` / ``AutomationId``
(``uia_tree.py:178-181``), ``getattr(control, "BoundingRectangle", None)``
(``uia_tree.py:136``), the pattern-getter lookup (``uia_tree.py:108``) and
``getattr(pattern, "Value", None)`` (``uia_tree.py:129``). uiautomation raises
``ElementNotAvailable`` when a control vanishes mid-walk (a normal repaint
race), so one stale leaf destroyed the whole snapshot — every other unreadable
field in the same walk already degrades (bbox → zero box, ``IsEnabled`` →
``True``, value → ``None``, patterns → ``[]``).

Fix 2 (fix-find-matching-stale-crash): ``_find_matching`` (``actions.py:80-86``)
reads ``ControlTypeName`` / ``Name`` / ``BoundingRectangle`` off every live
control unguarded. Re-resolution runs *after* the snapshot, so a control that
vanished in between raises there; ``agent.run`` only catches ``ActionError``,
so a stale sibling aborted the whole run instead of being skipped — the same
contract the v0.9.0 coordinate-Click guard closed one call later.

Fix 3 (fix-vision-region-extraction-crash): ``fallback_regions`` guards the
screenshot (v0.7.0), ``TesseractEngine.regions`` guards ``image_to_data``
(v0.4.0) and ``_vision_fallback_event`` guards the click (v0.8.0) — but
``engine.regions(image)`` itself (``vision.py:231``) and the OCR-dict
post-processing (``vision.py:138-141``) were unguarded, so a raising engine or
a differently shaped pytesseract payload aborted the run instead of degrading
to the LLM step.

Fix 4 (fix-provider-override-fail-open): ``default_client`` (``llm.py:139-155``)
lowercases ``UIA_AGENT_PROVIDER`` and branches on ``anthropic`` / ``openai``,
then falls through to the default order for anything else — a typo
(``UIA_AGENT_PROVIDER=opena``) silently selects Anthropic even with only
``OPENAI_API_KEY`` set, i.e. the explicit override is dropped without a word.
"""

from __future__ import annotations

import sys
import types

import pytest

import uia_agent.llm as llm
from uia_agent import agent
from uia_agent.actions import _find_matching
from uia_agent.uia_tree import UIANode, snapshot_from
from uia_agent.vision import TextRegion, fallback_regions


class _Rect:
    def __init__(self, left: int, top: int, right: int, bottom: int) -> None:
        self.left = left
        self.top = top
        self.right = right
        self.bottom = bottom


class _Control:
    """Minimal fake UIA control for the walk / resolve tests.

    ``fail`` names properties or accessors whose *read* raises
    ``RuntimeError("ElementNotAvailable")`` — exactly what uiautomation does
    when a control disappears between two reads. ``__getattribute__`` is used
    (rather than a property) so a single hook can model any read, including
    method lookups like ``GetInvokePattern``.
    """

    def __init__(
        self,
        *,
        role: str = "Button",
        name: str = "",
        bbox: tuple[int, int, int, int] = (0, 0, 60, 20),
        children: tuple[_Control, ...] = (),
        patterns: tuple[str, ...] = (),
        fail: tuple[str, ...] = (),
    ) -> None:
        object.__setattr__(self, "_fail", frozenset(fail))
        self.ControlTypeName = f"{role}Control"
        self.Name = name
        self.AutomationId = ""
        self.IsEnabled = True
        self.IsControlElement = True
        self.BoundingRectangle = _Rect(*bbox)
        self._children = list(children)
        self._patterns = set(patterns)

    def __getattribute__(self, item: str) -> object:
        if item in object.__getattribute__(self, "_fail"):
            raise RuntimeError("ElementNotAvailable")
        return object.__getattribute__(self, item)

    def GetChildren(self) -> list[_Control]:
        return self._children

    def GetInvokePattern(self) -> object | None:
        return object() if "Invoke" in self._patterns else None


# === Fix 1: an unreadable property must not abort the whole snapshot =========


@pytest.mark.parametrize(
    "attr",
    ["ControlTypeName", "Name", "AutomationId", "BoundingRectangle", "GetInvokePattern"],
)
def test_snapshot_survives_one_unreadable_property(attr: str) -> None:
    """v0.10.0 raised ElementNotAvailable out of ``snapshot_from`` when a single
    per-node read failed, taking every readable sibling down with it."""
    root = _Control(
        role="Window",
        name="App",
        bbox=(0, 0, 800, 600),
        children=[
            _Control(name="OK", patterns=("Invoke",)),
            _Control(name="HalfGone", patterns=("Invoke",), fail=(attr,)),
        ],
    )

    snap = snapshot_from(root)

    names = [child.name for child in snap.children]
    assert "OK" in names, "one unreadable sibling must not drop the readable ones"


def test_unreadable_name_degrades_instead_of_dropping_the_node() -> None:
    """A control that still exposes an actionable pattern is worth keeping even
    when its label cannot be read: the node degrades to an unnamed leaf."""
    root = _Control(
        role="Window",
        name="App",
        bbox=(0, 0, 800, 600),
        children=[_Control(name="HalfGone", patterns=("Invoke",), fail=("Name",))],
    )

    snap = snapshot_from(root)

    assert len(snap.children) == 1
    stale = snap.children[0]
    assert stale.name is None
    assert stale.patterns == ["Invoke"], "pattern reads still work and must be kept"


def test_unreadable_value_property_degrades_to_none() -> None:
    """``_read_value`` read ``pattern.Value`` outside its try block, so a Value
    pattern that raises killed the snapshot; it must degrade to ``None``."""

    class _RaisingValuePattern:
        @property
        def Value(self) -> str:
            raise RuntimeError("ElementNotAvailable")

    class _Edit(_Control):
        def GetValuePattern(self) -> object:
            return _RaisingValuePattern()

    root = _Control(
        role="Window",
        name="App",
        bbox=(0, 0, 800, 600),
        children=[_Edit(name="filename")],
    )

    snap = snapshot_from(root)

    assert snap.children[0].name == "filename"
    assert snap.children[0].value is None


# === Fix 2: re-resolution skips a stale control instead of aborting ==========


def test_find_matching_skips_a_stale_sibling_and_finds_the_target() -> None:
    """v0.10.0 read ``Name`` unguarded in ``_find_matching``; a control that
    vanished after the snapshot raised there and aborted the run."""
    target = UIANode(
        id="t", role="Button", name="OK", bbox=(0, 0, 50, 20), patterns=["Invoke"]
    )
    live = _Control(
        role="Window",
        name="App",
        bbox=(0, 0, 800, 600),
        children=[
            _Control(name="Gone", fail=("Name",)),  # stale, walked first
            _Control(name="OK", bbox=(0, 0, 50, 20)),
        ],
    )

    found = _find_matching(live, target)

    assert found is live._children[1], "the stale sibling must be skipped, not fatal"


# === Fix 3: OCR region extraction degrades like every other vision step ======


class _RaisingOCR:
    def regions(self, image: object) -> list[TextRegion]:
        raise RuntimeError("pytesseract exploded")


class _StubOCR:
    def regions(self, image: object) -> list[TextRegion]:
        return [TextRegion(text="Save", bbox=(10, 20, 30, 40), confidence=0.9)]


def test_fallback_regions_degrades_when_ocr_engine_raises() -> None:
    assert (
        fallback_regions("App", ocr=_RaisingOCR(), screenshotter=lambda _app: object())
        == []
    )


def test_fallback_regions_degrades_when_screenshotter_returns_a_bad_shape() -> None:
    """The screenshotter's return value is consumed under the same guard that
    protects the call: an unexpected shape must not escape as a ValueError."""
    shot = (object(), (0, 0), "extra")
    assert (
        fallback_regions("App", ocr=_StubOCR(), screenshotter=lambda _app: shot) == []
    )


def test_ragged_tesseract_payload_degrades_to_no_regions(monkeypatch) -> None:
    """A pytesseract version whose OCR dict lacks a column made
    ``TesseractEngine.regions`` raise ``KeyError`` past every guard."""
    mod = types.ModuleType("pytesseract")

    class _Output:
        DICT = "dict"

    mod.Output = _Output  # type: ignore[attr-defined]

    def image_to_data(image: object, output_type: object = None) -> dict[str, list]:
        # 'left' column missing — a shape/version mismatch, not a bad image.
        return {"text": ["Save"], "conf": ["90"], "top": [1], "width": [5], "height": [5]}

    mod.image_to_data = image_to_data  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "pytesseract", mod)

    assert fallback_regions("App", screenshotter=lambda _app: object()) == []


def test_vision_ocr_failure_degrades_to_llm_step(monkeypatch) -> None:
    """End-to-end: a dead tree whose OCR step raises must fall through to the
    LLM step (the v0.4.0 vision contract), not abort the run."""

    dead_tree = UIANode(
        id="root",
        role="Window",
        name="Legacy",
        bbox=(0, 0, 800, 600),
        children=[
            UIANode(
                id="canvas",
                role="Pane",
                name="render surface",
                bbox=(0, 0, 800, 600),
                patterns=[],
            )
        ],
    )

    class _DoneLLM:
        def __init__(self) -> None:
            self.calls = 0

        def next_action(self, *, system: str, user: str):  # noqa: ANN001
            from uia_agent.actions import Action

            self.calls += 1
            return Action(kind="done", reason="OCR failed; giving up gracefully")

    llm_stub = _DoneLLM()
    events = list(
        agent.run(
            "Legacy",
            "click save",
            max_steps=2,
            llm=llm_stub,
            snapshotter=lambda _app: dead_tree,
            settle_seconds=0.0,
            vision=True,
            ocr=_RaisingOCR(),
            screenshotter=lambda _app: object(),
        )
    )

    assert llm_stub.calls == 1
    assert events[-1].action.kind == "done"


# === Fix 4: a misspelled UIA_AGENT_PROVIDER must not be silently ignored =====


class _StubAnthropic:
    pass


class _StubOpenAI:
    pass


def _stub_clients(monkeypatch) -> None:  # noqa: ANN001
    monkeypatch.setattr(llm, "AnthropicClient", lambda: _StubAnthropic())
    monkeypatch.setattr(llm, "OpenAIClient", lambda: _StubOpenAI())
    monkeypatch.setenv("ANTHROPIC_API_KEY", "a")
    monkeypatch.setenv("OPENAI_API_KEY", "b")


def test_unknown_provider_override_raises_instead_of_falling_back(monkeypatch) -> None:
    """v0.10.0 silently used the default provider for ``UIA_AGENT_PROVIDER=opena``
    even though the user explicitly asked for OpenAI."""
    _stub_clients(monkeypatch)
    monkeypatch.setenv("UIA_AGENT_PROVIDER", "opena")

    with pytest.raises(RuntimeError, match="UIA_AGENT_PROVIDER"):
        llm.default_client()


def test_known_provider_override_still_selects_that_provider(monkeypatch) -> None:
    _stub_clients(monkeypatch)

    monkeypatch.setenv("UIA_AGENT_PROVIDER", "OpenAI")
    assert isinstance(llm.default_client(), _StubOpenAI)

    monkeypatch.setenv("UIA_AGENT_PROVIDER", "anthropic")
    assert isinstance(llm.default_client(), _StubAnthropic)

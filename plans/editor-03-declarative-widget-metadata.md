# Plan 3: Declarative widget metadata in core

> Working document for the GUI-editor follow-up work on branch
> `claude/arcade-gui-editor-zzmvy3`. Remove the `plans/` directory before
> merging upstream.

## Goal

Today the editor package (`arcade/gui/experimental/editor/registry.py`)
hand-maintains a list of editable constructor properties for every supported
widget class. This plan moves that knowledge onto the widget classes
themselves as declarative metadata, so that:

1. the editor derives its registry automatically from the classes,
2. third-party widget authors only add a class attribute to become editable,
3. live widget trees can be introspected back into a spec
   (`spec_from_widget`), enabling "open an existing code-built UI in the
   editor".

## Non-goals

- Do NOT change the spec JSON format, the editor UI, or any public function
  signature of the editor package (`build_ui`, `load_ui`, `export_python`,
  `get_widget_type`, `register_widget_type`, `PropDef`, `WidgetType` must
  keep working — the existing tests in `tests/unit/gui/test_exp_editor.py`
  must pass unchanged).
- Do NOT auto-derive metadata by inspecting `__init__` signatures. The
  metadata is written by hand, it is just *located* on the class now.
- Do NOT add metadata for widget types the editor does not support yet
  (`UIDropdown`, `UITextureButton`, `UIImage`, ...).

## Ground rules (read before coding)

- Work on branch `claude/arcade-gui-editor-zzmvy3`, push to the same branch.
- Run everything through `uv` from the repo root (`/home/user/arcade`).
  Running `uv run` from another cwd silently uses the wrong environment.
- Tests need a virtual display:
  `xvfb-run --auto-servernum uv run pytest tests/unit/gui/ -q`
- Lint/format before committing:
  `uv run ruff format arcade/gui/ && uv run ruff check arcade/gui/`
- Type check only your files (the repo has pre-existing mypy errors
  elsewhere): `uv run mypy arcade/gui/experimental/editor/ arcade/gui/metadata.py 2>&1 | grep -v "arcade/__init__\|hitbox\|context.py"`
- One commit per phase (3 commits total), descriptive messages prefixed
  with `GUI:`.

## Files to read first (orientation)

1. `arcade/gui/experimental/editor/registry.py` — the current `PropDef`,
   `WidgetType`, `register_widget_type`, and the hardcoded
   `register_widget_type(WidgetType(...))` block at the bottom. This block
   is the single source of truth for what the metadata must contain —
   transcribe it, do not invent new props.
2. `arcade/gui/experimental/editor/spec.py` — `UISpecNode`.
3. `arcade/gui/widgets/__init__.py` — `UIWidget` base class, `_ChildEntry`
   (a NamedTuple `(child, data)`; `data` holds the kwargs passed to
   `add()`), the `_children` ListProperty.
4. `tests/unit/gui/test_exp_editor.py` — existing tests, they must not break.

---

## Phase 1 — core metadata module + class attributes

### 1.1 New module `arcade/gui/metadata.py`

A leaf module: it must import **nothing** from `arcade.gui` (only stdlib) to
avoid import cycles, since widget modules will import it.

```python
"""Declarative metadata describing serializable widget constructor properties.

Widget classes can expose a ``UI_EDITOR_META`` class attribute so tools such
as the experimental GUI editor (arcade.gui.experimental.editor) can create,
serialize and edit them without hand-maintained registries.

This is experimental API and may change without deprecation warnings.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any

__all__ = ["UIPropInfo", "UIWidgetMeta", "size_hint_props", "AUTO_GETTER"]

AUTO_GETTER = "__auto__"
"""Sentinel: read the attribute with the prop's name, fall back to ``_name``."""


@dataclass(frozen=True)
class UIPropInfo:
    """Describes a single serializable constructor property of a widget.

    Args:
        name: Constructor argument name. The special names ``size_hint_x``
            and ``size_hint_y`` are combined into the ``size_hint`` tuple
            by consumers.
        kind: One of ``str``, ``float``, ``int``, ``opt_float``, ``bool``,
            ``color``, ``choice``.
        default: Value assumed when the property is not given.
        choices: Allowed values for ``kind="choice"``.
        getter: How to read the current value from a live widget.
            ``AUTO_GETTER`` (default) tries the attribute ``name`` then
            ``_name``; a string names an attribute; ``None`` marks the
            property as write-only (introspection skips it).
    """

    name: str
    kind: str
    default: Any = None
    choices: tuple[str, ...] = ()
    getter: str | None = AUTO_GETTER


@dataclass(frozen=True)
class UIWidgetMeta:
    """Editor metadata for one widget class, exposed as ``UI_EDITOR_META``."""

    props: tuple[UIPropInfo, ...] = ()
    container: bool = False
    add_params: tuple[UIPropInfo, ...] = ()
    palette_defaults: dict[str, Any] = field(default_factory=dict)
    default_size_hint: tuple[float | None, float | None] = (None, None)

    def extend(self, *extra_props: UIPropInfo, **overrides: Any) -> UIWidgetMeta:
        """Copy with additional props appended and/or fields overridden.

        Props in ``extra_props`` replace existing props with the same name.
        """
        by_name = {p.name: p for p in self.props}
        for p in extra_props:
            by_name[p.name] = p
        return replace(self, props=tuple(by_name.values()), **overrides)


def size_hint_props(
    default: tuple[float | None, float | None] = (None, None),
) -> tuple[UIPropInfo, UIPropInfo]:
    """The two pseudo-props for size_hint, with per-class defaults."""
    return (
        UIPropInfo("size_hint_x", "opt_float", default[0], getter=None),
        UIPropInfo("size_hint_y", "opt_float", default[1], getter=None),
    )
```

Export from `arcade/gui/__init__.py`: add
`from arcade.gui.metadata import UIPropInfo, UIWidgetMeta` and add both names
to `__all__` (keep the list sorted the way it currently is — it is roughly
alphabetical).

### 1.2 Attach `UI_EDITOR_META` to the supported classes

Transcribe the prop lists **exactly** from the bottom block of
`registry.py` (names, kinds, defaults, choices, palette_defaults,
default_size_hint). Add the metadata as a class attribute *inside the class
body*, right after the class docstring / existing class attributes.
Annotate as `UI_EDITOR_META: ClassVar[UIWidgetMeta] = UIWidgetMeta(...)`
(import `ClassVar` from `typing` where missing).

Getter choices (verified against the current implementation — use these
values, do not guess):

| Class / file | prop | getter |
|---|---|---|
| `UIAnchorLayout` (`widgets/layout.py`) | only `size_hint_props((1, 1))` | — |
| `UIBoxLayout` (`widgets/layout.py`) | `vertical`, `align` | AUTO (plain attributes) |
| | `space_between` | `"_space_between"` |
| `UIGridLayout` (`widgets/layout.py`) | `column_count`, `row_count`, `align_horizontal`, `align_vertical` | AUTO |
| | `horizontal_spacing`, `vertical_spacing` | `"_horizontal_spacing"` / `"_vertical_spacing"` |
| `UIFlatButton` (`widgets/buttons.py`) | `text` (property), `width`, `height` (rect properties) | AUTO |
| | `multiline` | `None` (forwarded into the internal label, not readable) |
| `UILabel` (`widgets/text.py`) | `text`, `width`, `height` | AUTO |
| | `font_size`, `bold`, `italic`, `multiline`, `align`, `text_color` | `None` |
| `UIInputText` (`widgets/text.py`) | `text`, `width`, `height` | AUTO; `font_size` → `None` |
| `UITextArea` (`widgets/text.py`) | `text`, `width`, `height` | AUTO; `font_size`, `multiline` → `None` |
| `UISlider` (`widgets/slider.py`) | `value`, `min_value`, `max_value`, `width`, `height` | AUTO (all plain attributes/properties) |
| `UISpace` (`widgets/__init__.py`) | `width`, `height`, `color` | AUTO (`color` is a property returning `_bg_color`) |
| `UIDummy` (`widgets/__init__.py`) | `width`, `height` | AUTO |

`add_params` move to the metadata of the *container* classes:

- `UIAnchorLayout.UI_EDITOR_META.add_params` = the current
  `_ANCHOR_ADD_PARAMS` (anchor_x/anchor_y choices + align_x/align_y floats).
- `UIGridLayout.UI_EDITOR_META.add_params` = the current `_GRID_ADD_PARAMS`.
- `UIBoxLayout` is a container with empty `add_params`.

For the add-param `UIPropInfo`s set `getter=None` (they are read from
`_ChildEntry.data`, not from the widget).

Import in the widget modules: `from arcade.gui.metadata import UIPropInfo, UIWidgetMeta, size_hint_props`.
This cannot cycle because `metadata.py` imports nothing from arcade.

### 1.3 Verify Phase 1

- `xvfb-run --auto-servernum uv run python -c "import arcade; print(arcade.gui.UIFlatButton.UI_EDITOR_META)"`
  (even a bare `import arcade` needs a display in this environment; if this
  raises an ImportError, there is an import cycle — fix by keeping
  `metadata.py` dependency-free).
- Full suite still green:
  `xvfb-run --auto-servernum uv run pytest tests/unit/gui/ -q`
- New test file `tests/unit/gui/test_widget_metadata.py`:
  - every supported class has `UI_EDITOR_META` with non-empty `props`
    (parametrize over the 10 classes),
  - `UIWidgetMeta.extend()` replaces same-named props and appends new ones,
  - `size_hint_props((1, 1))[0].default == 1`.

Commit: `GUI: Add declarative editor metadata to core widgets`

---

## Phase 2 — derive the editor registry from metadata

All changes in `arcade/gui/experimental/editor/registry.py`.

### 2.1 Replace the local dataclasses with aliases

- Delete the local `PropDef` and replace with
  `from arcade.gui.metadata import UIPropInfo as PropDef` (keep the name
  `PropDef` exported — `editor.py`, `export.py` and the tests import it).
- Keep the `WidgetType` dataclass (it additionally carries `name` and
  `cls`), but its `props`/`add_params` fields now hold `UIPropInfo` tuples.

### 2.2 New function `register_widget_class`

```python
def register_widget_class(cls: type[UIWidget], *, name: str | None = None) -> None:
    """Register a widget class using its ``UI_EDITOR_META`` attribute."""
    meta = getattr(cls, "UI_EDITOR_META", None)
    if meta is None:
        raise ValueError(
            f"{cls.__name__} has no UI_EDITOR_META attribute. Either add one "
            "(see arcade.gui.metadata) or use register_widget_type() for full control."
        )
    register_widget_type(
        WidgetType(
            name=name or cls.__name__,
            cls=cls,
            props=meta.props,
            container=meta.container,
            add_params=meta.add_params,
            palette_defaults=dict(meta.palette_defaults),
            default_size_hint=meta.default_size_hint,
        )
    )
```

### 2.3 Replace the hardcoded registration block

Delete the ~200-line `register_widget_type(WidgetType(...))` block at the
bottom and the `_SIZE_HINT_PROPS` / `_ANCHOR_ADD_PARAMS` / `_GRID_ADD_PARAMS`
constants (now living on the classes). Replace with:

```python
for _cls in (
    UIAnchorLayout, UIBoxLayout, UIGridLayout, UIFlatButton, UILabel,
    UIInputText, UITextArea, UISlider, UISpace, UIDummy,
):
    register_widget_class(_cls)
```

The registration **order defines the palette order** in the editor — keep
this exact order.

### 2.4 Export

Add `register_widget_class` to `registry.py`'s `__all__` and to
`arcade/gui/experimental/editor/__init__.py` (import + `__all__`).

### 2.5 Verify Phase 2

The point of this phase is *behavioral equivalence*. Before deleting the old
block, capture the old registry once:

```python
# scratch script, run with: xvfb-run --auto-servernum uv run python scratch.py
from arcade.gui.experimental.editor.registry import _REGISTRY
import pprint
pprint.pprint({k: (v.props, v.container, v.add_params, v.palette_defaults,
                   v.default_size_hint) for k, v in _REGISTRY.items()})
```

Run it before and after the refactor (getter fields are new — compare
name/kind/default/choices only) and diff the output. Then:

- `xvfb-run --auto-servernum uv run pytest tests/unit/gui/ -q` (all green,
  especially `test_exp_editor.py` which exercises build/export/editor).
- Add a test: registering a custom widget class end to end —

```python
def test_register_widget_class(window):
    from arcade.gui import UISpace, UIWidgetMeta, UIPropInfo

    class MyBadge(UISpace):
        UI_EDITOR_META = UIWidgetMeta(
            props=(UIPropInfo("width", "float", 1), UIPropInfo("height", "float", 1)),
            palette_defaults={"width": 30, "height": 30},
        )

    register_widget_class(MyBadge)
    try:
        root, _ = build_ui(UISpecNode(type="MyBadge", props={"width": 42, "height": 7}))
        assert root.width == 42
    finally:
        _REGISTRY.pop("MyBadge")  # don't leak into other tests
```

Commit: `GUI: Derive editor widget registry from core metadata`

---

## Phase 3 — introspection: live widgets → spec

New module `arcade/gui/experimental/editor/introspect.py` with one public
function:

```python
def spec_from_widget(widget: UIWidget) -> UISpecNode
```

### 3.1 Resolving the widget type

Build a reverse lookup lazily from the registry: `{wt.cls: name}`. For a
widget, walk `type(widget).__mro__` and use the first class found in the
lookup. This maps unknown subclasses to their nearest registered base (e.g.
a custom `UIFlatButton` subclass is edited as a flat button). If no class in
the MRO is registered, raise `ValueError` naming the class — the caller
decides (see 3.3 for children).

### 3.2 Reading props

For each `PropDef` in the resolved `WidgetType.props`:

- skip `size_hint_x`/`size_hint_y` (handled below) and props with
  `getter is None`;
- resolve the value: if `getter == AUTO_GETTER`, try
  `getattr(widget, prop.name)`, then `getattr(widget, "_" + prop.name)`,
  skip the prop if neither exists; otherwise `getattr(widget, prop.getter)`;
- convert: `Color`/tuple values of kind `color` → `list(value)[:4]`;
  floats of kind `float`/`int` stay as read;
- **skip the prop if the read value equals `prop.default`** — keeps specs
  minimal, matching what the editor produces.

size_hint handling: if `widget.size_hint` is not None and differs from
`WidgetType.default_size_hint`, write `size_hint_x`/`size_hint_y` into
`props` (each axis only if it differs from the class default axis).

### 3.3 Children and layout params

Only descend if `WidgetType.container` is True. This rule automatically
skips internal children such as the `UILabel` inside a `UIFlatButton`
(buttons are registered as non-containers).

For each entry in `widget._children` (the NamedTuple `(child, data)`):

- try `spec_from_widget(child)`; if it raises `ValueError` (unregistered
  class), emit `warnings.warn(f"Skipping non-editable widget {child!r}")`
  and continue;
- layout params: filter `entry.data` to the names in the parent's
  `add_params`, drop `None` values and values equal to the add-param
  default, store the remainder in `child_spec.layout`.

### 3.4 Wire-up and docs

- Export `spec_from_widget` from the editor `__init__.py`.
- Extend the `__init__.py` docstring with the round-trip story:

```python
    # open an existing, code-built UI in the editor
    from arcade.gui.experimental.editor import UIEditorView, spec_from_widget
    window.show_view(UIEditorView(spec=spec_from_widget(my_root_widget)))
```

- Add a CHANGELOG bullet under the existing editor entry in the
  `## Unreleased` section.

### 3.5 Tests (extend `tests/unit/gui/test_exp_editor.py` or a new file)

1. **Round trip**: take the existing `sample_spec()` helper, do
   `root, _ = build_ui(sample_spec())` then `spec_from_widget(root)` and
   compare with the original spec. Caveat: the comparison only holds if
   every prop in the sample differs from its default and is readable —
   build a dedicated sample using only AUTO-getter props (`text`, `width`,
   `height`, `vertical`, `space_between`, anchor layout params) and compare
   node-by-node (`type`, `props`, `layout`, child count).
2. **Non-container internals skipped**: `spec_from_widget` of a built
   `UIFlatButton` has no children.
3. **Unknown child warns and is skipped**: add a plain `UIWidget()` to a
   built `UIAnchorLayout`, assert `pytest.warns(UserWarning)` and that the
   resulting spec has no child for it.
4. **Editor accepts an introspected spec**:
   `UIEditorView(spec=spec_from_widget(root))` then
   `view.ui.execute_layout(); view.ui.draw()` — no exception.

Commit: `GUI: Add widget-tree introspection (spec_from_widget) to the editor`

---

## Pitfalls learned while building the editor (do not rediscover these)

- `UILabel` forwards unknown kwargs to pyglet's `Label` — never pass
  `size_hint_min` etc. to it; you get
  `TypeError: Label.__init__() got an unexpected keyword argument`.
- Creating a `UIFlatButton` with `size_hint=(1, ...)` triggers a
  UserWarning about fixed width vs size_hint; the editor wraps creation in
  `_flex_button()` (see `editor.py`) to silence it. Don't remove that.
- Grid layout children with out-of-range `column`/`row` crash the layout
  algorithm at *draw* time — `layout_kwargs()` clamps them; keep the clamp.
- Everything GUI needs a window: tests use the `window` fixture; scratch
  scripts need `arcade.Window(...)` created first and must run under
  `xvfb-run --auto-servernum`.
- After `uv run ruff format`, re-read files before further edits.

## Definition of done

- [ ] `arcade/gui/metadata.py` exists, exported via `arcade.gui`.
- [ ] All 10 supported widget classes carry `UI_EDITOR_META`.
- [ ] Editor registry contains zero hand-written prop lists; palette order
      unchanged (verify via screenshot or `widget_type_names()`).
- [ ] `register_widget_class` public + tested.
- [ ] `spec_from_widget` public + tested (4 tests above).
- [ ] `xvfb-run --auto-servernum uv run pytest tests/unit/gui/ -q` green.
- [ ] `uv run ruff format --check` and `uv run ruff check` clean on all
      touched files; mypy shows no *new* errors for them.
- [ ] CHANGELOG updated, 3 commits pushed to
      `claude/arcade-gui-editor-zzmvy3`.

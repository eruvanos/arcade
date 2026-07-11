# Plan 7: Editor UX — snapping, guides, copy/paste, reparenting, scrolling panels

> Working document for the GUI-editor follow-up work on branch
> `claude/arcade-gui-editor-zzmvy3`. Remove the `plans/` directory before
> merging upstream.

## Goal

Improve the day-to-day usability of the experimental GUI editor
(`arcade/gui/experimental/editor/`). Four independent features, each its own
task and commit, ordered easiest-first so value lands even if later tasks
are dropped:

- **T1 Copy / paste / duplicate** (pure spec operations, lowest risk)
- **T2 Reparenting in the hierarchy** (Indent/Outdent buttons + shared
  `_reparent()`; true pointer drag is an optional stretch)
- **T3 Scrollable side panels** (wrap hierarchy + inspector in the
  experimental `UIScrollArea`)
- **T4 Snap-to-grid and alignment guides while dragging on the canvas**

## Non-goals

- No spec format changes (`spec.py` stays untouched except where noted).
- No changes to `registry.py`, `export.py`, or public editor API other than
  additions.
- No multi-select.

## Ground rules

- Branch `claude/arcade-gui-editor-zzmvy3`, push to the same branch.
- Always run `uv` from the repo root `/home/user/arcade`; GUI code/tests
  need `xvfb-run --auto-servernum` in front of `uv run ...`.
- Verify after every task:
  - `xvfb-run --auto-servernum uv run pytest tests/unit/gui/ -q`
  - `uv run ruff format arcade/gui/experimental/editor/ && uv run ruff check arcade/gui/experimental/editor/`
  - `uv run mypy arcade/gui/experimental/editor/ 2>&1 | grep editor` (must
    print nothing; the repo has unrelated pre-existing mypy errors in other
    files — ignore those).
- One commit per task, message prefixed `GUI:`.

## Orientation — current editor structure (read these first)

`arcade/gui/experimental/editor/editor.py`, class `UIEditorView`:

- State: `_spec` (root `UISpecNode`), `_selected` (node or None),
  `_built_root`, `_widget_by_spec: dict[int, UIWidget]` (key = `id(node)`),
  `_spec_by_widget: dict[int, UISpecNode]` (key = `id(widget)`),
  `_undo_stack`/`_redo_stack` (JSON snapshots + selection path),
  `_last_edit_key` (undo coalescing while typing), `_suspend_change_events`
  (guards inspector `on_change` feedback loops).
- Chrome: `_build_chrome()` builds toolbar (`tool_button()` closure),
  left panel (palette grid + `self._tree_box`), `self._canvas`
  (UIAnchorLayout) containing `self._overlay` (`_CanvasOverlay`), right
  panel (`self._inspector_box`).
- Mutations all follow the same shape: `self._push_undo()` →
  mutate `self._spec` → `self._rebuild_canvas()` → `self._refresh_tree()`
  → (`self._refresh_inspector()` when selection/props changed) →
  `self._set_status(...)`.
- Drag flow today: `_CanvasOverlay.on_event` calls `editor._select_at(pos)`
  + `editor._begin_drag()` on press; `editor._drag_selected(dx, dy)` per
  drag event (adds the per-event delta to `node.layout["align_x"/"align_y"]`
  and mirrors it into the live parent's `_ChildEntry.data`);
  `editor._end_drag()` on release. Dragging only works when the parent node
  is a `UIAnchorLayout`. Undo snapshot for a drag is stored in
  `_drag_snapshot` on press and pushed on first movement.
- `_CanvasOverlay.on_update` compares the selected widget's rect against
  the last drawn outline and calls `trigger_full_render()` on change;
  `do_render` draws the outline translated to overlay-local coordinates
  (`rect.move(-self.left, -self.bottom)`).
- Keyboard: `UIEditorView.on_key_press` — first line guards
  `isinstance(self.ui._active_widget, UIInputText)` so shortcuts don't fire
  while typing. Uses `arcade.key.MOD_ACCEL` (Ctrl, or Cmd on mac).

`spec.py`, `UISpecNode`: `to_dict()`/`from_dict()` (use for deep copy),
`walk()`, `walk_with_depth()`, `find_parent(node)`, `path_of(node)`,
`node_at(path)`.

`registry.py`: `get_widget_type(name).container`, `.add_params`
(each has `.name` and `.default`).

Tests live in `tests/unit/gui/test_exp_editor.py`; they construct
`UIEditorView()` directly with the `window` fixture and call private
methods — follow that pattern.

### Screenshot verification loop (use after every task)

Adapt this scratch script (run it with
`xvfb-run --auto-servernum uv run python <script>` from the repo root):

```python
import arcade
from arcade.gui.experimental.editor import UIEditorView

window = arcade.Window(1280, 800)
view = UIEditorView()
window.show_view(view)
# ... drive editor methods here to set up the situation to inspect ...
for _ in range(3):  # some widgets need 2 frames to settle
    window.dispatch_event("on_update", 1 / 60)
    window.dispatch_event("on_draw")
    window.dispatch_events()
    window.flip()
arcade.get_image().save("/tmp/editor.png")
```

Then view the PNG to confirm the UI looks right.

---

## T1 — Copy / paste / duplicate

All in `editor.py`. New state in `__init__`:
`self._clipboard: dict | None = None` (stores `node.to_dict()`).

### 1.1 Extract a helper first (needed by T1 and T2)

`_add_widget_of_type` currently computes the target container (walk up from
selection until `container`) and grid auto-placement inline. Extract:

```python
def _resolve_container(self, node: UISpecNode | None) -> UISpecNode:
    """Nearest container at-or-above node; falls back to the root."""

def _auto_layout_for(self, target: UISpecNode) -> dict[str, Any]:
    """Default layout params for a new child of target (add_params defaults;
    for UIGridLayout: next free cell, growing row_count if needed —
    move the existing logic from _add_widget_of_type here, including the
    ``target.props["row_count"] = row + 1`` growth)."""
```

Refactor `_add_widget_of_type` to use both. Run the tests — behavior must
be identical (`test_editor_add_delete_undo` covers this).

### 1.2 Operations

```python
def _copy_selected(self):
    node = self._selected
    if node is None or node is self._spec:
        self._set_status("Cannot copy the root widget")
        return
    self._clipboard = node.to_dict()
    self._set_status(f"Copied {node.type}")

def _paste_clipboard(self):
    if self._clipboard is None:
        self._set_status("Clipboard is empty")
        return
    target = self._resolve_container(self._selected)
    self._push_undo()
    node = UISpecNode.from_dict(self._clipboard)   # deep copy
    self._uniquify_ids(node)
    node.layout = self._auto_layout_for(target)
    target.children.append(node)
    self._selected = node
    # rebuild + refresh tree + refresh inspector + status (same as _add_widget_of_type)

def _duplicate_selected(self):
    """Copy + paste next to the source, keeping the source's layout params."""
    node = self._selected
    if node is None or node is self._spec:
        return
    parent = self._spec.find_parent(node)
    self._push_undo()
    clone = UISpecNode.from_dict(node.to_dict())
    self._uniquify_ids(clone)
    parent.children.insert(parent.children.index(node) + 1, clone)
    self._selected = clone
    # rebuild/refresh/status
```

Note: `_duplicate_selected` intentionally does NOT reset `clone.layout`
(the duplicate keeps anchor/align of the source — for anchor layouts the
clone lands exactly on top of the source; that is fine and standard).

`_uniquify_ids(node)`: for every node in `node.walk()` with an `id`, if that
id already exists anywhere in `self._spec` (or twice inside the pasted
subtree), append `_2`, `_3`, ... until unique. Collect existing ids once:
`{n.id for n in self._spec.walk() if n.id}`, and add each assigned id to the
set as you go.

### 1.3 Wiring

- Keyboard in `on_key_press` (after the existing accel shortcuts, using the
  same `accel` flag): `C` → copy, `V` → paste, `D` → duplicate.
- Toolbar: one `tool_button("Dup", self._duplicate_selected, width=44)`
  next to Delete. (No Copy/Paste buttons — toolbar space is tight; keyboard
  only is fine.)
- Update the module docstring's shortcut list and the CHANGELOG editor
  entry.

### 1.4 Tests

```python
def test_editor_copy_paste_uniquifies_ids(window): ...
    # add UIFlatButton, set node.id = "btn", copy, paste
    # -> two children, ids {"btn", "btn_2"}
def test_editor_duplicate_inserts_after_source(window): ...
    # add two widgets A, B; select A; duplicate -> order [A, A', B]
def test_editor_paste_into_grid_uses_next_free_cell(window): ...
    # root child = grid(column_count=2), paste twice
    # -> layouts (column 0,row 0), (column 1,row 0)
def test_editor_paste_undo(window): ...
```

Commit: `GUI editor: Add copy/paste/duplicate`

---

## T2 — Reparenting in the hierarchy

### 2.1 Core method (in `editor.py`)

```python
def _reparent(self, node: UISpecNode, new_parent: UISpecNode, index: int | None = None) -> bool:
    """Move node under new_parent. Returns False if invalid."""
    if node is self._spec:
        self._set_status("Cannot move the root widget"); return False
    if new_parent in set(node.walk()):   # includes node itself
        self._set_status("Cannot move a widget into itself"); return False
    if not get_widget_type(new_parent.type).container:
        self._set_status(f"{new_parent.type} cannot have children"); return False
    old_parent = self._spec.find_parent(node)
    if old_parent is None:
        return False
    self._push_undo()
    old_parent.children.remove(node)
    node.layout = self._auto_layout_for(new_parent)   # from T1
    if index is None:
        new_parent.children.append(node)
    else:
        new_parent.children.insert(index, node)
    self._selected = node
    # rebuild + refresh tree + refresh inspector + status
    return True
```

Careful with ordering: `_auto_layout_for` for grids reads
`len(target.children)` — remove from the old parent *before* computing the
layout (as written above), otherwise moving within the same grid counts the
node twice.

### 2.2 Indent / Outdent toolbar buttons

- `tool_button("In", self._indent_selected, width=36)` and
  `tool_button("Out", self._outdent_selected, width=42)` next to Up/Down.
- `_indent_selected()`: move the node into the *nearest preceding sibling
  that is a container* (scan `parent.children[:index]` backwards for
  `get_widget_type(sib.type).container`); if none, status message.
  Implemented as `self._reparent(node, sibling)`.
- `_outdent_selected()`: move the node to its grandparent, positioned right
  after its current parent:
  `self._reparent(node, grandparent, index=grandparent.children.index(parent) + 1)`.
  Root-level nodes (parent is `self._spec`) cannot be outdented — status
  message.

### 2.3 Optional stretch: pointer drag in the tree

Only attempt after 2.1/2.2 are committed and green. Design (do not
improvise a different one):

- New class `_TreeRowButton(UIFlatButton)` in `editor.py`, created by
  `_refresh_tree` instead of `_flex_button` (replicate `_flex_button`'s
  warning suppression — see its docstring). It knows `self._editor` and
  `self._node`.
- Override `on_event`:
  - `UIMousePressEvent` inside rect → remember press position, let
    `super().on_event` run too (keeps click-to-select working via the
    normal `on_click`).
  - `UIMouseDragEvent` while pressed and moved > 5 px → set
    `editor._tree_drag_source = self._node` (an attribute initialized to
    None in `UIEditorView.__init__`), set `editor._set_status(f"Moving {…} — release over the new parent")`.
  - `UIMouseReleaseEvent` inside *this* row's rect while
    `editor._tree_drag_source` is not None and is not `self._node` →
    call `editor._reparent(editor._tree_drag_source, self._node)` (if this
    row's node is not a container, `_reparent` already falls back with a
    status message — additionally try the row node's parent via
    `editor._resolve_container(self._node)` for convenience), then clear
    `editor._tree_drag_source`. Return `EVENT_HANDLED`.
- `UIEditorView` clears `_tree_drag_source` on any `UIMouseReleaseEvent`
  that no row consumed: simplest is to also clear it at the start of
  `_refresh_tree()` and in `select()`.
- Pitfall: mouse release events are dispatched through the whole tree until
  consumed, so the target row *does* receive the release even though the
  press happened on the source row. The source row's own release handler
  must not consume the event when the pointer is outside its rect (check
  `self.rect.point_in_rect(event.pos)` before handling).

### 2.4 Tests

```python
def test_reparent_rejects_own_descendant(window): ...
def test_reparent_moves_node_and_resets_layout(window): ...
    # anchor root -> box A, box B, label in A; reparent label into B;
    # assert label in B.children, label.layout == {} (box has no add_params)
def test_indent_outdent_round_trip(window): ...
def test_reparent_within_grid_recomputes_cell(window): ...
```

Commit: `GUI editor: Add reparenting (indent/outdent, tree drag)`

---

## T3 — Scrollable side panels

Uses `arcade.gui.experimental.UIScrollArea` + `UIScrollBar`
(`from arcade.gui.experimental.scroll_area import UIScrollBar`). Read
`arcade/examples/gui/exp_scroll_area.py` first — the canonical wiring is:

```python
row = UIBoxLayout(vertical=False, size_hint=(1, 1))   # scroll area + bar side by side
scroll = row.add(UIScrollArea(size_hint=(1, 1)))
scroll.add(content)                                    # content: UIBoxLayout(size_hint=(1, 0))
row.add(UIScrollBar(scroll))
```

### 3.1 Changes in `_build_chrome`

- **Hierarchy**: currently `self._tree_box` is added directly to
  `left_panel`. Wrap it: add a `row` (as above) to `left_panel` with
  `size_hint=(1, 1)` so it takes the remaining panel height below the
  palette; put `self._tree_box` (keep its `size_hint=(1, 0)`) inside the
  scroll area. `_refresh_tree()` keeps working unchanged because it only
  touches `self._tree_box`.
- **Inspector**: same pattern around `self._inspector_box` in
  `right_panel`.

### 3.2 Known behaviors to accept / watch for

- The scroll position resets to the top whenever the tree/inspector is
  rebuilt (every selection change). Acceptable for now; note it in the
  module docstring.
- `UIScrollArea` handles the mouse wheel only while hovered — no conflict
  with the canvas.
- Widgets with labels may need two frames to settle (documented on
  `UIScrollArea`); the existing draw-smoke tests call
  `execute_layout()` + `draw()` once — if a test becomes flaky, draw twice.
- The `_CanvasOverlay` is unrelated to the panels; do not touch it here.

### 3.3 Verification

- Unit: extend the smoke test — add ~30 widgets in a loop
  (`view._add_widget_of_type("UILabel")` etc.), then
  `view.ui.execute_layout(); view.ui.draw()` twice; assert no exception and
  that the tree box's height exceeds the window height (proves the overflow
  case is real).
- Visual: screenshot script with 30+ widgets; confirm the tree stays inside
  the left panel and a scrollbar is visible; scroll programmatically
  (`scroll.scroll_y = -200`) and screenshot again.

Commit: `GUI editor: Make hierarchy and inspector panels scrollable`

---

## T4 — Snap-to-grid + alignment guides on the canvas

### 4.1 Refactor the drag to absolute accumulation (prerequisite)

Today `_drag_selected(dx, dy)` adds per-event deltas, which makes snapping
jittery (snapping must apply to the *total*, not each delta). Change:

- `_begin_drag()` additionally stores, when the selection is draggable:
  `self._drag_origin: tuple[float, float] | None` = the node's current
  `(layout.get("align_x", 0), layout.get("align_y", 0))`, and
  `self._drag_total = [0.0, 0.0]`.
- `_drag_selected(dx, dy)` accumulates `self._drag_total`, computes
  `raw = origin + total` per axis, applies snapping (below) to get the
  final `align_x/align_y`, writes them into `node.layout` and the live
  `_ChildEntry.data` exactly as today.
- The existing eligibility checks (root/non-anchor-parent → return False)
  and the deferred `_drag_snapshot` undo push stay as they are.

### 4.2 Pure helper functions (module level in `editor.py`, for testability)

```python
_SNAP_STEP = 10.0
_GUIDE_THRESHOLD = 6.0

def _snap_value(value: float, step: float) -> float:
    return round(value / step) * step

def _match_guides(
    moving: Rect, siblings: list[Rect], parent_content: Rect, threshold: float
) -> tuple[float, float, list[tuple[str, float]]]:
    """Return (dx_correction, dy_correction, guides).

    Candidate alignments, same-edge-to-same-edge:
      x axis: moving.left ↔ sib.left, moving.right ↔ sib.right,
              moving.center_x (rect attribute: ``.x``) ↔ sib center /
              parent_content center
      y axis: bottom↔bottom, top↔top, center↔center / parent center.
    Pick the smallest |diff| per axis that is <= threshold; return the
    correction to add to the moving rect's position and one guide entry
    ("v", x_coordinate) / ("h", y_coordinate) per matched axis.
    """
```

Note on `Rect` attributes (`arcade.types.Rect`): `left`, `right`, `bottom`,
`top`, `x` (center x), `y` (center y), and `rect.move(dx, dy)` — verify in
`arcade/types/rect.py` before use.

### 4.3 Integration in `_drag_selected`

Order of precedence per axis: **guide match beats grid snap**; grid snap
only when `self._snap_enabled`.

```python
raw_x = origin_x + total_dx
raw_y = origin_y + total_dy
# projected rect: where the widget WILL be after the layout pass
widget = self._widget_by_spec[id(node)]
current_align = (entry.data from live parent — the values written last time)
projected = widget.rect.move(raw_x - current_align_x, raw_y - current_align_y)
siblings = [w.rect for sib in parent.children if sib is not node
            and (w := self._widget_by_spec.get(id(sib))) is not None]
dx_fix, dy_fix, guides = _match_guides(projected, siblings, parent_widget.content_rect, _GUIDE_THRESHOLD)
new_x = raw_x + dx_fix if guide matched on x else (
    _snap_value(raw_x, _SNAP_STEP) if self._snap_enabled else raw_x)
# ... same for y; then write new_x/new_y to node.layout + entry.data
self._active_guides = guides   # list[tuple[str, float]] in CANVAS coordinates
```

The "projected rect" is needed because the widget's live rect lags one
frame behind the align values (the anchor layout repositions during the
next `execute_layout()` in `draw()`). Have `_match_guides` return guides in
window coordinates (the rects are already in window coordinates), and let
the overlay translate.

Signal whether a guide matched per axis: simplest is to return
`(dx_fix | None, dy_fix | None, guides)` — `None` meaning "no guide on this
axis, fall back to grid snap".

### 4.4 Drawing the guides (`_CanvasOverlay`)

- Editor stores `self._active_guides: list[tuple[str, float]] = []`;
  `_end_drag()` clears it (and the overlay picks the change up).
- `_CanvasOverlay.on_update`: extend the change-detection tuple to
  `(outline, tuple(editor._active_guides))` so guide changes also trigger
  `trigger_full_render()`.
- `_CanvasOverlay.do_render`: after the selection outline, for each guide
  draw a 1px line across the whole canvas using
  `arcade.draw_line(...)`, color `uicolor.GREEN_EMERALD`. Translate to
  local coordinates: vertical guide at window-x `gx` → line from
  `(gx - self.left, 0)` to `(gx - self.left, self.height)`; horizontal
  analogous with `-self.bottom`.

### 4.5 Snap toggle

- `self._snap_enabled = True` in `__init__`;
  `tool_button("Snap ✓", self._toggle_snap, width=64)` — toggle flips the
  flag and the button text (`"Snap ✓"` / `"Snap ✗"`). If the glyphs render
  as boxes in the default font (check the screenshot!), use `"Snap on"` /
  `"Snap off"` instead.
- Update module docstring + CHANGELOG.

### 4.6 Tests

Pure-function tests need no window:

```python
def test_snap_value(): ...          # 13.3 -> 10, 15.0 -> 20 (round-half-even is fine, assert with values away from .5)
def test_match_guides_left_edge(): ...   # sibling left within threshold -> dx correction + one ("v", x) guide
def test_match_guides_prefers_smallest_diff(): ...
def test_match_guides_none_outside_threshold(): ...
```

Editor-level (window fixture):

```python
def test_drag_with_snap_lands_on_grid(window):
    # add UIDummy to root, select, _begin_drag, _drag_selected(13, 0) in
    # several small steps -> node.layout["align_x"] % 10 == 0
def test_drag_snap_disabled_is_exact(window): ...
def test_guides_cleared_after_drag(window): ...   # _end_drag() -> _active_guides == []
```

Visual: screenshot while a drag is "in progress" (call `_begin_drag()` +
`_drag_selected(...)` so a guide is active, then draw) — confirm the green
guide line renders across the canvas.

Commit: `GUI editor: Add snap-to-grid and alignment guides`

---

## Pitfalls learned while building the editor (do not rediscover these)

- `UILabel` forwards unknown kwargs to pyglet — never pass `size_hint_min`
  and friends to it.
- `UIFlatButton` + `size_hint=(1, ...)` emits a fixed-width UserWarning;
  use the existing `_flex_button` helper for stretching buttons.
- Undo snapshots must be taken **before** the mutation
  (`self._push_undo()` first). Property-edit coalescing uses
  `self._last_edit_key`; reset it to `None` after structural operations.
- Inspector rebuilds fire `UIInputText.on_change` when text is set
  programmatically — anything touching the inspector must respect
  `self._suspend_change_events` (see `_refresh_inspector`).
- The `_CanvasOverlay` render is cached; anything it draws must be part of
  its `on_update` change detection, otherwise it renders stale frames.
- Grid `column/row` outside the configured grid crash at draw time; go
  through `_auto_layout_for` / `layout_kwargs` clamping, never write raw
  cell coordinates.
- Scratch scripts: create `arcade.Window` first, run under
  `xvfb-run --auto-servernum uv run python ...` from the repo root.

## Definition of done

- [ ] T1–T4 implemented, each as its own commit (T2.3 tree drag optional).
- [ ] New shortcuts documented in `editor.py` module docstring; CHANGELOG
      editor entry extended.
- [ ] All new tests pass; full suite green:
      `xvfb-run --auto-servernum uv run pytest tests/unit/gui/ -q`
- [ ] Ruff format+check clean; `uv run mypy arcade/gui/experimental/editor/`
      reports no errors in editor files.
- [ ] At least one screenshot per task inspected (guides visible, scrollbar
      visible, duplicate offset correct, indent/outdent tree structure).
- [ ] Pushed to `claude/arcade-gui-editor-zzmvy3`.

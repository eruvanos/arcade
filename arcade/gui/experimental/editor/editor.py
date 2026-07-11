"""Interactive GUI editor, built with the arcade GUI itself.

Run with ``python -m arcade.gui.experimental.editor``.

The editor edits a serializable spec tree (:class:`UISpecNode`) and rebuilds a
live widget preview after every change:

- **Palette** (left, top): click a widget type to add it to the selected
  container.
- **Hierarchy** (left, bottom): the widget tree; click an entry to select it.
- **Canvas** (center): the live preview. Click to select a widget, drag to
  move widgets inside a ``UIAnchorLayout``. The *Preview* toolbar button
  disables editing so widgets become interactive.
- **Inspector** (right): edit the id, constructor properties and layout
  parameters of the selected widget.
- **Toolbar**: file handling (*Save*/*Load* JSON, *Export* Python code),
  undo/redo and tree operations (reorder, delete).

Keyboard shortcuts (while not typing in a text field): ``Ctrl+Z`` undo,
``Ctrl+Y`` redo, ``Ctrl+S`` save, ``Delete`` remove the selected widget.
"""

from __future__ import annotations

import traceback
import warnings
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from pyglet.event import EVENT_HANDLED, EVENT_UNHANDLED

import arcade
from arcade import uicolor
from arcade.gui import (
    UIAnchorLayout,
    UIBoxLayout,
    UIFlatButton,
    UIGridLayout,
    UIInputText,
    UILabel,
    UIMouseDragEvent,
    UIMouseEvent,
    UIMousePressEvent,
    UIMouseReleaseEvent,
    UIView,
    UIWidget,
)
from arcade.gui.widgets.buttons import UIFlatButtonStyle
from arcade.types import Color, Rect

from .export import export_python
from .registry import (
    PropDef,
    default_node,
    build_widget,
    get_widget_type,
    widget_type_names,
)
from .spec import UISpecNode, load_spec, save_spec, spec_from_json, spec_to_json

__all__ = ["UIEditorView", "main"]

_CANVAS_BG = Color(43, 46, 56)
_PANEL_BG = uicolor.DARK_BLUE_WET_ASPHALT
_TOOLBAR_BG = uicolor.DARK_BLUE_MIDNIGHT_BLUE

_SMALL_BUTTON_STYLE = {
    "normal": UIFlatButtonStyle(font_size=10, bg=uicolor.DARK_BLUE_MIDNIGHT_BLUE),
    "hover": UIFlatButtonStyle(
        font_size=10, bg=uicolor.BLUE_PETER_RIVER, font_color=uicolor.WHITE_CLOUDS
    ),
    "press": UIFlatButtonStyle(
        font_size=10, bg=uicolor.WHITE_CLOUDS, font_color=uicolor.DARK_BLUE_MIDNIGHT_BLUE
    ),
    "disabled": UIFlatButtonStyle(font_size=10, bg=uicolor.GRAY_ASBESTOS),
}

_TREE_BUTTON_STYLE = {
    "normal": UIFlatButtonStyle(font_size=10, bg=_PANEL_BG),
    "hover": UIFlatButtonStyle(
        font_size=10, bg=uicolor.BLUE_PETER_RIVER, font_color=uicolor.WHITE_CLOUDS
    ),
    "press": UIFlatButtonStyle(
        font_size=10, bg=uicolor.WHITE_CLOUDS, font_color=uicolor.DARK_BLUE_MIDNIGHT_BLUE
    ),
    "disabled": UIFlatButtonStyle(font_size=10, bg=_PANEL_BG),
}

_TREE_BUTTON_SELECTED_STYLE = {
    "normal": UIFlatButtonStyle(
        font_size=10, bg=uicolor.YELLOW_ORANGE, font_color=uicolor.DARK_BLUE_MIDNIGHT_BLUE
    ),
    "hover": UIFlatButtonStyle(
        font_size=10, bg=uicolor.YELLOW_SUN_FLOWER, font_color=uicolor.DARK_BLUE_MIDNIGHT_BLUE
    ),
    "press": UIFlatButtonStyle(
        font_size=10, bg=uicolor.WHITE_CLOUDS, font_color=uicolor.DARK_BLUE_MIDNIGHT_BLUE
    ),
    "disabled": UIFlatButtonStyle(font_size=10, bg=uicolor.GRAY_ASBESTOS),
}


def _on_click(button: UIFlatButton, callback):
    """Attach a no-args callback to a button click."""
    button.event("on_click")(lambda event: callback())


def _flex_button(text: str, *, height: float = 22, style=_SMALL_BUTTON_STYLE) -> UIFlatButton:
    """A button stretching to the available width (size_hint_x=1).

    UIFlatButton always forwards its default width, which triggers the
    fixed-size-vs-size_hint warning; stretching is intended here.
    """
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", message=".*size_hint will override the fixed width.*")
        return UIFlatButton(text=text, height=height, size_hint=(1, None), style=style)


def _prop_value_to_text(prop: PropDef, value: Any) -> str:
    """Convert a spec property value to its inspector text representation."""
    if value is None:
        return ""
    if prop.kind == "color":
        r, g, b, a = (list(value) + [255])[:4]
        return f"#{r:02x}{g:02x}{b:02x}{a:02x}"
    if prop.kind == "float" and float(value) == int(value):
        return str(int(value))
    return str(value)


def _parse_prop_text(prop: PropDef, text: str) -> tuple[bool, Any]:
    """Parse inspector text into a spec property value.

    Returns ``(ok, value)``, ``ok`` is False for invalid input.
    """
    text = text.strip()
    try:
        if prop.kind == "str":
            return True, text
        if prop.kind == "float":
            return True, float(text)
        if prop.kind == "int":
            return True, int(float(text))
        if prop.kind == "opt_float":
            if text == "" or text.lower() == "none":
                return True, None
            return True, float(text)
        if prop.kind == "color":
            if text == "" or text.lower() == "none":
                return True, None
            if text.startswith("#"):
                digits = text[1:]
                if len(digits) not in (6, 8):
                    return False, None
                rgba = [int(digits[i : i + 2], 16) for i in range(0, len(digits), 2)]
            else:
                rgba = [int(part) for part in text.split(",")]
            if len(rgba) == 3:
                rgba.append(255)
            if len(rgba) != 4 or not all(0 <= c <= 255 for c in rgba):
                return False, None
            return True, rgba
    except ValueError:
        return False, None
    return False, None


def _walk_top_down(widget: UIWidget) -> Iterator[UIWidget]:
    """Yield all descendants of a widget, top drawn widget first."""
    for child in reversed(widget.children):
        yield from _walk_top_down(child)
        yield child


class _CanvasOverlay(UIWidget):
    """Transparent widget covering the canvas.

    While edit mode is active it consumes all mouse events on the canvas,
    handles selection & dragging, and draws the selection outline.
    Set ``visible = False`` to enter preview mode.
    """

    def __init__(self, editor: UIEditorView, **kwargs):
        super().__init__(**kwargs)
        self._editor = editor
        self._dragging = False
        self._drag_moved = False
        self._outline: Rect | None = None

    def on_event(self, event) -> bool | None:
        if super().on_event(event):
            return EVENT_HANDLED

        if not self.visible:
            return EVENT_UNHANDLED

        if isinstance(event, UIMousePressEvent) and self.rect.point_in_rect(event.pos):
            self._editor._select_at(event.pos)
            self._editor._begin_drag()
            self._dragging = True
            self._drag_moved = False
            return EVENT_HANDLED

        if isinstance(event, UIMouseDragEvent) and self._dragging:
            if self._editor._drag_selected(event.dx, event.dy):
                self._drag_moved = True
            return EVENT_HANDLED

        if isinstance(event, UIMouseReleaseEvent) and self._dragging:
            self._dragging = False
            if self._drag_moved:
                self._editor._end_drag()
            return EVENT_HANDLED

        # block remaining mouse interaction with the widgets below
        if isinstance(event, UIMouseEvent) and self.rect.point_in_rect(event.pos):
            return EVENT_HANDLED

        return EVENT_UNHANDLED

    def on_update(self, dt):
        """Re-render when the selection outline changed (e.g. after layouting)."""
        outline = None
        if self.visible:
            selected = self._editor._selected
            if selected is not None:
                widget = self._editor._widget_by_spec.get(id(selected))
                if widget is not None:
                    outline = widget.rect
        if outline != self._outline:
            self._outline = outline
            self.trigger_full_render()

    def do_render(self, surface):
        self.prepare_render(surface)
        if self._outline is None:
            return
        local = self._outline.move(-self.left, -self.bottom)
        arcade.draw_rect_outline(
            local.resize(local.width + 4, local.height + 4),
            color=uicolor.DARK_BLUE_MIDNIGHT_BLUE,
            border_width=2,
        )
        arcade.draw_rect_outline(local, color=uicolor.YELLOW_SUN_FLOWER, border_width=2)


class UIEditorView(UIView):
    """A visual editor for arcade GUI setups, built with arcade GUI widgets.

    Args:
        spec: Initial spec tree to edit; defaults to an empty
            ``UIAnchorLayout`` root.
        file_path: Initial value of the file path input, used by
            Save / Load / Export.
    """

    def __init__(self, spec: UISpecNode | None = None, file_path: str = "ui_spec.json"):
        super().__init__()

        self._spec = spec or UISpecNode(type="UIAnchorLayout")
        self._selected: UISpecNode | None = self._spec
        self._built_root: UIWidget | None = None
        self._widget_by_spec: dict[int, UIWidget] = {}
        self._spec_by_widget: dict[int, UISpecNode] = {}

        self._undo_stack: list[tuple[str, list[int] | None]] = []
        self._redo_stack: list[tuple[str, list[int] | None]] = []
        self._last_edit_key: tuple | None = None
        self._drag_snapshot: tuple[str, list[int] | None] | None = None
        self._suspend_change_events = False

        self._build_chrome(file_path)
        self._rebuild_canvas()
        self._refresh_tree()
        self._refresh_inspector()
        self._set_status("Ready - use the palette to add widgets")

    # ------------------------------------------------------------------
    # static editor UI (chrome)
    # ------------------------------------------------------------------

    def _build_chrome(self, file_path: str):
        root = self.add_widget(UIAnchorLayout(size_hint=(1, 1)))
        column = root.add(UIBoxLayout(vertical=True, size_hint=(1, 1)))

        # toolbar
        toolbar = column.add(
            UIBoxLayout(vertical=False, size_hint=(1, 0), space_between=4, align="center")
            .with_padding(all=6)
            .with_background(color=_TOOLBAR_BG)
        )

        def tool_button(text: str, callback, width: float = 56):
            button = UIFlatButton(text=text, width=width, height=26, style=_SMALL_BUTTON_STYLE)
            _on_click(button, callback)
            return toolbar.add(button)

        tool_button("New", self._new_spec)
        tool_button("Undo", self._undo)
        tool_button("Redo", self._redo)
        tool_button("Up", lambda: self._move_selected(-1), width=40)
        tool_button("Down", lambda: self._move_selected(1), width=48)
        tool_button("Delete", self._delete_selected, width=60)
        self._file_input = toolbar.add(
            UIInputText(text=file_path, width=220, height=26, font_size=10)
        )
        tool_button("Save", self._save)
        tool_button("Load", self._load)
        tool_button("Export", self._export, width=60)
        self._preview_button = tool_button("Preview", self._toggle_preview, width=70)
        self._status_label = toolbar.add(UILabel(text="", font_size=10, size_hint=(1, 0)))

        main_row = column.add(UIBoxLayout(vertical=False, size_hint=(1, 1)))

        # left panel: palette + hierarchy
        left_panel = main_row.add(
            UIBoxLayout(vertical=True, width=240, size_hint=(None, 1), space_between=4)
            .with_padding(all=6)
            .with_background(color=_PANEL_BG)
        )
        left_panel.add(UILabel(text="Palette", font_size=12, bold=True))

        type_names = widget_type_names()
        palette = left_panel.add(
            UIGridLayout(
                column_count=2,
                row_count=(len(type_names) + 1) // 2,
                horizontal_spacing=2,
                vertical_spacing=2,
                size_hint=(1, 0),
            )
        )
        for index, type_name in enumerate(type_names):
            button = _flex_button(type_name.removeprefix("UI"), height=24)
            _on_click(button, lambda name=type_name: self._add_widget_of_type(name))
            palette.add(button, column=index % 2, row=index // 2)

        left_panel.add(UILabel(text="Hierarchy", font_size=12, bold=True))
        self._tree_box = left_panel.add(
            UIBoxLayout(vertical=True, size_hint=(1, 0), space_between=1)
        )

        # canvas
        self._canvas = main_row.add(
            UIAnchorLayout(size_hint=(1, 1)).with_background(color=_CANVAS_BG)
        )
        self._overlay = self._canvas.add(_CanvasOverlay(editor=self, size_hint=(1, 1)))

        # right panel: inspector
        right_panel = main_row.add(
            UIBoxLayout(vertical=True, width=280, size_hint=(None, 1), space_between=4)
            .with_padding(all=6)
            .with_background(color=_PANEL_BG)
        )
        right_panel.add(UILabel(text="Inspector", font_size=12, bold=True))
        self._inspector_box = right_panel.add(
            UIBoxLayout(vertical=True, size_hint=(1, 0), space_between=2)
        )

    # ------------------------------------------------------------------
    # canvas / preview
    # ------------------------------------------------------------------

    def _rebuild_canvas(self):
        if self._built_root is not None:
            self._canvas.remove(self._built_root)
            self._built_root = None
        self._widget_by_spec.clear()
        self._spec_by_widget.clear()

        try:
            mapping: dict[int, UIWidget] = {}
            built = build_widget(self._spec, mapping)
        except Exception as exc:
            traceback.print_exc()
            self._set_status(f"Build error: {exc}")
            return

        self._widget_by_spec = mapping
        for node in self._spec.walk():
            widget = mapping.get(id(node))
            if widget is not None:
                self._spec_by_widget[id(widget)] = node

        self._built_root = built
        # index 0 keeps the overlay on top of the preview
        self._canvas.add(built, index=0)

    def _select_at(self, pos):
        root = self._built_root
        if root is None:
            return
        for widget in _walk_top_down(root):
            node = self._spec_by_widget.get(id(widget))
            if node is not None and widget.rect.point_in_rect(pos):
                self.select(node)
                return
        self.select(self._spec)

    def select(self, node: UISpecNode | None):
        """Select a spec node, updating hierarchy and inspector."""
        if node is self._selected:
            return
        self._selected = node
        self._last_edit_key = None
        self._refresh_tree()
        self._refresh_inspector()

    def _begin_drag(self):
        self._drag_snapshot = self._snapshot()

    def _drag_selected(self, dx: float, dy: float) -> bool:
        """Move the selected widget by adjusting its anchor alignment.

        Only widgets whose parent is a ``UIAnchorLayout`` can be moved freely;
        box and grid layouts control their children's position themselves.
        """
        node = self._selected
        if node is None or node is self._spec:
            return False
        parent = self._spec.find_parent(node)
        if parent is None or parent.type != "UIAnchorLayout":
            return False

        if self._drag_snapshot is not None:
            self._undo_stack.append(self._drag_snapshot)
            self._redo_stack.clear()
            self._drag_snapshot = None

        node.layout["align_x"] = round(node.layout.get("align_x", 0) + dx, 1)
        node.layout["align_y"] = round(node.layout.get("align_y", 0) + dy, 1)

        # update the live widget entry instead of rebuilding, the anchor
        # layout repositions the child in the next layout pass
        widget = self._widget_by_spec.get(id(node))
        parent_widget = self._widget_by_spec.get(id(parent))
        if widget is not None and parent_widget is not None:
            for entry in parent_widget._children:
                if entry.child is widget:
                    entry.data["align_x"] = node.layout["align_x"]
                    entry.data["align_y"] = node.layout["align_y"]
        return True

    def _end_drag(self):
        self._drag_snapshot = None
        self._last_edit_key = None
        self._refresh_inspector()

    def _toggle_preview(self):
        edit_mode = not self._overlay.visible
        self._overlay.visible = edit_mode
        self._preview_button.text = "Preview" if edit_mode else "Edit"
        self._set_status("Edit mode" if edit_mode else "Preview mode - widgets are interactive")

    # ------------------------------------------------------------------
    # hierarchy tree
    # ------------------------------------------------------------------

    def _tree_label(self, node: UISpecNode) -> str:
        label = node.type.removeprefix("UI")
        if node.id:
            label += f" #{node.id}"
        text = node.props.get("text")
        if text:
            label += f' "{text[:14]}"'
        return label

    def _refresh_tree(self):
        self._tree_box.clear()
        for node, depth in self._spec.walk_with_depth():
            selected = node is self._selected
            button = _flex_button(
                self._tree_label(node),
                style=_TREE_BUTTON_SELECTED_STYLE if selected else _TREE_BUTTON_STYLE,
            )
            button.place_text(anchor_x="left", align_x=6 + depth * 14)
            _on_click(button, lambda n=node: self.select(n))
            self._tree_box.add(button)

    # ------------------------------------------------------------------
    # inspector
    # ------------------------------------------------------------------

    def _refresh_inspector(self):
        self._suspend_change_events = True
        try:
            self._build_inspector()
        finally:
            self._suspend_change_events = False

    def _build_inspector(self):
        box = self._inspector_box
        box.clear()

        node = self._selected
        if node is None:
            box.add(UILabel(text="Nothing selected", font_size=10))
            return

        widget_type = get_widget_type(node.type)
        box.add(UILabel(text=node.type, font_size=11, bold=True))

        parent = self._spec.find_parent(node)
        parent_type = get_widget_type(parent.type) if parent else None
        layout_params = parent_type.add_params if parent_type else ()

        rows: list[tuple[str, ...]] = [("id",)] + [("prop", p) for p in widget_type.props]
        if layout_params:
            rows.append(("header",))
            rows += [("layout", p) for p in layout_params]

        grid = box.add(
            UIGridLayout(
                column_count=2,
                row_count=len(rows),
                horizontal_spacing=4,
                vertical_spacing=2,
                size_hint=(1, 0),
                align_horizontal="left",
            )
        )

        for row_index, row in enumerate(rows):
            if row[0] == "header":
                grid.add(
                    UILabel(text="layout (in parent)", font_size=10, bold=True),
                    column=0,
                    row=row_index,
                    column_span=2,
                )
                continue
            if row[0] == "id":
                name, prop, target = "id", PropDef("id", "str", ""), "id"
                value = node.id or ""
            else:
                target, prop = row  # type: ignore[misc]
                name = prop.name
                source = node.props if target == "prop" else node.layout
                value = source.get(prop.name, prop.default)

            grid.add(UILabel(text=name, font_size=10), column=0, row=row_index)
            grid.add(
                self._create_prop_editor(node, prop, target, value),
                column=1,
                row=row_index,
            )

    def _create_prop_editor(
        self, node: UISpecNode, prop: PropDef, target: str, value: Any
    ) -> UIWidget:
        if prop.kind == "bool":
            button = _flex_button(str(bool(value)))

            def toggle():
                new_value = not (node.props if target == "prop" else node.layout).get(
                    prop.name, prop.default
                )
                button.text = str(new_value)
                self._apply_prop(node, prop, target, new_value)

            _on_click(button, toggle)
            return button

        if prop.kind == "choice":
            button = _flex_button(str(value))

            def cycle():
                source = node.props if target == "prop" else node.layout
                current = source.get(prop.name, prop.default)
                index = prop.choices.index(current) if current in prop.choices else 0
                new_value = prop.choices[(index + 1) % len(prop.choices)]
                button.text = new_value
                self._apply_prop(node, prop, target, new_value)

            _on_click(button, cycle)
            return button

        # text based editors
        input_text = UIInputText(
            text=_prop_value_to_text(prop, value),
            width=150,
            height=22,
            font_size=10,
            size_hint=(1, None),
        )

        @input_text.event("on_change")
        def _on_change(event, prop=prop, target=target):
            if self._suspend_change_events:
                return
            ok, parsed = _parse_prop_text(prop, input_text.text)
            if ok:
                self._apply_prop(node, prop, target, parsed)

        return input_text

    def _apply_prop(self, node: UISpecNode, prop: PropDef, target: str, value: Any):
        # coalesce undo snapshots while editing the same property
        edit_key = (id(node), target, prop.name)
        if self._last_edit_key != edit_key:
            self._push_undo()
            self._last_edit_key = edit_key

        if target == "id":
            node.id = value or None
        elif target == "prop":
            node.props[prop.name] = value
            # growing a grid must keep existing cells valid
            if node.type == "UIGridLayout" and prop.name in ("column_count", "row_count"):
                value = max(1, int(value))
                node.props[prop.name] = value
        else:
            node.layout[prop.name] = value

        self._rebuild_canvas()
        self._refresh_tree()

    # ------------------------------------------------------------------
    # spec mutations
    # ------------------------------------------------------------------

    def _add_widget_of_type(self, type_name: str):
        target: UISpecNode | None = self._selected or self._spec
        while target is not None and not get_widget_type(target.type).container:
            target = self._spec.find_parent(target)
        if target is None:
            target = self._spec

        self._push_undo()
        node = default_node(type_name)
        target_type = get_widget_type(target.type)
        node.layout = {prop.name: prop.default for prop in target_type.add_params}

        if target.type == "UIGridLayout":
            # place into the next free cell, grow the grid if needed
            column_count = max(1, int(target.props.get("column_count", 1)))
            index = len(target.children)
            node.layout["column"] = index % column_count
            node.layout["row"] = index // column_count
            if node.layout["row"] >= int(target.props.get("row_count", 1)):
                target.props["row_count"] = node.layout["row"] + 1

        target.children.append(node)
        self._selected = node
        self._rebuild_canvas()
        self._refresh_tree()
        self._refresh_inspector()
        self._set_status(f"Added {type_name}")

    def _delete_selected(self):
        node = self._selected
        if node is None or node is self._spec:
            self._set_status("Cannot delete the root widget")
            return
        parent = self._spec.find_parent(node)
        if parent is None:
            return
        self._push_undo()
        parent.children.remove(node)
        self._selected = parent
        self._rebuild_canvas()
        self._refresh_tree()
        self._refresh_inspector()
        self._set_status(f"Deleted {node.type}")

    def _move_selected(self, delta: int):
        node = self._selected
        parent = self._spec.find_parent(node) if node else None
        if node is None or parent is None:
            return
        index = parent.children.index(node)
        new_index = index + delta
        if not 0 <= new_index < len(parent.children):
            return
        self._push_undo()
        parent.children[index], parent.children[new_index] = (
            parent.children[new_index],
            parent.children[index],
        )
        self._rebuild_canvas()
        self._refresh_tree()

    def _new_spec(self):
        self._push_undo()
        self._spec = UISpecNode(type="UIAnchorLayout")
        self._selected = self._spec
        self._rebuild_canvas()
        self._refresh_tree()
        self._refresh_inspector()
        self._set_status("New UI")

    # ------------------------------------------------------------------
    # undo / redo
    # ------------------------------------------------------------------

    def _snapshot(self) -> tuple[str, list[int] | None]:
        return spec_to_json(self._spec), self._spec.path_of(self._selected)

    def _push_undo(self):
        self._undo_stack.append(self._snapshot())
        if len(self._undo_stack) > 100:
            self._undo_stack.pop(0)
        self._redo_stack.clear()

    def _restore(self, snapshot: tuple[str, list[int] | None]):
        json_text, path = snapshot
        self._spec = spec_from_json(json_text)
        self._selected = self._spec.node_at(path) or self._spec
        self._last_edit_key = None
        self._rebuild_canvas()
        self._refresh_tree()
        self._refresh_inspector()

    def _undo(self):
        if not self._undo_stack:
            self._set_status("Nothing to undo")
            return
        self._redo_stack.append(self._snapshot())
        self._restore(self._undo_stack.pop())
        self._set_status("Undo")

    def _redo(self):
        if not self._redo_stack:
            self._set_status("Nothing to redo")
            return
        self._undo_stack.append(self._snapshot())
        self._restore(self._redo_stack.pop())
        self._set_status("Redo")

    # ------------------------------------------------------------------
    # file handling
    # ------------------------------------------------------------------

    def _current_path(self) -> Path:
        return Path(self._file_input.text.strip() or "ui_spec.json")

    def _save(self):
        path = self._current_path().with_suffix(".json")
        try:
            save_spec(self._spec, path)
        except OSError as exc:
            self._set_status(f"Save failed: {exc}")
            return
        self._set_status(f"Saved {path}")

    def _load(self):
        path = self._current_path().with_suffix(".json")
        try:
            spec = load_spec(path)
            # validate all types before replacing the current spec
            for node in spec.walk():
                get_widget_type(node.type)
        except Exception as exc:
            self._set_status(f"Load failed: {exc}")
            return
        self._push_undo()
        self._spec = spec
        self._selected = spec
        self._rebuild_canvas()
        self._refresh_tree()
        self._refresh_inspector()
        self._set_status(f"Loaded {path}")

    def _export(self):
        path = self._current_path().with_suffix(".py")
        try:
            path.write_text(export_python(self._spec), encoding="utf-8")
        except OSError as exc:
            self._set_status(f"Export failed: {exc}")
            return
        self._set_status(f"Exported {path}")

    # ------------------------------------------------------------------
    # misc
    # ------------------------------------------------------------------

    def _set_status(self, text: str):
        self._status_label.text = text

    def on_show_view(self):
        super().on_show_view()
        self.window.background_color = _TOOLBAR_BG

    def on_key_press(self, symbol: int, modifiers: int) -> bool | None:
        # don't steal keys while the user is typing in a text field
        if isinstance(self.ui._active_widget, UIInputText):
            return EVENT_UNHANDLED

        accel = modifiers & arcade.key.MOD_ACCEL
        if accel and symbol == arcade.key.Z:
            self._undo()
            return EVENT_HANDLED
        if accel and symbol == arcade.key.Y:
            self._redo()
            return EVENT_HANDLED
        if accel and symbol == arcade.key.S:
            self._save()
            return EVENT_HANDLED
        if symbol == arcade.key.DELETE:
            self._delete_selected()
            return EVENT_HANDLED
        return EVENT_UNHANDLED


def main():
    """Launch the GUI editor."""
    window = arcade.Window(1280, 800, "Arcade GUI Editor", resizable=True)
    window.show_view(UIEditorView())
    arcade.run()


if __name__ == "__main__":
    main()

"""Registry of widget types the GUI editor can create, edit and build.

Each supported widget class is described by a :class:`WidgetType` which lists
its editable constructor properties (:class:`PropDef`), whether it can contain
children, and which parameters its ``add()`` method accepts for children.

Third party widgets can be made available to the editor via
:func:`register_widget_type`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from arcade.gui import (
    UIAnchorLayout,
    UIBoxLayout,
    UIDummy,
    UIFlatButton,
    UIGridLayout,
    UIInputText,
    UILabel,
    UISlider,
    UISpace,
    UITextArea,
    UIWidget,
)
from arcade.types import Color

from .spec import UISpecNode, load_spec

__all__ = [
    "PropDef",
    "WidgetType",
    "register_widget_type",
    "get_widget_type",
    "widget_type_names",
    "default_node",
    "build_ui",
    "load_ui",
]

_UNSET = object()


@dataclass(frozen=True)
class PropDef:
    """Describes a single editable property of a widget type.

    Args:
        name: Constructor argument name (or ``size_hint_x``/``size_hint_y``,
            which are combined into the ``size_hint`` tuple).
        kind: One of ``str``, ``float``, ``int``, ``opt_float``, ``bool``,
            ``color``, ``choice``.
        default: Value used when the property is not set in a spec.
        choices: Allowed values for ``kind="choice"``.
    """

    name: str
    kind: str
    default: Any = None
    choices: tuple[str, ...] = ()


@dataclass(frozen=True)
class WidgetType:
    """Describes a widget class the editor can instantiate.

    Args:
        name: Type name used in specs (usually the class name).
        cls: The widget class (or factory callable).
        props: Editable constructor properties.
        container: Whether children can be added to this widget.
        add_params: Parameters accepted by ``add()`` for children.
        palette_defaults: Initial ``props`` for nodes created by the editor.
        default_size_hint: The class default ``size_hint``, used when only one
            axis is set explicitly.
    """

    name: str
    cls: Callable[..., UIWidget]
    props: tuple[PropDef, ...] = ()
    container: bool = False
    add_params: tuple[PropDef, ...] = ()
    palette_defaults: dict[str, Any] = field(default_factory=dict)
    default_size_hint: tuple[float | None, float | None] = (None, None)


_REGISTRY: dict[str, WidgetType] = {}


def register_widget_type(widget_type: WidgetType) -> None:
    """Register a widget type, making it available in editor and builder."""
    _REGISTRY[widget_type.name] = widget_type


def get_widget_type(name: str) -> WidgetType:
    """Return the registered widget type for a spec type name."""
    try:
        return _REGISTRY[name]
    except KeyError:
        raise ValueError(f"Unknown widget type {name!r}. Registered: {sorted(_REGISTRY)}")


def widget_type_names() -> list[str]:
    """Names of all registered widget types, in registration order."""
    return list(_REGISTRY)


def default_node(type_name: str) -> UISpecNode:
    """Create a new spec node with the palette defaults of the given type."""
    widget_type = get_widget_type(type_name)
    return UISpecNode(type=type_name, props=dict(widget_type.palette_defaults))


def merged_size_hint(
    widget_type: WidgetType, spec: UISpecNode
) -> tuple[float | None, float | None] | object:
    """Combine ``size_hint_x``/``size_hint_y`` props into a ``size_hint`` tuple.

    Returns ``_UNSET`` if neither axis is set in the spec, meaning the class
    default should apply.
    """
    if "size_hint_x" not in spec.props and "size_hint_y" not in spec.props:
        return _UNSET
    default_x, default_y = widget_type.default_size_hint
    return (
        spec.props.get("size_hint_x", default_x),
        spec.props.get("size_hint_y", default_y),
    )


def constructor_kwargs(widget_type: WidgetType, spec: UISpecNode) -> dict[str, Any]:
    """Convert the props of a spec node into constructor keyword arguments."""
    kwargs: dict[str, Any] = {}
    for prop in widget_type.props:
        if prop.name in ("size_hint_x", "size_hint_y"):
            continue
        if prop.name not in spec.props:
            continue
        value = spec.props[prop.name]
        if prop.kind == "color" and value is not None:
            value = Color(*value)
        kwargs[prop.name] = value

    size_hint = merged_size_hint(widget_type, spec)
    if size_hint is not _UNSET:
        kwargs["size_hint"] = size_hint
    return kwargs


def layout_kwargs(parent_type: WidgetType, spec: UISpecNode, parent: UISpecNode) -> dict[str, Any]:
    """Sanitized kwargs for ``parent.add(child, ...)`` based on the child's spec."""
    allowed = {prop.name: prop for prop in parent_type.add_params}
    kwargs = {name: value for name, value in spec.layout.items() if name in allowed}

    # keep grid coordinates within the configured grid, invalid values
    # would crash the layout algorithm
    if parent_type.name == "UIGridLayout":
        column_count = int(parent.props.get("column_count", 1))
        row_count = int(parent.props.get("row_count", 1))
        column = min(max(int(kwargs.get("column", 0)), 0), column_count - 1)
        row = min(max(int(kwargs.get("row", 0)), 0), row_count - 1)
        kwargs["column"] = column
        kwargs["row"] = row
        kwargs["column_span"] = min(
            max(int(kwargs.get("column_span", 1)), 1), column_count - column
        )
        kwargs["row_span"] = min(max(int(kwargs.get("row_span", 1)), 1), row_count - row)
    return kwargs


def build_widget(spec: UISpecNode, mapping: dict[int, UIWidget] | None = None) -> UIWidget:
    """Build a real widget tree from a spec tree.

    Args:
        spec: Root spec node.
        mapping: Optional dict which will be filled with
            ``id(spec_node) -> widget`` entries for every built node.
    """
    widget_type = get_widget_type(spec.type)
    widget = widget_type.cls(**constructor_kwargs(widget_type, spec))
    if mapping is not None:
        mapping[id(spec)] = widget

    for child in spec.children:
        child_widget = build_widget(child, mapping)
        widget.add(child_widget, **layout_kwargs(widget_type, child, spec))
    return widget


def build_ui(spec: UISpecNode) -> tuple[UIWidget, dict[str, UIWidget]]:
    """Build a widget tree from a spec and collect widgets by their id.

    Returns:
        ``(root_widget, widgets)`` where ``widgets`` maps every spec ``id``
        to its built widget, ready for wiring up event handlers.
    """
    mapping: dict[int, UIWidget] = {}
    root = build_widget(spec, mapping)
    widgets = {node.id: mapping[id(node)] for node in spec.walk() if node.id}
    return root, widgets


def load_ui(path: str | Path) -> tuple[UIWidget, dict[str, UIWidget]]:
    """Load a spec JSON file (saved by the editor) and build the widget tree.

    Example::

        root, widgets = load_ui("main_menu.json")
        self.ui.add(root)

        @widgets["start_button"].event("on_click")
        def _on_start(event):
            ...
    """
    return build_ui(load_spec(path))


# ---------------------------------------------------------------------------
# Built-in widget types
# ---------------------------------------------------------------------------

_SIZE_HINT_PROPS = (
    PropDef("size_hint_x", "opt_float"),
    PropDef("size_hint_y", "opt_float"),
)

_ANCHOR_ADD_PARAMS = (
    PropDef("anchor_x", "choice", "center", ("left", "center", "right")),
    PropDef("anchor_y", "choice", "center", ("bottom", "center", "top")),
    PropDef("align_x", "float", 0),
    PropDef("align_y", "float", 0),
)

_GRID_ADD_PARAMS = (
    PropDef("column", "int", 0),
    PropDef("row", "int", 0),
    PropDef("column_span", "int", 1),
    PropDef("row_span", "int", 1),
)

register_widget_type(
    WidgetType(
        name="UIAnchorLayout",
        cls=UIAnchorLayout,
        props=(
            PropDef("size_hint_x", "opt_float", 1),
            PropDef("size_hint_y", "opt_float", 1),
        ),
        container=True,
        add_params=_ANCHOR_ADD_PARAMS,
        default_size_hint=(1, 1),
    )
)

register_widget_type(
    WidgetType(
        name="UIBoxLayout",
        cls=UIBoxLayout,
        props=(
            PropDef("vertical", "bool", True),
            PropDef("align", "choice", "center", ("left", "center", "right", "top", "bottom")),
            PropDef("space_between", "int", 0),
            *_SIZE_HINT_PROPS,
        ),
        container=True,
        palette_defaults={"vertical": True, "space_between": 4},
        default_size_hint=(0, 0),
    )
)

register_widget_type(
    WidgetType(
        name="UIGridLayout",
        cls=UIGridLayout,
        props=(
            PropDef("column_count", "int", 1),
            PropDef("row_count", "int", 1),
            PropDef("horizontal_spacing", "int", 0),
            PropDef("vertical_spacing", "int", 0),
            PropDef("align_horizontal", "choice", "center", ("left", "center", "right")),
            PropDef("align_vertical", "choice", "center", ("top", "center", "bottom")),
            *_SIZE_HINT_PROPS,
        ),
        container=True,
        add_params=_GRID_ADD_PARAMS,
        palette_defaults={
            "column_count": 2,
            "row_count": 2,
            "horizontal_spacing": 4,
            "vertical_spacing": 4,
        },
        default_size_hint=(0, 0),
    )
)

register_widget_type(
    WidgetType(
        name="UIFlatButton",
        cls=UIFlatButton,
        props=(
            PropDef("text", "str", ""),
            PropDef("width", "float", 100),
            PropDef("height", "float", 50),
            PropDef("multiline", "bool", False),
            *_SIZE_HINT_PROPS,
        ),
        palette_defaults={"text": "Button", "width": 150, "height": 40},
    )
)

register_widget_type(
    WidgetType(
        name="UILabel",
        cls=UILabel,
        props=(
            PropDef("text", "str", ""),
            PropDef("width", "opt_float"),
            PropDef("height", "opt_float"),
            PropDef("font_size", "float", 12),
            PropDef("bold", "bool", False),
            PropDef("italic", "bool", False),
            PropDef("multiline", "bool", False),
            PropDef("align", "choice", "left", ("left", "center", "right")),
            PropDef("text_color", "color", [255, 255, 255, 255]),
            *_SIZE_HINT_PROPS,
        ),
        palette_defaults={"text": "Label"},
    )
)

register_widget_type(
    WidgetType(
        name="UIInputText",
        cls=UIInputText,
        props=(
            PropDef("text", "str", ""),
            PropDef("width", "float", 100),
            PropDef("height", "float", 25),
            PropDef("font_size", "float", 12),
            *_SIZE_HINT_PROPS,
        ),
        palette_defaults={"width": 200, "height": 26},
    )
)

register_widget_type(
    WidgetType(
        name="UITextArea",
        cls=UITextArea,
        props=(
            PropDef("text", "str", ""),
            PropDef("width", "float", 400),
            PropDef("height", "float", 40),
            PropDef("font_size", "float", 12),
            PropDef("multiline", "bool", True),
            *_SIZE_HINT_PROPS,
        ),
        palette_defaults={"text": "Text area", "width": 300, "height": 150},
    )
)

register_widget_type(
    WidgetType(
        name="UISlider",
        cls=UISlider,
        props=(
            PropDef("value", "float", 0),
            PropDef("min_value", "float", 0),
            PropDef("max_value", "float", 100),
            PropDef("width", "float", 300),
            PropDef("height", "float", 20),
            *_SIZE_HINT_PROPS,
        ),
        palette_defaults={"value": 50, "width": 250, "height": 25},
    )
)

register_widget_type(
    WidgetType(
        name="UISpace",
        cls=UISpace,
        props=(
            PropDef("width", "float", 1),
            PropDef("height", "float", 1),
            PropDef("color", "color"),
            *_SIZE_HINT_PROPS,
        ),
        palette_defaults={"width": 20, "height": 20},
    )
)

register_widget_type(
    WidgetType(
        name="UIDummy",
        cls=UIDummy,
        props=(
            PropDef("width", "float", 100),
            PropDef("height", "float", 100),
            *_SIZE_HINT_PROPS,
        ),
        palette_defaults={"width": 100, "height": 100},
    )
)

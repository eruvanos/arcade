"""Experimental visual editor for arcade GUI setups.

Launch the editor with::

    python -m arcade.gui.experimental.editor

The editor is built with arcade GUI widgets itself. It edits a serializable
spec tree which can be

- saved to / loaded from JSON (:func:`save_spec` / :func:`load_spec`),
- built into a live widget tree at runtime (:func:`build_ui` / :func:`load_ui`),
- exported as runnable Python code (:func:`export_python`).

Typical game integration::

    from arcade.gui.experimental.editor import load_ui

    class MenuView(arcade.gui.UIView):
        def __init__(self):
            super().__init__()
            root, widgets = load_ui("main_menu.json")
            self.add_widget(root)

            @widgets["start_button"].event("on_click")
            def _start(event):
                ...

Custom widgets can be made editable via :func:`register_widget_type`.

.. warning::

    This is an experimental module, the API and the spec format may change
    without deprecation warnings.
"""

from .editor import UIEditorView, main
from .export import export_python
from .registry import (
    PropDef,
    WidgetType,
    build_ui,
    default_node,
    get_widget_type,
    load_ui,
    register_widget_type,
    widget_type_names,
)
from .spec import UISpecNode, load_spec, save_spec, spec_from_json, spec_to_json

__all__ = [
    "UIEditorView",
    "UISpecNode",
    "PropDef",
    "WidgetType",
    "build_ui",
    "default_node",
    "export_python",
    "get_widget_type",
    "load_spec",
    "load_ui",
    "main",
    "register_widget_type",
    "save_spec",
    "spec_from_json",
    "spec_to_json",
    "widget_type_names",
]

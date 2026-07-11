:orphan:

.. _gui_exp_editor:

GUI Editor
==========

The following example launches the experimental visual GUI editor
(``arcade.gui.experimental.editor``). The editor is built with the arcade GUI
itself and allows composing GUI setups interactively: add widgets from the
palette, arrange them in layouts, edit properties in the inspector, and
save/load the setup as JSON or export it as Python code.

Saved JSON files can be loaded at runtime with
``arcade.gui.experimental.editor.load_ui()``.

.. image:: images/gui_exp_editor.png
    :width: 600px
    :align: center
    :alt: Screen shot

.. literalinclude:: ../../arcade/examples/gui/exp_editor.py
    :caption: exp_editor.py
    :linenos:

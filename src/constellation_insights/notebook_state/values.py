"""Notebook state that several controls and cells share."""

from collections.abc import Mapping

from marimo._runtime.state import State


def _same(a, b):
    try:
        return type(a) is type(b) and bool(a == b)
    except TypeError, ValueError:  # arrays and frames have no single answer
        return a is b


class Value(State):
    """One shared value. Marimo reruns the cells that name it when it changes."""

    @property
    def value(self):
        return self()

    def set(self, new):
        """Change the value. An equal value reruns nothing."""
        if not _same(new, self()):
            # Marimo would call a function to calculate the next value.
            self._set_value(lambda _: new)

    def bind(self, control, *args, on_change=None, **options):
        """Build a Marimo control that shows this value and changes it.

        ``threshold.bind(mo.ui.slider, 1, 10, label="Threshold")``
        """
        if "value" in options:
            raise TypeError("ci.ui.value: bind() supplies value= from the state.")

        def changed(new):
            self.set(new)
            if on_change is not None:
                on_change(new)

        shown = self()
        choices = options.get("options", args[0] if args else None)
        if isinstance(choices, Mapping):
            # Marimo starts these controls from the label, not from what it stands for.
            def label(chosen):
                for name, choice in choices.items():
                    if _same(choice, chosen):
                        return name
                raise ValueError(f"ci.ui.value: {chosen!r} is not one of the options.")

            if isinstance(shown, (list, tuple)):
                shown = [label(chosen) for chosen in shown]
            elif shown is not None:
                shown = label(shown)
        return control(*args, value=shown, on_change=changed, **options)


def value(initial):
    """Declare state that several outputs share.

    Give each value its own variable, in a cell of its own. Every cell that names the
    variable reruns after a change. Bind controls in other cells; two controls bound
    to one value follow each other. Do not store Marimo controls in a value.
    """
    return Value(initial)

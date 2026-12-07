"""Translate interface labels, never submitted values or client records."""
from django.forms.boundfield import BoundField
from django.utils.translation import gettext, gettext_lazy


class InterfaceBoundField(BoundField):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.label = gettext(self.label) if self.label else self.label
        self.help_text = gettext(self.help_text) if self.help_text else self.help_text
        for key in ('placeholder', 'title', 'aria-label'):
            value = self.field.widget.attrs.get(key)
            if isinstance(value, str):
                self.field.widget.attrs[key] = gettext(value)


class InterfaceFormMixin:
    bound_field_class = InterfaceBoundField

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            input_type = getattr(field.widget, 'input_type', '')
            wire_formats = {'date': '%Y-%m-%d', 'datetime-local': '%Y-%m-%dT%H:%M', 'time': '%H:%M'}
            if input_type in wire_formats and hasattr(field.widget, 'format'):
                # HTML controls require ISO values even when prose uses DD/MM/YYYY.
                field.widget.format = wire_formats[input_type]
            field.error_messages = {
                key: gettext_lazy(value) if isinstance(value, str) else value
                for key, value in field.error_messages.items()
            }

from django import template
from django.urls import reverse
from django.utils.html import format_html

register = template.Library()


@register.simple_tag
def faceid_button(label="Sign in with AuraScan"):
    """{% load faceid %}{% faceid_button %}: link to the AuraScan hosted sign-in page."""
    return format_html('<a href="{}" class="faceid-btn" style="display:inline-flex;gap:8px;align-items:center;padding:11px 18px;'
                       'border-radius:10px;background:#4f46e5;color:#fff;font-weight:600;text-decoration:none">🙂 {}</a>',
                       reverse("faceid:redirect"), label)

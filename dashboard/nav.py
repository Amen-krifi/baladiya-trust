"""Page registry so one page can open another one on a given record (alert -> project detail, ...).

app.py fills PAGES with the st.Page objects this role may see; a link to a page the role cannot see is
simply not drawn.
"""

import streamlit as st

PAGES = {}


def go(page_key, **selection):
    """Remember the selection (e.g. project_id) and switch page."""
    for k, v in selection.items():
        st.session_state[f"sel_{k}"] = v
    st.switch_page(PAGES[page_key])


def button(page_key, label, key, **selection):
    if page_key not in PAGES:
        return
    if st.button(label, key=key):
        go(page_key, **selection)


def selected(name, default=None):
    return st.session_state.get(f"sel_{name}", default)


def clear(name):
    st.session_state.pop(f"sel_{name}", None)

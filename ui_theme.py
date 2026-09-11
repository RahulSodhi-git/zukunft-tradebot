"""Session-local appearance controls for the live dashboard."""
import streamlit as st


def dashboard_theme():
    dark = st.toggle("Dark mode", value=False, key="dashboard_dark_mode")
    colors = (
        ("#17191c", "#23262b", "#383e47", "#f1f3f5", "#b4bdca", "#98a2b3",
         "#65d68b", "#ff8b80", "#183b29", "#472723")
        if dark else
        ("#ffffff", "#f5f7fa", "#e6e9ef", "#1f2933", "#667085", "#98a2b3",
         "#178a3a", "#c0392b", "#e8f5e9", "#fdecea")
    )
    names = ("bg", "surface", "border", "text", "muted", "subtle",
             "positive", "negative", "positive-bg", "negative-bg")
    variables = ";".join(f"--dash-{name}:{color}" for name, color in zip(names, colors))
    st.html(f"<style>:root{{{variables};color-scheme:{'dark' if dark else 'light'}}}</style>")
    st.html("""<style>
    .stApp, [data-testid="stHeader"], [data-testid="stAppViewContainer"] {
        background:var(--dash-bg);color:var(--dash-text);
    }
    [data-testid="stSidebar"] {background:var(--dash-surface);color:var(--dash-text)}
    .stApp h1,.stApp h2,.stApp h3,.stApp h4,.stApp label,
    [data-testid="stMetricValue"], [data-testid="stMarkdownContainer"],
    [data-testid="stSidebarNavLink"] span {color:var(--dash-text)}
    [data-testid="stCaptionContainer"], [data-testid="stCaptionContainer"] p {
        color:var(--dash-muted);
    }
    .stApp input,.stApp textarea,.stApp [data-baseweb="input"],
    .stApp [data-baseweb="base-input"],.stApp [data-baseweb="select"] > div,
    .stApp [data-baseweb="tag"],.stApp [data-testid="stNumberInputContainer"],
    .stApp button:not([kind="primary"]):not([kind="primaryFormSubmit"]),
    .stApp [data-testid="stExpander"] details {
        background:var(--dash-surface);color:var(--dash-text);border-color:var(--dash-border);
    }
    .stApp button[kind="secondary"]:hover {border-color:#4c9aff}
    .stApp input::placeholder {color:var(--dash-muted)}
    .stApp [data-baseweb="select"] svg {fill:var(--dash-text)}
    [data-baseweb="popover"] [role="listbox"],
    [data-baseweb="popover"] [role="option"] {
        background:var(--dash-surface);color:var(--dash-text);
    }
    [data-baseweb="popover"] [role="option"]:hover {background:var(--dash-border)}
    </style>""")

import hashlib, hmac, os, sqlite3
import streamlit as st

def hash_pw(password, salt):
    return hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 600_000)

def require_login():
    if "user" in st.session_state:
        return st.session_state.user

    st.set_page_config(page_title="ScholarLens", page_icon="🔎", layout="centered")
    st.markdown(
        "<style>[data-testid='stSidebar'], [data-testid='stSidebarCollapsedControl']"
        "{display:none}</style>", unsafe_allow_html=True)

    db = sqlite3.connect("data/users.db")
    db.execute("CREATE TABLE IF NOT EXISTS users(name TEXT PRIMARY KEY, salt BLOB, hash BLOB)")

    st.write("")
    st.markdown("<h1 style='text-align:center'>ScholarLens</h1>"
                "<p style='text-align:center;opacity:.7'>Your AI research assistant</p>",
                unsafe_allow_html=True)

    _, mid, _ = st.columns([1, 2, 1])
    with mid:
        with st.container(border=True):
            login_tab, signup_tab = st.tabs(["Log in", "Sign up"])

            with login_tab:
                with st.form("login"):
                    name = st.text_input("Username", key="li_name").strip()
                    pw = st.text_input("Password", type="password", key="li_pw")
                    go = st.form_submit_button("Log in", use_container_width=True)
                if go:
                    row = db.execute("SELECT salt, hash FROM users WHERE name=?", (name,)).fetchone()
                    if row and hmac.compare_digest(row[1], hash_pw(pw, row[0])):
                        st.session_state.user = name
                        st.rerun()
                    else:
                        st.error("Incorrect username or password.")

            with signup_tab:
                with st.form("signup"):
                    name = st.text_input("Choose a username", key="su_name").strip()
                    pw = st.text_input("Password (8+ characters)", type="password", key="su_pw")
                    pw2 = st.text_input("Confirm password", type="password", key="su_pw2")
                    go = st.form_submit_button("Create account", use_container_width=True)
                if go:
                    exists = db.execute("SELECT 1 FROM users WHERE name=?", (name,)).fetchone()
                    if not name:
                        st.error("Please enter a username.")
                    elif exists:
                        st.error("That username is already taken.")
                    elif len(pw) < 8:
                        st.error("Password must be at least 8 characters.")
                    elif pw != pw2:
                        st.error("Passwords do not match.")
                    else:
                        salt = os.urandom(16)
                        with db:
                            db.execute("INSERT INTO users VALUES(?,?,?)", (name, salt, hash_pw(pw, salt)))
                        st.success("Account created. Please log in.")
    st.stop() 
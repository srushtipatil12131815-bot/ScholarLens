from dotenv import load_dotenv
load_dotenv()

import html
import io
import json
import os
import re
import sqlite3
import truststore
truststore.inject_into_ssl()

import pymupdf
import streamlit as st
import streamlit.components.v1 as components
from google import genai
from google.genai import errors, types
from gtts import gTTS
from pptx import Presentation
from auth import require_login

MODEL = "gemini-3.5-flash-lite"
client = genai.Client()
os.makedirs("data", exist_ok=True)
db = sqlite3.connect("data/notes.db", check_same_thread=False)
db.execute("CREATE TABLE IF NOT EXISTS user_notes(id INTEGER PRIMARY KEY, user TEXT, file TEXT, content TEXT)")

JSON_MODE = types.GenerateContentConfig(response_mime_type="application/json")

BACKUP_MODEL = "gemini-3.1-flash-lite"

def call_gemini(prompt, config=None):
    for model in (MODEL, BACKUP_MODEL):
        try:
            return client.models.generate_content(model=model, contents=prompt, config=config).text
        except errors.APIError as e:
            if e.code not in (429, 503):  # only busy or rate-limit errors
                raise
    raise RuntimeError("The AI service is busy right now. Please try again in a minute.")

def ask(prompt):
    return call_gemini(prompt)

def read_pdf(f):
    with pymupdf.open(stream=f.getvalue(), filetype="pdf") as doc:
        return "\n".join(page.get_text() for page in doc)

def make_audio(summary):
    plain = re.sub(r"[*#`_>]", "", summary)  # don't read markdown symbols aloud
    buf = io.BytesIO()
    gTTS(plain, lang="en").write_to_fp(buf)
    return buf.getvalue()

def make_insights(text):
    return ask(
        "Analyse this research paper in simple language. Use these headings: "
        "Key findings, Strengths, Limitations, Research gaps, Future work ideas. "
        "Use only what the paper supports, and label your own suggestions as suggestions.\n\n" + text)

def make_comparison(name1, text1, name2, text2):
    return ask(
        "Compare these two research papers in simple language. Give a markdown table with rows "
        "for objective, method, dataset, results and limitations, then list key similarities "
        "and differences. Write 'Not mentioned' if a paper does not say.\n\n"
        f"PAPER 1 ({name1}):\n{text1}\n\nPAPER 2 ({name2}):\n{text2}")

def ask_json(prompt, tries=3):
    for attempt in range(tries):
        raw = call_gemini(prompt, JSON_MODE)
        try:
            return json.loads(raw)
        except json.JSONDecodeError:  # the model sometimes returns broken JSON
            if attempt == tries - 1:
                raise

def make_cards(text):
    return ask_json(
        "Create 8 flashcards from this document. Return a JSON list of "
        "objects with keys q and a.\n\n" + text)

def make_mindmap(text):
    return ask_json(
        "Create a mind map of this document. Return JSON in this shape: "
        '{"title": "...", "children": [{"title": "...", "children": [{"title": "..."}]}]}. '
        "Use 5 to 7 main branches, each with 2 to 4 short sub-points "
        "(maximum 6 words each).\n\n" + text)

mindmap_view = components.declare_component(
    "mindmap", path=os.path.join(os.path.dirname(os.path.abspath(__file__)), "mindmap"))

def expand_node(tree, path, text):
    node, trail = tree, [tree["title"]]
    for i in path:
        node = node["children"][i]
        trail.append(node["title"])
    titles = ask_json(
        "Using only this document, give 3 to 5 informative subpoints ('Short name: key fact', "
        "with numbers where the document has them, maximum 14 words each) for the topic "
        f"'{' > '.join(trail)}'. Return a JSON list of strings.\n\n{text}")
    node["children"] = [{"title": str(t)} for t in titles]

def make_slides(text):
    return ask_json(
        "Make a presentation of 8 slides from this document. Return a JSON list of objects "
        "with keys title and bullets (3 to 4 strings, maximum 12 words each).\n\n" + text)

def to_pptx(slides):
    prs = Presentation()
    for s in slides:
        slide = prs.slides.add_slide(prs.slide_layouts[1])
        slide.shapes.title.text = s["title"]
        slide.placeholders[1].text = "\n".join(s["bullets"])
    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()

def make_infographic(text):
    return ask_json(
        "Summarize this document as an infographic. Return JSON with keys: title, "
        "stats (3 objects with value and label, only figures stated in the document, else an empty list), "
        "points (4 objects with heading and text, maximum 20 words), takeaway (one sentence).\n\n" + text)

def infographic_html(d):
    e = lambda v: html.escape(str(v))
    box = "border-radius:12px;padding:16px;color:#1a1a1a;background:"
    colors = ["#c5cbff", "#a3dccf", "#f3e2b3", "#bad3f0"]
    grid = "display:grid;gap:12px;margin-bottom:12px;grid-template-columns:repeat(auto-fit,minmax(200px,1fr))"
    stats = "".join(
        f'<div style="{box}#fff;text-align:center"><div style="font-size:30px;font-weight:700">'
        f'{e(s["value"])}</div>{e(s["label"])}</div>' for s in d["stats"])
    points = "".join(
        f'<div style="{box}{colors[i % 4]}"><b>{e(p["heading"])}</b><br>{e(p["text"])}</div>'
        for i, p in enumerate(d["points"]))
    return (f'<meta charset="utf-8"><div style="font-family:sans-serif;background:#2b2d42;padding:20px;border-radius:16px">'
            f'<h2 style="color:#fff;text-align:center">{e(d["title"])}</h2>'
            f'<div style="{grid}">{stats}</div><div style="{grid}">{points}</div>'
            f'<div style="{box}#fff"><b>Takeaway:</b> {e(d["takeaway"])}</div></div>')

st.set_page_config(page_title="ScholarLens", layout="wide")
user = require_login()
st.title("ScholarLens")
mode = st.radio("What are you uploading?", ["Class notes / study material", "Research paper"], horizontal=True)
file = st.file_uploader("Upload a PDF", type="pdf")

if file:
    text = read_pdf(file)
    research = mode == "Research paper"
    names = ["Summary", "Mind map", "Flashcards", "Slide deck", "Infographic", "Ask"]
    if research:
        names[1:1] = ["Insights", "Compare"]
    tabs = dict(zip(names, st.tabs(names)))

    def generate(label, key, make):
        if st.button(label):
            try:
                with st.spinner("Working..."):
                    st.session_state[key] = (file.name, make(text))
            except Exception as e:
                st.error(f"Failed: {e}")
        saved = st.session_state.get(key)
        return saved[1] if saved and saved[0] == file.name else None

    with tabs["Summary"]:
        summary = generate("Summarize", "summary",
                           lambda t: ask("Summarize in simple bullet points:\n\n" + t))
        if summary:
            st.markdown(summary)
            if st.button("Listen to summary"):
                try:
                    st.session_state.audio = (summary, make_audio(summary))
                except Exception as e:
                    st.error(f"Audio failed: {e}")
            audio = st.session_state.get("audio")
            if audio and audio[0] == summary:
                st.audio(audio[1], format="audio/mp3")
            if st.button("Save as note"):
                with db:
                    db.execute("INSERT INTO user_notes(user, file, content) VALUES(?,?,?)",
                               (user, file.name, summary))
                st.success("Note saved")

    if research:
        with tabs["Insights"]:
            insights = generate("Get insights", "insights", make_insights)
            if insights:
                st.markdown(insights)

        with tabs["Compare"]:
            other = st.file_uploader("Upload a second PDF to compare", type="pdf", key="compare")
            if other:
                pair = (file.name, other.name)
                if st.button("Compare papers"):
                    try:
                        with st.spinner("Comparing..."):
                            st.session_state.comparison = (
                                pair, make_comparison(file.name, text, other.name, read_pdf(other)))
                    except Exception as e:
                        st.error(f"Comparison failed: {e}")
                comp = st.session_state.get("comparison")
                if comp and comp[0] == pair:
                    st.markdown(comp[1])

    with tabs["Mind map"]:
        tree = generate("Make mind map", "mindmap", make_mindmap)
        if tree:
            click = mindmap_view(tree=tree, key=f"mm_{file.name}", default=None)
            if click and click["n"] != st.session_state.get("mm_done"):
                st.session_state.mm_done = click["n"]
                try:
                    with st.spinner("Thinking..."):
                        if click["action"] == "expand":
                            expand_node(tree, click["path"], text)
                        else:
                            node = tree
                            for i in click["path"]:
                                node = node["children"][i]
                            st.session_state.mm_answer = (file.name, node["title"], ask(
                                "Using only this document, briefly explain this topic: "
                                f"{node['title']}\n\n{text}"))
                except Exception as e:
                    st.error(f"Mind map action failed: {e}")
                else:
                    st.rerun()
            answer = st.session_state.get("mm_answer")
            if answer and answer[0] == file.name:
                st.info(f"**{answer[1]}**\n\n{answer[2]}")

    with tabs["Flashcards"]:
        cards = generate("Make flashcards", "cards", make_cards)
        for i, c in enumerate(cards or [], 1):
            with st.expander(f"Q{i}. {c['q']}"):
                st.write(c["a"])

    with tabs["Slide deck"]:
        slides = generate("Make slide deck", "slides", make_slides)
        if slides:
            page = min(st.session_state.get("page", 0), len(slides) - 1)
            back, forward = st.columns(2)
            if back.button("Back"):
                page = max(page - 1, 0)
            if forward.button("Next"):
                page = min(page + 1, len(slides) - 1)
            st.session_state.page = page
            with st.container(border=True):
                st.subheader(slides[page]["title"])
                for b in slides[page]["bullets"]:
                    st.markdown(f"- {b}")
            st.caption(f"Slide {page + 1} of {len(slides)}")
            st.download_button("Download PowerPoint", to_pptx(slides), "slides.pptx")

    with tabs["Infographic"]:
        info = generate("Make infographic", "infographic", make_infographic)
        if info:
            try:
                page_html = infographic_html(info)
                st.html(page_html)
                st.download_button("Download infographic", page_html, "infographic.html")
            except (KeyError, TypeError):
                st.error("Gemini returned an unexpected format. Click Make infographic again.")

    with tabs["Ask"]:
        q = st.chat_input("Ask about this PDF")
        if q:
            st.chat_message("user").write(q)
            try:
                st.chat_message("assistant").write(
                    ask(f"Answer only from this document. If not there, say so.\n\n{text}\n\nQuestion: {q}"))
            except Exception as e:
                st.error(str(e))

with st.sidebar:
    st.write(f"Logged in as **{user}**")
    if st.button("Logout"):
        del st.session_state["user"]
        st.rerun()
    st.header("My notes")
    for name, content in db.execute(
            "SELECT file, content FROM user_notes WHERE user=? ORDER BY id DESC", (user,)):
        with st.expander(name):
            st.markdown(content)
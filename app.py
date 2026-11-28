"""Streamlit chat UI for BizChat: streamlit run app.py"""
import streamlit as st


@st.cache_resource                       # load the embedding model + Qdrant only once, not on every rerun
def load_bizchat():
    import bizchat
    return bizchat


bizchat = load_bizchat()

st.set_page_config(page_title="BizChat", page_icon="💼")
st.title("💼 BizChat")
st.caption("Ask about sales data (text-to-SQL) or company policies (RAG).")

with st.sidebar:
    st.metric("Tokens used", f"{bizchat.used:,} / {bizchat.SESSION_BUDGET:,}")
    st.progress(min(bizchat.used / bizchat.SESSION_BUDGET, 1.0))
    st.markdown("**Try:**\n- Which city's customers spent the most?\n"
                "- What's the return policy?\n- Delete all orders")

if "messages" not in st.session_state:
    st.session_state.messages = []

for m in st.session_state.messages:
    with st.chat_message(m["role"]):
        st.markdown(m["content"])

if q := st.chat_input("Ask a business question..."):
    st.session_state.messages.append({"role": "user", "content": q})
    with st.chat_message("user"):
        st.markdown(q)
    with st.chat_message("assistant"):
        with st.spinner("Thinking..."):
            try:
                answer = bizchat.chat(q)
            except Exception as e:
                answer = f"Error: {e}"
        if "\n(SQL used: " in answer:    # show the SQL as a formatted code block
            text, sql = answer.split("\n(SQL used: ", 1)
            answer = f"{text}\n\n**SQL used:**\n```sql\n{sql.removesuffix(')')}\n```"
        st.markdown(answer)
    st.session_state.messages.append({"role": "assistant", "content": answer})
    st.rerun()                           # refresh the sidebar token counter

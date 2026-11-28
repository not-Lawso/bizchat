"""BizChat: ask business questions in plain English.

Router (LLM) -> DATA: text-to-SQL on SQLite  |  DOCS: RAG over company policies (Qdrant)
Every LLM call is token-logged, budget-checked and traced in LangSmith.
"""
import os, time, csv, re, sqlite3
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()                                   # load keys BEFORE importing langsmith/genai

from google import genai
from google.genai import types
from google.genai import errors as genai_errors
from langsmith import traceable

BASE = Path(__file__).parent
DB_PATH = BASE / "sales.db"
LOG_PATH = BASE / "token_log.csv"

# ---------------------------------------------------------------- Step 2: LLM helper
client = genai.Client(api_key=os.environ["GEMINI_API_KEY"],
                      http_options=types.HttpOptions(timeout=60_000))   # ms; never hang forever
MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")   # fast + cheap; override in .env
# Flash models "think" by default; those hidden tokens count against our budget.
# Our tasks are simple, so we keep thinking as low as the model allows:
# Gemini 3.x uses a thinking *level*, Gemini 2.5 uses a token *budget*.
if MODEL.startswith("gemini-2.5"):
    _thinking = types.ThinkingConfig(thinking_budget=0)
else:
    _thinking = types.ThinkingConfig(thinking_level="low")
CONFIG = types.GenerateContentConfig(thinking_config=_thinking)
SESSION_BUDGET = 20000                          # token quota per session
used = 0


@traceable(run_type="llm", name="gemini_call")
def ask_llm(prompt, step):
    global used
    if used >= SESSION_BUDGET:
        raise RuntimeError("Token budget exceeded for this session")
    start = time.time()
    for attempt in range(3):                    # retry temporary errors: 429 rate limit, 503 busy, 504 timeout
        try:
            resp = client.models.generate_content(model=MODEL, contents=prompt, config=CONFIG)
            break
        except genai_errors.APIError as e:
            if e.code not in (429, 500, 503, 504) or attempt == 2:
                raise
            # free tier = 15 requests/min, so a 429 needs a longer wait than a busy server
            time.sleep(20 if e.code == 429 else 2 ** attempt)
    u = resp.usage_metadata
    used += u.total_token_count or 0

    new_file = not LOG_PATH.exists()
    with open(LOG_PATH, "a", newline="") as f:
        w = csv.writer(f)
        if new_file:
            w.writerow(["time", "step", "prompt_tokens", "output_tokens", "total_tokens", "seconds"])
        w.writerow([time.strftime("%H:%M:%S"), step,
                    u.prompt_token_count, u.candidates_token_count, u.total_token_count,
                    round(time.time() - start, 2)])
    return resp.text or ""


# ---------------------------------------------------------------- Step 3: Text-to-SQL
SCHEMA = """customers(id, name, city)
products(id, name, category, price)
orders(id, customer_id -> customers.id, product_id -> products.id, quantity, order_date 'YYYY-MM-DD')
Revenue of an order = orders.quantity * products.price"""

BLOCKED = re.compile(
    r"\b(insert|update|delete|drop|alter|create|attach|detach|pragma|replace|vacuum|reindex)\b", re.I)


def clean_sql(text):
    """Strip markdown code fences and a trailing semicolon from the model's reply."""
    m = re.search(r"```(?:sql)?\s*(.*?)```", text, re.S | re.I)
    if m:
        text = m.group(1)
    return text.strip().rstrip(";").strip()


def validate(sql):
    if not re.match(r"^\s*(select|with)\b", sql, re.I):
        raise ValueError("Only SELECT queries are allowed")
    if ";" in sql:
        raise ValueError("Multiple statements are not allowed")
    if BLOCKED.search(sql):
        raise ValueError("Write operation detected")
    return sql


def run_sql(sql):
    con = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)   # read-only at the DB level too
    try:
        cur = con.execute(sql)
        cols = [d[0] for d in cur.description]
        rows = cur.fetchmany(50)                                    # cap result size -> caps tokens
    finally:
        con.close()
    return cols, rows


@traceable(name="text_to_sql")
def answer_with_sql(question):
    prompt = f"""You write SQLite queries.
Schema:
{SCHEMA}
Return ONLY one SELECT query, no explanation.
Always select the computed number next to the label, e.g. SELECT city, SUM(...) AS total_spent, not just SELECT city.
If the request asks to change data (insert, update, delete, drop, etc.), reply with the single word REFUSE.
Question: {question}"""
    error = ""
    for attempt in range(2):                       # one self-correction retry
        sql = clean_sql(ask_llm(prompt + error, "sql"))
        if sql.upper() == "REFUSE":                # safety layer 1: the model declines
            return "Blocked: BizChat is read-only and cannot modify data."
        try:
            cols, rows = run_sql(validate(sql))
            break
        except (ValueError, sqlite3.Error) as e:   # only SQL problems are retried
            error = f"\nYour previous query:\n{sql}\nfailed with: {e}. Write a corrected query."
    else:                                          # safety layer 2 (validator) or SQL kept failing
        return f"Sorry, I couldn't answer that safely. (Blocked/failed query: {sql})"

    summary = ask_llm(f"Question: {question}\nColumns: {cols}\nRows: {rows}\n"
                      "Answer in one or two plain sentences using only these results. "
                      "Prices are in Indian rupees.",
                      "summarise")
    return f"{summary.strip()}\n(SQL used: {sql})"


# ---------------------------------------------------------------- Step 4: RAG with Qdrant
from sentence_transformers import SentenceTransformer
from qdrant_client import QdrantClient
from qdrant_client.models import VectorParams, Distance, PointStruct

embedder = SentenceTransformer("all-MiniLM-L6-v2")       # 384-dimensional vectors
qdrant = QdrantClient(":memory:")                         # no server needed
DOCS = [
    "Return policy: products can be returned within 30 days with the invoice.",
    "Laptops carry a 1-year warranty; extended warranty costs 5% of the price.",
    "Orders above 50,000 rupees get free delivery within Bangalore.",
    "Bulk orders of more than 20 units need manager approval.",
    "Corporate customers must pay within 45 days of the invoice date.",
    "Office chairs are delivered fully assembled.",
]
qdrant.create_collection("policies",
                         vectors_config=VectorParams(size=384, distance=Distance.COSINE))
vecs = embedder.encode(DOCS)
qdrant.upsert("policies", points=[
    PointStruct(id=i, vector=v.tolist(), payload={"text": t})
    for i, (t, v) in enumerate(zip(DOCS, vecs))])


@traceable(name="rag")
def answer_with_docs(question):
    qvec = embedder.encode(question).tolist()
    hits = qdrant.query_points("policies", query=qvec, limit=3).points
    context = "\n".join(h.payload["text"] for h in hits)
    return ask_llm("Answer ONLY from the context below, in a full sentence, and mention any "
                   "conditions that apply. If the answer isn't there, "
                   f"say you don't know.\nContext:\n{context}\nQuestion: {question}", "rag").strip()


# ---------------------------------------------------------------- Step 5: Router + chat loop
@traceable(name="router")
def route(question):
    label = ask_llm("Reply with one word. DATA if the question needs numbers from the sales "
                    "database (customers, products, orders). DOCS if it's about company policies.\n"
                    f"Question: {question}", "route").strip().upper()
    return "DATA" if "DATA" in label else "DOCS"


@traceable(name="bizchat")
def chat(question):
    return answer_with_sql(question) if route(question) == "DATA" else answer_with_docs(question)


if __name__ == "__main__":
    print("BizChat ready. Type 'exit' to quit.")
    while True:
        q = input("\nYou: ").strip()
        if not q:
            continue
        if q.lower() in ("exit", "quit"):
            break
        try:
            print("BizChat:", chat(q), f"\n[tokens used this session: {used}]")
        except Exception as e:
            print("Error:", e)

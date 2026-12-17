"""End-to-end demo against a running RAGBase API.

RAGBASE_API_KEY=rb_... python sdk/examples/quickstart.py handbook.pdf "What is the PTO policy?"
"""

import os
import sys

from ragbase import RagBase

path, question = sys.argv[1], sys.argv[2]

with RagBase(
    api_key=os.environ["RAGBASE_API_KEY"],
    base_url=os.environ.get("RAGBASE_URL", "http://localhost:8000"),
) as rb:
    collection = rb.collections.create("sdk-quickstart")
    doc = rb.documents.upload(collection.id, path)
    rb.documents.wait_until_ready(doc.id)

    for event in rb.query_stream(collection.id, question):
        if event.__class__.__name__ == "TokenEvent":
            print(event.text, end="", flush=True)  # type: ignore[attr-defined]
    print()

    result = rb.query(collection.id, question)
    for c in result.citations:
        print(f"[{c.n}] {c.filename} (page {c.page})")

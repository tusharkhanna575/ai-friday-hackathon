import os
import json
import importlib
import hashlib
import math
import logging
from datetime import date, timedelta
from typing import Optional


def _load_symbol(module_paths, symbol_name: str):
    if isinstance(module_paths, str):
        module_paths = [module_paths]

    import_errors = []

    for module_path in module_paths:
        try:
            module = importlib.import_module(module_path)
            return getattr(module, symbol_name)
        except (ModuleNotFoundError, AttributeError) as err:
            import_errors.append(f"{module_path}: {err}")

    raise ModuleNotFoundError(
        f"Could not import {symbol_name}. Tried: {', '.join(module_paths)}. "
        f"Errors: {' | '.join(import_errors)}"
    )


enrich_query = _load_symbol("backend.utils.helpers", "enrich_query")
Embeddings = _load_symbol("langchain_core.embeddings", "Embeddings")


class _LocalHashEmbeddings(Embeddings):
    """Deterministic local embeddings used when remote model download is unavailable."""

    def __init__(self, dim: int = 256):
        self.dim = dim

    def _embed_text(self, text: str):
        vec = [0.0] * self.dim
        tokens = (text or "").lower().split()

        for token in tokens:
            digest = hashlib.sha256(token.encode("utf-8")).digest()
            index = int.from_bytes(digest[:4], "big") % self.dim
            sign = 1.0 if digest[4] % 2 == 0 else -1.0
            vec[index] += sign

        norm = math.sqrt(sum(v * v for v in vec))
        if norm > 0:
            vec = [v / norm for v in vec]

        return vec

    def embed_documents(self, texts):
        return [self._embed_text(t) for t in texts]

    def embed_query(self, text):
        return self._embed_text(text)

    def __call__(self, text):
        return self.embed_query(text)


class MaintenanceRAG:
    def __init__(self, model_name: str):
        ChatOpenAI = _load_symbol("langchain_openai", "ChatOpenAI")

        self.model_name = model_name
        self.vectorstore = None
        self.qa_chain = None
        self.llm = None
        self.llm_unavailable_reason = None

        api_key = (
            os.getenv("GENAI_API_KEY")
            or os.getenv("OPENAI_API_KEY")
            or os.getenv("API_KEY")
        )
        if not api_key:
            self.llm_unavailable_reason = (
                "Missing API key. Set one of: GENAI_API_KEY, OPENAI_API_KEY, or API_KEY."
            )
            logging.warning("LLM unavailable: %s", self.llm_unavailable_reason)
        else:
            self.llm = ChatOpenAI(
                base_url="https://genailab.tcs.in",
                model=model_name,
                api_key=api_key
            )

    # -------------------------------
    # LOAD JSON GUIDELINES
    # -------------------------------
    def load_json_documents(self, path: str):
        Document = _load_symbol(
            ["langchain_core.documents", "langchain.schema"],
            "Document"
        )

        docs = []

        with open(path, "r") as f:
            data = json.load(f)

        for item in data:
            text = f"""
            Machine Type: {item.get('machine_type', '')}
            Guideline: {item.get('guideline', '')}
            """
            docs.append(Document(page_content=text))

        return docs

    # -------------------------------
    # LOAD PDF DOCUMENT
    # -------------------------------
    def load_pdf_documents(self, path: str):
        PyPDFLoader = _load_symbol(
            ["langchain_community.document_loaders", "langchain.document_loaders"],
            "PyPDFLoader"
        )

        loader = PyPDFLoader(path)
        return loader.load()

    # -------------------------------
    # BUILD VECTOR STORE
    # -------------------------------
    def build_vectorstore(self, json_path: str, pdf_path: Optional[str] = None, cache_dir: str = "backend/models/faiss_index"):
        FAISS = _load_symbol(
            ["langchain_community.vectorstores", "langchain.vectorstores"],
            "FAISS"
        )
        HuggingFaceEmbeddings = _load_symbol(
            [
                "langchain_huggingface",
                "langchain_community.embeddings",
                "langchain.embeddings",
            ],
            "HuggingFaceEmbeddings"
        )
        RecursiveCharacterTextSplitter = _load_symbol(
            ["langchain_text_splitters", "langchain.text_splitter"],
            "RecursiveCharacterTextSplitter"
        )

        documents = []

        # Prefer HuggingFace embeddings; fallback to deterministic local embeddings offline.
        try:
            embeddings = HuggingFaceEmbeddings(
                model_name="all-MiniLM-L6-v2"
            )
        except Exception:
            embeddings = _LocalHashEmbeddings()

        # Try loading a prebuilt local FAISS index to avoid rebuild on startup.
        if cache_dir and os.path.isdir(cache_dir):
            try:
                self.vectorstore = FAISS.load_local(
                    cache_dir,
                    embeddings,
                    allow_dangerous_deserialization=True,
                )
                return
            except Exception as e:
                logging.warning("Failed to load cached FAISS index from %s: %s", cache_dir, str(e))

        # Load JSON
        documents.extend(self.load_json_documents(json_path))

        # Load PDF if provided
        if pdf_path and os.path.exists(pdf_path):
            documents.extend(self.load_pdf_documents(pdf_path))

        # Split into chunks
        splitter = RecursiveCharacterTextSplitter(
            chunk_size=300,
            chunk_overlap=50
        )

        split_docs = splitter.split_documents(documents)

        self.vectorstore = FAISS.from_documents(split_docs, embeddings)

        # Persist index so subsequent restarts avoid expensive embedding/index rebuild.
        if cache_dir:
            try:
                os.makedirs(cache_dir, exist_ok=True)
                self.vectorstore.save_local(cache_dir)
            except Exception as e:
                logging.warning("Failed to save FAISS index cache to %s: %s", cache_dir, str(e))

    # -------------------------------
    # SETUP QA CHAIN
    # -------------------------------
    def setup_chain(self):
        RetrievalQA = _load_symbol(
            ["langchain.chains", "langchain_classic.chains"],
            "RetrievalQA"
        )

        if self.llm is None:
            self.qa_chain = None
            return

        if self.vectorstore is None:
            self.qa_chain = None
            return

        retriever = self.vectorstore.as_retriever(search_kwargs={"k": 3})

        self.qa_chain = RetrievalQA.from_chain_type(
            llm=self.llm,
            retriever=retriever
        )

    def _retrieval_fallback(self, question: str):
        if self.vectorstore is None:
            return "Unable to retrieve maintenance guidance right now."

        docs = self.vectorstore.similarity_search(question, k=3)
        snippets = []
        for i, doc in enumerate(docs, start=1):
            text = " ".join((doc.page_content or "").split())
            if text:
                snippets.append(f"{i}. {text}")

        if not snippets:
            return "No relevant maintenance guidelines were found for this query."

        q = (question or "").lower()
        if "schedule" in q:
            weekday_map = {
                "monday": 0,
                "tuesday": 1,
                "wednesday": 2,
                "thursday": 3,
                "friday": 4,
                "saturday": 5,
                "sunday": 6,
            }
            target_day = next((name for name in weekday_map if name in q), None)

            if target_day:
                today = date.today()
                target_index = weekday_map[target_day]
                days_until_target = (target_index - today.weekday()) % 7
                if days_until_target == 0:
                    days_until_target = 7

                next_target_date = today + timedelta(days=days_until_target)
                suggested_time = "10:00"
                day_label = target_day.capitalize()

                return "\n".join([
                    f"Yes. You can schedule maintenance next {day_label} ({next_target_date.isoformat()}) at {suggested_time}.",
                    "Suggested plan:",
                    "1. Prioritize machines with high failure probability first.",
                    "2. Confirm tool wear and torque trends before the slot.",
                    "3. Reserve a 90-150 minute maintenance window.",
                    "Relevant guidelines:",
                    *snippets,
                ])

        return "\n".join([
            "Here are the most relevant maintenance guidelines from the knowledge base:",
            *snippets,
        ])

    # -------------------------------
    # QUERY FUNCTION
    # -------------------------------
    def query(self, question: str, machine_data: Optional[dict] = None):
        try:
            if self.qa_chain is None:
                return self._retrieval_fallback(question)

            # Add machine context if available
            enriched_query = enrich_query(question, machine_data)

            response = self.qa_chain.invoke({"query": enriched_query})

            return response["result"]

        except Exception:
            logging.exception("RAG query failed; using retrieval fallback")
            fallback = self._retrieval_fallback(question)
            return fallback

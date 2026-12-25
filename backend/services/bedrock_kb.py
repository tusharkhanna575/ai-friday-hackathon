"""Retriever backed by an Amazon Bedrock Knowledge Base.

Bedrock does the parsing, chunking, embedding and search; this only maps its
results to the same Passage objects the local retriever returns.
"""

import os

from backend.services.knowledge import Passage


class BedrockKBRetriever:
    def __init__(self, kb_id: str, client=None, min_score: float | None = None):
        if client is None:
            import boto3

            client = boto3.client("bedrock-agent-runtime")
        self.kb_id = kb_id
        self.client = client
        # Score scales depend on the KB's vector store, so tune this per KB.
        self.min_score = float(os.getenv("BEDROCK_KB_MIN_SCORE") or 0) if min_score is None else min_score

    def search(self, query: str, k: int = 4) -> list[Passage]:
        response = self.client.retrieve(
            knowledgeBaseId=self.kb_id,
            retrievalQuery={"text": query},
            retrievalConfiguration={"vectorSearchConfiguration": {"numberOfResults": k}},
        )
        passages = []
        for result in response.get("retrievalResults", []):
            text = " ".join(result.get("content", {}).get("text", "").split())
            if not text or result.get("score", 0) < self.min_score:
                continue
            metadata = result.get("metadata", {})
            uri = result.get("location", {}).get("s3Location", {}).get("uri", "")
            source = uri.rsplit("/", 1)[-1] or "Bedrock knowledge base"
            page = metadata.get("x-amz-bedrock-kb-document-page-number")
            passages.append(Passage(text, f"{source} p.{int(page)}" if page is not None else source))
        return passages

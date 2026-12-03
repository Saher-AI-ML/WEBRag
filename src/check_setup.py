"""Check local embeddings and configured hosted answer/judge models."""

import os

from dotenv import load_dotenv
from sentence_transformers import SentenceTransformer

from src.llm import chat_completion

load_dotenv()


def main():
    print("Loading embedding model...", flush=True)
    model = SentenceTransformer("BAAI/bge-small-en-v1.5")
    vector = model.encode("hello world")
    print("Embedding OK, size:", vector.shape)

    answer_model = os.getenv("ANSWER_MODEL")
    judge_model = os.getenv("JUDGE_MODEL")
    if not answer_model or not judge_model:
        raise RuntimeError("Set ANSWER_MODEL and JUDGE_MODEL in .env")
    for label, model_name, prompt in (
        ("Answer", answer_model, "Say hi in five words."),
        ("Judge", judge_model, "Is Paris the capital of France? Answer yes or no."),
    ):
        result = chat_completion(
            [{"role": "user", "content": prompt}], model_name,
            temperature=0, use_cache=False,
        )
        print(f"{label} model OK ({model_name}):", result["text"])
    print("All configured components responded successfully.")


if __name__ == "__main__":
    main()

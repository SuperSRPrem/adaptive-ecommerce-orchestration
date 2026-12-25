"""Alternative catalog retrieval methods; no query relevance labels are used here."""
import numpy as np
from sklearn.decomposition import TruncatedSVD
from sklearn.feature_extraction.text import CountVectorizer
from sklearn.preprocessing import normalize

RETRIEVAL_MODELS = ("tfidf", "bm25", "lsa", "hybrid", "minilm", "hybrid_minilm")
MINILM_MODEL = "sentence-transformers/all-MiniLM-L6-v2"


class BM25Index:
    """Okapi BM25 with positive Robertson-style IDF and length normalization."""

    def __init__(self, documents, k1=1.5, b=0.75):
        self.vectorizer = CountVectorizer(token_pattern=r"(?u)\b\w+\b")
        self.counts = self.vectorizer.fit_transform(documents).tocsc()
        lengths = np.asarray(self.counts.sum(axis=1)).ravel()
        average = lengths.mean() or 1.0
        self.length_norm = k1 * (1 - b + b * lengths / average)
        self.k1 = k1
        df = np.diff(self.counts.indptr)
        self.idf = np.log1p((self.counts.shape[0] - df + 0.5) / (df + 0.5))

    def score(self, query):
        result = np.zeros(self.counts.shape[0], dtype=float)
        for term in self.vectorizer.transform([query]).indices:
            start, end = self.counts.indptr[term:term + 2]
            docs = self.counts.indices[start:end]
            tf = self.counts.data[start:end]
            result[docs] += self.idf[term] * tf * (self.k1 + 1) / (tf + self.length_norm[docs])
        # Fixed monotonic transform bounds the score without normalizing away
        # the strength of a weak match. Same constant for every query.
        return result / (result + 10.0)


class LSAIndex:
    """Catalog-only latent semantic analysis using truncated SVD of TF-IDF."""

    def __init__(self, matrix, vectorizer, dimensions=128):
        self.vectorizer = vectorizer
        n_components = min(dimensions, matrix.shape[0] - 1, matrix.shape[1] - 1)
        if n_components < 1:
            raise ValueError("LSA requires at least two documents and terms.")
        self.svd = TruncatedSVD(n_components=n_components, random_state=42)
        self.embeddings = normalize(self.svd.fit_transform(matrix))

    def score(self, query):
        vector = self.vectorizer.transform([query])
        if not vector.nnz:
            return np.zeros(len(self.embeddings))
        embedding = normalize(self.svd.transform(vector))[0]
        scores = np.clip(self.embeddings @ embedding, 0.0, 1.0)
        scores[scores < 1e-8] = 0
        return scores


class MiniLMIndex:
    """Optional pretrained sentence embeddings with an explicit model dependency."""

    def __init__(self, documents, model_name=MINILM_MODEL, local_files_only=True):
        try:
            from sentence_transformers import SentenceTransformer
        except ImportError as exc:
            raise RuntimeError(
                "MiniLM requires the optional requirements-retrieval.txt dependencies."
            ) from exc
        # Explicitly configured local model or cached public model; never fall back
        # silently to another retrieval method if the weights are unavailable.
        self.model = SentenceTransformer(
            model_name, device="cpu", local_files_only=local_files_only,
            trust_remote_code=False,
        )
        self.embeddings = self.model.encode(
            list(documents), batch_size=32, normalize_embeddings=True,
            convert_to_numpy=True, show_progress_bar=False,
        )

    def score(self, query):
        if not query.strip():
            return np.zeros(len(self.embeddings))
        encoded = self.model.encode(
            [query], normalize_embeddings=True, convert_to_numpy=True,
            show_progress_bar=False,
        )[0]
        return np.clip(self.embeddings @ encoded, 0.0, 1.0)


class RetrievalIndex:
    def __init__(self, documents, matrix, vectorizer, method, *, model_name=MINILM_MODEL,
                 local_files_only=True):
        if method not in RETRIEVAL_MODELS:
            raise ValueError(f"Unknown retrieval model: {method}")
        self.method = method
        self.bm25 = BM25Index(documents) if method in ("bm25", "hybrid", "hybrid_minilm") else None
        self.dense = None
        if method in ("lsa", "hybrid"):
            self.dense = LSAIndex(matrix, vectorizer)
        elif method in ("minilm", "hybrid_minilm"):
            self.dense = MiniLMIndex(documents, model_name, local_files_only)

    def score(self, query):
        if self.method == "bm25":
            return self.bm25.score(query)
        if self.method in ("lsa", "minilm"):
            return self.dense.score(query)
        if self.method in ("hybrid", "hybrid_minilm"):
            # Fixed equal-weight fusion; no tuning on the evaluation queries.
            return 0.5 * self.bm25.score(query) + 0.5 * self.dense.score(query)
        raise ValueError("TF-IDF uses the unchanged original search engine.")

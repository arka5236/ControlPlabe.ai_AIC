from langchain_community.vectorstores import FAISS
from langchain_huggingface import HuggingFaceEmbeddings
from langchain_text_splitters import RecursiveCharacterTextSplitter

embeddings = HuggingFaceEmbeddings(model_name="sentence-transformers/all-MiniLM-L6-v2")

# Seed with baseline enterprise policies
_default_docs = [
    "Refund policy: Customers may request a full refund within 30 days.",
    "Security policy: Never expose SSNs, API keys, or internal credentials."
]
vectorstore = FAISS.from_texts(_default_docs, embedding=embeddings)

def add_documents_to_store(raw_texts: list[str]):
    splitter = RecursiveCharacterTextSplitter(chunk_size=500, chunk_overlap=50)
    chunks = splitter.create_documents(raw_texts)
    vectorstore.add_documents(chunks)

def get_retriever(k: int = 3):
    return vectorstore.as_retriever(search_kwargs={"k": k})
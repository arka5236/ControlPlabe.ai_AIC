import logging

from langchain_core.tools import tool
from langchain_community.tools import DuckDuckGoSearchRun
try: 
    from langchain_mcp_adapters.client import MultiServerMCPClient
except ImportError:
    MultiServiceMPClient = None
from app.rag.vectorstore import get_retriever
from ddgs.exceptions import DDGSException

logger = logging.getLogger(__name__)

@tool
def search_knowledge_base(query: str) -> str:
    """Searches internal company documents and policies to verify facts."""
    docs = get_retriever(k=3).invoke(query)
    return "\n\n".join(d.page_content for d in docs)

ddg_search = DuckDuckGoSearchRun()

def run_web_search(query: str) -> str | None:
    try:
        return ddg_search.invoke(query)
    except DDGSException as exc:
        logger.warning("Live web search failed: %s", exc)
        return None

@tool
def web_search(query: str) -> str:
    """Searches the live web when the internal knowledge base does not contain the answer."""
    results = run_web_search(query)
    if results is None:
        return (
            "Live web search is unavailable due to a DNS or network error. "
            "Do not present external facts as web-verified."
        )
    return results

async def load_all_tools():
    """Loads native RAG/Python tools + external MCP server tools."""
    mcp_client = MultiServerMCPClient({
        "controlplaneai_enterprise": {
            "command": "python",
            "args": ["app/mcp/server.py"],
            "transport": "stdio",
        }
    })
    mcp_tools = await mcp_client.get_tools()
    return [search_knowledge_base,web_search] + mcp_tools

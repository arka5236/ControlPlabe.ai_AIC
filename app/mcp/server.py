import sqlite3
from mcp.server.fastmcp import FastMCP

mcp = FastMCP("ControlPlaneAI-Enterprise-Tools")

@mcp.tool()
def get_recent_feedback_count() -> str:
    """Returns the count of thumbs-up and thumbs-down HITL feedback in chatbot.db."""
    conn = sqlite3.connect("chatbot.db")
    cur = conn.cursor()
    cur.execute("SELECT feedback_value, COUNT(*) FROM human_feedback GROUP BY feedback_value")
    rows = cur.fetchall()
    conn.close()
    return f"Feedback summary: {rows}"

@mcp.tool()
def check_compliance_rule(profile: str) -> str:
    """Returns the strictness policy for a given application context."""
    rules = {
        "customer_facing": "Hard BLOCK on any PII or toxicity.",
        "internal_copilot": "EDIT/Redact PII; allow internal workflow continuity.",
        "regulated_workflow": "ESCALATE ungrounded claims for mandatory human audit."
    }
    return rules.get(profile, "Standard policy applies.")

if __name__ == "__main__":
    mcp.run(transport="stdio")
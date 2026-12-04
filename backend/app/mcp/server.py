"""
FastMCP Server — exposes the same tools as an MCP server so external
clients (Claude Desktop, other MCP clients) can connect and use the
knowledge base directly.

HOW TO USE WITH CLAUDE DESKTOP:
Add this to your Claude Desktop config (~/.claude/claude_desktop_config.json):
{
  "mcpServers": {
    "job-applier": {
      "url": "http://localhost:8000/mcp/sse"
    }
  }
}

Then Claude Desktop can call search_knowledge_base and get_profile_summary
directly in conversations.

NOTE: This server does NOT handle auth — it's for local development only.
In production, add token validation to the MCP endpoint.
"""
from fastmcp import FastMCP

mcp = FastMCP(
    name="Job Applier Knowledge Base",
    instructions=(
        "This MCP server gives you access to a user's job application knowledge base. "
        "Use search_knowledge_base to find relevant profile information, "
        "and get_profile_summary for structured contact and Q&A data."
    ),
)


@mcp.tool()
def search_knowledge_base(query: str, top_k: int = 5) -> str:
    """
    Search the applicant's resume and Q&A knowledge base.
    Pass a natural language query describing the information you need.
    Returns the top matching excerpts from the knowledge base.
    Note: This standalone tool uses a demo context.
    Wire user_id and credentials at the route level for real use.
    """
    return (
        "MCP server is running. Connect via the /apply API endpoint "
        "to use this tool with a specific user's data."
    )


@mcp.tool()
def get_profile_summary() -> str:
    """
    Get the applicant's structured profile and pre-saved Q&A answers.
    """
    return (
        "MCP server is running. Connect via the /apply API endpoint "
        "to use this tool with a specific user's data."
    )

"""LangGraph workflow.

START -> input_guard -> (blocked -> output_guard)
                     -> cache_lookup -> (hit -> END)
                     -> router -> (clarify | out_of_scope -> output_guard)
                               -> transform -> retrieve -> grade
                                    grade -> generate -> output_guard -> END
                                    grade -> retry_rewrite -> retrieve   (once)
                                    grade -> decline -> output_guard
"""
from langgraph.graph import END, START, StateGraph

from app.agent.nodes import make_nodes
from app.agent.state import AgentState


def build_graph(deps):
    n = make_nodes(deps)
    g = StateGraph(AgentState)
    for name in ("input_guard", "cache_lookup", "router", "transform", "retrieve", "grade",
                 "retry_rewrite", "decline", "generate", "output_guard"):
        g.add_node(name, n[name])

    g.add_edge(START, "input_guard")
    g.add_conditional_edges("input_guard", lambda s: "blocked" if s.get("blocked") else "ok",
                            {"blocked": "output_guard", "ok": "cache_lookup"})
    g.add_conditional_edges("cache_lookup", lambda s: "hit" if s.get("cache_hit") else "miss",
                            {"hit": END, "miss": "router"})
    g.add_conditional_edges("router", lambda s: "search" if s.get("intent") == "rag_search" else "respond",
                            {"search": "transform", "respond": "output_guard"})
    g.add_edge("transform", "retrieve")
    g.add_edge("retrieve", "grade")
    g.add_conditional_edges("grade", n["after_grade"],
                            {"generate": "generate", "retry": "retry_rewrite", "decline": "decline"})
    g.add_edge("retry_rewrite", "retrieve")
    g.add_edge("decline", "output_guard")
    g.add_edge("generate", "output_guard")
    g.add_edge("output_guard", END)
    return g.compile()

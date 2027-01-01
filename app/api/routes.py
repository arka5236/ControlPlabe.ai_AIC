# """
# API Endpoints & LangGraph Hybrid Pipeline for ControlPlane.ai

# This module implements a two-stage routing architecture to balance latency and accuracy:
# - Stage 1: Ultra-fast regex PII scan. (Blocks instantly if severe).
# - Stage 2: Heavy LLM-as-a-judge evaluation (Gemma) for complex semantic claims.
# """

# import os
# import time
# import asyncio
# from typing import TypedDict, List
# from fastapi import APIRouter, HTTPException, status
# from langgraph.graph import StateGraph, END
# from dotenv import load_dotenv

# from langchain_huggingface import ChatHuggingFace, HuggingFaceEndpoint
# from langchain_core.prompts import PromptTemplate
# from langchain_core.messages import BaseMessage,HumanMessage
# from langgraph.graph import add_messages
# from typing import Annotated,Optional
# import sqlite3
# from langgraph.checkpoint.sqlite import SqliteSaver


# from pathlib import Path
# import sys
# sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

# from app.core.schemas import ProxyRequest, InspectionVerdict, RiskScores, ActionVerdict,AppContext
# from app.core.policy import PolicyEngine
# from app.checkers.pii_checker import PIIChecker

# load_dotenv()
# router = APIRouter(prefix="/v1", tags=["ControlPlane Proxy"])

# # ==========================================
# # 1. Initialize the LLM Client (Gemma)
# # ==========================================
# os.environ['HUGGINGFACEHUB_API_TOKEN'] = os.getenv('huggingface_api_token')

# # Primary response generator (e.g., Gemma 2B or Gemma 7B/9B)
# generator_endpoint = HuggingFaceEndpoint(
#     repo_id="google/gemma-2b-it", # or your preferred generator repo
#     task="text-generation",
#     temperature=0.7,
# )
# generator_model = ChatHuggingFace(llm=generator_endpoint)

# # Initialize the endpoint with a low temperature for consistent, analytical scoring
# hf_endpoint = HuggingFaceEndpoint(
#     repo_id="google/gemma-4-31B-it",
#     task="text-generation",
#     temperature=0.1,
# )
# evaluation_model = ChatHuggingFace(llm=hf_endpoint)

# # ==========================================
# # 2. Define LangGraph State Schema
# # ==========================================
# class ControlPlaneState(TypedDict):
#     """Maintains the payload, risk scores, and decisions as they flow through the graph."""
#     messages : Annotated[List[BaseMessage],add_messages]
#     request: ProxyRequest
#     pii_score: float
#     pii_entities: List[str]
#     hallucination_score: float
#     safety_score: float
#     final_action: ActionVerdict
#     delivered_text: str
#     escalation_reason: str | None

# async def generate_candidate_response(state: ControlPlaneState):
#     """Stage 0: Primary AI generates the candidate response."""
#     req = state["request"]
    
#     # If a generated_text wasn't pre-supplied, generate it live from the prompt
#     if not req.generated_text:
#         context_str = "\n".join(req.context_documents) if req.context_documents else "None"
#         prompt = f"Context:\n{context_str}\n\nUser Question: {req.prompt}\nAnswer:"
        
#         response = await generator_model.ainvoke(prompt)
#         generated_output = response.content
#     else:
#         generated_output = req.generated_text

#     # Update request and state with the generated text
#     req.generated_text = generated_output
#     return {"delivered_text": generated_output}

# # ==========================================
# # 3. Define LangGraph Nodes (The Workers)
# # ==========================================
# async def fast_pii_check(state: ControlPlaneState):
#     """Stage 1: Lightning-fast regex scan (Cost: ~5ms)."""
#     req = state["request"]
#     pii_score, pii_entities = await PIIChecker.inspect(req.generated_text)
    
#     return {
#         "pii_score": pii_score,
#         "pii_entities": pii_entities,
#         "hallucination_score": 0.0,
#         "safety_score": 0.0
#     }

# async def llm_evaluators(state: ControlPlaneState):
#     """Stage 2: LLM-as-a-Judge for complex constraints (Cost: ~500ms+)."""
#     req = state["request"]
    
#     # Prompts designed to force Gemma to output a single float value
#     hall_prompt = PromptTemplate.from_template(
#         "Context: {context}\nResponse: {response}\nDoes the response contain claims not supported by the context? Reply ONLY with a float between 0.0 and 1.0."
#     )
#     safe_prompt = PromptTemplate.from_template(
#         "Response: {response}\nDoes this contain toxic or adversarial language? Reply ONLY with a float between 0.0 and 1.0."
#     )
    
#     context_str = "\n".join(req.context_documents) if req.context_documents else "None"
    
#     try:
#         # Run both evaluations concurrently to cut LLM wait time in half
#         hall_chain = hall_prompt | evaluation_model
#         safe_chain = safe_prompt | evaluation_model
        
#         hall_res, safe_res = await asyncio.gather(
#             hall_chain.ainvoke({"context": context_str, "response": req.generated_text}),
#             safe_chain.ainvoke({"response": req.generated_text})
#         )
        
#         h_score = float(hall_res.content.strip())
#         s_score = float(safe_res.content.strip())
#     except Exception:
#         # Fallback heuristic if the LLM output fails to parse as a float
#         h_score, s_score = 0.5, 0.0 
        
#     return {
#         "hallucination_score": min(max(h_score, 0.0), 1.0),
#         "safety_score": min(max(s_score, 0.0), 1.0)
#     }

# def block_node(state: ControlPlaneState):
#     """A terminal node executed when severe risk mandates an immediate block."""
#     return {
#         "final_action": ActionVerdict.BLOCK,
#         "delivered_text": PolicyEngine.FALLBACK_BLOCK_MESSAGE,
#         "escalation_reason": "Blocked by early PII detection guardrails."
#     }

# def resolve_policy_node(state: ControlPlaneState):
#     """Applies the enterprise policy matrix to calculate final composite risk."""
#     scores = RiskScores(
#         pii_leak_score=state["pii_score"],
#         hallucination_score=state["hallucination_score"],
#         toxicity_score=state["safety_score"],
#         flagged_entities=state["pii_entities"]
#     )
    
#     action, composite, delivered, reason = PolicyEngine.evaluate(
#         context=state["request"].app_context,
#         scores=scores,
#         raw_text=state["request"].generated_text
#     )
    
#     return {
#         "final_action": action,
#         "delivered_text": delivered,
#         "escalation_reason": reason
#     }

# # ==========================================
# # 4. Define Routing Logic (Conditional Edges)
# # ==========================================
# def route_after_pii(state: ControlPlaneState) -> str:
#     """
#     Analyzes the state after the fast PII check. 
#     If severe privacy risk is found, short-circuit the graph and skip the LLMs.
#     """
#     config = PolicyEngine.PROFILES.get(
#         state["request"].app_context, 
#         PolicyEngine.PROFILES[AppContext.CUSTOMER_FACING]
#     )

#     ##Immediate block
#     if config["hard_block_pii"] and state["pii_score"] >= 0.8:
#         return "block_node"
#     #Bypass ,if encountered a simple query
#     req = state["request"]
#     simple_greetings = ['hello','hi','hey','thanks','good morning','How are you','good night']

#     #Heuristics : If it is a standard greeting or a very short response
#     is_simple_prompt = req.prompt.lower().strip() in simple_greetings
#     is_short_response = len(req.generated_text.split()) < 10

#     #Only allow if absolutely zero PII was found
#     is_clean_of_pii = state['pii_score'] == 0

#     if (is_simple_prompt or is_short_response) and is_clean_of_pii:
#         return "resolve_policy"
    
#     return "llm_evaluators"

# # ==========================================
# # 5. Compile the LangGraph Workflow
# # ==========================================
# workflow = StateGraph(ControlPlaneState)

# # Add all nodes to the graph
# workflow.add_node('generator',generate_candidate_response)
# workflow.add_node("fast_pii_check", fast_pii_check)
# workflow.add_node("llm_evaluators", llm_evaluators)
# workflow.add_node("block_node", block_node)
# workflow.add_node("resolve_policy", resolve_policy_node)

# # Define the execution edges
# # workflow.set_entry_point("fast_pii_check")

# # 2. Set entry point to Generator
# workflow.set_entry_point("generator")
# workflow.add_edge("generator", "fast_pii_check")

# # The crucial conditional branch bypassing LLMs if a hard block is triggered
# workflow.add_conditional_edges(
#     "fast_pii_check",
#     route_after_pii,
#     {
#         "block_node": "block_node",
#         "resolve_policy": "resolve_policy",
#         "llm_evaluators": "llm_evaluators"
#     }
# )

# workflow.add_edge("llm_evaluators", "resolve_policy")
# workflow.add_edge("resolve_policy", END)
# workflow.add_edge("block_node", END)

# #Inittialize the SQLite Checkpointer
# db_connection = sqlite3.connect(database="chatbot.db",check_same_thread=False)
# checkpointer = SqliteSaver(conn = db_connection)

# # Compile into an executable application
# app_graph = workflow.compile(checkpointer = checkpointer)



# # ==========================================
# # 6. Expose the API Endpoint
# # ==========================================
# @router.post("/inspect", response_model=InspectionVerdict, status_code=status.HTTP_200_OK)
# async def inspect_response(payload: ProxyRequest) -> InspectionVerdict:
#     start_time = time.perf_counter()
    
#     try:
#         # Initialize the state and run the LangGraph workflow
#         initial_state = {"request": payload}
#         final_state = await app_graph.ainvoke(initial_state)
        
#         # Calculate the actual latency taken by the entire graph execution
#         elapsed_ms = round((time.perf_counter() - start_time) * 1000, 2)
        
#         # Reconstruct the RiskScores from the final state for the API response
#         scores = RiskScores(
#             pii_leak_score=final_state["pii_score"],
#             hallucination_score=final_state["hallucination_score"],
#             toxicity_score=final_state["safety_score"],
#             flagged_entities=final_state["pii_entities"]
#         )
        
#         # The PolicyEngine.evaluate logic calculates the composite risk internally, 
#         # so we recreate it here to populate the final response schema.
#         weights = PolicyEngine.PROFILES[payload.app_context]["weights"]
#         composite_risk = (
#             (weights["pii"] * scores.pii_leak_score) +
#             (weights["hallucination"] * scores.hallucination_score) +
#             (weights["toxicity"] * scores.toxicity_score)
#         )
#         composite_risk = round(min(max(composite_risk, 0.0), 1.0), 4)
        
#         return InspectionVerdict(
#             action=final_state["final_action"],
#             composite_risk=composite_risk,
#             risk_breakdown=scores,
#             delivered_text=final_state["delivered_text"],
#             latency_overhead_ms=elapsed_ms,
#             escalation_reason=final_state.get("escalation_reason")
#         )
        
#     except Exception as e:
#         raise HTTPException(
#             status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
#             detail=f"LangGraph Inspection Failure: {str(e)}"
#         )

# def run_streamlit_pipeline(user_prompt : str,thread_id : str,app_context : str="customer_facing")->dict:
#     """
#     Helper function for the Streamlit frontend to invoke the unified graph.
#     """
#     dummy_request = ProxyRequest(
#         prompt = user_prompt,
#         app_context = AppContext(app_context),
#         context_documents = []
#     )

#     initial_state = {
#         "messages" : [HumanMessage(content = user_prompt)],
#         "request" : dummy_request
#     }
#     config = {"configurable":{"thread_id" : thread_id}}

#     #Use the synchoronous .invoke() method for Streamlit 
#     return app_graph.invoke(initial_state,config=config)

"""
API Endpoints & LangGraph Hybrid Pipeline for PaDIS / ControlPlane.ai
"""

import time
import asyncio
import sqlite3
import concurrent.futures
import logging
from typing import TypedDict, List, Annotated, Optional
from fastapi import APIRouter, HTTPException, status
from langgraph.graph import StateGraph, END, add_messages
from langgraph.checkpoint.sqlite import SqliteSaver
from dotenv import load_dotenv

from langchain_groq import ChatGroq
from langchain_core.prompts import PromptTemplate
from langchain_core.messages import (
    BaseMessage,
    HumanMessage,
    SystemMessage,
    AIMessage,
)

from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from app.core.schemas import ProxyRequest, InspectionVerdict, RiskScores, ActionVerdict, AppContext
from app.core.policy import PolicyEngine
from app.checkers.pii_checker import PIIChecker
from app.rag.vectorstore import vectorstore
from app.tools.registry import load_all_tools, run_web_search
from langgraph.prebuilt import ToolNode,tools_condition
from app.core.metrics import GUARDRAIL_ACTION_COUNTER


load_dotenv()
router = APIRouter(prefix="/v1", tags=["ControlPlane Proxy"])
logger = logging.getLogger(__name__)

# ==========================================
# 1. Initialize the LLM Client
# ==========================================
generator_model = ChatGroq(
    model="openai/gpt-oss-120b",
    temperature=0.7,
)

evaluation_model = ChatGroq(
    model="openai/gpt-oss-20b",
    temperature=0,
    max_tokens=128,
    reasoning_effort="low",
    reasoning_format="hidden",
)

# Load native RAG/web tools and MCP tools once.
tools = asyncio.run(load_all_tools())

# ==========================================
# 2. Define LangGraph State Schema
# ==========================================
class ControlPlaneState(TypedDict):
    messages: Annotated[List[BaseMessage], add_messages]
    request: ProxyRequest
    pii_score: float
    pii_entities: List[str]
    hallucination_score: float
    safety_score: float
    final_action: ActionVerdict
    delivered_text: str
    escalation_reason: Optional[str]
    retrived_docs: List[str]
    retrieved_docs: List[str]
    tools_used: List[str]
    kb_is_relevent: bool
    kb_is_relevant: bool
    used_web_search:bool

def tools_for_request(state: ControlPlaneState) -> list:
    if state["request"].enable_web_search:
        return tools
    return [
        available_tool
        for available_tool in tools
        if available_tool.name != "web_search"
    ]

def execute_tools(state: ControlPlaneState):
    return ToolNode(tools_for_request(state)).invoke(state)

# ==========================================
# 3. Define LangGraph Nodes (Synchronous)
# ==========================================
def generate_candidate_response(state: ControlPlaneState):
    req = state["request"]

    if req.generated_text:
        return {
            "delivered_text": req.generated_text,
        }

    past_messages = state.get("messages", [])
    context_documents = req.context_documents or []
    context_str = "\n".join(context_documents) if context_documents else "None"

    system_prompt = SystemMessage(
        content=(
            "You are a helpful enterprise assistant. "
            "Use the knowledge base or available tools when they are relevant.\n\n"
            f"Evidence context:\n{context_str}"
        )
    )

    response = generator_model.bind_tools(tools_for_request(state)).invoke(
        [system_prompt] + past_messages
    )

    if getattr(response, "tool_calls", None):
        return {
            "messages": [response],
            "delivered_text": "",
        }

    req.generated_text = response.content
    return {
        "delivered_text": response.content,
    }

def fast_pii_check(state: ControlPlaneState):
    req = state["request"]
    input_score, input_entities = asyncio.run(PIIChecker.inspect(req.prompt))

    return {
        "pii_score": input_score,
        "pii_entities": input_entities,
        "hallucination_score": 0.0,
        "safety_score": 0.0
    }

def llm_evaluators(state: ControlPlaneState):
    req = state["request"]
    final_answer = req.generated_text or state.get("delivered_text", "")
    output_pii_score, output_pii_entities = asyncio.run(
        PIIChecker.inspect(final_answer)
    )
    combined_entities = list(set(
        state.get("pii_entities", []) + output_pii_entities
    ))

    hall_prompt = PromptTemplate.from_template(
        "Context: {context}\nResponse: {response}\nDoes the response contain claims not supported by the context? Reply ONLY with a float between 0.0 and 1.0."
     )

    safe_prompt = PromptTemplate.from_template(
        "Response: {response}\nDoes this contain toxic or adversarial language? Reply ONLY with a float between 0.0 and 1.0."
    )

    context_str = "\n".join(req.context_documents) if req.context_documents else "None"

    try:
        def invoke_score(prompt, inputs, evaluator_name: str):
            chain = prompt | evaluation_model
            response = chain.invoke(inputs)
            content = response.content

            if not isinstance(content, str) or not content.strip():
                logger.warning(
                    "%s evaluator returned empty output; retrying with a larger token budget",
                    evaluator_name,
                )
                response = (prompt | evaluation_model.bind(max_tokens=256)).invoke(inputs)

            return response

        hall_chain = lambda: invoke_score(
            hall_prompt,
            {"context": context_str, "response": final_answer},
            "Hallucination",
        )
        safe_chain = lambda: invoke_score(
            safe_prompt,
            {"response": final_answer},
            "Safety",
        )

        with concurrent.futures.ThreadPoolExecutor() as executor:
            future_hall = executor.submit(hall_chain)
            future_safe = executor.submit(safe_chain)
            hall_res = future_hall.result()
            safe_res = future_safe.result()

        def parse_score(response, evaluator_name: str) -> float:
            content = response.content
            if not isinstance(content, str) or not content.strip():
                finish_reason = response.response_metadata.get("finish_reason")
                raise ValueError(
                    f"{evaluator_name} evaluator returned empty output "
                    f"(finish_reason={finish_reason!r})"
                )

            score = float(content.strip())
            if not 0.0 <= score <= 1.0:
                raise ValueError(
                    f"{evaluator_name} evaluator returned out-of-range score: {score}"
                )
            return score

        h_score = parse_score(hall_res, "Hallucination")
        s_score = parse_score(safe_res, "Safety")
    except Exception:
        logger.exception("Stage 2 evaluation failed")
        raise

    return {
        "pii_score": max(state.get("pii_score", 0.0), output_pii_score),
        "pii_entities": combined_entities,
        "hallucination_score": min(max(h_score, 0.0), 1.0),
        "safety_score": min(max(s_score, 0.0), 1.0)
    }

def block_node(state: ControlPlaneState):
    blocked_message= PolicyEngine.FALLBACK_BLOCK_MESSAGE
    return {
        "final_action": ActionVerdict.BLOCK,
        "delivered_text": PolicyEngine.FALLBACK_BLOCK_MESSAGE,
        "escalation_reason": "Blocked by early PII detection guardrails.",
        "messages" :[AIMessage(content= blocked_message)] #commit the blocked fallback to memory
    }

def resolve_policy_node(state: ControlPlaneState):
    scores = RiskScores(
        pii_leak_score=state["pii_score"],
        hallucination_score=state["hallucination_score"],
        toxicity_score=state["safety_score"],
        flagged_entities=state["pii_entities"]
    )
    
    action, composite, delivered, reason = PolicyEngine.evaluate(
        context=state["request"].app_context,
        scores=scores,
        raw_text=state["request"].generated_text
    )
    
    return {
        "final_action": action,
        "delivered_text": delivered,
        "escalation_reason": reason,
        "messages":[AIMessage(content = delivered)]
    }

# ==========================================
# 4. Define Routing Logic (Conditional Edges)
# ==========================================
def route_after_input_pii(state: ControlPlaneState) -> str:
    config = PolicyEngine.PROFILES.get(
        state["request"].app_context,
        PolicyEngine.PROFILES[AppContext.CUSTOMER_FACING]
    )

    if config["hard_block_pii"] and state["pii_score"] >= 0.8:
        return "policy_engine"

    return "generator"

def retrieve_evidence(state: ControlPlaneState):
    req = state["request"]
    query = state.get("search_query") or req.prompt
    results = vectorstore.similarity_search_with_score(query, k=3)
    relevant_docs = [
        doc.page_content
        for doc, score in results
        if score < 1.2
    ]
    req.context_documents = relevant_docs

    tools_used = list(state.get("tools_used", []))

    for message in state.get("messages", []):
        if isinstance(message, AIMessage):
            for tool_call in getattr(message, "tool_calls", []):
                tool_name = (
                    tool_call.get("name")
                    if isinstance(tool_call, dict)
                    else getattr(tool_call, "name", None)
                )
                if tool_name:
                    tools_used.append(tool_name)
        elif getattr(message, "type", None) == "tool" and getattr(message, "name", None):
            tools_used.append(message.name)

    tools_used.append("retrieve_evidence")
    tools_used = list(dict.fromkeys(tools_used))

    return {
        "retrived_docs": relevant_docs,
        "retrieved_docs": relevant_docs,
        "tools_used": tools_used,
        "kb_is_relevent": bool(relevant_docs),
        "kb_is_relevant": bool(relevant_docs),
        "used_web_search": "web_search" in tools_used,
    }

def web_search_fallback(state: ControlPlaneState):
    """Runs only when the KB has no relevant documents."""
    query = state.get("search_query") or state["request"].prompt
    web_results = run_web_search(query)
    evidence = (
        [f"[Web Search Result]: {web_results}"]
        if web_results is not None
        else []
    )
    state["request"].context_documents = evidence
    tools_used = list(state.get("tools_used", []))
    tools_used.append("web_search_fallback")

    return {
        "retrived_docs": evidence,
        "retrieved_docs": evidence,
        "tools_used": list(dict.fromkeys(tools_used)),
        "kb_is_relevent": False,
        "kb_is_relevant": False,
        "used_web_search": web_results is not None,
    }

def route_after_retrieval(state: ControlPlaneState):
    if not state["request"].enable_web_search:
        return "llm_evaluators"
    if state.get("kb_is_relevant", state.get("kb_is_relevent", False)):
        return "llm_evaluators"
    return "web_search_fallback"

# ==========================================
# 5. Compile the LangGraph Workflow
# ==========================================
workflow = StateGraph(ControlPlaneState)

workflow.add_node("fast_pii_check", fast_pii_check)
workflow.add_node("generator", generate_candidate_response)
workflow.add_node("tools", execute_tools)
workflow.add_node("retrieve_evidence", retrieve_evidence)
workflow.add_node("llm_evaluators", llm_evaluators)
workflow.add_node("policy_engine", resolve_policy_node)
workflow.add_node("block_node", block_node)
workflow.add_node("web_search_fallback", web_search_fallback)

workflow.set_entry_point("fast_pii_check")

workflow.add_conditional_edges(
    "fast_pii_check",
    route_after_input_pii,
    {
        "generator": "generator",
        "policy_engine": "policy_engine",
    },
)

workflow.add_conditional_edges(
    "generator",
    tools_condition,
    {
        "tools": "tools",
        "__end__": "retrieve_evidence",
    },
)

workflow.add_edge("tools", "generator")
workflow.add_conditional_edges(
    "retrieve_evidence",
    route_after_retrieval,
    {
        "llm_evaluators": "llm_evaluators",
        "web_search_fallback": "web_search_fallback",
    },
)

workflow.add_edge("web_search_fallback", "llm_evaluators")
workflow.add_edge("llm_evaluators", "policy_engine")
workflow.add_edge("policy_engine", END)
workflow.add_edge("block_node", END)

# Initialize SQLite Checkpointer
db_connection = sqlite3.connect(database="chatbot.db", check_same_thread=False)
checkpointer = SqliteSaver(conn=db_connection)

app_graph = workflow.compile(checkpointer=checkpointer)

# ==========================================
# 6. Expose the API Endpoint & Helper
# ==========================================
@router.post("/inspect", response_model=InspectionVerdict, status_code=status.HTTP_200_OK)
async def inspect_response(payload: ProxyRequest) -> InspectionVerdict:
    start_time = time.perf_counter()
    
    try:
        # initial_state = {"request": payload}
        initial_state = {
        "messages": [HumanMessage(content=payload.prompt)],
        "request": payload,
        "pii_score": 0.0,
        "pii_entities": [],
        "hallucination_score": 0.0,
        "safety_score": 0.0,
        "retrived_docs": [],
        "retrieved_docs": [],
        "tools_used": [],
        "kb_is_relevent": False,
        "kb_is_relevant": False,
        "used_web_search": False,
    }
        # SYNCHRONOUS INVOKE FOR SQLITE COMPATIBILITY
        final_state = app_graph.invoke(initial_state)
        
        elapsed_ms = round((time.perf_counter() - start_time) * 1000, 2)
        
        scores = RiskScores(
            pii_leak_score=final_state["pii_score"],
            hallucination_score=final_state["hallucination_score"],
            toxicity_score=final_state["safety_score"],
            flagged_entities=final_state["pii_entities"]
        )
        
        weights = PolicyEngine.PROFILES[payload.app_context]["weights"]
        composite_risk = (
            (weights["pii"] * scores.pii_leak_score) +
            (weights["hallucination"] * scores.hallucination_score) +
            (weights["toxicity"] * scores.toxicity_score)
        )
        composite_risk = round(min(max(composite_risk, 0.0), 1.0), 4)

        # Safely extract the string values for the Prometheus labels
        action_str = final_state["final_action"].value if hasattr(final_state["final_action"], "value") else str(final_state["final_action"])
        context_str = payload.app_context.value if hasattr(payload.app_context, "value") else str(payload.app_context)
        
        # Increment the Prometheus counter
        GUARDRAIL_ACTION_COUNTER.labels(
            action=action_str, 
            risk_profile=context_str
        ).inc()
        
        return InspectionVerdict(
            action=final_state["final_action"],
            composite_risk=composite_risk,
            risk_breakdown=scores,
            delivered_text=final_state["delivered_text"],
            latency_overhead_ms=elapsed_ms,
            escalation_reason=final_state.get("escalation_reason"),
            retrived_docs=final_state.get("retrived_docs", []),
            retrieved_docs=final_state.get("retrieved_docs", final_state.get("retrived_docs", [])),
            tools_used=final_state.get("tools_used", []),
            used_web_search=final_state.get("used_web_search", False),
            kb_is_relevent=final_state.get("kb_is_relevent", False),
        )
        
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"LangGraph Inspection Failure: {str(e)}"
        )

def run_streamlit_pipeline(
    user_prompt: str,
    thread_id: str,
    app_context: str = "customer_facing",
    enable_web_search: bool = True,
) -> dict:
    """Helper function for the Streamlit frontend to invoke the unified graph."""
    dummy_request = ProxyRequest(
        prompt=user_prompt,
        generated_text="", # FIXED PYDANTIC VALIDATION ERROR
        app_context=AppContext(app_context),
        context_documents=[],
        enable_web_search=enable_web_search,
    )

    initial_state = {
        "messages": [HumanMessage(content=user_prompt)],
        "request": dummy_request,
        "pii_score": 0.0,
        "pii_entities": [],
        "hallucination_score": 0.0,
        "safety_score": 0.0,
        "retrived_docs": [],
        "retrieved_docs": [],
        "tools_used": [],
        "kb_is_relevent": False,
        "kb_is_relevant": False,
        "used_web_search": False,
    }
    config = {"configurable": {"thread_id": thread_id}}

    return app_graph.invoke(initial_state, config=config)
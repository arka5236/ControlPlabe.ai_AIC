# import time
# import uuid
# import streamlit as st
# from langchain_core.messages import HumanMessage, AIMessage

# # Adjust this import path based on your exact folder structure
# from app.api.routes import app_graph, checkpointer
# from app.core.schemas import ProxyRequest, AppContext

# # ==========================================
# # Utility Functions
# # ==========================================
# def generate_thread_id(): 
#     return str(uuid.uuid4())[:8] # Shortened for cleaner UI

# def reset_chat():
#     new_id = generate_thread_id()
#     st.session_state['thread_id'] = new_id
#     add_thread(new_id)
#     st.session_state['message_history'] = []
#     st.session_state['latest_telemetry'] = None

# def add_thread(thread_id):
#     if thread_id not in st.session_state['chat_threads']:
#         st.session_state['chat_threads'].append(thread_id)

# def retrieve_all_threads():
#     """Fetches unique persisted conversation IDs from the SQLite checkpointer."""
#     threads = set()
#     for checkpoint in checkpointer.list(None):
#         t_id = checkpoint.config.get("configurable", {}).get("thread_id")
#         if t_id:
#             threads.add(t_id)
#     return sorted(list(threads))

# def load_conversation(thread_id):
#     state = app_graph.get_state(config={'configurable': {'thread_id': thread_id}})
#     values = getattr(state, 'values', {}) or {}
#     return values.get('messages', [])

# # ==========================================
# # Session Setup
# # ==========================================
# st.set_page_config(page_title="PaDIS Guardrail", layout="wide")

# if 'message_history' not in st.session_state:
#     st.session_state['message_history'] = []

# if 'thread_id' not in st.session_state:
#     st.session_state['thread_id'] = generate_thread_id()

# if 'chat_threads' not in st.session_state:
#     st.session_state['chat_threads'] = retrieve_all_threads()
#     if not st.session_state['chat_threads']:
#         st.session_state['chat_threads'].append(st.session_state['thread_id'])

# if 'latest_telemetry' not in st.session_state:
#     st.session_state['latest_telemetry'] = None

# add_thread(st.session_state['thread_id'])

# # ==========================================
# # Sidebar UI
# # ==========================================
# st.sidebar.title('🛡️ PaDIS ControlPlane')

# # Problem Statement Req: Context-Aware Routing Profiles
# app_context = st.sidebar.selectbox(
#     "Risk Profile",
#     options=["customer_facing", "internal_copilot", "regulated_workflow"],
#     format_func=lambda x: x.replace("_", " ").title()
# )
# st.session_state['app_context'] = app_context

# st.sidebar.divider()

# if st.sidebar.button('➕ New Chat', use_container_width=True):
#     reset_chat()
#     st.rerun()

# st.sidebar.header('My Conversations')

# # Display persisted SQLite threads
# for t_id in st.session_state['chat_threads']:
#     # Fixed typo from original code ('tnread_id' -> 'thread_id')
#     if st.sidebar.button(f"💬 Thread {t_id}", use_container_width=True):
#         st.session_state['thread_id'] = t_id
#         messages = load_conversation(t_id)

#         temp_messages = []
#         for message in messages:
#             role = 'user' if isinstance(message, HumanMessage) else 'assistant'
#             temp_messages.append({'role': role, 'content': message.content})

#         st.session_state['message_history'] = temp_messages
#         st.session_state['latest_telemetry'] = None
#         st.rerun()

# # ==========================================
# # Main UI & Telemetry Dashboard
# # ==========================================
# st.subheader(f"Active Session: `{st.session_state['thread_id']}`")

# # Render Guardrail Telemetry (Problem Statement: Audit & Governance)
# if st.session_state['latest_telemetry']:
#     t = st.session_state['latest_telemetry']
#     c1, c2, c3, c4 = st.columns(4)
#     c1.metric("Action Verdict", t["action"], delta="Secured" if t["action"] in ["ALLOW", "EDIT"] else "Interrupted", delta_color="normal")
#     c2.metric("Composite Risk (R)", f"{t['composite_risk']:.2f}")
#     c3.metric("PII Score", f"{t['pii_score']:.2f}")
#     c4.metric("Latency", f"{t['latency_ms']:.1f} ms")
    
#     if t.get("reason"):
#         st.warning(f"**Policy Trigger:** {t['reason']}")
#     st.divider()

# # Load the conversation history
# for m in st.session_state['message_history']:
#     with st.chat_message(m['role']):
#         st.markdown(m['content'])

# # ==========================================
# # Chat Input & Graph Execution
# # ==========================================
# user_input = st.chat_input('Type your prompt here...')

# if user_input:
#     # 1. Add and display user message
#     st.session_state['message_history'].append({'role': 'user', 'content': user_input})
#     with st.chat_message('user'):
#         st.markdown(user_input)

#     # 2. Prepare LangGraph State Payload (Aligning with routes.py schema)
#     config = {'configurable': {'thread_id': st.session_state['thread_id']}}
    
#     dummy_request = ProxyRequest(
#         prompt=user_input,
#         generated_text="",
#         app_context=AppContext(st.session_state['app_context']),
#         context_documents=[]
#     )
    
#     initial_state = {
#         "messages": [HumanMessage(content=user_input)],
#         "request": dummy_request
#     }

#     # 3. Execute Graph & Track Latency
#     start_time = time.perf_counter()
#     with st.spinner("Inspecting via ControlPlane..."):
#         final_state = app_graph.invoke(initial_state, config=config)
#     latency_ms = (time.perf_counter() - start_time) * 1000

#     # 4. Extract Results
#     delivered_text = final_state.get("delivered_text", "Error processing response.")
    
#     st.session_state['latest_telemetry'] = {
#         "action": final_state.get("final_action", "ALLOW").value if hasattr(final_state.get("final_action"), "value") else final_state.get("final_action"),
#         "composite_risk": 0.0, # Replace with actual composite calculation if exposed in state
#         "pii_score": final_state.get("pii_score", 0.0),
#         "latency_ms": latency_ms,
#         "reason": final_state.get("escalation_reason")
#     }

#     # 5. Stream the Output (Improvised for standard string outputs)
#     with st.chat_message('assistant'):
#         def stream_generator(text):
#             for word in text.split(" "):
#                 yield word + " "
#                 time.sleep(0.03)
                
#         ai_message = st.write_stream(stream_generator(delivered_text))
#         st.session_state['message_history'].append({'role': 'assistant', 'content': ai_message})
        
#     st.rerun()

# import os
# import sys
# from pathlib import Path
# sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
import os 
import time
import uuid
import streamlit as st
from langchain_core.messages import HumanMessage, AIMessage

for key in ("HUGGINGFACEHUB_API_TOKEN", "HF_TOKEN"):
    if key in st.secrets and not os.environ.get(key):
        os.environ[key] = str(st.secrets[key])

# MUST be the very first Streamlit command
st.set_page_config(page_title="ControlPanel.ai", page_icon="🛡️", layout="wide")

# Adjust this import path based on your exact folder structure
from app.api.routes import app_graph, checkpointer, run_streamlit_pipeline
from app.core.policy import PolicyEngine
from app.core.schemas import AppContext
from app.api.feedback import save_feedback_sync
from app.rag.vectorstore import add_documents_to_store

# ==========================================
# Utility Functions
# ==========================================
def generate_thread_id(): 
    return str(uuid.uuid4())[:8] # Shortened for cleaner UI

def reset_chat():
    new_id = generate_thread_id()
    st.session_state['thread_id'] = new_id
    add_thread(new_id)
    st.session_state['message_history'] = []
    st.session_state['latest_telemetry'] = None

def add_thread(thread_id):
    if thread_id not in st.session_state['chat_threads']:
        st.session_state['chat_threads'].append(thread_id)

def retrieve_all_threads():
    """Fetches unique persisted conversation IDs from the SQLite checkpointer."""
    threads = set()
    for checkpoint in checkpointer.list(None):
        t_id = checkpoint.config.get("configurable", {}).get("thread_id")
        if t_id:
            threads.add(t_id)
    return sorted(list(threads))

def load_conversation(thread_id):
    state = app_graph.get_state(config={'configurable': {'thread_id': thread_id}})
    values = getattr(state, 'values', {}) or {}
    return values.get('messages', [])

def to_chat_history(messages):
    history = []
    pending_assistant = None

    for message in messages:
        if isinstance(message, HumanMessage):
            if pending_assistant is not None:
                history.append({'role': 'assistant', 'content': pending_assistant})
                pending_assistant = None
            history.append({'role': 'user', 'content': message.content})
        elif (
            isinstance(message, AIMessage)
            and not getattr(message, 'tool_calls', None)
            and message.content
        ):
            pending_assistant = message.content

    if pending_assistant is not None:
        history.append({'role': 'assistant', 'content': pending_assistant})

    return history



# ==========================================
# Session Setup
# ==========================================
if 'message_history' not in st.session_state:
    st.session_state['message_history'] = []

if 'thread_id' not in st.session_state:
    st.session_state['thread_id'] = generate_thread_id()

if 'chat_threads' not in st.session_state:
    st.session_state['chat_threads'] = retrieve_all_threads()
    if not st.session_state['chat_threads']:
        st.session_state['chat_threads'].append(st.session_state['thread_id'])

#Autoload history on refresh of defaulting to empty
if 'message_histtory' not in st.session_state or not st.session_state['message_history']:
    raw_msgs = load_conversation(st.session_state['thread_id'])
    st.session_state['message_history'] = to_chat_history(raw_msgs)

if 'latest_telemetry' not in st.session_state:
    st.session_state['latest_telemetry'] = None

add_thread(st.session_state['thread_id'])

# ==========================================
# Sidebar UI
# ==========================================
st.sidebar.title('🛡️ ControlPlane.ai')

# Problem Statement Req: Context-Aware Routing Profiles
app_context_selection = st.sidebar.selectbox(
    "Risk Profile",
    options=["customer_facing", "internal_copilot", "regulated_workflow"],
    format_func=lambda x: x.replace("_", " ").title()
)
st.session_state['app_context'] = app_context_selection
enable_web_search = st.sidebar.toggle(
    "Enable Web Search Fallback",
    value=True,
)

st.sidebar.divider()

uploaded_policy_doc = st.sidebar.file_uploader(
    "Upload Policy Docs (TXT/MD)",
    type=["txt", "md"],
)

if uploaded_policy_doc is not None:
    if 'uploaded_policy_docs' not in st.session_state:
        st.session_state['uploaded_policy_docs'] = {}

    document_id = f"{uploaded_policy_doc.name}:{uploaded_policy_doc.size}"

    if document_id not in st.session_state['uploaded_policy_docs']:
        try:
            document_text = uploaded_policy_doc.getvalue().decode("utf-8-sig")
        except UnicodeDecodeError:
            st.sidebar.error("The uploaded document must use UTF-8 text encoding.")
        else:
            if document_text.strip():
                add_documents_to_store([document_text])
                st.session_state['uploaded_policy_docs'][document_id] = True
                st.sidebar.success(
                    f"Added {uploaded_policy_doc.name} to live RAG evidence."
                )
            else:
                st.sidebar.warning("The uploaded document is empty.")

st.sidebar.divider()

if st.sidebar.button('➕ New Chat', use_container_width=True, type="primary"):
    reset_chat()
    st.rerun()

st.sidebar.header('My Conversations')

# Display persisted SQLite threads
for t_id in st.session_state['chat_threads']:
    is_active = " (Active)" if t_id == st.session_state['thread_id'] else ""
    if st.sidebar.button(f"💬 Thread {t_id}{is_active}", use_container_width=True):
        st.session_state['thread_id'] = t_id
        messages = load_conversation(t_id)
        st.session_state['message_history'] = to_chat_history(messages)
        st.session_state['latest_telemetry'] = None
        st.rerun()

# ==========================================
# Main UI & Telemetry Dashboard
# ==========================================
st.subheader(f"Active Session: `{st.session_state['thread_id']}`")

# Render Guardrail Telemetry (Problem Statement: Audit & Governance)
if st.session_state['latest_telemetry']:
    t = st.session_state['latest_telemetry']
    c1, c2, c3, c4, c5, c6 = st.columns(6)
    c1.metric("Action Verdict", t["action"], delta="Secured" if t["action"] in ["ALLOW", "EDIT"] else "Interrupted", delta_color="normal")
    c2.metric("Composite Risk (R)", f"{t['composite_risk']:.2f}")
    c3.metric("PII Score", f"{t['pii_score']:.2f}")
    c4.metric("Latency", f"{t['latency_ms']:.1f} ms")
    c5.metric("Tools Used", len(t["tools_used"]))
    c6.metric("Retrieved Docs", len(t["retrieved_docs"]))

    if t["tools_used"]:
        st.caption("MCP/Tool calls: " + ", ".join(t["tools_used"]))
    if t.get("used_web_search"):
        st.info("🌐 KB had no relevant match — verified using Live Web Search.")
    
    if t.get("reason"):
        st.warning(f"**Policy Trigger:** {t['reason']}")
    st.divider()

# Load the conversation history
for m in st.session_state['message_history']:
    with st.chat_message(m['role']):
        st.markdown(m['content'])

# ==========================================
# Chat Input & Graph Execution
# ==========================================
user_input = st.chat_input('Type your prompt here...')

if user_input:
    # 1. Add and display user message
    st.session_state['message_history'].append({'role': 'user', 'content': user_input})
    with st.chat_message('user'):
        st.markdown(user_input)

    # 2. Execute Graph & Track Latency using the routes.py helper
    start_time = time.perf_counter()
    with st.spinner("Inspecting via PaDIS ControlPlane..."):
        final_state = run_streamlit_pipeline(
            user_prompt=user_input,
            thread_id=st.session_state['thread_id'],
            app_context=st.session_state['app_context'],
            enable_web_search=enable_web_search,
        )
    latency_ms = (time.perf_counter() - start_time) * 1000

    # 3. Calculate Composite Risk for Telemetry Display
    weights = PolicyEngine.PROFILES[AppContext(st.session_state['app_context'])]["weights"]
    raw_composite = (
        (weights["pii"] * final_state.get("pii_score", 0.0)) +
        (weights["hallucination"] * final_state.get("hallucination_score", 0.0)) +
        (weights["toxicity"] * final_state.get("safety_score", 0.0))
    )
    composite_risk = round(min(max(raw_composite, 0.0), 1.0), 4)

    # 4. Extract Results
    delivered_text = final_state.get("delivered_text", "Error processing response.")
    
    # Safely extract the final action enum value if it exists
    action_val = final_state.get("final_action", "ALLOW")
    if hasattr(action_val, "value"):
        action_val = action_val.value

    st.session_state['latest_telemetry'] = {
        "action": action_val,
        "composite_risk": composite_risk,
        "pii_score": final_state.get("pii_score", 0.0),
        "latency_ms": latency_ms,
        "reason": final_state.get("escalation_reason"),
        "tools_used": final_state.get("tools_used", []),
        "retrieved_docs": (
            final_state.get("retrieved_docs")
            or final_state.get("retrived_docs", [])
        ),
        "used_web_search": final_state.get("used_web_search", False),
    }

    # Stream the audited response.
    with st.chat_message('assistant'):
        def stream_generator(text):
            for word in text.split(" "):
                yield word + " "
                time.sleep(0.03)

        ai_message = st.write_stream(stream_generator(delivered_text))
        st.session_state['message_history'].append({
            'role': 'assistant',
            'content': ai_message,
        })
        
    st.rerun()

#Human in the loop Feedback UI
if(len(st.session_state['message_history'])>0 and st.session_state['message_history'][-1]['role'] == 'assistant'):
    st.caption("Help us improve the Guardrail:")

    #Render thumbs up/down buttons
    feedback_val = st.feedback("thumbs",key = f"fb_{len(st.session_state['message_history'])}")

    if feedback_val is not None:
        db_val = 1 if feedback_val ==1 else -1
        save_feedback_sync(st.session_state['thread_id'], db_val)
        st.toast("✅ Feedback successfully logged for audit review!", icon="🔒")

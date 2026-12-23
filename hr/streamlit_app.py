"""사내 규정 안내 챗봇 화면. 서버(app.py)에 HTTP 로만 묻고 DB 나 모델에는 직접 닿지 않는다."""
import os
import re
import secrets
import uuid

import requests
import streamlit as st

COVERAGE = {
    "안내": ("blue", ":material/info:"),
    "가능": ("green", ":material/check_circle:"),
    "조건부": ("orange", ":material/rule:"),
    "불가": ("red", ":material/cancel:"),
}
KINDS = ("답변", "금액·한도", "신청 방법·기한", "제한·예외")
EXAMPLES = [
    "만 3년 근무했는데 연차가 며칠인가요?",
    "부산으로 1박 출장 가면 숙박비는 얼마까지 되나요?",
    "재택근무는 일주일에 며칠까지 할 수 있나요?",
    "법인카드를 잃어버렸어요. 어떻게 해야 하나요?",
]
DISCLAIMER = "예시나무 주식회사는 실제로 없는 회사이고, 규정도 시연용 예시입니다. 노동관계 법령에 맞는지 검토하지 않았고 법률 자문이 아닙니다."


def setting(name: str) -> str:
    """배포에서는 Streamlit secrets, PC 에서는 환경변수를 쓴다."""
    if value := os.getenv(name):
        return value
    try:
        return st.secrets[name]
    except (KeyError, FileNotFoundError):
        st.error(f"{name} 설정이 없습니다.")
        st.stop()


def call(method: str, path: str, **kwargs) -> dict | None:
    """서버를 부르고 실패하면 이유를 보여준 뒤 None 을 돌려준다."""
    try:
        r = requests.request(method, setting("API_URL").rstrip("/") + path, headers={"X-API-Key": setting("RAG_API_KEY")}, timeout=300, **kwargs)
        if r.ok:
            return r.json()
        detail = r.json().get("detail")
    except (requests.RequestException, ValueError):
        detail = "서버에 연결하지 못했습니다. 잠시 후 다시 시도해 주세요."
    st.error(detail if isinstance(detail, str) else "요청 형식이 올바르지 않습니다.")
    return None


def plain(text: str) -> str:
    """규정의 ~, $, * 같은 글자가 서식으로 바뀌지 않게 한다."""
    return re.sub(r"([\\`*_{}\[\]<>#$~|:])", r"\\\1", text)


def source_label(s: dict) -> str:
    pages = f"{s['page_from']}쪽" if s["page_from"] == s["page_to"] else f"{s['page_from']}~{s['page_to']}쪽"
    parts = [s["section"] or s["doc"], s["article"], pages, "OCR" if s["is_ocr"] else ""]
    return " · ".join(p for p in parts if p)


def show_card(card: dict) -> None:
    color, icon = COVERAGE.get(card["coverage"], ("gray", ":material/help:"))
    with st.container(border=True):
        st.subheader(card["name"], anchor=False)
        st.badge(card["coverage"], icon=icon, color=color)
        if not card["passed"]:
            st.warning("규정과 맞는 것으로 확인된 내용만 보여드립니다. 빠진 조건이 있을 수 있으니 아래 규정 원문을 함께 확인해 주세요.", icon=":material/warning:")
        for kind in KINDS:
            items = [i for i in card["items"] if i["kind"] == kind]
            if items or kind in card["missing"]:
                st.markdown(f"**{kind}**")
            for i in items:
                st.markdown("- " + (f"({plain(i['condition'])}) " if i["condition"] else "") + plain(i["text"]))
            if kind in card["missing"]:
                st.caption("일부 내용은 근거를 확인하지 못해 뺐습니다." if items else "규정에서 확인하지 못함")
        if not card["items"]:
            st.caption("규정에서 확인하지 못했습니다.")
        if card["items"]:
            st.markdown("**참고한 규정**")
        found = {}
        for s in (s for i in card["items"] for s in i["sources"]):
            found.setdefault(s["id"], (s, []))[1].append(s["quote"])
        for s, quotes in found.values():
            with st.expander(plain(source_label(s)), icon=":material/description:"):
                for quote in dict.fromkeys(quotes):
                    st.markdown("> " + plain(" ".join(quote.split())))
                st.caption(f"원문: {plain(s['doc'])}")
                st.text(s["content"])


def show_answer(result: dict) -> None:
    if result["error"]:
        st.warning(result["error"], icon=":material/warning:")
    if result["message"]:
        st.markdown(result["message"])
    for card in result["cards"]:
        show_card(card)
    if result["cards"]:
        st.caption(DISCLAIMER)


def summarize(result: dict) -> str:
    """후속 질문을 풀 때만 쓰는 짧은 요약"""
    lines = [f"{c['name']}: {c['coverage']}. " + " ".join(i["text"] for i in c["items"]) for c in result["cards"]]
    return ("\n".join(lines) or result["message"] or "")[:2000]


def enter(mode: str) -> None:
    st.session_state.mode = mode


def login() -> None:
    st.title("사내 규정 안내 챗봇")
    st.subheader("비밀번호 없이 이용", anchor=False)
    st.caption("회사 규정에 질문할 수 있습니다. 문서 추가는 할 수 없고, 질문은 이용자 전체를 합쳐 하루 3개까지입니다.")
    st.button("비밀번호 없이 들어가기", on_click=enter, args=("guest",))
    st.subheader("비밀번호로 이용", anchor=False)
    st.caption("규정 질문에 더해 내 문서를 추가할 수 있습니다.")
    with st.form("login"):
        password = st.text_input("비밀번호", type="password")
        if st.form_submit_button("들어가기", type="primary"):
            if secrets.compare_digest(password.encode(), setting("APP_PASSWORD").encode()):
                enter("member")
                st.rerun()
            st.error("비밀번호가 맞지 않습니다.")
    st.caption(DISCLAIMER)


def sidebar() -> None:
    state = st.session_state
    with st.sidebar:
        st.header("내 문서")
        st.caption("PDF·TXT는 4MB, 이미지는 3MB까지. 이 접속에서만 검색되고 24시간 뒤 만료됩니다.")
        st.warning("내용이 OpenAI와 Anthropic으로 전송됩니다. 주민등록번호 같은 개인정보는 가리고 올려 주세요.", icon=":material/privacy_tip:")
        file = st.file_uploader("문서 선택", type=["pdf", "txt", "png", "jpg", "jpeg"], max_upload_size=4, key=f"file_{state.upload_round}")
        if file and st.button("올리기", type="primary", icon=":material/upload:"):
            with st.spinner("문서를 읽는 중입니다"):
                done = call("POST", "/upload", params={"session_id": state.session_id, "file_name": file.name}, data=file.getvalue())
            if done:
                state.docs[file.name] = done["chunks"]
                state.waiting = [w for w in state.waiting if w["file_name"] != file.name]
                if done["ocr_pages"]:
                    image = file.getvalue() if file.type.startswith("image/") else None
                    state.waiting.append({"file_name": file.name, "pages": done["ocr_pages"], "image": image})
                state.upload_round += 1
                st.rerun()
        for name, chunks in state.docs.items():
            st.markdown(f":material/draft: {plain(name)}")
            st.caption("검색에 사용 중" if chunks else "글자 확인 전이라 검색에 쓰지 않음")
        if state.docs and st.button("내 문서 삭제", icon=":material/delete:"):
            if call("DELETE", "/upload", params={"session_id": state.session_id}) is not None:
                state.docs, state.waiting = {}, []
                st.rerun()


def review_ocr() -> None:
    """이미지에서 읽은 글자를 사용자가 확인해야 검색에 들어간다."""
    state = st.session_state
    for doc in list(state.waiting):
        with st.form(f"ocr_{doc['pages'][0]['id']}"):
            st.subheader(f"읽은 글자 확인: {plain(doc['file_name'])}", anchor=False)
            st.caption("원본과 대조해 틀린 글자를 고친 뒤 확인을 눌러 주세요. 확인 전에는 답변에 쓰지 않습니다.")
            if doc["image"]:
                st.image(doc["image"])
            texts = [{"id": p["id"], "text": st.text_area(f"{p['page']}쪽", p["text"], height=240, max_chars=20000)} for p in doc["pages"]]
            if st.form_submit_button("원본과 맞습니다", type="primary"):
                done = call("POST", "/upload/confirm", json={"session_id": state.session_id, "pages": texts})
                if done and done["chunks"]:
                    state.docs[doc["file_name"]] += done["chunks"]
                    state.waiting.remove(doc)
                    st.rerun()
                elif done:
                    st.error("저장된 글자가 없습니다. 문서를 다시 올려 주세요.")


def chat() -> None:
    state = st.session_state
    st.title("사내 규정 안내 챗봇")
    st.caption("취업규칙, 휴가, 경비 처리, 재택근무, 출장 규정에서 근거를 찾아 답합니다. 규정에 없으면 없다고 답합니다.")
    st.caption(DISCLAIMER)
    review_ocr()
    for turn in state.turns:
        with st.chat_message("user"):
            st.markdown(plain(turn["question"]))
        with st.chat_message("assistant"):
            show_answer(turn["result"])

    question = st.chat_input("예: 연차는 며칠 전까지 신청해야 하나요?", max_chars=1000, submit_mode="disable")
    if not state.turns:
        slot = st.empty()
        question = question or slot.pills("예시 질문", EXAMPLES)
        if question:
            slot.empty()
    if not question:
        return
    with st.chat_message("user"):
        st.markdown(plain(question))
    with st.chat_message("assistant"):
        history = [{"question": t["result"]["standalone_question"][:1000], "summary": summarize(t["result"])} for t in state.turns[-3:]]
        with st.spinner("규정을 찾고 답변을 검토하는 중입니다. 보통 5~20초 걸립니다."):
            result = call("POST", "/ask", json={"question": question, "history": history, "session_id": state.session_id, "guest": state.mode == "guest"})
        if result:
            state.turns.append({"question": question, "result": result})
            st.rerun()


st.set_page_config(page_title="사내 규정 안내 챗봇", page_icon=":material/menu_book:")
# 직원에게 보이는 Streamlit 영어 문구를 숨긴다. 파일 크기와 형식은 옆의 한국어 안내에 있다.
st.html("<style>[data-testid=stStatusWidget], [data-testid=stFileUploaderDropzoneInstructions] {display: none}</style>")
if mode := st.session_state.get("mode"):
    for key, value in {"session_id": str(uuid.uuid4()), "turns": [], "docs": {}, "waiting": [], "upload_round": 0}.items():
        st.session_state.setdefault(key, value)
    if mode == "member":
        sidebar()
    chat()
else:
    login()

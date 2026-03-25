"""
마케팅 일별 리포트 대시보드 (Streamlit)
실행: streamlit run app.py
"""
from __future__ import annotations

import hashlib
import sqlite3
import time
from pathlib import Path

import pandas as pd
import streamlit as st

SCRIPT_DIR = Path(__file__).resolve().parent
DB_PATH = SCRIPT_DIR / "marketing.db"

ADMIN_ID = "admin"
# SHA-256(UTF-8 "admin1234") — 평문 비밀번호는 코드에 두지 않음
ADMIN_PASSWORD_SHA256 = hashlib.sha256(b"admin1234").hexdigest()

MAX_ATTEMPTS = 3
LOCK_SECONDS = 60


def password_sha256(plain: str) -> str:
    return hashlib.sha256(plain.encode("utf-8")).hexdigest()


def init_auth_state() -> None:
    if "authenticated" not in st.session_state:
        st.session_state.authenticated = False
    if "auth_failures" not in st.session_state:
        st.session_state.auth_failures = 0
    if "locked_until" not in st.session_state:
        st.session_state.locked_until = 0.0


def is_locked() -> bool:
    return time.time() < st.session_state.locked_until


def lock_remaining_sec() -> int:
    return max(0, int(st.session_state.locked_until - time.time()) + 1)


def try_login(user_id: str, password: str) -> tuple[bool, str]:
    if is_locked():
        return False, f"로그인이 일시 중지되었습니다. {lock_remaining_sec()}초 후 다시 시도하세요."

    ok_id = user_id.strip() == ADMIN_ID
    ok_pw = password_sha256(password) == ADMIN_PASSWORD_SHA256

    if ok_id and ok_pw:
        st.session_state.authenticated = True
        st.session_state.auth_failures = 0
        st.session_state.locked_until = 0.0
        return True, ""

    st.session_state.auth_failures += 1
    left = MAX_ATTEMPTS - st.session_state.auth_failures
    if st.session_state.auth_failures >= MAX_ATTEMPTS:
        st.session_state.locked_until = time.time() + LOCK_SECONDS
        st.session_state.auth_failures = 0
        return False, f"로그인 {MAX_ATTEMPTS}회 실패. {LOCK_SECONDS}초간 시도할 수 없습니다."

    return False, f"아이디 또는 비밀번호가 올바르지 않습니다. ({left}회 남음)"


def logout() -> None:
    st.session_state.authenticated = False


@st.cache_data(ttl=60)
def load_all_data() -> pd.DataFrame:
    if not DB_PATH.exists():
        return pd.DataFrame()
    conn = sqlite3.connect(DB_PATH)
    try:
        df = pd.read_sql_query(
            "SELECT date, channel, campaign, impressions, clicks, cost, conversions, revenue FROM daily_report",
            conn,
        )
    finally:
        conn.close()
    if df.empty:
        return df
    df["date"] = pd.to_datetime(df["date"])
    return df


def render_login() -> None:
    st.title("로그인")
    st.caption("마케팅 대시보드 — 인증 후 이용 가능합니다.")

    if is_locked():
        st.error(f"잠금 중입니다. **{lock_remaining_sec()}초** 후 다시 시도하세요.")
        st.stop()

    with st.form("login_form", clear_on_submit=False):
        uid = st.text_input("아이디", autocomplete="username")
        pwd = st.text_input("비밀번호", type="password", autocomplete="current-password")
        submitted = st.form_submit_button("로그인")

    if submitted:
        ok, msg = try_login(uid, pwd)
        if ok:
            st.success("로그인되었습니다.")
            st.rerun()
        elif msg:
            st.error(msg)
            if is_locked():
                st.rerun()


def render_dashboard(df: pd.DataFrame) -> None:
    st.title("마케팅 일별 리포트")
    st.caption("`daily_report` 기준 집계 · 사이드바에서 필터를 조정하세요.")

    if df.empty:
        st.warning(f"데이터가 없습니다. `marketing.db` 경로: `{DB_PATH}`")
        return

    dmin, dmax = df["date"].min().date(), df["date"].max().date()
    channels_all = sorted(df["channel"].unique().tolist())
    campaigns_all = sorted(df["campaign"].unique().tolist())

    with st.sidebar:
        st.header("필터")
        if st.button("로그아웃"):
            logout()
            st.rerun()

        rng = st.date_input(
            "기간",
            value=(dmin, dmax),
            min_value=dmin,
            max_value=dmax,
        )
        if isinstance(rng, tuple) and len(rng) == 2:
            date_from, date_to = rng
        else:
            date_from = date_to = rng
        sel_channels = st.multiselect("채널", options=channels_all, default=channels_all)
        sel_campaigns = st.multiselect("캠페인", options=campaigns_all, default=campaigns_all)
        st.divider()
        st.caption("비밀번호 검증: SHA-256")

    mask = (
        (df["date"].dt.date >= date_from)
        & (df["date"].dt.date <= date_to)
        & (df["channel"].isin(sel_channels))
        & (df["campaign"].isin(sel_campaigns))
    )
    f = df.loc[mask].copy()

    if f.empty:
        st.info("선택한 조건에 맞는 데이터가 없습니다.")
        return

    total_imp = int(f["impressions"].sum())
    total_clk = int(f["clicks"].sum())
    total_cost = int(f["cost"].sum())
    total_conv = int(f["conversions"].sum())
    total_rev = int(f["revenue"].sum())
    roas = (total_rev / total_cost) if total_cost else 0.0
    ctr = (total_clk / total_imp * 100) if total_imp else 0.0

    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("노출", f"{total_imp:,}")
    c2.metric("클릭", f"{total_clk:,}")
    c3.metric("비용", f"{total_cost:,}원")
    c4.metric("전환", f"{total_conv:,}")
    c5.metric("매출", f"{total_rev:,}원")

    c6, c7 = st.columns(2)
    c6.metric("ROAS", f"{roas:.2f}")
    c7.metric("CTR", f"{ctr:.2f}%")

    st.subheader("일별 비용 · 매출")
    daily = f.groupby(f["date"].dt.date, as_index=False).agg({"cost": "sum", "revenue": "sum"})
    daily = daily.rename(columns={"date": "일자"})
    st.line_chart(daily.set_index("일자")[["cost", "revenue"]])

    st.subheader("채널별 비용")
    by_ch = f.groupby("channel", as_index=False)["cost"].sum().sort_values("cost", ascending=False)
    st.bar_chart(by_ch.set_index("channel"))

    st.subheader("채널별 매출")
    by_ch_r = f.groupby("channel", as_index=False)["revenue"].sum().sort_values("revenue", ascending=False)
    st.bar_chart(by_ch_r.set_index("channel"))

    st.subheader("상세 데이터")
    show = f.sort_values(["date", "channel", "campaign"]).copy()
    show["date"] = show["date"].dt.strftime("%Y-%m-%d")
    st.dataframe(show, use_container_width=True, hide_index=True)


def main() -> None:
    st.set_page_config(page_title="마케팅 대시보드", layout="wide")
    init_auth_state()

    if not st.session_state.authenticated:
        render_login()
        return

    df = load_all_data()
    render_dashboard(df)


if __name__ == "__main__":
    main()

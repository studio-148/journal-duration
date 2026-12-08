"""2단계: 논문 단위 캐시 → 저널별 통계(중앙값·사분위) → 웹용 JSON/CSV.
 
실행:  python -m pipeline.aggregate
"""
import datetime as dt
import json
 
import numpy as np
import pandas as pd
 
from . import config as C
from .journals import load_all_journals
 
KST = dt.timezone(dt.timedelta(hours=9))
 
 
def _days(a, b):
    a, b = pd.to_datetime(a, errors="coerce"), pd.to_datetime(b, errors="coerce")
    return (b - a).dt.days
 
 
def _stats(s):
    s = s.dropna()
    s = s[(s >= C.MIN_VALID_DAYS) & (s <= C.MAX_VALID_DAYS)]
    if s.empty:
        return None
    med = np.median(s)
    return {"n": int(len(s)), "median": round(float(med)), "min": int(s.min()), "max": int(s.max()),
            "short": int((s < C.SHORT_DAYS).sum())}
 
 
def _s(v):
    """NaN/None → '' (JSON에 NaN이 들어가면 브라우저가 파일을 못 읽음)"""
    if v is None or (isinstance(v, float) and v != v):
        return ""
    return str(v)
 
 
def reliability(n):
    for th, label in C.RELIABILITY:
        if n >= th:
            return label
    return "없음"
 
 
def run(journals=None, articles=None, status=None, now=None):
    journals = journals if journals is not None else load_all_journals(C.INPUT_JOURNALS)
    articles = articles if articles is not None else pd.read_csv(C.ARTICLES_CACHE, dtype=str)
    status = status if status is not None else (pd.read_csv(C.STATUS_CACHE, dtype=str).fillna("")
                                                if C.STATUS_CACHE.exists() else pd.DataFrame(columns=["jid"]))
    now = now or dt.datetime.now(KST)
 
    articles = articles.copy()
    articles["d_rec_acc"] = _days(articles["received"], articles["accepted"])
    articles["d_acc_pub"] = _days(articles["accepted"], articles["epub"])
    # 투고→게재(총): 논문별로 (온라인 게재일 − 투고일)을 구한 뒤 중앙값. 두 중앙값의 합과는 다를 수 있음
    articles["d_rec_pub"] = _days(articles["received"], articles["epub"])
    groups = dict(tuple(articles.groupby("jid")))
    st_map = status.set_index("jid").to_dict("index") if len(status) else {}
 
    out = []
    for _, j in journals.iterrows():
        g = groups.get(j["jid"], pd.DataFrame())
        ra = _stats(g["d_rec_acc"]) if len(g) else None
        ap = _stats(g["d_acc_pub"]) if len(g) else None
        rp = _stats(g["d_rec_pub"]) if len(g) else None
        title = _s(j["title"]) or (g["journal_title"].dropna().iloc[0] if len(g) and g["journal_title"].notna().any() else "")
        abbrev = g["iso_abbrev"].dropna().iloc[0] if len(g) and g["iso_abbrev"].notna().any() else ""
        st = st_map.get(j["jid"], {})
        out.append({
            "title": title,
            "abbrev": abbrev,
            "issn": _s(j["issn"]),
            "eissn": _s(j["eissn"]),
            "publisher": _s(j["publisher"]),
            "n_sampled": int(len(g)),
            "n_found": int(st.get("found_in_window") or 0),
            "rec_acc": ra,
            "acc_pub": ap,
            "rec_pub": rp,
            "reliability": reliability(ra["n"] if ra else 0),
            "latest_accepted": _s(g["accepted"].dropna().max() if len(g) and g["accepted"].notna().any() else ""),
            "error": _s(st.get("error")),
            "checked": bool(st),                      # 이번 수집에서 PubMed 조회를 했는지
            "source": _s(j.get("source")) or "PMC",
        })
 
    meta = {
        "generated_at": now.strftime("%Y-%m-%d %H:%M KST"),
        "lookback_days": C.LOOKBACK_DAYS,
        "max_per_journal": C.MAX_PER_JOURNAL,
        "valid_days": [C.MIN_VALID_DAYS, C.MAX_VALID_DAYS],
        "n_journals": len(out),
        "n_pmc": sum(1 for o in out if o["source"] == "PMC"),
        "n_checked": sum(1 for o in out if o["checked"]),
        "n_in_pubmed": sum(1 for o in out if o["n_sampled"]),
        "n_with_stats": sum(1 for o in out if o["rec_acc"]),
        "n_with_total": sum(1 for o in out if o["rec_pub"]),
        "n_articles": int(len(articles)),
    }
    C.OUTPUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    with open(C.OUTPUT_JSON, "w", encoding="utf-8") as f:
        json.dump({"meta": meta, "journals": out}, f, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
 
    # 엑셀에서 바로 열 수 있는 다운로드용 CSV
    flat = pd.DataFrame([{
        "저널명": o["title"], "약어": o["abbrev"], "ISSN": o["issn"], "eISSN": o["eissn"],
        "출판사": o["publisher"],
        "투고→승인 중앙값(일)": o["rec_acc"]["median"] if o["rec_acc"] else None,
        "승인→온라인게재 중앙값(일)": o["acc_pub"]["median"] if o["acc_pub"] else None,
        "투고→온라인게재 중앙값(일)": o["rec_pub"]["median"] if o["rec_pub"] else None,
        "산출 논문 수": o["rec_acc"]["n"] if o["rec_acc"] else 0,
        "신뢰도": o["reliability"], "최근 승인일": o["latest_accepted"],
    } for o in out])
    flat.to_csv(C.OUTPUT_CSV, index=False, encoding="utf-8-sig")
    print(f"저장: {C.OUTPUT_JSON.name} (저널 {meta['n_journals']:,}개, 통계 산출 {meta['n_with_stats']:,}개)")
    return meta, out
 
 
if __name__ == "__main__":
    run()
 

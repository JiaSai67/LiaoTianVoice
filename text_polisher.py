"""實驗性本地文字修飾與全自動靜默學習詞庫引擎（0 ms、離線、完整除錯日誌）。"""

from __future__ import annotations

import difflib
import json
import os
import re
from datetime import datetime
from typing import Any

try:
    from pypinyin import Style, lazy_pinyin  # type: ignore

    _PYPINYIN_OK = True
except ImportError:
    lazy_pinyin = None  # type: ignore
    Style = None  # type: ignore
    _PYPINYIN_OK = False

APP_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DICT_PATH = os.path.join(APP_DIR, "user_dict.json")

_PUNCT_RE = re.compile(r"[\s，。！？、；：「」『』（）()\[\]{}.,!?;:'\"…—\-]+")
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")

# 明確「話還沒說完」的句中詞彙：後方若緊接停頓誤斷的「。」則自動移除（避免停頓思考亂斷句）
_NO_PERIOD_AFTER_WORDS = sorted(
    [
        "其實", "因為", "所以", "然後", "而且", "但是", "不過", "如果", "雖然", "就是",
        "還是", "或者", "比如說", "例如說", "也就是", "尤其是", "甚至於", "也就是說",
        "這個", "那個", "這種", "那種", "這些", "那些", "這樣", "那樣", "有些", "一些",
        "一點", "非常", "比較", "稍微", "直接", "自動", "強制", "完全", "全部", "必須",
        "只能", "只是", "只要", "只有", "甚至", "到底", "究竟", "怎麼", "為什麼",
        "有沒有", "會不會", "能不能", "是不是", "改成", "變成", "做到", "透過", "沒有",
        "不是", "不要", "可以", "應該", "可能", "需要", "想要", "覺得", "認為", "發現",
        "知道", "希望", "確保", "避免", "已經", "目前", "現在", "剛剛", "並且", "同時",
        "以及", "關於", "對於", "除了", "由於", "根據", "按照", "為了", "不管", "無論",
        "先", "並", "再", "也", "還", "會", "是", "在", "的", "把", "被", "對", "讓",
        "去", "給", "從", "跟", "和", "與", "往", "向", "像", "把", "將", "能", "要",
        "想", "用", "說", "看", "到", "來", "很", "更", "最", "都", "就", "才", "又",
        "卻", "或", "而", "但", "且", "若", "如", "因", "為", "之", "於",
    ],
    key=len,
    reverse=True,
)
_NO_PERIOD_WORDS_RE = re.compile(
    "(" + "|".join(re.escape(w) for w in _NO_PERIOD_AFTER_WORDS) + ")。(?=[\\u4e00-\\u9fffA-Za-z0-9])"
)
# 適合改成逗號的明確轉折／連接詞
_COMMA_AFTER_WORDS = {"但是", "不過", "然後", "所以", "因為", "而且", "如果", "雖然", "也就是說", "比如說", "例如說"}


def _normalize_fuzzy_syllable(syl: str) -> str:
    """正規化台灣／華語常見近音（捲舌、前後鼻音、n/l）。"""
    s = syl.lower()
    if s.startswith("zh"):
        s = "z" + s[2:]
    elif s.startswith("ch"):
        s = "c" + s[2:]
    elif s.startswith("sh"):
        s = "s" + s[2:]
    if s.startswith("l"):
        s = "n" + s[1:]
    for src, dst in (("eng", "en"), ("ing", "in"), ("ang", "an")):
        if s.endswith(src):
            s = s[: -len(src)] + dst
            break
    return s


def is_phonetic_match(wrong: str, right: str) -> tuple[bool, float, str]:
    """判斷錯詞與正詞是否符合「語音辨識誤聽」特徵（同音／近音／英文拼寫空格差異）。"""
    w = (wrong or "").strip()
    r = (right or "").strip()
    if not w or not r or w == r:
        return False, 0.0, "相同或空白"

    # 英文／數字（例如 Voice Meter vs Voicemeeter）
    if not _CJK_RE.search(w) and not _CJK_RE.search(r):
        wn = re.sub(r"[\s\-_]+", "", w.lower())
        rn = re.sub(r"[\s\-_]+", "", r.lower())
        if wn == rn:
            return True, 1.0, "英文空格/大小寫修正"
        ratio = difflib.SequenceMatcher(None, wn, rn).ratio()
        if ratio >= 0.68:
            return True, round(ratio, 2), f"英文近拼 ({ratio:.2f})"
        return False, round(ratio, 2), f"英文差異過大 ({ratio:.2f})"

    if not _PYPINYIN_OK or lazy_pinyin is None:
        # 沒裝 pypinyin 時保守放行局部同長修正，並標註來源
        if len(w) == len(r):
            return True, 0.7, "無 pypinyin（等長局部替換）"
        return False, 0.0, "無 pypinyin 且長度不同"

    pw = lazy_pinyin(w, style=Style.NORMAL)
    pr = lazy_pinyin(r, style=Style.NORMAL)
    if pw == pr:
        return True, 1.0, f"完全同音 ({' '.join(pw)})"

    fw = [_normalize_fuzzy_syllable(x) for x in pw]
    fr = [_normalize_fuzzy_syllable(x) for x in pr]
    if fw == fr:
        return True, 0.88, f"近音 ({' '.join(pw)} ≈ {' '.join(pr)})"

    # 計算音節整體相似度（容忍單字一音節差異，例如 編織 vs 辨識）
    ratio = difflib.SequenceMatcher(None, " ".join(fw), " ".join(fr)).ratio()
    if len(pw) == len(pr) and ratio >= 0.72:
        return True, round(ratio, 2), f"高度相似音 ({' '.join(pw)} ≈ {' '.join(pr)}, {ratio:.2f})"

    return False, round(ratio, 2), f"非同音 ({' '.join(pw)} ≠ {' '.join(pr)}, {ratio:.2f})"


def polish_punctuation(text: str) -> tuple[str, list[str]]:
    """本地規則標點修飾：清理重複標點與思考停頓造成的句中誤斷句號。"""
    if not text:
        return "", []
    cur = text
    logs: list[str] = []

    # 1. 清理開頭孤立標點
    m_lead = re.match(r"^[，。、；：,\.;:]+\s*", cur)
    if m_lead:
        bad = m_lead.group(0)
        cur = cur[m_lead.end() :]
        logs.append(f"去開頭孤立標點：「{bad}」")

    # 2. 清理連續重複或衝突標點
    dup_rules = [
        (r"。{2,}", "。"),
        (r"，{2,}", "，"),
        (r"、{2,}", "、"),
        (r"，。", "。"),
        (r"。。", "。"),
        (r"。", None),  # 僅佔位跳過
    ]
    for pat, repl in dup_rules[:-1]:
        new_cur = re.sub(pat, repl, cur)
        if new_cur != cur:
            logs.append(f"合併重複標點：/{pat}/ → 「{repl}」")
            cur = new_cur
    # 處理「。，」→「，」
    new_cur = re.sub(r"。，", "，", cur)
    if new_cur != cur:
        logs.append("修正衝突標點：「。，」→「，」")
        cur = new_cur

    # 3. 處理思考停頓誤斷在詞彙中間的「。」
    def _fix_pause_period(match: re.Match[str]) -> str:
        word = match.group(1)
        if word in _COMMA_AFTER_WORDS:
            logs.append(f"停頓改逗號：「{word}。」→「{word}，」")
            return f"{word}，"
        logs.append(f"去停頓句號：「{word}。」→「{word}」")
        return word

    cur = _NO_PERIOD_WORDS_RE.sub(_fix_pause_period, cur)

    return cur.strip(), logs


def _is_pure_punct(s: str) -> bool:
    return not s or _PUNCT_RE.fullmatch(s) is not None


def _expand_single_char_context(src: str, i1: int, i2: int, dst_piece: str) -> tuple[str, str]:
    """若最小差異只有 1 個字（例如 數→樹），向左或向右帶入相鄰中文字形成 2～3 字詞彙，避免全域誤傷。"""
    w = src[i1:i2]
    r = dst_piece
    if len(w) >= 2 and len(r) >= 2:
        return w, r
    if not (_CJK_RE.search(w) and _CJK_RE.search(r)):
        return w, r

    left = i1
    while left > 0 and (i1 - left) < 2 and _CJK_RE.match(src[left - 1]):
        left -= 1
    right = i2
    if left == i1:
        while right < len(src) and (right - i2) < 2 and _CJK_RE.match(src[right]):
            right += 1
    ctx_l = src[left:i1]
    ctx_r = src[i2:right]
    if not ctx_l and not ctx_r:
        return w, r
    return f"{ctx_l}{w}{ctx_r}", f"{ctx_l}{r}{ctx_r}"


def extract_diff_candidates(pasted_text: str, edited_text: str) -> tuple[list[dict[str, Any]], list[str]]:
    """從貼上文字與使用者改後文字萃取出局部修正候選詞，回傳 (候選列表, 除錯略過原因)。"""
    p = (pasted_text or "").strip()
    e = (edited_text or "").strip()
    skipped: list[str] = []
    if not p or not e or p == e:
        return [], skipped

    ratio = difflib.SequenceMatcher(None, p, e).ratio()
    if ratio < 0.62:
        skipped.append(f"⛔ 略過整句：相似度過低 ({ratio:.2f} < 0.62)，判斷為改寫而非辨識錯誤")
        return [], skipped

    sm = difflib.SequenceMatcher(None, p, e)
    cands: list[dict[str, Any]] = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag != "replace":
            continue
        raw_w = p[i1:i2].strip()
        raw_r = e[j1:j2].strip()
        if _is_pure_punct(raw_w) and _is_pure_punct(raw_r):
            skipped.append(f"⛔ 略過純標點差異：「{raw_w}」→「{raw_r}」")
            continue
        if len(raw_w) > 6 or len(raw_r) > 6:
            skipped.append(f"⛔ 略過過長差異：「{raw_w}」→「{raw_r}」（> 6 字，疑似改寫句子）")
            continue
        if abs(len(raw_w) - len(raw_r)) > 1:
            skipped.append(f"⛔ 略過長度差過大：「{raw_w}」→「{raw_r}」")
            continue
        if _PUNCT_RE.search(raw_w) or _PUNCT_RE.search(raw_r):
            # 允許英文含空白（例如 Voice Meter → Voicemeeter）
            if _CJK_RE.search(raw_w) or _CJK_RE.search(raw_r):
                skipped.append(f"⛔ 略過跨標點差異：「{raw_w}」→「{raw_r}」")
                continue

        exp_w, exp_r = _expand_single_char_context(p, i1, i2, raw_r)
        if len(exp_w) == 1 and _CJK_RE.search(exp_w):
            skipped.append(f"⛔ 略過孤立單字：「{exp_w}」→「{exp_r}」（缺乏上下文易誤傷）")
            continue

        cands.append(
            {
                "raw_wrong": raw_w,
                "raw_right": raw_r,
                "wrong": exp_w,
                "right": exp_r,
                "sentence_ratio": round(ratio, 2),
            }
        )
    return cands, skipped


class UserDictStore:
    """本機個人記憶詞庫與自動學習候選暫存（user_dict.json）。"""

    def __init__(self, path: str = DEFAULT_DICT_PATH) -> None:
        self.path = path
        self.rules: dict[str, str] = {}
        self.rule_meta: dict[str, dict[str, Any]] = {}
        self.candidates: dict[str, dict[str, Any]] = {}
        self.load()

    def load(self) -> None:
        if not os.path.exists(self.path):
            return
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                raw_rules = data.get("rules")
                if isinstance(raw_rules, dict):
                    self.rules = {str(k): str(v) for k, v in raw_rules.items() if str(k).strip()}
                raw_meta = data.get("rule_meta")
                if isinstance(raw_meta, dict):
                    self.rule_meta = {str(k): dict(v) for k, v in raw_meta.items() if isinstance(v, dict)}
                raw_cands = data.get("candidates")
                if isinstance(raw_cands, dict):
                    self.candidates = {str(k): dict(v) for k, v in raw_cands.items() if isinstance(v, dict)}
        except Exception as e:
            print(f"[UserDictStore] 讀取詞庫失敗: {e}")

    def save(self) -> None:
        try:
            with open(self.path, "w", encoding="utf-8") as f:
                json.dump(
                    {
                        "rules": self.rules,
                        "rule_meta": self.rule_meta,
                        "candidates": self.candidates,
                    },
                    f,
                    ensure_ascii=False,
                    indent=2,
                )
        except Exception as e:
            print(f"[UserDictStore] 儲存詞庫失敗: {e}")

    def add_rule(self, wrong: str, right: str, source: str = "manual", reason: str = "手動新增") -> bool:
        w = (wrong or "").strip()
        r = (right or "").strip()
        if not w or not r or w == r:
            return False
        self.rules[w] = r
        self.rule_meta[w] = {
            "source": source,
            "reason": reason,
            "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
        self.candidates.pop(f"{w}→{r}", None)
        self.save()
        return True

    def remove_rule(self, wrong: str) -> bool:
        if wrong in self.rules:
            self.rules.pop(wrong, None)
            self.rule_meta.pop(wrong, None)
            self.save()
            return True
        return False

    def clear_candidates(self) -> None:
        self.candidates.clear()
        self.save()

    def apply_rules(self, text: str) -> tuple[str, list[str]]:
        if not text or not self.rules:
            return text, []
        cur = text
        hits: list[str] = []
        # 長詞優先，確保「天賦數」不會被較短規則搶先替換
        for wrong in sorted(self.rules.keys(), key=len, reverse=True):
            right = self.rules[wrong]
            if wrong in cur:
                cur = cur.replace(wrong, right)
                hits.append(f"詞庫替換：「{wrong}」→「{right}」")
        return cur, hits

    def record_observation(
        self,
        pasted_text: str,
        edited_text: str,
        *,
        threshold: int = 2,
        homophone_only: bool = True,
    ) -> list[str]:
        """比對貼上文字與使用者修正後文字，回傳完整決策除錯訊息列表。"""
        cands, logs = extract_diff_candidates(pasted_text, edited_text)
        now_s = datetime.now().strftime("%H:%M:%S")
        threshold = max(1, min(5, int(threshold)))
        dirty = False

        for c in cands:
            w, r = c["wrong"], c["right"]
            rw, rr = c["raw_wrong"], c["raw_right"]
            if self.rules.get(w) == r:
                logs.append(f"ℹ️ 已在詞庫中：「{w}」→「{r}」")
                continue

            is_ph, score, ph_reason = is_phonetic_match(rw, rr)
            if homophone_only and not is_ph:
                logs.append(f"⛔ 略過非同音：「{w}」→「{r}」（原差異 {rw}→{rr} | {ph_reason}）")
                continue

            key = f"{w}→{r}"
            entry = self.candidates.get(key, {"wrong": w, "right": r, "count": 0})
            entry["count"] = int(entry.get("count", 0)) + 1
            entry["score"] = score
            entry["reason"] = ph_reason
            entry["last_seen"] = now_s
            self.candidates[key] = entry
            dirty = True

            if entry["count"] >= threshold:
                self.add_rule(w, r, source="auto", reason=f"靜默學習 {entry['count']}/{threshold} · {ph_reason}")
                dirty = False  # add_rule 已存檔
                logs.append(
                    f"✅ 自動學會：「{w}」→「{r}」（第 {entry['count']}/{threshold} 次 | {ph_reason} | 句相似度 {c['sentence_ratio']}）"
                )
            else:
                logs.append(
                    f"⏳ 觀察累計：「{w}」→「{r}」（{entry['count']}/{threshold} 次 | {ph_reason} | 句相似度 {c['sentence_ratio']}）"
                )

        if dirty:
            self.save()
        return logs


def locate_edited_segment(pasted_text: str, current_input: str) -> str | None:
    """從可能已含前後文字的輸入框內容中，找出對應於 pasted_text 被修改後的段落。"""
    p = (pasted_text or "").strip()
    cur = (current_input or "").strip()
    if not p or not cur:
        return None
    if p in cur:
        return p  # 尚未改動
    if len(cur) <= int(len(p) * 1.6) + 12:
        return cur
    # 若輸入框很長（原本前面有打別的字），取尾端對齊區段做比對
    tail_len = len(p) + 14
    return cur[-tail_len:]

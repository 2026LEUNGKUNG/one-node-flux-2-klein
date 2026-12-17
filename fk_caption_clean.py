import re
_fk_re = re

def _fk_clean_caption(text):
    t = (text or "").strip()
    t = _fk_re.sub(r"(?s)<think>.*?</think>", "", t)
    _P = _fk_re.compile(
        r"^(?:好的[，,]?|以下是|下面是|这是|根据(?:这张|此)?图片|根据图片|这张图片|该图片|图片(?:显示|中)|从图片|综合(?:来看|以上)|总结|分析|描述|提示词|prompt|here (?:is|are)(?: the)?(?: prompt)?(?: for)?(?: you)?|based on (?:this|the|your)? ?(?:image|picture|photo)?|this (?:image|picture|photo)(?: shows| displays| is)?|the (?:image|picture|photo) (?:shows|displays|is|of)|caption|description)[：:，,]?\s*",
        _fk_re.IGNORECASE)
    # 循环剪除多位前缀，直到没有前缀为正
    for _ in range(6):
        new_t = _P.sub("", t, count=1).strip()
        if new_t == t:
            break
        t = new_t
    t = _fk_re.sub(r"^```[a-zA-Z]*\s*", "", t)
    t = _fk_re.sub(r"\s*```$", "", t)
    if len(t) >= 2 and t[0] == t[-1] and t[0] in (chr(34), chr(39)):
        t = t[1:-1].strip()
    return t.strip()
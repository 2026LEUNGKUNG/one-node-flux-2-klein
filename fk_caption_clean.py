import re
_fk_re = re
NL = chr(10)

def _fk_clean_caption(text):
    t = (text or "").strip()
    t = _fk_re.sub(r"(?s)<think>.*?</think>", "", t)
    _P = _fk_re.compile(
        r"^(?:好的[，,]?|以下是|下面是|这是|根据(?:这张|此)?图片|根据图片|这张图片|该图片|图片(?:显示|中)|从图片|综合(?:来看|以上)|总结|分析|描述|(?<!最终)(?<!出图)提示词|prompt|analysis|Analysis|here (?:is|are)(?: the)?(?: prompt)?(?: for)?(?: you)?|based on (?:this|the|your)? ?(?:image|picture|photo)?|this (?:image|picture|photo)(?: shows| displays| is)?|the (?:image|picture|photo) (?:shows|displays|is|of)|caption|description)[：:，,]?\s*",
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

def _fk_strip_analysis(text):
    # strip analysis-style output; keep only the final prompt body
    t = (text or "").strip()
    if not t:
        return t
    _FINAL = _fk_re.compile(r"^(?:最终提示词|最终提示|出图提示词|提示词|Prompt|prompt|Final prompt|final prompt)\s*[：:]", _fk_re.MULTILINE | _fk_re.IGNORECASE)
    _last = None
    for _m in _FINAL.finditer(t):
        _last = _m
    if _last is not None:
        after = t[_last.end():].strip()
        if len(after) >= 20:
            return after
    _LABELS = ("主体|服装|动作|场景|构图|光影|氛围|气氛|情绪|色彩|前景|背景|中景|视角|色调|风格|细节|元素|人物|环境|光线|表情|姿态|道具|装饰|纹理|材质|感觉|画面"
               "|Subject|Outfit|Clothing|Action|Scene|Composition|Lighting|Atmosphere|Mood|Color|Foreground|Background"
               "|Midground|Viewpoint|Tone|Style|Detail|Element|Figure|Environment|Light|Expression|Pose|Props|Decoration"
               "|Texture|Material|Vibe|Feeling|Frame")
    _AL = _fk_re.compile(r"^[-\u2022]?\s*[" + chr(34) + chr(39) + chr(8220) + chr(8221) + chr(8216) + chr(8217) + "]?(?:" + _LABELS + ")[：:]", _fk_re.MULTILINE | _fk_re.IGNORECASE)
    lines = t.split(NL)
    last_label_idx = -1
    for i, line in enumerate(lines):
        if _AL.match(line.strip()):
            last_label_idx = i
    if last_label_idx >= 0:
        after = NL.join(lines[last_label_idx + 1:]).strip()
        if len(after) >= 20:
            return after
    return t

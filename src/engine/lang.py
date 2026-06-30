"""
lang.py — Language detection & response language matching.

Auto-detects user's input language and matches it in responses.
"""
import re


def detect(text: str) -> str:
    """Detect the primary language of a text. Returns 'zh', 'en', or 'mixed'."""
    if not text.strip():
        return 'en'

    # Count CJK characters
    cjk = len(re.findall(r'[一-鿿㐀-䶿豈-﫿]', text))
    # Count Latin characters
    latin = len(re.findall(r'[a-zA-Z]', text))

    total = cjk + latin
    if total == 0:
        return 'en'

    cjk_ratio = cjk / total

    if cjk_ratio > 0.5:
        return 'zh'
    elif cjk_ratio < 0.2:
        return 'en'
    else:
        return 'mixed'


def response_language(user_text: str, default: str = 'en') -> str:
    """Determine response language based on user input."""
    lang = detect(user_text)
    if lang == 'zh':
        return 'zh'
    elif lang == 'mixed':
        return 'zh'  # favor Chinese when mixed
    return default


# Language-specific system prompt additions
LANG_PROMPTS = {
    'zh': '请用中文回复。代码和文件名保持英文。',
    'en': 'Respond in English. Code and filenames remain in English.',
}

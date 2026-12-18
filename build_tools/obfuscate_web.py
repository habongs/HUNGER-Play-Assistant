"""Zero-Dependency ES Module JS / CSS / HTML Minifier & Lexical Obfuscator (`v3.1.0`).

Transforms `web_ui/` assets before packing them into the encrypted `assets.pak` vault:
  1. Full ES2022 state-machine lexical tokenizer (`tokenize_js`) safely distinguishing
     `//` and `/*...*/` comments from strings, regex literals (`/pattern/flags`), and
     nested template literals (`` `...${...}...` ``).
  2. Strips all JS/CSS/HTML comments and collapses redundant whitespace while preserving
     newlines where required for JavaScript Automatic Semicolon Insertion (ASI).
  3. Mangles module-private internal helper function & constant identifiers (`_0x...`)
     while strictly preserving `export`/`import` symbols, property accesses (`.prop`),
     object keys / destructuring shorthands (`{ key }`), and browser globals.
  4. Automatically runs `node --check` on every emitted `.js` module when Node.js is
     present on the build machine so broken JS can never be packaged.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
from pathlib import Path
import re
import shutil
import subprocess
from typing import Iterable


@dataclass(frozen=True)
class JsToken:
    kind: str  # 'ident' | 'punct' | 'string' | 'template_chunk' | 'regex' | 'number' | 'newline'
    value: str


_JS_KEYWORDS_AND_GLOBALS: frozenset[str] = frozenset(
    {
        # JS reserved words & contextual keywords
        "await", "break", "case", "catch", "class", "const", "continue", "debugger",
        "default", "delete", "do", "else", "enum", "export", "extends", "false",
        "finally", "for", "from", "function", "get", "if", "implements", "import",
        "in", "instanceof", "interface", "let", "new", "null", "of", "package",
        "private", "protected", "public", "return", "set", "static", "super",
        "switch", "this", "throw", "true", "try", "typeof", "undefined", "var",
        "void", "while", "with", "yield", "async", "as",
        # Browser / Standard built-ins
        "window", "document", "navigator", "location", "history", "localStorage",
        "sessionStorage", "console", "fetch", "Request", "Response", "Headers",
        "URL", "URLSearchParams", "FormData", "FileReader", "Blob", "File",
        "Image", "Audio", "Event", "CustomEvent", "KeyboardEvent", "MouseEvent",
        "Promise", "Object", "Array", "String", "Number", "Boolean", "Math",
        "Date", "RegExp", "Error", "TypeError", "RangeError", "SyntaxError",
        "Map", "Set", "WeakMap", "WeakSet", "JSON", "Intl", "Symbol", "BigInt",
        "Uint8Array", "Int32Array", "Float64Array", "ArrayBuffer", "DataView",
        "setTimeout", "clearTimeout", "setInterval", "clearInterval",
        "requestAnimationFrame", "cancelAnimationFrame", "alert", "confirm",
        "prompt", "encodeURIComponent", "decodeURIComponent", "encodeURI",
        "decodeURI", "parseInt", "parseFloat", "isNaN", "isFinite", "atob", "btoa",
        "structuredClone", " AbortController", "AbortController", "performance",
    }
)

# Tokens after which `/` starts a RegExp literal rather than division
_REGEX_PRECEDING_PUNCT: frozenset[str] = frozenset(
    {
        "(", "[", "{", ",", ";", ":", "=", "==", "===", "!=", "!==", "!",
        "&", "&&", "|", "||", "??", "?", "+", "-", "*", "%", "**",
        "~", "^", "<", "<=", ">", ">=", "+=", "-=", "*=", "%=", "=>", "...",
    }
)
_REGEX_PRECEDING_KW: frozenset[str] = frozenset(
    {"return", "case", "throw", "typeof", "void", "delete", "in", "of", "await", "yield", "else", "do"}
)

_MULTI_CHAR_PUNCT: tuple[str, ...] = (
    "===", "!==", ">>>", "...", "**=", "<<=", ">>=", "&&=", "||=", "??=",
    "==", "!=", "<=", ">=", "=>", "&&", "||", "??", "?.", "++", "--",
    "+=", "-=", "*=", "/=", "%=", "&=", "|=", "^=", "<<", ">>", "**",
)


def _can_start_regex(prev_sig: JsToken | None) -> bool:
    if prev_sig is None:
        return True
    if prev_sig.kind == "punct":
        return prev_sig.value in _REGEX_PRECEDING_PUNCT
    if prev_sig.kind == "ident":
        return prev_sig.value in _REGEX_PRECEDING_KW
    return False


def tokenize_js(source: str) -> list[JsToken]:
    """Tokenize ES2022 module JavaScript while stripping all comments safely."""
    tokens: list[JsToken] = []
    n = len(source)
    i = 0
    prev_sig: JsToken | None = None
    # Stack tracking nested `${ ... }` inside template literals: each entry is brace depth inside `${...}`
    template_brace_stack: list[int] = []

    def _emit(tok: JsToken) -> None:
        nonlocal prev_sig
        tokens.append(tok)
        if tok.kind != "newline":
            prev_sig = tok

    def _scan_template_tail(start_idx: int, opening_char: str) -> int:
        """Scan from `start_idx` (after opening `` ` `` or closing `}` of `${...}`) until `` ` `` or `${`."""
        j = start_idx
        buf = [opening_char]
        while j < n:
            ch = source[j]
            if ch == "\\":
                buf.append(ch)
                if j + 1 < n:
                    buf.append(source[j + 1])
                    j += 2
                else:
                    j += 1
                continue
            if ch == "`":
                buf.append("`")
                _emit(JsToken("template_chunk", "".join(buf)))
                return j + 1
            if ch == "$" and j + 1 < n and source[j + 1] == "{":
                buf.append("${")
                _emit(JsToken("template_chunk", "".join(buf)))
                template_brace_stack.append(0)
                return j + 2
            buf.append(ch)
            j += 1
        _emit(JsToken("template_chunk", "".join(buf)))
        return j

    while i < n:
        ch = source[i]

        # Whitespace & newlines
        if ch in " \t\r\f\v":
            i += 1
            continue
        if ch == "\n":
            if not tokens or tokens[-1].kind != "newline":
                _emit(JsToken("newline", "\n"))
            i += 1
            continue

        # Comments (`//...` or `/*...*/`)
        if ch == "/" and i + 1 < n and source[i + 1] == "/":
            i += 2
            while i < n and source[i] != "\n":
                i += 1
            continue
        if ch == "/" and i + 1 < n and source[i + 1] == "*":
            end_c = source.find("*/", i + 2)
            segment = source[i : (n if end_c < 0 else end_c + 2)]
            if "\n" in segment and (not tokens or tokens[-1].kind != "newline"):
                _emit(JsToken("newline", "\n"))
            i = n if end_c < 0 else end_c + 2
            continue

        # Template literal start
        if ch == "`":
            i = _scan_template_tail(i + 1, "`")
            continue

        # Template `${ ... }` closing `}` check
        if ch == "}" and template_brace_stack:
            if template_brace_stack[-1] == 0:
                template_brace_stack.pop()
                i = _scan_template_tail(i + 1, "}")
                continue
            template_brace_stack[-1] -= 1
            _emit(JsToken("punct", "}"))
            i += 1
            continue

        if ch == "{" and template_brace_stack:
            template_brace_stack[-1] += 1
            _emit(JsToken("punct", "{"))
            i += 1
            continue

        # Normal string literal ('...' or "...")
        if ch in ("'", '"'):
            quote = ch
            j = i + 1
            while j < n:
                c2 = source[j]
                if c2 == "\\":
                    j += 2
                    continue
                if c2 == quote:
                    j += 1
                    break
                j += 1
            _emit(JsToken("string", source[i:j]))
            i = j
            continue

        # RegExp literal (`/pattern/flags`)
        if ch == "/" and _can_start_regex(prev_sig):
            j = i + 1
            in_char_class = False
            while j < n:
                c2 = source[j]
                if c2 == "\\":
                    j += 2
                    continue
                if c2 == "[":
                    in_char_class = True
                elif c2 == "]" and in_char_class:
                    in_char_class = False
                elif c2 == "/" and not in_char_class:
                    j += 1
                    while j < n and source[j].isalpha():
                        j += 1
                    break
                j += 1
            _emit(JsToken("regex", source[i:j]))
            i = j
            continue

        # Identifiers (`$`, `_`, Unicode letters)
        if ch == "$" or ch == "_" or ch.isalpha():
            j = i + 1
            while j < n and (source[j] in ("$", "_") or source[j].isalnum()):
                j += 1
            _emit(JsToken("ident", source[i:j]))
            i = j
            continue

        # Numeric literals
        if ch.isdigit() or (ch == "." and i + 1 < n and source[i + 1].isdigit()):
            j = i + 1
            while j < n and (source[j].isalnum() or source[j] in (".", "_")):
                if source[j] in ("e", "E") and j + 1 < n and source[j + 1] in ("+", "-"):
                    j += 2
                    continue
                j += 1
            _emit(JsToken("number", source[i:j]))
            i = j
            continue

        # Multi-character punctuators
        matched_p = None
        for mp in _MULTI_CHAR_PUNCT:
            if source.startswith(mp, i):
                matched_p = mp
                break
        if matched_p is not None:
            _emit(JsToken("punct", matched_p))
            i += len(matched_p)
            continue

        # Single-character punctuator
        _emit(JsToken("punct", ch))
        i += 1

    return tokens


def _find_safe_private_identifiers(tokens: list[JsToken], *, salt: str) -> dict[str, str]:
    """Identify module-private top-level helper functions & constants safe to mangle."""
    sig = [t for t in tokens if t.kind != "newline"]
    total = len(sig)

    # 1. Collect exported / imported identifiers and unsafe property/shorthand identifiers
    unsafe: set[str] = set(_JS_KEYWORDS_AND_GLOBALS)
    in_import_or_export_clause = False

    for idx, tok in enumerate(sig):
        prev_tok = sig[idx - 1] if idx > 0 else None
        next_tok = sig[idx + 1] if idx + 1 < total else None

        if tok.kind == "ident" and tok.value in ("export", "import"):
            in_import_or_export_clause = True
            if next_tok and next_tok.kind == "ident":
                unsafe.add(next_tok.value)
            if idx + 2 < total and next_tok and next_tok.value in ("async", "function", "const", "let", "class"):
                if sig[idx + 2].kind == "ident":
                    unsafe.add(sig[idx + 2].value)
                if idx + 3 < total and sig[idx + 2].value == "function" and sig[idx + 3].kind == "ident":
                    unsafe.add(sig[idx + 3].value)
        elif in_import_or_export_clause and (
            (tok.kind == "punct" and tok.value in (";", "=", "("))
            or (tok.kind == "string" and prev_tok is not None and prev_tok.value == "from")
        ):
            in_import_or_export_clause = False
        elif in_import_or_export_clause and tok.kind == "ident":
            unsafe.add(tok.value)

        if tok.kind != "ident":
            continue

        # Property access (`obj.foo` or `obj?.foo`)
        if prev_tok and prev_tok.kind == "punct" and prev_tok.value in (".", "?."):
            unsafe.add(tok.value)
        # Object literal key / destructuring / shorthand (`{ foo: 1 }`, `{ foo }`, `{ a, foo }`, `{ foo = 1 }`)
        if next_tok and next_tok.kind == "punct" and next_tok.value == ":":
            unsafe.add(tok.value)
        if (
            prev_tok
            and prev_tok.kind == "punct"
            and prev_tok.value in ("{", ",")
            and next_tok
            and next_tok.kind == "punct"
            and next_tok.value in (",", "}", "=")
        ):
            unsafe.add(tok.value)

    # 2. Collect top-level private declarations (`brace_depth == 0`)
    candidates: list[str] = []
    brace_depth = 0
    paren_depth = 0
    for idx, tok in enumerate(sig):
        if tok.kind == "punct":
            if tok.value == "{":
                brace_depth += 1
            elif tok.value == "}":
                brace_depth = max(0, brace_depth - 1)
            elif tok.value == "(":
                paren_depth += 1
            elif tok.value == ")":
                paren_depth = max(0, paren_depth - 1)
            continue

        if brace_depth == 0 and paren_depth == 0 and tok.kind == "ident":
            prev_tok = sig[idx - 1] if idx > 0 else None
            prev2_tok = sig[idx - 2] if idx > 1 else None
            # `function helperName(` or `async function helperName(`
            if prev_tok and prev_tok.kind == "ident" and prev_tok.value == "function":
                if not (prev2_tok and prev2_tok.kind == "ident" and prev2_tok.value == "export"):
                    if not (
                        idx >= 3
                        and prev2_tok
                        and prev2_tok.value == "async"
                        and sig[idx - 3].value == "export"
                    ):
                        candidates.append(tok.value)
            # Top-level `const HELPER = ...` / `let stateVar = ...`
            elif prev_tok and prev_tok.kind == "ident" and prev_tok.value in ("const", "let"):
                if not (prev2_tok and prev2_tok.kind == "ident" and prev2_tok.value == "export"):
                    candidates.append(tok.value)

    mapping: dict[str, str] = {}
    used_targets: set[str] = set()
    for name in candidates:
        if len(name) < 3 or name in unsafe or name in mapping:
            continue
        digest = hashlib.sha256(f"{salt}:{name}".encode("utf-8")).hexdigest()
        short = f"_0x{digest[:5]}"
        suffix = 0
        while short in used_targets or short in unsafe:
            suffix += 1
            short = f"_0x{digest[:5]}{suffix}"
        used_targets.add(short)
        mapping[name] = short
    return mapping


def _needs_space(a: JsToken, b: JsToken) -> bool:
    a_alnum = a.kind in ("ident", "number") or (a.value and (a.value[-1].isalnum() or a.value[-1] in ("_", "$")))
    b_alnum = b.kind in ("ident", "number") or (b.value and (b.value[0].isalnum() or b.value[0] in ("_", "$")))
    if a_alnum and b_alnum:
        return True
    if a.kind == "regex" and b_alnum:
        return True
    # Avoid merging `+` + `+` into `++` or `-` + `-` into `--` or `/` + `/` into `//`
    if a.kind == "punct" and b.kind == "punct":
        if (a.value.endswith("+") and b.value.startswith("+")) or (
            a.value.endswith("-") and b.value.startswith("-")
        ):
            return True
        if a.value.endswith("/") and (b.value.startswith("/") or b.value.startswith("*")):
            return True
    if a.kind == "punct" and a.value.endswith("/") and b.kind == "regex":
        return True
    return False


# Safe punctuators where an adjacent newline cannot trigger unwanted ASI changes
_NO_ASI_BEFORE: frozenset[str] = frozenset({",", ";", "{", "(", "["})
_NO_ASI_AFTER: frozenset[str] = frozenset({"{", ";", ","})


def obfuscate_js_module(source: str, *, module_name: str = "app.js", mangle: bool = True) -> str:
    """Strip comments, mangle private top-level symbols, and compact ES module JS safely."""
    tokens = tokenize_js(source)
    mapping = _find_safe_private_identifiers(tokens, salt=module_name) if mangle else {}

    out_parts: list[str] = []
    prev_emitted: JsToken | None = None
    pending_newline = False

    for idx, tok in enumerate(tokens):
        if tok.kind == "newline":
            if prev_emitted is not None:
                pending_newline = True
            continue

        val = mapping.get(tok.value, tok.value) if tok.kind == "ident" else tok.value
        cur = JsToken(tok.kind, val)

        if pending_newline and prev_emitted is not None:
            # Keep newline unless previous or current punctuator guarantees statement continuity
            drop_nl = (
                (prev_emitted.kind == "punct" and prev_emitted.value in _NO_ASI_AFTER)
                or (cur.kind == "punct" and cur.value in _NO_ASI_BEFORE)
            )
            if not drop_nl:
                out_parts.append("\n")
            elif _needs_space(prev_emitted, cur):
                out_parts.append(" ")
            pending_newline = False
        elif prev_emitted is not None and _needs_space(prev_emitted, cur):
            out_parts.append(" ")

        out_parts.append(cur.value)
        prev_emitted = cur

    return "".join(out_parts).strip() + "\n"


_CSS_COMMENT_RE = re.compile(r"/\*.*?\*/", re.DOTALL)
_HTML_COMMENT_RE = re.compile(r"<!--(?!\s*\[if).*?-->", re.DOTALL)


def minify_css(source: str) -> str:
    no_comments = _CSS_COMMENT_RE.sub("", source)
    compacted = re.sub(r"\s+", " ", no_comments)
    compacted = re.sub(r"\s*([{:;,>~])\s*", r"\1", compacted)
    compacted = compacted.replace(";}", "}")
    return compacted.strip() + "\n"


def minify_html(source: str) -> str:
    no_comments = _HTML_COMMENT_RE.sub("", source)
    lines = [ln.strip() for ln in no_comments.splitlines() if ln.strip()]
    return "\n".join(lines) + "\n"


def verify_js_syntax_with_node(js_files: Iterable[Path]) -> bool:
    """Verify every transformed `.js` file with `node --check` if Node.js is installed."""
    node_bin = shutil.which("node")
    if not node_bin:
        return False
    for jf in js_files:
        proc = subprocess.run([node_bin, "--check", str(jf)], capture_output=True, text=True, timeout=15)
        if proc.returncode != 0:
            raise RuntimeError(f"난독화된 JS 구문 검증 실패 ({jf.name}):\n{proc.stderr or proc.stdout}")
    return True


def build_obfuscated_web_assets(
    web_ui_dir: str | Path,
    *,
    stage_out_dir: str | Path | None = None,
    mangle: bool = True,
) -> dict[str, bytes]:
    """Transform all `web_ui/` files into obfuscated/minified UTF-8 bytes ready for `assets.pak`."""
    src_root = Path(web_ui_dir)
    if not src_root.is_dir():
        raise FileNotFoundError(f"web_ui directory not found: {src_root}")

    assets: dict[str, bytes] = {}
    written_js: list[Path] = []
    stage_dir = Path(stage_out_dir) if stage_out_dir is not None else None

    for item in sorted(src_root.rglob("*")):
        if not item.is_file():
            continue
        rel = item.relative_to(src_root)
        if rel.parts and rel.parts[0].lower() in ("node_modules", "dist", "__pycache__"):
            continue
        rel_posix = rel.as_posix()
        ext = item.suffix.lower()

        if ext in (".js", ".mjs"):
            transformed = obfuscate_js_module(
                item.read_text(encoding="utf-8"),
                module_name=rel_posix,
                mangle=mangle,
            ).encode("utf-8")
        elif ext == ".css":
            transformed = minify_css(item.read_text(encoding="utf-8")).encode("utf-8")
        elif ext == ".html":
            transformed = minify_html(item.read_text(encoding="utf-8")).encode("utf-8")
        else:
            transformed = item.read_bytes()

        assets[f"web_ui/{rel_posix}"] = transformed
        if stage_dir is not None:
            out_file = stage_dir / rel
            out_file.parent.mkdir(parents=True, exist_ok=True)
            out_file.write_bytes(transformed)
            if ext in (".js", ".mjs"):
                written_js.append(out_file)

    if written_js:
        verify_js_syntax_with_node(written_js)
    elif shutil.which("node"):
        # Verify via ephemeral temp directory even when building purely in-memory
        import tempfile

        with tempfile.TemporaryDirectory(prefix="pa_web_chk_") as td:
            tmp_root = Path(td)
            (tmp_root / "package.json").write_text('{"type":"module"}\n', encoding="utf-8")
            tmp_js: list[Path] = []
            for k, raw in assets.items():
                rel_k = k[len("web_ui/") :]
                dst = tmp_root / rel_k
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_bytes(raw)
                if dst.suffix.lower() in (".js", ".mjs"):
                    tmp_js.append(dst)
            verify_js_syntax_with_node(tmp_js)

    return assets

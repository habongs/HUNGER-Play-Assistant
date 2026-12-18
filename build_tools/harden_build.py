"""3-Layer Anti-Reverse-Engineering Hardened Build Pipeline (`v3.1.0`).

Builds a hardened distribution in an isolated staging workspace (`build/hardened_stage/`)
without touching any developer Git source files:

  Layer 1 — AST Metadata Wipe & Cython AOT x64 `.pyd` Native Machine-Code Compilation:
    - Strips all docstrings, comments, and non-dataclass type annotations via Python `ast`.
    - When `Cython` + MSVC (`cl.exe`) are available (`level='full'` or `level='auto'`),
      compiles all project logic modules (`root/*.py`, `core/*.py`, `vision_v2/*.py`,
      `games/hunger/*.py`) into native x64 `.pyd` DLLs (`/O2`, zero `.pdb`, zero embedded
      signatures/code comments) and deletes the `.py`/`.c` files so `.pyc` bytecode does
      not exist in `PYZ-00.pyz`.
    - Automatically scans the pre-compile AST import graph so PyInstaller bundles every
      stdlib/3rd-party dependency referenced inside compiled `.pyd` binaries.

  Layer 2 — Ephemeral 256-Bit Authenticated Asset Vault (`assets.pak`):
    - Generates a fresh random 32-byte key per build, injects `_BUILD_KEY_WORDS` into the
      staged `core/asset_vault.py` prior to compilation, encrypts all `games/*/game_spec.json`,
      `games/*/data/*.json`, and obfuscated `web_ui/*` into `assets.pak` (`PAKV1` + `HMAC-SHA256`),
      and omits plaintext `web_ui/` and `games/*/data/` from PyInstaller `--add-data`.

  Layer 3 — Lexical ES Module JS/CSS/HTML Obfuscation & Post-Build Leak Audit:
    - Runs `build_obfuscated_web_assets` (`node --check` verified) before vault encryption.
    - Runs `audit_hardened_bundle` on `dist/PlayAssistant/` and writes `dist/HARDENED_AUDIT.json`,
      verifying 0 leaked plaintext `.js`/`.css`/`.html`/`.json`/`.py`/`.pdb` files and running
      `PlayAssistant.exe --smoke-test` (`asset_vault_active == True`).
"""

from __future__ import annotations

import argparse
import ast
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from build_tools.obfuscate_web import build_obfuscated_web_assets
from core.asset_vault import VAULT_FILENAME, VAULT_MAGIC, pack_asset_vault
from core.icon_asset import ensure_exe_icon_file
from core.tcl_env import ensure_tcl_tk_environment, resolve_real_python_executable, resolve_real_python_root

ensure_tcl_tk_environment()

# Root-level dev/test scripts that must NOT be compiled into the end-user runtime
_EXCLUDED_ROOT_PY: frozenset[str] = frozenset(
    {
        "benchmark_db.py",
        "verify.py",
        "verify_planner.py",
    }
)


def detect_native_toolchain() -> dict[str, Any]:
    """Check whether `Cython`, `setuptools`, Python C headers, and MSVC x64 `cl.exe` are ready."""
    real_py = resolve_real_python_executable(windowless=False)
    py_root = resolve_real_python_root()
    has_py_headers = (py_root / "include" / "Python.h").is_file()
    has_py_libs = any((py_root / "libs").glob("python3*.lib")) if (py_root / "libs").is_dir() else False

    probe_code = (
        "import importlib.util, json; "
        "print(json.dumps({"
        "'cython': importlib.util.find_spec('Cython') is not None, "
        "'setuptools': importlib.util.find_spec('setuptools') is not None"
        "}))"
    )
    has_cython = False
    has_setuptools = False
    try:
        proc = subprocess.run([str(real_py), "-c", probe_code], capture_output=True, text=True, timeout=8)
        if proc.returncode == 0:
            info = json.loads((proc.stdout or "{}").strip())
            has_cython = bool(info.get("cython"))
            has_setuptools = bool(info.get("setuptools"))
    except Exception:
        pass

    msvc_path = ""
    cl_in_path = shutil.which("cl")
    if cl_in_path:
        msvc_path = cl_in_path
    elif sys.platform == "win32":
        vswhere = Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / (
            r"Microsoft Visual Studio\Installer\vswhere.exe"
        )
        if vswhere.is_file():
            try:
                vp = subprocess.run(
                    [
                        str(vswhere),
                        "-latest",
                        "-products",
                        "*",
                        "-requires",
                        "Microsoft.VisualStudio.Component.VC.Tools.x86.x64",
                        "-property",
                        "installationPath",
                    ],
                    capture_output=True,
                    text=True,
                    timeout=8,
                )
                inst = (vp.stdout or "").strip()
                if inst and Path(inst).is_dir():
                    cl_matches = sorted(Path(inst).glob("VC/Tools/MSVC/*/bin/Hostx64/x64/cl.exe"))
                    if cl_matches:
                        msvc_path = str(cl_matches[-1])
            except Exception:
                pass
        if not msvc_path:
            for base in (
                Path(r"C:\Program Files (x86)\Microsoft Visual Studio\2022"),
                Path(r"C:\Program Files\Microsoft Visual Studio\2022"),
                Path(r"C:\Program Files (x86)\Microsoft Visual Studio\2019"),
            ):
                if base.is_dir():
                    cl_matches = sorted(base.glob("*/VC/Tools/MSVC/*/bin/Hostx64/x64/cl.exe"))
                    if cl_matches:
                        msvc_path = str(cl_matches[-1])
                        break

    has_msvc = bool(msvc_path)
    cython_ready = bool(has_cython and has_setuptools and has_msvc and has_py_headers and has_py_libs)
    return {
        "python_executable": str(real_py),
        "python_root": str(py_root),
        "has_python_headers": has_py_headers,
        "has_python_libs": has_py_libs,
        "has_cython": has_cython,
        "has_setuptools": has_setuptools,
        "has_msvc_cl": has_msvc,
        "msvc_cl_path": msvc_path,
        "cython_aot_ready": cython_ready,
    }


class _AstMetadataStripper(ast.NodeTransformer):
    """Strip docstrings and non-class function/local type annotations while preserving `@dataclass` fields."""

    def __init__(self) -> None:
        super().__init__()
        self._in_class_body = False

    @staticmethod
    def _strip_leading_docstring(body: list[ast.stmt], *, allow_empty: bool = False) -> list[ast.stmt]:
        if (
            body
            and isinstance(body[0], ast.Expr)
            and isinstance(body[0].value, ast.Constant)
            and isinstance(body[0].value.value, str)
        ):
            rest = body[1:]
            if not rest and not allow_empty:
                return [ast.Pass()]
            return rest
        return body

    def visit_Module(self, node: ast.Module) -> ast.Module:
        node.body = self._strip_leading_docstring(node.body, allow_empty=True)
        self.generic_visit(node)
        if not node.body:
            node.body = []
        return node

    def visit_ClassDef(self, node: ast.ClassDef) -> ast.ClassDef:
        node.body = self._strip_leading_docstring(node.body, allow_empty=False)
        prev = self._in_class_body
        self._in_class_body = True
        try:
            new_body: list[ast.stmt] = []
            for stmt in node.body:
                # Preserve class-level AnnAssign (`x: int = 1`) so `@dataclass` & `TypedDict` work 100%!
                if isinstance(stmt, ast.AnnAssign):
                    new_body.append(stmt)
                else:
                    visited = self.visit(stmt)
                    if visited is not None:
                        new_body.append(visited)
            node.body = new_body or [ast.Pass()]
        finally:
            self._in_class_body = prev
        return node

    def _visit_func(self, node: ast.FunctionDef | ast.AsyncFunctionDef):
        node.body = self._strip_leading_docstring(node.body, allow_empty=False)
        node.returns = None
        for arg_list in (
            node.args.posonlyargs,
            node.args.args,
            node.args.kwonlyargs,
        ):
            for a in arg_list:
                a.annotation = None
        if node.args.vararg:
            node.args.vararg.annotation = None
        if node.args.kwarg:
            node.args.kwarg.annotation = None

        prev = self._in_class_body
        self._in_class_body = False
        try:
            self.generic_visit(node)
        finally:
            self._in_class_body = prev
        if not node.body:
            node.body = [ast.Pass()]
        return node

    def visit_FunctionDef(self, node: ast.FunctionDef) -> ast.FunctionDef:
        return self._visit_func(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> ast.AsyncFunctionDef:
        return self._visit_func(node)

    def visit_AnnAssign(self, node: ast.AnnAssign):
        if self._in_class_body:
            return node
        if node.value is not None:
            return ast.copy_location(
                ast.Assign(targets=[node.target], value=self.visit(node.value)),
                node,
            )
        return ast.copy_location(ast.Pass(), node)


def strip_python_ast_metadata(source: str) -> str:
    """Parse Python source, strip all comments/docstrings/function annotations, and unparse cleanly."""
    tree = ast.parse(source)
    # Check if `from __future__ import ...` was present; ast.unparse keeps it at top once docstring is removed.
    cleaned = _AstMetadataStripper().visit(tree)
    ast.fix_missing_locations(cleaned)
    out = ast.unparse(cleaned)
    # Compile sanity check to guarantee 100% valid Python 3.12 grammar
    compile(out, "<staged>", "exec")
    return out + "\n"


def compute_ephemeral_key_from_words(words: tuple[int, ...]) -> bytes:
    mixed = bytearray(32)
    for idx, w in enumerate(words[:32]):
        mixed[idx] = ((int(w) ^ ((idx * 0x5D + 0x37) & 0xFF)) & 0xFF)
    return hashlib.sha256(bytes(mixed)).digest()


def inject_ephemeral_vault_key(asset_vault_py_source: str, words: tuple[int, ...]) -> str:
    """Replace `_BUILD_KEY_WORDS` in staged `core/asset_vault.py` with a unique per-build 256-bit key."""
    if len(words) != 32:
        raise ValueError("Expected 32 byte integers for _BUILD_KEY_WORDS")
    formatted_words = ", ".join(f"0x{int(b) & 0xFF:02X}" for b in words)
    replacement = f"_BUILD_KEY_WORDS: tuple[int, ...] = ({formatted_words})"
    pattern = re.compile(r"_BUILD_KEY_WORDS\s*(?::\s*tuple\[int,\s*\.\.\.\]\s*)?=\s*\([^)]*\)", re.DOTALL)
    new_src, count = pattern.subn(replacement, asset_vault_py_source, count=1)
    if count != 1:
        raise RuntimeError("Failed to inject ephemeral _BUILD_KEY_WORDS into staged core/asset_vault.py")
    return new_src


def collect_Runtime_project_py_files(repo_root: Path) -> list[Path]:
    """Return all runtime Python files belonging to PlayAssistant (excluding tests & build_tools)."""
    files: list[Path] = []
    for p in sorted(repo_root.glob("*.py")):
        if p.name.startswith("test_") or p.name in _EXCLUDED_ROOT_PY:
            continue
        files.append(p)
    for pkg in ("core", "vision_v2", "games"):
        pkg_dir = repo_root / pkg
        if not pkg_dir.is_dir():
            continue
        for p in sorted(pkg_dir.rglob("*.py")):
            if "__pycache__" in p.parts or any(part.startswith("_") and part != "__init__.py" for part in p.parts):
                continue
            files.append(p)
    return files


def discover_ast_imports(py_files: list[Path]) -> list[str]:
    """Scan all `import X` / `from X import Y` across project sources before `.pyd` compilation."""
    discovered: set[str] = set()
    always_exclude = {"cv2", "__future__", "Cython", "PyInstaller", "pytest"}

    for pf in py_files:
        try:
            tree = ast.parse(pf.read_text(encoding="utf-8"))
        except Exception:
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    name = alias.name.strip()
                    if name and name.split(".")[0] not in always_exclude:
                        discovered.add(name)
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                mod = node.module.strip()
                if mod and mod.split(".")[0] not in always_exclude:
                    discovered.add(mod)
    # Validate which module names actually resolve in the target Python runtime
    valid: list[str] = []
    project_roots = {p.stem for p in py_files if p.parent == ROOT} | {"core", "vision_v2", "games"}
    for mod in sorted(discovered):
        top = mod.split(".")[0]
        if top in project_roots:
            valid.append(mod)
            continue
        try:
            if importlib.util.find_spec(mod) is not None:
                valid.append(mod)
            elif importlib.util.find_spec(top) is not None:
                valid.append(top)
        except Exception:
            continue
    return sorted(set(valid))


def build_encrypted_vault_for_stage(
    repo_root: Path,
    out_vault_path: Path,
    *,
    build_key: bytes,
) -> dict[str, Any]:
    """Obfuscate `web_ui/*` and pack `games/*/game_spec.json` + `games/*/data/*.json` into `assets.pak`."""
    entries: dict[str, bytes] = {}

    # 1. Obfuscated & minified web_ui assets
    web_assets = build_obfuscated_web_assets(repo_root / "web_ui", mangle=True)
    entries.update(web_assets)

    # 2. Game specs & JSON datasets (compact minified JSON bytes)
    games_dir = repo_root / "games"
    json_count = 0
    for jf in sorted(games_dir.rglob("*.json")):
        rel = jf.relative_to(repo_root)
        # Skip _template folder in end-user distribution vault
        if any(part.startswith("_") for part in rel.parts):
            continue
        parsed = json.loads(jf.read_text(encoding="utf-8"))
        compact_bytes = json.dumps(parsed, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        entries[rel.as_posix()] = compact_bytes
        json_count += 1

    stats = pack_asset_vault(entries, out_vault_path, build_key=build_key)
    stats["web_asset_count"] = len(web_assets)
    stats["game_json_count"] = json_count
    return stats


def _write_cython_setup_script(stage_dir: Path, target_rel_modules: list[str]) -> Path:
    """Write a temporary `_compile_cython_stage.py` inside `stage_dir` for parallel MSVC `.pyd` build."""
    script_path = stage_dir / "_compile_cython_stage.py"
    code = f"""from pathlib import Path
import os
from setuptools import Extension, setup
from Cython.Build import cythonize

STAGE = Path(__file__).resolve().parent
MODULES = {target_rel_modules!r}

exts = []
for rel_posix in MODULES:
    mod_name = rel_posix[:-3].replace("/", ".")
    exts.append(
        Extension(
            name=mod_name,
            sources=[rel_posix],
            extra_compile_args=["/O2", "/DNDEBUG", "/W0"] if os.name == "nt" else ["-O3", "-w"],
        )
    )

directives = {{
    "language_level": "3",
    "binding": True,
    "cpow": True,
    "always_allow_keywords": True,
    "annotation_typing": False,
    "embedsignature": False,
    "emit_code_comments": False,
}}

setup(
    name="PlayAssistantHardenedCore",
    ext_modules=cythonize(
        exts,
        compiler_directives=directives,
        nthreads=max(1, min(8, os.cpu_count() or 2)),
        quiet=True,
    ),
)
"""
    script_path.write_text(code, encoding="utf-8")
    return script_path


def compile_stage_with_cython(stage_dir: Path, target_rel_modules: list[str]) -> dict[str, Any]:
    """Compile staged `.py` modules to x64 `.pyd` binaries via Cython + MSVC and purge `.py`/`.c` sources."""
    real_py = resolve_real_python_executable(windowless=False)
    setup_script = _write_cython_setup_script(stage_dir, target_rel_modules)
    build_temp = stage_dir / "_cython_tmp"

    cmd = [
        str(real_py),
        str(setup_script.name),
        "build_ext",
        "--inplace",
        "--build-temp",
        str(build_temp),
    ]
    proc = subprocess.run(cmd, cwd=str(stage_dir), capture_output=True, text=True)
    if proc.returncode != 0:
        tail = ((proc.stdout or "") + "\n" + (proc.stderr or ""))[-4000:]
        raise RuntimeError(f"Cython 네이티브(.pyd) 컴파일 실패 (exit {proc.returncode}):\n{tail}")

    compiled_pyds = sorted(stage_dir.rglob("*.pyd"))
    if len(compiled_pyds) < len(target_rel_modules):
        raise RuntimeError(
            f"일부 모듈의 .pyd 생성이 누락되었습니다: 기대 {len(target_rel_modules)}개 vs 생성 {len(compiled_pyds)}개"
        )

    # Purge original `.py`, generated `.c`, `.pdb`, `.exp`, `.lib` files for compiled modules!
    for rel_posix in target_rel_modules:
        py_f = stage_dir / rel_posix
        c_f = py_f.with_suffix(".c")
        py_f.unlink(missing_ok=True)
        c_f.unlink(missing_ok=True)
    for junk_ext in ("*.c", "*.pdb", "*.exp", "*.lib", "*.obj"):
        for jf in stage_dir.rglob(junk_ext):
            jf.unlink(missing_ok=True)

    setup_script.unlink(missing_ok=True)
    shutil.rmtree(build_temp, ignore_errors=True)
    shutil.rmtree(stage_dir / "build", ignore_errors=True)

    return {
        "compiled_pyd_count": len(compiled_pyds),
        "pyd_names": [p.relative_to(stage_dir).as_posix() for p in compiled_pyds],
    }


def audit_hardened_bundle(app_dir: Path) -> dict[str, Any]:
    """Verify that `dist/PlayAssistant/` leaks zero plaintext JS/CSS/HTML/JSON/PY/PDB files."""
    if not (app_dir / "PlayAssistant.exe").is_file():
        raise FileNotFoundError(f"PlayAssistant.exe not found in {app_dir}")

    internal_dir = app_dir / "_internal"
    vault_file = internal_dir / VAULT_FILENAME
    has_vault = vault_file.is_file() and vault_file.read_bytes()[:8] == VAULT_MAGIC

    leaked_web: list[str] = []
    leaked_game_json: list[str] = []
    leaked_py_or_c: list[str] = []
    leaked_pdb_or_db: list[str] = []
    project_pyds: list[str] = []

    protected_json_names = {
        "game_spec.json",
        "quest_chains.json",
        "growth_seed.json",
        "map_guides.json",
        "profession_and_cosmetics.json",
        "starter_items.json",
        "items_db.json",
    }

    for f in sorted(app_dir.rglob("*")):
        if not f.is_file():
            continue
        rel = f.relative_to(app_dir).as_posix()
        low = f.name.lower()
        ext = f.suffix.lower()

        if "web_ui/" in rel.lower() and ext in (".js", ".mjs", ".css", ".html"):
            leaked_web.append(rel)
        if low in protected_json_names:
            leaked_game_json.append(rel)
        if ext in (".py", ".c", ".pyx") and not rel.lower().startswith("_internal/numpy") and not rel.lower().startswith("_internal/pil"):
            leaked_py_or_c.append(rel)
        if ext in (".pdb", ".sqlite", ".sqlite3", ".db", ".locres", ".env"):
            leaked_pdb_or_db.append(rel)
        if ext == ".pyd" and not any(
            seg in rel.lower() for seg in ("numpy", "pil", "charset_normalizer", "_tkinter", "_ctypes", "_sqlite3", "_ssl", "_hashlib", "_lzma", "_bz2", "_decimal", "_socket", "_queue", "_overlapped", "_multiprocessing", "_elementtree", "_wmi", "_uuid", "pyexpat", "select", "unicodedata", "_asyncio", "_zoneinfo")
        ):
            project_pyds.append(rel)

    # Execute headless `--smoke-test` across all 3 game packs to verify encrypted vault runtime!
    smoke_reports: dict[str, Any] = {}
    smoke_all_ok = True
    for gid in ("hunger", "tarkov", "tactical_fps"):
        proc = subprocess.run(
            [str(app_dir / "PlayAssistant.exe"), "--smoke-test", "--game", gid],
            capture_output=True,
            text=True,
            timeout=25,
        )
        rep = json.loads((proc.stdout or "{}").strip()) if proc.returncode == 0 else {"ok": False, "stderr": proc.stderr}
        smoke_reports[gid] = rep
        if not (rep.get("ok") and rep.get("asset_vault_active") is True):
            smoke_all_ok = False

    passed = bool(
        has_vault
        and not leaked_web
        and not leaked_game_json
        and not leaked_py_or_c
        and not leaked_pdb_or_db
        and smoke_all_ok
    )
    return {
        "audited_at_utc": datetime.now(timezone.utc).isoformat(),
        "passed": passed,
        "has_valid_encrypted_vault": has_vault,
        "vault_size_bytes": vault_file.stat().st_size if vault_file.is_file() else 0,
        "leaked_web_files": leaked_web,
        "leaked_game_json_files": leaked_game_json,
        "leaked_source_files": leaked_py_or_c,
        "leaked_debug_or_db_files": leaked_pdb_or_db,
        "compiled_project_pyd_count": len(project_pyds),
        "smoke_tests": smoke_reports,
    }


def build_hardened_onedir(
    *,
    require_cython: bool = False,
    keep_stage: bool = False,
    dist_dir: Path | None = None,
    build_dir: Path | None = None,
    exe_name: str = "PlayAssistant",
) -> dict[str, Any]:
    """Stage, obfuscate, encrypt vault, optionally Cythonize to `.pyd`, run PyInstaller, and audit."""
    from core.api_service import APP_VERSION

    dist_root = Path(dist_dir) if dist_dir is not None else (ROOT / "dist")
    work_root = Path(build_dir) if build_dir is not None else (ROOT / "build")
    stage_dir = work_root / "hardened_stage"

    toolchain = detect_native_toolchain()
    use_cython = bool(toolchain["cython_aot_ready"])
    if require_cython and not use_cython:
        missing_parts: list[str] = []
        if not toolchain["has_cython"]:
            missing_parts.append("Cython 패키지 (pip install cython setuptools)")
        if not toolchain["has_msvc_cl"]:
            missing_parts.append("MSVC x64 C 컴파일러 (Visual Studio 2022 C++ Build Tools)")
        if not (toolchain["has_python_headers"] and toolchain["has_python_libs"]):
            missing_parts.append("Python C 헤더/라이브러리 (include/Python.h, libs/python3*.lib)")
        raise RuntimeError(
            "Cython 네이티브(.pyd) 필수 빌드 도구가 부족합니다: "
            + ", ".join(missing_parts)
            + "\n→ `powershell -ExecutionPolicy Bypass -File build_tools\\setup_hardened_env.ps1` 실행 후 다시 시도하세요."
        )

    if stage_dir.exists():
        shutil.rmtree(stage_dir)
    stage_dir.mkdir(parents=True, exist_ok=True)

    try:
        # 1. Generate per-build ephemeral 256-bit vault key
        ephemeral_words = tuple(int(b) for b in os.urandom(32))
        ephemeral_key = compute_ephemeral_key_from_words(ephemeral_words)

        # 2. Collect runtime Python files & discover complete AST import graph
        runtime_py_files = collect_Runtime_project_py_files(ROOT)
        all_hidden_imports = discover_ast_imports(runtime_py_files)

        # 3. Stage AST-stripped Python files (with ephemeral key injected into core/asset_vault.py)
        cython_targets: list[str] = []
        for src_py in runtime_py_files:
            rel = src_py.relative_to(ROOT)
            rel_posix = rel.as_posix()
            raw_code = src_py.read_text(encoding="utf-8")
            if rel_posix == "core/asset_vault.py":
                raw_code = inject_ephemeral_vault_key(raw_code, ephemeral_words)
            stripped_code = strip_python_ast_metadata(raw_code)

            dst_py = stage_dir / rel
            dst_py.parent.mkdir(parents=True, exist_ok=True)
            dst_py.write_text(stripped_code, encoding="utf-8")

            # Keep launcher.py (PyInstaller entry script) & package __init__.py markers; compile all logic modules
            if rel_posix != "launcher.py" and dst_py.name != "__init__.py":
                cython_targets.append(rel_posix)

        # 4. Build encrypted `assets.pak` (obfuscated web_ui + compact JSON game datasets)
        vault_path = stage_dir / VAULT_FILENAME
        vault_stats = build_encrypted_vault_for_stage(ROOT, vault_path, build_key=ephemeral_key)

        # 5. Compile staged modules into native x64 `.pyd` machine code if Cython + MSVC are ready
        cython_stats: dict[str, Any] = {"enabled": use_cython, "compiled_pyd_count": 0}
        if use_cython:
            print(f"[HARDENED] Compiling {len(cython_targets)} Python modules to native x64 .pyd via Cython + MSVC...")
            c_res = compile_stage_with_cython(stage_dir, cython_targets)
            cython_stats.update(c_res)
        else:
            print(
                "[HARDENED] Note: Cython/MSVC cl.exe not detected on this PC -> "
                "building with AST Docstring/Annotation Wipe + Python -OO + Ephemeral Encrypted Vault + JS Obfuscation."
            )

        # 6. Run PyInstaller on the hardened staging workspace (bundling ONLY `assets.pak`, ZERO plaintext web_ui/JSON!)
        real_py = resolve_real_python_executable(windowless=False)
        ico_path = ensure_exe_icon_file(work_root / "play_assistant.ico")
        sep = ";" if sys.platform.startswith("win") else ":"

        pyi_cmd = [
            str(real_py),
            "-OO",
            "-m",
            "PyInstaller",
            "--noconfirm",
            "--clean",
            "--distpath",
            str(dist_root),
            "--workpath",
            str(work_root / "pyi_hardened_work"),
            "--specpath",
            str(stage_dir),
            "--name",
            exe_name,
            "--icon",
            str(ico_path),
            "--onedir",
            "--windowed",
            "--paths",
            str(stage_dir),
            "--add-data",
            f"{vault_path}{sep}.",
            "--exclude-module",
            "cv2",
        ]
        # Bundle compiled `.pyd` binaries preserving package subdirectory hierarchy!
        if use_cython:
            for pyd_file in sorted(stage_dir.rglob("*.pyd")):
                rel_parent = pyd_file.relative_to(stage_dir).parent.as_posix()
                dest_dir = "." if rel_parent in ("", ".") else rel_parent
                pyi_cmd.extend(["--add-binary", f"{pyd_file}{sep}{dest_dir}"])

        for hidden in all_hidden_imports:
            pyi_cmd.extend(["--hidden-import", hidden])

        pyi_cmd.append(str(stage_dir / "launcher.py"))
        proc = subprocess.run(pyi_cmd, cwd=str(stage_dir))
        if proc.returncode != 0:
            raise RuntimeError(f"PyInstaller 보안 빌드 실패 (exit {proc.returncode})")

        app_out_dir = dist_root / exe_name
        (app_out_dir / "VERSION.txt").write_text(f"{APP_VERSION}\n", encoding="utf-8")

        # 7. Run automated leak & runtime smoke audit
        audit = audit_hardened_bundle(app_out_dir)
        audit["hardened_level"] = "full_cython_pyd_and_vault" if use_cython else "ast_wipe_oo_and_vault"
        audit["vault_stats"] = vault_stats
        audit["cython_stats"] = cython_stats
        audit["toolchain"] = toolchain

        audit_path = dist_root / "HARDENED_AUDIT.json"
        audit_path.write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
        if not audit["passed"]:
            raise RuntimeError(f"보안 배포 감사(HARDENED_AUDIT) 실패:\n{json.dumps(audit, ensure_ascii=False, indent=2)}")
        return audit
    finally:
        if not keep_stage and stage_dir.exists():
            shutil.rmtree(stage_dir, ignore_errors=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build or diagnose hardened anti-RE PlayAssistant bundle.")
    parser.add_argument("--doctor", action="store_true", help="Print Cython + MSVC x64 toolchain readiness JSON")
    parser.add_argument("--require-cython", action="store_true", help="Fail if Cython or MSVC cl.exe is missing")
    parser.add_argument("--keep-stage", action="store_true", help="Keep build/hardened_stage for inspection")
    args = parser.parse_args(argv)

    if args.doctor:
        print(json.dumps(detect_native_toolchain(), ensure_ascii=False, indent=2))
        return 0

    audit = build_hardened_onedir(require_cython=args.require_cython, keep_stage=args.keep_stage)
    print(f"[OK] Hardened build level : {audit['hardened_level']}")
    print(f"[OK] Encrypted vault size : {round(audit['vault_size_bytes'] / 1024, 1)} KB")
    print(f"[OK] Compiled .pyd count  : {audit['compiled_project_pyd_count']}")
    print(f"[OK] Security audit       : PASSED (0 leaked plaintext JS/JSON/PY/PDB files)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

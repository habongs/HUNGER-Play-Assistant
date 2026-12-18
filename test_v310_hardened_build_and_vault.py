"""End-to-end verification for v3.1.0 Anti-Reverse-Engineering Hardened Build Pipeline:
  1. Authenticated Encrypted Asset Vault (`core/asset_vault.py`):
     - Encrypt-then-MAC (`PAKV1` + `BLAKE2b-512` CTR + `HMAC-SHA256`) round-trip
     - Wrong-key rejection & single-bit ciphertext/tag tamper rejection
     - Zero-disk-file HTTP static serving (`local_api.py`) & `load_game_json` RAM serving
  2. ES2022 Lexical JS/CSS/HTML Obfuscator (`build_tools/obfuscate_web.py`):
     - Regex literals, template `${...}` expressions, comment stripping, private symbol mangling,
       export/shorthand preservation, and `node --check` validation across all `web_ui` modules
  3. Hardened Staging & Cython Compatibility (`build_tools/harden_build.py`):
     - `@dataclass` field-preserving AST docstring/annotation wipe across all runtime `.py` files
     - Ephemeral per-build 256-bit `_BUILD_KEY_WORDS` injection
     - Cython 3 `.py -> .c` transpilation verification across representative core/vision/game modules
"""

from __future__ import annotations

from dataclasses import dataclass
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from urllib.request import urlopen

from build_tools.harden_build import (
    ROOT,
    build_encrypted_vault_for_stage,
    collect_Runtime_project_py_files,
    compute_ephemeral_key_from_words,
    discover_ast_imports,
    inject_ephemeral_vault_key,
    strip_python_ast_metadata,
)
from build_tools.obfuscate_web import build_obfuscated_web_assets, obfuscate_js_module
from core.api_service import AssistantAPIService
from core.asset_vault import (
    ensure_vault_loaded,
    pack_asset_vault,
    reset_vault_cache,
    unpack_asset_vault_bytes,
)
from local_api import create_local_api_server
from store import Store


class TestV310HardenedBuildAndVault(unittest.TestCase):
    def tearDown(self) -> None:
        reset_vault_cache()

    def test_authenticated_vault_roundtrip_tamper_rejection_and_ram_web_serving(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            work = Path(td)
            vault_file = work / "assets.vault"
            words = tuple((idx * 7 + 0x2B) & 0xFF for idx in range(32))
            key = compute_ephemeral_key_from_words(words)

            stats = build_encrypted_vault_for_stage(ROOT, vault_file, build_key=key)
            self.assertGreaterEqual(stats["web_asset_count"], 10)
            self.assertGreaterEqual(stats["game_json_count"], 6)

            raw_blob = vault_file.read_bytes()
            # Plaintext identifiers/JSON keys must NOT appear verbatim in encrypted vault bytes
            self.assertNotIn(b"quest_chains", raw_blob)
            self.assertNotIn(b"openAICommandModal", raw_blob)

            # Wrong key must fail HMAC verification
            wrong_key = os.urandom(32)
            with self.assertRaises(ValueError):
                unpack_asset_vault_bytes(raw_blob, build_key=wrong_key)

            # Single-bit tamper in ciphertext or tag must fail HMAC verification
            tampered = bytearray(raw_blob)
            tampered[60] ^= 0x01
            with self.assertRaises(ValueError):
                unpack_asset_vault_bytes(bytes(tampered), build_key=key)

            # Activate vault in memory & serve Web UI with an empty/non-existent static_dir on disk!
            reset_vault_cache()
            loaded = ensure_vault_loaded(vault_file, build_key=key)
            self.assertIn("web_ui/index.html", loaded)
            self.assertIn("web_ui/app.js", loaded)
            self.assertIn("games/hunger/data/quest_chains.json", loaded)

            store = Store(work / "ram_serve.sqlite3", check_same_thread=False)
            service = AssistantAPIService(store, samples_dir=work / "samples")
            # static_dir=None uses vault-first RAM serving!
            server = create_local_api_server(service, host="127.0.0.1", port=0, static_dir=None)
            port = server.server_address[1]
            th = threading.Thread(target=server.serve_forever, daemon=True)
            th.start()
            try:
                with urlopen(f"http://127.0.0.1:{port}/", timeout=5) as r_html:
                    html = r_html.read().decode("utf-8")
                self.assertIn("<html", html.lower())

                with urlopen(f"http://127.0.0.1:{port}/app.js", timeout=5) as r_js:
                    js = r_js.read().decode("utf-8")
                    ctype = r_js.headers.get("Content-Type", "")
                self.assertIn("javascript", ctype)
                self.assertIn("_0x", js)
                self.assertNotIn("/* ====================", js)
            finally:
                server.shutdown()
                server.server_close()
                service.close()
                store.db.close()

    def test_js_obfuscator_preserves_exports_regex_templates_and_shorthands(self) -> None:
        sample_js = """
        // Top comment with http://127.0.0.1:4173/api/items
        const SECRET_TABLE = [1, 2, 3];
        async function internalHelper(url, state) {
          const re = /^\\/api\\/items\\/([^/]+)$/;
          const msg = `hello ${url ? "a//b" : "/*c*/"} ${internalHelper.name}`;
          return { url, state, ok: re.test(url), msg, SECRET_TABLE };
        }
        export async function publicEntry(x) {
          return await internalHelper(x, { a: 1 });
        }
        """
        out = obfuscate_js_module(sample_js, module_name="sample.js", mangle=True)
        self.assertNotIn("Top comment", out)
        self.assertNotIn("internalHelper", out)
        # Exported function name and object shorthand property `SECRET_TABLE` must stay intact!
        self.assertIn("export async function publicEntry", out)
        self.assertIn("SECRET_TABLE", out)
        self.assertIn("_0x", out)

        all_web = build_obfuscated_web_assets(ROOT / "web_ui", mangle=True)
        self.assertGreaterEqual(len(all_web), 10)

    def test_ast_stripper_dataclass_preservation_key_injection_and_cython_c_codegen(self) -> None:
        src = '''"""Module docstring."""
from dataclasses import dataclass

@dataclass(frozen=True)
class SampleSpec:
    """Class docstring."""
    title: str
    limit: int = 10

def compute(a: int, b: str = "x") -> str:
    """Function docstring."""
    local_val: int = a + 1  # inline comment
    return f"{b}:{local_val}"
'''
        stripped = strip_python_ast_metadata(src)
        self.assertNotIn("Module docstring", stripped)
        self.assertNotIn("Class docstring", stripped)
        self.assertNotIn("Function docstring", stripped)
        self.assertNotIn("inline comment", stripped)
        # Execute stripped code and verify @dataclass fields still work!
        ns: dict = {}
        exec(stripped, ns)
        inst = ns["SampleSpec"]("ok")
        self.assertEqual(inst.title, "ok")
        self.assertEqual(inst.limit, 10)
        self.assertEqual(ns["compute"](4, "k"), "k:5")

        # Verify all runtime project .py files pass AST stripping & import discovery
        runtime_files = collect_Runtime_project_py_files(ROOT)
        self.assertGreaterEqual(len(runtime_files), 50)
        imports = discover_ast_imports(runtime_files)
        self.assertIn("sqlite3", imports)
        self.assertNotIn("cv2", imports)

        vault_src = (ROOT / "core" / "asset_vault.py").read_text(encoding="utf-8")
        injected = inject_ephemeral_vault_key(vault_src, tuple(range(32)))
        self.assertIn("0x00, 0x01, 0x02", injected)

        # If Cython is installed, verify real Cython `.py -> .c` transpilation on core modules
        if importlib.util.find_spec("Cython") is not None:
            from Cython.Build import cythonize
            from setuptools import Extension

            with tempfile.TemporaryDirectory() as td:
                st = Path(td)
                sample_targets = [
                    ROOT / "core" / "asset_vault.py",
                    ROOT / "core" / "icon_asset.py",
                    ROOT / "core" / "vision_ops.py",
                ]
                exts = []
                for p in sample_targets:
                    rel = p.relative_to(ROOT)
                    dst = st / rel
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    dst.write_text(strip_python_ast_metadata(p.read_text(encoding="utf-8")), encoding="utf-8")
                    exts.append(Extension(rel.as_posix()[:-3].replace("/", "."), [str(dst)]))
                cythonize(
                    exts,
                    compiler_directives={
                        "language_level": "3",
                        "binding": True,
                        "cpow": True,
                        "always_allow_keywords": True,
                        "annotation_typing": False,
                        "embedsignature": False,
                        "emit_code_comments": False,
                    },
                    quiet=True,
                )
                self.assertEqual(len(list(st.rglob("*.c"))), 3)


if __name__ == "__main__":
    unittest.main()

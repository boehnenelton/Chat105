"""
TestChat105 Smoke Test
Verifies import and linkage across lib/Core, lib/AI_Core, and lib/AI_Extensions.
"""
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
for fam in ("Core", "AI_Core", "AI_Extensions"):
    p = _ROOT / "lib" / fam
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from lib_bejson_Core_bejson_core import bejson_core_add_record_105
from lib_bejson_Core_bejson_validator import validate_bejson
from lib_bejson_AI_Core_core_bridge import core_new_document
from lib_bejson_AI_Core_errors import ERR_AI_SUCCESS
from lib_bejson_AI_Core_dispatcher import AIDispatcher
from lib_bejson_AI_Core_models import List_Active_Gemini_Models
from lib_bejson_AI_Core_plugin_registry import PluginRegistry


def main() -> None:
    # 1. Core check
    doc = core_new_document(
        records_type="SmokeTest",
        fields=[("status", "string")],
        format_version="105",
    )
    from lib_bejson_AI_Core_core_bridge import core_add_record
    core_add_record(doc, {"status": "OK"})
    val = validate_bejson(doc)
    assert val.valid, f"Core document invalid: {val.errors}"
    print("[1/3] Core 105: OK")

    # 2. AI_Core check
    assert ERR_AI_SUCCESS == 0
    models = List_Active_Gemini_Models()
    assert len(models) >= 8
    dispatcher = AIDispatcher()
    assert dispatcher is not None
    print(f"[2/3] AI_Core (Found {len(models)} models, Dispatcher ready): OK")

    # 3. AI_Extensions check
    extensions_dir = _ROOT / "lib" / "AI_Extensions"
    reg = PluginRegistry()
    registered = reg.discover_plugins(directory=extensions_dir, allow_external_directory=True)
    assert "render_plain_text" in registered
    print(f"[3/3] AI_Extensions (Discovered {len(registered)} plugins: {registered}): OK")

    print("\nALL TESTCHAT105 LIB CHECKS PASSED.")


if __name__ == "__main__":
    main()

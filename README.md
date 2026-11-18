# TestChat105

BEJSON 105 Chat and AI interface project utilizing `Core`, `AI_Core`, and `AI_Extensions`.

## Project Structure
```
TestChat105/
├── bejson_project.json
├── README.md
├── .gitignore
├── config/
├── data/
├── dev/
├── docs/
└── lib/
    ├── Core/             # BEJSON 105 Core persistence, validation, and MFDB
    ├── AI_Core/          # 3-tier AI gateway, dispatcher, key rotator, tooling, plugins
    └── AI_Extensions/    # Extension plugins, manifests, and profiles runtime
```

## Quick Start
To import the libraries from any script within this project:
```python
import sys
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent
for family in ("Core", "AI_Core", "AI_Extensions"):
    sys.path.insert(0, str(_PROJECT_ROOT / "lib" / family))

from lib_bejson_Core_bejson_core import bejson_core_new_document_105
from lib_bejson_AI_Core_dispatcher import AIDispatcher
```

## Author & Attribution
- **Author:** Elton Boehnen · boehnenelton2024@gmail.com · boehnenelton2024.pages.dev · github.com/boehnenelton
- **License:** PolyForm Noncommercial License 1.0.0 (`PolyForm-Noncommercial-1.0.0`)

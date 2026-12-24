"""Bundle the same standalone MIT component in both wheel and source releases."""
from pathlib import Path

from hatchling.builders.hooks.plugin.interface import BuildHookInterface


class CustomBuildHook(BuildHookInterface):
    def initialize(self, version, build_data):
        root = Path(self.root)
        if self.target_name not in {"sdist", "wheel"}:
            return
        bundled = root / "src/aura_core/_decimal_component"
        if (bundled / "quantitative_reasoning.py").is_file() and (bundled / "LICENSE").is_file():
            return  # Building from an sdist that already carries both files.
        source = root.parent / "components/aura-decimal"
        prefix = "src/aura_core" if self.target_name == "sdist" else "aura_core"
        for filename in ("quantitative_reasoning.py", "LICENSE"):
            path = source / filename
            if not path.is_file():
                raise FileNotFoundError(f"Missing AURA Decimal component file: {filename}")
            build_data["force_include"][str(path)] = f"{prefix}/_decimal_component/{filename}"

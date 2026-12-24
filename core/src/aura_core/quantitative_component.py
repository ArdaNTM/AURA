"""Use the MIT AURA Decimal component, from the wheel or the source checkout."""
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import sys

try:
    from aura_core._decimal_component import quantitative_reasoning as decimal_engine
except ModuleNotFoundError as exc:
    if exc.name != "aura_core._decimal_component":
        raise
    source = Path(__file__).resolve().parents[3] / "components/aura-decimal/quantitative_reasoning.py"
    spec = spec_from_file_location("aura_core._checkout_decimal", source)
    if spec is None or spec.loader is None:
        raise ImportError("AURA Decimal component could not be loaded")
    decimal_engine = module_from_spec(spec)
    sys.modules[spec.name] = decimal_engine
    spec.loader.exec_module(decimal_engine)

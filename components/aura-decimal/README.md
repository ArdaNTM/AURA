# AURA Decimal

A standalone, standard-library-only Python module for decimal arithmetic and
same-dimension unit conversion. It does not evaluate expressions, call a
model, or require AURA Core.

With Python 3.10+ and this directory on the import path:

```python
from quantitative_reasoning import calculate_decimal, decimal_text, parse_decimal

total = calculate_decimal(parse_decimal("0,1"), "+", parse_decimal("0.2"))
print(decimal_text(total))  # 0,3
```

[MIT](LICENSE) applies only to the standalone software and documentation
distributed in this directory. It does not license the rest of the AURA
repository or copies elsewhere in the repository.

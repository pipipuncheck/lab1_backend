# Разбор ошибок и пограничных случаев

Ниже разобраны ошибки базовых методов и пограничные случаи. Итоговый hybrid на eval-наборе ошибок не дал; это следствие синтетического корпуса и явно ограничивает выводы.

## pair-008 — FN (token_raw)

- Счёт: **0.192**, порог: 0.36
- Истинная метка derivation_relation: True
- template_only: False, происхождение: within_family

## pair-009 — FN (token_raw)

- Счёт: **0.192**, порог: 0.36
- Истинная метка derivation_relation: True
- template_only: False, происхождение: within_family

## pair-031 — FP (token_raw)

- Счёт: **0.371**, порог: 0.36
- Истинная метка derivation_relation: False
- template_only: True, происхождение: cross_family_template

## pair-034 — FP (token)

- Счёт: **0.194**, порог: 0.16
- Истинная метка derivation_relation: False
- template_only: True, происхождение: cross_family_template

## pair-043 — EDGE (ast/hybrid)

- Счёт: **—**, порог: 0.55
- Истинная метка derivation_relation: False
- template_only: False, происхождение: edge_empty
- Статус: insufficient_data
- Предупреждения: Справа: Пустой исходник

## pair-044 — EDGE (ast/hybrid)

- Счёт: **0.011**, порог: 0.55
- Истинная метка derivation_relation: False
- template_only: False, происхождение: edge_syntax
- Статус: degraded
- Предупреждения: Справа: SyntaxError: invalid syntax (строка 2)


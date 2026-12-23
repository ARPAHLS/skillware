# Currency formatter

## About
A Python library for formatting prices for display.

## Required checks
- Run `python -m pytest tests/test_format.py -q` and record the result.

## Conditionals
- If rounding changes, compare the documented half-cent examples with actual output.

## Paths
The formatter lives in `src/prices/format.py`. Examples live in `docs/rounding.md`.

## Ripple effects
Changing the default precision also affects the command-line examples in the README.

## Commit & PR
Include one input and its output before and after the change.

## Out of scope
Do not change currency conversion rates.

## Caveats
A passing format test says nothing about exchange-rate accuracy.

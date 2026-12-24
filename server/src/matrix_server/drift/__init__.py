"""Tabular, text and data-quality drift (contract G4 §3, D1 of the ciclo 11).

- `stats`: the tests themselves (KS, PSI, Wasserstein, KL, χ²), numpy only.
- `text`: descriptors of a text (length, tokens, out-of-vocabulary, readability, forbidden patterns).
- `table`: a source as columns, with type inference.
- `config`: what a report asks for.
- `sources`: data-set files, golden datasets and trace windows of one project.
- `engine`: compares two tables and builds the report.

Embedding drift (JSD, PSI, centroid) stays in `vectors.drift`.
"""

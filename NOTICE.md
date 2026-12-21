# Notices

Required Notice: Copyright (c) 2026 sumitP-dev (https://github.com/sumitP-dev)

## This project
Copyright (c) 2026 sumitP-dev. Licensed under the PolyForm Noncommercial
License 1.0.0 (see `LICENSE.md`). **Commercial use is not permitted** without
written permission.

## Third-party documents
The bank MITC PDFs and RBI publications this project reads are **not part of
this repository** and are not covered by this license. They belong to their
publishers. `data/manifest.jsonl` only lists their official public URLs.

## Third-party software
Dependencies keep their own licenses (see `uv.lock`). Notable:

| Package | License | Note |
|---|---|---|
| PyMuPDF | AGPL-3.0 or commercial | **Under review**: AGPL terms conflict with a noncommercial-only license. A switch to a permissive PDF library is planned. |
| psycopg | LGPL-3.0 | Used as an unmodified library |
| httpx, pydantic, pydantic-settings | BSD / MIT | Permissive |

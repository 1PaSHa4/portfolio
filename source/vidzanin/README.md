# Видзанін — local archive catalog

Source snapshot of a Python / SQLite FTS5 archive search interface and five design experiments.

See the [case study](../../cases/vidzanin.md).

The original archive inventory, SQLite index, cover images and book files are not included. `catalog.py` expects an inventory JSON in the original schema and `featured.json`; an empty selection file is supplied here. The crawler itself was not found in this collection. The server is local-only. With a compatible inventory, build using `python catalog.py path/to/inventory.json`, then `python serve.py --open`. PDF previews have optional dependencies in `requirements-previews.txt`. The experiment server is `python experiments/run.py --open`.

This snapshot has not been verified with a clean build or original data. Archive content is not redistributed.

No new license grant is implied by this source publication.
